# Moen Smart Sump Pump Monitor - Home Assistant Integration

[![Marketplace](https://img.shields.io/badge/Marketplace-custom%20repository-orange.svg?style=for-the-badge)](https://www.home-assistant.io/integrations/marketplace/)
![GitHub Release](https://img.shields.io/github/v/release/patrickjcash/ha-moen-flo?style=for-the-badge)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.11%2B-blue.svg?style=for-the-badge)
![License](https://img.shields.io/github/license/patrickjcash/ha-moen-flo?style=for-the-badge)
![IoT Class](https://img.shields.io/badge/IoT%20Class-Cloud%20Polling-blue.svg?style=for-the-badge)

A custom Home Assistant integration for the Moen Smart Sump Pump Monitor (models S2000ESUSA and S2000ESCAN): water level, pump cycles, alerts, temperature, humidity, battery and connectivity.

> **Note:** This device was previously branded as "Moen Flo Smart Sump Pump Monitor". The product line has been rebranded to simply "Moen Smart Sump Pump Monitor".

> **⚠️ IMPORTANT DISCLAIMER**
> This is an **unofficial integration** provided for **informational purposes only**. It may stop working at any time and should **NOT** be relied upon as a safety-critical monitoring system. See full [Disclaimer](#disclaimer) below. **Use at your own risk.**

## What's New in v2.5

🚨 **Alerts on the Maintenance dashboard**

- **Critical Alerts** is on by default, so an active critical alert puts the monitor on Home Assistant's Maintenance dashboard
- **Active Alert** lists every active alert in plain English (e.g. "Main Pump Failed, Backup Pump Failed"), with Moen's explanation of what to do in its `text` attribute
- Cleared alerts no longer count as active

🔌 **Offline and removed monitors**

- While a monitor is offline, its readings show as unavailable instead of old values; the **Last Reading** sensor shows when it last reported
- A monitor removed from the Moen account no longer reports false states such as AC power off

♻️ **Device lifecycle**

- New monitors appear without reloading the integration
- A monitor removed from the Moen app and set up again keeps its device, entity IDs and history instead of getting `_2` duplicates
- Devices that left the account show up in **Settings → Repairs** and can be deleted from the device page

⚠️ **Breaking change in 2.5.0:** the **Active Alerts** count sensor (`sensor.{device}_active_alerts`) is removed. Use `binary_sensor.{device}_critical_alerts` or `sensor.{device}_active_alert` instead.

See the [CHANGELOG](CHANGELOG.md) for complete details.

## Features

### Sensors (enabled by default)
- **Critical Alerts** - Problem binary sensor, ON while a critical alert is active; puts the monitor on Home Assistant's Maintenance dashboard
- **Active Alert** - Every active critical and warning alert as text, most severe first (e.g. "Main Pump Failed, Backup Pump Failed"), or "None"
- **Last Pump Cycle** - When the pump last ran, with water in/out details for that cycle
- **Next Pump Cycle** - When Moen expects the pump to run next
- **Water Level** - How full the basin is, 0–100%: 100% is where the pump turns on, 0% is where it turns off. The on and off levels are learned from the last 20 pump cycles (a median, so odd readings don't throw it off)
- **Water Detection** - Binary sensor for the optional remote sensing cable (moisture sensor)
- **Temperature** - Ambient temperature at the monitor
- **Humidity** - Relative humidity at the monitor (%)

### Sensors (disabled by default)
- **Warning Alerts** - Problem binary sensor, ON while a warning alert is active
- **Flood Risk** - Binary sensor for Moen's own flood risk assessment (OFF when Moen reports `normal` or `unknown`, ON otherwise)

### Diagnostic sensors (enabled by default)
- **Battery** - Monitor battery percentage
- **WiFi Signal** - WiFi signal strength in dBm, as last reported by the monitor; it can stay the same for days
- **Connectivity** - Whether the monitor is online: off when Moen reports it disconnected and its last water reading is over 15 minutes old
- **AC Power** - ON on mains power, OFF when running on its battery
- **Last Reading** - When the monitor last reported a water level reading

While the monitor is offline, its readings show as unavailable rather than old values. Connectivity and the alert sensors stay available.

### Diagnostic sensors (disabled by default)
- **Water Distance** - Distance from the sensor to the water surface
- **Daily Pump Capacity** - Percentage of the pump's daily capacity used
- **Estimated Pump On Distance** / **Estimated Pump Off Distance** - The learned pump on/off levels behind Water Level; the `history_mm` attribute has the last 20 readings
- **Polling Period** - Current polling interval in seconds
- **Pump Cycles Last 15 Minutes** - Recent cycle count, which speeds up polling
- **Primary/Backup Pump Manufacturer, Model, Install Date**, **Basin Diameter**, **Backup Pump Test Frequency, Battery Requires Water, Installed** - Equipment details entered in the Moen app

### Buttons (disabled by default)
- **Dismiss Alerts** - Acknowledges all active alerts that Moen allows to be dismissed
- **Reset Primary Pump Status** - Clears pump alerts that can't be dismissed, such as "Main Pump Not Stopping" (the app's View Device → Primary Pump → Reset Status)
- **Reset Backup Pump Status** - The same for the backup pump (only when a backup pump is configured)

### Pump Volume History
Long-term statistics of the water pumped out, per cycle: total, primary pump only, and cycles where Moen reports the backup pump ran. See [Pump Volume Statistics](#pump-volume-statistics).

## Installation

### Prerequisites
- Home Assistant 2025.11 or newer
- A Moen Smart Sump Pump Monitor (S2000ESUSA, or S2000ESCAN in Canada) registered to your Moen account
- Your Moen account email and password

### Method 1: Marketplace (Recommended)

Since Home Assistant 2026.11, community integrations are installed from the **Marketplace** (formerly HACS) under **Settings → Marketplace**. This integration isn't in the default list yet, so add it from its link:

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=patrickjcash&repository=ha-moen-flo&category=integration)

Click the button above, OR:
1. Go to **Settings → Marketplace**
2. Select **Add from link** (upper right)
3. Under **GitHub link**, enter `patrickjcash/ha-moen-flo` and select **Add**. If asked for the **Type**, choose **Integration**
4. Open the repository and install it
5. Restart Home Assistant

**Beta versions:** stable releases are installed by default. To get betas, open **Settings → Devices & services → Marketplace**, find this repository's device, enable its **Pre-release** switch entity and turn it on.

**Home Assistant 2025.11 to 2026.10:** use HACS instead. In HACS, open the three dots menu (⋮) → **Custom repositories**, add `https://github.com/patrickjcash/ha-moen-flo` with category **Integration**, then download **Moen Smart Sump Pump Monitor** and restart. Updating Home Assistant to 2026.11 or later moves HACS installs to the Marketplace automatically.

### Method 2: Manual Installation

1. Download the [latest release](https://github.com/patrickjcash/ha-moen-flo/releases/latest) and copy its `custom_components/moen_sump_pump` folder (the whole folder) into your Home Assistant `config/custom_components/` folder
2. Restart Home Assistant

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=moen_sump_pump)

1. Click the button above to add the integration directly, OR go to **Settings** → **Devices & services**
2. Select **+ Add Integration**
3. Search for "Moen Smart Sump Pump Monitor"
4. Enter your Moen account email and password
5. Select **Submit**

The integration finds every monitor on your Moen account and creates its entities. Monitors you add to the account later appear automatically.

### Verification

After setup, each monitor's device page should show:

**Sensors:**
- `binary_sensor.{device}_critical_alerts`
- `sensor.{device}_active_alert`
- `sensor.{device}_last_pump_cycle`
- `sensor.{device}_next_pump_cycle`
- `sensor.{device}_water_level`
- `binary_sensor.{device}_water_detection`
- `sensor.{device}_temperature`
- `sensor.{device}_humidity`

**Diagnostic:**
- `binary_sensor.{device}_connectivity`
- `binary_sensor.{device}_ac_power`
- `sensor.{device}_battery`
- `sensor.{device}_wifi_signal`
- `sensor.{device}_last_reading`

Water Level needs a few pump cycles to learn the pump's on and off levels before it shows a percentage.

## Usage

### Water Level and Water Distance
**Water Level** shows how full the basin is between the pump's learned off level (0%) and on level (100%). Its attributes include `current_distance_mm`, `pump_on_distance_mm`, `pump_off_distance_mm` and `observation_count`.

**Water Distance** (disabled by default) is the raw reading: the distance from the sensor down to the water, so a smaller value means higher water. Its attributes include `water_trend` (rising/stable/receding), `flood_risk`, and the basin diameter.

Both are unavailable while the monitor can't read its water level sensor (alert 301), or when the last reading is more than 15 minutes old.

### Pump Cycles
The **Last Pump Cycle** sensor's attributes describe the most recent cycle:
- `water_in_rate` - How fast water came in while the basin filled
- `water_in_duration` - How long the basin took to fill
- `water_out_volume` - Water pumped out
- `water_out_duration` - How long the pump ran
- `backup_pump_ran` - Whether Moen reports the backup pump ran

Moen works these out from the water level, so a misplaced or obstructed sensor can produce odd cycles, including false backup pump runs.

**Daily Pump Capacity** (disabled by default) shows how much of the pump's daily capacity has been used, which helps spot a pump that's working too hard.

### Flood Risk
The **Flood Risk** binary sensor (disabled by default) reflects Moen's own flood risk assessment of the basin. It is off while Moen reports the risk as "normal" or "unknown", and on for any other value. Its attributes include the water level, water trend and both pump states.

For alerts, use **Critical Alerts** and **Active Alert** (see [Alert Monitoring](#alert-monitoring)).

### Water Detection
The **Water Detection** binary sensor reports the optional remote sensing cable, which detects water away from the sump pit, such as at a floor drain, water heater or washing machine. It turns ON when the cable detects water and back OFF when Moen reports the water is gone. It's separate from the water level sensor in the pit.

### Alert Monitoring
An alert counts as active while its condition is occurring, whether or not you've acknowledged it in the Moen app. Once the condition clears it stops counting, even if it's still in the app's list. Suppressed alerts don't count.

- **Critical Alerts** turns ON while a critical alert is active. It is a `problem` sensor, so the monitor shows up on Home Assistant's Maintenance dashboard.
- **Active Alert** lists every active critical and warning alert in plain English, most severe first (for example "Main Pump Failed, Backup Pump Failed"), or "None". Info alerts such as "Backup Test Scheduled" are left out of the text, as in the Moen app. If the list is longer than Home Assistant's 255-character limit for a state, it ends with "+N more".

The Active Alert attributes give the details:
- `count`: number of active critical and warning alerts
- `alerts`: every active alert (info included) with its ID, description, severity, timestamp, state and, when Moen gives one, its `text`
- `severity`, `alert_id`, `since`, `text`: the most severe alert; `text` is Moen's explanation, which often says what to do (for example "Raise sensor 3 to 4 inches above highest safe water level then press Settings->Equipment Change.")
- `recent_cleared_alerts`: up to 5 alerts whose condition has cleared, for context

Some alerts can't be dismissed and clear only when the problem is fixed. Moen's `text` says what fixes it.

**Confirmed Alert Codes** (critical and warning; the info events that mark a problem clearing, such as 259 Flood Risk Cleared, are in [API_DOCUMENTATION.md](API_DOCUMENTATION.md#alert-id-reference)):
- 218: Backup Test Scheduled (info, `dismiss: false`)
- 224: High Water Level (warning)
- 232: Overflow Water Level (critical)
- 236: Sensor Too Close (critical, `dismiss: false`; clears after the sensor is raised and **Settings → Equipment Change** is run in the app)
- 250: Water Detected (critical)
- 252: Water Was Detected (cleared)
- 254: Critical Flood Risk (critical)
- 256: High Flood Risk (critical)
- 258: Flood Risk (warning)
- 260: Main Pump Failed (critical)
- 262: Main Pump Overwhelmed (critical)
- 266: Main Pump Not Stopping (warning)
- 268: Backup Pump Failed (critical)
- 301: Water Level Sensor Communication Lost (critical)
- 303: Faulty Sensor Installation (critical)
- 1718: Main Power Lost (warning, `dismiss: false`)
- 2803: Device Lost (critical)

Alert codes not in this list are shown as "Alert {code}", with Moen's own title and text when it sends them.

### Diagnostic and Disabled Entities
Diagnostic entities are listed under **Diagnostic** on the monitor's device page (**Settings → Devices & services → Moen Smart Sump Pump Monitor**, then the device). Entities that are disabled by default are hidden there; to use one, open it, select the settings (gear) icon and turn on **Enabled**.

### Pump Volume Statistics
The integration records how much water each pump cycle moved as long-term statistics, three per monitor:
- **{device} Total Pump Volume** - every pump cycle
- **{device} Primary Pump Volume** - cycles where only the primary pump ran
- **{device} Backup Pump Volume** - cycles where Moen reports the backup pump ran

These are statistics, not entities: they don't appear in the entity list. To chart one, add a **Statistics graph** card to a dashboard and pick it by name in the card editor, with the **Change** stat type and a daily or weekly period. Their IDs look like `moen_sump_pump:{device_uuid}_pump_volume` (`_primary_pump_volume`, `_backup_pump_volume`), and **Tools → Statistics** lists them.

### Automations

These examples use Home Assistant's automation YAML; paste one into a new automation with **Edit in YAML**. Replace `north_sump_monitor` with your device's entity ID prefix, and `notify.mobile_app_your_phone` with your phone's notify action.

#### Critical alert
```yaml
alias: "Sump pump critical alert"
triggers:
  - trigger: state
    entity_id: binary_sensor.north_sump_monitor_critical_alerts
    to: "on"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "🚨 Sump pump problem"
      message: >-
        {{ states('sensor.north_sump_monitor_active_alert') }}.
        {{ state_attr('sensor.north_sump_monitor_active_alert', 'text') or '' }}
mode: single
```

#### Water detected by the sensing cable
```yaml
alias: "Water detected by sensing cable"
triggers:
  - trigger: state
    entity_id: binary_sensor.north_sump_monitor_water_detection
    to: "on"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "💧 Water detected"
      message: "The remote sensing cable has detected water"
mode: single
```

#### Power loss
```yaml
alias: "Sump pump monitor on battery"
triggers:
  - trigger: state
    entity_id: binary_sensor.north_sump_monitor_ac_power
    to: "off"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "⚡ Sump pump power loss"
      message: "The sump pump monitor lost mains power and is running on its battery"
mode: single
```

#### Freeze risk
```yaml
alias: "Sump pit freeze risk"
triggers:
  - trigger: numeric_state
    entity_id: sensor.north_sump_monitor_temperature
    below: 40
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "🥶 Freeze risk"
      message: "Sump pit temperature is {{ states('sensor.north_sump_monitor_temperature') }}°"
mode: single
```

## How It Works

The integration talks to the same cloud service as the Moen app, signing in with your Moen account. Each update reads the monitor's live readings through Moen's AWS IoT connection (falling back to Moen's REST API), plus its pump cycles, alerts and environment data.

**Polling:** every 5 minutes when the pump is quiet. While the pump is cycling often it polls faster (down to every 10 seconds), and at least every 60 seconds while a critical or warning alert is active.

The API uses "NAB" as the internal name for this device type. Endpoints, payloads and alert IDs are documented in [API_DOCUMENTATION.md](API_DOCUMENTATION.md).

## Troubleshooting

### Integration Not Loading
- Check the Home Assistant logs: **Settings** → **System** → **Logs**
- Confirm you can sign in to the Moen app with the same email and password
- Accounts with two-factor authentication are not supported

### Sensors Showing "Unknown" or "Unavailable"
- Check the **Last Reading** sensor. If it's more than 15 minutes old, the monitor may be offline; check its power and WiFi. The Moen app's online status can be wrong, so go by Last Reading first.
- Water Level and Water Distance are unavailable while the monitor can't read its water level sensor (alert 301), or when the last reading is more than 15 minutes old
- Water Level stays unknown until it has seen a few pump cycles

### Alerts You Can't Clear
Some Moen alerts can't be dismissed and only clear when the condition is fixed. Check Active Alert's `text` attribute for Moen's instructions. For example, Sensor Too Close clears after the sensor is raised and **Settings → Equipment Change** is run in the Moen app.

### Monitor Removed or Re-added in the Moen App
- If you set a monitor up again in the Moen app with the same name, its existing device and entities move to it automatically.
- Otherwise, **Settings → Repairs** shows the device that left your account. Choose its new device to move the entities onto it, or delete it. You can also delete it from the device page.

## Supported Devices

This integration is designed for the **Moen Smart Sump Pump Monitor**:
- **S2000ESUSA** (US)
- **S2000ESCAN** (Canada), confirmed working by a user in [#4](https://github.com/patrickjcash/ha-moen-flo/issues/4)

It will not work with:
- Moen Smart Water Monitor (different API)
- Moen Smart Water Shutoff (different API)
- Other Flo-branded water devices (different API)

## Data Privacy

This integration:
- Stores your Moen email and password in its Home Assistant config entry
- Communicates only with Moen's cloud service (the same one the Moen app uses), with no other third-party servers
- Does not send your data anywhere else

## Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Submit a pull request

## Support

For issues, questions, or feature requests:
- Open an issue on GitHub
- Check existing issues for similar problems
- Provide Home Assistant logs when reporting bugs

## Credits

This integration was developed through reverse engineering of the Moen Flo mobile app API. Special thanks to the Home Assistant community for their support and guidance.

## License

This project is licensed under the MIT License - see LICENSE file for details.

## Disclaimer

**IMPORTANT: READ BEFORE USE**

This is an **unofficial, community-developed integration** and is:
- **NOT affiliated with, endorsed by, or supported by** Moen or Fortune Brands Home & Security, Inc.
- Provided "AS IS" without warranty of any kind, express or implied
- **FOR INFORMATIONAL PURPOSES ONLY** - not intended as a safety-critical system
- May stop working at any time due to API changes, device firmware updates, or service modifications

### Limitation of Liability

**THE AUTHORS AND CONTRIBUTORS OF THIS INTEGRATION SHALL NOT BE LIABLE FOR:**
- Any damages, losses, or injuries resulting from the use or inability to use this integration
- Failures to detect water levels, pump malfunctions, flooding, or any other hazardous conditions
- Data loss, property damage, or any consequential damages
- Any reliance placed on this integration for safety or critical monitoring

**YOU ASSUME ALL RISK** associated with the use of this integration. This software is provided for convenience and informational purposes only. **DO NOT rely solely on this integration for critical monitoring or safety applications.**

### No Warranty

This integration may:
- Stop functioning without notice due to API changes
- Provide inaccurate or delayed information
- Fail to alert you to critical conditions
- Experience bugs, errors, or unexpected behavior

**Always maintain proper physical monitoring and safety systems for your sump pump and water detection needs.**

### Use at Your Own Risk

By using this integration, you acknowledge and agree that:
1. You understand this is unofficial software reverse-engineered from the Moen API
2. The integration may break at any time without warning
3. You will not hold the authors liable for any damages or losses
4. You are responsible for implementing proper backup monitoring systems
5. This integration does not replace professional water detection or sump pump monitoring systems
