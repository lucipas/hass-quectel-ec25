"""Sensors: signal strength, carrier, unread count, registration, storage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import QuectelConfigEntry
from .entity import ModemEntity
from .protocol import ModemStatus


@dataclass(frozen=True, kw_only=True)
class ModemSensorDescription(SensorEntityDescription):
    value_fn: Callable[[ModemStatus], str | int | None]


DESCRIPTIONS: tuple[ModemSensorDescription, ...] = (
    ModemSensorDescription(
        key="signal_strength",
        name="Signal strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.signal_dbm,
    ),
    ModemSensorDescription(
        key="signal_percent",
        name="Signal",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.signal_percent,
    ),
    ModemSensorDescription(
        key="carrier",
        name="Carrier",
        icon="mdi:cellphone-wireless",
        value_fn=lambda s: s.carrier,
    ),
    ModemSensorDescription(
        key="unread_messages",
        name="Unread messages",
        icon="mdi:message-alert",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.unread_messages,
    ),
    ModemSensorDescription(
        key="registration",
        name="Registration",
        icon="mdi:signal-cellular-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.registration,
    ),
    ModemSensorDescription(
        key="stored_messages",
        name="Stored messages",
        icon="mdi:message-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.stored_messages,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuectelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        ModemSensor(coordinator, description) for description in DESCRIPTIONS
    )


class ModemSensor(ModemEntity, SensorEntity):
    entity_description: ModemSensorDescription

    def __init__(self, coordinator, description: ModemSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | int | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.entity_description.key != "stored_messages":
            return None
        data = self.coordinator.data
        return {"storage_total": data.storage_total if data else None}
