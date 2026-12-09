"""The coordinator on pyaprilaire's own client, against a synthetic 6003.

The transport is a fake that answers read requests with synthetic frames, so
the real pyaprilaire 0.10.1 parser, NACK handling and reconnect lifecycle run
without opening a socket.
"""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from pyaprilaire.client import AprilaireClient
from pyaprilaire.const import Attribute
from pyaprilaire.packet import MAPPING, Packet

# Capture before importing component code: loading it must not mutate the library.
ORIGINAL_MAPPING = deepcopy(MAPPING)
ORIGINAL_PARSE = Packet.parse.__func__

from custom_components.aprilaire import coordinator as coordinator_module  # noqa: E402
from custom_components.aprilaire.coordinator import AprilaireCoordinator  # noqa: E402

NACK_UNKNOWN_ATTRIBUTE = 0x07
NACK_NOT_WRITEABLE_IN_CONFIGURATION = 0x12

# Synthetic payloads in the shapes observed on a 6003 (model 28).
REPLIES = {
    # IDENTIFICATION 2, 14-byte 6003 form: MAC, force connection, then IDENTIFICATION 1.
    (8, 2): [2, 0, 0, 0, 0, 1, 1, 66, 2, 2, 2, 28, 4, 14],
    (8, 4): list(b"TEST000\x00Synthetic Zone\x00\x00"),
    (2, 7): [5, 0, 1, 0, 2],
    (2, 1): [2, 2, 85, 22],
    (5, 2): [4, 85, 3, 0, 0, 47, 3, 0],
    (7, 6): [0, 0, 0, 1],
    (7, 7): [0, 2, 2, 0],
    (3, 4): [0] * 10,
    (5, 1): [0, 85, 3, 0, 4, 146, 0, 47, 3, 146, 0, 43, 3, 0, 3, 0],
    (7, 1): [1] * 29,
    (1, 10): [1, 0, 2, 1, 1, 1, 1, 10, 10, 1, 47],
    (3, 5): [0],
}
# What the tested 6003 NACKs on every connect.
NACKS = {(8, 5): NACK_UNKNOWN_ATTRIBUTE, (2, 3): 0x21, (5, 4): 0x21}


def frame(body, sequence):
    head = bytes([1, sequence, len(body) >> 8, len(body) & 255]) + bytes(body)
    return head + bytes([Packet._generate_crc(list(head))])


class FakeThermostat:
    """Answer each read request on a fake transport, and Heat Blast and
    outdoor temperature writes."""

    def __init__(self, loop):
        self.loop = loop
        self.replies = deepcopy(REPLIES)
        self.nacks = dict(NACKS)
        self.connections = []
        # Installer setting "Outdoor Temperature Sensor": False = No, True = Automation.
        self.outdoor_automation = False
        self.outdoor_writes = []
        # CONTROL 1 writes: every one is recorded; the first `ignore_control_writes`
        # are dropped without a reply, as a 6003 does just after a cloud-app change.
        self.control_writes = []
        self.ignore_control_writes = 0

    async def connect(self, factory, host, port):
        protocol = factory()
        transport = FakeTransport(self, protocol)
        self.connections.append((transport, protocol))
        protocol.connection_made(transport)
        return transport, protocol


class FakeTransport:
    def __init__(self, thermostat, protocol):
        self.thermostat = thermostat
        self.protocol = protocol
        self.closed = False

    def write(self, data):
        action, key, sequence = data[4], tuple(data[5:7]), data[1]
        if action == 1 and key == (3, 5):  # Heat Blast write
            self.thermostat.replies[key] = [data[7]]
            return
        if action == 1 and key == (2, 1):  # mode, fan mode, heat and cool setpoints
            payload = list(data[7:-1])
            self.thermostat.control_writes.append(payload)
            if self.thermostat.ignore_control_writes:
                self.thermostat.ignore_control_writes -= 1
                return
            current = self.thermostat.replies[key]
            self.thermostat.replies[key] = [new or old for new, old in zip(payload, current)]
            return
        if action == 1 and key == (5, 4):  # written outdoor temperature
            self.thermostat.outdoor_writes.append(data[8])
            if not self.thermostat.outdoor_automation:
                body = [6, NACK_NOT_WRITEABLE_IN_CONFIGURATION]
                self.thermostat.loop.call_soon(self.protocol.data_received, frame(body, sequence))
                return
            self.thermostat.replies[key] = [0, data[8]]
            self.thermostat.replies[(5, 2)][2:4] = [0, data[8]]
            return
        if action != 2:
            return
        if key in self.thermostat.replies:
            body = [3, *key, *self.thermostat.replies[key]]
        else:
            body = [6, self.thermostat.nacks.get(key, 0x21)]
        self.thermostat.loop.call_soon(self.protocol.data_received, frame(body, sequence))

    def close(self):
        if not self.closed:
            self.closed = True
            self.protocol.connection_lost(None)


@pytest.fixture
async def thermostat(monkeypatch):
    loop = asyncio.get_running_loop()
    fake = FakeThermostat(loop)
    monkeypatch.setattr(loop, "create_connection", fake.connect)
    monkeypatch.setattr(coordinator_module, "RETRY_CONNECTION_INTERVAL", 0.01)
    return fake


def make_coordinator():
    coordinator = AprilaireCoordinator(SimpleNamespace(), None, "synthetic.invalid", 7000)
    # No HA instance: skip device registry updates.
    coordinator.config_entry = None
    return coordinator


async def wait_until(predicate, timeout=10):
    async def poll():
        while not predicate():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)


def test_component_uses_and_does_not_patch_the_library():
    assert Packet.parse.__func__ is ORIGINAL_PARSE
    assert MAPPING == ORIGINAL_MAPPING
    assert type(make_coordinator().client) is AprilaireClient


@pytest.mark.asyncio
async def test_ready_6003_reports_model_name_zones_and_heat_blast(thermostat):
    coordinator = make_coordinator()
    ready_callback = AsyncMock()
    try:
        await coordinator.start_listen()
        assert await coordinator.wait_for_ready(ready_callback)
        ready_callback.assert_awaited_once_with(True)
        await wait_until(
            lambda: (
                Attribute.NAME in coordinator.data
                and Attribute.ZONE_COUNT in coordinator.data
                and Attribute.HEAT_BLAST in coordinator.data
            )
        )
        data = coordinator.data
        assert data[Attribute.MAC_ADDRESS] == "02:00:00:00:00:01"
        assert data[Attribute.MODEL_NUMBER] == 28
        assert data[Attribute.NAME] == "Synthetic Zone"  # IDENTIFICATION 4 after 5 is NACKed
        assert data[Attribute.ZONE_COUNT] == 2
        assert data[Attribute.HEAT_BLAST] == 0
        assert data[Attribute.CONNECTED]
    finally:
        await coordinator.async_stop()


@pytest.mark.asyncio
async def test_heat_blast_write_is_confirmed_through_the_real_client(thermostat):
    coordinator = make_coordinator()
    try:
        await coordinator.start_listen()
        assert await coordinator.wait_for_ready(AsyncMock())
        await coordinator.async_set_heat_blast(True)
        assert coordinator.data[Attribute.HEAT_BLAST] == 1
    finally:
        await coordinator.async_stop()


@pytest.mark.asyncio
async def test_outdoor_temperature_write_is_confirmed_in_automation(thermostat):
    thermostat.outdoor_automation = True
    coordinator = make_coordinator()
    try:
        await coordinator.start_listen()
        assert await coordinator.wait_for_ready(AsyncMock())
        await coordinator.async_set_outdoor_temperature(-5.4)
        # -5.4 is sent as -5.5: 5 + 64 (half degree) + 128 (negative).
        assert thermostat.outdoor_writes == [197]
        assert coordinator.data[Attribute.OUTDOOR_SENSOR_STATUS] == 0
        assert coordinator.data[Attribute.OUTDOOR_SENSOR] == -5.5
        await wait_until(
            lambda: (
                coordinator.data.get(Attribute.OUTDOOR_TEMPERATURE_CONTROLLING_SENSOR_VALUE) == -5.5
            )
        )
    finally:
        await coordinator.async_stop()


@pytest.mark.asyncio
async def test_outdoor_temperature_write_refused_without_automation(thermostat):
    coordinator = make_coordinator()
    try:
        await coordinator.start_listen()
        assert await coordinator.wait_for_ready(AsyncMock())
        with pytest.raises(HomeAssistantError, match="Automation"):
            await coordinator.async_set_outdoor_temperature(-5)
        assert thermostat.outdoor_writes == [133]
        # The refusal must not mark the attribute unsupported: switching the
        # installer setting to Automation makes the next write work.
        thermostat.outdoor_automation = True
        await coordinator.async_set_outdoor_temperature(-5)
        assert coordinator.data[Attribute.OUTDOOR_SENSOR] == -5
    finally:
        await coordinator.async_stop()


@pytest.mark.asyncio
async def test_outdoor_temperature_out_of_range_is_not_sent(thermostat):
    coordinator = make_coordinator()
    try:
        await coordinator.start_listen()
        assert await coordinator.wait_for_ready(AsyncMock())
        with pytest.raises(HomeAssistantError, match="outside"):
            await coordinator.async_set_outdoor_temperature(70)
        assert thermostat.outdoor_writes == []
    finally:
        await coordinator.async_stop()


@pytest.mark.asyncio
async def test_not_ready_when_the_thermostat_never_identifies(thermostat, monkeypatch):
    monkeypatch.setattr(coordinator_module, "WAIT_TIMEOUT", 0.5)
    del thermostat.replies[(8, 2)]
    coordinator = make_coordinator()
    ready_callback = AsyncMock()
    try:
        await coordinator.start_listen()
        assert not await coordinator.wait_for_ready(ready_callback)
        ready_callback.assert_awaited_once_with(False)
    finally:
        await coordinator.async_stop()


@pytest.mark.asyncio
async def test_reconnect_and_stop_leave_no_connection_tasks(thermostat):
    coordinator = make_coordinator()
    try:
        await coordinator.start_listen()
        assert await coordinator.wait_for_ready(AsyncMock())
        first_transport, first_protocol = thermostat.connections[0]
        first_transport.close()
        await wait_until(lambda: len(thermostat.connections) >= 2 and coordinator.client.connected)
        await wait_until(lambda: not first_protocol._connection_tasks)
    finally:
        await coordinator.async_stop()
    assert not coordinator.client.connected
    assert coordinator.data[Attribute.STOPPED]
    await wait_until(
        lambda: all(not protocol._connection_tasks for _, protocol in thermostat.connections)
    )
