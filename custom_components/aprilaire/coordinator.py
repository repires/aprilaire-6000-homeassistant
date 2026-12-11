"""The Aprilaire coordinator (Enhanced for 6000-Series / Model 6003)."""

from __future__ import annotations

import asyncio
import logging
import time
import weakref
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import BaseDataUpdateCoordinatorProtocol
from pyaprilaire.client import AprilaireClient, AprilaireResponseError
from pyaprilaire.const import MODELS as UPSTREAM_MODELS
from pyaprilaire.const import Attribute, FunctionalDomain

from .const import DOMAIN

if TYPE_CHECKING:
    from .zones import AprilaireZoneRouter

RECONNECT_INTERVAL = 60 * 60
RETRY_CONNECTION_INTERVAL = 10
# pyaprilaire drops and reopens the socket every RECONNECT_INTERVAL, waiting 10 s before
# reconnecting (a quick reopen can land on the thermostat's second slot, which answers as
# Zone 2). Entities stay available through such a planned reconnect for this long.
PLANNED_RECONNECT_GRACE = 60
# With both slots taken, the 6003 still accepts a connection but never answers it. A
# slot is often taken by a connection that has already closed: the thermostat frees it
# 10 s to about 100 s later. A connection that receives nothing for
# SILENT_CONNECTION_TIMEOUT is closed and reopened after SILENT_RECONNECT_WAIT, giving
# the thermostat time to free the slot. Healthy connections answer the 60 s sensor
# poll, so they never go this long without data.
SILENT_CONNECTION_TIMEOUT = 150
SILENT_RECONNECT_WAIT = 120
# Keys of pyaprilaire's own connection-state updates; any other key came from the thermostat.
CONNECTION_STATE_KEYS = frozenset({Attribute.CONNECTED, Attribute.STOPPED, Attribute.RECONNECTING})
WAIT_TIMEOUT = 30
SENSOR_POLL_INTERVAL = 60
HEAT_BLAST_CONFIRM_TIMEOUT = 5
OUTDOOR_TEMPERATURE_CONFIRM_TIMEOUT = 5
# The 6003 ignores a CONTROL write (mode, fan, setpoint) sent within about 10 s of a
# change made through the AprilAire cloud app: it neither applies nor NACKs it. A write
# is read back and resent while the read-back still shows the value from before it.
CONTROL_CONFIRM_TIMEOUT = 5
CONTROL_WRITE_ATTEMPTS = 4
CONTROL_RETRY_DELAY = 5
MODEL_6003 = 28
# The temperature byte carries 0..63 degrees plus a sign bit.
OUTDOOR_TEMPERATURE_MIN = -63.5
OUTDOOR_TEMPERATURE_MAX = 63.5

_LOGGER = logging.getLogger(__name__)


EXTENDED_MODELS = UPSTREAM_MODELS

AprilaireConfigEntry = ConfigEntry["AprilaireCoordinator"]

# When each client last connected or received thermostat data (time.monotonic()). Kept
# per client because a zone router can move a client to another zone's coordinator.
_LAST_ACTIVITY: weakref.WeakKeyDictionary[AprilaireClient, float] = weakref.WeakKeyDictionary()


def note_client_activity(client: AprilaireClient, data: dict[str, Any]) -> None:
    """Record a fresh connection or thermostat data on `client`."""
    if data.keys() - CONNECTION_STATE_KEYS or (
        data.get(Attribute.CONNECTED) and not data.get(Attribute.RECONNECTING)
    ):
        _LAST_ACTIVITY[client] = time.monotonic()


class AprilaireCoordinator(BaseDataUpdateCoordinatorProtocol):
    """Coordinator for interacting with the thermostat."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: AprilaireConfigEntry | None,
        host: str,
        port: int,
        zone: int = 1,
    ) -> None:
        """Initialize the coordinator for one zone (1 unless a second connection serves zone 2)."""

        self.hass = hass
        self.config_entry = config_entry
        self.zone = zone
        self.router: AprilaireZoneRouter | None = None
        self.secondary_zones: list[AprilaireCoordinator] = []
        entry_unique_id = config_entry.unique_id if config_entry else None
        self.main_unique_id = entry_unique_id
        self.unique_id = (
            entry_unique_id
            if zone == 1 or entry_unique_id is None
            else f"{entry_unique_id}_zone{zone}"
        )
        self.data: dict[str, Any] = {}
        self._sensor_poll_task: asyncio.Task[None] | None = None
        self._silent_reconnect_task: asyncio.Future[None] | None = None
        self._raw_data: dict[str, Any] = {}
        self._host = host
        self._port = port

        self._listeners: dict[CALLBACK_TYPE, tuple[CALLBACK_TYPE, object | None]] = {}
        self._planned_reconnect_since: float | None = None
        self._planned_reconnect_unsub: CALLBACK_TYPE | None = None

        client = AprilaireClient(
            host,
            port,
            self.async_set_updated_data,
            RECONNECT_INTERVAL,
            RETRY_CONNECTION_INTERVAL,
        )
        # A router may hand this client to another zone's coordinator, so the
        # callback names the client rather than this coordinator.
        client.data_received_callback = lambda data: self._client_data(client, data)
        self.client = client

    def _client_data(self, client: AprilaireClient, data: dict[str, Any]) -> None:
        """Pass a client's update on, through the zone router when there is one."""
        note_client_activity(client, data)
        if self.router is not None:
            self.router.on_data(client, data)
        else:
            self.async_set_updated_data(data)

    def _normalize_sensors(self, data: dict[str, Any]) -> dict[str, Any]:
        """On 6003 zoned systems, controlling sensor is status 4; fall back to built-in sensor."""
        normalized = dict(data)
        if getattr(self, "zone", 1) == 1 and data.get(Attribute.MODEL_NUMBER) != MODEL_6003:
            return normalized
        # Indoor humidity fallback
        hum_status = normalized.get(Attribute.INDOOR_HUMIDITY_CONTROLLING_SENSOR_STATUS)
        builtin_hum = normalized.get(Attribute.BUILT_IN_HUMIDITY_SENSOR_VALUE)
        if (
            hum_status != 0
            and normalized.get(Attribute.BUILT_IN_HUMIDITY_SENSOR_STATUS) == 0
            and builtin_hum is not None
        ):
            normalized[Attribute.INDOOR_HUMIDITY_CONTROLLING_SENSOR_STATUS] = 0
            normalized[Attribute.INDOOR_HUMIDITY_CONTROLLING_SENSOR_VALUE] = builtin_hum

        # Indoor temperature fallback
        temp_status = normalized.get(Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_STATUS)
        builtin_temp = normalized.get(Attribute.BUILT_IN_TEMPERATURE_SENSOR_VALUE)
        if (
            temp_status != 0
            and normalized.get(Attribute.BUILT_IN_TEMPERATURE_SENSOR_STATUS) == 0
            and builtin_temp is not None
        ):
            normalized[Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_STATUS] = 0
            normalized[Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_VALUE] = builtin_temp

        return normalized

    @callback
    @override
    def async_add_listener(
        self, update_callback: CALLBACK_TYPE, context: Any = None
    ) -> Callable[[], None]:
        """Listen for data updates."""

        @callback
        def remove_listener() -> None:
            """Remove update listener."""
            self._listeners.pop(remove_listener, None)

        self._listeners[remove_listener] = (update_callback, context)

        return remove_listener

    @callback
    def async_update_listeners(self) -> None:
        """Update all registered listeners."""
        for update_callback, _ in list(self._listeners.values()):
            update_callback()

    def async_set_updated_data(self, data: Any) -> None:
        """Manually update data, notify listeners and update device registry."""

        old_device_info = self.create_device_info(self.data)

        self._raw_data.update(data)
        self.data = self._normalize_sensors(self._raw_data)
        self._track_planned_reconnect()

        self.async_update_listeners()

        # Pass merged self.data so MAC_ADDRESS is always present when checking changes
        new_device_info = self.create_device_info(self.data)

        if (
            self.config_entry is not None
            and new_device_info is not None
            and old_device_info != new_device_info
        ):
            dr.async_get(self.hass).async_get_or_create(
                config_entry_id=self.config_entry.entry_id, **new_device_info.as_dict()
            )

    def _track_planned_reconnect(self) -> None:
        """Note when a planned (periodic) reconnect starts and ends."""
        client = getattr(self, "client", None)
        planned = (
            bool(getattr(client, "auto_reconnecting", False))
            and not self.data.get(Attribute.CONNECTED)
            and not self.data.get(Attribute.STOPPED, False)
        )
        if not planned:
            self._planned_reconnect_since = None
            unsub = getattr(self, "_planned_reconnect_unsub", None)
            if unsub:
                unsub()
            self._planned_reconnect_unsub = None
            return
        if getattr(self, "_planned_reconnect_since", None) is None:
            self._planned_reconnect_since = time.monotonic()
            self._planned_reconnect_unsub = async_call_later(
                self.hass, PLANNED_RECONNECT_GRACE, self._planned_reconnect_expired
            )

    @callback
    def _planned_reconnect_expired(self, _now: Any) -> None:
        """Grace is over: let entities report unavailable if still not connected."""
        self._planned_reconnect_unsub = None
        self.async_update_listeners()

    @property
    def in_planned_reconnect(self) -> bool:
        """True during the first PLANNED_RECONNECT_GRACE seconds of a periodic reconnect."""
        since = getattr(self, "_planned_reconnect_since", None)
        return since is not None and time.monotonic() - since < PLANNED_RECONNECT_GRACE

    @property
    def _connected(self) -> bool:
        return self.client.connected and self.client.protocol is not None

    async def async_set_fan_mode(self, fan_mode_value: int) -> None:
        """Update furnace/AC blower fan mode and immediately refresh control + equipment status."""
        await self.async_write_control(
            lambda: self.client.update_fan_mode(fan_mode_value),
            {Attribute.FAN_MODE: fan_mode_value},
        )

    async def async_write_control(
        self, send: Callable[[], Awaitable[Any]], wanted: dict[str, float]
    ) -> None:
        """Send a CONTROL 1 write, read it back, and resend it while it is ignored.

        A write counts as ignored when every value it changes still reads back
        as it was before the write. A read-back with any other value (the
        thermostat clamped or adjusted the request) is accepted as the answer.
        Values already in place are not checked, and the write is sent once.
        """
        before = {key: (self.data or {}).get(key) for key in wanted}
        if None in before.values():
            try:
                current = await self.client.read_control_and_wait(CONTROL_CONFIRM_TIMEOUT)
                before = {key: current.get(key) for key in wanted}
            except AprilaireResponseError as err:
                _LOGGER.debug("Control read before the write failed: %s", err)
        changing = {
            key: value for key, value in wanted.items() if not _same_value(before[key], value)
        }
        for attempt in range(1, CONTROL_WRITE_ATTEMPTS + 1):
            await send()
            if not changing:
                await self.client.read_control()
                break
            try:
                result = await self.client.read_control_and_wait(CONTROL_CONFIRM_TIMEOUT)
            except AprilaireResponseError as err:
                _LOGGER.debug("Control read-back failed: %s", err)
                break
            if not all(_same_value(result.get(key), before[key]) for key in changing):
                break
            if attempt == CONTROL_WRITE_ATTEMPTS:
                _LOGGER.warning("The thermostat ignored %s %d times; giving up", changing, attempt)
                break
            _LOGGER.debug(
                "The thermostat ignored %s (attempt %d); resending in %s s",
                changing,
                attempt,
                CONTROL_RETRY_DELAY,
            )
            await asyncio.sleep(CONTROL_RETRY_DELAY)
        await self.client.read_thermostat_status()

    async def async_set_heat_blast(self, enabled: bool) -> None:
        """Turn Heat Blast (SCHEDULING 5) on or off and confirm it by reading it back.

        The thermostat does not answer the write itself; a rejected write is
        only visible as a NACK. The read-back is queued behind the write, so it
        reports the state after the write was handled.
        """
        if not self._connected:
            raise HomeAssistantError("The AprilAire thermostat is not connected")
        await self.client.set_heat_blast(enabled)
        try:
            result = await self.client.read_heat_blast_and_wait(HEAT_BLAST_CONFIRM_TIMEOUT)
        except AprilaireResponseError as err:
            _LOGGER.debug("Heat Blast read-back failed: %s", err)
            result = None
        await self.client.read_control()
        await self.client.read_thermostat_status()
        if result is None or result.get(Attribute.HEAT_BLAST) != int(enabled):
            raise HomeAssistantError(
                f"The thermostat did not turn Heat Blast {'on' if enabled else 'off'}"
            )

    async def async_set_outdoor_temperature(self, temperature: float) -> None:
        """Send an outdoor temperature for "Outdoor Temperature Sensor: Automation".

        The thermostat only accepts this write when the installer setting is
        Automation; otherwise it NACKs it (0x12). Spec 5.4 wants the value
        refreshed more often than every ten minutes, and closing the installer
        menu clears it; a stale value raises an outdoor temperature fault on the
        screen and in the AprilAire app. The value is rounded to the half
        degree the protocol carries.
        """
        if not self._connected:
            raise HomeAssistantError("The AprilAire thermostat is not connected")
        if not OUTDOOR_TEMPERATURE_MIN <= temperature <= OUTDOOR_TEMPERATURE_MAX:
            raise HomeAssistantError(
                f"Outdoor temperature {temperature} °C is outside "
                f"{OUTDOOR_TEMPERATURE_MIN}..{OUTDOOR_TEMPERATURE_MAX} °C"
            )
        try:
            await self.client.set_written_outdoor_temperature_value(round(temperature * 2) / 2)
            result = await self.client.read_written_outdoor_temperature_and_wait(
                OUTDOOR_TEMPERATURE_CONFIRM_TIMEOUT
            )
        except AprilaireResponseError as err:
            _LOGGER.debug("Outdoor temperature read-back failed: %s", err)
            result = None
        await self.client.read_sensors()
        if not result or result.get(Attribute.OUTDOOR_SENSOR_STATUS) != 0:
            raise HomeAssistantError(
                "The thermostat did not accept the outdoor temperature; "
                'check that the installer setting "Outdoor Temperature Sensor" is Automation'
            )

    async def _periodic_sensor_poll(self) -> None:
        """Poll the attributes the thermostat does not report through COS."""
        while True:
            await asyncio.sleep(SENSOR_POLL_INTERVAL)
            if self._reconnect_if_silent():
                continue
            try:
                await self._poll_once()
            except Exception:
                _LOGGER.debug("Periodic sensor poll skipped", exc_info=True)

    def _reconnect_if_silent(self) -> bool:
        """Reopen a connection the thermostat accepted but has stopped answering."""
        client = self.client
        if not self._connected or client.reconnecting or client.stopped:
            return False
        last = _LAST_ACTIVITY.get(client)
        if last is None:
            # No update yet from this client: start counting now.
            _LAST_ACTIVITY[client] = time.monotonic()
            return False
        silent_for = time.monotonic() - last
        if silent_for < SILENT_CONNECTION_TIMEOUT:
            return False
        _LOGGER.warning(
            "AprilAire zone %s connection got no data for %.0f s (the thermostat may still "
            "hold an old connection's slot); reconnecting in %d s",
            self.zone,
            silent_for,
            SILENT_RECONNECT_WAIT,
        )
        _LAST_ACTIVITY[client] = time.monotonic()
        # pyaprilaire has no public call to reopen a connection after a wait.
        self._silent_reconnect_task = asyncio.ensure_future(
            client._reconnect(SILENT_RECONNECT_WAIT)
        )
        return True

    async def _poll_once(self) -> None:
        """Read the full sensor array (LAT/ODT), Heat Blast and status, and catch up
        on initialization reads that timed out (including CONTROL 1 and the name).

        Right after an HA restart the 6003 can leave initialization reads
        unanswered. Zone count (SETUP 10) and Heat Blast (SCHEDULING 5) are not
        sent by COS, and pyaprilaire's connect reads do not include them, so
        without a retry their entities would never be created.
        """
        if not self._connected:
            return
        data = self.data
        # Catch-up checks look at what the thermostat sent: `data` also holds values
        # `_normalize_sensors` filled in from fallbacks.
        raw = getattr(self, "_raw_data", data)
        client = self.client
        is_6003 = data.get(Attribute.MODEL_NUMBER) == MODEL_6003
        reads: list[Callable[[], Awaitable[Any]]] = []
        if client.is_attribute_supported(FunctionalDomain.SENSORS, 1):
            reads.append(client.read_sensor_values)
        if is_6003 or Attribute.HEAT_BLAST in data:
            reads.append(client.read_heat_blast)
        if is_6003 and Attribute.ZONE_COUNT not in data:
            reads.append(client.read_zone_system_settings)
        if Attribute.HUMIDIFICATION_AVAILABLE not in data:
            reads.append(client.read_thermostat_iaq_available)
        if Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_STATUS not in raw:
            reads.append(client.read_sensors)
        # Mode and setpoints (CONTROL 1) and the zone name come only from the
        # connect reads and from COS when they change, so a connection whose
        # connect reads went unanswered would otherwise never get them.
        if Attribute.MODE not in raw:
            reads.append(client.read_control)
        if Attribute.NAME not in raw and client.is_thermostat_name_supported():
            reads.append(client.read_thermostat_name)
        if getattr(self, "router", None) is not None:
            # Lets the router check that this connection still answers as its zone.
            reads.append(client.read_mac_address)
        reads += [client.read_thermostat_status, client.read_iaq_status]
        for read in reads:
            await read()
            await asyncio.sleep(0.35)

    async def start_listen(self) -> None:
        """Start listening for data."""
        await self.client.start_listen()
        if self._sensor_poll_task is None or self._sensor_poll_task.done():
            self._sensor_poll_task = asyncio.create_task(self._periodic_sensor_poll())

    def stop_listen(self) -> None:
        """Stop listening for data."""
        if self._sensor_poll_task and not self._sensor_poll_task.done():
            self._sensor_poll_task.cancel()
        self.client.stop_listen()

    async def wait_for_ready(self, ready_callback: Callable[[bool], Awaitable[None]]) -> bool:
        """Wait for the thermostat to identify itself, then request 6003 extras.

        pyaprilaire sends its own connect reads; this waits for IDENTIFICATION
        2 (MAC and, on a 6003, the model) as Home Assistant core does. Any
        `AprilaireResponseError` (timeout, NACK, or the connection closing
        mid-read) means not ready, so HA retries the setup.
        """
        if Attribute.MAC_ADDRESS not in self.data:
            try:
                data = await self.client.read_mac_address_and_wait(WAIT_TIMEOUT)
            except AprilaireResponseError as err:
                _LOGGER.debug("Thermostat did not report its MAC address: %s", err)
                data = None
            # With a zone router the answer may have come from the Zone 2 slot,
            # in which case this zone's data still has no MAC address.
            if not data or Attribute.MAC_ADDRESS not in self.data:
                await ready_callback(False)
                return False

        if self.data.get(Attribute.MODEL_NUMBER) == MODEL_6003:
            await self.client.read_zone_system_settings()
            await self.client.read_heat_blast()

        await ready_callback(True)
        return True

    async def async_stop(self) -> None:
        """Cancel and await all tasks owned by this entry."""
        self.stop_listen()
        if self._silent_reconnect_task and not self._silent_reconnect_task.done():
            self._silent_reconnect_task.cancel()
        self._silent_reconnect_task = None
        if self.router is not None:
            self.router.cancel_reconnects()
        if self._planned_reconnect_unsub:
            self._planned_reconnect_unsub()
            self._planned_reconnect_unsub = None
        if self._sensor_poll_task:
            await asyncio.gather(self._sensor_poll_task, return_exceptions=True)
            self._sensor_poll_task = None

    @property
    def device_name(self) -> str:
        """Get the name of the thermostat."""
        return self.create_device_name(self.data)

    def create_device_name(self, data: dict[str, Any] | None) -> str:
        """Create the name of the thermostat."""
        name = data.get(Attribute.NAME) if data else None
        zone = getattr(self, "zone", 1)
        return name or ("Aprilaire" if zone == 1 else f"Aprilaire Zone {zone}")

    def get_hw_version(self, data: dict[str, Any]) -> str:
        """Get the hardware version."""
        if hardware_revision := data.get(Attribute.HARDWARE_REVISION):
            return (
                f"Rev. {chr(hardware_revision)}"
                if hardware_revision > ord("A")
                else str(hardware_revision)
            )
        return "Unknown"

    @property
    def device_info(self) -> DeviceInfo | None:
        """Get the device info for the thermostat."""
        return self.create_device_info(self.data)

    def create_device_info(self, data: dict[str, Any]) -> DeviceInfo | None:
        """Create the device info for the thermostat."""

        if data is None or Attribute.MAC_ADDRESS not in data or self.unique_id is None:
            return None

        model_number = data.get(Attribute.MODEL_NUMBER)
        model = (
            EXTENDED_MODELS.get(model_number, f"Unknown ({model_number})")
            if model_number is not None
            else None
        )

        firmware_major_revision = data.get(Attribute.FIRMWARE_MAJOR_REVISION)
        firmware_minor_revision = data.get(Attribute.FIRMWARE_MINOR_REVISION)
        sw_version = (
            None
            if firmware_major_revision is None
            else (
                str(firmware_major_revision)
                if firmware_minor_revision is None
                else f"{firmware_major_revision}.{firmware_minor_revision:02}"
            )
        )

        if getattr(self, "zone", 1) != 1 and getattr(self, "main_unique_id", None) is not None:
            # The zone shares the thermostat's MAC address; claiming it as a
            # connection would merge this device into the thermostat's.
            return DeviceInfo(
                identifiers={(DOMAIN, self.unique_id)},
                via_device=(DOMAIN, self.main_unique_id),
                name=self.create_device_name(data),
                manufacturer="AprilAire",
                hw_version=self.get_hw_version(data),
                model=model,
                sw_version=sw_version,
            )

        return DeviceInfo(
            identifiers={(DOMAIN, self.unique_id)},
            connections={(dr.CONNECTION_NETWORK_MAC, data[Attribute.MAC_ADDRESS])},
            name=self.create_device_name(data),
            manufacturer="AprilAire",
            hw_version=self.get_hw_version(data),
            model=model,
            sw_version=sw_version,
        )


def _same_value(current: Any, wanted: float) -> bool:
    """Whether a read-back value equals a requested one (setpoints are half degrees)."""
    try:
        return abs(float(current) - float(wanted)) < 0.01
    except (TypeError, ValueError):
        return False
