# Copyright (c) 2025, Renaud Allard <renaud@allard.it>
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.
"""Actions (services) of the Philips HomeID integration."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .const import AIRFRYER_ACTION_TIME_MAX_HOURS, DOMAIN
from .rita_custom_brew import SHOT_MODES, RitaCustomBrewError, build_custom_brew

if TYPE_CHECKING:
    from .coordinator import PhilipsHomeIDCoordinator

SERVICE_BREW_CUSTOM = "brew_custom"
SERVICE_START_COOKING = "start_cooking"
SERVICE_ADD_COOKING_TIME = "add_cooking_time"

ATTR_DEVICE_ID = "device_id"
ATTR_DRINK = "drink"
ATTR_COFFEE_ML = "coffee_ml"
ATTR_MILK_ML = "milk_ml"
ATTR_WATER_ML = "water_ml"
ATTR_STRENGTH = "strength"
ATTR_TEMPERATURE = "temperature"
ATTR_SHOT = "shot"
ATTR_PRE_GROUND = "pre_ground"
ATTR_PROFILE = "profile"
ATTR_DURATION = "duration"

_VOLUME = vol.All(vol.Coerce(int), vol.Range(min=1, max=1000))

BREW_CUSTOM_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Required(ATTR_DRINK): vol.All(vol.Coerce(str), cv.string),
        vol.Optional(ATTR_COFFEE_ML): _VOLUME,
        vol.Optional(ATTR_MILK_ML): _VOLUME,
        vol.Optional(ATTR_WATER_ML): _VOLUME,
        vol.Optional(ATTR_STRENGTH): vol.All(vol.Coerce(int), vol.Range(min=1, max=7)),
        vol.Optional(ATTR_TEMPERATURE): vol.In(["low", "medium", "high"]),
        vol.Optional(ATTR_SHOT): vol.In(list(SHOT_MODES)),
        vol.Optional(ATTR_PRE_GROUND, default=False): cv.boolean,
        vol.Optional(ATTR_PROFILE): vol.All(vol.Coerce(int), vol.Range(min=0, max=7)),
    }
)


START_COOKING_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        # In the unit the appliance shows, so its range is checked once
        # that unit is known.
        vol.Required(ATTR_TEMPERATURE): vol.Coerce(int),
        vol.Required(ATTR_DURATION): vol.All(
            cv.time_period,
            vol.Range(
                min=timedelta(minutes=1),
                max=timedelta(hours=AIRFRYER_ACTION_TIME_MAX_HOURS),
            ),
        ),
    }
)

ADD_COOKING_TIME_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        # Negative shortens the cook. The new total is checked once the
        # running cook's time is known.
        vol.Required(ATTR_DURATION): vol.All(
            cv.time_period,
            vol.Range(
                min=timedelta(hours=-AIRFRYER_ACTION_TIME_MAX_HOURS),
                max=timedelta(hours=AIRFRYER_ACTION_TIME_MAX_HOURS),
            ),
        ),
    }
)


def _device_coordinator(
    hass: HomeAssistant,
    device_id: str,
    accept: Callable[[PhilipsHomeIDCoordinator, str], bool],
    error_key: str,
) -> PhilipsHomeIDCoordinator:
    """Return the coordinator of a device that accept takes, by device id.

    accept gets the coordinator and its device type.
    """
    from .coordinator import PhilipsHomeIDCoordinator
    from .sensor import get_device_type

    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
            translation_placeholders={"device_id": device_id},
        )
    coordinators = hass.data.get(DOMAIN, {})
    for entry_id in device.config_entries:
        coordinator = coordinators.get(entry_id)
        # Pet feeder entries keep a different coordinator in the same dict.
        if not isinstance(coordinator, PhilipsHomeIDCoordinator):
            continue
        model = coordinator.device_info.model_name or ""
        if accept(coordinator, get_device_type(model)):
            return coordinator
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=error_key,
        translation_placeholders={"device": device.name_by_user or device.name or ""},
    )


def _airfryer_coordinator(
    hass: HomeAssistant, device_id: str
) -> PhilipsHomeIDCoordinator:
    """Return the coordinator of an airfryer by device id."""
    return _device_coordinator(
        hass,
        device_id,
        lambda _, device_type: device_type in ("airfryer", "multicooker"),
        "not_airfryer",
    )


def _command_failed() -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key="command_failed"
    )


async def _async_start_cooking(call: ServiceCall) -> None:
    """Start an airfryer cook at a temperature for a duration."""
    coordinator = _airfryer_coordinator(call.hass, call.data[ATTR_DEVICE_ID])
    seconds = int(call.data[ATTR_DURATION].total_seconds())
    if not await coordinator.async_airfryer_cook(call.data[ATTR_TEMPERATURE], seconds):
        raise _command_failed()


async def _async_add_cooking_time(call: ServiceCall) -> None:
    """Lengthen or shorten the running airfryer cook."""
    coordinator = _airfryer_coordinator(call.hass, call.data[ATTR_DEVICE_ID])
    seconds = int(call.data[ATTR_DURATION].total_seconds())
    if not await coordinator.async_airfryer_add_time(seconds):
        raise _command_failed()


def _rita_coordinator(hass: HomeAssistant, device_id: str) -> PhilipsHomeIDCoordinator:
    """Return the coordinator of a Rita espresso machine by device id."""
    return _device_coordinator(
        hass,
        device_id,
        lambda coordinator, device_type: (
            device_type == "espresso" and coordinator.mqtt_client is not None
        ),
        "not_rita_machine",
    )


async def _async_brew_custom(call: ServiceCall) -> None:
    """Brew a drink with the given settings on a Rita espresso machine."""
    coordinator = _rita_coordinator(call.hass, call.data[ATTR_DEVICE_ID])
    if not coordinator.rita_drink_specs_loaded:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=(
                "rita_catalog_empty"
                if coordinator.rita_drink_specs_missing
                else "rita_catalog_not_loaded"
            ),
        )
    drink = call.data[ATTR_DRINK]
    spec = coordinator.rita_drink_spec(drink)
    if spec is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="rita_unknown_drink",
            translation_placeholders={"drink": str(drink)},
        )
    temperature = call.data.get(ATTR_TEMPERATURE)
    try:
        blob = build_custom_brew(
            spec,
            coffee_ml=call.data.get(ATTR_COFFEE_ML),
            milk_ml=call.data.get(ATTR_MILK_ML),
            water_ml=call.data.get(ATTR_WATER_ML),
            strength=call.data.get(ATTR_STRENGTH),
            temperature=temperature.upper() if temperature else None,
            shot=call.data.get(ATTR_SHOT),
            pre_ground=call.data[ATTR_PRE_GROUND],
        )
    except RitaCustomBrewError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=err.translation_key,
            translation_placeholders=err.placeholders,
        ) from err
    result = await coordinator.async_rita_brew_custom(blob, call.data.get(ATTR_PROFILE))
    if result is None:
        return
    if result == coordinator.RITA_BREW_NOT_SENT:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="rita_brew_failed",
            translation_placeholders={"drink": spec.name},
        )
    from .sensor_descriptions import _RITA_CONTROL_STATUS

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="rita_brew_refused",
        translation_placeholders={
            "drink": spec.name,
            "reason": _RITA_CONTROL_STATUS.get(result, str(result)).replace("_", " "),
        },
    )


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    if hass.services.has_service(DOMAIN, SERVICE_BREW_CUSTOM):
        return
    hass.services.async_register(
        DOMAIN, SERVICE_BREW_CUSTOM, _async_brew_custom, schema=BREW_CUSTOM_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_START_COOKING,
        _async_start_cooking,
        schema=START_COOKING_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_COOKING_TIME,
        _async_add_cooking_time,
        schema=ADD_COOKING_TIME_SCHEMA,
    )
