"""Tests for the commands a local Venus is sent and how they are reported."""

import pytest

from custom_components.philips_homeid.local_api import PhilipsLocalAPI
from custom_components.philips_homeid.local_models import (
    PORT_AIRFRYER,
    PORT_HERMESAC,
    PORT_NUTRIMAX,
    PORT_VENUS1AF,
    PORT_VENUSAF,
    LocalDeviceInfo,
)


def _api(responses):
    """Build an API whose _request replays a canned answer per PUT payload."""
    api = PhilipsLocalAPI()
    sent = []

    async def _request(device, port, method="GET", data=None, **kwargs):
        sent.append(data)
        return responses(data)

    api._request = _request
    api._sent = sent
    return api


def _device():
    device = LocalDeviceInfo(ip_address="192.0.2.10", cpp_id="aabb")
    device.airfryer_port = PORT_VENUSAF
    return device


def _is_status(data, status):
    return data.get("status") == status


@pytest.mark.asyncio
async def test_rejected_settings_write_is_reported_as_failure():
    """A settings write the appliance refuses must not look like success.

    The result was bound in a finally block, so it described the resume and
    the caller saw True. The number entity then reported success and snapped
    back to the old value with nothing logged.
    """
    api = _api(lambda data: None if "temp" in data else {"ok": True})

    result = await api.airfryer_update_settings(_device(), temp=180, is_cooking=True)

    assert result is False


@pytest.mark.asyncio
async def test_successful_settings_write_is_reported_as_success():
    api = _api(lambda data: {"ok": True})

    result = await api.airfryer_update_settings(_device(), temp=180, is_cooking=True)

    assert result is True


@pytest.mark.asyncio
async def test_the_cook_is_resumed_even_when_the_settings_write_fails():
    """Leaving the appliance paused would be worse than the failed write."""
    api = _api(lambda data: None if "temp" in data else {"ok": True})

    await api.airfryer_update_settings(_device(), temp=180, is_cooking=True)

    assert _is_status(api._sent[-1], "cooking")


@pytest.mark.asyncio
async def test_a_failed_resume_is_reported_as_failure():
    api = _api(lambda data: None if _is_status(data, "cooking") else {"ok": True})

    result = await api.airfryer_update_settings(_device(), temp=180, is_cooking=True)

    assert result is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("settings", "sent"),
    [
        ({"probe_temp": 60}, {"probe_required": True}),
        ({"probe_temp": 60, "time_seconds": 900}, {"probe_required": True}),
        ({"temp": 180, "time_seconds": 900}, {"probe_required": False}),
        ({"preset": 0}, {"probe_required": False}),
        ({"airspeed": 1}, {}),
    ],
)
async def test_the_probe_flag_follows_the_kind_of_cook(settings, sent):
    """The flag is probe_required on the local port, probe_rqrd on FUSION."""
    api = _api(lambda data: {"ok": True})

    await api.airfryer_set_settings(_device(), **settings)

    flags = {k: v for k, v in api._sent[0].items() if k.startswith("probe")}
    assert flags == sent


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("port", "has_flag"),
    [
        (PORT_VENUSAF, True),
        (PORT_VENUS1AF, True),
        (PORT_NUTRIMAX, False),
        (PORT_HERMESAC, False),
        (PORT_AIRFRYER, False),
    ],
)
async def test_only_a_venus_is_sent_the_probe_flag(port, has_flag):
    api = _api(lambda data: {"ok": True})
    device = _device()
    device.airfryer_port = port

    await api.airfryer_set_settings(device, temp=180, time_seconds=900)
    await api.airfryer_start_cooking(device, temp=180, time_seconds=900)

    assert ("probe_required" in api._sent[0]) is has_flag
    assert ("probe_required" in api._sent[1]) is has_flag
