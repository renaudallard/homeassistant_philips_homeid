"""Tests for the MQTT reconnect loop's handling of a rejected token."""

import threading
import time
from collections import deque
from unittest.mock import MagicMock

from custom_components.philips_homeid.mqtt_api import (
    MQTT_KEEPALIVE,
    MQTT_RECONNECT_MAX_DELAY,
    MQTT_STABLE_TIME,
    MqttCredentialsRejected,
    PhilipsMQTTClient,
)


class _NoWaitEvent(threading.Event):
    """A stop event that never actually sleeps, so the backoff runs instantly."""

    def __init__(self):
        super().__init__()
        self.waits = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return super().wait(0)


def _client(credential_refresh):
    client = PhilipsMQTTClient.__new__(PhilipsMQTTClient)
    client._credential_refresh = credential_refresh
    client._stop = _NoWaitEvent()
    client._lock = threading.Lock()
    client._reconnect_lock = threading.Lock()
    client._reconnecting_lock = threading.Lock()
    client._reconnecting = True
    client._connected = False
    client._connect_time = 0.0
    client._reconnect_delay = 1.0
    client._teardown_client = MagicMock()
    client._client = None
    # A link that comes up reports itself connected, as on_connect does.
    client.connect = MagicMock(
        side_effect=lambda *_: setattr(client, "_connected", True)
    )
    # Reconnect cancels the getPort queue for the dropped session.
    client._port_queue = deque()
    client._inflight_port = None
    client._inflight_cid = None
    client._pump_timer = None
    return client


def test_rejected_credentials_stop_the_loop():
    """A dead refresh token must not be retried forever.

    Reauth is started by the credential_refresh callable; the loop's job is
    to stop rather than back off against an account that will keep saying no.
    """
    calls = []

    def refresh():
        calls.append(1)
        raise MqttCredentialsRejected("Token refresh rejected: invalid_grant")

    client = _client(refresh)
    client._reconnect_with_backoff()

    assert len(calls) == 1
    client.connect.assert_not_called()
    assert client._reconnecting is False


def test_a_disconnected_client_is_stopped():
    client = _client(None)
    assert not client.stopped

    client.disconnect()

    assert client.stopped


def test_transient_failure_retries_then_succeeds():
    """An ordinary failure still backs off and retries."""
    calls = []

    def refresh():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("cloud unreachable")
        return "token", "sig"

    client = _client(refresh)
    client._reconnect_with_backoff()

    assert len(calls) == 3
    client.connect.assert_called_once_with("token", "sig")
    assert client._reconnecting is False


def test_only_one_caller_can_claim_the_reconnect():
    """The claim decides who owns the client, so it must be atomic.

    on_disconnect runs on the paho network thread while the proactive
    refresh runs on the event loop. Both reading the flag as False meant two
    reconnect threads, and the loser's finally then cleared a flag the
    winner still held.
    """
    client = _client(lambda: ("t", "s"))
    client._reconnecting = False

    assert client.claim_reconnect() is True
    assert client.claim_reconnect() is False

    client.release_reconnect()
    assert client.claim_reconnect() is True


def test_a_reconnect_thread_leaves_a_restored_link_alone():
    """Another reconnect winning the race must not have its client torn down."""
    client = _client(lambda: ("token", "sig"))
    client._connected = True

    client._reconnect_with_backoff()

    client._teardown_client.assert_not_called()
    client.connect.assert_not_called()


def _reconnect_then_drop(client, lasted):
    """Run one successful reconnect whose link then lasts that many seconds."""
    client._reconnect_with_backoff()
    client._connected = True
    client._connect_time = time.monotonic() - lasted
    client.claim_reconnect()  # keeps on_disconnect from starting a thread
    client._on_disconnect(client._client, None, None, "Unspecified error")


def test_a_link_that_keeps_dropping_is_retried_ever_more_slowly():
    """Each reconnect renews the login, so a broker that accepts and then
    drops the link must not be asked again every second or two.
    """
    client = _client(lambda: ("token", "sig"))

    for _ in range(30):
        _reconnect_then_drop(client, lasted=1)

    assert client._stop.waits[:4] == [1.0, 1.5, 2.25, 3.375]
    assert client._stop.waits[-1] == MQTT_RECONNECT_MAX_DELAY


def test_a_link_that_lasted_is_reconnected_at_once():
    client = _client(lambda: ("token", "sig"))
    for _ in range(5):
        _reconnect_then_drop(client, lasted=1)

    _reconnect_then_drop(client, lasted=MQTT_STABLE_TIME)
    _reconnect_then_drop(client, lasted=1)

    assert client._stop.waits[-1] == 1.0


def test_a_planned_reconnect_forgets_the_backoff_of_an_earlier_outage():
    """The proactive refresh replaces the link, and with it the time it began."""
    client = _client(lambda: ("token", "sig"))
    client._reconnect_delay = MQTT_RECONNECT_MAX_DELAY
    client._connected = True
    client._connect_time = time.monotonic() - 3000
    del client._teardown_client

    client._teardown_client()

    assert client._connected is False
    assert client._reconnect_delay == 1.0


def test_time_spent_disconnected_does_not_count_as_a_lasting_link():
    client = _client(lambda: ("token", "sig"))
    client._reconnect_delay = MQTT_RECONNECT_MAX_DELAY
    client._connect_time = time.monotonic() - 3000
    del client._teardown_client

    client._teardown_client()

    assert client._reconnect_delay == MQTT_RECONNECT_MAX_DELAY


def test_a_silent_link_is_noticed_before_it_counts_as_lasting():
    """paho drops a link that stopped answering after two keepalives."""
    assert MQTT_STABLE_TIME > 3 * MQTT_KEEPALIVE


def test_a_drop_while_the_reconnect_ends_is_not_missed():
    """on_disconnect starts nothing while the loop still owns the reconnect,
    so the loop has to look again once it has let go.
    """
    client = _client(lambda: ("token", "sig"))
    restored = threading.Event()

    def connect(*_):
        client._connected = True
        if client.connect.call_count == 1:
            client._on_disconnect(client._client, None, None, "Unspecified error")
        else:
            restored.set()

    client.connect = MagicMock(side_effect=connect)
    client._reconnect_with_backoff()

    assert restored.wait(5)
    assert client._connected
    assert client.connect.call_count == 2


def test_no_reconnect_follows_a_disconnect():
    client = _client(lambda: ("token", "sig"))
    client.connect = MagicMock(side_effect=lambda *_: client._stop.set())

    client._reconnect_with_backoff()

    assert client.connect.call_count == 1
    assert client._reconnecting is False
