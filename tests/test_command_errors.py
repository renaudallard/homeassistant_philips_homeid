"""Tests for commands that fail being reported instead of passing silently."""

from types import SimpleNamespace

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.philips_homeid.button import PhilipsHomeIDButton
from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.number import PhilipsHomeIDNumber


def _entity(result):
    """An entity stub whose command returns result."""
    calls = []

    async def command(coordinator, *args):
        calls.append(args)
        return result

    return SimpleNamespace(
        coordinator=object(),
        entity_description=SimpleNamespace(press_fn=command, set_fn=command),
        calls=calls,
    )


@pytest.mark.asyncio
async def test_a_failed_press_raises():
    entity = _entity(False)

    with pytest.raises(HomeAssistantError) as err:
        await PhilipsHomeIDButton.async_press(entity)

    assert err.value.translation_key == "command_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [True, None])
async def test_a_press_that_did_not_fail_does_not_raise(result):
    """Only an explicit False is a failure; a command returning None is not."""
    entity = _entity(result)

    await PhilipsHomeIDButton.async_press(entity)

    assert entity.calls == [()]


@pytest.mark.asyncio
async def test_a_failed_number_write_raises():
    entity = _entity(False)

    with pytest.raises(HomeAssistantError) as err:
        await PhilipsHomeIDNumber.async_set_native_value(entity, 180)

    assert err.value.translation_key == "command_failed"


@pytest.mark.asyncio
async def test_a_number_write_that_went_through_does_not_raise():
    entity = _entity(True)

    await PhilipsHomeIDNumber.async_set_native_value(entity, 180)

    assert entity.calls == [(180,)]


class _Fryer:
    """Runs the real airfryer start and records what it would publish."""

    async_airfryer_start = PhilipsHomeIDCoordinator.async_airfryer_start
    _airfryer_drawer_open = PhilipsHomeIDCoordinator._airfryer_drawer_open

    def __init__(self, airfryer):
        self._is_fusion = True
        self._state = SimpleNamespace(properties={"airfryer": airfryer})
        self.sent = []

    async def _ensure_fusion_control_port(self):
        return True

    async def _mqtt_command(self, port, props):
        self.sent.append((port, props))
        return True

    async def _fusion_airfryer_set_status(self, status):
        # A plain write, for a start that writes its status through this.
        return await self._mqtt_command("control", {"status": status})


@pytest.mark.asyncio
async def test_start_is_refused_with_the_drawer_open():
    fryer = _Fryer({"status": "setting", "drawer_open": True})

    with pytest.raises(HomeAssistantError) as err:
        await fryer.async_airfryer_start()

    assert err.value.translation_key == "airfryer_drawer_open"
    assert fryer.sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "airfryer",
    [
        {"status": "setting", "drawer_open": False},
        # Not reported, as on models without the flag.
        {"status": "setting"},
        # A dual basket model can cook with one of its drawers open.
        {"status": "setting", "drawer_open_l": True, "drawer_open_r": False},
    ],
)
async def test_start_goes_ahead_otherwise(airfryer):
    fryer = _Fryer(airfryer)

    assert await fryer.async_airfryer_start() is True
    assert fryer.sent == [("control", {"status": "cooking"})]
