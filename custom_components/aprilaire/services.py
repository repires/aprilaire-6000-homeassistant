"""Actions for the Aprilaire integration."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN

SERVICE_SET_OUTDOOR_TEMPERATURE = "set_outdoor_temperature"
ATTR_TEMPERATURE = "temperature"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"

SET_OUTDOOR_TEMPERATURE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_TEMPERATURE): vol.Coerce(float),
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)


async def _async_set_outdoor_temperature(call: ServiceCall) -> None:
    """Send the outdoor temperature to one thermostat, or to every loaded one."""
    hass = call.hass
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
        and (entry_id is None or entry.entry_id == entry_id)
    ]
    if not entries:
        raise ServiceValidationError(
            f"No loaded Aprilaire thermostat{f' with entry {entry_id}' if entry_id else ''}"
        )
    for entry in entries:
        await entry.runtime_data.async_set_outdoor_temperature(call.data[ATTR_TEMPERATURE])


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_OUTDOOR_TEMPERATURE,
        _async_set_outdoor_temperature,
        schema=SET_OUTDOOR_TEMPERATURE_SCHEMA,
    )
