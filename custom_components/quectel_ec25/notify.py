"""Notify entities: one SMS target per configured recipient.

Usage from automations::

    action: notify.send_message
    target:
      entity_id: notify.cellular_modem_sms_1234
    data:
      title: "Critical"
      message: "Water leak in the basement"
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import QuectelConfigEntry
from .const import CONF_RECIPIENTS
from .entity import ModemEntity
from .modem import ModemError
from .protocol import normalize_phone

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuectelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    recipients = entry.options.get(
        CONF_RECIPIENTS, entry.data.get(CONF_RECIPIENTS, [])
    )
    async_add_entities(
        SmsNotifyEntity(coordinator, number) for number in recipients
    )


class SmsNotifyEntity(ModemEntity, NotifyEntity):
    """Sends SMS to one phone number through the modem."""

    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, coordinator, number: str) -> None:
        self._number = normalize_phone(number)
        suffix = self._number.lstrip("+")[-4:]
        super().__init__(coordinator, f"sms_{self._number.lstrip('+')}")
        self._attr_name = f"SMS …{suffix}"

    async def async_send_message(
        self, message: str, title: str | None = None, **kwargs: Any
    ) -> None:
        text = f"{title}: {message}" if title else message
        try:
            refs = await self.coordinator.async_send_sms(self._number, text)
        except ModemError as err:
            raise HomeAssistantError(f"SMS send failed: {err}") from err
        _LOGGER.info("SMS to …%s sent, modem refs %s", self._number[-4:], refs)
