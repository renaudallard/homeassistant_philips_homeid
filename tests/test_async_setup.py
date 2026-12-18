"""Tests for the actions async_setup registers.

Nothing else calls async_setup, so an action dropped from it would pass
every other test while Home Assistant refused to run it.
"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from homeassistant.util.yaml import load_yaml

from custom_components.philips_homeid import async_setup
from custom_components.philips_homeid.const import DOMAIN


class _Services:
    """The part of Home Assistant's service registry the actions use."""

    def __init__(self):
        self.registered = []

    def has_service(self, domain, service):
        return (domain, service) in self.registered

    def async_register(self, domain, service, handler, *args, **kwargs):
        self.registered.append((domain, service))


@pytest.mark.asyncio
async def test_setup_registers_every_action():
    """The brew, meal and cooking actions, each once, and nothing else."""
    hass = MagicMock()
    hass.services = _Services()

    assert await async_setup(hass, {})

    assert sorted(hass.services.registered) == [
        (DOMAIN, "add_cooking_time"),
        (DOMAIN, "add_feeder_meal"),
        (DOMAIN, "brew_custom"),
        (DOMAIN, "delete_feeder_meal"),
        (DOMAIN, "edit_feeder_meal"),
        (DOMAIN, "start_cooking"),
    ]


@pytest.mark.asyncio
async def test_setup_registers_what_services_yaml_declares():
    """An action declared in services.yaml must also be registered."""
    hass = MagicMock()
    hass.services = _Services()
    services = load_yaml(
        Path(__file__).parent.parent
        / "custom_components"
        / "philips_homeid"
        / "services.yaml"
    )

    await async_setup(hass, {})

    assert {service for _, service in hass.services.registered} == set(services)
