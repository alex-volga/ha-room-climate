"""Number entity for room occupants count."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RoomClimateCoordinator
from .entity import RoomClimateEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: RoomClimateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([RoomClimateOccupantsNumber(coordinator)])


class RoomClimateOccupantsNumber(RoomClimateEntity, NumberEntity):
    """Number of people currently in the room (for fresh-air calculation)."""

    _attr_translation_key = "occupants"
    _attr_icon = "mdi:account-multiple"
    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, "occupants")

    @property
    def native_value(self) -> float:
        return float(self.coordinator.occupants)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_occupants(int(value))
