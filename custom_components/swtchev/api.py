# Adapted with features from DigitalN/Swtch-Switcher; modified 2026-12-06.
# SPDX-License-Identifier: GPL-3.0-or-later
"""API client for Swtch / Joint Tech EVL007 chargers."""

from __future__ import annotations

import asyncio
import base64
import json
import math
import time
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import (
    CONNECTOR_ID,
    CURRENT_LIMIT_COMPONENT,
    DEFAULT_USERNAME,
    EVSE_ID,
    PAUSE_CURRENT,
)
from .crypto import BODY_IV, SERVER_PUBLIC_KEY, encrypt_body
from .helpers import nested_get
from .webui import WebUiSettings, async_fetch_settings

# Log in again this many seconds before the access token expires
TOKEN_RENEW_MARGIN = 300
WEB_UI_RECHECK_INTERVAL = 60


class SwtchApiError(Exception):
    """Base error for the Swtch API client."""


class SwtchApiConnectionError(SwtchApiError):
    """Raised when the charger cannot be reached."""


class SwtchApiResponseError(SwtchApiError):
    """Raised when the charger returns an unexpected response."""


class SwtchApiAuthError(SwtchApiError):
    """Raised when the token is missing, invalid, or expired."""


class SwtchApiCommandError(SwtchApiError):
    """Raised when the charger refuses a control command."""


@dataclass(frozen=True)
class SwtchCurrentLimit:
    """Current-limit information reported by the charger's connector."""

    amps: float | None
    attribute_type: str | None
    writable: bool
    variable_name: str
    hardware_ceiling: float | None


class SwtchApiClient:
    """Client for the Swtch/Joint Tech local charger API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        password: str | None = None,
        timeout: int = 10,
        username: str | None = None,
    ) -> None:
        """Initialize the API client.

        Without a password, requests are sent unauthenticated (older firmware).
        With one, the client logs in and renews its token by itself. The
        charger keeps only one valid token at a time, so logins are serialized.
        """
        self.session = session
        self.host = host
        self.timeout = timeout
        self.username = username or DEFAULT_USERNAME
        self._username_explicit = username is not None
        self._password_explicit = bool(password)
        self.password = password
        self.token: str | None = None
        self._token_expiry: float | None = None
        self._has_authenticated = False
        self._login_lock = asyncio.Lock()
        self._web_ui_lock = asyncio.Lock()
        self._public_key = SERVER_PUBLIC_KEY
        self._iv = BODY_IV
        self._last_web_ui_fetch = 0.0
        self._web_ui_username: str | None = None
        self._web_ui_password: str | None = None
        self._current_limit: SwtchCurrentLimit | None = None

    def _headers(self) -> dict[str, str]:
        """Build request headers, including auth if a token is set."""
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
            headers["Cookie"] = f"Portal_TOKEN={self.token}"
        return headers

    async def _request(
        self, method: str, path: str, body: Any = None, error_body_ok: bool = False
    ) -> Any:
        """Perform a request against the charger's local API.

        With error_body_ok, a 500 response is returned as JSON too, since the
        charger reports login and command failures that way.
        """
        url = f"http://{self.host}/api{path}"
        try:
            async with self.session.request(
                method,
                url,
                headers=self._headers(),
                json=body,
                timeout=aiohttp.ClientTimeout(total=self.timeout),
            ) as resp:
                if resp.status == 401:
                    raise SwtchApiAuthError(
                        "Authorization header required or token rejected"
                    )
                if resp.status != 200 and not (error_body_ok and resp.status == 500):
                    raise SwtchApiResponseError(
                        f"Unexpected status {resp.status} from {path}"
                    )
                try:
                    return await resp.json(content_type=None)
                except ValueError as err:
                    raise SwtchApiResponseError(
                        f"Invalid JSON response from {path}"
                    ) from err
        except asyncio.TimeoutError as err:
            raise SwtchApiConnectionError(
                f"Timed out connecting to charger at {self.host}"
            ) from err
        except aiohttp.ClientError as err:
            raise SwtchApiConnectionError(
                f"Error connecting to charger at {self.host}: {err}"
            ) from err

    async def _login(self) -> None:
        """Log in and store the new access token; hold the login lock."""
        try:
            await self._try_login()
        except SwtchApiAuthError as first_error:
            # A firmware update may have changed the encryption key; the
            # rejection looks the same as a changed factory password.
            if await self._update_from_web_ui(force=self._has_authenticated):
                try:
                    await self._try_login()
                    return
                except SwtchApiAuthError as err:
                    first_error = err
            if (
                self._web_ui_password
                and self._web_ui_password != self.password
            ):
                current_password = self.password
                current_username = self.username
                self.password = self._web_ui_password
                if not self._username_explicit and self._web_ui_username:
                    self.username = self._web_ui_username
                try:
                    await self._try_login()
                    return
                except SwtchApiAuthError:
                    self.password = current_password
                    self.username = current_username
                except SwtchApiError:
                    self.password = current_password
                    self.username = current_username
                    raise
            raise first_error

    async def _try_login(self) -> None:
        """Send one login request and store the new access token."""
        self.token = None
        result = await self._request(
            "POST",
            "/Login",
            encrypt_body(
                {"username": self.username, "password": self.password},
                self._public_key,
                self._iv,
            ),
            error_body_ok=True,
        )
        token = nested_get(result, ("data", "accessToken"))
        if nested_get(result, ("code",)) != 200 or not isinstance(token, str):
            raise SwtchApiAuthError(
                f"Login rejected: {nested_get(result, ('msg',), 'no message')}"
            )
        self.token = token
        self._token_expiry = _token_expiry(token)
        self._has_authenticated = True

    async def _update_from_web_ui(self, *, force: bool = False) -> bool:
        """Refresh firmware-provided credentials and crypto settings after auth fails."""
        async with self._web_ui_lock:
            now = time.monotonic()
            if not force and now - self._last_web_ui_fetch < WEB_UI_RECHECK_INTERVAL:
                return False
            self._last_web_ui_fetch = now
            settings = await async_fetch_settings(self.session, self.host, self.timeout)
            if settings is None:
                return False

            previous = (self._public_key, self._iv, self.username, self.password)
            self.use_web_ui_settings(settings)
            return previous != (self._public_key, self._iv, self.username, self.password)

    def use_web_ui_settings(self, settings: WebUiSettings) -> bool:
        """Use the key and IV found in the web UI; return True if they changed.

        The settings are refreshed from the web UI after a rejected login.
        """
        self._web_ui_username = settings.username
        self._web_ui_password = settings.password
        if not self._password_explicit and settings.password:
            self.password = settings.password
        if not self._username_explicit and settings.username:
            self.username = settings.username
        public_key = settings.public_key or self._public_key
        iv = settings.iv or self._iv
        if (public_key, iv) == (self._public_key, self._iv):
            return False
        self._public_key, self._iv = public_key, iv
        return True

    def _token_is_fresh(self) -> bool:
        """Return True if the current token is set and not about to expire."""
        if not self.token:
            return False
        return (
            self._token_expiry is None
            or time.time() < self._token_expiry - TOKEN_RENEW_MARGIN
        )

    async def _ensure_token(self, rejected: str | None = None) -> None:
        """Log in unless another request already got a usable token.

        A new login invalidates the previous token, so concurrent requests
        must share one login instead of each starting their own.
        """
        async with self._login_lock:
            if self._token_is_fresh() and self.token != rejected:
                return
            await self._login()

    async def _get(self, path: str) -> Any:
        """Perform a GET, logging in first and again when needed."""
        if not self.password:
            try:
                return await self._request("GET", path)
            except SwtchApiAuthError:
                # Only fetch the web UI credentials when the charger actually
                # requires authentication; older firmware remains password-free.
                await self._update_from_web_ui()
                if not self.password:
                    raise
                await self._ensure_token()
                return await self._request("GET", path)
        await self._ensure_token()
        token = self.token
        try:
            return await self._request("GET", path)
        except SwtchApiAuthError:
            pass
        # The token was invalidated early, e.g. by a login from the web UI
        await self._ensure_token(rejected=token)
        return await self._request("GET", path)

    async def _post(self, path: str, body: Any) -> Any:
        """Perform an encrypted POST, logging in first and retrying once."""
        if not self.password:
            try:
                return await self._request("POST", path, body, error_body_ok=True)
            except SwtchApiAuthError:
                await self._update_from_web_ui()
                if not self.password:
                    raise
                await self._ensure_token()
                return await self._request("POST", path, body, error_body_ok=True)
        await self._ensure_token()
        token = self.token
        try:
            return await self._request("POST", path, body, error_body_ok=True)
        except SwtchApiAuthError:
            pass
        await self._ensure_token(rejected=token)
        return await self._request("POST", path, body, error_body_ok=True)

    async def async_get_station_info(self) -> Any:
        """Fetch charging station info."""
        return await self._get("/GetChargingStationInfo")

    async def async_get_network_info(self) -> Any:
        """Fetch network info."""
        return await self._get("/GetNetworkInfo")

    async def async_get_current_limit(self) -> SwtchCurrentLimit:
        """Read the connector's settable current limit and hardware ceiling."""
        response = await self._post(
            "/ListComponents",
            encrypt_body(
                {
                    "name": "connector",
                    "evse": {"connectorId": CONNECTOR_ID, "id": EVSE_ID},
                },
                self._public_key,
                self._iv,
            ),
        )
        if nested_get(response, ("code",)) != 200:
            raise SwtchApiResponseError(
                f"Charger rejected /ListComponents: {nested_get(response, ('msg',), 'unknown error')}"
            )

        components = nested_get(response, ("data", "components"))
        variables = (
            components[0].get("variables")
            if isinstance(components, list) and components and isinstance(components[0], dict)
            else None
        )
        if not isinstance(variables, list):
            raise SwtchApiResponseError("Charger returned no connector variables")

        by_name = {
            variable["name"].lower(): variable
            for variable in variables
            if isinstance(variable, dict) and isinstance(variable.get("name"), str)
        }
        limit_variable = by_name.get("realcurrentlimit") or by_name.get("maxcurrent")
        if limit_variable is None:
            raise SwtchApiResponseError(
                "Charger lists neither RealCurrentLimit nor MaxCurrent"
            )

        limit = SwtchCurrentLimit(
            amps=_as_float(limit_variable.get("value")),
            attribute_type=limit_variable.get("attrType"),
            writable=limit_variable.get("mutability") != "ReadOnly",
            variable_name=limit_variable["name"],
            hardware_ceiling=_as_float(
                by_name.get("maxhardcurrent", {}).get("value")
            ),
        )
        self._current_limit = limit
        return limit

    async def async_set_current_limit(self, amps: int) -> None:
        """Set the connector current limit, or raise if the charger refuses it."""
        if amps < PAUSE_CURRENT:
            raise ValueError(f"Current limit must be at least {PAUSE_CURRENT} A")

        limit = self._current_limit or await self.async_get_current_limit()
        if not limit.writable:
            raise SwtchApiCommandError(
                f"Charger reports {limit.variable_name} as read-only"
            )

        variable: dict[str, Any] = {"name": limit.variable_name}
        item: dict[str, Any] = {
            "attributeValue": int(amps),
            "variable": variable,
            "component": {
                "name": CURRENT_LIMIT_COMPONENT,
                "evse": {"id": EVSE_ID, "connectorId": CONNECTOR_ID},
            },
        }
        if limit.attribute_type is not None:
            item["attributeType"] = limit.attribute_type

        response = await self._post(
            "/ocpp/SetVariables",
            encrypt_body(
                {"setVariableData": [item]},
                self._public_key,
                self._iv,
            ),
        )
        if nested_get(response, ("code",)) != 200:
            raise SwtchApiCommandError(
                f"Charger rejected /SetVariables: {nested_get(response, ('msg',), 'unknown error')}"
            )

        results = nested_get(response, ("data", "setVariableResult"))
        if (
            not isinstance(results, list)
            or not results
            or any(
                not isinstance(result, dict)
                or result.get("attributeStatus") != "Accepted"
                for result in results
            )
        ):
            statuses = [
                result.get("attributeStatus")
                for result in results
                if isinstance(result, dict)
            ] if isinstance(results, list) else []
            raise SwtchApiCommandError(
                f"Charger did not accept {limit.variable_name} = {amps} A "
                f"(attributeStatus: {', '.join(map(str, statuses)) or 'none returned'})"
            )


def _as_float(value: Any) -> float | None:
    """Parse a finite charger numeric value."""
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _token_expiry(token: str | None) -> float | None:
    """Read the expiry time from a JWT without verifying it."""
    if not token:
        return None
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None
