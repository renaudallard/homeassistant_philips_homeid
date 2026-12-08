"""Tests for commands sent to a device whose credentials went stale.

A device asks for a new answer to its challenge after a reboot, so the
first command after one is refused. The client answers the challenge and
sends the command again, once.
"""

import base64
import json
from unittest.mock import AsyncMock

import pytest

from custom_components.philips_homeid.local_api import PhilipsLocalAPI
from custom_components.philips_homeid.local_models import (
    LocalDeviceInfo,
    PhilipsCondorAuth,
)

CHALLENGE = "PHILIPS-Condor " + base64.b64encode(bytes(16)).decode()
CLIENT_ID = base64.b64encode(bytes(range(16))).decode()
CLIENT_SECRET = base64.b64encode(bytes(range(16, 32))).decode()
ANSWER = PhilipsCondorAuth.create_credentials(CHALLENGE, CLIENT_ID, CLIENT_SECRET)
URL = "https://192.0.2.10/di/v1/products/1/command"
BODY = json.dumps({"power": 2})


class _Response:
    def __init__(self, status, headers=None, body=""):
        self.status = status
        self.headers = headers or {}
        self._body = body

    async def text(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Device:
    """A device that takes only the answer to its own challenge."""

    def __init__(self):
        self.sent = []

    def _answer(self, method, url, data, headers):
        self.sent.append((method, url, data, headers.get("Authorization")))
        if headers.get("Authorization") != ANSWER:
            return _Response(401, {"WWW-Authenticate": CHALLENGE})
        return _Response(200, body=json.dumps({"power": 0}))

    def put(self, url, headers, data, timeout):
        return self._answer("PUT", url, data, headers)

    def post(self, url, headers, data, timeout):
        return self._answer("POST", url, data, headers)


def _client(device):
    api = PhilipsLocalAPI()
    api._get_session = AsyncMock(return_value=device)
    return api


def _info(client_secret=CLIENT_SECRET):
    return LocalDeviceInfo(
        ip_address="192.0.2.10",
        cpp_id="",
        client_id=CLIENT_ID,
        client_secret=client_secret,
        credentials="PHILIPS-Condor stale",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["PUT", "POST"])
async def test_a_command_goes_out_again_after_a_challenge(method):
    """A command refused for stale credentials goes out again unchanged.

    Only the Authorization header differs: it carries the answer to the
    challenge the refusal came with.
    """
    device = _Device()
    info = _info()

    result = await _client(device)._request(
        info, "command", method=method, data={"power": 2}
    )

    assert result == {"power": 0}
    assert device.sent == [
        (method, URL, BODY, "PHILIPS-Condor stale"),
        (method, URL, BODY, ANSWER),
    ]
    assert info.credentials == ANSWER


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["PUT", "POST"])
async def test_a_command_refused_twice_is_not_sent_again(method):
    """Credentials the device never takes end the command after one retry."""
    device = _Device()
    wrong_secret = base64.b64encode(bytes(range(32, 48))).decode()

    result = await _client(device)._request(
        _info(wrong_secret), "command", method=method, data={"power": 2}
    )

    assert result is None
    assert len(device.sent) == 2
