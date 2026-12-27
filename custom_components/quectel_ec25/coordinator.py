"""Polling coordinator bridging the serial daemon into HA."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_BAUDRATE,
    CONF_POLL_INTERVAL,
    CONF_PORT,
    DEFAULT_BAUDRATE,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    EVENT_SMS_RECEIVED,
)
from .modem import ModemError, SerialModem
from .protocol import ModemStatus

_LOGGER = logging.getLogger(__name__)


class ModemCoordinator(DataUpdateCoordinator[ModemStatus]):
    """Owns the SerialModem daemon and polls it on an interval.

    A dead/absent modem is not a setup failure: the daemon keeps retrying
    the port in the background and entities report unavailable until it
    answers. That is the point of an out-of-band fallback.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        interval = entry.options.get(
            CONF_POLL_INTERVAL,
            entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
        )
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.modem = SerialModem(
            port=entry.data[CONF_PORT],
            baudrate=entry.data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE),
            on_sms_received=self._sms_received_from_daemon_thread,
        )

    def _sms_received_from_daemon_thread(self, index: int) -> None:
        # Called on the daemon thread; hop to the event loop.
        self.hass.loop.call_soon_threadsafe(self._fire_sms_event, index)

    def _fire_sms_event(self, index: int) -> None:
        self.hass.bus.async_fire(
            EVENT_SMS_RECEIVED,
            {"entry_id": self.entry.entry_id, "index": index},
        )
        # Refresh the unread sensor promptly instead of at next poll.
        self.hass.async_create_task(self.async_request_refresh())

    async def async_start(self) -> None:
        self.modem.start()
        # First refresh is best-effort: no modem yet != failed setup.
        await self.async_refresh()

    async def async_stop(self) -> None:
        await self.hass.async_add_executor_job(self.modem.stop)

    async def _async_update_data(self) -> ModemStatus:
        try:
            return await self.hass.async_add_executor_job(self.modem.poll)
        except ModemError as err:
            raise UpdateFailed(str(err)) from err

    async def async_send_sms(self, number: str, message: str) -> list[int]:
        return await self.hass.async_add_executor_job(
            self.modem.send_sms, number, message
        )
