# Adds session-energy and link-health features from DigitalN/Swtch-Switcher;
# modified 2026-12-06. SPDX-License-Identifier: GPL-3.0-or-later
"""Sensor platform for Swtch EV Charger."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ENERGY_OFFSET, DOMAIN
from .coordinator import SwtchDataUpdateCoordinator
from .entity import SwtchCoordinatorEntity
from .helpers import meter_wh, nested_get


@dataclass(frozen=True, kw_only=True)
class SwtchSensorDescription(SensorEntityDescription):
    """Describe Swtch sensor entity."""

    path: tuple = ()
    value_type: str = "raw"
    interface: str | None = None
    interface_field: str | None = None


SENSORS: tuple[SwtchSensorDescription, ...] = (
    SwtchSensorDescription(
        key="status",
        name="Status",
        path=("data", "csInfo", "evses", 0, "connectors", 0, "availablity"),
    ),
    SwtchSensorDescription(
        key="cp_status",
        name="CP Status",
        path=("data", "csInfo", "evses", 0, "connectors", 0, "cpStatus"),
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SwtchSensorDescription(
        key="voltage",
        name="Voltage",
        path=("data", "csInfo", "evses", 0, "connectors", 0, "voltage"),
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        value_type="float",
        entity_registry_visible_default=False,
    ),
    SwtchSensorDescription(
        key="current",
        name="Current",
        path=("data", "csInfo", "evses", 0, "connectors", 0, "current"),
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        value_type="float",
        entity_registry_visible_default=False,
    ),
    SwtchSensorDescription(
        key="power",
        name="Power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_unit_of_measurement=UnitOfPower.KILO_WATT,  # Show power in kW by default without changing the math
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        value_type="power",
    ),
    SwtchSensorDescription(
        key="meter_raw",
        name="Meter Raw",
        path=("data", "csInfo", "evses", 0, "connectors", 0, "Meter"),
        suggested_display_precision=0,
        state_class=SensorStateClass.MEASUREMENT,
        value_type="int",  # meter_raw is presented as a float, but decimals are always zero
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SwtchSensorDescription(
        key="energy",
        name="Energy",
        path=("data", "csInfo", "evses", 0, "connectors", 0, "Meter"),
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,  # Meter is in 0.1 Wh; native_value divides by 10
        suggested_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,  # Show energy in kWh by default without changing the math
        suggested_display_precision=1,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_type="energy",
    ),
    SwtchSensorDescription(
        key="firmware",
        name="Firmware",
        path=("data", "csInfo", "chargingStation", "firmwareVersion"),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="mode",
        name="Mode",
        path=("data", "csInfo", "chargingMode"),
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SwtchSensorDescription(
        key="ethernet_ip",
        name="Ethernet IP",
        interface="eth0",
        interface_field="ip",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="ethernet_dns",
        name="Ethernet DNS",
        interface="eth0",
        interface_field="dns",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="ethernet_gateway",
        name="Ethernet Gateway",
        interface="eth0",
        interface_field="gateway",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="ethernet_netmask",
        name="Ethernet Netmask",
        interface="eth0",
        interface_field="netmask",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="ethernet_mac_address",
        name="Ethernet MAC Address",
        interface="eth0",
        interface_field="macAddress",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="ethernet_state",
        name="Ethernet State",
        interface="eth0",
        interface_field="state",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="ethernet_online",
        name="Ethernet Online",
        interface="eth0",
        interface_field="isOnline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_ip",
        name="Wi-Fi IP",
        interface="wlan0",
        interface_field="ip",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_signal",
        name="Wi-Fi Signal",
        interface="wlan0",
        interface_field="dbm",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement="dBm",
        state_class=SensorStateClass.MEASUREMENT,
        value_type="float",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_dns",
        name="Wi-Fi DNS",
        interface="wlan0",
        interface_field="dns",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_gateway",
        name="Wi-Fi Gateway",
        interface="wlan0",
        interface_field="gateway",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_netmask",
        name="Wi-Fi Netmask",
        interface="wlan0",
        interface_field="netmask",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_mac_address",
        name="Wi-Fi MAC Address",
        interface="wlan0",
        interface_field="macAddress",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_state",
        name="Wi-Fi State",
        interface="wlan0",
        interface_field="state",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SwtchSensorDescription(
        key="wifi_online",
        name="Wi-Fi Online",
        interface="wlan0",
        interface_field="isOnline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Swtch sensors."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities(
        [
            *(
                SwtchSensorEntity(coordinator, description, entry)
                for description in SENSORS
            ),
            SwtchSessionEnergySensor(coordinator),
            SwtchLinkStatusSensor(coordinator),
        ]
    )


class SwtchSensorEntity(SwtchCoordinatorEntity, SensorEntity):
    """Representation of a Swtch sensor."""

    entity_description: SwtchSensorDescription

    def __init__(
        self, coordinator, description: SwtchSensorDescription, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        # Calibration makes the energy sensor match the charger app
        self._energy_offset = float(
            entry.options.get(CONF_ENERGY_OFFSET, entry.data.get(CONF_ENERGY_OFFSET, 0))
        )
        self._attr_unique_id = f"{coordinator.api.host}_{description.key}"

    @property
    def native_value(self):
        """Return sensor value."""
        data = self.coordinator.data or {}
        desc = self.entity_description

        if desc.interface and desc.interface_field:
            interfaces = nested_get(data, ("_network", "data", "info", "ifaceDetails"), [])
            if isinstance(interfaces, list):
                value = next(
                    (
                        interface.get(desc.interface_field)
                        for interface in interfaces
                        if isinstance(interface, dict)
                        and interface.get("name") == desc.interface
                    ),
                    None,
                )
            else:
                value = None
        else:
            value = nested_get(data, desc.path)

        if desc.value_type == "power":
            current = nested_get(
                data, ("data", "csInfo", "evses", 0, "connectors", 0, "current"), 0
            )
            voltage = nested_get(
                data, ("data", "csInfo", "evses", 0, "connectors", 0, "voltage"), 0
            )
            try:
                return round(float(current) * float(voltage), 1)
            except (TypeError, ValueError):
                return None

        if value is None:
            return None

        if desc.value_type == "float":
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        if desc.value_type == "int":
            try:
                return round(float(value))
            except (TypeError, ValueError):
                return None

        if desc.value_type == "energy":
            # None on a zero reading: reporting it would make total_increasing
            # count the full meter value again
            meter = meter_wh(data)
            return None if meter is None else meter + self._energy_offset

        return value


class SwtchSessionEnergySensor(SwtchCoordinatorEntity, SensorEntity):
    """Energy used since the car was plugged in, retained after unplugging."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL
    _attr_name = "Session energy"

    def __init__(self, coordinator: SwtchDataUpdateCoordinator) -> None:
        """Initialize the session sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.api.host}_session_energy"

    @property
    def native_value(self) -> float | None:
        """Return the energy accumulated since the latest plug-in."""
        return self.coordinator.session_energy

    @property
    def last_reset(self) -> datetime | None:
        """Return when the current session started."""
        return self.coordinator.session_last_reset


class SwtchLinkStatusSensor(SwtchCoordinatorEntity, SensorEntity):
    """Expose connection health even when coordinator polling fails."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Link status"
    _attr_options = ["connected", "auth_failed", "unreachable", "api_error"]

    def __init__(self, coordinator: SwtchDataUpdateCoordinator) -> None:
        """Initialize the link-status sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.api.host}_link_status"

    @property
    def available(self) -> bool:
        """Remain available to report a failed connection."""
        return True

    @property
    def native_value(self) -> str | None:
        """Return the outcome of the latest poll."""
        return self.coordinator.link_status
