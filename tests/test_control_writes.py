"""CONTROL writes are read back and resent while the thermostat ignores them.

A 6003 drops a mode or setpoint write sent within about 10 s of a change made
in the AprilAire cloud app: no reply, no NACK, the value just stays. Tested on
hardware 2026-12-09 (writes 3 s and 5 s after an app change were dropped, 10 s
and later applied).
"""

import logging
from unittest.mock import AsyncMock

import pytest
from pyaprilaire.const import Attribute

from custom_components.aprilaire import coordinator as coordinator_module
from tests.test_local_client import make_coordinator, thermostat, wait_until  # noqa: F401


@pytest.fixture
async def ready(thermostat, monkeypatch):  # noqa: F811
    monkeypatch.setattr(coordinator_module, "CONTROL_RETRY_DELAY", 0.01)
    coordinator = make_coordinator()
    await coordinator.start_listen()
    assert await coordinator.wait_for_ready(AsyncMock())
    yield coordinator, thermostat
    await coordinator.async_stop()


def heat_write(coordinator, value):
    return coordinator.async_write_control(
        lambda: coordinator.client.update_setpoint(0, value), {Attribute.HEAT_SETPOINT: value}
    )


@pytest.mark.asyncio
async def test_applied_write_is_sent_once(ready):
    coordinator, fake = ready
    await heat_write(coordinator, 20.0)
    assert len(fake.control_writes) == 1
    assert coordinator.data[Attribute.HEAT_SETPOINT] == 20.0


@pytest.mark.asyncio
async def test_ignored_write_is_resent_until_applied(ready):
    coordinator, fake = ready
    fake.ignore_control_writes = 2
    await heat_write(coordinator, 20.0)
    assert len(fake.control_writes) == 3
    assert coordinator.data[Attribute.HEAT_SETPOINT] == 20.0


@pytest.mark.asyncio
async def test_gives_up_after_the_last_attempt(ready, caplog):
    coordinator, fake = ready
    fake.ignore_control_writes = 99
    with caplog.at_level(logging.WARNING):
        await heat_write(coordinator, 20.0)
    assert len(fake.control_writes) == coordinator_module.CONTROL_WRITE_ATTEMPTS
    assert coordinator.data[Attribute.HEAT_SETPOINT] == 21.5
    assert "ignored" in caplog.text


@pytest.mark.asyncio
async def test_adjusted_value_is_accepted_without_resending(ready):
    coordinator, fake = ready
    # The thermostat answers with a value it chose (for example clamped): not ignored.
    await coordinator.async_write_control(
        lambda: coordinator.client.update_setpoint(0, 20.0), {Attribute.HEAT_SETPOINT: 19.0}
    )
    assert len(fake.control_writes) == 1
    assert coordinator.data[Attribute.HEAT_SETPOINT] == 20.0


@pytest.mark.asyncio
async def test_value_already_in_place_is_not_retried(ready):
    coordinator, fake = ready
    fake.ignore_control_writes = 99
    await heat_write(coordinator, 21.5)
    await wait_until(lambda: fake.control_writes)  # pyaprilaire queues the write
    assert len(fake.control_writes) == 1


@pytest.mark.asyncio
async def test_mode_and_fan_writes_are_retried(ready):
    coordinator, fake = ready
    fake.ignore_control_writes = 1
    await coordinator.async_write_control(
        lambda: coordinator.client.update_mode(3), {Attribute.MODE: 3}
    )
    assert coordinator.data[Attribute.MODE] == 3
    fake.ignore_control_writes = 1
    await coordinator.async_set_fan_mode(1)
    assert coordinator.data[Attribute.FAN_MODE] == 1
    assert len(fake.control_writes) == 4


@pytest.mark.asyncio
async def test_climate_entity_writes_go_through_the_retry(ready):
    from homeassistant.components.climate import HVACMode

    from custom_components.aprilaire.climate import AprilaireClimate

    coordinator, fake = ready
    entity = AprilaireClimate.__new__(AprilaireClimate)
    entity.coordinator = coordinator
    fake.ignore_control_writes = 1
    await entity.async_set_temperature(temperature=20.0)
    assert coordinator.data[Attribute.HEAT_SETPOINT] == 20.0
    fake.ignore_control_writes = 1
    await entity.async_set_hvac_mode(HVACMode.COOL)
    assert coordinator.data[Attribute.MODE] == 3
    assert len(fake.control_writes) == 4
