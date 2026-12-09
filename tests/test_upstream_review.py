"""Behaviour carried over from the pyaprilaire #126 and HA core #186563 reviews."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from pyaprilaire.client import (
    DEFAULT_COS_SUBSCRIPTIONS,
    ConnectionLostError,
    ResponseTimeoutError,
)
from pyaprilaire.const import Attribute, FunctionalDomain

from custom_components.aprilaire import mac_matches_entry, normalize_mac
from custom_components.aprilaire.coordinator import AprilaireCoordinator


def test_upstream_cos_subscription_includes_heat_blast():
    # The removed adapter wrote its own mask to get Heat Blast COS; upstream does now.
    assert DEFAULT_COS_SUBSCRIPTIONS[Attribute.COS_HEAT_BLAST] == 1


def _coordinator(read_back, connected=True):
    coordinator = object.__new__(AprilaireCoordinator)
    read = (
        AsyncMock(side_effect=read_back)
        if isinstance(read_back, Exception)
        else AsyncMock(return_value=read_back)
    )
    coordinator.client = SimpleNamespace(
        connected=connected,
        protocol=object(),
        set_heat_blast=AsyncMock(),
        read_heat_blast_and_wait=read,
        read_control=AsyncMock(),
        read_thermostat_status=AsyncMock(),
    )
    return coordinator, coordinator.client


@pytest.mark.asyncio
async def test_heat_blast_write_is_confirmed_by_read_back():
    coordinator, client = _coordinator({Attribute.HEAT_BLAST: 1})
    await coordinator.async_set_heat_blast(True)
    client.set_heat_blast.assert_awaited_once_with(True)
    client.read_heat_blast_and_wait.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "read_back",
    [
        {Attribute.HEAT_BLAST: 0},
        None,
        ResponseTimeoutError(FunctionalDomain.SCHEDULING, 5, 5),
        ConnectionLostError(),
    ],
)
async def test_heat_blast_write_not_applied_raises(read_back):
    coordinator, _ = _coordinator(read_back)
    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_heat_blast(True)


@pytest.mark.asyncio
async def test_heat_blast_write_while_disconnected_raises():
    coordinator, client = _coordinator({Attribute.HEAT_BLAST: 1}, connected=False)
    with pytest.raises(HomeAssistantError):
        await coordinator.async_set_heat_blast(True)
    client.set_heat_blast.assert_not_awaited()


@pytest.mark.parametrize(
    ("stored", "padded"),
    [
        ("b4:82:55:0:1a:5", "b4:82:55:00:1a:05"),  # 0.9.1 dropped leading zeros
        ("0::3::4a::1::2::3", "00:03:4a:01:02:03"),  # 12 chars, regrouped by format_mac
        ("b4:82:55:00:1a:05", "b4:82:55:00:1a:05"),  # already padded (pyaprilaire 0.10)
    ],
)
def test_normalize_mac_matches_pyaprilaire_0_10_format(stored, padded):
    assert normalize_mac(stored) == padded


@pytest.mark.parametrize(
    "unique_id",
    ["b4:82:55:0:1a:5", "b4:82:55:00:1a:05"],
)
def test_entry_matches_before_and_after_core_migration(unique_id):
    # Entries created under 0.9.1 hold the unpadded form; 0.10 reports padded.
    assert mac_matches_entry("b4:82:55:00:1a:05", unique_id)
    assert mac_matches_entry("b4:82:55:0:1a:5", unique_id)


def test_entry_rejects_a_different_thermostat():
    assert not mac_matches_entry("b4:82:55:0:1a:5", "b4:82:55:00:1a:06")
