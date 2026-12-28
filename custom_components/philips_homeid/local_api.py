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
"""Local API client for Philips HomeID devices."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any, ClassVar

import aiohttp

# Re-export models and constants so existing imports from local_api still work
from .local_models import (  # noqa: F401
    _MODEL_PORT_MAP,
    AIRFRYER_STATUS_COOKING,
    AIRFRYER_STATUS_FINISH,
    AIRFRYER_STATUS_IDLE,
    AIRFRYER_STATUS_MAINMENU,
    AIRFRYER_STATUS_MAINTAIN,
    AIRFRYER_STATUS_PAIRING,
    AIRFRYER_STATUS_PARASETTING,
    AIRFRYER_STATUS_PAUSED,
    AIRFRYER_STATUS_POWERSAVE,
    AIRFRYER_STATUS_PRECOOK,
    AIRFRYER_STATUS_SETTING,
    AIRFRYER_STATUS_STANDBY,
    AIRFRYER_STATUS_USER_ACTION,
    DEFAULT_PRODUCT_ID,
    DEFAULT_PROTOCOL_VERSION,
    PORT_AIR,
    PORT_AIRFRYER,
    PORT_AUTOCOOK,
    PORT_COMMAND,
    PORT_COMMAND_BASICRECIPE,
    PORT_CONTROL,
    PORT_DEVCURRSTATE,
    PORT_DEVICE,
    PORT_FIRMWARE,
    PORT_FLTSTS,
    PORT_HERMESAC,
    PORT_MACHINESTATUS,
    PORT_NUTRIMAX,
    PORT_RECIPE,
    PORT_SECURITY,
    PORT_STATUS,
    PORT_VENUS1AF,
    PORT_VENUSAF,
    PROBE_PORTS,
    VENUS_STYLE_PORTS,
    LocalDeviceInfo,
    LocalDeviceState,
    PhilipsCondorAuth,
    PhilipsCrypto,
    bracket_ipv6,
    keep_warm_method_for_port,
    parse_ssdp_device,
    parse_zeroconf_device,
)

# The connect budget covers the pool wait, the TCP connect and the TLS
# handshake. Without it an appliance that accepts the socket and then goes
# quiet, which is how these devices fail when their web server wedges,
# only trips the total timeout, and that one raises a bare TimeoutError
# carrying no message at all. The handshake is nearly the whole cost of a
# request here, a steady 1.8s on an HD9280 over a quiet network, against
# 50ms for the exchange that follows it.
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10, connect=7)

_LOGGER = logging.getLogger(__name__)


def _describe(err: BaseException) -> str:
    """Render an exception for a log line.

    Not every exception carries a message: a timeout raises a bare
    TimeoutError, which prints as nothing at all and leaves a line that stops
    at its colon, so the type name stands in when there is no text.
    """
    text = str(err)
    name = type(err).__name__
    return f"{name}: {text}" if text else name


class EncryptionError(Exception):
    """Raised when a command for an encrypted device cannot be encrypted."""


class PhilipsLocalAPI:
    """Local API client for Philips HomeID devices."""

    def __init__(self, session: aiohttp.ClientSession | None = None) -> None:
        """Initialize the local API client."""
        self._session = session
        self._own_session = session is None
        # Set during get_full_state when a probe hits a transient failure
        # (429/timeout/connection error) rather than an authoritative
        # "not supported" response, so a momentary glitch cannot cache a
        # permanent negative device-type verdict.
        self._probe_transient = False
        # True when the last request got no answer at all, as opposed to an
        # answer we could not use. Every port of a device sits behind the
        # same socket, so one unanswered read says the rest are pointless.
        self._no_response = False

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session."""
        if self._session is None:
            # Disable certificate verification (devices use self-signed certs)
            connector = aiohttp.TCPConnector(ssl=False)
            self._session = aiohttp.ClientSession(connector=connector)
        return self._session

    async def close(self) -> None:
        """Close the session if we own it."""
        if self._own_session and self._session:
            await self._session.close()
            self._session = None

    @staticmethod
    def _scheme(device: LocalDeviceInfo) -> str:
        """Return URL scheme for a device."""
        return "https" if device.use_https else "http"

    @staticmethod
    def _airfryer_port(device: LocalDeviceInfo) -> str:
        """Return the airfryer port name for a device."""
        if isinstance(device.airfryer_port, str):
            return device.airfryer_port
        return PORT_AIRFRYER

    def _build_url(
        self,
        device: LocalDeviceInfo,
        port_name: str,
        product_id: int | None = None,
    ) -> str:
        """Build URL for device endpoint."""
        pid = product_id if product_id is not None else device.product_id
        return (
            f"{self._scheme(device)}://{device.ip_address}/di/v{device.protocol_version}"
            f"/products/{pid}/{port_name}"
        )

    def _prepare_body(
        self, device: LocalDeviceInfo, data: dict[str, Any] | None
    ) -> tuple[str | None, bool]:
        """Prepare request body, encrypting if needed.

        Returns: (body_string, is_encrypted)
        """
        if data is None:
            return None, False

        json_str = json.dumps(data)

        if device.encryption_key:
            encrypted = PhilipsCrypto.encrypt(json_str, device.encryption_key)
            if encrypted is None:
                # Falling back to plaintext would put the command on the wire
                # in the clear for a device that mandates encryption, and it
                # would be rejected anyway. The read path refuses to hand back
                # undecryptable data for the same reason.
                raise EncryptionError(
                    f"Cannot encrypt command for {device.ip_address}: "
                    "the encryption key is not usable"
                )
            return encrypted, True

        return json_str, False

    async def _request(
        self,
        device: LocalDeviceInfo,
        port_name: str,
        method: str = "GET",
        data: dict[str, Any] | None = None,
        _retry: bool = True,
        product_id: int | None = None,
    ) -> dict[str, Any] | None:
        """Make a request to the device."""
        self._no_response = False
        session = await self._get_session()
        url = self._build_url(device, port_name, product_id)

        headers = {
            "Content-Type": "application/json",
            "Connection": "keep-alive",
        }

        # Add authentication if available
        if device.credentials:
            headers["Authorization"] = device.credentials
            _LOGGER.debug("Using cached credentials")

        # Prepare body (encrypt if device has encryption_key)
        try:
            body, _ = self._prepare_body(device, data)
        except EncryptionError as err:
            _LOGGER.error("%s", err)
            return None

        try:
            _LOGGER.debug("Request: %s %s", method, url)

            if method == "GET":
                async with session.get(
                    url, headers=headers, timeout=REQUEST_TIMEOUT
                ) as resp:
                    result, should_retry = await self._handle_response(device, resp)
                    if should_retry and _retry:
                        return await self._request(
                            device,
                            port_name,
                            method,
                            data,
                            _retry=False,
                            product_id=product_id,
                        )
                    return result
            elif method == "PUT":
                async with session.put(
                    url, headers=headers, data=body, timeout=REQUEST_TIMEOUT
                ) as resp:
                    result, should_retry = await self._handle_response(device, resp)
                    if should_retry and _retry:
                        return await self._request(
                            device,
                            port_name,
                            method,
                            data,
                            _retry=False,
                            product_id=product_id,
                        )
                    return result
            elif method == "POST":
                async with session.post(
                    url, headers=headers, data=body, timeout=REQUEST_TIMEOUT
                ) as resp:
                    result, should_retry = await self._handle_response(device, resp)
                    if should_retry and _retry:
                        return await self._request(
                            device,
                            port_name,
                            method,
                            data,
                            _retry=False,
                            product_id=product_id,
                        )
                    return result

            else:
                _LOGGER.error("Unsupported HTTP method: %s for %s", method, url)
                return None

        # Anything the device throws back leaves the caller with None, which
        # it already handles as an unreachable device. A read that fails is
        # the coordinator's to report, and it says once per cycle that the
        # device did not answer, so logging every port of every poll at error
        # level only fills the log of anyone whose appliance is unplugged. A
        # command has no such report behind it and stays visible.
        except Exception as err:  # noqa: BLE001
            level = logging.DEBUG if method == "GET" else logging.ERROR
            _LOGGER.log(
                level, "Request failed for %s %s: %s", method, url, _describe(err)
            )
            self._probe_transient = True
            self._no_response = True
            return None

    async def _handle_response(
        self, device: LocalDeviceInfo, resp: aiohttp.ClientResponse
    ) -> tuple[dict[str, Any] | None, bool]:
        """Handle API response, including authentication challenges.

        For devices with an encryption_key, the response body is
        base64-encoded AES/CBC/PKCS7 ciphertext that must be decrypted.

        Returns: (result, should_retry)
        """
        if resp.status == 200:
            text = await resp.text()

            # Decrypt if device uses AES encryption. A decryption failure on
            # an encrypted device means the response is unusable - returning
            # the ciphertext as {"raw": ...} would lie to write callers that
            # treat any non-None result as success.
            if device.encryption_key:
                decrypted = PhilipsCrypto.decrypt(text, device.encryption_key)
                if decrypted is None:
                    _LOGGER.warning("Failed to decrypt response from encrypted device")
                    return None, False
                text = decrypted

            try:
                return json.loads(text), False
            except (json.JSONDecodeError, ValueError):
                # The security port hands back the device AES key as a bare
                # hex string, which lands here rather than in the JSON branch.
                # Log the size so this path can never print a credential.
                _LOGGER.debug("Non-JSON response (%d chars)", len(text))
                return {"raw": text}, False

        elif resp.status == 401:
            # A refused request says nothing about whether the port exists, so
            # it must not let get_full_state cache a negative device-type
            # verdict. A 401 that the retry below settles costs at most one
            # poll cycle of probing; one that doesn't would otherwise decide
            # the device is not an airfryer for good.
            self._probe_transient = True

            # Handle authentication challenge
            challenge = resp.headers.get("WWW-Authenticate")
            # The header value is the scheme plus the base64 challenge nonce,
            # which feeds the Authorization response, so log the size only.
            _LOGGER.debug(
                "Got 401 challenge (%d chars)", len(challenge) if challenge else 0
            )
            if challenge and device.client_id and device.client_secret:
                credentials = PhilipsCondorAuth.create_credentials(
                    challenge, device.client_id, device.client_secret
                )
                if credentials:
                    device.credentials = credentials
                    _LOGGER.info("Created new credentials from challenge, will retry")
                    return None, True  # Retry with new credentials
            else:
                _LOGGER.warning(
                    "Unauthorized - no credentials available (client_id=%s, client_secret=%s)",
                    bool(device.client_id),
                    bool(device.client_secret),
                )
            return None, False

        elif resp.status == 429:
            _LOGGER.warning("Device busy (429)")
            self._probe_transient = True
            return None, False

        else:
            text = await resp.text()
            _LOGGER.warning("Request failed (%s): %s", resp.status, text[:200])
            return None, False

    async def get_status(self, device: LocalDeviceInfo) -> dict[str, Any] | None:
        """Get device status."""
        return await self._request(device, PORT_STATUS)

    async def get_air_quality(self, device: LocalDeviceInfo) -> dict[str, Any] | None:
        """Get air quality data (for air purifiers)."""
        return await self._request(device, PORT_AIR)

    async def get_filter_status(self, device: LocalDeviceInfo) -> dict[str, Any] | None:
        """Get filter status."""
        return await self._request(device, PORT_FLTSTS)

    @staticmethod
    def _apply_device_info(device: LocalDeviceInfo, info: dict[str, Any]) -> None:
        """Copy metadata from a /device response onto the device.

        The two firmware families spell these fields differently, hence the
        pairs. Only fields the response actually carries are written, so an
        authenticated read cannot blank out what discovery already found.
        """
        for attr, keys in (
            ("cpp_id", ("DeviceId", "cppId")),
            ("model_name", ("modelid", "ModelName")),
            ("model_number", ("type", "ModelNumber")),
            ("friendly_name", ("name", "FriendlyName")),
        ):
            for key in keys:
                value = info.get(key)
                if value:
                    setattr(device, attr, str(value))
                    break

    async def get_device_info(self, device: LocalDeviceInfo) -> dict[str, Any] | None:
        """Get device information, copying its metadata onto the device.

        The probe runs unauthenticated and a device that answers 401 tells it
        nothing about itself, so this authenticated read is where the model
        and name usually arrive.
        """
        info = await self._request(device, PORT_DEVICE)
        if info:
            self._apply_device_info(device, info)
        return info

    async def exchange_encryption_key(self, device: LocalDeviceInfo) -> str | None:
        """Fetch AES encryption key from device /security endpoint.

        The key exchange uses product_id=0 and requires authentication.
        Returns the hex-encoded encryption key, or None on failure.
        """
        result = await self._request(device, PORT_SECURITY, product_id=0)
        if result:
            # The response carries the key either raw or wrapped in JSON. A
            # device that reports it as a number has to end up as a string
            # too, or it gets stored as one and breaks the first write.
            raw = result.get("raw", result.get("key", ""))
            key = "" if raw is None else str(raw).strip()

            if key:
                device.encryption_key = key
                _LOGGER.info(
                    "Obtained encryption key for %s (%d chars)",
                    device.ip_address,
                    len(key),
                )
                return key
            _LOGGER.warning("Empty encryption key from %s", device.ip_address)
        else:
            _LOGGER.warning("Failed to fetch encryption key from %s", device.ip_address)
        return None

    async def get_firmware_info(self, device: LocalDeviceInfo) -> dict[str, Any] | None:
        """Get firmware version info from device.

        The firmware port uses product_id=0.
        Returns dict with 'version' (installed) and optionally 'upgrade' (available).
        """
        return await self._request(device, PORT_FIRMWARE, product_id=0)

    async def set_power(self, device: LocalDeviceInfo, power_on: bool) -> bool:
        """Set device power state."""
        data = {"pwr": "1" if power_on else "0"}
        result = await self._request(device, PORT_STATUS, method="PUT", data=data)
        return result is not None

    async def set_mode(self, device: LocalDeviceInfo, mode: str) -> bool:
        """Set device mode (e.g., 'A' for auto, 'M' for manual, 'S' for sleep)."""
        data = {"mode": mode}
        result = await self._request(device, PORT_STATUS, method="PUT", data=data)
        return result is not None

    async def set_fan_speed(self, device: LocalDeviceInfo, speed: str) -> bool:
        """Set fan speed (e.g., '1', '2', '3', 't' for turbo, 's' for silent)."""
        data = {"om": speed}
        result = await self._request(device, PORT_STATUS, method="PUT", data=data)
        return result is not None

    async def set_child_lock(self, device: LocalDeviceInfo, locked: bool) -> bool:
        """Set child lock state."""
        data = {"cl": locked}
        result = await self._request(device, PORT_STATUS, method="PUT", data=data)
        return result is not None

    # EP/SM espresso machine methods (e.g. EP2520). The "command" port's
    # "power" field is a mode enum, not a boolean: 2 = on, 1 = standby/off
    # (0 is the idle readback value). Confirmed on a real EP2520 by capturing
    # the HomeID app's local HTTPS traffic.
    async def set_espresso_power(self, device: LocalDeviceInfo, power_on: bool) -> bool:
        """Power an espresso machine on (2) or to standby (1)."""
        data = {"power": 2 if power_on else 1}
        result = await self._request(device, PORT_COMMAND, method="PUT", data=data)
        return result is not None

    async def get_espresso_status(
        self, device: LocalDeviceInfo
    ) -> dict[str, Any] | None:
        """Read the espresso machinestatus port (contains mainstate)."""
        return await self._request(device, PORT_MACHINESTATUS)

    async def espresso_brew(
        self,
        device: LocalDeviceInfo,
        recipe_id: int,
        prim_dose: int,
        *,
        gr_dose: int = 2,
        sec_dose: int = 0,
        temperature: int = 2,
        nr_of_brews: int = 0,
    ) -> bool:
        """Start a brew via the command/BasicRecipe sub-port.

        The machine must already be powered on and ready (mainstate 2).
        Confirmed drinks on EP2520: espresso = RecipeBookId 2 / PrimDose 40 ml,
        coffee = RecipeBookId 6 / PrimDose 120 ml. PrimDose is the water volume
        in ml; GrDose is the grind/coffee dose; randnr is a per-request nonce.
        """
        data = {
            "RecipeBookId": recipe_id,
            "GrDose": gr_dose,
            "PrimDose": prim_dose,
            "SecDose": sec_dose,
            "Temperature": temperature,
            "NrOfBrews": nr_of_brews,
            "randnr": secrets.randbelow(2**31),
        }
        result = await self._request(
            device, PORT_COMMAND_BASICRECIPE, method="PUT", data=data
        )
        return result is not None

    # Airfryer-specific methods
    # Mapping between Venus and SPECTRE JSON property names.
    # Venus (HD9875/HD9876/HD9880) uses different keys than
    # SPECTRE (HD9280/HD9285/HD9255). Format: {venus_key: spectre_key}
    # The short names of the FUSION ports (probe_rqrd, drw_opn) do not belong
    # here: the local port has probe_required and drawer_open in full.
    _VENUS_KEY_MAP: ClassVar[dict[str, str]] = {
        "disp_time": "cur_time",
        "total_time": "time",
        "method": "preset",
        "current_temp": "cur_temp",
    }
    _SPECTRE_KEY_MAP: ClassVar[dict[str, str]] = {
        v: k for k, v in _VENUS_KEY_MAP.items()
    }

    @staticmethod
    def _normalize_venus_response(data: dict[str, Any]) -> dict[str, Any]:
        """Normalize Venus response keys to SPECTRE format for reading."""
        for venus_key, spectre_key in PhilipsLocalAPI._VENUS_KEY_MAP.items():
            if venus_key in data and spectre_key not in data:
                data[spectre_key] = data[venus_key]
        return data

    @staticmethod
    def _normalize_venus_command(data: dict[str, Any]) -> dict[str, Any]:
        """Normalize SPECTRE command keys to Venus format for writing."""
        for spectre_key, venus_key in PhilipsLocalAPI._SPECTRE_KEY_MAP.items():
            if spectre_key in data:
                data[venus_key] = data.pop(spectre_key)
        return data

    @staticmethod
    def _port_for_model(device: LocalDeviceInfo) -> str | None:
        """Return the airfryer port for a known model, or None.

        Checks model_name, model_number, and friendly_name since different
        discovery methods populate different fields.
        """
        candidates = " ".join(
            filter(
                None,
                [device.model_name, device.model_number, device.friendly_name],
            )
        ).upper()
        for prefix, port in _MODEL_PORT_MAP.items():
            if prefix in candidates:
                return port
        return None

    async def get_airfryer_status(
        self, device: LocalDeviceInfo
    ) -> dict[str, Any] | None:
        """Get airfryer status.

        Uses cached port, or model-based lookup, or probes all known ports.
        Normalizes Venus responses to match SPECTRE property names.
        """
        if isinstance(device.airfryer_port, str):
            ports_to_try = [device.airfryer_port]
        else:
            # Try model-based lookup first to avoid probing
            model_port = self._port_for_model(device)
            if model_port:
                ports_to_try = [model_port]
            else:
                ports_to_try = [
                    PORT_AIRFRYER,
                    PORT_VENUSAF,
                    PORT_VENUS1AF,
                    PORT_NUTRIMAX,
                    PORT_HERMESAC,
                ]

        for port in ports_to_try:
            result = await self._request(device, port)
            if result is not None:
                if not isinstance(device.airfryer_port, str):
                    _LOGGER.info(
                        "Device %s responds on airfryer port '%s'",
                        device.ip_address,
                        port,
                    )
                device.airfryer_port = port
                if port in VENUS_STYLE_PORTS:
                    result = self._normalize_venus_response(result)
                return result
            if self._no_response:
                # Nothing answered. The remaining candidates share the same
                # socket, so probing them only spends a timeout each.
                break

        return None

    async def get_device_current_state(
        self, device: LocalDeviceInfo
    ) -> dict[str, Any] | None:
        """Get device current state (Venus devices only).

        Returns voltage, current_temp, current_temp_probe.
        """
        result = await self._request(device, PORT_DEVCURRSTATE)
        if result is not None:
            result = self._normalize_venus_response(result)
        return result

    async def get_autocook_program(
        self, device: LocalDeviceInfo
    ) -> dict[str, Any] | None:
        """Get auto cook program (Venus devices only)."""
        result = await self._request(device, PORT_AUTOCOOK)
        # The body carries a signed program-download URL, so name the program
        # rather than printing the whole thing.
        if result:
            _LOGGER.debug("Autocook program: %s", result.get("UUID", "?"))
        return result

    async def get_recipe_status(self, device: LocalDeviceInfo) -> dict[str, Any] | None:
        """Get recipe status (Venus devices only)."""
        result = await self._request(device, PORT_RECIPE)
        if result:
            _LOGGER.debug("Recipe status keys: %s", sorted(result))
        return result

    async def airfryer_start_cooking(
        self,
        device: LocalDeviceInfo,
        preheat: bool = False,
        temp: int | None = None,
        time_seconds: int | None = None,
        probe_temp: int | None = None,
    ) -> bool:
        """Start cooking on the airfryer.

        Venus uses a 3-step flow: precook → settings → cooking.
        SPECTRE uses a single cooking command.

        probe_temp is the target of a probe cook, which has no time.
        """
        port = self._airfryer_port(device)

        if port in VENUS_STYLE_PORTS:
            # Venus 3-step start: precook → settings → cooking. temp and
            # time_seconds are what the appliance just reported, so the
            # temperature is in its own unit already.
            precook: dict[str, Any] = {
                "status": AIRFRYER_STATUS_PRECOOK,
                "method": 0,
            }
            if port in PROBE_PORTS:
                # A probe cook is method 0 as well, so only this tells it from
                # a manual one. Over FUSION an HD9875 ignores a precook without.
                precook["probe_required"] = probe_temp is not None
            await self._request(device, port, method="PUT", data=precook)

            settings: dict[str, Any] = {}
            if temp is not None:
                settings["temp"] = temp
            if probe_temp is not None:
                settings["temp_probe"] = probe_temp
            elif time_seconds is not None:
                settings["total_time"] = time_seconds
            if (
                settings
                and await self._request(device, port, method="PUT", data=settings)
                is None
            ):
                # The start below still runs, so say so rather than let the
                # appliance cook on whatever it held before.
                _LOGGER.warning(
                    "Venus settings write rejected; starting the cook with "
                    "the settings already on the device"
                )

            start: dict[str, Any] = {"status": AIRFRYER_STATUS_COOKING}
            if preheat:
                start["preheat"] = True
            result = await self._request(device, port, method="PUT", data=start)
            return result is not None

        # SPECTRE: single-step start
        data: dict[str, Any] = {"status": AIRFRYER_STATUS_COOKING}
        if preheat:
            data["preheat"] = True
        result = await self._request(device, port, method="PUT", data=data)
        return result is not None

    async def airfryer_pause(self, device: LocalDeviceInfo) -> bool:
        """Pause the airfryer."""
        port = self._airfryer_port(device)
        data = {"status": AIRFRYER_STATUS_PAUSED}
        result = await self._request(device, port, method="PUT", data=data)
        return result is not None

    async def set_autocook_program(self, device: LocalDeviceInfo, uuid: str) -> bool:
        """Select a built-in Auto-Cook program by UUID (Venus local HTTP).

        APK ConnectKitAutoCookBridge.b() sends only the UUID; the device
        fills in the rest of the program parameters locally.
        """
        if not uuid:
            return False
        result = await self._request(
            device, PORT_AUTOCOOK, method="PUT", data={"UUID": uuid}
        )
        return result is not None

    async def airfryer_stop(self, device: LocalDeviceInfo) -> bool:
        """Stop the airfryer and return to standby.

        Venus uses pause → mainmenu. SPECTRE uses standby.
        """
        port = self._airfryer_port(device)
        if port in VENUS_STYLE_PORTS:
            await self._request(
                device, port, method="PUT", data={"status": AIRFRYER_STATUS_PAUSED}
            )
            result = await self._request(
                device, port, method="PUT", data={"status": "mainmenu"}
            )
            return result is not None
        data = {"status": AIRFRYER_STATUS_STANDBY}
        result = await self._request(device, port, method="PUT", data=data)
        return result is not None

    async def airfryer_set_settings(
        self,
        device: LocalDeviceInfo,
        temp: int | None = None,
        time_seconds: int | None = None,
        temp_unit_fahrenheit: bool = False,
        preset: int | None = None,
        airspeed: int | None = None,
        probe_temp: int | None = None,
        recipe_id: str | None = None,
        raw_temp_unit: bool | None = None,
    ) -> bool:
        """Set airfryer cooking settings.

        Args:
            temp: Target temperature
            time_seconds: Total cooking time in seconds
            temp_unit_fahrenheit: True for Fahrenheit, False for Celsius
            preset: Preset program number
            airspeed: Air speed (1=LOW, 2=HIGH, Venus only)
            probe_temp: Target probe temperature (Venus only)
            recipe_id: Recipe/custom-preset id carried with a preset cook
            raw_temp_unit: Device's current raw temp_unit, echoed verbatim
                to preserve the displayed unit (issue #27). Overrides
                temp_unit_fahrenheit when set.
        """
        port = self._airfryer_port(device)
        data: dict[str, Any] = {"status": AIRFRYER_STATUS_SETTING}
        if temp is not None:
            data["temp"] = temp
        if time_seconds is not None:
            data["time"] = time_seconds
        if airspeed is not None:
            data["airspeed"] = airspeed
        if probe_temp is not None:
            data["temp_probe"] = probe_temp
            data["probe_required"] = True
        if preset is not None:
            data["preset"] = preset
        if recipe_id is not None:
            data["recipe_id"] = recipe_id
        if port in VENUS_STYLE_PORTS:
            # Venus: temp_unit True=Fahrenheit, False=Celsius (standard)
            data["temp_unit"] = (
                raw_temp_unit if raw_temp_unit is not None else temp_unit_fahrenheit
            )
            if (
                port in PROBE_PORTS
                and probe_temp is None
                and (preset is not None or time_seconds is not None)
            ):
                # As in the app, a method or a time is a cook without the probe.
                data["probe_required"] = False
            data = self._normalize_venus_command(data)
        else:
            # SPECTRE: temp_unit True=Fahrenheit, False=Celsius (standard,
            # APK-verified and confirmed on a real HD9280 in issue #27).
            # Echo the device's raw unit when known, else send the preset's
            # own unit.
            data["temp_unit"] = (
                raw_temp_unit if raw_temp_unit is not None else temp_unit_fahrenheit
            )
            if recipe_id is not None:
                # SPECTRE user presets (My Presets) carry an empty step id;
                # the recipe command is incomplete without it (APK
                # SpectreUserPresetSetConverter -> WifiAirfryerPortProperties).
                data["step_id"] = ""
        result = await self._request(device, port, method="PUT", data=data)
        return result is not None

    async def airfryer_keep_warm(
        self,
        device: LocalDeviceInfo,
        time_seconds: int = 3600,
        temp: int = 65,
        raw_temp_unit: bool | None = None,
    ) -> bool:
        """Start keep warm mode on the airfryer.

        Args:
            time_seconds: Keep warm duration in seconds (default 1 hour)
            temp: Keep warm temperature in the appliance's own unit
                (SPECTRE only; Venus keep warm carries no temperature)
            raw_temp_unit: the device's current raw temp_unit, echoed
                verbatim so the appliance keeps the unit it is showing
                (issue #27). Omitted when unknown, as sending a guess could
                flip the unit the other way.
        """
        port = self._airfryer_port(device)
        if port in VENUS_STYLE_PORTS:
            # No temp_unit: the command carries no temperature, as in the app.
            data: dict[str, Any] = {
                "total_time": time_seconds,
                "method": keep_warm_method_for_port(port),
                "status": AIRFRYER_STATUS_MAINTAIN,
            }
        else:
            # SPECTRE: preset=8 (KEEP_WARM), status="cooking"
            data = {
                "time": time_seconds,
                "temp": temp,
                "preset": keep_warm_method_for_port(port),
                "status": AIRFRYER_STATUS_COOKING,
            }
            # Echo the unit the appliance currently shows; omitting it next to
            # a temp makes the device reset to Fahrenheit (issue #27), which
            # read a Celsius keep warm setpoint as Fahrenheit.
            if raw_temp_unit is not None:
                data["temp_unit"] = raw_temp_unit
        result = await self._request(device, port, method="PUT", data=data)
        return result is not None

    async def airfryer_update_settings(
        self,
        device: LocalDeviceInfo,
        temp: int | None = None,
        time_seconds: int | None = None,
        temp_unit_fahrenheit: bool = False,
        is_cooking: bool = False,
        raw_temp_unit: bool | None = None,
        end_probe_cook: bool = False,
    ) -> bool:
        """Update airfryer settings without changing cooking state.

        For SPECTRE: sends only temp/time/temp_unit (no status field).
        For Venus while cooking: pause → set values → resume.
        For Venus while not cooking: send values directly.

        raw_temp_unit is the device's current raw temp_unit, echoed
        verbatim to preserve the displayed unit (issue #27); it overrides
        temp_unit_fahrenheit when set.

        end_probe_cook also clears the probe flag of a Venus.
        """
        port = self._airfryer_port(device)
        data: dict[str, Any] = {}
        if temp is not None:
            data["temp"] = temp
        if time_seconds is not None:
            data["time"] = time_seconds

        if port in VENUS_STYLE_PORTS:
            data["temp_unit"] = (
                raw_temp_unit if raw_temp_unit is not None else temp_unit_fahrenheit
            )
            if end_probe_cook:
                data["probe_required"] = False
            data = self._normalize_venus_command(data)
            if is_cooking:
                # Venus: pause → set → resume (always try to resume)
                await self._request(
                    device,
                    port,
                    method="PUT",
                    data={"status": AIRFRYER_STATUS_PAUSED},
                )
                applied = None
                try:
                    applied = await self._request(device, port, method="PUT", data=data)
                finally:
                    resumed = await self._request(
                        device,
                        port,
                        method="PUT",
                        data={"status": AIRFRYER_STATUS_COOKING},
                    )
                # Both halves matter: reporting only the resume let a rejected
                # settings write look like success, so the entity snapped back
                # to the old value with nothing logged.
                return applied is not None and resumed is not None
        else:
            # SPECTRE: temp_unit True=Fahrenheit, False=Celsius (standard).
            data["temp_unit"] = (
                raw_temp_unit if raw_temp_unit is not None else temp_unit_fahrenheit
            )

        result = await self._request(device, port, method="PUT", data=data)
        return result is not None

    async def set_status_property(
        self,
        device: LocalDeviceInfo,
        key: str,
        value: Any,
    ) -> bool:
        """Set a single property on the device status port."""
        data = {key: value}
        result = await self._request(device, PORT_STATUS, method="PUT", data=data)
        return result is not None

    async def _probe_request(
        self,
        device: LocalDeviceInfo,
        port_name: str,
        product_id: int | None = None,
    ) -> tuple[dict[str, Any] | None, int | None]:
        """Make a probe request, returning (data, status_code).

        Unlike _request, this returns the HTTP status code so the caller
        can distinguish 401 (device exists, needs auth) from connection errors.
        """
        session = await self._get_session()
        url = self._build_url(device, port_name, product_id)
        headers = {"Content-Type": "application/json"}

        try:
            async with session.get(
                url, headers=headers, timeout=REQUEST_TIMEOUT
            ) as resp:
                if resp.status == 200:
                    try:
                        return await resp.json(), resp.status
                    # A body that will not decode is a failed probe.
                    except Exception:  # noqa: BLE001
                        return None, resp.status
                return None, resp.status
        except aiohttp.ClientError as err:
            _LOGGER.debug("Probe connection failed for %s: %s", url, _describe(err))
            return None, None
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Probe unexpected error for %s: %s", url, _describe(err))
            return None, None

    async def _probe_with_protocol(
        self, device: LocalDeviceInfo
    ) -> LocalDeviceInfo | None:
        """Try probing a device with its current protocol setting.

        Any HTTP response (even 401/501) means the device is reachable.
        Returns the device if found, None otherwise.
        """
        ip_address = device.ip_address
        protocol = "HTTPS" if device.use_https else "HTTP"

        # Try device info endpoint with product_id 1 and 0
        reachable = False
        for product_id in (1, 0):
            info, status = await self._probe_request(
                device, PORT_DEVICE, product_id=product_id
            )
            if info:
                _LOGGER.info(
                    "Probed device at %s via %s (product %d): %s",
                    ip_address,
                    protocol,
                    product_id,
                    info.get("name", "?"),
                )
                self._apply_device_info(device, info)
                return device
            if status is None:
                # No HTTP response at all. The other product id lives behind
                # the same socket, so it cannot do better.
                break
            # Any HTTP response means the device is reachable
            reachable = True
            if status in (401, 403):
                # The device is there and wants credentials. It will say the
                # same for the other product id, so stop asking.
                _LOGGER.info(
                    "Device at %s responded with %s via %s on product %d",
                    ip_address,
                    status,
                    protocol,
                    product_id,
                )
                return device
            _LOGGER.debug(
                "Device at %s responded with %s via %s on product %d, trying next",
                ip_address,
                status,
                protocol,
                product_id,
            )

        # Try status endpoint as fallback
        status_data, status = await self._probe_request(device, PORT_STATUS)
        if status_data:
            _LOGGER.info("Got status from %s via %s", ip_address, protocol)
            return device
        if status is not None:
            _LOGGER.info(
                "Device at %s responded with %s via %s on status",
                ip_address,
                status,
                protocol,
            )
            return device
        if reachable:
            # The device answered the info endpoint, just not usefully.
            return device

        return None

    async def probe_device(self, ip_address: str) -> LocalDeviceInfo | None:
        """Probe a device at the given IP to get its information.

        Tries HTTPS (port 443) and HTTP (port 80) concurrently and prefers
        HTTPS: the HTTP result is only used when HTTPS found nothing.
        Tries multiple product IDs and endpoints. A 401 response is treated
        as "device found but needs authentication" rather than a failure.
        """
        https_device = LocalDeviceInfo(
            ip_address=ip_address,
            cpp_id="",
            use_https=True,
        )
        http_device = LocalDeviceInfo(
            ip_address=ip_address,
            cpp_id="",
            use_https=False,
        )

        https_task = asyncio.ensure_future(self._probe_with_protocol(https_device))
        http_task = asyncio.ensure_future(self._probe_with_protocol(http_device))

        try:
            # Prefer HTTPS. Airfryers such as the HD9280 and HD9285 serve
            # only UPnP on port 80 and answer 404 to every API path there,
            # faster than the TLS handshake on 443, so taking whichever
            # answered first saved them as HTTP. Waiting on HTTPS alone
            # keeps a silent port 80 from delaying a device found on 443.
            for task in (https_task, http_task):
                try:
                    result = await task
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Probe task raised: %s", err)
                    continue
                if result:
                    return result
            return None
        finally:
            # Cancel the HTTP probe when HTTPS already answered, or both
            # when we were cancelled, and drain them with
            # return_exceptions=True so a failed probe does not raise here.
            for task in (https_task, http_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(https_task, http_task, return_exceptions=True)

    def _device_unreachable(self, got_data: bool) -> bool:
        """True when nothing has answered and the last read got no reply.

        A poll walks the ports one at a time, so a device that is off or
        whose web server has wedged used to cost a full request timeout per
        port, every cycle. One unanswered read with nothing in hand settles
        it: they all sit behind the same socket.
        """
        return not got_data and self._no_response

    async def get_full_state(self, device: LocalDeviceInfo) -> LocalDeviceState | None:
        """Get the full state of a device."""
        state = LocalDeviceState(device_info=device)
        got_data = False
        self._probe_transient = False
        # A block that is skipped makes no request, so this has to start clean
        # or the previous cycle's failure would cut this one short before it
        # asked the device anything.
        self._no_response = False

        # Try airfryer endpoint (skip if device is known to be non-airfryer)
        # Skip probing if we have no auth material at all (no client_id/secret),
        # since unauthenticated requests hang on some devices.
        airfryer = None
        has_auth = device.credentials or (device.client_id and device.client_secret)
        if device.airfryer_port is not False and has_auth:
            airfryer = await self.get_airfryer_status(device)
            if airfryer:
                got_data = True
                state.properties["airfryer"] = airfryer
                af_status = airfryer.get("status", "")
                state.power_on = af_status in (
                    AIRFRYER_STATUS_COOKING,
                    AIRFRYER_STATUS_PAUSED,
                    AIRFRYER_STATUS_SETTING,
                    AIRFRYER_STATUS_PRECOOK,
                    AIRFRYER_STATUS_PARASETTING,
                    AIRFRYER_STATUS_MAINTAIN,
                    AIRFRYER_STATUS_USER_ACTION,
                    AIRFRYER_STATUS_IDLE,
                    AIRFRYER_STATUS_FINISH,
                )
                _LOGGER.debug("Airfryer status: %s", airfryer)

                # Fetch Venus-specific endpoints
                if device.airfryer_port in VENUS_STYLE_PORTS:
                    dev_state = await self.get_device_current_state(device)
                    if dev_state:
                        for key, value in dev_state.items():
                            if key not in airfryer:
                                airfryer[key] = value
                    autocook = await self.get_autocook_program(device)
                    if autocook:
                        state.properties["autocook"] = autocook
                    recipe = await self.get_recipe_status(device)
                    if recipe:
                        state.properties["recipe"] = recipe
            elif (
                device.airfryer_port is None and has_auth and not self._probe_transient
            ):
                # No port responded after successful auth; not an airfryer.
                # Only cache this if we have auth material (credentials or
                # client_id/secret) and no transient failure (429/timeout/
                # connection error) occurred, otherwise a momentary glitch
                # could permanently misclassify the device until restart.
                device.airfryer_port = False

        if self._device_unreachable(got_data):
            return None

        # Get status/air/filter for non-airfryer devices (air purifiers).
        # Airfryers don't have these endpoints (return 501), so skip to
        # avoid noisy warnings every poll cycle. The verdict is kept the
        # same way as airfryer/espresso: a device without them, such as an
        # espresso machine whose model is not recognised, stops being asked
        # once a poll has settled it, and ports that returned data are kept.
        if not airfryer and device.purifier_port is not False:
            purifier_found = False
            status = await self.get_status(device)
            if status:
                got_data = True
                purifier_found = True
                state.power_on = status.get("pwr") == "1"
                state.properties.update(status)
            elif self._device_unreachable(got_data):
                # No data so far and no reply to this read: the other ports
                # sit behind the same socket, so asking them only spends a
                # timeout each.
                return None

            air = await self.get_air_quality(device)
            if air:
                got_data = True
                purifier_found = True
                state.properties.update(air)
            elif self._device_unreachable(got_data):
                return None

            filters = await self.get_filter_status(device)
            if filters:
                got_data = True
                purifier_found = True
                state.properties.update(filters)

            if purifier_found:
                device.purifier_port = True
            elif (
                device.purifier_port is None and has_auth and not self._probe_transient
            ):
                device.purifier_port = False

        if self._device_unreachable(got_data):
            return None

        # Espresso machines (EP/SM models) expose their state on the
        # "machinestatus" and "configuration" ports. Probe them on
        # non-airfryer devices until a poll settles it: absent for other
        # devices (air purifiers, etc.), so they don't log warnings every
        # poll cycle, or present for the session once they returned data.
        # An espresso machine whose model says so starts out present.
        # Confirmed on EP2520. Skipped without auth, since unauthenticated
        # probes only produce noise.
        if not airfryer and device.espresso_port is not False and has_auth:
            found_any = False
            for port in ("machinestatus", "configuration"):
                espresso_data = await self._request(device, port)
                if espresso_data:
                    got_data = True
                    found_any = True
                    state.properties[port] = espresso_data
                    if port == "machinestatus":
                        # mainstate 1 = standby (off); 2+ = ready/brewing/etc (on).
                        # The default only covers a missing key, so a reported
                        # null still has to be checked or the comparison raises
                        # and takes the whole poll down with it.
                        mainstate = espresso_data.get("mainstate")
                        if mainstate is not None:
                            state.power_on = state.power_on or mainstate >= 2
                elif self._device_unreachable(got_data):
                    # No data so far and no reply to this read: the other
                    # port sits behind the same socket, so asking it only
                    # spends a timeout.
                    break
            if found_any:
                device.espresso_port = True
            elif device.espresso_port is None and not self._probe_transient:
                device.espresso_port = False

        if self._device_unreachable(got_data):
            return None

        # Get firmware version info
        firmware = await self.get_firmware_info(device)
        if firmware:
            got_data = True
            state.properties["firmware"] = firmware

        if not got_data:
            return None

        return state
