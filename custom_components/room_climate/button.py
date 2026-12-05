"""Cooler/Warmer step buttons for Room Climate Controller."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
            RoomClimateStepButton(coordinator, direction=-1, suffix="cooler", icon="mdi:snowflake-thermometer"),
            RoomClimateStepButton(coordinator, direction=1, suffix="warmer", icon="mdi:sun-thermometer"),
        ]
    )


class RoomClimateStepButton(RoomClimateEntity, ButtonEntity):
    """Button that shifts target temperature by one configured step."""

    def __init__(
        self,
        coordinator: RoomClimateCoordinator,
        direction: int,
        suffix: str,
        icon: str,
    ) -> None:
        super().__init__(coordinator, suffix)
        self._direction = direction
        self._attr_translation_key = suffix
        self._attr_icon = icon

    async def async_press(self) -> None:
        await self.coordinator.async_step_temp(self._direction)
