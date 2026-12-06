# Adapted from DigitalN/Swtch-Switcher; modified 2026-12-06.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Number platform for charger controls."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.const import UnitOfElectricCurrent
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MIN_CURRENT
from .coordinator import SwtchDataUpdateCoordinator
from .entity import SwtchCoordinatorEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the current-limit number."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([SwtchCurrentLimitNumber(coordinator)])


class SwtchCurrentLimitNumber(SwtchCoordinatorEntity, NumberEntity):
    """The maximum current the charger offers to the car."""

    _attr_device_class = NumberDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_native_min_value = MIN_CURRENT
    _attr_native_step = 1
    _attr_name = "Current limit"

    def __init__(self, coordinator: SwtchDataUpdateCoordinator) -> None:
        """Initialize the control entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.api.host}_current_limit"

    @property
    def available(self) -> bool:
        """Only offer control when the charger reports a writable limit."""
        return super().available and self.coordinator.current_limit is not None

    @property
    def native_max_value(self) -> float:
        """Use the charger's current hardware ceiling."""
        return float(self.coordinator.current_ceiling)

    @property
    def native_value(self) -> float | None:
        """Return the active limit, or the resume limit while paused."""
        limit = self.coordinator.current_limit
        if limit is None:
            return None
        if limit.amps is None:
            return None
        if self.coordinator.paused:
            return float(self.coordinator.resume_current)
        return min(limit.amps, float(self.coordinator.current_ceiling))

    async def async_set_native_value(self, value: float) -> None:
        """Set the current limit in whole amps."""
        await self.coordinator.async_set_current_limit(round(value))
