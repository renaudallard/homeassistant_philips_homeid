"""Tests that a rotated cloud refresh token is never lost or sent twice."""

import asyncio
import gc
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

import custom_components.philips_homeid as integration
import custom_components.philips_homeid.cloud_api as cloud_api_mod
from custom_components.philips_homeid import async_remove_entry
from custom_components.philips_homeid.cloud_api import (
    CloudAuthError,
    CloudConnectionError,
)
from custom_components.philips_homeid.cloud_tokens import (
    async_forget_entry,
    async_renew_tokens,
    async_watch_stop,
)
from custom_components.philips_homeid.const import CONF_CLOUD_REFRESH_TOKEN
from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.feeder_api import FeederTokenOwner
from custom_components.philips_homeid.mqtt_api import MqttCredentialsRejected


class Cloud:
    """A cloud whose refresh tokens work once, slow enough to be interrupted."""

    def __init__(self):
        self.live = "T0"
        self.count = 0

    async def refresh_tokens(self, refresh_token, client="homeid"):
        await asyncio.sleep(0.02)
        if refresh_token != self.live:
            raise CloudAuthError("Token refresh rejected")
        self.count += 1
        self.live = f"T{self.count}"
        await asyncio.sleep(0.02)
        return {
            "access_token": f"at{self.count}",
            "id_token": "id",
            "refresh_token": self.live,
        }

    async def get_mqtt_user_id(self, *_):
        return "u"

    async def get_mqtt_signature(self, *_):
        return {"signature": "s"}

    async def close(self):
        return None


@pytest.fixture
def cloud(monkeypatch):
    server = Cloud()
    monkeypatch.setattr(cloud_api_mod, "PhilipsCloudAPI", lambda: server)
    return server


def _hass():
    hass = MagicMock(data={})

    def update_entry(entry, data):
        entry.data = data

    hass.async_create_task = lambda coro, name=None: (
        asyncio.get_running_loop().create_task(coro)
    )
    hass.config_entries.async_update_entry = update_entry
    # A mock would keep the listener, and with it the task, alive.
    hass.bus.async_listen = lambda *_: lambda: None
    return hass


def _entry(**data):
    return SimpleNamespace(
        entry_id="e1",
        title="x",
        data={CONF_CLOUD_REFRESH_TOKEN: "T0", "model": "HD9285", **data},
    )


def _coordinator(hass, entry):
    coordinator = PhilipsHomeIDCoordinator.__new__(PhilipsHomeIDCoordinator)
    coordinator.config_entry = entry
    coordinator._background_tasks = set()
    coordinator.hass = hass
    return coordinator


@pytest.mark.asyncio
async def test_a_rotated_token_is_kept_when_unload_cancels_the_refresh(cloud):
    """Unload cancels the cloud fetches, and the cloud retires the token it
    replaces. A cancel landing between the response and the write would leave
    the entry holding a dead token, and the user would have to log in again.
    """
    entry = _entry()
    coordinator = _coordinator(_hass(), entry)

    task = coordinator._create_tracked_task(coordinator._get_access_token())
    await asyncio.sleep(0.03)
    coordinator.cancel_background_tasks()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)

    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == cloud.live == "T1"
    assert entry.data["model"] == "HD9285"


@pytest.mark.asyncio
@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("feeder", [False, True])
async def test_stopping_home_assistant_waits_for_a_running_renewal(
    cloud, tmp_path, cancelled, feeder
):
    """The retired token must not be what the final write stores.

    Uses the real shutdown, which does not wait for tasks that were already
    running. The caller is either the MQTT thread's, unknown to Home
    Assistant, or a setup retry, which it cancels.
    """
    hass = HomeAssistant(str(tmp_path))
    hass.set_state(CoreState.running)
    async_watch_stop(hass)
    entry, written = _entry(), []
    hass.config_entries = _hass().config_entries
    hass.config_entries.async_get_entry.return_value = entry

    async def final_write(_event):
        written.append(entry.data[CONF_CLOUD_REFRESH_TOKEN])

    hass.bus.async_listen(EVENT_HOMEASSISTANT_FINAL_WRITE, final_write)
    if feeder:
        renewal = FeederTokenOwner.for_entry(hass, entry.entry_id).access_token()
    else:
        renewal = async_renew_tokens(hass, entry)
    if cancelled:
        caller = hass.async_create_background_task(renewal, "setup retry")
    else:
        caller = asyncio.get_running_loop().create_task(renewal)
    await asyncio.sleep(0.03)
    assert cloud.live == "T1"

    await hass.async_stop()
    await asyncio.gather(caller, return_exceptions=True)

    assert written == ["T1"]
    assert EVENT_HOMEASSISTANT_STOP not in hass.bus.async_listeners()


@pytest.mark.asyncio
async def test_simultaneous_renewals_never_send_the_same_token(cloud):
    """A reload renews while the coordinator it replaces still is."""
    hass, entry = _hass(), _entry()

    replies = await asyncio.gather(*(async_renew_tokens(hass, entry) for _ in range(5)))

    assert [reply["access_token"] for reply in replies] == [
        f"at{n}" for n in range(1, 6)
    ]
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == cloud.live == "T5"


@pytest.mark.asyncio
async def test_no_token_is_spent_once_home_assistant_is_stopping(cloud, tmp_path):
    """Nor after the final write, when is_stopping is false again."""
    hass, entry = HomeAssistant(str(tmp_path)), _entry()
    hass.set_state(CoreState.running)
    hass.config_entries = _hass().config_entries
    await integration.async_setup(hass, {})
    await hass.async_stop()
    assert not hass.is_stopping

    with pytest.raises(CloudConnectionError):
        await async_renew_tokens(hass, entry)
    hass.config_entries.async_get_entry.return_value = entry
    with pytest.raises(CloudConnectionError):
        await FeederTokenOwner.for_entry(hass, entry.entry_id).access_token()

    assert cloud.count == 0


@pytest.mark.asyncio
async def test_a_login_made_during_the_renewal_wins(cloud):
    hass, entry = _hass(), _entry()

    caller = asyncio.get_running_loop().create_task(async_renew_tokens(hass, entry))
    await asyncio.sleep(0.03)
    entry.data = {**entry.data, CONF_CLOUD_REFRESH_TOKEN: "LOGIN"}
    with pytest.raises(CloudConnectionError):
        await caller

    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == "LOGIN"


@pytest.mark.asyncio
@pytest.mark.parametrize("feeder", [False, True])
async def test_a_refusal_of_the_token_a_login_replaced_is_no_refusal(cloud, feeder):
    """Taken for one, it asked for a login right after the user had made one."""
    hass, entry = _hass(), _entry(**{CONF_CLOUD_REFRESH_TOKEN: "REVOKED"})
    hass.config_entries.async_get_entry.return_value = entry

    def renew():
        if feeder:
            return FeederTokenOwner.for_entry(hass, entry.entry_id).access_token()
        return async_renew_tokens(hass, entry)

    caller = asyncio.get_running_loop().create_task(renew())
    await asyncio.sleep(0.01)
    entry.data = {**entry.data, CONF_CLOUD_REFRESH_TOKEN: "T0"}
    with pytest.raises(CloudConnectionError):
        await caller

    await renew()
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == cloud.live == "T1"


@pytest.mark.asyncio
async def test_a_removed_entry_is_not_written(cloud):
    hass, entry = _hass(), _entry()
    hass.config_entries.async_get_entry.return_value = None

    with pytest.raises(CloudConnectionError):
        await async_renew_tokens(hass, entry)
    async_forget_entry(hass, entry.entry_id)

    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == "T0"
    assert not any(hass.data.values())


@pytest.mark.asyncio
async def test_removing_the_entry_forgets_its_lock(cloud):
    hass, entry = _hass(), _entry()
    await async_renew_tokens(hass, entry)

    await async_remove_entry(hass, entry)

    assert not any(hass.data.values())


@pytest.mark.asyncio
async def test_cancelled_callers_still_waiting_spend_nothing(cloud):
    """The setup after a reload must not wait behind fetches unload cancelled."""
    hass, entry = _hass(), _entry()
    callers = [
        asyncio.get_running_loop().create_task(async_renew_tokens(hass, entry))
        for _ in range(5)
    ]
    await asyncio.sleep(0.01)
    for caller in callers:
        caller.cancel()

    assert (await async_renew_tokens(hass, entry))["access_token"] == "at2"
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == cloud.live == "T2"


@pytest.mark.asyncio
async def test_a_failed_renewal_nobody_waits_for_logs_nothing(cloud):
    hass, entry = _hass(), _entry(**{CONF_CLOUD_REFRESH_TOKEN: "DEAD"})
    logged = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _loop, context: logged.append(context))

    caller = loop.create_task(async_renew_tokens(hass, entry))
    await asyncio.sleep(0.01)
    caller.cancel()
    await asyncio.sleep(0.05)
    # asyncio reports an unread error when the task goes away.
    del caller
    gc.collect()

    assert logged == []


@pytest.mark.asyncio
async def test_the_proactive_reconnect_uses_the_renewed_token(cloud):
    entry = _entry()
    coordinator = _coordinator(_hass(), entry)
    coordinator.hass.async_add_executor_job = AsyncMock()
    coordinator.mqtt_client = MagicMock(connected=True)

    await coordinator._proactive_mqtt_refresh()

    coordinator.hass.async_add_executor_job.assert_awaited_once_with(
        coordinator.mqtt_client._do_reconnect, "at1", "s"
    )
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == cloud.live == "T1"


async def _mqtt_reconnect(coordinator, monkeypatch):
    """Set the entry up as far as its MQTT client, and return what that client
    renews its credentials with, run on a thread as the client does."""
    made = []

    def client(credential_refresh, **kwargs):
        made.append(credential_refresh)
        return MagicMock(connect=MagicMock(side_effect=OSError))

    monkeypatch.setattr(integration, "PhilipsMQTTClient", client)
    monkeypatch.setattr(
        integration, "PhilipsHomeIDCoordinator", MagicMock(return_value=coordinator)
    )
    loop, hass = asyncio.get_running_loop(), coordinator.hass
    hass.loop, hass.is_stopping = loop, False
    hass.async_add_executor_job = lambda func, *args: loop.run_in_executor(
        None, func, *args
    )
    with pytest.raises(ConfigEntryNotReady):
        await integration.async_setup_entry(hass, coordinator.config_entry)
    return lambda: loop.run_in_executor(None, made[0])


@pytest.mark.asyncio
async def test_the_mqtt_reconnect_renews_through_the_entry(cloud, monkeypatch):
    hass, entry = _hass(), _entry(thing_name="da-x", is_fusion=True)
    reconnect = await _mqtt_reconnect(_coordinator(hass, entry), monkeypatch)

    renewals = await asyncio.gather(async_renew_tokens(hass, entry), reconnect())

    assert renewals[1] == ("at3", "s")
    assert entry.data[CONF_CLOUD_REFRESH_TOKEN] == cloud.live == "T3"


@pytest.mark.asyncio
@pytest.mark.parametrize("by_thread", [False, True])
@pytest.mark.parametrize(
    ("stopped", "state", "asks"),
    [
        (False, ConfigEntryState.LOADED, True),
        (False, ConfigEntryState.SETUP_IN_PROGRESS, True),
        # A login unloads the entry, and the client loaded next replaces this.
        (False, ConfigEntryState.UNLOAD_IN_PROGRESS, False),
        (True, ConfigEntryState.LOADED, False),
    ],
)
async def test_only_the_connection_in_use_asks_for_a_login(
    cloud, monkeypatch, by_thread, stopped, state, asks
):
    entry = _entry(thing_name="da-x", is_fusion=True)
    coordinator = _coordinator(_hass(), entry)
    reconnect = await _mqtt_reconnect(coordinator, monkeypatch)
    coordinator.mqtt_client = MagicMock(connected=False, stopped=stopped)
    entry.state = state
    asked_from = []
    entry.async_start_reauth = lambda _hass: asked_from.append(threading.get_ident())
    cloud.get_mqtt_signature = AsyncMock(side_effect=CloudAuthError("HTTP 401"))

    if by_thread:
        with pytest.raises(MqttCredentialsRejected):
            await reconnect()
    else:
        await coordinator._proactive_mqtt_refresh()

    # Home Assistant opens the login page only from its own thread.
    assert asked_from == ([threading.get_ident()] if asks else [])
    coordinator.mqtt_client.start_reconnect.assert_not_called()


def _local_coordinator(entry):
    """The coordinator of an airfryer on the local network."""
    coordinator = _coordinator(_hass(), entry)
    coordinator.hass.config.language = "en"
    coordinator.mqtt_client, coordinator._is_fusion = None, False
    coordinator.device_info = MagicMock(cpp_id="x", serial_number="")
    entry.state = ConfigEntryState.LOADED
    entry.async_start_reauth = MagicMock()
    return coordinator


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "fusion", "state", "asks"),
    [
        (CloudAuthError, False, ConfigEntryState.LOADED, True),
        (CloudAuthError, False, ConfigEntryState.SETUP_IN_PROGRESS, True),
        # The user has just logged in again, or disabled the entry.
        (CloudAuthError, False, ConfigEntryState.UNLOAD_IN_PROGRESS, False),
        (CloudAuthError, False, ConfigEntryState.NOT_LOADED, False),
        (CloudConnectionError, False, ConfigEntryState.LOADED, False),
        # A cloud device's connection asks.
        (CloudAuthError, True, ConfigEntryState.LOADED, False),
    ],
)
async def test_a_local_device_asks_for_a_login_when_its_own_is_refused(
    cloud, error, fusion, state, asks
):
    entry = _entry()
    coordinator = _local_coordinator(entry)
    if fusion:
        coordinator.mqtt_client = MagicMock(stopped=False)
        coordinator._is_fusion = True
    entry.state = state
    cloud.refresh_tokens = AsyncMock(side_effect=error("HTTP 400"))

    with pytest.raises(error):
        await coordinator._get_access_token()

    assert entry.async_start_reauth.called is asks


@pytest.mark.asyncio
async def test_a_refused_page_is_not_a_refused_login(cloud):
    """Some accounts get a 401 for the appliance list with a login that works.

    Asking for another one would never end: it gets the same answer.
    """
    entry = _entry()
    coordinator = _local_coordinator(entry)
    cloud.get_appliances_via_homeid = AsyncMock(side_effect=CloudAuthError("HTTP 401"))

    await coordinator._populate_my_presets()

    cloud.get_appliances_via_homeid.assert_awaited_once()
    entry.async_start_reauth.assert_not_called()


@pytest.mark.asyncio
async def test_a_failed_renewal_does_not_block_the_next(cloud):
    hass, entry = _hass(), _entry(**{CONF_CLOUD_REFRESH_TOKEN: "DEAD"})
    with pytest.raises(CloudAuthError) as err:
        await async_renew_tokens(hass, entry)
    assert not isinstance(err.value, CloudConnectionError)

    entry.data = {**entry.data, CONF_CLOUD_REFRESH_TOKEN: "T0"}
    assert (await async_renew_tokens(hass, entry))["access_token"] == "at1"


@pytest.mark.asyncio
async def test_no_refresh_token_returns_none(cloud):
    entry = _entry(**{CONF_CLOUD_REFRESH_TOKEN: ""})

    assert await _coordinator(_hass(), entry)._get_access_token() is None
    assert cloud.count == 0
