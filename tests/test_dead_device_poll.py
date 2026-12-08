"""Tests for polling a device that has stopped answering, or answers errors.

A poll reads the ports one at a time, so an appliance that is off or whose
web server has wedged used to cost a full request timeout on every one of
them: seven timeouts a cycle for an airfryer, and eleven while the airfryer
port is still unknown. They all sit behind the same socket, so the first
unanswered read is the answer for the rest of the cycle. An error status
is an answer, and once a port has returned data, errors no longer mark it
absent.
"""

from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.philips_homeid.local_api import PhilipsLocalAPI
from custom_components.philips_homeid.local_models import LocalDeviceInfo

REFUSED = object()


def _api(answers):
    """Build a client whose reads answer on the named ports and nowhere else.

    A port that is not named goes unanswered, which is what a timeout or a
    dropped connection leaves behind, and like the real client that counts
    as a transient failure. A port named with REFUSED answers an error
    status, as a port the device does not have does.
    """
    api = PhilipsLocalAPI()
    ports = []

    async def request(device, port_name, *args, **kwargs):
        ports.append(port_name)
        api._no_response = port_name not in answers
        if api._no_response:
            api._probe_transient = True
        answer = answers.get(port_name)
        return None if answer is REFUSED else answer

    api._request = AsyncMock(side_effect=request)
    return api, ports


def _device(**kwargs):
    return LocalDeviceInfo(
        ip_address="192.0.2.10",
        cpp_id="",
        client_id="id",
        client_secret="secret",
        **kwargs,
    )


@pytest.mark.asyncio
async def test_an_unanswered_read_ends_the_cycle():
    """One silent port is enough to know the rest are silent too."""
    api, ports = _api({})

    state = await api.get_full_state(_device(airfryer_port="airfryer"))

    assert state is None
    assert ports == ["airfryer"]


@pytest.mark.asyncio
async def test_the_port_probe_stops_at_the_first_silence():
    """An unknown airfryer port used to be probed five times over."""
    api, ports = _api({})

    state = await api.get_full_state(_device())

    assert state is None
    assert ports == ["airfryer"]


@pytest.mark.asyncio
async def test_a_refused_port_is_not_a_silent_device():
    """A device that answers on one port has the others read as before."""
    api, ports = _api({"status": {"pwr": "1"}, "firmware": {"version": "1.6.0"}})

    state = await api.get_full_state(_device(airfryer_port=False))

    assert state is not None
    assert state.properties["pwr"] == "1"
    assert ports == [
        "status",
        "air",
        "fltsts",
        "machinestatus",
        "configuration",
        "firmware",
    ]


@pytest.mark.asyncio
async def test_a_skipped_block_does_not_inherit_the_last_failure():
    """The first read of a cycle must happen whatever the last one did.

    An air purifier skips the airfryer block outright, so a flag left set by
    the previous cycle would end this one before it asked anything, and the
    device would never be polled again.
    """
    api, ports = _api({"status": {"pwr": "1"}})
    api._no_response = True

    state = await api.get_full_state(_device(airfryer_port=False))

    assert state is not None
    assert ports[0] == "status"


@pytest.mark.asyncio
async def test_the_espresso_read_stops_at_the_first_silence():
    """A silent espresso machine costs one read a cycle, not one per port.

    Silence says nothing about the ports, so they stay unknown.
    """
    api, ports = _api({})
    device = _device(airfryer_port=False, purifier_port=False)

    state = await api.get_full_state(device)

    assert state is None
    assert ports == ["machinestatus"]
    assert device.espresso_port is None


@pytest.mark.asyncio
async def test_a_refused_espresso_port_is_not_a_silent_machine():
    """A machine that refuses one port has the other read as before."""
    api, ports = _api(
        {
            "machinestatus": REFUSED,
            "configuration": {"recipelist": [2, 6]},
            "firmware": {"version": "01.02.12"},
        }
    )

    state = await api.get_full_state(_device(airfryer_port=False, purifier_port=False))

    assert state is not None
    assert ports == ["machinestatus", "configuration", "firmware"]


@pytest.mark.asyncio
async def test_an_espresso_machine_offline_at_start_keeps_its_ports_unknown():
    """A read that gets no answer is transient in the real client too.

    Once the airfryer and purifier ports are settled, an espresso machine's
    own ports are the first read of a cycle. Were a dead connection taken
    for an answer, a machine that was off would lose them until the entry
    reloads.
    """
    api = PhilipsLocalAPI()
    session = MagicMock()
    session.get = MagicMock(side_effect=aiohttp.ClientConnectionError("down"))
    api._get_session = AsyncMock(return_value=session)
    device = _device(airfryer_port=False, purifier_port=False)

    assert await api.get_full_state(device) is None
    assert device.espresso_port is None


@pytest.mark.asyncio
async def test_the_purifier_read_stops_at_the_first_silence():
    """A silent purifier costs one read a cycle, not one per port."""
    api, ports = _api({})
    device = _device(airfryer_port=False)

    state = await api.get_full_state(device)

    assert state is None
    assert ports == ["status"]
    assert device.purifier_port is None


@pytest.mark.asyncio
async def test_a_refused_purifier_port_is_not_a_silent_purifier():
    """A purifier that refuses one port has the others read as before."""
    api, ports = _api(
        {
            "status": REFUSED,
            "air": REFUSED,
            "fltsts": {"fltsts0": 100},
            "machinestatus": REFUSED,
            "configuration": REFUSED,
            "firmware": {"version": "1.6.0"},
        }
    )

    state = await api.get_full_state(_device(airfryer_port=False))

    assert state is not None
    assert state.properties["fltsts0"] == 100
    assert ports == [
        "status",
        "air",
        "fltsts",
        "machinestatus",
        "configuration",
        "firmware",
    ]


@pytest.mark.asyncio
async def test_the_purifier_read_stops_at_a_silence_after_a_refusal():
    """A refusal is an answer, but no data: the next silence still ends it."""
    api, ports = _api({"status": REFUSED})

    state = await api.get_full_state(_device(airfryer_port=False))

    assert state is None
    assert ports == ["status", "air"]


@pytest.mark.asyncio
async def test_an_espresso_machine_that_answered_keeps_its_ports():
    """Errors after its ports have answered cannot mark them absent.

    A machine that reboots can answer errors for a poll or two. Its ports
    used to be marked absent then, and its readings stopped until the
    entry reloaded.
    """
    answers = {
        "machinestatus": {"mainstate": 2},
        "configuration": {"recipelist": [2, 6]},
        "firmware": {"version": "01.02.12"},
    }
    api, ports = _api(answers)
    device = _device(airfryer_port=False, purifier_port=False)
    assert await api.get_full_state(device) is not None
    assert device.espresso_port is True

    answers.update(machinestatus=REFUSED, configuration=REFUSED)
    assert await api.get_full_state(device) is not None
    assert device.espresso_port is True

    ports.clear()
    await api.get_full_state(device)
    assert ports[0] == "machinestatus"


@pytest.mark.asyncio
async def test_a_purifier_that_answered_keeps_its_ports():
    """The same holds for a purifier."""
    answers = {
        "status": {"pwr": "1"},
        "air": REFUSED,
        "fltsts": REFUSED,
        "machinestatus": REFUSED,
        "configuration": REFUSED,
        "firmware": {"version": "1.6.0"},
    }
    api, ports = _api(answers)
    device = _device(airfryer_port=False)
    assert await api.get_full_state(device) is not None
    assert device.purifier_port is True

    answers.update(status=REFUSED)
    assert await api.get_full_state(device) is not None
    assert device.purifier_port is True

    ports.clear()
    await api.get_full_state(device)
    assert ports[0] == "status"
