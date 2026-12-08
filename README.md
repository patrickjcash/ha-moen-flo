# Moen Smart Sump Pump Monitor - Home Assistant Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge)](https://github.com/custom-components/hacs)
![GitHub Release](https://img.shields.io/github/v/release/patrickjcash/ha-moen-flo?style=for-the-badge)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.1%2B-blue.svg?style=for-the-badge)
![License](https://img.shields.io/github/license/patrickjcash/ha-moen-flo?style=for-the-badge)
![IoT Class](https://img.shields.io/badge/IoT%20Class-Cloud%20Polling-blue.svg?style=for-the-badge)

A custom Home Assistant integration for the Moen Smart Sump Pump Monitor (model S2000ESUSA), providing real-time monitoring of water levels, temperature, humidity, pump health, and system status.

> **Note:** This device was previously branded as "Moen Flo Smart Sump Pump Monitor". The product line has been rebranded to simply "Moen Smart Sump Pump Monitor".

> **⚠️ IMPORTANT DISCLAIMER**
> This is an **unofficial integration** provided for **informational purposes only**. It may stop working at any time and should **NOT** be relied upon as a safety-critical monitoring system. See full [Disclaimer](#disclaimer) below. **Use at your own risk.**

## What's New in v2.5.0

🚨 **Alerts on the Maintenance dashboard**

- **Critical Alerts** is on by default, so an active critical alert puts the monitor on Home Assistant's Maintenance dashboard
- **Active Alert** lists every active alert in plain English (e.g. "Main Pump Failed, Backup Pump Failed"), with the full list and a `count` in its attributes
- Cleared alerts no longer count as active

🔌 **Offline and removed monitors**

- While a monitor is offline, its readings show as unavailable instead of old values; the new **Last Reading** sensor shows when it last reported
- A monitor removed from the Moen account no longer reports false states such as AC power off

♻️ **Device lifecycle**

- New monitors appear without reloading the integration
- A monitor removed from the Moen app and set up again keeps its device, entity IDs and history instead of getting `_2` duplicates
- Devices that left the account show up in **Settings → Repairs** and can be deleted from the device page

⚠️ **Breaking change:** the **Active Alerts** count sensor (`sensor.{device}_active_alerts`) is removed. Use `binary_sensor.{device}_critical_alerts` or `sensor.{device}_active_alert` instead.

See the [CHANGELOG](CHANGELOG.md) for complete details.

## Features

### Sensors (enabled by default)
- **Critical Alerts** - Problem binary sensor, ON while a critical alert is active; puts the monitor on Home Assistant's Maintenance dashboard
- **Active Alert** - Every active critical and warning alert as text, most severe first (e.g. "Main Pump Failed, Backup Pump Failed"), or "None"; attributes include the full alert list with severity and timestamps
- **Last Pump Cycle** - Timestamp of the last pump cycle with detailed water in/out data
- **Next Pump Cycle** - Timestamp of the Moen backend's estimated next cycle
- **Water Level** - Basin fullness percentage (0–100%)
  - 100% = basin full (pump about to start), 0% = basin empty (pump just finished)
  - Computed from a sliding window median of the last 20 pump cycles; tolerates outliers and self-corrects without manual intervention
- **Temperature** - Ambient temperature in the sump pit
- **Humidity** - Relative humidity in the sump pit (%)

### Sensors (disabled by default)
- **Warning Alerts** - Problem binary sensor, ON while a warning alert is active
- **Flood Risk** - Binary sensor, reflects the device's flood risk assessment (OFF when the backend reports `normal` or `unknown`, ON otherwise)
- **Water Detection** - Binary sensor, detects water via the remote sensing cable (moisture sensor)

### Diagnostic Sensors (enabled by default)
- **Battery** - Battery percentage and remaining life
- **WiFi Signal** - WiFi RSSI in dBm
- **Connectivity** - Device online/offline status
- **AC Power** - ON when device is on AC power, OFF when on battery backup
- **Last Reading** - When the monitor last reported a water level reading

While the monitor is offline, its readings show as unavailable rather than old values. Connectivity and the alert sensors stay available.

### Diagnostic Sensors (disabled by default)
- **Water Distance** - Raw distance from ToF sensor to water surface in mm
- **Daily Pump Capacity** - Percentage of daily pump capacity used
- **Estimated Pump On Distance** / **Estimated Pump Off Distance** - Sliding window median thresholds; include `history_mm` attribute with the last 20 raw readings
- **Polling Period** - Current adaptive polling interval in seconds
- **Pump Cycles Last 15 Minutes** - Recent cycle count (drives adaptive polling)
- **Primary/Backup Pump Manufacturer, Model, Install Date** - Pump configuration data
- **Basin Diameter** - Sump pit diameter
- **Backup Pump Test Frequency, Battery Requires Water, Installed** - Backup pump configuration

### Buttons (diagnostic, disabled by default)
- **Reset Primary Pump Status** - Clears Pathway 2 pump alerts (e.g. "Main Pump Not Stopping")
- **Reset Backup Pump Status** - Same for backup pump (only shown if backup pump is configured)
- **Dismiss Alerts** - Acknowledges all dismissible active alerts

### Long-Term Statistics
- **Pump Volume Statistics** - Automatically imported for Energy Dashboard integration
  - **Three separate statistics**: Total Pump Volume, Primary Pump Volume, Backup Pump Volume
  - Track primary and backup pump usage independently
  - Historical pump volume with per-cycle granularity
  - Enables daily/weekly/monthly graphs
  - View in Energy Dashboard under "Water" category
  - Backfills weeks of historical data on first load
  - **See [Viewing Pump Volume Statistics](#viewing-pump-volume-statistics) below for access instructions**


## Installation

### Prerequisites
- Home Assistant 2024.1 or newer
- A Moen Smart Sump Pump Monitor (S2000ESUSA) registered to your Moen account
- Your Moen account email and password

### Method 1: HACS (Recommended)

HACS (Home Assistant Community Store) makes installation and updates easy.

> **Note:** This integration is not yet published in the HACS default repository. You need to add it as a **custom repository** first.

1. **Install HACS** (if not already installed)
   - Follow the official HACS installation guide: https://hacs.xyz/docs/setup/download
   - Restart Home Assistant after HACS installation

2. **Add Custom Repository**

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=patrickjcash&repository=ha-moen-flo&category=integration)

   Click the badge above to add this repository to HACS directly, OR:
   - Open HACS in Home Assistant
   - Click the three dots menu (⋮) in the top right
   - Select "Custom repositories"
   - Add this repository URL: `https://github.com/patrickjcash/ha-moen-flo`
   - Select category: "Integration"
   - Click "Add"

3. **Install Integration**
   - In HACS, search for "Moen Smart Sump Pump Monitor"
   - Click on the integration
   - Click "Download"
   - Restart Home Assistant

### Method 2: Manual Installation

1. **Download Files**
   ```bash
   cd /config
   git clone https://github.com/patrickjcash/ha-moen-flo.git
   ```

2. **Copy Files**
   ```bash
   cp -r ha-moen-flo/custom_components/moen_sump_pump /config/custom_components/
   ```

   Your directory structure should look like:
   ```
   config/
   ├── custom_components/
   │   └── moen_sump_pump/
   │       ├── __init__.py
   │       ├── manifest.json
   │       ├── api.py
   │       ├── config_flow.py
   │       ├── sensor.py
   │       ├── binary_sensor.py
   │       ├── const.py
   │       └── strings.json
   ```

3. **Restart Home Assistant**

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=moen_sump_pump)

1. Click the badge above to add the integration directly, OR navigate to **Settings** → **Devices & Services**
2. Click the **+ Add Integration** button
3. Search for "Moen Smart Sump Pump Monitor"
4. Enter your Moen account email and password
5. Click **Submit**

The integration will automatically discover your devices and create all sensors.

### Verification

After setup, verify all entities are created:

**Sensors (enabled by default):**
- `binary_sensor.{device}_critical_alerts`
- `sensor.{device}_active_alert`
- `sensor.{device}_last_pump_cycle`
- `sensor.{device}_next_pump_cycle`
- `sensor.{device}_water_level`
- `sensor.{device}_temperature`
- `sensor.{device}_humidity`

**Diagnostic Sensors (enabled by default):**
- `binary_sensor.{device}_connectivity`
- `binary_sensor.{device}_ac_power`
- `sensor.{device}_battery`
- `sensor.{device}_wifi_signal`

Wait 5 minutes for the first update cycle, then verify sensor values match what you see in the Moen mobile app.

## Usage

### Monitoring Water Levels
The water level sensor reports the distance from the sensor to the water surface in millimeters. A lower value means the water level is higher (closer to the sensor).

**Important Attributes:**
- `distance_cm` - Distance in centimeters for easier reading
- `water_trend` - rising/stable/receding
- `flood_risk` - Current flood risk level
- `basin_diameter_inches` - Diameter of the sump pit (inches)
- `basin_diameter_mm` - Diameter of the sump pit (millimeters)

### Pump Health Monitoring
The Daily Pump Capacity sensor shows what percentage of the pump's daily capacity has been used. This helps identify if your pump is being overworked.

### Detailed Cycle Data
The Last Pump Cycle sensor now includes comprehensive data about each pump operation:
- **Water In Rate** - How fast water is entering the basin (gallons per minute)
- **Water In Duration** - How long water was filling
- **Water Out Volume** - Exact gallons pumped out
- **Water Out Duration** - How long the pump ran
- **Backup Pump Status** - Whether backup pump was engaged

### Flood Risk Detection
The Flood Risk binary sensor (disabled by default) reflects Moen's own flood risk assessment of the basin, from the device's AWS IoT Shadow. It is off while Moen reports the risk as "normal" or "unknown", and on for any other value. Its attributes include the water level, water trend and both pump states.

For alerts, use **Critical Alerts** and **Active Alert** (see [Alert Monitoring](#alert-monitoring)).

### Water Detection
The Water Detection binary sensor monitors the optional remote sensing cable (moisture sensor). This is separate from the water level sensor in the sump pit. The sensing cable can detect water in areas away from the sump pit, such as:
- Floor drains
- Water heater pans
- Under washing machines
- Basement floors

When water contacts the sensing cable, the sensor will turn ON and remain ON until the water is cleared.

### Alert Monitoring
An alert counts as active while its condition is occurring, whether or not you've acknowledged it in the Moen app. Once the condition clears it stops counting, even if it's still in the app's list. Suppressed alerts don't count.

- **Critical Alerts** turns ON while a critical alert is active. It is a `problem` sensor, so the monitor shows up on Home Assistant's Maintenance dashboard.
- **Active Alert** lists every active critical and warning alert in plain English, most severe first (for example "Main Pump Failed, Backup Pump Failed"), or "None". Info alerts such as "Backup Test Scheduled" are left out of the text, as in the Moen app. If the list is longer than Home Assistant's 255-character limit for a state, it ends with "+N more".

The Active Alert attributes give the details:
- `count`: number of active critical and warning alerts
- `alerts`: every active alert (info included) with its ID, description, severity, timestamp, state and, when Moen gives one, its `text`
- `severity`, `alert_id`, `since`, `text`: the most severe alert; `text` is Moen's explanation, which often says what to do (for example "Raise sensor 3 to 4 inches above highest safe water level then press Settings->Equipment Change.")
- `recent_cleared_alerts`: up to 5 alerts whose condition has cleared, for context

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

Unknown alert codes are displayed as "Alert {code}" with full details preserved for troubleshooting.

### Diagnostic Sensors
Diagnostic sensors are automatically hidden in the UI but can be accessed through:
1. **Device Page**: Go to Settings → Devices & Services → Moen Flo NAB → Select your device
2. **Enable in UI**: Click on a diagnostic entity and enable "Show in UI" if you want it visible

These sensors are useful for:
- Monitoring device connectivity and WiFi strength
- Tracking battery health and remaining backup power
- Viewing active device alerts and system status
- Troubleshooting connection issues

### Viewing Pump Volume Statistics

The integration automatically imports pump volume history as **long-term statistics**, which enables historical tracking and graphing. Statistics are stored separately from sensors and accessed differently.

**Three separate statistics are available:**
- **Total Pump Volume** - All pump cycles combined
- **Primary Pump Volume** - Only cycles where primary pump ran alone
- **Backup Pump Volume** - Only cycles where backup pump engaged

#### Where to Find Statistics:

**Option 1: Energy Dashboard (Recommended)**
1. Navigate to **Settings** → **Dashboards** → **Energy**
2. Click **Add Consumption** in the Water section
3. Select the statistic(s) for your device (e.g., `Sump Pump Total Pump Volume`, `Sump Pump Primary Pump Volume`, `Sump Pump Backup Pump Volume`)
4. View daily, weekly, monthly, or yearly pump usage
5. Compare primary vs backup pump activity over time

**Option 2: History Panel**
1. Navigate to **History** (sidebar or `/history`)
2. Click the entity selection dropdown
3. Search for your device name (e.g., "Sump Pump")
4. Select the **statistic** (not sensor) - it will have a chart icon
5. Adjust time range to view historical data

**Option 3: Statistics Graph Card**
Add a Statistics Graph card to any dashboard:
```yaml
type: statistics-graph
entities:
  - sensor.sump_pump_water_volume
stat_types:
  - sum
period: day
```

**Option 4: Developer Tools**
1. Navigate to **Developer Tools** → **Statistics**
2. Search for your device name or "pump_volume"
3. View raw statistics data and metadata

#### Important Notes:
- **Statistics ≠ Sensors**: Statistics are stored in Home Assistant's long-term recorder database, separate from sensor entities
- **Search by Device Name**: Look for your device name (e.g., "Sump Pump Water Volume"), not "pump_volume"
- **Reload Integration**: After first installation, reload the integration to trigger statistics import
- **Historical Data**: The integration automatically backfills weeks of historical pump cycles on first load
- **Incremental Updates**: New pump cycles are automatically added to statistics during each update

### Automations

#### Example: Alert Notification (Any Issue)
```yaml
automation:
  - alias: "Sump Pump Alert Detected"
    trigger:
      - platform: state
        entity_id: binary_sensor.sump_pump_flood_risk
        to: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "⚠️ Sump Pump Alert!"
          message: "{{ states('sensor.sump_pump_active_alert') }}"
          data:
            priority: high
```

#### Example: Critical Alert
```yaml
automation:
  - alias: "Sump Pump Critical Alert"
    trigger:
      - platform: state
        entity_id: binary_sensor.sump_pump_critical_alerts
        to: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "🚨 Sump pump problem"
          message: "{{ states('sensor.sump_pump_active_alert') }} - Check immediately!"
          data:
            priority: high
            tag: "sump_critical"
```

#### Example: Water Detection Alert
```yaml
automation:
  - alias: "Water Detected by Sensing Cable"
    trigger:
      - platform: state
        entity_id: binary_sensor.sump_pump_water_detection
        to: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "💧 Water Detected!"
          message: "Remote sensing cable has detected water"
          data:
            priority: high
```

#### Example: Pump Overwork Warning
```yaml
automation:
  - alias: "Sump Pump Overworked"
    trigger:
      - platform: numeric_state
        entity_id: sensor.sump_pump_daily_pump_capacity
        above: 75
    action:
      - service: notify.mobile_app
        data:
          title: "Pump Running Frequently"
          message: "Sump pump has used {{ states('sensor.sump_pump_daily_pump_capacity') }}% of daily capacity"
```

#### Example: Power Loss Alert
```yaml
automation:
  - alias: "Sump Pump Power Loss"
    trigger:
      - platform: state
        entity_id: binary_sensor.sump_pump_ac_power
        to: "off"
    action:
      - service: notify.mobile_app
        data:
          title: "⚡ Sump Pump Power Loss"
          message: "Sump pump is running on battery backup"
```

#### Example: Temperature Monitoring
```yaml
automation:
  - alias: "Sump Pit Temperature Alert"
    trigger:
      - platform: numeric_state
        entity_id: sensor.sump_pump_temperature
        below: 40
    action:
      - service: notify.mobile_app
        data:
          title: "🥶 Low Temperature Alert"
          message: "Sump pit temperature is {{ states('sensor.sump_pump_temperature') }}°F - freeze risk"
```

#### Example: Low Battery Alert
```yaml
automation:
  - alias: "Sump Pump Low Battery"
    trigger:
      - platform: numeric_state
        entity_id: sensor.sump_pump_battery
        below: 20
    action:
      - service: notify.mobile_app
        data:
          title: "🔋 Low Battery Alert"
          message: "Sump pump monitor battery is at {{ states('sensor.sump_pump_battery') }}%"
```

#### Example: WiFi Connection Issue
```yaml
automation:
  - alias: "Sump Pump WiFi Weak Signal"
    trigger:
      - platform: numeric_state
        entity_id: sensor.sump_pump_wifi_signal
        below: -80
        for:
          minutes: 10
    action:
      - service: notify.mobile_app
        data:
          title: "📶 Weak WiFi Signal"
          message: "Sump pump monitor has weak WiFi signal ({{ states('sensor.sump_pump_wifi_signal') }} dBm)"
```

## API Details

This integration uses the Moen API with AWS Cognito authentication. The API backend is shared with the "Flo" branded devices but uses a different authentication pool.

> **Developer Note:** The API internally uses the term "NAB" (Network Attached Basin) for this device type in endpoint names and identifiers. This is not user-facing and is maintained in the code for clarity when working with the API.

### Dual ID System
The API uses two different IDs for the same device:
- **UUID (`duid`)** - Used for device lists and event logs
- **Numeric ID (`clientId`)** - Used for telemetry and usage statistics

### Endpoints
- **Authentication**: AWS Cognito User Pool
- **Device List**: `smartwater-app-device-api-prod-list`
- **Live Telemetry (Shadow API)**: `smartwater-app-shadow-api-prod-get` / `smartwater-app-shadow-api-prod-update`
- **Environment Data**: `fbgpg_usage_v1_get_device_environment_latest_prod` (Temperature/Humidity)
- **Pump Health**: `fbgpg_usage_v1_get_my_usage_device_history_top10_prod`
- **Pump Cycles**: `fbgpg_usage_v1_get_my_usage_device_history_prod` (Detailed cycle data)
- **Event Logs**: `fbgpg_logs_v1_get_device_logs_user_prod`

### Live Telemetry via AWS IoT Shadow
The integration uses the **AWS IoT Device Shadow** API to retrieve real-time sensor readings:

1. **Shadow Update Trigger**: Sends `sens_on` command to device via shadow update endpoint
2. **Wait Period**: Waits 3 seconds for device to take fresh sensor readings
3. **Shadow Retrieval**: Retrieves live telemetry from `state.reported` in device shadow
4. **Data Merge**: Merges fresh shadow data (water level, alerts, connectivity, etc.) with cached device data

This ensures water level readings and alert states are always current, not stale cached values. The shadow API was discovered through reverse engineering the Moen mobile app.

### Update Interval
The integration polls the API every 5 minutes by default. Each update:
- Triggers the device to take fresh sensor readings
- Retrieves live telemetry from AWS IoT Shadow
- Updates all sensor values with the latest data

This balances data freshness with API rate limits and device sensor lifespan.

## Troubleshooting

### Integration Not Loading
- Check Home Assistant logs for errors: **Settings** → **System** → **Logs**
- Verify your credentials are correct
- Ensure your Moen account has access to the device

### Sensors Showing "Unknown" or "Unavailable"
- Wait for the next update cycle (5 minutes)
- Check that your device is online in the Moen app. Readings are unavailable while the monitor is offline.
- Water Level and Water Distance are unavailable while the monitor can't read its water level sensor (alert 301), or when the last reading is more than 15 minutes old

### Monitor Removed or Re-added in the Moen App
- If you set a monitor up again in the Moen app with the same name, its existing device and entities move to it automatically.
- Otherwise, **Settings → Repairs** shows the device that left your account. Choose its new device to move the entities onto it, or delete it. You can also delete it from the device page.
- Verify device is reporting data (some fields may not be available on all models)

### Authentication Errors
- Verify your email and password are correct
- Try logging into the Moen mobile app to confirm credentials
- Check if your account requires 2FA (not currently supported)

### Temperature/Humidity Not Updating
- Ensure your device model supports these sensors
- Check the device data in the coordinator debug logs
- Some devices may not report temperature/humidity if sensors are not present

## Supported Devices

This integration is designed for the **Moen Smart Sump Pump Monitor (model S2000ESUSA)**. It will not work with:
- Moen Smart Water Monitor (different API)
- Moen Smart Water Shutoff (different API)
- Other Flo-branded water devices (different API)

## Data Privacy

This integration:
- Stores your Moen credentials in Home Assistant's secure storage
- Communicates directly with Moen's API (no third-party servers)
- Does not collect or transmit any data outside your Home Assistant instance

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
