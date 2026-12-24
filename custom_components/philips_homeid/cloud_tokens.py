# Copyright (c) 2026, Renaud Allard <renaud@allard.it>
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
"""Renewal of the cloud tokens a config entry holds."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback

from .cloud_auth import CloudAuthError, CloudConnectionError
from .const import (
    CONF_CLOUD_REFRESH_TOKEN,
    CONF_OAUTH_CLIENT,
    DOMAIN,
    OAUTH_CLIENT_HOMEID,
)

DATA_TOKEN_LOCKS = f"{DOMAIN}_token_locks"
DATA_STOPPING = f"{DOMAIN}_stopping"


@callback
def async_watch_stop(hass: HomeAssistant) -> None:
    """Remember that Home Assistant is stopping, for async_check_running."""

    @callback
    def _stopping(_event: Event) -> None:
        hass.data[DATA_STOPPING] = True

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stopping)


@callback
def async_check_running(hass: HomeAssistant) -> None:
    """Raise once Home Assistant is stopping.

    A token renewed from then on could miss the final write. The core state
    does not tell: after that write it is the same as before the startup.
    """
    if hass.data.get(DATA_STOPPING):
        raise CloudConnectionError("Home Assistant is stopping")


@callback
def async_create_renewal_task[T](
    hass: HomeAssistant, coro: Coroutine[Any, Any, T]
) -> asyncio.Task[T]:
    """Start a token renewal that Home Assistant waits for when it stops.

    When it stops, Home Assistant waits only for what its stop event started,
    not for the tasks that were already running. So the wait is started from
    that event, and the renewed token is there for the final write.
    """
    task = hass.async_create_task(coro, f"{DOMAIN} token renewal")

    async def _wait(_event: Event) -> None:
        await asyncio.wait([task])

    unsub = hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _wait)

    @callback
    def _done(_task: asyncio.Task[T]) -> None:
        unsub()
        # Read the error, or asyncio logs it when no caller is left to.
        if not task.cancelled():
            task.exception()

    task.add_done_callback(_done)
    return task


async def async_wait_renewal[T](task: asyncio.Task[T]) -> T:
    """Return the renewal's result; a cancelled caller leaves it running.

    As asyncio.shield does, but that logs the error of a renewal whose caller
    was cancelled on some Python versions, 3.14.8 for one.
    """
    await asyncio.wait([task])
    return task.result()


async def async_renew_tokens(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Renew the entry's cloud tokens and store the new refresh token.

    A refresh token works once: the cloud retires it when it answers with the
    next one. Losing that answer, or sending the same token twice, leaves the
    user having to log in again. So one renewal runs at a time for each entry,
    and one that has started is not interrupted by its caller being cancelled.

    The lock is kept in hass.data because a reload builds a new coordinator
    while a renewal of the old one can still be waiting for its answer.
    """
    locks: dict[str, asyncio.Lock] = hass.data.setdefault(DATA_TOKEN_LOCKS, {})
    lock = locks.setdefault(entry.entry_id, asyncio.Lock())
    # A caller cancelled here has not started anything. Past it the task owns
    # the lock, since it can outlive the caller.
    await lock.acquire()
    task = async_create_renewal_task(hass, _renew(hass, entry))
    task.add_done_callback(lambda _task: lock.release())
    return await async_wait_renewal(task)


async def _renew(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Exchange the refresh token, with the entry's lock held."""
    from .cloud_api import PhilipsCloudAPI

    async_check_running(hass)
    # Read under the lock: the renewal before this one replaced it.
    refresh_token = entry.data.get(CONF_CLOUD_REFRESH_TOKEN, "")

    def check_login() -> None:
        """Raise when the entry was removed, or logged in again, meanwhile."""
        if (
            hass.config_entries.async_get_entry(entry.entry_id) is None
            or entry.data.get(CONF_CLOUD_REFRESH_TOKEN, "") != refresh_token
        ):
            raise CloudConnectionError("The login changed during the token renewal")

    api = PhilipsCloudAPI()
    try:
        tokens = await api.refresh_tokens(
            refresh_token, entry.data.get(CONF_OAUTH_CLIENT, OAUTH_CLIENT_HOMEID)
        )
    except CloudAuthError:
        # The old token being refused says nothing about the new login.
        check_login()
        raise
    finally:
        await api.close()
    check_login()
    new_refresh = tokens.get("refresh_token", refresh_token)
    if new_refresh != refresh_token:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_CLOUD_REFRESH_TOKEN: new_refresh}
        )
    return tokens


@callback
def async_forget_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Drop the lock of a removed entry."""
    hass.data.get(DATA_TOKEN_LOCKS, {}).pop(entry_id, None)
