<p align="center">
  <img src="images/logo.png" alt="Philips HomeID" width="120">
</p>

# Philips HomeID Integration for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/renaudallard/homeassistant_philips_homeid)
[![Release](https://img.shields.io/github/v/release/renaudallard/homeassistant_philips_homeid)](https://github.com/renaudallard/homeassistant_philips_homeid/releases)
[![Downloads](https://img.shields.io/github/downloads/renaudallard/homeassistant_philips_homeid/total)](https://github.com/renaudallard/homeassistant_philips_homeid/releases)
[![Tests](https://github.com/renaudallard/homeassistant_philips_homeid/actions/workflows/test.yml/badge.svg)](https://github.com/renaudallard/homeassistant_philips_homeid/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-BSD--2--Clause-green.svg)](LICENSE)

Control your Philips domestic appliances through Home Assistant. Local control for most devices, cloud relay for FUSION devices.

<p align="center">
  <img src="images/screenshot.png" alt="Philips HomeID device in Home Assistant" width="500">
</p>

---

## Supported Devices

| Category | Models | Architecture | Notes |
|----------|--------|--------------|-------|
| **Air Purifiers** | AC0650, AC0651, AC0710, AC0720, AC0721, AC1715 | MUJI | Cloud relay (FUSION MQTT), paired in the HomeID or Air+ app; AC0710 and AC0721 not yet tested on a device, AC0720 controls not yet confirmed |
| **Air Fryers** | HD9200, HD9255, HD9280, HD9285 | SPECTRE | Single basket, port `airfryer` |
| **Air Fryers** | HD9875, HD9876 | VENUS 1 | Single basket, port `venus1af` |
| **Air Fryers** | HD9880 | VENUS 2 | Single basket, port `venusaf` |
| **Multicookers** | NX0960 | NUTRIMAX | Port `nutrimax` |
| **Multicookers** | NX0950 | HERMES | Port `hermesac` |
| **Espresso Machines** | EP8757 | RITA | Cloud relay (FUSION MQTT) |
| **Espresso Machines** | EP2520 (Flash_Entry_P, Series 3200) | | Local Condor, power + brew control |
| **Espresso Machines** | EP3546 (Flash_Basic_SLW) | | Local Condor, readings confirmed on firmware 01.02.12, power and brew not yet tested |
| **Espresso Machines** | SM series | | Local Condor, needs tester |
| **Pet Feeders** | PAW5320 (Smart Feeder with Camera) | HomeID pet cloud, Tuya | Schedules and meal editing, history, status, events, camera switch, motion sensitivity, high contrast mode, sound, desiccant reset and feed now, see [Pet Feeder](#pet-feeder-paw5320-details) |

> **Note:** Some devices report their internal codename (e.g., "Venus2", "Spectre") instead of the marketing model number (e.g., "HD9880"). The integration recognizes both.
>
> **Note:** Some newer devices are registered as FUSION devices in the Philips cloud and do not have local credentials. These devices are now supported via cloud MQTT relay, which communicates through the Philips cloud (requires internet). The integration detects FUSION devices automatically during setup. See [Cloud Relay (FUSION devices)](#cloud-relay-fusion-devices) for details. If your device still works locally, do not accept firmware updates from the Philips app: the FUSION migration is offered as an ordinary update and cannot be undone. See [Cloud-only Firmware](#cloud-only-firmware).

> **Not supported:** Philips air **humidifiers** (for example HU5710, the "Air Humidifier" series) are not supported, and neither are the older Philips air devices that use the local encrypted **CoAP** protocol (many of the models in the Air+ or Clean Home+ apps). The newer Air+ purifiers that register in the Philips cloud as FUSION devices do work here (the AC0650/AC0651/AC07xx/AC1715 above), whether they were paired in the Philips HomeID/NutriU app or the standalone **Air+** app (`com.philips.ph.homecare`); older CoAP-only purifiers do not. For CoAP-based air purifiers and humidifiers, use a dedicated integration such as [kongo09/philips-airpurifier-coap](https://github.com/kongo09/philips-airpurifier-coap) or the [ruaan-deysel/ha-philips-airpurifier](https://github.com/ruaan-deysel/ha-philips-airpurifier) fork; both work locally with no cloud account and list HU5710 among supported models.

> **Testers wanted: robot vacuums.** The Philips SmartPro robot vacuums FC8778, FC8830, FC8832 and FC8932 are controlled by the Air+ app over the local network. They are not supported yet because nobody with one has been able to test. If you own one and can try development builds, please open an [issue](https://github.com/renaudallard/homeassistant_philips_homeid/issues) or a [discussion](https://github.com/renaudallard/homeassistant_philips_homeid/discussions).

---

## Features

| Feature | Description |
|---------|-------------|
| **Local Control** | Direct communication over your local network |
| **Auto Discovery** | Automatic device detection via Zeroconf/SSDP |
| **Smart Polling** | Configurable intervals for local devices (default 60s idle / 10s cooking), faster FUSION heartbeat while cooking |
| **Extrapolated Timers** | Smooth countdown updates between polls |
| **Dynamic Entities** | Sensors created only when device reports data |
| **Firmware Updates** | Shows installed and available firmware versions |
| **Diagnostics** | Built-in diagnostics for troubleshooting |
| **Cloud Login** | Retrieve credentials from Philips cloud via your account (pure HTTP, no browser required) |
| **Cloud Relay** | FUSION devices supported via MQTT cloud relay (requires internet) |
| **Pet Feeder** | PAW5320 schedules and meal editing, feeding history, status, events, camera switch and desiccant reset through the HomeID pet cloud, feed now, motion sensitivity, high contrast mode and sound through Tuya (requires internet) |

### Air Purifiers
The supported air purifiers (AC0650, AC0651, AC0710, AC0720, AC0721, AC1715) are MUJI devices controlled through the FUSION cloud relay. Cloud login finds them whether they were paired in the Philips HomeID/NutriU app or the standalone Air+ app:
- Fan control: power on/off and preset modes (per model, for example gentle/sleep/turbo on AC0650 and the AC07 models, auto/medium/sleep/turbo on AC0651, plus fast on AC1715)
- Air quality sensors: PM2.5 and indoor air quality index
- Fan speed: the speed the fan is running at, as the purifier reports it
- Settings: beep volume, air quality threshold, sensor monitor in standby
- Light (AC0710, AC0720, AC0721): lamp mode with the Warm, Dawn, Calm and Breath effects, and display brightness
- Child lock and off timer (AC0710, AC0720, AC0721)
- Display light on or off, and the reading the display shows (AC17 models)
- Filter tracking: remaining and total hours of the filter's clean and replace timers, with buttons to restart either timer after cleaning or replacing the filter

### Air Fryers
- Cooking status, temperature (target/current), time remaining, finish time
- Start a cook at a temperature and time, or add time to a running one, from automations through the `philips_homeid.start_cooking` and `philips_homeid.add_cooking_time` actions (see below)
- Controls: start, pause, stop, keep warm, temperature, cook time, preheat toggle, and a power switch on cloud relay (FUSION) devices
- Cooking method select (architecture-specific presets)
- Custom "My Presets" select (presets created in the Philips HomeID app; cloud login required)
- Sensors: drawer state, preheat status, shake/flip reminders
- Venus devices: air speed, probe temperature, dialog, voltage, previous status
- AutoCook program tracking (UUID, doneness, amount, weight, thickness)
- Recipe stage tracking
- Multiple device architectures supported (SPECTRE, VENUS 1, VENUS 2)

### Multicookers
- Same cooking controls as air fryers (start, pause, stop, keep warm)
- Sensors: humidity, ingredient, temperature, cooking status
- Binary sensors: lid open, no water
- Architecture-specific cooking presets (Nutrimax: 10 methods, Hermes: 14 methods)

### Espresso Machines (Rita)
- Power on/off via shadow
- Brew a saved profile recipe, or a built-in drink (espresso, cappuccino, and so on), each from its own dropdown and brew button
- Brew any drink of the machine's catalog with your own coffee/milk/water volume, strength, temperature, shot and pre-ground settings through the `philips_homeid.brew_custom` action, without saving a recipe first (see below)
- One-tap Brew Hot Water using the profile chosen in the Brew Profile dropdown
- Abort, resume and skip step during a brew
- Select roast level (light/medium/dark) and bean type (arabica/mix/other)
- Sensors: machine state, running status, active alert, control status, autonomies (AquaClean, descale, coffee, brew group), AquaClean filter number

### Pet Feeder (PAW5320)
- Weekly feeding schedule as a calendar, a switch per meal to enable or disable it, and actions to add, edit and delete meals
- Feeding history as a calendar, and a **Last feeding** sensor
- **Last food low alert** and **Last food outlet stuck alert** timestamps, and a **Cloud connection** sensor, from the HomeID event log
- **Feeding** and **Food alert** event entities for automations, firing for each new feeding, food low or outlet stuck report
- **Desiccant replacement due** date from the HomeID desiccant timer, and a **Reset desiccant bag replacement date** button
- **Camera** switch to turn the feeder's camera on or off, as in the app's settings
- **Motion detection sensitivity** (low, medium, high), **Enable high contrast mode** and **Sound** (1 to 10), the app's other feeder settings
- **Feed now** button, dispensing the number of **Feed portions** set (1 to 20)
- See [Pet Feeder (PAW5320) details](#pet-feeder-paw5320-details) for what is and is not verified

---

## Installation

### Requirements

Home Assistant **2025.3.0** or newer. No extra Python packages are needed:
the FUSION cloud relay uses the `paho-mqtt` that Home Assistant itself ships,
and 2025.3.0 is the first core to ship version 2.x of it. The config flow also
imports discovery types that only exist from 2025.2.0.

### HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=renaudallard&repository=homeassistant_philips_homeid&category=integration)

1. Search for **Philips HomeID** in HACS, or click the button above, and click **Download**
2. Restart Home Assistant

If the search does not find it, add `https://github.com/renaudallard/homeassistant_philips_homeid` as a custom repository of category **Integration** (HACS three dots menu > **Custom repositories**) and search again.

From Home Assistant 2026.11, HACS is replaced by the built-in Marketplace (**Settings > Marketplace**), which lists the same integrations. Search for **Philips HomeID** there.

### Manual Installation

1. Download `philips_homeid.zip` from the latest [GitHub Release](https://github.com/renaudallard/homeassistant_philips_homeid/releases)
2. Extract it into a new `philips_homeid` folder in your Home Assistant's `custom_components` directory
3. Restart Home Assistant

---

## Configuration

### Prerequisites

Your device must first be paired with the **official Philips HomeID app** on Android or iOS (or, for the AC0650/AC0651/AC07xx/AC1715 purifiers, the Philips **Air+** app). The app handles the initial device pairing (including WiFi setup). This integration retrieves the credentials needed for device communication either automatically from the Philips cloud (local credentials or MQTT relay for FUSION devices) or manually from the app's local storage.

### Adding a Device

#### Auto-discovered devices
Devices discovered via Zeroconf or SSDP appear automatically as a notification. Clicking the notification starts the setup flow with cloud login.

#### Manual setup
1. Go to **Settings** > **Devices & Services** > **Add Integration**
2. Search for **Philips HomeID**
3. Choose how to set up:
   - **Set up a local device by IP address** — enter the device's IP and select the model, then confirm the discovered device (local airfryers, espresso machines, and similar local-network devices)
   - **Sign in with Philips account** — for cloud-relay (FUSION) devices that have no local connection, and for the PAW5320 pet feeder
4. Enter your Philips HomeID account email
5. Enter the verification code sent to your email
6. Select your device from the list; credentials (or cloud-relay configuration) are retrieved automatically

> **Important:** Select the correct device model. Auto-detect probes multiple endpoints which can overwhelm and crash the device's web server. Use auto-detect only if your model is not listed.

> **Note:** All entities may take a few minutes to appear after setup. The integration needs one polling cycle to establish authentication with the device before all sensors become available.

If cloud login fails, or you prefer to enter credentials manually, check **Enter credentials manually instead** on the email form (shown for a device entered by IP or found on the local network). See [Extracting Credentials](#extracting-credentials-manual-alternative) for how to obtain them.

#### Cloud Login

After confirming the discovered device, the integration uses cloud login to retrieve credentials. Since v3.1.0 this is a pure-HTTP flow — no browser binaries, no extra installs. The cloud login flow:

1. Authenticates with Philips via email OTP (one-time password)
2. Completes Gigya OAuth over plain HTTP (`prompt=none` + `gmidTicket`), no external dependencies
3. Queries the Philips Home ID backend API to retrieve your device's credentials (local `client_id`/`client_secret`, or MQTT relay configuration for FUSION devices)
4. The integration also checks the Philips **Air+** app's cloud (`com.philips.ph.homecare`) for purifiers paired there, reusing the same login. Air+ purifiers (AC0650/AC0651/AC07xx/AC1715) are registered against the Air+ app's OAuth client rather than the HomeID one, so this extra step is what makes a device paired in the Air+ app show up. Both lists are offered together, so an account with an airfryer in HomeID and a purifier in Air+ can add either; Air+ devices are marked `[Air+]` in the device list. The check still runs when the HomeID backend or the IoT device registry refuses the login, which some accounts holding only Air+ devices get. It is skipped when setup started from a device found on the local network.

The pure-HTTP path works on every Home Assistant installation type and CPU architecture, including 32-bit ARM (armv7).

If cloud login fails with an authentication error, check the Home Assistant logs. If the problem persists, enter credentials manually.

If setup reports that the email is not a fully registered Philips HomeID account, the verification code was correct but the account cannot be used for email login. This happens when the account was created through a social provider (Google, Apple, Facebook) or registration was never completed. Sign in once in the Philips HomeID app with that email to finish registration, then retry, or enter credentials manually.

To debug cloud login issues, enable debug logging:
```yaml
logger:
  default: warning
  logs:
    custom_components.philips_homeid.cloud_api: debug
    custom_components.philips_homeid.cloud_auth: debug
    custom_components.philips_homeid.config_flow: debug
    custom_components.philips_homeid.local_api: debug
```

---

## Extracting Credentials (Manual Alternative)

If cloud login is not available on your platform or does not work for your device, you can extract credentials manually from the official Philips HomeID app. The app package name is `com.philips.ka.oneka.app`.

### Method 1: Credential Extractor Tool

The included credential extractor tool automatically tries all known storage locations — SQLite database, EncryptedSharedPreferences, SecurePreferences, and AES-CBC fallback preferences. It works on all firmware versions and handles the Tink/Android Keystore decryption transparently.

<details>
<summary><b>Step-by-step instructions</b></summary>

1. **Install Android x86 in a VM** with root access (VirtualBox or VMware)
   - The VM must be on the same network as your Philips device

2. **Set up the environment**
   - Install Philips HomeID app from Play Store
   - Update Chrome (required for authentication)
   - Log into your Philips account

3. **Download and push the credential extractor**
   - Download `extractor.dex` and `extract_creds.sh` from the [`tools/credential_extractor/`](https://github.com/renaudallard/homeassistant_philips_homeid/tree/main/tools/credential_extractor) directory
   - Push them to the device:
     ```sh
     adb push extractor.dex /data/local/tmp/
     adb push extract_creds.sh /data/local/tmp/
     ```
   - Run as root:
     ```sh
     adb shell
     su
     sh /data/local/tmp/extract_creds.sh
     ```
   - On newer firmwares where the database is empty, pass the device MAC address (from the app or device label):
     ```sh
     sh /data/local/tmp/extract_creds.sh e4:bc:96:00:00:00
     ```
   - If the extractor reports entries exist but finds no credentials, use `--dump-all` to see what the app actually stores:
     ```sh
     sh /data/local/tmp/extract_creds.sh --dump-all e4:bc:96:00:00:00
     ```
   - Look for `client_id` / `DEVICE_CLIENT_ID` and `client_secret` / `DEVICE_CLIENT_SECRET` in the output
   - Note: `encryption_key` is only used when a device answers on plain HTTP instead of HTTPS. Every device seen so far uses HTTPS, so it can normally stay empty. If it is needed and left empty, the integration tries to fetch it from the device.

4. **If the extractor found no credentials**, your firmware may require an extra step. On some firmwares, the app initially communicates with the device via Philips cloud servers only and does not store local credentials until you explicitly trigger local authentication:
   - Make sure the VM is on the **same network** as your Philips device
   - Open the app and look for the **"Your appliance needs updating"** banner on the home screen or device dashboard
   - Tap **"Ok, let's start"** to trigger local authentication
   - This generates `client_id` and `client_secret` and stores them on the VM
   - Run the credential extractor again (step 3)

See [tools/credential_extractor/README.md](tools/credential_extractor/README.md) for full details and troubleshooting.

</details>

### Method 2: SQLite Database (manual alternative)

On older firmwares, the app stores credentials in an unencrypted SQLite database. You can read them manually if you prefer not to use the extractor tool.

<details>
<summary><b>Step-by-step instructions</b></summary>

1. **Install Android x86 in a VM** (VirtualBox or VMware)
   - The VM must be on the same network as your Philips device

2. **Set up the environment**
   - Install Philips HomeID app from Play Store
   - Update Chrome (required for authentication)
   - Pair your device with the app

3. **Install SQLite Database Editor**
   - [SQLite Database Editor](https://play.google.com/store/apps/details?id=com.tomminosoftware.sqliteeditor)

4. **Extract credentials**
   - Open SQLite Database Editor (grant root access)
   - Navigate to: `com.philips.ka.oneka.app` > `network_node.db` > `network_node`
   - Find `client_id`, `client_secret`, and `encryption_key` columns
   - Enter these values during integration setup
   - Note: if the database is empty, your firmware stores credentials in encrypted preferences — use Method 1 instead.

</details>

---

## Entities

<details>
<summary><b>Air Purifier Entities</b></summary>

| Type | Entity | Description |
|------|--------|-------------|
| Fan | Air Purifier | Power on/off and preset modes (preset modes, not a percentage speed) |
| Select | Operation Mode | Operation mode as a dropdown on the device page (same modes as the fan presets) |
| Select | Lamp Mode | AC07 models only: lamp off, or one of the ambient effects Warm, Dawn, Calm and Breath |
| Select | Brightness | AC07 models only: display brightness Off, Low, Bright or Automatic |
| Select | Timer | AC07 models only: turn the purifier off after 30 minutes or 1 to 12 hours |
| Select | Preferred Index | AC17 models only: show the indoor air index or PM2.5 on the display |
| Sensor | PM2.5 | Particulate matter reading |
| Sensor | Indoor Air Index | Indoor air-quality index reading (0-12) |
| Sensor | Fan Speed | Speed the fan is running at, raw device value |
| Sensor | Timer Remaining | Minutes left on the off timer |
| Sensor | Error | Error the purifier reports: motor error, filter to clean or replace, filter lock warning (diagnostic) |
| Sensor | Filter Clean / Replace Remaining | Hours left before the filter needs cleaning or replacing |
| Sensor | Filter Clean / Replace Total Lifetime | Full length of the clean and replace timers in hours (diagnostic) |
| Button | Reset Filter Clean / Replace Timer | Restart the clean or replace timer, as the app does after servicing the filter |
| Number | Beep Volume / Air Quality Threshold | Device settings |
| Switch | Sensor Monitor in Standby | Keep sensors active in standby |
| Switch | Child Lock | AC07 models only: lock the purifier's buttons |
| Switch | Display Light | AC17 models only: turn the display light on or off |
| Sensor | Firmware Update State | OTA download and validation state from the shadow (diagnostic) |
| Binary Sensor | Firmware Update Available | A firmware job is queued in the cloud, read-only (diagnostic) |

The integration also has air purifier entities for other property names (PM1.0/PM10, total VOC, gas, allergen index, humidity, temperature, pre-filter/HEPA/carbon/wick filter life, water level, display brightness, runtime, mode, legacy fan speed, error code, firmware version and available upgrade, filter replace required, water tank, child lock). Like every entity here they are only created when the device reports the property. The supported models report their readings under different codes, so these are not expected to appear on them.

</details>

<details>
<summary><b>Air Fryer Entities</b></summary>

| Type | Entity | Description |
|------|--------|-------------|
| Sensor | Cooking Status | Current cooking state, shown as a label (automations still see the raw value, such as `user_action`) |
| Sensor | Target / Current Temperature | Temperature readings |
| Sensor | Total Cook Time / Time Remaining | Timing information |
| Sensor | Finish Time | When the running cook should end; unknown while nothing cooks or the cook is paused |
| Sensor | Preset / Recipe | Selected program; the recipe name needs a cloud login and is unknown while nothing cooks |
| Sensor | Preheat Status / Keep Warm | Cooking modes |
| Sensor | Error Code | Device error status |
| Sensor | Firmware Version | Installed firmware version |
| Sensor | Firmware Available | Available firmware upgrade |
| Sensor | Recipe ID / Step ID | Cooking program identifiers (diagnostic) |
| Sensor | Air Speed | Fan speed setting (Venus only) |
| Sensor | Probe Temperature | Probe temperature reading (Venus only) |
| Sensor | Dialog | Device dialog/notification (Venus only) |
| Sensor | Previous Status | Previous cooking state (Venus only) |
| Sensor | Cooking ID / Current Stage | Cooking session details (Venus only) |
| Sensor | Voltage | Device voltage (Venus only, diagnostic) |
| Binary Sensor | Drawer | Drawer open/closed |
| Binary Sensor | Shake / Flip Reminder | Food reminders |
| Binary Sensor | Preheat Active | Preheat cycle status |
| Binary Sensor | Probe Unplugged / Required | Probe connection state (Venus only) |
| Binary Sensor | Resting | Resting phase active (Venus only) |
| Binary Sensor | Temperature Unit Fahrenheit | On when the appliance reports Fahrenheit (diagnostic) |
| Button | Start / Pause / Stop | Cooking controls (set temp/time first, then Start) |
| Button | Keep Warm | Start keep warm mode (1 hour default) |
| Button | Refresh Recipes | Re-fetch recipe names, the AutoCook catalog and My Presets from the cloud (asks for a cloud login if the device has none) |
| Button | Send AutoCook Program | Send the selected built-in AutoCook program to the device (Venus local only) |
| Number | Set Temperature / Cook Time | Adjustable settings. On a Venus these and Set Probe Temperature are refused while the settings are being changed on the air fryer's own screen (status `parasetting`) |
| Number | Set Air Speed | 1=LOW, 2=HIGH (Venus only) |
| Number | Set Probe Temperature | Target probe temp (Venus only). Choosing a cooking method or running `start_cooking` goes back to a cook without the probe, and on a local connection so does setting a cook time before the start |
| Number | Keep Warm Duration / Temperature | Keep warm settings |
| Select | Cooking Method | Preset selection (architecture-specific) |
| Select | My Presets | Apply a custom preset created in the Philips HomeID app (cloud login required; SPECTRE airfryers) |
| Select | AutoCook Program | Pick a built-in AutoCook program by name (Venus local only; names come from the cached cloud catalog) |
| Switch | Power | Wakes the appliance when turned on, sends standby when turned off (FUSION only) |
| Switch | Preheat | Enable preheat for next cooking start |
| Sensor | Current Probe Temperature | Live probe reading (Venus only) |
| Sensor | AutoCook Program / Doneness | AutoCook state (Venus only; Program is diagnostic) |
| Sensor | AutoCook Amount / Weight / Thickness | AutoCook parameters (Venus only, diagnostic) |
| Sensor | Recipe Current Stage | Multi-stage recipe tracking (Venus only) |
| Sensor | NCP / Host Firmware Version | Reported firmware versions, FUSION only (diagnostic) |
| Sensor | Product Error | Device error code from shadow, FUSION only (diagnostic) |
| Sensor | Device Name / Serial Number / Model Number | Config port identifiers, FUSION only (diagnostic) |
| Sensor | Firmware Update State | OTA download and validation state from the shadow, FUSION only (diagnostic) |
| Binary Sensor | Firmware Update Available | A firmware job is queued in the cloud, FUSION only, read-only (diagnostic) |
| Update | Firmware | Installed and available firmware version |

</details>

<details>
<summary><b>Multicooker Entities (NX0960/NX0950)</b></summary>

All air fryer entities above (including target/current temperature and total cook time), except Drawer and the FUSION NCP / Host Firmware Version, Product Error and Device Name / Serial Number / Model Number sensors, plus:

| Type | Entity | Description |
|------|--------|-------------|
| Sensor | Humidity | Cooking chamber humidity |
| Sensor | Ingredient | Selected ingredient |
| Binary Sensor | Lid | Lid open/closed |
| Binary Sensor | No Water | Water tank empty |

</details>

<details>
<summary><b>Espresso Machine Entities (EP/SM series)</b></summary>

Rita-class machines (EP8757 and similar) over FUSION cloud relay:

| Type | Entity | Description |
|------|--------|-------------|
| Sensor | Machine State | Idle / brewing / action required / error |
| Sensor | Machine Status | Running / suspended / finishing status |
| Sensor | Machine Extra Info | Alerts (bean lack, water lack, door open, etc.) (diagnostic) |
| Sensor | Control Status | Last command status (diagnostic) |
| Sensor | Bean Type | Arabica / mix / other |
| Sensor | Roast Level | Light / medium / dark |
| Sensor | AquaClean Filter Number | Current filter number (diagnostic) |
| Sensor | AquaClean Autonomy | Filter autonomy percentage |
| Sensor | Descale Autonomy | Descale autonomy percentage |
| Sensor | Coffee Autonomy | Coffee autonomy percentage |
| Sensor | Brew Group Autonomy | Brew group cleaning autonomy percentage |
| Switch | Power | Turn the machine on or off (shadow `powerOn`) |
| Button | Brew Saved Recipe | Brew the recipe chosen in the Saved Recipe dropdown |
| Button | Brew Built-in Drink | Brew the drink chosen in the Built-in Drink dropdown |
| Button | Brew Hot Water | Dispense hot water using the selected profile |
| Button | Abort Brew | Stop the current brew |
| Button | Resume Brew | Resume a suspended brew |
| Button | Skip Step | Skip the current brewing step |
| Select | Roast Level | Set bean roast level |
| Select | Bean Type | Set bean type |
| Select | Brew Profile | Profile used by Brew (names from device, 8 slots) |
| Select | Saved Recipe | The active profile's saved recipes, in the order the machine keeps them. Each profile has its own eight recipe slots. A recipe the machine stored without a name is listed under the built-in drink it was personalised from (brewed by Brew Saved Recipe) |
| Select | Built-in Drink | The machine's built-in drinks (fetched per model from the cloud, falling back to a common list), brewed by Brew Built-in Drink |
| Sensor | NCP / Host Firmware Version | Reported firmware versions (diagnostic) |
| Sensor | Product Error | Device error code from shadow (diagnostic) |
| Sensor | Device Name / Serial Number / Model Number | Config port identifiers (diagnostic) |
| Sensor | Firmware Update State | OTA download and validation state from the shadow (diagnostic) |
| Binary Sensor | Firmware Update Available | A firmware job is queued in the cloud, read-only (diagnostic) |

Local Condor machines (EP2520 confirmed, EP3546 readings confirmed, SM series likely):

| Type | Entity | Description |
|------|--------|-------------|
| Sensor | Machine State | Current state (standby, ready, brewing, etc.) |
| Sensor | Brewing Progress | Brew cycle progress |
| Sensor | Water Level | Water tank level |
| Sensor | Bean Level | Bean hopper level |
| Sensor | Descale Status | Descaling needed indicator |
| Sensor | Filter Status | AquaClean filter state |
| Sensor | Filter Number | Current filter number (diagnostic) |
| Sensor | Waste Bean Tray | Coffee grounds container status |
| Sensor | Switch State | Power switch state |
| Sensor | Last Error | Most recent error code (diagnostic) |
| Sensor | Active User | Selected user profile |
| Sensor | Water Hardness | Configured water hardness (diagnostic) |
| Sensor | Auto Standby Time | Auto-off timer setting (diagnostic) |
| Switch | Power | Turn the machine on or off (command port power enum) |
| Button | Brew Espresso | Wake the machine and brew the built-in espresso (recipe 2, 40 ml) |
| Button | Brew Coffee | Wake the machine and brew the built-in coffee (recipe 6, 120 ml) |

</details>

> **Note:** Entities are automatically filtered by device type. Only relevant sensors appear for your specific model.

## Actions

### `philips_homeid.brew_custom` (Rita espresso machines)

Brews a drink with your own settings without saving a recipe on the machine.
Every setting is optional; one you leave out takes the drink's default from
the machine's drink catalog, the same value the HomeID app starts from.

| Field | Description |
|---|---|
| `device_id` | The espresso machine |
| `drink` | Drink name as in the Built-in Drink dropdown, or its drink id |
| `coffee_ml`, `milk_ml`, `water_ml` | Volumes in mL; must be one of the values the machine offers for that drink. For a two-portion drink such as Espresso Doppio, `coffee_ml` is the total, as in the app |
| `strength` | 1-7 |
| `temperature` | `low`, `medium` or `high` |
| `shot` | `normal`, `double_cup` or `extra_shot` (extra shot brews at strength 7, as in the app) |
| `pre_ground` | Use pre-ground coffee (not with `strength` or a shot option) |
| `profile` | Profile slot 0-7; defaults to the Brew Profile dropdown |

A setting the drink does not have, or a value the catalog does not list, is
refused with a message that names the allowed values.

```yaml
action: philips_homeid.brew_custom
data:
  device_id: 0123456789abcdef0123456789abcdef
  drink: Cappuccino
  coffee_ml: 60
  milk_ml: 160
  strength: 5
  temperature: high
```

The machine has to be on and idle, and the profile must exist (create one in
the HomeID app). The action waits a few seconds for the machine's answer and
fails with the machine's reason if it refuses the drink. If no answer comes in
time, it reports success and logs a warning. The recipe format is described in
[docs/RITA_RECIPES.md](docs/RITA_RECIPES.md).

### `philips_homeid.start_cooking` and `philips_homeid.add_cooking_time` (air fryers)

`start_cooking` sets the temperature and time and starts the cook, in one
step. The air fryer must be idle: a running or paused cook is refused, as is
an air fryer that does not take the settings or whose settings are being
changed on its own screen.

| Field | Description |
|---|---|
| `device_id` | The air fryer |
| `temperature` | In the unit the air fryer shows, 40 to 200 °C (104 to 392 °F), as the Set Temperature number allows |
| `duration` | Cook time, 1 minute to 10 hours, the longest the HomeID app offers on any model; many models and cook methods stop sooner there |

`add_cooking_time` lengthens the running or paused cook by `duration`, or
shortens it when `duration` is negative. At least a minute must be left, and
it cannot lengthen a cook past 10 hours in total. It is refused as well while
the settings are being changed on the air fryer's own screen.

```yaml
action: philips_homeid.start_cooking
data:
  device_id: 0123456789abcdef0123456789abcdef
  temperature: 180
  duration: "00:15:00"
```

### Feeder meal actions (PAW5320)

`philips_homeid.add_feeder_meal`, `philips_homeid.edit_feeder_meal` and
`philips_homeid.delete_feeder_meal` add, change and remove the feeder's
weekly meals, see [Editing meals](#editing-meals).

---

## Pet Feeder (PAW5320) details

The Philips Smart Feeder with Camera is supported by the HomeID app from
version 8.23.0. It is not a FUSION device: the app keeps it on the HomeID pet
backend, which accepts the same HomeID login this integration already uses.
Add it with **Cloud Login** like any other cloud device; the integration
recognises a feeder only when the HomeID pet registry lists the selected
appliance as a PAW5320. Nothing extra is installed.

What you get:

- **Feeding schedule** calendar: the enabled weekly meals stored in HomeID.
  Planned times are a prediction, not proof that food was dispensed.
- A **switch per meal**, named after the meal, enables or disables it. Its
  attributes give the meal's time, portions and days. A meal added or
  removed in the app gets or loses its switch within one poll (2 minutes).
- Actions to change meals as the app does (admin users only):
  `philips_homeid.add_feeder_meal`, `philips_homeid.edit_feeder_meal` and
  `philips_homeid.delete_feeder_meal`, described in [Editing
  meals](#editing-meals).
- Meal times are either in the HomeID home's time zone (they follow daylight
  saving time) or in UTC. If HomeID reports no time zone for the home, the
  Home Assistant time zone is used, as the app uses the phone's.
- **Feeding history** calendar and **Last feeding** sensor: the meals HomeID
  reports as dispensed (`meal_dispensed` events), never inferred from a
  schedule or a button. The sensor covers the last 7 days and lists up to 20
  recent feedings. `amount` is shown as reported; its unit is not documented,
  so it is not labelled as grams. After a feed now it has matched the number
  of portions. HomeID is read one day at a time, as the app reads it. Today
  is always read afresh, and a day that ended more than 15 minutes ago is
  read again every 6 hours, so a feeding HomeID records late for an earlier
  day can take up to about 6 hours to show.
- **Last food low alert** / **Last food outlet stuck alert**: when HomeID last
  reported that condition in the past 7 days. HomeID sends no "resolved" event,
  so these are timestamps, not on/off problem sensors.
- **Feeding** and **Food alert** events: each fires once for every new
  `meal_dispensed`, or `food_level_low` and `food_outlet_stuck`, event
  HomeID reports. The event's own time is the `time` attribute; a feeding
  also has `name`, `amount` and `source`, as in **Last feeding**. They follow
  the polling, so an event fires up to 2 minutes after HomeID records it,
  or up to about 6 hours for one HomeID records late for an earlier day.
  Several new events fire one after the other, oldest first; those still to
  fire when a poll fails fire after the next one succeeds.
  Events already in HomeID when the entity first reads them, such as those
  from while Home Assistant was stopped, do not fire; the sensors still show
  them. A food alert HomeID sends without an id only updates the sensors,
  since it cannot be told from one already fired. See [Feeder events in
  automations](#feeder-events-in-automations).
- **Cloud connection**: on if the feeder's latest connectivity event in the
  past 7 days was `device_online`, off if it was `device_offline`, unknown if
  there was none.
- **Desiccant replacement due**: the expiry date of the desiccant timer in
  HomeID, with the last replacement date as an attribute. Unknown if no timer
  is set, as in the app.
- **Reset desiccant bag replacement date**: records today, in the home's
  time zone (Home Assistant's if HomeID gives none), as the day the bag was replaced, the request the app sends
  from its desiccant bag screen. The app lets you pick the day; the button
  always sends today.
- **Camera**: the app's camera switch, which turns the feeder's camera on
  or off. Off when HomeID holds no value for it, as in the app, and
  unavailable when HomeID lists no camera setting for the feeder, when the
  app shows no switch either. A change is followed by a read of the camera
  state; when that fails the switch is unavailable until the next poll.
- **Motion detection sensitivity**, **Enable high contrast mode** and
  **Sound**: the app's other feeder settings, which Tuya keeps. They are
  read on each poll and changed through Tuya, as the app does; a change
  shows at once and the next poll reads it back. Like the app, motion
  sensitivity and high contrast mode can only be changed while the camera
  is on, so they are unavailable while it is off; a change reads the camera
  again just before it is sent and is refused if it was turned off since the
  last poll, or if that read takes more than 20 seconds, so that a feed now
  press waits for it at most that long.
  Sound is the app's 1 to 10 scale.
- **Feed now** and **Feed portions**: pressing the button dispenses the set
  number of portions (1 to 20, as in the app; default 1, kept across
  restarts). Changing the number sends nothing. Like the app, the integration
  sends the feed through Tuya: the first poll that reads the settings, or
  the first press, logs in to Tuya with your HomeID login and keeps that
  session, also when the entry is reloaded; a reauth or removing the entry
  drops it. The login names the dial code
  of the HomeID country matching your Home Assistant country, as the app
  names the country chosen in it (31, the app's default, if none matches),
  and is made again when that code changes.
  A press sends the feed once and never resends it, since an unreadable
  answer may still come from a feed that reached the feeder. If
  Tuya no longer accepts the session, the press fails and the next one logs
  in again, so check whether food came out before pressing again. A poll
  repeats a login at most once every 15 minutes, so one Tuya refuses is not
  repeated on every poll; a press always tries. A
  successful press means Tuya accepted the command; the dispensed meal
  shows in the feeding history.

Feed now has been confirmed on a tester's PAW5320: a press of 1 portion and
one of 2 portions each dispensed and showed in the feeding history as one
feeding of that amount. A press 33 hours after the previous one went out on
the kept session, with no new login. A session Tuya has dropped has not
been tried on a real feeder yet. To see what
Tuya answers, enable debug logging; it names only the keys of each reply,
never their values:
```yaml
logger:
  logs:
    custom_components.philips_homeid.tuya_api: debug
```
The camera state and the Tuya settings, as read on a tester's PAW5320,
matched the app; changing them and the desiccant reset have not yet been
tried on a real feeder. Live video and pictures are out of scope. The protocol and the limits
of what has been verified on a real feeder are in
[docs/PAW5320_PROTOCOL.md](docs/PAW5320_PROTOCOL.md).

### Editing meals

A meal has a name (up to 80 characters), a time, 1 to 20 portions and the
weekdays it repeats on. The time is in the time zone of the feeder's HomeID
home, as the app shows it, whole minutes only. Editing and deleting take the
meal's switch; an edit keeps whatever it leaves out, except the days of a
meal that repeats on no day and the time of a meal stored in UTC, which the
app never sends and which must then be given.

```yaml
action: philips_homeid.add_feeder_meal
data:
  device: <the feeder's device id>
  name: Breakfast
  time: "07:30"
  portions: 2
  days: [mon, tue, wed, thu, fri]
```
```yaml
action: philips_homeid.edit_feeder_meal
data:
  meal: switch.cat_feeder_breakfast
  portions: 3
```
```yaml
action: philips_homeid.delete_feeder_meal
data:
  meal: switch.cat_feeder_breakfast
```

When HomeID answers that another meal is already at that time, the conflict
the app reports, the action says so.
A change is never sent again after a timeout or an error, apart from a
delete, which the HTTP library may resend once after a dropped connection
and which can only delete the same meal. The meals are read again after
every change, also when HomeID did not confirm it, so the calendar and
switches show what HomeID really holds; when that read fails, or the action
is cancelled before it ends, the meals stay unavailable until the next poll.
Changes go one at a time, each after the meals read back from the one
before, so two edits of a meal at once both keep their changes. While the
last poll failed, editing or deleting a meal is refused, since the meals
Home Assistant holds may be out of date. Adding, editing, disabling,
enabling and deleting a meal have been tried on a tester's PAW5320; a time
conflict has not.

### Feeder events in automations

An event entity's state is the time Home Assistant fired its last event,
and `event_type` says which one it was. Leave out the change from
`unavailable`, which is not an event:

```yaml
triggers:
  - trigger: state
    entity_id: event.cat_feeder_food_alert
    not_from: unavailable
conditions:
  - condition: state
    entity_id: event.cat_feeder_food_alert
    attribute: event_type
    state: food_level_low
actions:
  - action: notify.notify
    data:
      message: The feeder is low on food.
```

Only the event types a PAW5320 has been seen to send are used. The app
knows more (`device_online`, `device_offline`, `meal_upcoming`,
`meal_enabled`, `filter_replacement_due`); they can be added once a feeder
is seen to send them.

---

## Cloud Relay (FUSION devices)

Some newer Philips devices are registered as "FUSION" devices in the Philips cloud. These devices do not have local credentials available via the cloud API and communicate exclusively via MQTT cloud relay through AWS IoT.

The integration automatically detects FUSION devices during setup. When a device has an `externalDeviceId`, the integration verifies local connectivity before choosing between local control and cloud relay. If the device has no local credentials, or if local credentials exist but the device's HTTP server is unreachable, the integration creates a cloud relay entry that communicates via MQTT.

**How it works:**
- Uses your Philips account OIDC tokens (from cloud login) to authenticate with AWS IoT
- Fetches MQTT userId from the IoT API (`/user/self/get-id`), matching the APK's client ID format
- Connects via MQTT over WebSocket Secure (port 443), matching the official app's Java Paho handshake (no Origin header)
- Receives device state via AWS IoT device shadow (subscribe + shadow get)
- The appliance pushes its state changes. A heartbeat also asks for the full state every five minutes, and every 20 seconds while an air fryer has a cook under way (from setting it up to keeping warm), because some appliances do not push the end of a cook
- Maps device-specific NCP port names to the integration's internal port names (e.g., Venus 2 `venusaf_s` to `airfryer`)
- Sends control commands via MQTT pub/sub (shadow update + NCP port commands), using the device's actual discovered NCP port names
- Waits for the appliance's answer to each NCP command and logs a refusal as a warning. A command answered busy is sent again up to three times, each after a short random pause, as the official app does
- On a SPECTRE air fryer, Start, Pause and Stop then wait up to 15 seconds for the appliance to report the new status, reading its ports again every 3 seconds, and report an error if it does not. A stop counts once the appliance reports standby or idle
- Uses the same cooking flow as the official app: configure settings first (temp, time, cooking method), which wakes the device and puts it in "setting" state, then press Start to begin cooking
- Automatically detects Venus vs SPECTRE device type from discovered NCP ports and translates property names accordingly (e.g., `time`/`preset` to `total_time`/`method` for Venus)
- All entity platforms (sensors, buttons, switches, numbers, cooking method) support dynamic creation: entities appear automatically when device properties become available, even if NCP port data arrives after initial setup
- Some air fryer firmwares park the appliance controller while the Wi-Fi module stays connected to the cloud. Such a device answers no port read at all, so the Power switch is always created for FUSION air fryers: turning it on wakes the appliance and port discovery restarts
- Port discovery is retried during setup and every five minutes for as long as a device has not named its ports, so an appliance that only wakes up later is picked up without reloading the integration

**Token management:**
- A dropped connection is retried after a second; while it keeps dropping, each retry waits longer, up to five minutes, until a connection has lasted two minutes
- OIDC access tokens expire after 1 hour; the integration proactively refreshes them before expiry to avoid disconnects
- Entities stay available during token refresh (no flickering)
- Only one token refresh runs at a time for each device, across reloads too, and Home Assistant waits for a running one before it stops

**Firmware state (read-only):**
- The device shadow reports an OTA state, surfaced as the "Firmware Update State" diagnostic sensor
- The cloud job list is checked every 6 hours and surfaced as the "Firmware Update Available" binary sensor
- Both are read-only: the integration never starts, accepts or cancels a firmware update. A queued job means the appliance applies it on its own
- A failed check leaves the sensor unknown rather than reporting "up to date"

**Recipe names:**
- When the device reports a recipe ID during cooking, the integration resolves it to a human-readable name via the Philips cloud API
- Recipe names are fetched in the Home Assistant configured language and cached locally
- When the HA language changes, the AutoCook names follow by themselves; the name of any other recipe can stay in the old language until "Refresh Recipes" is pressed
- For airfryers, the full built-in AutoCook catalog is fetched once (on first startup after cloud login) and kept in the persistent cache, so recipe names appear immediately without waiting for the first cook
- A "Refresh Recipes" button allows manual re-fetch of the catalog, the active recipe and the custom presets; for local-only devices, pressing it triggers a one-time cloud login (email + OTP) to get tokens. If the cloud cannot be reached or refuses the login, the press fails, and AutoCook programs and presets it could not fetch stay as they were
- If the cloud refuses the login of a local device, Home Assistant asks you to log in again the next time a name or preset has to be fetched; the device itself keeps working without it

**My Presets (custom presets):**
- Custom presets created in the Philips HomeID app live in the cloud account, not on the device, so a cloud login is required
- They are fetched once per appliance and cached locally (re-fetched on language change or via the Refresh Recipes button). When none are found, the appliance is looked up in the account again, since its ID there can change
- A "My Presets" select lists them by name; picking one applies its saved temperature and time and puts the device in the setting state, then press Start to cook (same flow as the built-in cooking method)
- Supported on SPECTRE airfryers; the apply matches the Philips app's preset command for both cloud (FUSION) and local devices

**Limitations:**
- Requires internet connectivity (cloud-dependent)
- Token refresh happens automatically but requires a valid refresh token
- Built-in preset recipe IDs (PRESET-*) are local to the device and cannot be resolved to names via the cloud API

**Debugging MQTT connection issues:**
Enable debug logging to see MQTT connection diagnostics (token and signature sizes, paho-mqtt protocol trace with the client id redacted):
```yaml
logger:
  default: warning
  logs:
    custom_components.philips_homeid.mqtt_api: debug
    custom_components.philips_homeid.local_api: debug
    custom_components.philips_homeid: info
```

**Identification:** FUSION devices show as "(Cloud)" in their title in Home Assistant.

---

## Troubleshooting

### Device Not Found
- Ensure the device is on the same network as Home Assistant
- Verify the IP address is correct
- Check that the device is powered on and connected
- If running HA in Docker without `--network=host`, mDNS/SSDP discovery will not work. Use `--network=host` or add the device manually by IP address.
- If the device was recently updated via the HomeID app, autodiscovery may not work if the firmware changed the mDNS service type. Try adding the device manually by IP address instead.
- The integration probes HTTPS (port 443) and plain HTTP (port 80) concurrently and uses HTTPS when both answer. Every device seen so far answers on HTTPS.
- Some airfryers (HD9280 and HD9285 among them) also run a UPnP server on port 80 that answers 404 to every API path. Releases up to 2026.11.1 could pick it and save the device as plain HTTP, leaving only the Keep Warm entities, all unavailable, and `Request failed (404)` in the log. Delete the device in Home Assistant and add it again with "Set up a local device by IP address" to move it to HTTPS. Accepting a discovered device instead can save it as plain HTTP again.
- The device's web server has limited capacity. Avoid sending too many requests in quick succession or the web server may crash, requiring a power cycle.

### Local Device Stops Responding
Entities go unavailable and the log shows `No response from device at <ip>`. The per-request detail is logged at debug level, so turn it on to see what the appliance is doing:
```yaml
logger:
  logs:
    custom_components.philips_homeid.local_api: debug
```
The `Request failed for GET <url>` lines then name the failure. `ConnectionTimeoutError` means the appliance accepted nothing, or accepted the socket and never finished the TLS handshake, which is what a wedged web server looks like. `ClientConnectorError` means the connection was refused or reset, so nothing was listening on the port or the appliance dropped the connection as it was being set up.

A wedged web server does not recover on its own. Power-cycle the appliance, or disconnect it at the access point and let it reconnect, which is enough to restart its network services. The appliance keeps answering pings the whole time, so being able to reach it says nothing about its web server.

### Cloud Login Not Available
Cloud login works on all supported HA installation types (OS, Container, Supervised, Core). If it fails and the device has a local server, check **Enter credentials manually instead** on the email form (shown for a device entered by IP or found on the local network). See [Extracting Credentials](#extracting-credentials-manual-alternative) for how to obtain them.

### "The Philips HomeID backend returned a server error for your account"
This message during cloud login means the verification code was accepted but the Philips HomeID backend returned a server error (HTTP 5xx) when the integration requested your account profile. It is a problem on Philips's servers with your account data, not a device or network fault, and the integration sends the same request the official app does. The usual cause is a stale or broken device record on the account.

When the HomeID backend fails this way the integration still queries the IoT device registry and the Air+ registry, which are separate services on Philips's side. You only see this message if none of them listed a device, so there is nothing left for the integration to try.

To fix it:

- Log out of the official Philips HomeID app, log back in, then remove the device and pair it again. Do this even if the device is still listed after logging back in, because the app can show a cached entry over a record the server can no longer serve. Re-pairing rebuilds that record and clears the error. Then retry the cloud login in Home Assistant.
- A 5xx can also be transient, so if the above does not apply you can wait a while and retry.

The backend's error response is written to the Home Assistant log on the `HomeID profile failed` line.

### FUSION Air Fryer Shows Only the Power Switch
Some air fryer firmwares power down the appliance controller (NCP) while the Wi-Fi module stays connected to the cloud. The device then answers no port read, so the integration has no properties to build the cooking entities from.

Turn the **Power** switch on: the appliance re-advertises its ports and the remaining entities appear within a few seconds. Waking it at its own control panel works too, and is picked up at the next port retry (five minutes at most). The Power switch tracks the appliance's cooking status afterwards, so it reads off again once the appliance settles in standby.

### No Credentials Found (Credential Extractor Returns Empty)
On some firmwares, the Philips app initially communicates with the device via **cloud relay** (Philips MQTT servers) and does not store local credentials. This can happen when you install the app on a new device and log into your Philips account without completing the local authentication step.

To generate local credentials, make sure the app and device are on the **same network**, then look for the **"Your appliance needs updating"** banner on the home screen or device dashboard. Tap **"Ok, let's start"** to trigger local authentication, then run the credential extractor again. See step 4 in [Method 1](#method-1-credential-extractor-tool).

### "Could not obtain encryption key" or "The credentials are invalid or the device rejected them" with HTTP Toolkit credentials
The integration only needs an `encryption_key` when the device was detected on plain HTTP (port 80) rather than HTTPS (port 443). Every device seen so far uses HTTPS and plain JSON, so first make sure the device is reachable on port 443. When a device is detected on HTTP and you enter credentials without an encryption key, the integration tries to fetch it from the device automatically. If that fails, the most common causes are:

- **Cloud vs local credentials**: HTTP Toolkit captures all traffic. Make sure the credentials you captured came from requests to the **device's local IP address**, not to Philips cloud servers. Cloud credentials will not work for local control.
- **Device not in correct state**: The encryption key exchange requires valid local credentials. If the device doesn't recognize the credentials, the exchange will fail.
- **Credential extractor is the recommended method**: The extractor reads credentials (including the encryption key) directly from the app's storage, which is more reliable than intercepting traffic. The extractor now automatically handles SELinux by temporarily setting it to Permissive when needed.

### Cloud-only Firmware

> [!WARNING]
> If your airfryer works locally (a single firmware version such as `1.6.0`), do not install any firmware update the Philips app offers for it. The app does not label the FUSION migration: it appears as an ordinary version number, for example `2.6.8` offered to a device running `1.6.0`, and a user who installed it ended up on `4.0.0/0.6.8`, which is FUSION. There is no way back. FUSION firmware never generates local credentials, so from then on the device can only be reached through the Philips cloud. The integration's Firmware update entity shows the offered version for information only and never installs it.

Some newer firmware versions do not generate local credentials at all. The Philips app communicates with the device exclusively through cloud relay (MQTT via AWS IoT at `ats.prod.eu-da.iot.versuni.com`), and the credential extractor finds nothing because there are no local credentials stored on the device.

**Known affected firmwares:**
- HD9255 firmware 4.0.0/0.6.8
- HD9280 firmware 4.0.0/0.6.8
- HD9285 firmware 1.6.2/0.6.8
- HD9285 firmware 1.1.8/0.5.6

FUSION devices have two firmware numbers separated by `/` (NCP firmware / host firmware). Devices with a single firmware version are non-FUSION and use local HTTP.

**Symptoms:**
- The credential extractor finds no credentials in any method
- The `--dump-all` flag shows only app settings (no device credentials)
- `COMMUNICATION_LIB_PREFERENCES` (the extractor's Encrypted Preferences method) is completely empty
- Traffic interception shows all communication goes through cloud websockets, never to the device's local IP
- The device is already paired with the app via the cloud
- Credentials captured from cloud traffic (HTTP Toolkit) do not work for local auth

**What is happening:** The device does run a local HTTP server (it is discoverable via zeroconf). However, the app chooses to use cloud-only communication on these firmwares. Since the app never performs local authentication, no `client_id` or `client_secret` are stored on the phone. The credential extractor tool will find nothing.

**Resolution:** The integration now supports these devices via **Cloud Relay (MQTT)**. During setup, if no local credentials are available but the device has an `externalDeviceId` (FUSION registration), the integration automatically creates a cloud relay entry. See [Cloud Relay (FUSION devices)](#cloud-relay-fusion-devices).

### Empty Database
If `network_node.db` is empty in the SQLite editor, your device firmware stores credentials in EncryptedSharedPreferences instead of SQLite. Use [Method 1: Credential Extractor Tool](#method-1-credential-extractor-tool) or the built-in cloud login, which gets the credentials from the Philips cloud and never reads the phone.

---

## Technical Details

| Aspect | Details |
|--------|---------|
| Protocol | HTTPS (port 443). Plain HTTP (port 80) is also probed, but no known device uses it |
| Authentication | PHILIPS-Condor challenge-response (SHA256) |
| Payload Encryption | None over HTTPS. A device answering on plain HTTP would get AES-128-CBC/PKCS7 bodies (key fetched from `/security`), a path no known device uses |
| Discovery | Zeroconf (`_philipscondor._tcp.local.` or `_http._tcp.local.`) / SSDP (`urn:philips-com:device:DiProduct:1`) |
| Polling | Local devices: configurable via integration options (default: 60s idle, 10s cooking). A cycle whose first read goes unanswered stops there instead of timing out on every port. FUSION devices push their state, with a heartbeat every 5 minutes (20s while an air fryer is cooking) |
| Port Discovery | Model-based lookup (HD9280 -> `airfryer`, HD9880 -> `venusaf`, etc.), falls back to probing. An espresso machine whose model is recognised (EP or SM) is only asked for its own ports and its firmware |
| Cloud Relay | FUSION devices via MQTT over WSS (AWS IoT, paho-mqtt, NCP port commands) |
| Translations | 12 languages: EN, FR, DE, NL, IT, ES, PT, PT-BR, PL, ZH-HANS, KO, SV |

For in-depth protocol documentation, see:
- [Protocol notes](docs/PROTOCOL.md) - How the Philips HomeID app talks to appliances: local pairing and PhilipsCondor auth, payload encryption, discovery, the FUSION MQTT relay and the Gigya OIDC cloud login

---

## Support This Project

If you find this integration useful, you can support its development:

[![PayPal](https://img.shields.io/badge/PayPal-Donate-blue.svg?logo=paypal)](https://www.paypal.me/RenaudAllard)

---

## Acknowledgments

A huge thank you to [LucaTomei](https://github.com/LucaTomei) for his extensive and tireless debugging of the MQTT cloud relay implementation. His detailed testing, logs, and patience were instrumental in getting FUSION device support working. This integration would not support cloud-only devices without his help.

Many thanks to [mira-eisenstein](https://github.com/mira-eisenstein) for the PAW5320 pet feeder support. They wrote the first feeder pull request, reviewed every round of the feed now, meal editing and feeder event work line by line, and tested each build on a real feeder. Their reviews caught a path that could have fed twice for one press, their measurements showed that long history windows lost their oldest events, and their write round confirmed meal editing on the feeder. Thanks as well to the feeder's owner, who allowed every test press and meal change.

---

## Disclaimer

This is an unofficial integration and is not affiliated with Philips or Versuni. Use at your own risk.

---

## License

BSD 2-Clause License - see [LICENSE](LICENSE) for details.

Copyright (c) 2025-2026, Renaud Allard <renaud@allard.it>
