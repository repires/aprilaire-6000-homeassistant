"""Zone 2 through a second connection, against a synthetic two-slot 6003.

The fake thermostat gives each new connection the lowest free slot: slot 1
answers as Zone 1 (model 28), slot 2 as Zone 2 (model 25, "Basement"), and a
third connection is refused, as the tested 6003 does.
"""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pyaprilaire.const import Attribute

from custom_components.aprilaire import coordinator as coordinator_module
from custom_components.aprilaire.coordinator import AprilaireCoordinator
from custom_components.aprilaire.zones import AprilaireZoneRouter, zone_for_model
from tests.test_local_client import NACKS, REPLIES, frame, wait_until

ZONE_2_REPLIES = deepcopy(REPLIES)
ZONE_2_REPLIES[(8, 2)][11] = 25
ZONE_2_REPLIES[(8, 4)] = list(b"TEST000\x00Basement".ljust(24, b"\x00"))
ZONE_2_REPLIES[(2, 1)] = [2, 2, 83, 23]  # heat 19.5, cool 23.0


class ZonedThermostat:
    """Two connection slots; each connection keeps its slot until it closes."""

    def __init__(self, loop):
        self.loop = loop
        self.slots: dict[int, ZonedTransport] = {}
        self.forced_slots: list[int] = []
        self.writes: list[tuple[int, tuple[int, int], list[int]]] = []
        self.refused = 0

    def free_slot(self):
        free = [slot for slot in (1, 2) if slot not in self.slots]
        if not free:
            return None
        while self.forced_slots:
            slot = self.forced_slots.pop(0)
            if slot in free:
                return slot
        return free[0]

    async def connect(self, factory, host, port):
        slot = self.free_slot()
        if slot is None:
            self.refused += 1
            raise ConnectionRefusedError("both slots in use")
        protocol = factory()
        transport = ZonedTransport(self, protocol, slot)
        self.slots[slot] = transport
        protocol.connection_made(transport)
        return transport, protocol

    def drop_all(self):
        for transport in list(self.slots.values()):
            transport.close()


class ZonedTransport:
    def __init__(self, thermostat, protocol, slot):
        self.thermostat = thermostat
        self.protocol = protocol
        self.slot = slot
        self.replies = deepcopy(REPLIES if slot == 1 else ZONE_2_REPLIES)
        self.closed = False

    def write(self, data):
        action, key, sequence = data[4], tuple(data[5:7]), data[1]
        if action == 1:
            self.thermostat.writes.append((self.slot, key, list(data[7:-1])))
            return
        if action != 2:
            return
        if key in self.replies:
            body = [3, *key, *self.replies[key]]
        else:
            body = [6, NACKS.get(key, 0x21)]
        self.thermostat.loop.call_soon(self.protocol.data_received, frame(body, sequence))

    def close(self):
        if not self.closed:
            self.closed = True
            self.thermostat.slots.pop(self.slot, None)
            self.protocol.connection_lost(None)


@pytest.fixture
async def zoned(monkeypatch):
    loop = asyncio.get_running_loop()
    fake = ZonedThermostat(loop)
    monkeypatch.setattr(loop, "create_connection", fake.connect)
    monkeypatch.setattr(coordinator_module, "RETRY_CONNECTION_INTERVAL", 0.01)
    return fake


def make_zones():
    zones = []
    for zone in (1, 2):
        coordinator = AprilaireCoordinator(
            SimpleNamespace(), None, "synthetic.invalid", 7000, zone=zone
        )
        coordinator.config_entry = None
        zones.append(coordinator)
    AprilaireZoneRouter(zones)
    zones[0].secondary_zones = [zones[1]]
    return zones


def setpoint_slots(zoned):
    """The slots that received a CONTROL 1 (setpoint) write, in order."""
    return [slot for slot, key, _ in zoned.writes if key == (2, 1)]


async def start_both(zone_1, zone_2):
    await zone_1.start_listen()
    assert await zone_1.wait_for_ready(AsyncMock())
    await zone_2.start_listen()
    await wait_until(lambda: zone_2.data.get(Attribute.NAME) == "Basement")
    await wait_until(lambda: zone_1.data.get(Attribute.NAME) == "Synthetic Zone")


def test_zone_follows_the_reported_model():
    assert zone_for_model(28) == 1
    assert zone_for_model(25) == 2


@pytest.mark.asyncio
async def test_each_connection_feeds_its_own_zone(zoned):
    zone_1, zone_2 = make_zones()
    try:
        await start_both(zone_1, zone_2)
        assert zone_1.data[Attribute.MODEL_NUMBER] == 28
        assert zone_1.data[Attribute.HEAT_SETPOINT] == 21.5
        assert zone_2.data[Attribute.MODEL_NUMBER] == 25
        assert zone_2.data[Attribute.HEAT_SETPOINT] == 19.5
        assert zone_2.data[Attribute.CONNECTED]

        await zone_2.client.update_setpoint(23.0, 20.0)
        await wait_until(lambda: setpoint_slots(zoned) == [2])
        await zone_1.client.update_setpoint(25.0, 22.0)
        await wait_until(lambda: setpoint_slots(zoned) == [2, 1])
    finally:
        await zone_2.async_stop()
        await zone_1.async_stop()


@pytest.mark.asyncio
async def test_connections_that_return_swapped_keep_their_zones(zoned):
    zone_1, zone_2 = make_zones()
    first_client = zone_1.client
    try:
        await start_both(zone_1, zone_2)

        # Both drop; the client that served Zone 1 reconnects first and gets slot 2.
        zone_2.client.retry_connection_interval = 0.3
        zoned.forced_slots = [2, 1]
        zone_1.data.pop(Attribute.NAME)
        zone_2.data.pop(Attribute.NAME)
        zoned.drop_all()
        await wait_until(
            lambda: (
                zone_1.data.get(Attribute.CONNECTED)
                and zone_2.data.get(Attribute.CONNECTED)
                and zone_1.data.get(Attribute.NAME) == "Synthetic Zone"
                and zone_2.data.get(Attribute.NAME) == "Basement"
            )
        )
        assert zone_1.data[Attribute.MODEL_NUMBER] == 28
        assert zone_2.data[Attribute.MODEL_NUMBER] == 25
        assert zone_2.data[Attribute.HEAT_SETPOINT] == 19.5

        # Writes for a zone go out on the connection that now serves it.
        zoned.writes.clear()
        await zone_2.client.update_setpoint(23.0, 20.0)
        assert zone_2.client is first_client
        await wait_until(lambda: setpoint_slots(zoned) == [2])
    finally:
        await zone_2.async_stop()
        await zone_1.async_stop()


@pytest.mark.asyncio
async def test_zone_1_is_not_ready_when_the_first_slot_is_taken(zoned):
    stranger = ZonedTransport(zoned, SimpleNamespace(connection_lost=lambda _: None), 1)
    zoned.slots[1] = stranger
    zone_1, zone_2 = make_zones()
    try:
        await zone_1.start_listen()
        assert not await zone_1.wait_for_ready(AsyncMock())
        assert Attribute.MAC_ADDRESS not in zone_1.data
        assert zone_2.data[Attribute.MODEL_NUMBER] == 25
    finally:
        await zone_2.async_stop()
        await zone_1.async_stop()


def test_router_holds_updates_until_the_connection_identifies():
    delivered = {1: [], 2: []}

    def fake_zone(zone):
        return SimpleNamespace(
            zone=zone,
            client=object(),
            async_set_updated_data=lambda data, zone=zone: delivered[zone].append(data),
        )

    zone_1, zone_2 = fake_zone(1), fake_zone(2)
    router = AprilaireZoneRouter([zone_1, zone_2])
    client = zone_1.client

    router.on_data(client, {Attribute.CONNECTED: True})
    assert delivered == {1: [], 2: []}

    router.on_data(client, {Attribute.MAC_ADDRESS: "02:00:00:00:00:01", Attribute.MODEL_NUMBER: 25})
    assert zone_2.client is client
    assert delivered[2][0] == {Attribute.CONNECTED: True}
    assert delivered[1] == []

    router.on_data(client, {Attribute.CONNECTED: False})
    assert delivered[2][-1] == {Attribute.CONNECTED: False}


def test_zone_2_device_is_linked_to_the_thermostat_without_its_mac():
    entry = SimpleNamespace(unique_id="02:00:00:00:00:01")
    zone_2 = AprilaireCoordinator(SimpleNamespace(), entry, "synthetic.invalid", 7000, zone=2)
    info = zone_2.create_device_info(
        {Attribute.MAC_ADDRESS: "02:00:00:00:00:01", Attribute.NAME: "Basement"}
    )
    assert zone_2.unique_id == "02:00:00:00:00:01_zone2"
    assert info["identifiers"] == {("aprilaire", "02:00:00:00:00:01_zone2")}
    assert info["via_device"] == ("aprilaire", "02:00:00:00:00:01")
    assert "connections" not in info
    assert info["name"] == "Basement"


def test_zone_sensors_wait_for_the_zone_name():
    from custom_components.aprilaire.sensor import (
        ZONE_TEMPERATURE_SENSORS,
        AprilaireTemperatureSensor,
        get_zone_candidates,
    )

    entry = SimpleNamespace(unique_id="02:00:00:00:00:01")
    zone_2 = AprilaireCoordinator(SimpleNamespace(), entry, "synthetic.invalid", 7000, zone=2)
    [(ready, build)] = get_zone_candidates(
        AprilaireTemperatureSensor, zone_2, zone_2.unique_id, ZONE_TEMPERATURE_SENSORS
    )
    zone_2.data = {
        Attribute.MAC_ADDRESS: "02:00:00:00:00:01",
        Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_STATUS: 0,
        Attribute.INDOOR_TEMPERATURE_CONTROLLING_SENSOR_VALUE: 21.5,
    }
    assert not ready(zone_2.data)
    zone_2.data[Attribute.NAME] = "Basement"
    assert ready(zone_2.data)
    [entity] = build()
    assert entity.device_info["name"] == "Basement"
    assert entity.unique_id == "02:00:00:00:00:01_zone2_indoor_temperature_controlling_sensor"
