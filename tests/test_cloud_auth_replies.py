"""Cloud login and token replies that are not a JSON object.

Every such reply is a transient CloudConnectionError, so a refresh backs off
and a login says the cloud is unreachable, never a TypeError from reading it.
"""

import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.philips_homeid.cloud_auth import (
    CloudConnectionError,
    PhilipsCloudAuth,
)

DEEP = "[" * 100000 + "]" * 100000

# What aiohttp's json() returns for each body: an empty one is None.
BODIES = [None, [], ["access_token"], "access_token", 42, True]


def auth_answering(status, body=None, raw=None):
    """An auth client whose every POST is answered with ``body`` as JSON,
    or ``raw`` as text."""
    api = PhilipsCloudAuth()
    text = json.dumps(body) if raw is None else raw
    resp = MagicMock(status=status)
    resp.text = AsyncMock(return_value=text)
    resp.json = AsyncMock(side_effect=lambda **_: json.loads(text) if text else None)

    @asynccontextmanager
    async def post(url, data=None, **_kwargs):
        yield resp

    session = MagicMock()
    session.post = post
    api._get_session = AsyncMock(return_value=session)
    return api


CALLS = [
    lambda api: api.refresh_tokens("refresh"),
    lambda api: api._exchange_code("code", "verifier"),
    lambda api: api.request_otp("user@example.invalid"),
    lambda api: api.verify_otp("user@example.invalid", "123456", "vtoken"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status", [200, 502])
@pytest.mark.parametrize("body", BODIES)
async def test_a_reply_that_is_not_an_object_is_a_connection_error(call, status, body):
    api = auth_answering(status, raw="" if body is None else None, body=body)
    with pytest.raises(CloudConnectionError, match="no JSON object") as err:
        await call(api)
    assert err.value.__cause__ is None and err.value.__context__ is None


@pytest.mark.asyncio
@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("raw", ["{", DEEP])
async def test_an_unreadable_reply_is_a_connection_error(call, raw):
    api = auth_answering(200, raw=raw)
    with pytest.raises(CloudConnectionError, match="no JSON object") as err:
        await call(api)
    assert err.value.__cause__ is None and err.value.__context__ is None


@pytest.mark.asyncio
async def test_a_token_reply_object_is_still_returned():
    tokens = {"access_token": "a", "refresh_token": "r"}
    assert await auth_answering(200, tokens).refresh_tokens("refresh") == tokens
