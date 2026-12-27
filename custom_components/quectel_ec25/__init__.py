"""Quectel EC25 cellular modem: SMS notify + sensors for HA.

Out-of-band fallback for critical alerts when the LAN/internet path is
down: the modem talks to the carrier directly over serial AT commands.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    SERVICE_DELETE_ALL,
    SERVICE_MARK_READ,
    SERVICE_SEND_SMS,
)
from .coordinator import ModemCoordinator
from .modem import ModemError
from .protocol import is_valid_phone

PLATFORMS = [Platform.NOTIFY, Platform.SENSOR, Platform.BINARY_SENSOR]

type QuectelConfigEntry = ConfigEntry[ModemCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: QuectelConfigEntry) -> bool:
    coordinator = ModemCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await coordinator.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _register_services(hass)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: QuectelConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


def _coordinators(hass: HomeAssistant) -> list[ModemCoordinator]:
    return [
        entry.runtime_data
        for entry in hass.config_entries.async_entries(DOMAIN)
        if hasattr(entry, "runtime_data") and entry.runtime_data is not None
    ]


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SEND_SMS):
        return

    async def _send_sms(call: ServiceCall) -> None:
        number = call.data["number"]
        if not is_valid_phone(number):
            raise HomeAssistantError(f"invalid phone number: {number}")
        errors: list[str] = []
        for coordinator in _coordinators(hass):
            try:
                await coordinator.async_send_sms(number, call.data["message"])
                return
            except ModemError as err:
                errors.append(str(err))
        raise HomeAssistantError(
            "no modem could send the SMS: " + ("; ".join(errors) or "none configured")
        )

    async def _mark_read(call: ServiceCall) -> None:
        for coordinator in _coordinators(hass):
            await hass.async_add_executor_job(coordinator.modem.mark_read)
            await coordinator.async_request_refresh()

    async def _delete_all(call: ServiceCall) -> None:
        for coordinator in _coordinators(hass):
            await hass.async_add_executor_job(coordinator.modem.delete_all_messages)
            await coordinator.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_SMS,
        _send_sms,
        schema=vol.Schema(
            {vol.Required("number"): cv.string, vol.Required("message"): cv.string}
        ),
    )
    hass.services.async_register(DOMAIN, SERVICE_MARK_READ, _mark_read)
    hass.services.async_register(DOMAIN, SERVICE_DELETE_ALL, _delete_all)
