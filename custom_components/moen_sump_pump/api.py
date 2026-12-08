"""API client for Moen Flo NAB devices."""
import aiohttp
import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, List, Callable

_LOGGER = logging.getLogger(__name__)

try:
    import boto3
    from awsiot import mqtt_connection_builder
    from awscrt import mqtt, io, auth
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False
    _LOGGER.warning("MQTT libraries not available, using REST API only")

# API Constants
AUTH_URL = "https://4j1gkf0vji.execute-api.us-east-2.amazonaws.com/prod/v1/oauth2/token"
INVOKER_URL = "https://exo9f857n8.execute-api.us-east-2.amazonaws.com/prod/v1/invoker"

# NOTE: This CLIENT_ID is extracted from the Moen mobile app.
# It is app-specific (not user-specific) but may change with app updates.
CLIENT_ID = "6qn9pep31dglq6ed4fvlq6rp5t"

USER_AGENT = "Smartwater-iOS-prod-3.39.0"

# AWS IoT Constants (extracted from Moen mobile app)
IOT_ENDPOINT = "a1r2q5ic87novc-ats.iot.us-east-2.amazonaws.com"
IOT_REGION = "us-east-2"
IDENTITY_POOL_ID = "us-east-2:7880fbef-a3a8-4ffc-a0d1-74e686e79c80"
USER_POOL_ID = "us-east-2_9puIPVyv1"


class MoenFloNABApiError(Exception):
    """Base exception for Moen Flo NAB API errors."""
    pass


class MoenFloNABAuthError(MoenFloNABApiError):
    """Authentication error."""
    pass


class MoenFloNABClient:
    """Client for Moen Flo NAB API."""

    def __init__(self, username: str, password: str, session: aiohttp.ClientSession):
        """Initialize the client."""
        self.username = username
        self.password = password
        self.session = session
        self._access_token: Optional[str] = None
        self._id_token: Optional[str] = None
        self._token_expiry: Optional[datetime] = None
        self._cognito_identity_id: Optional[str] = None

    async def authenticate(self) -> bool:
        """Authenticate with Moen Flo API."""
        try:
            # Simple authentication payload
            auth_data = {
                "client_id": CLIENT_ID,
                "username": self.username,
                "password": self.password
            }

            headers = {
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded"
            }

            async with self.session.post(
                AUTH_URL, data=json.dumps(auth_data), headers=headers
            ) as response:
                if response.status != 200:
                    error_text = await response.text()
                    _LOGGER.error(f"Authentication failed: {error_text}")
                    raise MoenFloNABAuthError(f"Authentication failed: {error_text}")

                data = await response.json()
                
                if "token" not in data:
                    raise MoenFloNABAuthError("No token in response")

                result = data["token"]
                self._access_token = result.get("access_token")
                self._id_token = result.get("id_token")  # Store for MQTT

                # Set token expiry (typically 1 hour)
                expires_in = result.get("expires_in", 3600)
                self._token_expiry = datetime.now() + timedelta(seconds=expires_in - 300)
                
                _LOGGER.info("Successfully authenticated with Moen Flo API")
                return True

        except aiohttp.ClientError as err:
            _LOGGER.error(f"Network error during authentication: {err}")
            raise MoenFloNABApiError(f"Network error: {err}")

    async def _ensure_authenticated(self):
        """Ensure we have a valid access token."""
        if not self._access_token or not self._token_expiry:
            await self.authenticate()
        elif datetime.now() >= self._token_expiry:
            _LOGGER.info("Token expired, re-authenticating")
            await self.authenticate()

    async def _invoke_lambda(
        self, function_name: str, payload: Optional[Dict[str, Any]] = None,
        parse: bool = False, escape: bool = False
    ) -> Dict[str, Any]:
        """Invoke a Lambda function through the invoker API."""
        await self._ensure_authenticated()

        request_payload = {
            "parse": parse,
            "body": payload or {},
            "fn": function_name,
            "escape": escape
        }

        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        }

        try:
            async with self.session.post(
                INVOKER_URL, json=request_payload, headers=headers
            ) as response:
                if response.status == 401:
                    _LOGGER.warning("Received 401, re-authenticating")
                    await self.authenticate()
                    return await self._invoke_lambda(function_name, payload, parse=parse, escape=escape)

                if response.status != 200:
                    error_text = await response.text()
                    _LOGGER.error(
                        f"Lambda invocation failed: {function_name} - {error_text}"
                    )
                    raise MoenFloNABApiError(
                        f"Lambda invocation failed: {error_text}"
                    )

                data = await response.json()
                
                # Parse nested payload structure
                if data.get("StatusCode") == 200:
                    payload_val = data.get("Payload")
                    
                    # Handle double-encoded JSON
                    if isinstance(payload_val, str):
                        try:
                            payload_val = json.loads(payload_val)
                        except:
                            pass
                    
                    # Handle nested body structure
                    if isinstance(payload_val, dict) and "body" in payload_val:
                        inner_body = payload_val["body"]
                        if isinstance(inner_body, str):
                            try:
                                return json.loads(inner_body)
                            except:
                                return inner_body
                        return inner_body
                        
                    return payload_val
                
                return data

        except aiohttp.ClientError as err:
            _LOGGER.error(f"Network error invoking {function_name}: {err}")
            raise MoenFloNABApiError(f"Network error: {err}")

    async def _invoke_lambda_with_path_params(
        self, function_name: str, path_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Invoke a Lambda function with pathParameters format.

        This format is required for certain v1 API endpoints like acknowledge_alert.

        Args:
            function_name: Lambda function name
            path_params: Path parameters dictionary

        Returns:
            Response data
        """
        await self._ensure_authenticated()

        request_payload = {
            "parse": True,
            "escape": True,
            "fn": function_name,
            "body": {
                "pathParameters": path_params
            }
        }

        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        }

        try:
            async with self.session.post(
                INVOKER_URL, json=request_payload, headers=headers
            ) as response:
                if response.status == 401:
                    _LOGGER.warning("Received 401, re-authenticating")
                    await self.authenticate()
                    return await self._invoke_lambda_with_path_params(function_name, path_params)

                # Handle 204 No Content (success)
                if response.status == 204:
                    return {"success": True, "message": "204 No Content"}

                if response.status != 200:
                    error_text = await response.text()
                    _LOGGER.error(
                        f"Lambda invocation failed: {function_name} - {error_text}"
                    )
                    raise MoenFloNABApiError(
                        f"Lambda invocation failed: {error_text}"
                    )

                # Handle empty response body
                response_text = await response.text()
                if not response_text:
                    return {"success": True, "message": f"Empty response with status {response.status}"}

                data = await response.json()

                # Parse nested payload structure
                if data.get("StatusCode") == 200:
                    payload_val = data.get("Payload")

                    # Handle double-encoded JSON
                    if isinstance(payload_val, str):
                        try:
                            payload_val = json.loads(payload_val)
                        except:
                            pass

                    # Handle nested body structure
                    if isinstance(payload_val, dict) and "body" in payload_val:
                        inner_body = payload_val["body"]
                        if isinstance(inner_body, str):
                            try:
                                return json.loads(inner_body)
                            except:
                                return inner_body
                        return inner_body

                    return payload_val

                return data

        except aiohttp.ClientError as err:
            _LOGGER.error(f"Network error invoking {function_name}: {err}")
            raise MoenFloNABApiError(f"Network error: {err}")

    async def get_locations(self) -> List[Dict[str, Any]]:
        """Get list of all locations/houses for the account.

        Returns list of locations with:
        - locationId: Unique location identifier
        - nickname: User-defined name for the location
        - federatedIdentity: User's cognito identity
        """
        payload = {}
        response = await self._invoke_lambda(
            "smartwater-app-location-api-prod-list", payload
        )

        # Response is a direct list
        if isinstance(response, list):
            return response

        return []

    async def get_devices(self, location_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get list of devices with both UUID and numeric ID.

        Args:
            location_id: Optional location ID to filter devices

        Returns:
            List of devices. Each device includes:
            - duid: Device UUID
            - clientId: Numeric client ID
            - nickname: User-defined device name
            - locationId: Location the device belongs to
            - roomId: Room the device is in
            - deviceType: Device type (NAB for sump pump monitors)
        """
        payload = {"locale": "en_US"}
        response = await self._invoke_lambda(
            "smartwater-app-device-api-prod-list", payload
        )

        # Response can be direct list or nested in body
        devices = []
        if isinstance(response, list):
            devices = response
        elif isinstance(response, dict):
            if "data" in response:
                devices = response["data"]
            elif "body" in response:
                body = response["body"]
                if isinstance(body, str):
                    body = json.loads(body)
                if isinstance(body, list):
                    devices = body
                elif isinstance(body, dict) and "data" in body:
                    devices = body["data"]

        # Filter by location if specified
        if location_id and devices:
            devices = [d for d in devices if d.get("locationId") == location_id]

        return devices

    async def get_device_data(self, device_duid: str) -> Dict[str, Any]:
        """Get detailed device data using UUID."""
        devices = await self.get_devices()
        for device in devices:
            if device.get("duid") == device_duid:
                # Store cognito ID for later use
                self._cognito_identity_id = device.get("federatedIdentity")
                return device
        return {}

    async def get_device_environment(self, client_id: int) -> Dict[str, Any]:
        """Get temperature and humidity data using numeric client_id.
        
        CRITICAL: Must use numeric clientId, NOT UUID!
        Returns: {"tempData": {...}, "humidData": {...}}
        """
        payload = {
            "cognitoIdentityId": self._cognito_identity_id,
            "pathParameters": {
                "duid": str(client_id),  # Despite name, this takes numeric ID
                "deviceType": "NAB"
            }
        }
        
        response = await self._invoke_lambda(
            "fbgpg_usage_v1_get_device_environment_latest_prod", payload
        )
        
        return response if isinstance(response, dict) else {}

    async def get_pump_health(self, client_id: int) -> Dict[str, Any]:
        """Get pump health/capacity data using numeric client_id.
        
        CRITICAL: Must use numeric clientId, NOT UUID!
        Returns: {"pumpCapacitySufficient": bool, "pumpIndicator": string, "TopTen": [...]}
        """
        payload = {
            "cognitoIdentityId": self._cognito_identity_id,
            "duid": client_id
        }
        
        response = await self._invoke_lambda(
            "fbgpg_usage_v1_get_my_usage_device_history_top10_prod", payload
        )
        
        return response if isinstance(response, dict) else {}

    async def get_last_usage(self, client_id: int) -> Dict[str, Any]:
        """Get the most recent pump cycle summary using numeric client_id.

        Returns a lightweight summary of the last session with estimated next run:
        - lastOutgoTime: ISO timestamp of the most recent pump cycle
        - backupUsed: Whether backup pump ran during the last cycle
        - estimatedNextRun: ISO timestamp of estimated next pump cycle
        - estimatedTimeUntilNextRunMS: Milliseconds until estimated next cycle
        - lastIncomeVolume / lastOutgoVolume: Raw cumulative volume counters
        """
        payload = {
            "cognitoIdentityId": self._cognito_identity_id,
            "duid": client_id,
            "locale": "en_US",
        }
        response = await self._invoke_lambda(
            "fbgpg_usage_v1_get_last_usage_prod", payload
        )
        return response if isinstance(response, dict) else {}

    async def get_latest_firmware(self, client_id: int) -> Dict[str, Any]:
        """Check for available firmware update.

        Uses fbgpg_device_v1_device_get_latest_firmware_prod with the numeric
        clientId (not the UUID duid). Confirmed working via APK source analysis:
        NabLyhRepository.java passes clientId as the "duid" field.

        Returns:
            Dict with keys:
                - current: currently installed firmware version (e.g. "v1.0.8w")
                - latest: latest available firmware version
                - upgrade: True if an update is available
        """
        response = await self._invoke_lambda(
            "fbgpg_device_v1_device_get_latest_firmware_prod",
            {"duid": str(client_id)},
            parse=False,
            escape=False,
        )
        body = response.get("body", response) if isinstance(response, dict) else {}
        if isinstance(body, str):
            import json
            try:
                body = json.loads(body)
            except Exception:
                body = {}
        return body if isinstance(body, dict) else {}

    async def reset_pump_status(self, client_id: int, pump: str = "primary") -> bool:
        """Send a pump status reset command via the device shadow.

        This is equivalent to pressing "Reset Primary/Backup Pump Status" in the
        Moen app under View Device -> Primary/Backup Pump. It clears Pathway 2
        alerts (e.g. "Main Pump Not Stopping") that cannot be dismissed via the
        normal acknowledge API.

        Args:
            client_id: Numeric device client ID.
            pump: "primary" or "backup".

        Returns:
            True if the command was accepted, False otherwise.
        """
        crock_command = "rst_primary" if pump == "primary" else "rst_backup"
        response = await self._invoke_lambda(
            "smartwater-app-shadow-api-prod-update",
            {"clientId": str(client_id), "payload": {"crockCommand": crock_command}},
            parse=True,
            escape=True,
        )
        # The Lambda returns {"status": true} on success (parsed as {"status": True})
        if isinstance(response, dict):
            return bool(response.get("status"))
        return bool(response)

    async def enable_droplet_updates(self, client_id: int) -> None:
        """Send crockCommand: drop_on to the device via shadow update (REST).

        Mirrors OverviewFragment.enableDropletUpdates() — the app sends this on
        every onResume(). It tells the device to start reporting droplet state
        transitions (primaryState: active → idle) so the backend can process them
        into completed pump cycle sessions. Always pair with disable_droplet_updates()
        after fetching cycle history to avoid unnecessary streaming.
        """
        await self._invoke_lambda(
            "smartwater-app-shadow-api-prod-update",
            {"clientId": str(client_id), "payload": {"crockCommand": "drop_on"}},
            parse=True,
            escape=True,
        )

    async def disable_droplet_updates(self, client_id: int) -> None:
        """Send crockCommand: updates_off to the device via shadow update (REST).

        Mirrors the app closing/pausing the overview. Stops all streaming updates
        from the device to conserve battery (important during power outages when
        the device may be running on backup battery).
        """
        await self._invoke_lambda(
            "smartwater-app-shadow-api-prod-update",
            {"clientId": str(client_id), "payload": {"crockCommand": "updates_off"}},
            parse=True,
            escape=True,
        )

    async def get_pump_cycles(
        self, client_id: int, limit: int = 10
    ) -> List[Dict[str, Any]]:
        """Get detailed pump cycle history using numeric client_id.
        
        CRITICAL DISCOVERY: Must use type="session" to get cycle data!
        
        Returns list of cycles with:
        - date: Timestamp of cycle
        - fillVolume: Water in rate (gpm)
        - fillTimeMS: Fill duration (milliseconds)
        - emptyVolume: Water pumped out (gallons)
        - emptyTimeMS: Pump run time (milliseconds)
        - backupRan: Whether backup pump engaged (boolean)
        """
        payload = {
            "cognitoIdentityId": self._cognito_identity_id,
            "duid": client_id,
            "type": "session",  # CRITICAL: Must be "session" for cycle data!
            "limit": limit,
            "locale": "en_US"
        }
        
        # parse=True, escape=True matches the Android app (SessionDataFragment)
        # and appears to be required to trigger backend session processing.
        response = await self._invoke_lambda(
            "fbgpg_usage_v1_get_my_usage_device_history_prod", payload,
            parse=True, escape=True
        )

        # Extract usage array from response
        if isinstance(response, dict) and "usage" in response:
            cycles = response["usage"]
        elif isinstance(response, list):
            cycles = response
        else:
            return []

        # Sort newest-first so cycles[0] is always the most recent
        try:
            cycles.sort(key=lambda c: c.get("date", ""), reverse=True)
        except Exception:
            pass

        return cycles

    async def get_device_logs(
        self, device_duid: str, limit: int = 100
    ) -> List[Dict[str, Any]]:
        """Get device event logs using UUID.

        CRITICAL: Uses UUID duid, NOT numeric clientId!
        Returns event log entries with id, title, time, severity, text.
        """
        payload = {
            "cognitoIdentityId": self._cognito_identity_id,
            "duid": device_duid,  # UUID for logs
            "limit": limit,
            "locale": "en_US"
        }

        response = await self._invoke_lambda(
            "fbgpg_logs_v1_get_device_logs_user_prod", payload
        )

        # Extract events array
        if isinstance(response, dict) and "events" in response:
            return response["events"]

        return []

    async def get_notification_metadata(self, device_duid: str) -> Dict[str, Dict[str, str]]:
        """Build notification ID to description mapping from event logs.

        This extracts notification metadata (ID, title, severity) from device
        event logs. Since the API doesn't provide a dedicated notification
        metadata endpoint, we mine the event logs to build the mapping.

        Args:
            device_duid: Device UUID

        Returns:
            Dictionary mapping notification ID to metadata:
            {
                "218": {"title": "Backup Test Scheduled", "severity": "info"},
                "224": {"title": "High Water Level", "severity": "warning"},
                ...
            }
        """
        # Get a large sample of events to capture all notification types
        events = await self.get_device_logs(device_duid, limit=200)

        notification_map = {}

        for event in events:
            event_id = str(event.get("id", ""))
            title = event.get("title", "")
            severity = event.get("severity", "")

            if event_id and title and event_id not in notification_map:
                notification_map[event_id] = {
                    "title": title,
                    "severity": severity,
                    "text": event.get("text", ""),
                }

        _LOGGER.debug(
            f"Built notification metadata map with {len(notification_map)} types from event logs"
        )

        return notification_map

    async def update_shadow(self, client_id: int, command: str = "sens_on") -> bool:
        """Trigger device to update its shadow with fresh sensor readings.

        CRITICAL: Must use numeric clientId, NOT UUID!

        This sends a command to the device through the Moen REST shadow
        update handler, which writes it to the shadow's desired state. The
        device reacts to it exactly as it does to an MQTT publish on
        $aws/things/{clientId}/shadow/update. Common commands:
        - "sens_on": Turn sensors on and take fresh readings (default)
        - "updates_off": Turn updates off

        Args:
            client_id: Numeric client ID
            command: Shadow command to send (default: "sens_on")

        Returns:
            True if command was sent successfully
        """
        # The update handler writes `payload` to the shadow's desired state,
        # so the command must be nested under "payload" (same shape as
        # reset_pump_status and enable_droplet_updates). A flat body produces
        # an empty desired state and the device never sees the command.
        payload = {
            "clientId": str(client_id),
            "payload": {"crockCommand": command},
        }

        try:
            response = await self._invoke_lambda(
                "smartwater-app-shadow-api-prod-update", payload,
                parse=True, escape=True,
            )
        except Exception as err:
            _LOGGER.error(f"Failed to update shadow: {err}")
            return False

        # The handler returns {"status": true} once the command is written.
        if isinstance(response, dict) and response.get("status"):
            return True
        _LOGGER.warning(
            "Shadow update %s for device %s was not accepted: %s",
            command, client_id, response,
        )
        return False

    async def get_shadow(self, client_id: int) -> Dict[str, Any]:
        """Get device shadow (live telemetry) using numeric client_id.

        CRITICAL: Must use numeric clientId, NOT UUID!

        This returns the AWS IoT Device Shadow with live telemetry data.
        The shadow contains real-time sensor readings including:
        - crockTofDistance: Water level
        - droplet: Flood risk analysis
        - connected: Connection status
        - wifiRssi: WiFi signal strength
        - batteryPercentage: Battery level
        - powerSource: AC/battery status
        - alerts: Active device alerts

        Returns: Device shadow with state.reported containing live data
        """
        payload = {
            "clientId": client_id
        }

        response = await self._invoke_lambda(
            "smartwater-app-shadow-api-prod-get", payload
        )

        return response if isinstance(response, dict) else {}

    async def get_active_alerts(self) -> list[Dict[str, Any]]:
        """Get all active (unacknowledged) alerts using the v2 API.

        This endpoint returns ALL unacknowledged alerts (both active and inactive states).
        This matches the mobile app's notification list behavior.

        After acknowledging an alert, it will disappear from this endpoint if the alert
        has `dismiss: true`. Alerts with `dismiss: false` cannot be dismissed and require
        device action or auto-clear.

        Returns:
            List of active alert objects with fields:
            - id: Alert ID (e.g., "218", "266")
            - title: Alert description
            - state: Alert state (e.g., "active_unlack_unrack_unsuppressed" or "inactive_unlack_unrack_unsuppressed")
            - dismiss: Boolean indicating if alert can be dismissed
            - silence: Boolean indicating if alert can be silenced
            - severity: "critical", "warning", or "info"
            - time: Timestamp when alert was triggered
            - duid: Device client ID
        """
        response = await self._invoke_lambda(
            "fbgpg_alerts_v2_get_alerts_active_by_user_prod", {}
        )

        # Response format: {"alerts": [...]}
        if isinstance(response, dict) and "alerts" in response:
            return response["alerts"]

        # Fallback: if it's already a list
        if isinstance(response, list):
            return response

        return []

    async def get_current_alerts(self) -> list[Dict[str, Any]]:
        """Get current dismissible alerts using the v2 API.

        This endpoint returns only DISMISSIBLE INACTIVE alerts.
        This is a subset of active alerts - specifically alerts that:
        1. Have `dismiss: true`
        2. Are in `inactive` state

        The mobile app uses get_active_alerts() instead. This method is kept
        for compatibility but get_active_alerts() should be used instead.

        Returns:
            List of current alert objects (dismissible inactive alerts only)
        """
        response = await self._invoke_lambda(
            "fbgpg_alerts_v2_get_alerts_current_by_user_prod", {}
        )

        # Response format: {"alerts": [...]}
        if isinstance(response, dict) and "alerts" in response:
            return response["alerts"]

        # Fallback: if it's already a list
        if isinstance(response, list):
            return response

        return []

    async def acknowledge_alert(self, client_id: int, alert_id: str) -> bool:
        """Acknowledge/dismiss a specific alert.

        Uses the v1 acknowledge endpoint with pathParameters format.
        This is the correct method that actually removes dismissible alerts
        from the active alerts list.

        Args:
            client_id: Numeric device client ID
            alert_id: Alert ID to acknowledge (e.g., "218", "266")

        Returns:
            True if acknowledgement was successful, False otherwise
        """
        try:
            # Use v1 acknowledge endpoint with pathParameters format
            response = await self._invoke_lambda_with_path_params(
                "fbgpg_alerts_v1_acknowledge_alert_prod",
                {
                    "duid": str(client_id),
                    "alertEventId": alert_id
                }
            )
            _LOGGER.debug(f"Acknowledged alert {alert_id}: {response}")
            return True
        except Exception as err:
            _LOGGER.error(f"Failed to acknowledge alert {alert_id}: {err}")
            return False

    async def dismiss_all_alerts(self, client_id: int) -> Dict[str, bool]:
        """Dismiss all unacknowledged alerts for a device.

        This uses the v2 ACTIVE endpoint which returns all unacknowledged alerts
        (matching the mobile app's notification list behavior). Only alerts with
        `dismiss: true` can be dismissed. Alerts with `dismiss: false` require
        device action or will auto-clear.

        Args:
            client_id: Numeric device client ID

        Returns:
            Dictionary mapping alert IDs to success status
        """
        # Get all active (unacknowledged) alerts from v2 API
        active_alerts = await self.get_active_alerts()

        if not active_alerts:
            _LOGGER.info(f"No active alerts to dismiss for device {client_id}")
            return {}

        # Filter alerts for this device (active_alerts includes all devices)
        device_alerts = [
            alert for alert in active_alerts
            if str(alert.get("duid")) == str(client_id) or str(alert.get("clientId")) == str(client_id)
        ]

        if not device_alerts:
            _LOGGER.info(f"No active alerts for device {client_id}")
            return {}

        # Attempt to acknowledge each dismissible alert
        results = {}
        for alert in device_alerts:
            alert_id = alert.get("id")
            can_dismiss = alert.get("dismiss", False)

            if can_dismiss:
                success = await self.acknowledge_alert(client_id, alert_id)
                results[alert_id] = success
                _LOGGER.info(
                    f"Alert {alert_id} (\"{alert.get('title', 'Unknown')}\") dismiss: {'success' if success else 'failed'}"
                )
            else:
                _LOGGER.info(
                    f"Alert {alert_id} (\"{alert.get('title', 'Unknown')}\") cannot be dismissed (dismiss=false)"
                )
                results[alert_id] = False

        return results

    def create_mqtt_client(self, client_id: int) -> Optional['MoenFloNABMqttClient']:
        """Create an MQTT client for real-time device data.

        Args:
            client_id: Numeric device client ID

        Returns:
            MoenFloNABMqttClient instance or None if ID token not available
        """
        if not self._id_token:
            _LOGGER.error("No ID token available, authenticate first")
            return None

        if not MQTT_AVAILABLE:
            _LOGGER.warning("MQTT libraries not available")
            return None

        return MoenFloNABMqttClient(client_id, self._id_token)


def _merge_reported(base: Dict[str, Any], update: Dict[str, Any]) -> Dict[str, Any]:
    """Apply a partial shadow update to a reported state, AWS IoT style.

    Nested objects merge field by field and a null value deletes the field.
    Returns a new dict so readers on other threads never see a half-merged one.
    """
    merged = dict(base)
    for key, value in update.items():
        if value is None:
            merged.pop(key, None)
        elif isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_reported(merged[key], value)
        else:
            merged[key] = value
    return merged


class MoenFloNABMqttClient:
    """MQTT client for real-time Moen Flo NAB device data.

    This client maintains a persistent MQTT connection to AWS IoT Core
    and provides real-time sensor data updates. It uses adaptive polling:
    - Normal: Update every 5 minutes
    - Alert: Update every 30-60 seconds
    - Critical: Continuous streaming (~90 readings/minute)
    """

    def __init__(self, client_id: int, id_token: str):
        """Initialize MQTT client.

        Args:
            client_id: Numeric device client ID
            id_token: Cognito ID token from authentication
        """
        self.client_id = client_id
        self.id_token = id_token
        self.mqtt_connection = None
        self.event_loop_group = None
        self.host_resolver = None
        self.client_bootstrap = None
        self._shadow_callbacks: List[Callable[[Dict[str, Any]], None]] = []
        self._connected = False
        self._last_shadow_data: Optional[Dict[str, Any]] = None
        self._last_reading_time: Optional[datetime] = None
        self._credentials_expiry: Optional[datetime] = None

    def _get_aws_credentials(self) -> Dict[str, str]:
        """Get temporary AWS credentials from Cognito using ID token."""
        if not MQTT_AVAILABLE:
            raise MoenFloNABApiError("MQTT libraries not available")

        cognito_identity = boto3.client('cognito-identity', region_name=IOT_REGION)
        provider_name = f"cognito-idp.{IOT_REGION}.amazonaws.com/{USER_POOL_ID}"

        # Exchange ID token for Cognito identity
        identity_response = cognito_identity.get_id(
            IdentityPoolId=IDENTITY_POOL_ID,
            Logins={provider_name: self.id_token}
        )

        # Get temporary AWS credentials
        credentials_response = cognito_identity.get_credentials_for_identity(
            IdentityId=identity_response['IdentityId'],
            Logins={provider_name: self.id_token}
        )

        credentials = credentials_response['Credentials']

        # Track credential expiration (AWS credentials typically valid for 1 hour)
        # Set expiry to 5 minutes before actual expiration to ensure smooth refresh
        expiration = credentials.get('Expiration')
        if expiration:
            # AWS returns timezone-aware datetime, convert to naive local time
            if expiration.tzinfo is not None:
                expiration = expiration.replace(tzinfo=None)
            self._credentials_expiry = expiration - timedelta(minutes=5)
            _LOGGER.debug(f"AWS credentials expire at {expiration}, will refresh at {self._credentials_expiry}")
        else:
            # Fallback if no expiration provided (default 1 hour minus 5 min buffer)
            self._credentials_expiry = datetime.now() + timedelta(minutes=55)
            _LOGGER.debug(f"No expiration in credentials, using default refresh at {self._credentials_expiry}")

        return {
            'access_key': credentials['AccessKeyId'],
            'secret_key': credentials['SecretKey'],
            'session_token': credentials['SessionToken']
        }

    def _setup_mqtt_connection(self, aws_creds: Dict[str, str]):
        """Set up MQTT connection (blocking operation)."""
        # Set up AWS IoT connection
        self.event_loop_group = io.EventLoopGroup(1)
        self.host_resolver = io.DefaultHostResolver(self.event_loop_group)
        self.client_bootstrap = io.ClientBootstrap(
            self.event_loop_group, self.host_resolver
        )

        # Create MQTT connection
        self.mqtt_connection = mqtt_connection_builder.websockets_with_default_aws_signing(
            endpoint=IOT_ENDPOINT,
            client_bootstrap=self.client_bootstrap,
            region=IOT_REGION,
            credentials_provider=auth.AwsCredentialsProvider.new_static(
                access_key_id=aws_creds['access_key'],
                secret_access_key=aws_creds['secret_key'],
                session_token=aws_creds['session_token']
            ),
            client_id=f"moen-ha-{uuid.uuid4()}",
            clean_session=True,
            keep_alive_secs=30,
            on_connection_interrupted=self._on_connection_interrupted,
            on_connection_resumed=self._on_connection_resumed,
        )

    def _on_connection_interrupted(self, connection, error, **kwargs):
        """Mark the client disconnected while the CRT client reconnects on its own."""
        _LOGGER.warning(f"MQTT connection interrupted for device {self.client_id}: {error}")
        self._connected = False

    def _on_connection_resumed(self, connection, return_code, session_present, **kwargs):
        """Restore subscriptions after the CRT client reconnects.

        With clean_session=True, AWS IoT forgets subscriptions when the
        connection drops, so the reconnected session (session_present=False)
        would never receive shadow responses unless we resubscribe.
        """
        if session_present:
            _LOGGER.info(f"MQTT connection resumed for device {self.client_id}")
            self._connected = True
            return

        resubscribe_future, _ = connection.resubscribe_existing_topics()

        def _on_resubscribed(future):
            try:
                future.result()
            except Exception as err:
                # Leave _connected False so the coordinator rebuilds the connection.
                _LOGGER.warning(f"MQTT resubscribe failed for device {self.client_id}: {err}")
                return
            _LOGGER.info(f"MQTT connection resumed and resubscribed for device {self.client_id}")
            self._connected = True

        resubscribe_future.add_done_callback(_on_resubscribed)

    async def connect(self) -> bool:
        """Establish MQTT connection to AWS IoT Core.

        Returns:
            True if connection successful
        """
        if not MQTT_AVAILABLE:
            _LOGGER.warning("MQTT not available, cannot connect")
            return False

        try:
            _LOGGER.info(f"Connecting to AWS IoT MQTT for device {self.client_id}")

            # Get AWS credentials in executor to avoid blocking
            loop = asyncio.get_event_loop()
            aws_creds = await loop.run_in_executor(None, self._get_aws_credentials)

            # Set up MQTT connection in executor to avoid blocking
            await loop.run_in_executor(None, self._setup_mqtt_connection, aws_creds)

            # Connect (run blocking operations in executor)
            connect_future = self.mqtt_connection.connect()
            await loop.run_in_executor(None, connect_future.result)

            # Subscribe to shadow topics
            get_accepted_topic = f"$aws/things/{self.client_id}/shadow/get/accepted"
            update_accepted_topic = f"$aws/things/{self.client_id}/shadow/update/accepted"

            subscribe_future, _ = self.mqtt_connection.subscribe(
                topic=get_accepted_topic,
                qos=mqtt.QoS.AT_LEAST_ONCE,
                callback=self._on_shadow_message
            )
            await loop.run_in_executor(None, subscribe_future.result)

            subscribe_future2, _ = self.mqtt_connection.subscribe(
                topic=update_accepted_topic,
                qos=mqtt.QoS.AT_LEAST_ONCE,
                callback=self._on_shadow_message
            )
            await loop.run_in_executor(None, subscribe_future2.result)

            self._connected = True
            _LOGGER.info(f"Successfully connected to AWS IoT MQTT for device {self.client_id}")
            return True

        except Exception as err:
            _LOGGER.error(f"Failed to connect to MQTT: {err}")
            self._connected = False
            return False

    def _on_shadow_message(self, topic, payload, dup, qos, retain, **kwargs):
        """Handle incoming MQTT shadow messages."""
        try:
            data = json.loads(payload)
            reported = data.get("state", {}).get("reported")
            if not reported:
                # shadow/update/accepted also echoes desired-only updates such as
                # the sens_on / updates_off commands. They carry no telemetry.
                return

            if topic.endswith("/get/accepted") or self._last_shadow_data is None:
                # get/accepted carries the complete reported state.
                merged = reported
            else:
                # update/accepted carries only the fields that changed (while
                # streaming, just crockTofDistance), so merge it into the last
                # full reading instead of replacing it.
                merged = _merge_reported(self._last_shadow_data, reported)
            self._last_shadow_data = merged

            # AWS IoT records when each reported field was last written
            # (metadata.reported.<field>.timestamp, Unix seconds). The water
            # distance is rewritten on every reading, so its timestamp is the
            # time of the device's last reading.
            reading_meta = (
                data.get("metadata", {}).get("reported", {}).get("crockTofDistance")
            )
            if isinstance(reading_meta, dict) and reading_meta.get("timestamp"):
                reading_time = datetime.fromtimestamp(reading_meta["timestamp"], timezone.utc)
                if self._last_reading_time is None or reading_time > self._last_reading_time:
                    self._last_reading_time = reading_time

            # Call all registered callbacks
            for callback in self._shadow_callbacks:
                try:
                    callback(merged)
                except Exception as err:
                    _LOGGER.error(f"Error in shadow callback: {err}")

        except Exception as err:
            _LOGGER.error(f"Error parsing shadow message: {err}")

    def register_callback(self, callback: Callable[[Dict[str, Any]], None]):
        """Register a callback to be called when shadow data is received.

        Args:
            callback: Function to call with shadow data dict
        """
        if callback not in self._shadow_callbacks:
            self._shadow_callbacks.append(callback)

    def unregister_callback(self, callback: Callable[[Dict[str, Any]], None]):
        """Unregister a shadow data callback."""
        if callback in self._shadow_callbacks:
            self._shadow_callbacks.remove(callback)

    async def trigger_sensor_update(self, command: str = "sens_on") -> bool:
        """Trigger device to take fresh sensor readings via MQTT.

        Sends a shadow update command to tell the device to take measurements.
        The device will then push updated readings via the subscribed topics.

        Args:
            command: Shadow command (default: "sens_on")

        Returns:
            True if command sent successfully
        """
        if not self._connected or not self.mqtt_connection:
            _LOGGER.warning("MQTT not connected, cannot trigger sensor update")
            return False

        try:
            update_topic = f"$aws/things/{self.client_id}/shadow/update"
            payload = {
                "state": {
                    "desired": {
                        "crockCommand": command
                    }
                }
            }

            publish_future, _ = self.mqtt_connection.publish(
                topic=update_topic,
                payload=json.dumps(payload),
                qos=mqtt.QoS.AT_LEAST_ONCE
            )
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, publish_future.result)

            _LOGGER.debug(f"Triggered sensor update with command: {command}")
            return True

        except Exception as err:
            _LOGGER.error(f"Failed to trigger sensor update: {err}")
            return False

    async def request_shadow(self) -> bool:
        """Request current shadow state via MQTT.

        Returns:
            True if request sent successfully
        """
        if not self._connected or not self.mqtt_connection:
            return False

        try:
            get_topic = f"$aws/things/{self.client_id}/shadow/get"
            publish_future, _ = self.mqtt_connection.publish(
                topic=get_topic,
                payload="",
                qos=mqtt.QoS.AT_LEAST_ONCE
            )
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, publish_future.result)
            return True

        except Exception as err:
            _LOGGER.error(f"Failed to request shadow: {err}")
            # A failed publish means the connection is unusable; reconnect next poll.
            self._connected = False
            return False

    @property
    def last_shadow_data(self) -> Optional[Dict[str, Any]]:
        """Get the last received shadow data."""
        return self._last_shadow_data

    @property
    def last_reading_time(self) -> Optional[datetime]:
        """Return when the device last reported a water distance (UTC)."""
        return self._last_reading_time

    @property
    def is_connected(self) -> bool:
        """Check if MQTT connection is active."""
        return self._connected

    async def disconnect(self):
        """Disconnect from MQTT.

        Runs whenever a connection object exists, not only while _connected is
        True: an interrupted connection keeps auto-reconnecting in the
        background until it is explicitly disconnected.
        """
        if self.mqtt_connection:
            try:
                disconnect_future = self.mqtt_connection.disconnect()
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(None, disconnect_future.result)
                _LOGGER.info(f"Disconnected from MQTT for device {self.client_id}")
            except Exception as err:
                # Already closed (e.g. AWS_ERROR_MQTT_NOT_CONNECTED) is fine here.
                _LOGGER.debug(f"MQTT disconnect for device {self.client_id}: {err}")
            finally:
                self.mqtt_connection = None
                self._connected = False

    def needs_reconnect(self) -> bool:
        """Check if MQTT connection needs to be refreshed due to credential expiration.

        Returns:
            True if credentials are expired or about to expire
        """
        if not self._connected:
            return True

        if not self._credentials_expiry:
            # No expiry tracked, assume we need to reconnect after 50 minutes
            return True

        # Check if credentials have expired or will expire soon
        now = datetime.now()
        needs_refresh = now >= self._credentials_expiry
        if needs_refresh:
            _LOGGER.info(f"AWS credentials expired for device {self.client_id}, reconnection needed")
        return needs_refresh

    async def reconnect_with_new_token(self, new_id_token: str) -> bool:
        """Reconnect MQTT with a new ID token.

        Args:
            new_id_token: Fresh Cognito ID token

        Returns:
            True if reconnection successful
        """
        _LOGGER.info(f"Reconnecting MQTT for device {self.client_id} with fresh credentials")

        # Disconnect existing connection
        await self.disconnect()

        # Update ID token
        self.id_token = new_id_token

        # Reconnect with fresh credentials
        return await self.connect()
