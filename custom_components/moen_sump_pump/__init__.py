"""The Moen Flo NAB Sump Pump Monitor integration."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MoenFloNABClient, MoenFloNABApiError, MoenFloNABMqttClient
from .const import DOMAIN
from .entity import active_alerts, device_display_name, events_for_device
from .statistics import async_import_pump_statistics

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.UPDATE]

# Adaptive polling constants
MIN_POLL_INTERVAL = 10  # Minimum polling interval in seconds
MAX_POLL_INTERVAL = 300  # Maximum polling interval in seconds (5 minutes)
ALERT_MAX_INTERVAL = 60  # Maximum interval when non-info alerts are active
CYCLE_WINDOW_MINUTES = 15  # Look back window for counting recent cycles

# Pump threshold detection constants
PUMP_HISTORY_WINDOW = 20  # Number of recent cycles used to compute median pump on/off distances

# Storage constants
STORAGE_VERSION = 1
STORAGE_KEY = "moen_sump_pump_thresholds"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Moen Flo NAB from a config entry."""
    username = entry.data[CONF_USERNAME]
    password = entry.data[CONF_PASSWORD]

    session = async_get_clientsession(hass)
    client = MoenFloNABClient(username, password, session)

    # Authenticate
    try:
        await client.authenticate()
    except MoenFloNABApiError as err:
        _LOGGER.error("Failed to authenticate: %s", err)
        return False

    # Create coordinator
    coordinator = MoenFloNABDataUpdateCoordinator(hass, client)

    # Load persistent pump thresholds from storage
    await coordinator.async_load_thresholds()

    # Fetch initial data
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await coordinator.async_enable_critical_alerts(entry)
    async_remove_retired_entities(hass, entry)

    # Reconcile the device registry with the Moen account now and after every
    # poll. Registered before the platforms' listeners, so a re-added monitor is
    # moved onto its new DUID before entities are created for that DUID.
    async_reconcile_devices(hass, entry, coordinator)

    @callback
    def _reconcile_after_poll() -> None:
        if coordinator.reload_pending:
            return
        if async_reconcile_devices(hass, entry, coordinator):
            # The old DUID's entities are still loaded under the entity IDs
            # that now belong to the new DUID; reload to rebuild them.
            async_reload_after_move(hass, entry, coordinator)

    entry.async_on_unload(coordinator.async_add_listener(_reconcile_after_poll))

    # Forward to platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow deleting a device only once it is gone from the Moen account.

    A device still in the account would come straight back with new entity IDs.
    """
    coordinator: MoenFloNABDataUpdateCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    duids = {ident for domain, ident in device_entry.identifiers if domain == DOMAIN}
    if coordinator is not None and duids & set(coordinator.data or {}):
        return False
    for duid in duids:
        ir.async_delete_issue(hass, DOMAIN, f"device_removed_{duid}")
        if coordinator is not None:
            coordinator.forget_device(duid)
    return True


def _registry_devices_by_duid(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, dr.DeviceEntry]:
    """Return this entry's registry devices keyed by DUID."""
    devices = {}
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        for domain, ident in device.identifiers:
            if domain == DOMAIN:
                devices[ident] = device
    return devices


# Unique ID suffixes of entities the integration no longer provides. Their
# registry entries are deleted on setup so they don't linger as "not provided".
#   _last_alert: the Active Alerts count, replaced in 2.5.0b2 by the Active
#   Alert sensor, which now lists every active alert.
RETIRED_UNIQUE_ID_SUFFIXES = ("_last_alert",)


@callback
def async_remove_retired_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete registry entries for entities the integration no longer creates."""
    ent_reg = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if entity.platform == DOMAIN and entity.unique_id.endswith(RETIRED_UNIQUE_ID_SUFFIXES):
            ent_reg.async_remove(entity.entity_id)
            _LOGGER.info("Removed retired entity %s", entity.entity_id)


@callback
def async_reload_after_move(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: MoenFloNABDataUpdateCoordinator
) -> None:
    """Reload the entry after a device move; stop adding entities until then."""
    coordinator.reload_pending = True
    hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))


@callback
def async_reconcile_devices(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: MoenFloNABDataUpdateCoordinator
) -> bool:
    """Match registry devices to the devices now in the Moen account.

    When a monitor is removed from the Moen app and set up again it gets a new
    DUID. If exactly one device that has left the account has the same name,
    its registry device and entities are moved to the new DUID before entities
    are created for it, so entity IDs, history and settings carry over. Every
    other device that has left the account gets a Repairs issue offering to
    move it onto a current device or delete it.

    Returns True when a device was moved.
    """
    data = coordinator.data or {}
    if not data:
        # An empty device list is more likely an API hiccup than every monitor
        # being removed; entities are unavailable meanwhile, so wait.
        return False
    moved = False

    registered = _registry_devices_by_duid(hass, entry)
    orphans = {duid: dev for duid, dev in registered.items() if duid not in data}

    for duid in data:
        ir.async_delete_issue(hass, DOMAIN, f"device_removed_{duid}")
        if duid in registered:
            continue
        name = device_display_name(duid, data[duid])
        matches = [old for old, dev in orphans.items() if dev.name == name]
        if len(matches) == 1:
            old_duid = matches[0]
            _LOGGER.info(
                "Device %s (%s) was re-added in the Moen app as %s; moving its "
                "entities to the new device ID",
                name, old_duid, duid,
            )
            async_move_device(hass, coordinator, old_duid, duid)
            del orphans[old_duid]
            moved = True

    for old_duid, device in orphans.items():
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"device_removed_{old_duid}",
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="device_removed",
            translation_placeholders={"name": device.name_by_user or device.name or old_duid},
            data={"entry_id": entry.entry_id, "old_duid": old_duid},
        )
    return moved


@callback
def async_move_device(
    hass: HomeAssistant,
    coordinator: MoenFloNABDataUpdateCoordinator,
    old_duid: str,
    new_duid: str,
) -> bool:
    """Move the registry device and entities of old_duid onto new_duid.

    Any entities the new DUID already had are removed. If the platforms are
    already loaded, the config entry must be reloaded afterwards so entities
    are rebuilt on the moved registry entries.
    """
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    old_device = dev_reg.async_get_device(identifiers={(DOMAIN, old_duid)})
    if old_device is None:
        return False

    new_device = dev_reg.async_get_device(identifiers={(DOMAIN, new_duid)})
    if new_device is not None:
        # Removing the device also removes its entity registry entries.
        dev_reg.async_remove_device(new_device.id)

    for entity in er.async_entries_for_device(
        ent_reg, old_device.id, include_disabled_entities=True
    ):
        if entity.platform == DOMAIN and entity.unique_id.startswith(f"{old_duid}_"):
            ent_reg.async_update_entity(
                entity.entity_id,
                new_unique_id=new_duid + entity.unique_id[len(old_duid):],
            )
    dev_reg.async_update_device(old_device.id, new_identifiers={(DOMAIN, new_duid)})

    coordinator.move_device_state(old_duid, new_duid)
    ir.async_delete_issue(hass, DOMAIN, f"device_removed_{old_duid}")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        # Disconnect MQTT clients
        await coordinator.disconnect_mqtt()

    return unload_ok


class MoenFloNABDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching Moen Flo NAB data."""

    def __init__(self, hass: HomeAssistant, client: MoenFloNABClient) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=MAX_POLL_INTERVAL),
        )
        self.client = client
        self.devices = {}
        self.mqtt_clients = {}  # Store MQTT clients per device
        self._last_alert_state = {}  # Track alert states for adaptive polling
        self._first_refresh = True  # Track if this is the first data fetch
        self._notification_metadata = {}  # Cache notification ID to title mappings per device
        self._pump_thresholds = {}  # Persistent pump on/off thresholds per device
        self._distance_history = {}  # Track last 24 readings per device for event detection
        self._pending_cycles = {}  # Transient mid-cycle detection state (not persisted)
        self._store = Store(hass, STORAGE_VERSION, STORAGE_KEY)  # Persistent storage for thresholds
        self._last_cycle_date = {}  # Most recent cycle date seen per device
        self._migrations: list[str] = []  # One-time migrations already done
        self.reload_pending = False  # Set while a reload after a device move is queued

    async def async_load_thresholds(self) -> None:
        """Load pump thresholds and distance history from persistent storage."""
        data = await self._store.async_load()
        if data:
            self._pump_thresholds = data.get("thresholds", {})
            self._distance_history = data.get("distance_history", {})
            self._migrations = data.get("migrations", [])
            _LOGGER.info("Loaded pump thresholds for %d device(s) from storage", len(self._pump_thresholds))
            _LOGGER.info("Loaded distance history for %d device(s) from storage", len(self._distance_history))
            # Migrate from old scalar format (pump_on_distance/pump_off_distance) to history lists
            for device_duid, thresholds in self._pump_thresholds.items():
                if "pump_on_distance" in thresholds and "pump_on_history" not in thresholds:
                    old_on = thresholds.pop("pump_on_distance", None)
                    old_off = thresholds.pop("pump_off_distance", None)
                    thresholds["pump_on_history"] = [old_on] if old_on is not None else []
                    thresholds["pump_off_history"] = [old_off] if old_off is not None else []
                    _LOGGER.info("Device %s: migrated thresholds from scalar to history format", device_duid)
        else:
            _LOGGER.debug("No stored pump thresholds found, starting fresh")

    async def async_save_thresholds(self) -> None:
        """Save pump thresholds and distance history to persistent storage."""
        await self._store.async_save({
            "thresholds": self._pump_thresholds,
            "distance_history": self._distance_history,
            "migrations": self._migrations,
        })
        _LOGGER.debug("Saved pump thresholds for %d device(s) to storage", len(self._pump_thresholds))
        _LOGGER.debug("Saved distance history for %d device(s) to storage", len(self._distance_history))

    async def async_enable_critical_alerts(self, entry: ConfigEntry) -> None:
        """Enable the Critical Alerts sensor once on existing installs.

        It used to be disabled by default; it is now on so active critical
        alerts reach the Maintenance dashboard. Only entities the integration
        disabled are enabled; ones a user disabled stay off.
        """
        if "critical_alerts_enabled" in self._migrations:
            return
        ent_reg = er.async_get(self.hass)
        for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            if (
                entity.unique_id.endswith("_critical_alerts")
                and entity.disabled_by == er.RegistryEntryDisabler.INTEGRATION
            ):
                ent_reg.async_update_entity(entity.entity_id, disabled_by=None)
                _LOGGER.info("Enabled %s", entity.entity_id)
        self._migrations.append("critical_alerts_enabled")
        await self.async_save_thresholds()

    def move_device_state(self, old_duid: str, new_duid: str) -> None:
        """Carry learned pump thresholds and history over to a new DUID.

        The new DUID may already have a reading or two from polls before the
        move; the old device's learned thresholds win unless the new one has
        already confirmed pump cycles of its own.
        """
        old_thresholds = self._pump_thresholds.pop(old_duid, None)
        if old_thresholds and not self._pump_thresholds.get(new_duid, {}).get("cycle_count"):
            self._pump_thresholds[new_duid] = old_thresholds
        old_history = self._distance_history.pop(old_duid, [])
        new_history = old_history + self._distance_history.get(new_duid, [])
        if new_history:
            self._distance_history[new_duid] = new_history[-24:]
        self.hass.async_create_task(self.async_save_thresholds())

    def forget_device(self, duid: str) -> None:
        """Drop stored state for a device deleted from Home Assistant."""
        self._pump_thresholds.pop(duid, None)
        self._distance_history.pop(duid, None)
        self.hass.async_create_task(self.async_save_thresholds())

    async def _async_update_data(self):
        """Fetch data from API."""
        try:
            # Get list of locations (houses)
            try:
                locations = await self.client.get_locations()
                _LOGGER.debug(f"Found {len(locations)} location(s)")
            except Exception as err:
                _LOGGER.warning(f"Failed to get locations: {err}")
                locations = []

            # Get list of all devices
            devices_list = await self.client.get_devices()

            # Filter to only NAB (sump pump monitor) devices
            nab_devices = [d for d in devices_list if d.get("deviceType") == "NAB"]

            if not nab_devices:
                _LOGGER.warning("No NAB (sump pump monitor) devices found")
                return {}

            _LOGGER.debug(f"Found {len(nab_devices)} NAB device(s) out of {len(devices_list)} total devices")

            data = {}

            for device in nab_devices:
                device_duid = device.get("duid")
                client_id = device.get("clientId")
                location_id = device.get("locationId")
                federated_identity = device.get("federatedIdentity")

                if not device_duid or not client_id:
                    _LOGGER.warning("Device missing duid or clientId: %s", device)
                    continue

                # Set cognito identity ID for API calls that require it
                # (pump cycles, environment data, pump health)
                if federated_identity:
                    self.client._cognito_identity_id = federated_identity
                else:
                    _LOGGER.warning("Device %s missing federatedIdentity, some API calls may fail", device_duid)

                # Find the location name for this device
                location_name = None
                if location_id and locations:
                    for loc in locations:
                        if loc.get("locationId") == location_id:
                            location_name = loc.get("nickname")
                            break

                # Store both IDs and location info for future use
                device_data = {
                    "duid": device_duid,
                    "clientId": client_id,
                    "locationId": location_id,
                    "locationName": location_name,
                    "info": device,
                    # Newest reading time seen on any poll. Unlike last_reading
                    # it survives polls that get no MQTT data, so
                    # device_is_offline() can still judge a stuck connected flag.
                    "last_reported": (self.data or {}).get(device_duid, {}).get("last_reported"),
                }

                # Get/create MQTT client for this device
                mqtt_client = self.mqtt_clients.get(device_duid)
                if mqtt_client is None:
                    mqtt_client = self.client.create_mqtt_client(client_id)
                    if mqtt_client:
                        # Connect to MQTT
                        connected = await mqtt_client.connect()
                        if connected:
                            self.mqtt_clients[device_duid] = mqtt_client
                            _LOGGER.info("Established MQTT connection for device %s", device_duid)
                        else:
                            _LOGGER.warning("Failed to connect MQTT for device %s, using REST fallback", device_duid)
                            mqtt_client = None
                elif mqtt_client.needs_reconnect():
                    # Credentials expired, need to reconnect with fresh ID token
                    _LOGGER.info("MQTT credentials expired for device %s, reconnecting", device_duid)
                    try:
                        # Ensure we have fresh tokens
                        await self.client.authenticate()
                        # Reconnect with new ID token
                        reconnected = await mqtt_client.reconnect_with_new_token(self.client._id_token)
                        if not reconnected:
                            _LOGGER.warning("Failed to reconnect MQTT for device %s, using REST fallback", device_duid)
                            mqtt_client = None
                            # Remove from cache so we can try fresh connection next time
                            self.mqtt_clients.pop(device_duid, None)
                    except Exception as err:
                        _LOGGER.error("Failed to reauthenticate during MQTT reconnect for device %s: %s. Using REST fallback", device_duid, err)
                        mqtt_client = None
                        # Remove from cache so we can try fresh connection next time
                        self.mqtt_clients.pop(device_duid, None)

                # Get live telemetry via MQTT
                try:
                    if mqtt_client and mqtt_client.is_connected:
                        # Trigger fresh sensor reading. The command goes through the
                        # Moen REST shadow update handler: the app credentials used for
                        # MQTT are no longer allowed to publish to shadow/update, only
                        # to shadow/get. The device reacts to the REST update the same way.
                        await self.client.update_shadow(client_id, "sens_on")
                        # Wait for device to take reading and update shadow (~2 seconds)
                        await asyncio.sleep(2)
                        # Request shadow via MQTT to get the fresh reading
                        await mqtt_client.request_shadow()
                        # Wait for shadow response
                        await asyncio.sleep(1)

                        # Stop streaming to preserve battery
                        await self.client.update_shadow(client_id, "updates_off")

                        # Get shadow data from MQTT client
                        reported = mqtt_client.last_shadow_data
                        if reported:
                            # Merge shadow data into device info
                            device_data["info"]["crockTofDistance"] = reported.get(
                                "crockTofDistance", device_data["info"].get("crockTofDistance")
                            )
                            device_data["info"]["droplet"] = reported.get(
                                "droplet", device_data["info"].get("droplet")
                            )
                            device_data["info"]["connected"] = reported.get(
                                "connected", device_data["info"].get("connected")
                            )
                            device_data["info"]["wifiRssi"] = reported.get(
                                "wifiRssi", device_data["info"].get("wifiRssi")
                            )
                            device_data["info"]["batteryPercentage"] = reported.get(
                                "batteryPercentage", device_data["info"].get("batteryPercentage")
                            )
                            device_data["info"]["powerSource"] = reported.get(
                                "powerSource", device_data["info"].get("powerSource")
                            )
                            device_data["info"]["alerts"] = reported.get(
                                "alerts", device_data["info"].get("alerts")
                            )

                            device_data["last_reading"] = mqtt_client.last_reading_time
                            if mqtt_client.last_reading_time is not None:
                                device_data["last_reported"] = mqtt_client.last_reading_time

                            # Track water distance for threshold calculation.
                            # -1 means the monitor can't read its water sensor;
                            # feeding it in would look like a pump cycle.
                            distance = reported.get("crockTofDistance")
                            if isinstance(distance, (int, float)) and distance >= 0:
                                # Detect pump events for threshold learning
                                self._detect_pump_events(device_duid, distance)

                            _LOGGER.debug(
                                "Updated device %s with MQTT shadow data (water level: %s mm)",
                                device_duid,
                                reported.get("crockTofDistance"),
                            )
                        else:
                            _LOGGER.warning("No shadow data received from MQTT for device %s", device_duid)
                    else:
                        _LOGGER.warning("MQTT not connected for device %s, using cached telemetry data", device_duid)

                except Exception as err:
                    _LOGGER.warning(
                        "Failed to get shadow data for device %s: %s", device_duid, err
                    )

                # Calculate pump thresholds from water distance history (updated by MQTT above)
                device_data["pump_thresholds"] = self._calculate_pump_thresholds(device_duid)

                # Get environment data (temp/humidity) using numeric ID
                try:
                    env_data = await self.client.get_device_environment(client_id)
                    device_data["environment"] = env_data
                except Exception as err:
                    _LOGGER.warning(
                        "Failed to get environment data for device %s: %s",
                        device_duid,
                        err,
                    )
                    device_data["environment"] = {}

                # Get pump health data using numeric ID
                try:
                    health_data = await self.client.get_pump_health(client_id)
                    device_data["pump_health"] = health_data
                except Exception as err:
                    _LOGGER.warning(
                        "Failed to get pump health for device %s: %s", device_duid, err
                    )
                    device_data["pump_health"] = {}

                # Get pump cycle history + last usage using numeric ID.
                # Mirrors the app's OverviewFragment.updateDeviceState() flow:
                #   1. enableDropletUpdates() → drop_on (device starts streaming state transitions)
                #   2. [brief delay for device to flush pending pump events to backend]
                #   3. fetch session history AND last usage (both after the flush)
                #   4. updates_off (stop streaming to conserve battery during power outages)
                try:
                    try:
                        await self.client.enable_droplet_updates(client_id)
                        # Give the device time to push any buffered pump state transitions
                        # to the backend before we fetch data.
                        await asyncio.sleep(3)
                    except Exception as err:
                        _LOGGER.debug("enable_droplet_updates failed for %s: %s", device_duid, err)

                    # Fetch last usage after drop_on flush
                    try:
                        last_usage = await self.client.get_last_usage(client_id)
                        device_data["last_usage"] = last_usage
                    except Exception as err:
                        _LOGGER.warning(
                            "Failed to get last usage for device %s: %s", device_duid, err
                        )
                        device_data["last_usage"] = {}

                    # On first refresh, fetch all available cycles for statistics import
                    # On subsequent updates, fetch last 50 cycles for incremental updates
                    limit = 1000 if self._first_refresh else 50
                    cycles = await self.client.get_pump_cycles(client_id, limit=limit)
                    device_data["pump_cycles"] = cycles

                    # Import statistics only when there are new cycles
                    latest_date = cycles[0].get("date", "") if cycles else ""
                    if cycles and (self._first_refresh or latest_date != self._last_cycle_date.get(device_duid)):
                        device_name = device.get("nickname", f"Sump Pump {device_duid[:8]}")
                        await async_import_pump_statistics(
                            self.hass,
                            device_duid,
                            device_name,
                            cycles,
                        )
                        self._last_cycle_date[device_duid] = latest_date

                except Exception as err:
                    _LOGGER.warning("Failed to get pump cycles for device %s: %s", device_duid, err)
                    device_data["pump_cycles"] = []
                finally:
                    # Always stop streaming after we're done — mirrors app pausing overview.
                    # Critical for battery conservation during power outages.
                    try:
                        await self.client.disable_droplet_updates(client_id)
                    except Exception as err:
                        _LOGGER.debug("disable_droplet_updates failed for %s: %s", device_duid, err)

                # Get event logs for water detection using UUID
                # NOTE: Event logs are also used to build notification metadata
                try:
                    events = await self.client.get_device_logs(device_duid, limit=200)
                    events = events_for_device(events, client_id)
                    device_data["event_logs"] = {"events": events}
                except Exception as err:
                    _LOGGER.warning(
                        "Failed to get event logs for device %s: %s", device_duid, err
                    )
                    device_data["event_logs"] = {"events": []}

                # Build notification metadata map (only once per device)
                if device_duid not in self._notification_metadata:
                    try:
                        notification_map = await self.client.get_notification_metadata(device_duid)
                        self._notification_metadata[device_duid] = notification_map
                        _LOGGER.info(
                            "Built notification metadata for device %s: %d types",
                            device_duid[:8],
                            len(notification_map)
                        )
                    except Exception as err:
                        _LOGGER.warning(
                            "Failed to build notification metadata for device %s: %s",
                            device_duid,
                            err
                        )
                        self._notification_metadata[device_duid] = {}

                # Store notification metadata in device data for sensors to access
                device_data["notification_metadata"] = self._notification_metadata.get(device_duid, {})

                # Get active alerts from v2 API (replaces shadow alerts)
                # This provides the same alert list as the mobile app
                try:
                    active_alerts_list = await self.client.get_active_alerts()

                    # Filter to this device's alerts
                    device_alerts = [
                        alert for alert in active_alerts_list
                        if str(alert.get("duid")) == str(client_id)
                    ]

                    # Convert list to dictionary format for sensor compatibility
                    # Shadow format: {"262": {...}, "218": {...}}
                    # ACTIVE format: [{...}, {...}] with severity included
                    notification_metadata = device_data.get("notification_metadata", {})
                    alerts_dict = {}
                    for alert in device_alerts:
                        alert_id = alert.get("id")
                        if alert_id:
                            # Severity comes from v2 API; fall back to notification_metadata
                            severity = alert.get("severity") or notification_metadata.get(str(alert_id), {}).get("severity")
                            alerts_dict[alert_id] = {
                                "state": alert.get("state"),
                                "timestamp": alert.get("time"),
                                "severity": severity,
                                "dismiss": alert.get("dismiss"),
                                "title": alert.get("title"),
                                "text": alert.get("text"),
                            }

                    # Override shadow alerts with ACTIVE alerts
                    device_data["info"]["alerts"] = alerts_dict

                    _LOGGER.debug(
                        "Updated device %s with %d active alert(s) from v2 API",
                        device_duid[:8],
                        len(alerts_dict)
                    )
                except Exception as err:
                    _LOGGER.warning(
                        "Failed to get active alerts for device %s: %s. Using shadow alerts.",
                        device_duid,
                        err
                    )
                    # Keep shadow alerts as fallback (already set above)

                # Get firmware update status
                try:
                    firmware_info = await self.client.get_latest_firmware(client_id)
                    device_data["firmware_info"] = firmware_info
                except Exception as err:
                    _LOGGER.warning(
                        "Failed to get firmware info for device %s: %s", device_duid, err
                    )
                    device_data["firmware_info"] = {}

                data[device_duid] = device_data

                # Implement adaptive polling based on alert state
                self._update_poll_interval(device_duid, device_data)

            # Close MQTT connections for devices no longer in the account
            for gone in [d for d in self.mqtt_clients if d not in data]:
                try:
                    await self.mqtt_clients.pop(gone).disconnect()
                    _LOGGER.info("Device %s left the Moen account; closed its MQTT connection", gone)
                except Exception as err:
                    _LOGGER.debug("Error disconnecting MQTT for removed device %s: %s", gone, err)

            # Mark first refresh as complete
            if self._first_refresh:
                self._first_refresh = False
                _LOGGER.info("Initial data fetch and statistics import complete")

            return data

        except MoenFloNABApiError as err:
            raise UpdateFailed(f"Error communicating with API: {err}")

    def _update_poll_interval(self, device_duid: str, device_data: dict):
        """Update polling interval based on pump activity and active alerts.

        Adaptive polling formula: interval = 180 / cycles_in_last_15_min
        - Minimum: 10 seconds
        - Maximum: 300 seconds (5 minutes)
        - Alert override: 60 second maximum when non-info alerts are active
        """
        from datetime import datetime, timezone

        # Count cycles in last 15 minutes
        pump_cycles = device_data.get("pump_cycles", [])
        now = datetime.now(timezone.utc)
        recent_cycles = 0

        for cycle in pump_cycles:
            try:
                cycle_time_str = cycle.get("date", "")
                if cycle_time_str:
                    cycle_time = datetime.fromisoformat(cycle_time_str.replace("Z", "+00:00"))
                    minutes_ago = (now - cycle_time).total_seconds() / 60
                    if minutes_ago <= CYCLE_WINDOW_MINUTES:
                        recent_cycles += 1
            except (ValueError, AttributeError):
                continue

        # Calculate base interval: 180 / cycles (with divide-by-zero protection)
        if recent_cycles == 0:
            calculated_interval = MAX_POLL_INTERVAL
        else:
            calculated_interval = 180 / recent_cycles

        # Apply hard limits
        calculated_interval = max(MIN_POLL_INTERVAL, min(calculated_interval, MAX_POLL_INTERVAL))

        # Poll faster while a critical or warning condition is active
        has_non_info_alert = any(
            alert.severity in ("critical", "warning")
            for alert in active_alerts(device_data)
        )

        # Apply alert override
        if has_non_info_alert:
            final_interval = min(calculated_interval, ALERT_MAX_INTERVAL)
        else:
            final_interval = calculated_interval

        # Create timedelta
        new_interval = timedelta(seconds=final_interval)

        # Get previous interval for comparison
        previous_interval = self.update_interval.total_seconds() if self.update_interval else MAX_POLL_INTERVAL

        # Only update and log if interval changed significantly (>5 seconds difference)
        if abs(final_interval - previous_interval) > 5:
            self.update_interval = new_interval
            alert_note = f" (capped by alerts)" if has_non_info_alert and final_interval == ALERT_MAX_INTERVAL else ""
            _LOGGER.info(
                "Device %s: %d cycles in last %d min → polling every %.0fs%s",
                device_duid,
                recent_cycles,
                CYCLE_WINDOW_MINUTES,
                final_interval,
                alert_note
            )

    def _detect_pump_events(self, device_duid: str, current_distance: float) -> None:
        """Detect pump cycles from sudden distance increases.

        Uses a two-phase approach to avoid false detections from mid-cycle polls:

        Phase 1 - Entry: A 20mm+ jump enters a pending state, locking pump_on at the
        pre-jump reading and setting pump_off_candidate to the post-jump reading.

        Phase 2 - Confirmation: Each subsequent reading either:
          - Updates pump_off_candidate upward (>=15mm increase, pump still draining)
          - Confirms the cycle immediately (any decrease, basin refilling = pump done)
          - Increments a stable counter (<15mm change); confirms after 2 stable readings

        Confirmed values are blended into stored thresholds using 95/5 weighting.
        Pending state is not persisted and is cleared on restart.

        Args:
            device_duid: Device UUID
            current_distance: Current water distance in mm
        """
        import time

        # Initialize history for device if not present
        if device_duid not in self._distance_history:
            self._distance_history[device_duid] = []

        history = self._distance_history[device_duid]

        # Get previous reading before adding current
        previous_distance = history[-1]["distance"] if history else None

        # Add current reading to history
        history.append({
            "distance": current_distance,
            "timestamp": time.time()
        })

        # Keep only last 24 readings
        if len(history) > 24:
            history.pop(0)

        # Save history after each update to persist across restarts
        self.hass.async_create_task(self.async_save_thresholds())

        # Need previous reading to detect change
        if previous_distance is None:
            return

        # Initialize thresholds if not present
        if device_duid not in self._pump_thresholds:
            self._pump_thresholds[device_duid] = {
                "pump_on_history": [],
                "pump_off_history": [],
                "cycle_count": 0,
                "last_cycle": None,
            }

        thresholds = self._pump_thresholds[device_duid]
        delta = current_distance - previous_distance
        pending = self._pending_cycles.get(device_duid)

        if pending is not None:
            # Phase 2: already in a pending cycle, track until confirmed
            if delta >= 15:
                # Pump still draining - update candidate and reset stable counter
                pending["pump_off"] = current_distance
                pending["stable_count"] = 0
                _LOGGER.debug("Device %s: Pump still draining, pump_off candidate now %d mm",
                              device_duid, int(current_distance))
            elif delta < 0:
                # Basin refilling - pump definitely done, confirm immediately
                self._confirm_pump_cycle(device_duid, pending, thresholds, reason="basin refilling")
                del self._pending_cycles[device_duid]
            else:
                # Flat/noisy reading - increment stable counter
                pending["stable_count"] += 1
                if pending["stable_count"] >= 2:
                    self._confirm_pump_cycle(device_duid, pending, thresholds, reason="stable readings")
                    del self._pending_cycles[device_duid]
        elif delta >= 20:
            # Phase 1: large jump detected, enter pending state
            self._pending_cycles[device_duid] = {
                "pump_on": previous_distance,
                "pump_off": current_distance,
                "stable_count": 0,
            }
            _LOGGER.debug("Device %s: Pump cycle started (jump: %d mm), pump_on candidate: %d mm",
                          device_duid, int(delta), int(previous_distance))

    def _confirm_pump_cycle(self, device_duid: str, pending: dict, thresholds: dict, reason: str) -> None:
        """Confirm a detected pump cycle and append to the sliding history window.

        Stores the last PUMP_HISTORY_WINDOW raw pump_on and pump_off readings.
        Thresholds are computed as the median of all readings in the window, making
        them robust to outliers without any hard clamps or special-case logic.
        Works correctly with any number of readings — cold starts use however many
        cycles have been observed so far.

        Args:
            device_duid: Device UUID
            pending: Pending cycle state dict with pump_on and pump_off
            thresholds: Stored thresholds dict to update in place
            reason: Human-readable confirmation reason for logging
        """
        import statistics
        import time

        pump_on = int(pending["pump_on"])
        pump_off = int(pending["pump_off"])

        on_history = thresholds.setdefault("pump_on_history", [])
        off_history = thresholds.setdefault("pump_off_history", [])

        on_history.append(pump_on)
        off_history.append(pump_off)

        if len(on_history) > PUMP_HISTORY_WINDOW:
            on_history.pop(0)
        if len(off_history) > PUMP_HISTORY_WINDOW:
            off_history.pop(0)

        thresholds["cycle_count"] = thresholds.get("cycle_count", 0) + 1
        thresholds["last_cycle"] = time.time()

        median_on = int(statistics.median(on_history))
        median_off = int(statistics.median(off_history))
        _LOGGER.info(
            "Device %s: Pump cycle confirmed (%s) - ON: %d mm, OFF: %d mm (median of %d readings)",
            device_duid, reason, median_on, median_off, len(on_history),
        )
        self.hass.async_create_task(self.async_save_thresholds())

    def _calculate_pump_thresholds(self, device_duid: str) -> dict:
        """Return pump on/off distance thresholds derived from the sliding history window.

        Computes the median of all stored pump_on and pump_off readings. Works with
        any number of readings — returns values as soon as at least one cycle has
        been confirmed. Cold-start readings will be less reliable but improve as the
        window fills toward PUMP_HISTORY_WINDOW cycles.

        Args:
            device_duid: Device UUID

        Returns:
            Dictionary with pump_on_distance, pump_off_distance, and observation count.
            Empty dict if no pump events detected yet.
        """
        import statistics

        if device_duid not in self._pump_thresholds:
            return {}

        thresholds = self._pump_thresholds[device_duid]
        on_history = thresholds.get("pump_on_history", [])
        off_history = thresholds.get("pump_off_history", [])

        if not on_history or not off_history:
            return {}

        median_on = int(statistics.median(on_history))
        median_off = int(statistics.median(off_history))

        if median_off <= median_on:
            return {}

        return {
            "pump_on_distance": median_on,
            "pump_off_distance": median_off,
            "observation_count": len(on_history),
            "cycle_count": thresholds.get("cycle_count", 0),
            "pump_on_history": list(on_history),
            "pump_off_history": list(off_history),
        }

    async def disconnect_mqtt(self):
        """Disconnect all MQTT clients."""
        for device_duid, mqtt_client in self.mqtt_clients.items():
            try:
                await mqtt_client.disconnect()
                _LOGGER.info("Disconnected MQTT for device %s", device_duid)
            except Exception as err:
                _LOGGER.error("Error disconnecting MQTT for device %s: %s", device_duid, err)
        self.mqtt_clients.clear()
