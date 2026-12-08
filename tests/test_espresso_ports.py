"""Tests for the ports a local espresso machine is polled on.

An espresso machine answers 422 on the airfryer and air purifier ports.
Probing them logged a warning for each on the first polls after every
start, although the model already says what the appliance is.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_HOST

from custom_components.philips_homeid.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_MODEL,
)
from custom_components.philips_homeid.local_api import PhilipsLocalAPI
from custom_components.philips_homeid.local_models import LocalDeviceInfo

ESPRESSO_PORTS = {
    "machinestatus": {"mainstate": 1},
    "configuration": {"recipelist": [2, 6, 21]},
    "firmware": {"version": "01.02.12"},
}


async def _set_up(model, probed=""):
    """Run the local entry setup.

    probed is the model the unauthenticated probe reads, if any. Returns
    the device it polls, and its port flags as they stood when the first
    poll ran.
    """
    from custom_components.philips_homeid import async_setup_entry

    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    entry = MagicMock(
        entry_id="entry",
        data={
            CONF_HOST: "192.0.2.10",
            CONF_MODEL: model,
            CONF_CLIENT_ID: "id",
            CONF_CLIENT_SECRET: "secret",
        },
    )
    api = MagicMock()
    # The probe runs without credentials, so a device that answers 401
    # is found but tells nothing about its model.
    api.probe_device = AsyncMock(
        return_value=LocalDeviceInfo(
            ip_address="192.0.2.10", cpp_id="", model_name=probed
        )
    )
    api.close = AsyncMock()
    coord = MagicMock()
    at_first_poll = {}

    async def first_refresh():
        device = coord_cls.call_args.args[2]
        at_first_poll.update(
            airfryer_port=device.airfryer_port,
            purifier_port=device.purifier_port,
            espresso_port=device.espresso_port,
        )

    coord.async_config_entry_first_refresh = AsyncMock(side_effect=first_refresh)
    coord.device_state = None
    with (
        patch("custom_components.philips_homeid.PhilipsLocalAPI", return_value=api),
        patch(
            "custom_components.philips_homeid.PhilipsHomeIDCoordinator",
            return_value=coord,
        ) as coord_cls,
    ):
        assert await async_setup_entry(hass, entry)
    return coord_cls.call_args.args[2], at_first_poll


async def _poll(device, answers=ESPRESSO_PORTS):
    """Poll the device once and return the ports asked, in order.

    A port missing from answers answers an error status.
    """
    api = PhilipsLocalAPI()
    asked = []

    async def request(device, port_name, *args, **kwargs):
        asked.append(port_name)
        return answers.get(port_name)

    api._request = AsyncMock(side_effect=request)
    state = await api.get_full_state(device)
    assert state is not None
    return asked


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["Flash_Basic_SLW EP3546", "Flash_Entry_P EP2520"])
async def test_an_espresso_machine_is_never_asked_for_other_ports(model):
    """Only the espresso and firmware ports are read, from the first poll."""
    device, at_first_poll = await _set_up(model)

    assert at_first_poll["airfryer_port"] is False
    assert at_first_poll["purifier_port"] is False
    assert await _poll(device) == ["machinestatus", "configuration", "firmware"]


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["HD9280 HD9280/9x", "AC", ""])
async def test_other_models_still_probe(model):
    """Nothing is settled ahead of the poll for any other model."""
    _, at_first_poll = await _set_up(model)

    assert at_first_poll == {
        "airfryer_port": None,
        "purifier_port": None,
        "espresso_port": None,
    }


@pytest.mark.asyncio
async def test_the_model_the_probe_found_decides():
    """The entities follow the probed model, so the ports read do too."""
    device, at_first_poll = await _set_up("", probed="Flash_Basic_SLW EP3546")

    assert device.model_name == "Flash_Basic_SLW EP3546"
    assert at_first_poll["airfryer_port"] is False
    assert at_first_poll["purifier_port"] is False


@pytest.mark.asyncio
async def test_a_slow_start_cannot_mark_the_espresso_ports_absent():
    """Errors on the first polls after a start leave the ports in place.

    A machine still starting up can answer errors on its own ports for
    more than one poll. Its model says it has them, so the reads go on.
    """
    device, at_first_poll = await _set_up("Flash_Basic_SLW EP3546")
    assert at_first_poll["espresso_port"] is True

    booting = {"firmware": {"version": "01.02.12"}}
    for _ in range(2):
        assert await _poll(device, booting) == [
            "machinestatus",
            "configuration",
            "firmware",
        ]
    assert device.espresso_port is True
    assert await _poll(device) == ["machinestatus", "configuration", "firmware"]
