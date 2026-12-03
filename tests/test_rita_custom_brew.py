"""Tests for building one-off Rita brews (brew_custom).

The expected blobs were read from an EP8757/20 (host fw 3.2.94): drinks
added unchanged to a profile in the HomeID app, a recipe created in the app
and saved again after each single change, and blobs that were sent with
REMOTE_BREW_CUSTOM. The catalog items are trimmed from the same machine's
capabilities response.
"""

import base64

import pytest

from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.rita_custom_brew import (
    BRS_DRINK_TYPES,
    RitaCustomBrewError,
    RitaDrinkSpec,
    build_custom_brew,
)
from custom_components.philips_homeid.rita_protobuf import (
    encode_brew_command,
    encode_varint,
    iter_fields,
)

_CTN = "EP8757"
_LEVELS = ["LOW", "MEDIUM", "HIGH"]
_STRENGTHS = [1, 2, 3, 4, 5, 6, 7]


def _drink(drink_id, name, brs, **kw):
    item = {
        "drinkID": drink_id,
        "drinkName": name,
        "BrsDrinkType": brs,
        "coffeeDefaultVolumeMl": None,
        "coffeeVolumeValuesMl": None,
        "milkDefaultVolumeMl": None,
        "milkVolumeValuesMl": None,
        "waterDefaultVolumeMl": None,
        "waterVolumeValuesMl": None,
        "strengthDefault": None,
        "strengthValues": None,
        "temperatureDefault": None,
        "temperatureValues": None,
        "doubleCupEditable": False,
        "extraShotEditable": False,
        "preGroundEditable": False,
        "ctnNumbers": [_CTN],
        "taste": None,
    }
    item.update(kw)
    return item


_COFFEE = {
    "strengthValues": _STRENGTHS,
    "temperatureDefault": "MEDIUM",
    "temperatureValues": _LEVELS,
}
# fmt: off
_CATALOG = [
    _drink(
        2, "Espresso", "RCPU_RECIPE_COFFEE", **_COFFEE,
        coffeeDefaultVolumeMl=40, coffeeVolumeValuesMl=[30, 40, 50, 60, 70],
        strengthDefault=4, taste="FULL_BODY", doubleCupEditable=True,
        extraShotEditable=True, preGroundEditable=True,
    ),
    _drink(
        4, "Espresso Lungo", "RCPU_RECIPE_COFFEE", **_COFFEE,
        coffeeDefaultVolumeMl=80, coffeeVolumeValuesMl=[60, 80, 100, 120, 140],
        strengthDefault=3, taste="BALANCED", doubleCupEditable=True,
        extraShotEditable=True, preGroundEditable=True,
    ),
    _drink(
        5, "Espresso Doppio", "RCPU_RECIPE_2COFFEE", **_COFFEE,
        coffeeDefaultVolumeMl=40, coffeeVolumeValuesMl=[20, 40, 60, 80, 100],
        strengthDefault=3, taste="FULL_BODY",
    ),
    _drink(
        8, "Americano", "RCPU_RECIPE_COFFEE_WATER", **_COFFEE,
        coffeeDefaultVolumeMl=40, coffeeVolumeValuesMl=[20, 40, 60, 80, 100],
        waterDefaultVolumeMl=80, waterVolumeValuesMl=[80, 120, 160, 200, 240],
        strengthDefault=3, taste="BALANCED", doubleCupEditable=True,
        extraShotEditable=True, preGroundEditable=True,
    ),
    _drink(
        14, "Cappuccino", "RCPU_RECIPE_MILK_COFFEE", **_COFFEE,
        coffeeDefaultVolumeMl=40, coffeeVolumeValuesMl=[20, 40, 60, 80, 100],
        milkDefaultVolumeMl=120, milkVolumeValuesMl=[80, 120, 160, 200, 240],
        strengthDefault=3, taste="FULL_BODY", extraShotEditable=True,
        preGroundEditable=True,
    ),
    _drink(
        21, "Hot Water", "RCPU_RECIPE_WATER",
        waterDefaultVolumeMl=150, waterVolumeValuesMl=[100, 150, 200, 250, 300],
        temperatureDefault="MEDIUM", temperatureValues=_LEVELS,
    ),
    _drink(
        54, "Babyccino", "RCPU_RECIPE_MILK",
        milkDefaultVolumeMl=120, milkVolumeValuesMl=[60, 90, 120, 150, 180],
    ),
    _drink(99, "Other Model", "RCPU_RECIPE_COFFEE", ctnNumbers=["EP9999"]),
]
# fmt: on

_SPECS = PhilipsHomeIDCoordinator._parse_rita_drink_specs(_CATALOG, _CTN)


def _fields(blob: str, drop: tuple[int, ...] = ()) -> dict[int, int]:
    """Decode a blob to {field: value}, leaving out the given fields."""
    return {
        f: v
        for f, _, v in iter_fields(base64.b64decode(blob))
        if f not in drop and isinstance(v, int)
    }


def test_specs_keep_this_model_and_hot_water():
    assert set(_SPECS) == {2, 4, 5, 8, 14, 21, 54}


def test_varint_encoding():
    assert encode_varint(0) == b"\x00"
    assert encode_varint(127) == b"\x7f"
    assert encode_varint(255) == b"\xff\x01"
    assert encode_varint(123456789) == bytes.fromhex("959aef3a")
    with pytest.raises(ValueError):
        encode_varint(-1)


def test_encoder_leaves_out_zero_and_none():
    assert encode_brew_command({1: 2, 2: 2, 4: 0, 6: None}) == "CAIQAg=="


def test_the_blobs_that_brewed():
    # Espresso 40 ml, strength 5, high temperature: brewed.
    assert (
        build_custom_brew(_SPECS[2], strength=5, temperature="HIGH")
        == "CAIQAhgoIAUwAkgC"
    )
    # A Cappuccino without field 10 was refused (non_existent_or_invalid_recipe);
    # with brs_type 166 it brewed.
    assert build_custom_brew(_SPECS[14]) == "CA4QDhgoIAMoeDABSAJQpgE="


@pytest.mark.parametrize(
    ("drink_id", "added_unchanged"),
    [
        (2, "CAIQAhgoIAQwAUgC"),  # Espresso
        (4, "CAQQBBhQIAMwAUgB"),  # Espresso Lungo
        (5, "CAUQBRgoIAMwAUgCUAE="),  # Espresso Doppio, two portions
        (8, "CAgQCBgoIAMwAThQSAFQTA=="),  # Americano, water
        (14, "CA4QDhgoIAMoeDABSAJQpgE="),  # Cappuccino, milk
        (21, "CBUQFSD/ATABOJYBSP8BUEA="),  # Hot water, no strength or taste
        (54, "CDYQNiD/ASh4MP8BSP8BUIAB"),  # Babyccino, nothing but milk
    ],
)
def test_defaults_match_a_drink_added_unchanged(drink_id, added_unchanged):
    assert build_custom_brew(_SPECS[drink_id]) == added_unchanged


@pytest.mark.parametrize(
    ("kwargs", "saved_by_app"),
    [
        ({"strength": 5, "temperature": "LOW"}, "CJEDEAIYKCAFSAI="),
        ({"strength": 5, "temperature": "HIGH"}, "CJEDEAIYKCAFMAJIAg=="),
        ({"temperature": "HIGH", "shot": "extra_shot"}, "CJEDEAIYKCAHMAJAAkgC"),
        (
            {"strength": 5, "temperature": "HIGH", "shot": "double_cup"},
            "CJEDEAIYKCAFMAJAAUgC",
        ),
        ({"temperature": "HIGH", "pre_ground": True}, "CJEDEAIYKDACSAI="),
    ],
)
def test_settings_match_a_recipe_saved_by_the_app(kwargs, saved_by_app):
    # The app saved these as user recipe 401 based on Espresso; only the
    # recipe id (field 1) differs from a one-off brew.
    built = _fields(build_custom_brew(_SPECS[2], **kwargs), drop=(1,))
    assert built == _fields(saved_by_app, drop=(1,))


def test_two_portion_coffee_is_given_as_the_app_shows_it():
    # The catalog lists Doppio per portion (20-100); the app shows and takes
    # 40-200 and sends half.
    assert _SPECS[5].coffee_ml == (40, 80, 120, 160, 200)
    assert _fields(build_custom_brew(_SPECS[5], coffee_ml=120))[3] == 60
    with pytest.raises(RitaCustomBrewError):
        build_custom_brew(_SPECS[5], coffee_ml=20)


def test_every_brs_type_of_the_catalog_is_known():
    for item in _CATALOG:
        assert item["BrsDrinkType"] in BRS_DRINK_TYPES
    unknown = RitaDrinkSpec.from_catalog(_drink(7, "X", "RCPU_RECIPE_NEW"))
    assert unknown is not None and unknown.brs_type == 255


def test_volumes_must_be_offered_by_the_catalog():
    with pytest.raises(RitaCustomBrewError) as err:
        build_custom_brew(_SPECS[14], milk_ml=130)
    assert err.value.translation_key == "rita_invalid_value"
    assert err.value.placeholders["allowed"] == "80, 120, 160, 200, 240"
    blob = build_custom_brew(_SPECS[14], coffee_ml=60, milk_ml=160, strength=5)
    assert _fields(blob)[3] == 60 and _fields(blob)[5] == 160


@pytest.mark.parametrize(
    ("drink_id", "kwargs", "setting"),
    [
        (2, {"milk_ml": 120}, "milk_ml"),
        (2, {"water_ml": 100}, "water_ml"),
        (21, {"strength": 3}, "strength"),
        (54, {"temperature": "HIGH"}, "temperature"),
        (14, {"shot": "double_cup"}, "double_cup"),
        (21, {"pre_ground": True}, "pre_ground"),
    ],
)
def test_settings_the_drink_does_not_have(drink_id, kwargs, setting):
    with pytest.raises(RitaCustomBrewError) as err:
        build_custom_brew(_SPECS[drink_id], **kwargs)
    assert err.value.translation_key == "rita_setting_not_available"
    assert err.value.placeholders["setting"] == setting


@pytest.mark.parametrize(
    "kwargs",
    [
        {"pre_ground": True, "strength": 3},
        {"pre_ground": True, "shot": "extra_shot"},
        {"shot": "extra_shot", "strength": 4},
    ],
)
def test_conflicting_settings(kwargs):
    with pytest.raises(RitaCustomBrewError) as err:
        build_custom_brew(_SPECS[2], **kwargs)
    assert err.value.translation_key == "rita_conflicting_settings"


def test_from_catalog_rejects_items_without_id_or_name():
    assert RitaDrinkSpec.from_catalog({"drinkName": "No id"}) is None
    assert RitaDrinkSpec.from_catalog({"drinkID": True, "drinkName": "X"}) is None
    assert RitaDrinkSpec.from_catalog({"drinkID": 3, "drinkName": " "}) is None


@pytest.mark.parametrize(
    ("default", "levels", "expected"),
    [
        (None, ["LOW", "HIGH"], 0),
        ("MEDIUM", ["HIGH"], 2),
        ("NONSENSE", ["LOW", "MEDIUM"], 1),
        ("high", ["LOW", "HIGH"], 2),
    ],
)
def test_temperature_default_never_refuses_an_unset_temperature(
    default, levels, expected
):
    spec = RitaDrinkSpec.from_catalog(
        _drink(
            2,
            "Espresso",
            "RCPU_RECIPE_COFFEE",
            coffeeVolumeValuesMl=[40],
            temperatureDefault=default,
            temperatureValues=levels,
        )
    )
    assert spec is not None
    assert _fields(build_custom_brew(spec)).get(6, 0) == expected


@pytest.mark.parametrize(
    ("drink", "expected"),
    [
        ("14", 14),
        (" cappuccino ", 14),
        (14, 14),
        ("²", None),
        ("١٤", None),
        ("9" * 5000, None),
    ],
    ids=["id", "name", "int", "superscript", "arabic", "huge"],
)
def test_drink_lookup_by_id_or_name(drink, expected):
    coordinator = object.__new__(PhilipsHomeIDCoordinator)
    coordinator._rita_drink_specs = _SPECS
    spec = coordinator.rita_drink_spec(drink)
    assert (spec.drink_id if spec else None) == expected


@pytest.mark.parametrize(
    ("fetched", "running", "specs", "missing"),
    [
        (False, False, {}, False),
        (False, True, {}, False),
        (True, True, {}, False),
        (True, False, {}, True),
        (True, False, _SPECS, False),
    ],
)
def test_catalog_missing_only_once_the_fetch_is_over(fetched, running, specs, missing):
    coordinator = object.__new__(PhilipsHomeIDCoordinator)
    coordinator._rita_drinks_fetched = fetched
    coordinator._rita_drinks_fetch_running = running
    coordinator._rita_drink_specs = specs
    assert coordinator.rita_drink_specs_missing is missing


@pytest.mark.parametrize(
    ("missing", "key"),
    [(False, "rita_catalog_not_loaded"), (True, "rita_catalog_empty")],
)
@pytest.mark.asyncio
async def test_brew_custom_names_why_the_catalog_is_absent(monkeypatch, missing, key):
    from types import SimpleNamespace

    from homeassistant.exceptions import ServiceValidationError

    from custom_components.philips_homeid import services

    stub = SimpleNamespace(
        rita_drink_specs_loaded=False, rita_drink_specs_missing=missing
    )
    monkeypatch.setattr(services, "_rita_coordinator", lambda hass, device_id: stub)
    call = SimpleNamespace(hass=None, data={"device_id": "x", "drink": "Espresso"})
    with pytest.raises(ServiceValidationError) as err:
        await services._async_brew_custom(call)
    assert err.value.translation_key == key


@pytest.mark.parametrize(
    ("status", "verdict", "warned"),
    [
        ({"SesOwnId": 77, "CtrlStatus": 2}, None, False),
        ({"SesOwnId": "77", "CtrlStatus": "50"}, 50, False),
        ({"SesOwnId": 77, "CtrlStatus": 1}, None, True),
        ({"SesOwnId": 12, "CtrlStatus": 50}, None, True),
    ],
)
@pytest.mark.asyncio
async def test_brew_verdict(caplog, status, verdict, warned):
    from types import SimpleNamespace

    coordinator = object.__new__(PhilipsHomeIDCoordinator)
    coordinator._state = SimpleNamespace(properties={"airfryer": status})
    caplog.set_level("WARNING")
    assert await coordinator._rita_brew_verdict(77, 0.05) == verdict
    assert ("No answer from the machine" in caplog.text) is warned
