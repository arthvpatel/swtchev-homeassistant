# Swtch EV Charger for Home Assistant

A HACS custom integration for Swtch / Joint Tech EVL007 chargers using the charger's local API.

> **Version 1.1.0:** adds current-limit control, pause/resume, session energy,
> network health, and dynamic factory-password discovery. Back up Home Assistant
> before updating.

## Features

- Current limit control from 6 A to the charger's reported hardware ceiling.
- Pause/resume switch that changes the current limit only; it does not switch
  the charger out of Swtch's OCPP mode. The remembered resume limit survives
  Home Assistant restarts.
- Session energy since plug-in, retained after unplugging and across restarts.
- Swtch network online and Home Assistant link-status diagnostics.
- UI config flow for:
  - IP address
  - Admin password fallback; factory credentials are read from the charger when possible
  - Energy shown in the charger app (optional, see [Matching the app's energy](#matching-the-apps-energy))
  - Scan interval (seconds)
  - Timeout (seconds)
- Polls `http://<charger-ip>/api/GetChargingStationInfo`
- Polls `http://<charger-ip>/api/GetNetworkInfo` and exposes non-sensitive interface
  details as diagnostic sensors. Credentials and OCPP profile data are not exposed.
- Creates sensors for:
  - Status
  - CP Status
  - Voltage
  - Current
  - Power
  - Meter Raw (disabled by default)
  - Energy (cumulative meter reading)
  - Session energy
  - Link status
  - Firmware
  - Mode
- Creates diagnostic sensors for Ethernet and Wi-Fi network details:
  - IP address
  - Signal strength
  - DNS, gateway, and netmask
  - MAC address
  - Interface state and online status
- Creates binary sensors for:
  - Online
  - Swtch network online
  - Occupied
  - Connected
  - Active

## Repository layout

Upload this repository with the `custom_components/swtchev/` folder intact.


## Installation

1. In HACS, add this repository as a custom repository of type **Integration**.
2. Download **Swtch EV Charger**.
3. Restart Home Assistant.
4. Go to **Settings -> Devices & services -> Add integration**.
5. Search for **Swtch EV Charger**.
6. Enter the charger IP address, scan interval, and timeout.
7. If authentication is required, the integration tries to read the factory login
   from the charger's web interface and sign in automatically. If that fails,
   enter the admin password when prompted. Chargers on older firmware need no
   password and skip this step.

## Version 1.1.0

Install through HACS using the [GitHub releases](https://github.com/arthvpatel/swtchev-homeassistant/releases),
or install the `custom_components/swtchev/` folder into
`config/custom_components/swtchev/` and restart Home Assistant. Existing entries
will load the new entities; add the integration if this is a fresh setup. The
current-limit number shows the charger's reported limit; the pause switch
suspends output while leaving the session and Swtch network connection intact.
Test controls only when it is safe to interrupt charging. Current-limit control
was verified against a charger API response, but pause and current changes have
not been exercised on physical hardware.

Session reset relies on the charger reporting `isOccupied` as false after
unplugging; confirm that behavior on your firmware before relying on session
totals.

## Matching the app's energy

**Upgrading from an earlier version?** Open the integration, choose **Configure**, and enter the kWh your charger app shows right now. Without this, the Energy sensor keeps showing the raw meter value, which differs from the app.

The charger's meter value does not always equal the kWh shown in the charger app. During setup (or later under **Configure**), enter the kWh the app shows right now. The integration works out the difference from the current meter reading and applies it to the **Energy** sensor, so it matches the app for past, current and all future charging. Leave the field empty to use the raw meter, or tick **Remove the energy calibration** under **Configure** to undo it. Re-entering a value recalibrates.

## Authentication

Setup first tries the charger without a password, as older firmware needs none.
If the charger rejects that, the integration reads the factory login from the
charger's web interface and signs in automatically. If that is unavailable or
no longer works, setup asks for the admin password. An existing entry without a
saved password also tries automatic login if the charger later requires one.

Authentication uses the same local login as the charger's web interface and
renews the access token before it expires. A manually entered password is saved
with the integration; an automatically discovered factory password is kept in
memory and read again when needed. If you changed the factory password, enter
yours when prompted.

Anyone on your network can use the factory password to control the charger. Consider changing it in the charger web interface, then entering the new password in Home Assistant under **Configure**.

The charger accepts only one login session at a time. Opening the charger web interface logs Home Assistant out, and the integration then logs back in on its next poll, which may in turn log the browser out. This is expected.

The login request is encrypted with a key built into the charger's web interface (firmware v1.3.57). If a login is rejected, the integration reads the key from the charger web interface in case a firmware update changed it. A firmware update that changes how the login works could still stop it from working.

### Automatic password discovery and manual fallback

When authentication is required, the integration reads the charger's current
web page and follows its same-origin JavaScript bundle links, so it does not
rely on a versioned filename. It extracts the factory username and password
when the bundle exposes them. After a previously working login is rejected, it
fetches the current bundle again and retries with updated credentials or
encryption settings. If a firmware update changes how the bundle exposes
credentials, automatic discovery may stop working; use this fallback:

If setup says it couldn't read a working password, you can find it yourself:

1. In a browser, open `view-source:http://<charger-ip>/`.
2. Click the script link in the page, for example `/assets/index-CnGe0hkn.js`. The name changes between firmware versions.
3. Search the script (Ctrl+F) for `username:"admin",password:"`. The factory password is the text between the quotes right after it.

## Updating the password

If you change the charger password:

1. In Home Assistant, open **Settings -> Devices & services -> Swtch EV Charger**.
2. Select **Configure**.
3. Enter the new password and submit the form. The integration reloads automatically.

## Polling guidance

Start with a scan interval of **300 seconds**. Some EVL007 firmware revisions can become unreliable when polled too frequently, so reduce the interval only after confirming stable behaviour.

## Hourly energy usage

The **Energy** sensor reports the charger's cumulative `Meter` register (in 0.1 Wh, displayed as kWh) with Home Assistant's `total_increasing` energy state class. For example, a meter reading of `332509.00` is shown as `33.3 kWh`. Home Assistant records hourly long-term statistics for it automatically, so you can add it to the Energy dashboard under **Settings → Dashboards → Energy → Individual devices** to see hourly usage. If you want a sensor that resets every hour, day, or month, create a Utility Meter helper with this sensor as its source.

## Security notes

- The password grants access to the charger’s local API. Handle it as a credential.
- The API is local HTTP, not HTTPS, so keep the charger on a trusted LAN/VLAN and do not expose it to the internet.
- This integration does not log the password or its access token.
- The password is entered through the Home Assistant UI; never hard-code it in repository files.

## Repository layout

```text
custom_components/swtchev/
  __init__.py
  api.py
  binary_sensor.py
  config_flow.py
  const.py
  coordinator.py
  crypto.py
  entity.py
  helpers.py
  manifest.json
  sensor.py
  strings.json
  webui.py
  en.json
```

## Credits and license

The current-limit and pause/resume control features, along with session-energy
and network-health behavior, are adapted from
[DigitalN/Swtch-Switcher](https://github.com/DigitalN/Swtch-Switcher),
licensed under **GNU GPL-3.0-or-later**. This modified integration is also
licensed under GPL-3.0-or-later; see [LICENSE](LICENSE). The existing
Swtch-Switcher project is the source of the control feature design and protocol
details. This release preserves this repository's `swtchev` integration domain.

## Notes

- The charger payload uses the original `availablity` spelling, so the integration intentionally reads that field name.
- The charger API and authentication behavior can change after a vendor firmware update.
