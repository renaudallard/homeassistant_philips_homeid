"""Tests for confirming a FUSION airfryer start, pause and stop."""

import asyncio

import pytest

from custom_components.philips_homeid import coordinator as coordinator_module
from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.local_models import PORT_AIRFRYER, PORT_VENUSAF


class _Hass:
    async def async_add_executor_job(self, func, *args):
        return func(*args)


class _Mqtt:
    def __init__(self, fryer):
        self._fryer = fryer
        self.reads = 0

    def refresh_port_data(self):
        self.reads += 1
        if self._fryer.applied_on_read:
            self._fryer.status = self._fryer.written


class _Fryer:
    """Runs the real status write and confirmation against a fake appliance."""

    async_airfryer_start = PhilipsHomeIDCoordinator.async_airfryer_start
    async_airfryer_pause = PhilipsHomeIDCoordinator.async_airfryer_pause
    async_airfryer_stop = PhilipsHomeIDCoordinator.async_airfryer_stop
    _fusion_airfryer_set_status = PhilipsHomeIDCoordinator._fusion_airfryer_set_status
    _wait_for_status = PhilipsHomeIDCoordinator._wait_for_status

    def __init__(
        self,
        status,
        *,
        port=PORT_AIRFRYER,
        applies=True,
        accepted=True,
        lands_in=None,
    ):
        self._is_fusion = True
        self._port = port
        self.status = status
        self.written = None
        # Whether the write changes the status at once, as a push would.
        self._applies = applies
        # Whether a later port read shows it, as when the push was lost.
        self.applied_on_read = False
        self._accepted = accepted
        # The status the write leaves, when not the one written.
        self._lands_in = lands_in
        self.hass = _Hass()
        self.mqtt_client = _Mqtt(self)
        self.sent = []

    def airfryer_style_port(self):
        return self._port

    def _get_airfryer_status(self):
        return self.status

    async def _ensure_fusion_control_port(self):
        return True

    async def _mqtt_command(self, port, props):
        self.sent.append((port, props))
        self.written = props["status"]
        if self._accepted and self._applies:
            self.status = self._lands_in or props["status"]
        return self._accepted


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(coordinator_module, "_STATUS_CONFIRM_TIMEOUT", 1.0)
    monkeypatch.setattr(coordinator_module, "_STATUS_CONFIRM_READ_INTERVAL", 0.2)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "before", "after"),
    [
        ("async_airfryer_start", "setting", "cooking"),
        ("async_airfryer_pause", "cooking", "pause"),
        ("async_airfryer_stop", "cooking", "standby"),
    ],
)
async def test_a_reported_status_confirms_the_command(command, before, after):
    fryer = _Fryer(before)

    assert await getattr(fryer, command)() is True
    assert fryer.sent == [("control", {"status": after})]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "before"),
    [
        ("async_airfryer_start", "setting"),
        ("async_airfryer_pause", "cooking"),
        ("async_airfryer_stop", "cooking"),
    ],
)
async def test_a_write_the_appliance_ignored_fails(command, before):
    """An acknowledged write that changes nothing no longer reads as done."""
    fryer = _Fryer(before, applies=False)

    assert await getattr(fryer, command)() is False
    assert fryer.status == before
    # The ports were read again while waiting, in case a push was lost.
    assert fryer.mqtt_client.reads >= 1


@pytest.mark.asyncio
async def test_a_lost_push_is_made_up_for_by_reading_again():
    fryer = _Fryer("cooking", applies=False)
    fryer.applied_on_read = True

    assert await fryer.async_airfryer_stop() is True
    assert fryer.status == "standby"


@pytest.mark.asyncio
async def test_a_refused_write_fails_without_waiting():
    fryer = _Fryer("cooking", accepted=False)

    assert await fryer.async_airfryer_stop() is False
    assert fryer.mqtt_client.reads == 0


@pytest.mark.asyncio
async def test_a_venus_is_not_waited_on():
    """Its status flow differs, so it keeps the earlier behaviour."""
    fryer = _Fryer("cooking", port=PORT_VENUSAF, applies=False)

    assert await fryer.async_airfryer_pause() is True
    assert fryer.mqtt_client.reads == 0


@pytest.mark.asyncio
async def test_a_stop_that_lands_in_idle_is_a_stop():
    """A standby write was followed by idle on an HD9280 (issue #34)."""
    fryer = _Fryer("cooking", lands_in="idle")

    assert await fryer.async_airfryer_stop() is True


@pytest.mark.asyncio
async def test_a_stop_that_leaves_the_cook_paused_fails():
    fryer = _Fryer("cooking", lands_in="pause")

    assert await fryer.async_airfryer_stop() is False


@pytest.mark.asyncio
async def test_other_waits_do_not_read_the_ports():
    """Only the status confirmation asks for reads; the wake and setting
    waits keep their earlier behaviour."""
    fryer = _Fryer("standby")

    assert await fryer._wait_for_status("idle", timeout=0.5) is False
    assert fryer.mqtt_client.reads == 0


@pytest.mark.asyncio
async def test_a_status_reported_as_the_wait_runs_out_counts():
    """The push can land during the last sleep, after the last check."""
    loop = asyncio.get_running_loop()
    fryer = _Fryer("setting")
    flip_at = loop.time() + 0.5

    def status():
        return "cooking" if loop.time() >= flip_at else "setting"

    fryer._get_airfryer_status = status

    assert await fryer._wait_for_status("cooking", timeout=0.5) is True
