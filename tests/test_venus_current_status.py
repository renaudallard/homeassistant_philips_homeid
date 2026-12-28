"""Tests for commands that depend on what a local Venus holds right now."""

from types import SimpleNamespace

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.local_api import PhilipsLocalAPI
from custom_components.philips_homeid.local_models import (
    PORT_AIRFRYER,
    PORT_VENUSAF,
    LocalDeviceInfo,
)


class _Fryer:
    """Runs the real commands on an appliance that records its requests."""

    async_airfryer_start = PhilipsHomeIDCoordinator.async_airfryer_start
    async_airfryer_cook = PhilipsHomeIDCoordinator.async_airfryer_cook
    async_apply_my_preset = PhilipsHomeIDCoordinator.async_apply_my_preset
    async_airfryer_set_settings = PhilipsHomeIDCoordinator.async_airfryer_set_settings
    async_airfryer_update_settings = (
        PhilipsHomeIDCoordinator.async_airfryer_update_settings
    )
    _airfryer_now = PhilipsHomeIDCoordinator._airfryer_now
    _airfryer_unless_edited = PhilipsHomeIDCoordinator._airfryer_unless_edited
    _get_airfryer_status = PhilipsHomeIDCoordinator._get_airfryer_status
    _current_raw_temp_unit = PhilipsHomeIDCoordinator._current_raw_temp_unit
    _fusion_control_has_temp_unit = (
        PhilipsHomeIDCoordinator._fusion_control_has_temp_unit
    )
    _is_airfryer_paused = PhilipsHomeIDCoordinator._is_airfryer_paused
    is_airfryer_cooking = PhilipsHomeIDCoordinator.is_airfryer_cooking
    airfryer_style_port = PhilipsHomeIDCoordinator.airfryer_style_port
    airfryer_temperature_unit = PhilipsHomeIDCoordinator.airfryer_temperature_unit
    celsius_bound_in_device_unit = PhilipsHomeIDCoordinator.celsius_bound_in_device_unit
    _fusion_setting_status = "precook"
    _preheat_enabled = False
    mqtt_client = None

    def __init__(self, polled, now=None, port=PORT_VENUSAF, fusion=False, **holds):
        """polled is the status last read, now the one the appliance is in, and
        holds the other values it has.
        """
        self._is_fusion = fusion
        self.device_info = LocalDeviceInfo(ip_address="192.0.2.10", cpp_id="aabb")
        self.device_info.airfryer_port = port
        self._state = SimpleNamespace(properties={"airfryer": {"status": polled}})
        self.api = PhilipsLocalAPI()
        self.api._request = self._request
        self._holds = {"status": now, **holds} if now else None
        self.reads = 0
        self.sent = []

    async def _request(self, device, port, method="GET", data=None, **kwargs):
        if method == "GET":
            self.reads += 1
            return self._holds and dict(self._holds)
        self.sent.append(data)
        return {"ok": True}

    async def _mqtt_command(self, port, props):
        self.sent.append(props)
        return True

    async def async_request_refresh(self):
        pass

    def my_preset_options(self):
        return {"Fries": {"temp": 180, "time": 900, "short_id": "abc"}}


@pytest.mark.asyncio
async def test_a_start_keeps_what_was_set_since_the_poll():
    """The start writes the temperature and time, and a script can set them
    and start faster than the next poll.
    """
    fryer = _Fryer("precook", now="precook", temp=200, total_time=300)
    fryer._state.properties["airfryer"].update(temp=180, time=900)

    assert await fryer.async_airfryer_start() is True

    assert fryer.sent[1:] == [{"temp": 200, "total_time": 300}, {"status": "cooking"}]


@pytest.mark.asyncio
async def test_a_start_fails_on_an_airfryer_that_does_not_answer(caplog):
    fryer = _Fryer("precook")

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_start()

    assert err.value.translation_key == "command_failed"
    assert "192.0.2.10 gave no status, command not sent" in caplog.text
    assert fryer.sent == []


@pytest.mark.asyncio
async def test_a_spectre_start_reads_nothing_first():
    fryer = _Fryer("idle", now="idle", port=PORT_AIRFRYER)

    assert await fryer.async_airfryer_start() is True

    assert fryer.sent == [{"status": "cooking"}]
    assert fryer.reads == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flag", "settings"),
    [
        (True, {"temp": 200, "temp_probe": 65}),
        (False, {"temp": 200, "total_time": 300}),
    ],
)
async def test_a_start_keeps_a_probe_cook_and_a_manual_one(flag, settings):
    """In the app a probe cook has a target and no time. The last poll can
    predate the target.
    """
    fryer = _Fryer(
        "precook",
        now="precook",
        temp=200,
        total_time=300,
        temp_probe=65,
        probe_required=flag,
    )
    fryer._state.properties["airfryer"]["probe_required"] = not flag

    assert await fryer.async_airfryer_start() is True

    assert fryer.sent == [
        {"status": "precook", "method": 0, "probe_required": flag},
        settings,
        {"status": "cooking"},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"temp": 200}, {"time_seconds": 300}])
@pytest.mark.parametrize("polled", ["parasetting", "mainmenu", "cooking"])
async def test_a_change_is_refused_while_the_screen_is_in_use(polled, change):
    """The last poll can predate the screen being opened."""
    fryer = _Fryer(polled, now="parasetting")

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_update_settings(**change)

    assert err.value.translation_key == "airfryer_being_edited"
    assert fryer.sent == []


@pytest.mark.asyncio
async def test_a_change_goes_out_once_the_screen_was_left():
    """The last poll may still say parasetting."""
    fryer = _Fryer("parasetting", now="precook")

    assert await fryer.async_airfryer_update_settings(time_seconds=300) is True

    assert [data["total_time"] for data in fryer.sent] == [300]


@pytest.mark.asyncio
async def test_a_change_fails_on_an_airfryer_that_does_not_answer():
    """Its status is unknown, and the write would only wait out a timeout too."""
    fryer = _Fryer("precook")

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_update_settings(time_seconds=300)

    assert err.value.translation_key == "command_failed"
    assert fryer.sent == []


@pytest.mark.asyncio
async def test_a_spectre_is_not_read_first():
    fryer = _Fryer("idle", now="idle", port=PORT_AIRFRYER)

    assert await fryer.async_airfryer_update_settings(temp=200) is True

    assert fryer.reads == 0


@pytest.mark.asyncio
async def test_a_fusion_venus_goes_by_the_status_it_pushed():
    fryer = _Fryer("parasetting", fusion=True)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_update_settings(temp=200)

    assert err.value.translation_key == "airfryer_being_edited"
    assert fryer.sent == []
    assert fryer.reads == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("fusion", [False, True])
async def test_a_cook_is_not_started_on_settings_it_would_not_take(fusion):
    """The start would run on whatever the airfryer's screen shows."""
    fryer = _Fryer("parasetting", now="parasetting", fusion=fusion)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_cook(180, 900)

    assert err.value.translation_key == "airfryer_being_edited"
    assert fryer.sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("fusion", [False, True])
async def test_a_probe_target_is_refused_as_well(fusion):
    fryer = _Fryer("parasetting", now="parasetting", fusion=fusion)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_set_settings(probe_temp=65)

    assert err.value.translation_key == "airfryer_being_edited"
    assert fryer.sent == []


@pytest.mark.asyncio
async def test_the_air_speed_is_still_sent():
    """An HD9880 took a new air speed in parasetting."""
    fryer = _Fryer("parasetting", now="parasetting")

    assert await fryer.async_airfryer_set_settings(airspeed=1) is True

    assert fryer.sent == [{"status": "setting", "airspeed": 1, "temp_unit": False}]


@pytest.mark.asyncio
@pytest.mark.parametrize("fusion", [False, True])
async def test_a_preset_is_refused_like_the_values_it_carries(fusion):
    fryer = _Fryer("parasetting", now="parasetting", fusion=fusion)

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_apply_my_preset("Fries")

    assert err.value.translation_key == "airfryer_being_edited"
    assert fryer.sent == []
