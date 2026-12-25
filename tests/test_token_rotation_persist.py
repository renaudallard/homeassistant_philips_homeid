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
import custom_components.philips_homeid.coordinator as coordinator_mod
from custom_components.philips_homeid import async_remove_entry
from custom_components.philips_homeid.cloud_api import (
    CloudAuthError,
    CloudBackendError,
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
        self.asked, self.renewed = asyncio.Event(), asyncio.Event()

    async def refresh_tokens(self, refresh_token, client="homeid"):
        self.asked.set()
        await asyncio.sleep(0.02)
        if refresh_token != self.live:
            raise CloudAuthError("Token refresh rejected")
        self.count += 1
        self.live = f"T{self.count}"
        self.renewed.set()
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
    await cloud.renewed.wait()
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
    await cloud.renewed.wait()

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
    await cloud.renewed.wait()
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
    await cloud.asked.wait()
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
    await cloud.asked.wait()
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
    await cloud.asked.wait()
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


def _listed(appliance_id, mac="X"):
    """An appliance as the account lists it."""
    link = {"href": f"/appliance/{appliance_id}?a=b"}
    return {"macAddress": mac, "_links": {"self": link}}


def _with_recipes(cloud, **names):
    """A local airfryer with everything fetched, and a cloud with newer data."""
    names["1"] = "Fries"
    entry = _entry(
        appliance_id="7",
        recipe_language="en",
        recipe_cache=dict(names),
        autocook_catalog_fetched=True,
        my_presets_language="en",
        my_presets=["old"],
        my_presets_fetched=True,
    )
    coordinator = _local_coordinator(entry)
    coordinator._recipe_cache = dict(names)
    coordinator._old_recipe_names = {}
    coordinator._pending_recipe_fetch = None
    coordinator._recipe_cache_persist_task = None
    coordinator._catalog_fetch_running = False
    coordinator._catalog_retry_after = 0
    coordinator._my_presets = ["old"]
    coordinator._my_presets_fetch_running = False
    coordinator._my_presets_retry_after = 0
    coordinator._failed_recipe_ids = {"9"}
    coordinator._state = None
    coordinator._notify_new_properties = MagicMock()
    cloud.get_appliances_via_homeid = AsyncMock(return_value=[_listed("7")])
    cloud.get_autocook_programs = AsyncMock(return_value={"2": "Salmon"})
    cloud.get_my_presets = AsyncMock(return_value=["new"])
    return coordinator, entry


@pytest.mark.asyncio
async def test_refresh_recipes_replaces_what_is_stored(cloud):
    coordinator, entry = _with_recipes(cloud)
    coordinator._state = MagicMock(properties={"airfryer": {"recipe_id": "c1"}})
    coordinator._inject_recipe_name = MagicMock()
    coordinator.async_set_updated_data = MagicMock()
    coordinator._fetch_and_inject_recipe = AsyncMock()

    assert await coordinator.async_refresh_recipe_cache() is True

    assert coordinator._recipe_cache == entry.data["recipe_cache"] == {"2": "Salmon"}
    assert coordinator._my_presets == entry.data["my_presets"] == ["new"]
    assert not coordinator._failed_recipe_ids
    coordinator._fetch_and_inject_recipe.assert_awaited_once_with("c1")
    cloud.get_appliances_via_homeid.assert_not_awaited()
    entry.async_start_reauth.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_name", "error", "names", "presets"),
    [
        ("refresh_tokens", CloudAuthError, {"1": "Fries"}, ["old"]),
        ("refresh_tokens", CloudConnectionError, {"1": "Fries"}, ["old"]),
        ("get_autocook_programs", CloudConnectionError, {"1": "Fries"}, ["new"]),
        ("get_my_presets", CloudConnectionError, {"2": "Salmon"}, ["old"]),
    ],
)
async def test_refresh_recipes_keeps_what_the_cloud_does_not_send(
    cloud, request_name, error, names, presets
):
    coordinator, entry = _with_recipes(cloud)
    setattr(cloud, request_name, AsyncMock(side_effect=error("HTTP 503")))

    assert await coordinator.async_refresh_recipe_cache() is False

    assert coordinator._recipe_cache == entry.data["recipe_cache"] == names
    assert coordinator._my_presets == entry.data["my_presets"] == presets
    # What is missing is asked for again later.
    assert entry.data["autocook_catalog_fetched"] is (names == {"2": "Salmon"})
    assert entry.data["my_presets_fetched"] is (presets == ["new"])
    assert (coordinator._my_presets_retry_after > 0) is (presets == ["old"])


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [CloudAuthError, CloudBackendError])
async def test_refresh_recipes_works_where_appliances_cannot_be_listed(cloud, error):
    """Some accounts get that error every time, and so never had presets."""
    coordinator, entry = _with_recipes(cloud)
    entry.data.update(appliance_id="", my_presets=[])
    cloud.get_appliances_via_homeid = AsyncMock(side_effect=error("HTTP 500"))

    assert await coordinator.async_refresh_recipe_cache() is True

    assert entry.data["recipe_cache"] == {"2": "Salmon"}
    assert entry.data["my_presets_fetched"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [CloudConnectionError("HTTP 503"), None])
@pytest.mark.parametrize("catalog", [{"2": "Salmon"}, {}, CloudConnectionError])
async def test_a_recipe_keeps_its_name_until_the_new_one_is_there(
    cloud, failure, catalog
):
    """Its page is down or the cloud no longer knows it, whatever the catalog does."""
    coordinator, entry = _with_recipes(cloud, c1="Granola")
    cloud.get_autocook_programs = AsyncMock(side_effect=[catalog] * 9)
    coordinator.async_set_updated_data = MagicMock()
    coordinator.is_property_seen = MagicMock(return_value=True)

    async def polled_name():
        airfryer = {"recipe_id": "c1"}
        coordinator._state = MagicMock(properties={"airfryer": airfryer})
        coordinator._inject_recipe_name()
        shown = airfryer.get("recipeName")
        await asyncio.gather(
            *coordinator._background_tasks - {coordinator._recipe_cache_persist_task}
        )
        return shown

    assert await polled_name() == "Granola"
    cloud.get_recipe_name = AsyncMock(side_effect=[failure] * 9)
    for _ in range(2):
        works = await coordinator.async_refresh_recipe_cache()
        assert works is isinstance(catalog, dict)
        # Home Assistant may restart, so it is not kept as if it were current.
        assert "c1" not in entry.data["recipe_cache"]
        assert await polled_name() == "Granola"

    cloud.get_recipe_name = AsyncMock(return_value="Muesli")
    coordinator._failed_recipe_ids.clear()
    await polled_name()
    assert await polled_name() == "Muesli"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("programs", "answer", "stored", "names", "presets", "works"),
    [
        (None, ["new"], ["old"], {"1": "Fries"}, ["new"], False),
        ({"2": "Salmon"}, None, ["old"], {"2": "Salmon"}, ["old"], False),
        # Some models have no presets, and so nothing to lose.
        ({"2": "Salmon"}, None, [], {"2": "Salmon"}, [], True),
    ],
)
async def test_refresh_recipes_keeps_what_the_cloud_refuses_to_tell(
    cloud, programs, answer, stored, names, presets, works
):
    coordinator, entry = _with_recipes(cloud, c1="Granola")
    entry.data["my_presets"] = stored
    # What a start in another language leaves of them.
    coordinator._my_presets = []
    cloud.get_autocook_programs = AsyncMock(return_value=programs)
    cloud.get_my_presets = AsyncMock(return_value=answer)

    assert await coordinator.async_refresh_recipe_cache() is works

    assert coordinator._recipe_cache == entry.data["recipe_cache"] == names
    assert coordinator._my_presets == entry.data["my_presets"] == presets
    # It would be refused again, so only the next press asks for it.
    assert entry.data["autocook_catalog_fetched"] is True
    assert entry.data["my_presets_fetched"] is True


@pytest.mark.asyncio
async def test_refresh_recipes_works_where_there_never_were_names(cloud):
    """An account that is refused the AutoCook page misses nothing."""
    coordinator, _ = _with_recipes(cloud)
    coordinator._recipe_cache = {}
    cloud.get_autocook_programs = AsyncMock(return_value=None)

    assert await coordinator.async_refresh_recipe_cache() is True


@pytest.mark.asyncio
async def test_refresh_recipes_asks_for_everything_once(cloud):
    """Also when the airfryer is polled in the meantime."""
    coordinator, _ = _with_recipes(cloud)
    coordinator._state = MagicMock(properties={"airfryer": {"recipe_id": "0"}})
    coordinator.async_set_updated_data = MagicMock()

    def polled_before(answer):
        def answers(*_):
            coordinator._inject_recipe_name()
            return answer

        return AsyncMock(side_effect=answers)

    cloud.get_autocook_programs = polled_before({"2": "Salmon"})
    cloud.get_my_presets = polled_before(["new"])

    assert await coordinator.async_refresh_recipe_cache() is True
    await asyncio.gather(*coordinator._background_tasks)

    cloud.get_autocook_programs.assert_awaited_once()
    cloud.get_my_presets.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_poll_takes_over_from_an_aborted_press(cloud):
    coordinator, entry = _with_recipes(cloud)
    cloud.get_autocook_programs = AsyncMock(side_effect=asyncio.CancelledError)
    with pytest.raises(asyncio.CancelledError):
        await coordinator.async_refresh_recipe_cache()

    cloud.get_autocook_programs = AsyncMock(return_value={"2": "Salmon"})
    coordinator._state = MagicMock(properties={"airfryer": {"recipe_id": "0"}})
    coordinator.async_set_updated_data = MagicMock()
    coordinator._inject_recipe_name()
    await asyncio.gather(*coordinator._background_tasks)

    assert entry.data["recipe_cache"] == {"1": "Fries", "2": "Salmon"}
    assert entry.data["my_presets"] == ["new"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stored", "answers", "asked"),
    [
        ("", [["new"]], ["9"]),
        # Its id has changed since it was stored.
        ("7", [[], ["new"]], ["7", "9"]),
        ("7", [None, ["new"]], ["7", "9"]),
    ],
)
async def test_the_airfryer_is_looked_up_in_the_account(cloud, stored, answers, asked):
    coordinator, entry = _with_recipes(cloud)
    entry.data["appliance_id"] = stored
    cloud.get_appliances_via_homeid.return_value = [_listed("8", "y"), _listed("9")]
    cloud.get_my_presets = AsyncMock(side_effect=answers)

    assert await coordinator._populate_my_presets() is True

    requests = [one.args[1:] for one in cloud.get_my_presets.await_args_list]
    assert requests == [(appliance_id, "en") for appliance_id in asked]
    assert entry.data["appliance_id"] == "9"
    assert coordinator._my_presets == entry.data["my_presets"] == ["new"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "listed",
    [
        [_listed("9"), _listed("7")],
        # The account does not have the airfryer, or not its id.
        [_listed("8", "y")],
        [],
        [_listed(""), {"macAddress": "X"}],
        # Some accounts get that every time.
        CloudAuthError("HTTP 401"),
        CloudBackendError("HTTP 500"),
        TimeoutError(),
    ],
)
@pytest.mark.parametrize(("answer", "presets"), [([], []), (None, ["old"])])
async def test_the_stored_id_stays_when_there_is_no_other(
    cloud, listed, answer, presets
):
    coordinator, entry = _with_recipes(cloud)
    entry.data["my_presets_fetched"] = False
    cloud.get_appliances_via_homeid = AsyncMock(side_effect=[listed])
    cloud.get_my_presets = AsyncMock(return_value=answer)

    assert await coordinator._populate_my_presets() is (presets == [])

    cloud.get_my_presets.assert_awaited_once()
    assert entry.data["appliance_id"] == "7"
    assert coordinator._my_presets == entry.data["my_presets"] == presets
    assert entry.data["my_presets_fetched"] is True


@pytest.mark.asyncio
async def test_the_presets_are_stored_in_the_language_they_were_asked_in(cloud):
    """The language changes while the cloud is answering."""
    coordinator, entry = _with_recipes(cloud)

    def get_my_presets(*_):
        coordinator.hass.config.language = "nl"
        return ["new"]

    cloud.get_my_presets = AsyncMock(side_effect=get_my_presets)
    await coordinator._populate_my_presets()

    assert cloud.get_my_presets.await_args.args[2] == "en"
    assert entry.data["my_presets_language"] == "en"


@pytest.mark.asyncio
async def test_a_second_press_does_not_fail_the_first(cloud):
    """It asks for the names again while the first press waits for the presets."""
    coordinator, _ = _with_recipes(cloud)
    second = []

    async def get_my_presets(*_):
        if not second:
            second.append(None)
            cloud.get_autocook_programs.side_effect = CloudConnectionError("HTTP 503")
            second[0] = await coordinator.async_refresh_recipe_cache()
        return ["new"]

    cloud.get_my_presets = get_my_presets

    assert await coordinator.async_refresh_recipe_cache() is True
    assert second == [False]


@pytest.mark.asyncio
async def test_a_reload_during_refresh_recipes_fetches_for_itself(cloud):
    """The coordinator it builds has the old names and reads these flags."""
    coordinator, entry = _with_recipes(cloud, c1="Granola")
    seen = []

    async def refresh_tokens(*_):
        seen.append(dict(entry.data))
        raise CloudConnectionError("HTTP 503")

    cloud.refresh_tokens = refresh_tokens
    await coordinator.async_refresh_recipe_cache()

    assert seen[0]["recipe_cache"] == {"1": "Fries"}
    assert seen[0]["autocook_catalog_fetched"] is False
    assert seen[0]["my_presets_fetched"] is False


@pytest.mark.asyncio
async def test_an_empty_catalog_drops_no_programs(cloud):
    """The answer for an account without AutoCook."""
    coordinator, entry = _with_recipes(cloud, c1="Granola")
    cloud.get_autocook_programs = AsyncMock(return_value={})

    assert await coordinator.async_refresh_recipe_cache() is True

    assert coordinator._recipe_cache == entry.data["recipe_cache"] == {"1": "Fries"}


@pytest.mark.asyncio
async def test_the_catalog_drops_no_name_looked_up_since_the_press(cloud):
    coordinator, entry = _with_recipes(cloud, c1="Granola")

    async def get_autocook_programs(*_):
        coordinator._recipe_cache["c1"] = "Muesli"
        return {"2": "Salmon"}

    cloud.get_autocook_programs = get_autocook_programs

    assert await coordinator.async_refresh_recipe_cache() is True

    assert entry.data["recipe_cache"] == {"2": "Salmon", "c1": "Muesli"}


@pytest.mark.asyncio
async def test_only_refresh_recipes_drops_names_the_catalog_does_not_have(cloud):
    """The fetch in the background keeps the community recipes looked up so far."""
    coordinator, entry = _with_recipes(cloud, **{"3": "Bread", "c1": "Granola"})
    catalog = {"1": "Chips", "2": "Salmon"}
    cloud.get_autocook_programs = AsyncMock(return_value=catalog)

    assert await coordinator._populate_autocook_catalog() is True
    assert entry.data["recipe_cache"] == {**catalog, "3": "Bread", "c1": "Granola"}

    assert await coordinator.async_refresh_recipe_cache() is True
    assert entry.data["recipe_cache"] == catalog


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "names"),
    [("en", {"1": "Fries", "c1": "Granola"}), ("nl", {"1": "Friet", "c1": "Granola"})],
)
async def test_a_name_looked_up_does_not_stand_for_the_catalog(
    cloud, monkeypatch, language, names
):
    """The catalog cannot be fetched when the language changes, one name can."""
    coordinator, entry = _with_recipes(cloud)
    coordinator.hass.config.language = language
    cloud.get_autocook_programs = AsyncMock(side_effect=CloudConnectionError)
    cloud.get_recipe_name = AsyncMock(return_value="Granola")
    monkeypatch.setattr(coordinator_mod.asyncio, "sleep", AsyncMock())

    await coordinator._populate_autocook_catalog()
    await coordinator._fetch_and_inject_recipe("c1")
    await coordinator._recipe_cache_persist_task
    assert entry.data["recipe_cache"] == {"1": "Fries", "c1": "Granola"}

    # The cloud is back, and a poll asks for what is missing after a while.
    cloud.get_autocook_programs = AsyncMock(return_value={"1": "Friet"})
    airfryer = {"recipe_id": "1"}
    coordinator._state = MagicMock(properties={"airfryer": airfryer})
    coordinator.async_set_updated_data = MagicMock()
    coordinator._inject_recipe_name()
    assert not coordinator._catalog_fetch_running
    coordinator._catalog_retry_after = 0
    coordinator._inject_recipe_name()
    await asyncio.gather(*coordinator._background_tasks)
    assert entry.data["recipe_cache"] == names
    assert airfryer["recipeName"] == names["1"]


@pytest.mark.asyncio
async def test_the_catalog_is_stored_in_the_language_it_was_asked_in(cloud):
    """The language changes while the cloud is answering."""
    coordinator, entry = _with_recipes(cloud)

    async def get_autocook_programs(_token, _language):
        coordinator.hass.config.language = "nl"
        return {"1": "Fries"}

    cloud.get_autocook_programs = get_autocook_programs
    await coordinator._populate_autocook_catalog()

    assert entry.data["recipe_language"] == "en"
    assert not coordinator._catalog_fresh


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
