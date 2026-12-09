# Adapted from DigitalN/Swtch-Switcher; modified 2026-12-06.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Switch platform for pausing charger output."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import SwtchDataUpdateCoordinator
from .entity import SwtchCoordinatorEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the pause switch."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([SwtchPauseSwitch(coordinator)])


class SwtchPauseSwitch(SwtchCoordinatorEntity, SwitchEntity):
    """Pause charging without changing the charger's Swtch network mode."""

    _attr_name = "Pause charging"

    def __init__(self, coordinator: SwtchDataUpdateCoordinator) -> None:
        """Initialize the switch entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.api.host}_pause"

    @property
    def available(self) -> bool:
        """Only offer pause control when the charger limit is writable."""
        return super().available and self.coordinator.current_limit is not None

    @property
    def is_on(self) -> bool | None:
        """Return whether the charger is currently paused."""
        return self.coordinator.paused

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Pause charging."""
        await self.coordinator.async_pause()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Resume charging at the remembered limit."""
        await self.coordinator.async_resume()
