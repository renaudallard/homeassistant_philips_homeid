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
"""Build a one-off Rita brew from the drink catalog and the caller's settings.

The machine brews whatever RitaBrewCommand blob it is sent with
REMOTE_BREW_CUSTOM, saved or not. The cloud drink catalog lists, per drink,
which settings exist and which values they take, so it is used both for the
defaults (an unset value brews like the app's untouched drink) and to refuse
a value the app itself would not offer. Kept free of Home Assistant imports
so it can be tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .rita_protobuf import (
    RECIPE_FIELD_BRS_TYPE,
    RECIPE_FIELD_COFFEE_ML,
    RECIPE_FIELD_DRINK_ID,
    RECIPE_FIELD_MILK_ML,
    RECIPE_FIELD_RECIPE_ID,
    RECIPE_FIELD_SHOT_MODE,
    RECIPE_FIELD_STRENGTH,
    RECIPE_FIELD_TASTE,
    RECIPE_FIELD_TEMPERATURE,
    RECIPE_FIELD_WATER_ML,
    RECIPE_NOT_APPLICABLE,
    encode_brew_command,
)

# Enum values as the HomeID app (8.23) writes them: RitaTemperatureMapper,
# RitaNumberOfBeveragesMapper, RitaTasteMapper.
TEMPERATURES = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
SHOT_MODES = {"normal": 0, "double_cup": 1, "extra_shot": 2}
TASTES = {"DELICATE": 0, "BALANCED": 1, "FULL_BODY": 2}
# The app pins strength to its maximum while extra shot is on.
EXTRA_SHOT_STRENGTH = 7

# brsType (field 10) per catalog BrsDrinkType, as in the app's
# RitaSequenceMapper. The machine refuses a milk drink without it
# (non_existent_or_invalid_recipe); an unknown type is sent as 255 like the
# app does.
BRS_DRINK_TYPES = {
    "RCPU_RECIPE_COFFEE": 0,
    "RCPU_RECIPE_2COFFEE": 1,
    "RCPU_RECIPE_COFFEE_EXS": 2,
    "RCPU_RECIPE_COFFEE_2EXS": 3,
    "RCPU_RECIPE_COFFEE_3EXS": 4,
    "RCPU_RECIPE_ICEOVCOFFEE": 5,
    "RCPU_RECIPE_ICEOV2COFFEE": 6,
    "RCPU_RECIPE_COLDBCOFFEE": 7,
    "RCPU_RECIPE_COLDPCOFFEE": 8,
    "RCPU_RECIPE_WATER": 64,
    "RCPU_RECIPE_COFFEE_WATER": 76,
    "RCPU_RECIPE_ICEOVCOFFEE_WATER": 77,
    "RCPU_RECIPE_COFFEE_WATER_COFFEE": 78,
    "RCPU_RECIPE_ICEOVCOFFEE_WATER_ICEOVCOFFEE": 79,
    "RCPU_RECIPE_MILK": 128,
    "RCPU_RECIPE_COFFEE_MILK": 140,
    "RCPU_RECIPE_2COFFEE_MILK": 141,
    "RCPU_RECIPE_ICEOVCOFFEE_MILK": 142,
    "RCPU_RECIPE_ICEOV2COFFEE_MILK": 143,
    "RCPU_RECIPE_COLDBCOFFEE_MILK": 144,
    "RCPU_RECIPE_COLDPCOFFEE_MILK": 145,
    "RCPU_RECIPE_MILK_COFFEE": 166,
    "RCPU_RECIPE_MILK_2COFFEE": 167,
    "RCPU_RECIPE_MILK_ICEOVCOFFEE": 168,
    "RCPU_RECIPE_MILK_ICEOV2COFFEE": 169,
    "RCPU_RECIPE_MILK_DCOFFEE": 170,
    "RCPU_RECIPE_MILK_PCOFFEE": 171,
    "RCPU_RECIPE_MILK_ICEOVDCOFFEE": 172,
    "RCPU_RECIPE_MILK_ICEOVPCOFFEE": 173,
    "RCPU_RECIPE_DCOFFEE": 174,
}
# Drinks brewed as two coffee portions. The catalog gives their coffee
# volumes per portion; the app shows them doubled and halves the chosen
# volume again when it builds the brew (FusionRitaDrinkMapper,
# RitaDrinkCustomization), so brew_custom takes the volume the app shows.
TWO_PORTION_BRS_TYPES = frozenset(
    {
        "RCPU_RECIPE_2COFFEE",
        "RCPU_RECIPE_ICEOV2COFFEE",
        "RCPU_RECIPE_COFFEE_WATER_COFFEE",
        "RCPU_RECIPE_2COFFEE_MILK",
        "RCPU_RECIPE_ICEOV2COFFEE_MILK",
        "RCPU_RECIPE_MILK_2COFFEE",
        "RCPU_RECIPE_MILK_ICEOV2COFFEE",
        "RCPU_RECIPE_ICEOVCOFFEE_WATER_ICEOVCOFFEE",
    }
)


class RitaCustomBrewError(ValueError):
    """A requested setting the drink does not have or does not allow.

    ``translation_key`` and ``placeholders`` feed a ServiceValidationError.
    """

    def __init__(self, translation_key: str, **placeholders: str) -> None:
        super().__init__(f"{translation_key}: {placeholders}")
        self.translation_key = translation_key
        self.placeholders = placeholders


@dataclass(frozen=True)
class RitaDrinkSpec:
    """One drink of the cloud capabilities catalog, reduced to what a brew needs."""

    drink_id: int
    name: str
    coffee_ml: tuple[int, ...]
    coffee_default: int | None
    milk_ml: tuple[int, ...]
    milk_default: int | None
    water_ml: tuple[int, ...]
    water_default: int | None
    strengths: tuple[int, ...]
    strength_default: int | None
    temperatures: tuple[str, ...]
    temperature_default: str | None
    taste: str | None
    extra_shot: bool
    double_cup: bool
    pre_ground: bool
    brs_type: int
    two_portions: bool

    @classmethod
    def from_catalog(cls, item: dict[str, Any]) -> RitaDrinkSpec | None:
        """Parse one capabilities item; None if it lacks an id or a name."""
        drink_id = item.get("drinkID")
        name = item.get("drinkName")
        if (
            not isinstance(drink_id, int)
            or isinstance(drink_id, bool)
            or not isinstance(name, str)
            or not name.strip()
        ):
            return None

        def ints(key: str) -> tuple[int, ...]:
            values = item.get(key)
            if not isinstance(values, list):
                return ()
            return tuple(
                v for v in values if isinstance(v, int) and not isinstance(v, bool)
            )

        def opt_int(key: str) -> int | None:
            value = item.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
            return None

        def opt_str(key: str) -> str | None:
            value = item.get(key)
            return value if isinstance(value, str) and value else None

        temps = item.get("temperatureValues")
        brs = opt_str("BrsDrinkType")
        two_portions = brs in TWO_PORTION_BRS_TYPES
        # Coffee volumes are kept as the app shows them: doubled for drinks
        # brewed in two portions. build_custom_brew halves them again.
        factor = 2 if two_portions else 1
        coffee_default = opt_int("coffeeDefaultVolumeMl")
        return cls(
            drink_id=drink_id,
            name=name.strip(),
            coffee_ml=tuple(v * factor for v in ints("coffeeVolumeValuesMl")),
            coffee_default=(
                coffee_default * factor if coffee_default is not None else None
            ),
            milk_ml=ints("milkVolumeValuesMl"),
            milk_default=opt_int("milkDefaultVolumeMl"),
            water_ml=ints("waterVolumeValuesMl"),
            water_default=opt_int("waterDefaultVolumeMl"),
            strengths=ints("strengthValues"),
            strength_default=opt_int("strengthDefault"),
            temperatures=tuple(
                t
                for t in (temps if isinstance(temps, list) else [])
                if t in TEMPERATURES
            ),
            temperature_default=opt_str("temperatureDefault"),
            taste=opt_str("taste"),
            extra_shot=item.get("extraShotEditable") is True,
            double_cup=item.get("doubleCupEditable") is True,
            pre_ground=item.get("preGroundEditable") is True,
            brs_type=BRS_DRINK_TYPES.get(brs or "", RECIPE_NOT_APPLICABLE),
            two_portions=two_portions,
        )


def _volume(
    spec: RitaDrinkSpec,
    setting: str,
    requested: int | None,
    allowed: tuple[int, ...],
    default: int | None,
) -> int | None:
    if not allowed:
        if requested is not None:
            raise RitaCustomBrewError(
                "rita_setting_not_available", drink=spec.name, setting=setting
            )
        return None
    if requested is None:
        return default if default in allowed else allowed[0]
    if requested not in allowed:
        raise RitaCustomBrewError(
            "rita_invalid_value",
            drink=spec.name,
            setting=setting,
            value=str(requested),
            allowed=", ".join(str(v) for v in allowed),
        )
    return requested


def build_custom_brew(
    spec: RitaDrinkSpec,
    *,
    coffee_ml: int | None = None,
    milk_ml: int | None = None,
    water_ml: int | None = None,
    strength: int | None = None,
    temperature: str | None = None,
    shot: str | None = None,
    pre_ground: bool = False,
) -> str:
    """Return the base64 RcpBinData for ``spec`` with the requested settings.

    Unset settings take the catalog default. Raises RitaCustomBrewError for a
    setting the drink lacks, a value the catalog does not list, or a
    combination the app does not offer.
    """
    shot = shot or "normal"
    if shot not in SHOT_MODES:
        raise RitaCustomBrewError(
            "rita_invalid_value",
            drink=spec.name,
            setting="shot",
            value=shot,
            allowed=", ".join(SHOT_MODES),
        )
    if shot == "extra_shot" and not spec.extra_shot:
        raise RitaCustomBrewError(
            "rita_setting_not_available", drink=spec.name, setting="extra_shot"
        )
    if shot == "double_cup" and not spec.double_cup:
        raise RitaCustomBrewError(
            "rita_setting_not_available", drink=spec.name, setting="double_cup"
        )
    if pre_ground and not spec.pre_ground:
        raise RitaCustomBrewError(
            "rita_setting_not_available", drink=spec.name, setting="pre_ground"
        )
    if pre_ground and (strength is not None or shot != "normal"):
        # Pre-ground coffee is stored as "no strength"; the app offers neither
        # a strength nor extra shot / double cup with it.
        raise RitaCustomBrewError(
            "rita_conflicting_settings", drink=spec.name, setting="pre_ground"
        )
    if (
        shot == "extra_shot"
        and strength is not None
        and strength != EXTRA_SHOT_STRENGTH
    ):
        raise RitaCustomBrewError(
            "rita_conflicting_settings", drink=spec.name, setting="extra_shot"
        )

    coffee = _volume(spec, "coffee_ml", coffee_ml, spec.coffee_ml, spec.coffee_default)
    milk = _volume(spec, "milk_ml", milk_ml, spec.milk_ml, spec.milk_default)
    water = _volume(spec, "water_ml", water_ml, spec.water_ml, spec.water_default)

    strength_value: int | None
    if pre_ground:
        # Stored as no strength at all (0, left out), as the app saves it.
        strength_value = None
    elif not spec.strengths:
        if strength is not None:
            raise RitaCustomBrewError(
                "rita_setting_not_available", drink=spec.name, setting="strength"
            )
        strength_value = RECIPE_NOT_APPLICABLE
    elif shot == "extra_shot":
        strength_value = EXTRA_SHOT_STRENGTH
    else:
        strength_value = _volume(
            spec, "strength", strength, spec.strengths, spec.strength_default
        )

    temperature_value: int | None
    if not spec.temperatures:
        if temperature is not None:
            raise RitaCustomBrewError(
                "rita_setting_not_available", drink=spec.name, setting="temperature"
            )
        temperature_value = RECIPE_NOT_APPLICABLE
    else:
        if temperature is not None:
            wanted = temperature.upper()
        else:
            # A default the list lacks falls back as the volumes do, so a
            # call that sets no temperature is never refused.
            candidates = ((spec.temperature_default or "").upper(), "MEDIUM")
            wanted = next(
                (t for t in candidates if t in spec.temperatures),
                spec.temperatures[0],
            )
        if wanted not in spec.temperatures:
            raise RitaCustomBrewError(
                "rita_invalid_value",
                drink=spec.name,
                setting="temperature",
                value=wanted.lower(),
                allowed=", ".join(t.lower() for t in spec.temperatures),
            )
        temperature_value = TEMPERATURES[wanted]

    taste_value = (
        TASTES.get(spec.taste, RECIPE_NOT_APPLICABLE)
        if spec.taste
        else RECIPE_NOT_APPLICABLE
    )

    if coffee is not None and spec.two_portions:
        coffee //= 2

    return encode_brew_command(
        {
            # A drink added to a profile unchanged carries the drink id as its
            # recipe id; recipes created in the app get ids from 401.
            RECIPE_FIELD_RECIPE_ID: spec.drink_id,
            RECIPE_FIELD_DRINK_ID: spec.drink_id,
            RECIPE_FIELD_COFFEE_ML: coffee,
            RECIPE_FIELD_STRENGTH: strength_value,
            RECIPE_FIELD_MILK_ML: milk,
            RECIPE_FIELD_TEMPERATURE: temperature_value,
            RECIPE_FIELD_WATER_ML: water,
            RECIPE_FIELD_SHOT_MODE: SHOT_MODES[shot],
            RECIPE_FIELD_TASTE: taste_value,
            RECIPE_FIELD_BRS_TYPE: spec.brs_type,
        }
    )
