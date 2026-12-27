"""Shared entity base for the modem device."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ModemCoordinator


class ModemEntity(CoordinatorEntity[ModemCoordinator]):
    """Base entity tied to the modem device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ModemCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name="Cellular Modem",
            manufacturer="Quectel",
            model="EC25-AF (AT modem)",
        )

    @property
    def available(self) -> bool:
        data = self.coordinator.data
        return bool(data and data.available)
