"""Tests for the Recipe sensor, which has to outlive the recipe."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.philips_homeid import sensor
from custom_components.philips_homeid.const import DOMAIN
from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.local_models import (
    LocalDeviceInfo,
    LocalDeviceState,
)


class _Airfryer:
    """A coordinator with the real sensor platform, and an airfryer to report to it."""

    def __init__(self, over_cloud, token="T0"):
        self.entry = MagicMock(
            entry_id="e",
            options={},
            data={
                "cloud_refresh_token": token,
                "recipe_cache": {"1": "Fries"},
                "recipe_language": "en",
                "autocook_catalog_fetched": True,
                "my_presets_language": "en",
                "my_presets_fetched": True,
            },
        )
        hass = MagicMock()
        hass.config.language = "en"
        self.coordinator = PhilipsHomeIDCoordinator(
            hass,
            MagicMock(),
            LocalDeviceInfo("192.0.2.1", cpp_id="aabb", model_name="HD9285/00"),
            self.entry,
            MagicMock() if over_cloud else None,
        )
        # A push can lead to requests that are not the point here.
        self.coordinator._maybe_fetch_ota_jobs = MagicMock()
        self.coordinator._maybe_refresh_mqtt_token = MagicMock()
        self.coordinator._maybe_request_ncp_ports = MagicMock()
        hass.data = {DOMAIN: {"e": self.coordinator}}
        self.hass, self.entities = hass, []

    async def report(self, **airfryer):
        """Have the airfryer say something, when polled or by itself."""
        coordinator = self.coordinator
        state = LocalDeviceState(
            coordinator.device_info, properties={"airfryer": airfryer}
        )
        if coordinator.mqtt_client:
            coordinator.update_from_mqtt(state)
        else:
            coordinator.api = SimpleNamespace(
                get_full_state=AsyncMock(return_value=state)
            )
            await coordinator._async_update_data_local()

    async def set_up_sensors(self):
        await sensor.async_setup_entry(self.hass, self.entry, self.entities.extend)

    @property
    def recipes(self):
        """What the Recipe sensors say, none when there is no such sensor."""
        return [
            one.native_value
            for one in self.entities
            if one.entity_description.key == "airfryer_recipe_name"
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("over_cloud", [False, True])
async def test_the_sensor_is_there_while_nothing_is_cooked(over_cloud):
    airfryer = _Airfryer(over_cloud)
    await airfryer.report(status="standby", recipe_id="")
    # A start removes what the airfryer does not report, going by this.
    assert airfryer.coordinator.has_property("recipeName", "airfryer")

    await airfryer.set_up_sensors()
    assert airfryer.recipes == [None]

    await airfryer.report(status="cooking", recipe_id="1")
    assert airfryer.recipes == ["Fries"]

    await airfryer.report(status="standby", recipe_id="")
    assert airfryer.recipes == [None]


@pytest.mark.asyncio
@pytest.mark.parametrize("over_cloud", [False, True])
async def test_the_sensor_comes_with_the_first_report(over_cloud):
    """The airfryer was off when Home Assistant started."""
    airfryer = _Airfryer(over_cloud)
    await airfryer.set_up_sensors()
    assert airfryer.recipes == []

    await airfryer.report(status="standby", recipe_id="")
    await airfryer.report(status="cooking", recipe_id="1")
    assert airfryer.recipes == ["Fries"]


@pytest.mark.asyncio
async def test_no_sensor_without_a_cloud_login():
    """There is nobody to ask for a name."""
    airfryer = _Airfryer(over_cloud=False, token="")
    await airfryer.report(status="standby", recipe_id="")
    assert not airfryer.coordinator.has_property("recipeName", "airfryer")
