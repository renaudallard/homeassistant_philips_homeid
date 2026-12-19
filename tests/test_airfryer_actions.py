"""Tests for the start_cooking and add_cooking_time actions and the finish time."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.philips_homeid import services
from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator


class _Fryer:
    """Runs the real cook, add time and finish time logic on recorded calls."""

    async_airfryer_cook = PhilipsHomeIDCoordinator.async_airfryer_cook
    async_airfryer_add_time = PhilipsHomeIDCoordinator.async_airfryer_add_time
    airfryer_finish_time = PhilipsHomeIDCoordinator.airfryer_finish_time
    _update_finish_time = PhilipsHomeIDCoordinator._update_finish_time
    _get_airfryer_status = PhilipsHomeIDCoordinator._get_airfryer_status
    is_airfryer_cooking = PhilipsHomeIDCoordinator.is_airfryer_cooking

    def __init__(self, fusion=True, settings_ok=True, reaches_setting=True, **airfryer):
        self._is_fusion = fusion
        self._fusion_setting_status = "setting"
        self._state = SimpleNamespace(properties={"airfryer": airfryer})
        self._finish_time = None
        self._settings_ok = settings_ok
        self._reaches_setting = reaches_setting
        self.calls = []

    async def async_airfryer_set_settings(self, **kwargs):
        self.calls.append(("settings", kwargs))
        return self._settings_ok

    async def _wait_for_status(self, target, timeout=10):
        self.calls.append(("wait", target))
        return self._reaches_setting

    async def async_refresh(self):
        self.calls.append(("refresh",))

    async def async_airfryer_start(self):
        self.calls.append(("start",))
        return True

    async def async_airfryer_update_settings(self, **kwargs):
        self.calls.append(("update", kwargs))
        return True


@pytest.mark.asyncio
async def test_cook_sets_waits_for_the_settings_then_starts():
    fryer = _Fryer(status="standby")

    assert await fryer.async_airfryer_cook(180, 900) is True
    assert fryer.calls == [
        ("settings", {"temp": 180, "time_seconds": 900}),
        ("wait", "setting"),
        ("start",),
    ]


@pytest.mark.asyncio
async def test_a_local_cook_reads_the_settings_back_before_starting():
    """The local start sends the temperature and time it last read."""
    fryer = _Fryer(fusion=False, status="standby")

    assert await fryer.async_airfryer_cook(180, 900) is True
    assert fryer.calls[1:] == [("refresh",), ("start",)]


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs", [{"settings_ok": False}, {"reaches_setting": False}])
async def test_cook_does_not_start_on_settings_that_did_not_take(kwargs):
    fryer = _Fryer(status="standby", **kwargs)

    assert await fryer.async_airfryer_cook(180, 900) is False
    assert ("start",) not in fryer.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["cooking", "pause"])
async def test_cook_is_refused_while_a_cook_runs(status):
    """Setting values mid-cook would take the running cook back to setting."""
    fryer = _Fryer(status=status)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_cook(180, 900)

    assert err.value.translation_key == "airfryer_already_cooking"
    assert fryer.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("seconds", "total"), [(300, 1500), (-300, 900)])
async def test_add_time_writes_the_new_total(seconds, total):
    fryer = _Fryer(status="cooking", time=1200, cur_time=600)

    assert await fryer.async_airfryer_add_time(seconds) is True
    assert fryer.calls == [("update", {"time_seconds": total})]


@pytest.mark.asyncio
async def test_add_time_works_on_a_paused_cook():
    fryer = _Fryer(status="pause", time=1200, cur_time=600)

    assert await fryer.async_airfryer_add_time(60) is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "airfryer",
    [
        {"status": "standby", "time": 1200, "cur_time": 600},
        # Nothing to add to without the times.
        {"status": "cooking"},
    ],
)
async def test_add_time_needs_a_running_cook(airfryer):
    fryer = _Fryer(**airfryer)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_add_time(300)

    assert err.value.translation_key == "airfryer_not_cooking"
    assert fryer.calls == []


@pytest.mark.asyncio
async def test_add_time_keeps_at_least_a_minute():
    fryer = _Fryer(status="cooking", time=1200, cur_time=100)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_add_time(-60)

    assert err.value.translation_key == "airfryer_time_too_short"


def test_finish_time_follows_the_countdown():
    fryer = _Fryer(status="cooking")
    before = dt_util.utcnow()

    fryer._update_finish_time(600)

    finish = fryer.airfryer_finish_time
    assert before + timedelta(seconds=599) <= finish
    assert finish <= dt_util.utcnow() + timedelta(seconds=600)


def test_finish_time_ignores_small_drift():
    """It would otherwise change with every second the appliance reports."""
    fryer = _Fryer(status="cooking")
    fryer._update_finish_time(600)
    first = fryer.airfryer_finish_time

    fryer._update_finish_time(590)
    assert fryer.airfryer_finish_time == first

    # A cook lengthened by five minutes moves it.
    fryer._update_finish_time(890)
    assert fryer.airfryer_finish_time - first >= timedelta(minutes=4)


@pytest.mark.parametrize("status", ["pause", "standby", "setting"])
def test_no_finish_time_unless_cooking(status):
    fryer = _Fryer(status=status)
    fryer._update_finish_time(600)

    assert fryer.airfryer_finish_time is None


def test_an_unreadable_countdown_clears_the_finish_time():
    fryer = _Fryer(status="cooking")
    fryer._update_finish_time(600)

    fryer._update_finish_time(None)

    assert fryer.airfryer_finish_time is None


@pytest.mark.parametrize(
    "duration", ["00:15:00", {"minutes": 15}, {"hours": 0, "minutes": 15}]
)
def test_start_cooking_takes_a_duration(duration):
    data = services.START_COOKING_SCHEMA(
        {"device_id": "x", "temperature": "180", "duration": duration}
    )

    assert data["temperature"] == 180
    assert data["duration"] == timedelta(minutes=15)


@pytest.mark.parametrize("duration", ["00:00:30", "25:00:00", "-00:05:00"])
def test_start_cooking_refuses_an_unusable_duration(duration):
    with pytest.raises(vol.Invalid):
        services.START_COOKING_SCHEMA(
            {"device_id": "x", "temperature": 180, "duration": duration}
        )


def test_add_cooking_time_takes_a_negative_duration():
    data = services.ADD_COOKING_TIME_SCHEMA(
        {"device_id": "x", "duration": {"minutes": -5}}
    )

    assert data["duration"] == timedelta(minutes=-5)


class _Coordinator:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def async_airfryer_cook(self, temp, seconds):
        self.calls.append(("cook", temp, seconds))
        return self.result

    async def async_airfryer_add_time(self, seconds):
        self.calls.append(("add", seconds))
        return self.result


def _call(**data):
    return SimpleNamespace(hass=None, data={"device_id": "x", **data})


@pytest.mark.asyncio
async def test_the_actions_pass_seconds_on(monkeypatch):
    coordinator = _Coordinator(True)
    monkeypatch.setattr(services, "_airfryer_coordinator", lambda *_: coordinator)

    await services._async_start_cooking(
        _call(temperature=180, duration=timedelta(minutes=15))
    )
    await services._async_add_cooking_time(_call(duration=timedelta(minutes=-5)))

    assert coordinator.calls == [("cook", 180, 900), ("add", -300)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "data"),
    [
        (
            "_async_start_cooking",
            {"temperature": 180, "duration": timedelta(minutes=15)},
        ),
        ("_async_add_cooking_time", {"duration": timedelta(minutes=5)}),
    ],
)
async def test_an_action_the_airfryer_did_not_take_raises(monkeypatch, action, data):
    monkeypatch.setattr(
        services, "_airfryer_coordinator", lambda *_: _Coordinator(False)
    )

    with pytest.raises(HomeAssistantError) as err:
        await getattr(services, action)(_call(**data))

    assert err.value.translation_key == "airfryer_command_failed"
