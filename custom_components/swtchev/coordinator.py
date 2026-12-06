# Adapted with features from DigitalN/Swtch-Switcher; modified 2026-12-06.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Data update coordinator for Swtch EV Charger."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    SwtchApiAuthError,
    SwtchApiClient,
    SwtchApiConnectionError,
    SwtchApiError,
    SwtchApiResponseError,
    SwtchCurrentLimit,
)
from .const import (
    DEFAULT_CURRENT_CEILING,
    DOMAIN,
    MAX_CURRENT_CEILING,
    MIN_CURRENT,
    PAUSE_CURRENT,
)
from .helpers import meter_wh, nested_get

_LOGGER = logging.getLogger(__name__)
_STORE_VERSION = 1


class SwtchDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Manage fetching charger data and serializing its control commands."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: SwtchApiClient,
        scan_interval: int,
        entry_id: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.api = api
        self.link_status: str | None = None
        self._write_lock = asyncio.Lock()
        self._store: Store[dict[str, Any]] = Store(
            hass, _STORE_VERSION, f"{DOMAIN}.{entry_id}"
        )
        self._resume_current: int | None = None
        self.session_energy: float | None = None
        self.session_start_wh: float | None = None
        self.session_plugged_in: bool | None = None
        self.session_last_reset: datetime | None = None

    async def async_load_state(self) -> None:
        """Restore the pause resume-current and session energy across restarts."""
        stored = await self._store.async_load()
        if not stored:
            return

        resume_current = stored.get("resume_current")
        if isinstance(resume_current, int):
            self._resume_current = resume_current

        energy = stored.get("session_energy")
        if isinstance(energy, (int, float)):
            self.session_energy = float(energy)
        start_wh = stored.get("session_start_wh")
        if isinstance(start_wh, (int, float)):
            self.session_start_wh = float(start_wh)
        plugged_in = stored.get("session_plugged_in")
        if isinstance(plugged_in, bool):
            self.session_plugged_in = plugged_in
        last_reset = stored.get("session_last_reset")
        if isinstance(last_reset, str):
            self.session_last_reset = dt_util.parse_datetime(last_reset)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch charger readings; a missing control endpoint doesn't hide sensors."""
        try:
            station_info, network_info = await asyncio.gather(
                self.api.async_get_station_info(),
                self.api.async_get_network_info(),
            )
            if not isinstance(station_info, dict) or not isinstance(network_info, dict):
                self._set_link_status("api_error", "invalid charger response")
                raise UpdateFailed("Charger returned an invalid response")
        except SwtchApiAuthError as err:
            self._set_link_status("auth_failed", err)
            raise ConfigEntryAuthFailed(str(err)) from err
        except SwtchApiConnectionError as err:
            self._set_link_status("unreachable", err)
            raise UpdateFailed(str(err)) from err
        except SwtchApiError as err:
            self._set_link_status("api_error", err)
            raise UpdateFailed(f"API error: {err}") from err

        try:
            current_limit = await self.api.async_get_current_limit()
        except SwtchApiResponseError as err:
            self._set_link_status("api_error", err)
            current_limit = None
        except SwtchApiAuthError as err:
            self._set_link_status("auth_failed", err)
            current_limit = None
        except SwtchApiConnectionError as err:
            self._set_link_status("unreachable", err)
            current_limit = None
        except SwtchApiError as err:
            self._set_link_status("api_error", err)
            current_limit = None
        else:
            if (
                current_limit.amps is None
                or not current_limit.writable
            ):
                self._set_link_status(
                    "api_error", "charger current limit is missing or read-only"
                )
            else:
                self._set_link_status("connected")

        data = {**station_info, "_network": network_info, "_current_limit": current_limit}
        await self._remember_resume_current(current_limit)
        await self._update_session_energy(data)
        return data

    @property
    def current_limit(self) -> SwtchCurrentLimit | None:
        """Return a known writable current limit."""
        limit = (self.data or {}).get("_current_limit")
        if (
            not isinstance(limit, SwtchCurrentLimit)
            or limit.amps is None
            or not limit.writable
        ):
            return None
        return limit

    @property
    def current_ceiling(self) -> int:
        """Return the reported DIP-switch ceiling, with a conservative fallback."""
        limit = (self.data or {}).get("_current_limit")
        reported = limit.hardware_ceiling if isinstance(limit, SwtchCurrentLimit) else None
        if reported is None or not math.isfinite(reported) or reported < MIN_CURRENT:
            return DEFAULT_CURRENT_CEILING
        return min(int(reported), MAX_CURRENT_CEILING)

    @property
    def paused(self) -> bool | None:
        """Whether the charger's current limit is below the charging floor."""
        limit = self.current_limit
        return None if limit is None else limit.amps < MIN_CURRENT

    @property
    def resume_current(self) -> int:
        """Return the remembered current limit, bounded by the hardware ceiling."""
        current = self.current_ceiling if self._resume_current is None else self._resume_current
        return max(MIN_CURRENT, min(current, self.current_ceiling))

    async def async_set_current_limit(self, amps: int) -> None:
        """Set the charge limit, or update the resume limit while paused."""
        if not MIN_CURRENT <= amps <= self.current_ceiling:
            raise HomeAssistantError(
                f"Current limit must be between {MIN_CURRENT} A and "
                f"{self.current_ceiling} A"
            )
        async with self._write_lock:
            if self.paused:
                await self._set_resume_current(amps)
                self.async_update_listeners()
                return
            await self._async_write_current_limit(amps)

    async def async_pause(self) -> None:
        """Pause charging without ending the active charging session."""
        async with self._write_lock:
            limit = self.current_limit
            if limit is None:
                raise HomeAssistantError("The charger current limit is unavailable")
            if limit.amps is not None and limit.amps >= MIN_CURRENT:
                await self._set_resume_current(round(limit.amps))
            await self._async_write_current_limit(PAUSE_CURRENT, remember=False)

    async def async_resume(self) -> None:
        """Resume charging at the remembered current limit."""
        async with self._write_lock:
            await self._async_write_current_limit(self.resume_current)

    async def _async_write_current_limit(self, amps: int, *, remember: bool = True) -> None:
        """Write and refresh the charger state while the write lock is held."""
        try:
            await self.api.async_set_current_limit(amps)
        except SwtchApiError as err:
            raise HomeAssistantError(f"Unable to set charger current limit: {err}") from err
        if remember and amps >= MIN_CURRENT:
            await self._set_resume_current(amps)
        await self.async_refresh()

    async def _remember_resume_current(
        self, limit: SwtchCurrentLimit | None
    ) -> None:
        """Remember a usable limit so pausing can be reversed after a restart."""
        if limit is not None and limit.amps is not None and limit.amps >= MIN_CURRENT:
            await self._set_resume_current(round(limit.amps))

    async def _set_resume_current(self, amps: int) -> None:
        if amps == self._resume_current:
            return
        self._resume_current = amps
        await self._save_state()

    async def _update_session_energy(self, data: dict[str, Any]) -> None:
        """Track the lifetime meter delta while the car is plugged in."""
        occupied = nested_get(data, ("data", "csInfo", "isOccupied"))
        if not isinstance(occupied, bool):
            return

        previous = (
            self.session_energy,
            self.session_start_wh,
            self.session_plugged_in,
            self.session_last_reset,
        )
        meter = meter_wh(data)
        if occupied:
            if self.session_plugged_in is not True:
                self.session_start_wh = meter
                self.session_energy = 0.0
                self.session_last_reset = dt_util.utcnow()
            elif self.session_start_wh is None:
                self.session_start_wh = meter
            self._update_session_value(meter)
            self.session_plugged_in = True
        else:
            if self.session_plugged_in is True:
                self._update_session_value(meter)
            self.session_plugged_in = False

        current = (
            self.session_energy,
            self.session_start_wh,
            self.session_plugged_in,
            self.session_last_reset,
        )
        if current != previous:
            await self._save_state()

    def _update_session_value(self, meter: float | None) -> None:
        if meter is not None and self.session_start_wh is not None:
            self.session_energy = round((meter - self.session_start_wh) / 1000, 4)

    async def _save_state(self) -> None:
        """Persist the small amount of state needed after Home Assistant restarts."""
        await self._store.async_save(
            {
                "resume_current": self._resume_current,
                "session_energy": self.session_energy,
                "session_start_wh": self.session_start_wh,
                "session_plugged_in": self.session_plugged_in,
                "session_last_reset": (
                    self.session_last_reset.isoformat()
                    if self.session_last_reset
                    else None
                ),
            }
        )

    def _set_link_status(self, status: str, reason: object | None = None) -> None:
        """Log a link-state transition and expose it to the health sensor."""
        if status == self.link_status:
            return
        self.link_status = status
        if status == "connected":
            _LOGGER.info("Charger link is connected")
        else:
            _LOGGER.warning("Charger link is %s: %s", status, reason or "no details")
