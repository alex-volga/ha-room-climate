"""Base entity for Room Climate Controller."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import RoomClimateCoordinator


class RoomClimateEntity(CoordinatorEntity[RoomClimateCoordinator]):
    """Common base class for all Room Climate entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: RoomClimateCoordinator, suffix: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=f"{coordinator.room_name} Climate",
            manufacturer="Room Climate Controller",
            model="Hybrid AC + Recuperator",
        )
