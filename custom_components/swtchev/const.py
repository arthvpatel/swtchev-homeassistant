# Adds charger-control limits from DigitalN/Swtch-Switcher; modified 2026-12-06.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Constants for the Swtch EV Charger integration."""

from __future__ import annotations

DOMAIN = "swtchev"
DEFAULT_NAME = "Swtch EV Charger"
DEFAULT_SCAN_INTERVAL = 15
DEFAULT_TIMEOUT = 10

CONF_SCAN_INTERVAL = "scan_interval"
CONF_PASSWORD = "password"
# kWh the charger app shows, entered to calibrate; turned into an offset (Wh)
CONF_APP_ENERGY = "app_energy"
CONF_RESET_ENERGY = "reset_energy_calibration"
CONF_ENERGY_OFFSET = "energy_offset_wh"

# Account the charger web UI logs in with
DEFAULT_USERNAME = "admin"

PLATFORMS = ["sensor", "binary_sensor", "number", "switch"]

MIN_CURRENT = 6
PAUSE_CURRENT = 1
DEFAULT_CURRENT_CEILING = 32
MAX_CURRENT_CEILING = 48
EVSE_ID = 1
CONNECTOR_ID = 1
CURRENT_LIMIT_COMPONENT = "ConnectorCtrlr"
