"""Binary sensors: network registration and SIM readiness."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import QuectelConfigEntry
from .entity import ModemEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuectelConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([RegisteredSensor(coordinator), SimReadySensor(coordinator)])


class RegisteredSensor(ModemEntity, BinarySensorEntity):
    _attr_name = "Registered on network"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "registered")

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        return bool(data and data.registered)


class SimReadySensor(ModemEntity, BinarySensorEntity):
    _attr_name = "SIM ready"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "sim_ready")

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        return bool(data and data.sim_ready)
