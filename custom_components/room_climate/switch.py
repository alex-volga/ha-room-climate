"""Switches for Room Climate Controller."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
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
    async_add_entities(
        [
            RoomClimateActiveSwitch(coordinator),
            RoomClimateNightModeSwitch(coordinator),
        ]
    )


class RoomClimateActiveSwitch(RoomClimateEntity, SwitchEntity):
    """Master switch to enable/disable room climate control."""

    _attr_translation_key = "active"
    _attr_icon = "mdi:thermostat-auto"

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, "active")

    @property
    def is_on(self) -> bool:
        return self.coordinator.active

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_active(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_active(False)


class RoomClimateNightModeSwitch(RoomClimateEntity, SwitchEntity):
    """Switch to toggle night noise limits."""

    _attr_translation_key = "night_mode"
    _attr_icon = "mdi:weather-night"

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, "night_mode")

    @property
    def is_on(self) -> bool:
        return self.coordinator.is_night_mode

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_night_mode(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_night_mode(False)
