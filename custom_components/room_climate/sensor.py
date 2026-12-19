"""Diagnostic status sensor for Room Climate Controller."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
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
    async_add_entities([RoomClimateStatusSensor(coordinator)])


class RoomClimateStatusSensor(RoomClimateEntity, SensorEntity):
    """Reports current control mode and diagnostics."""

    _attr_translation_key = "status"
    _attr_icon = "mdi:state-machine"

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, "status")

    @property
    def native_value(self) -> str | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data
        if d is None:
            return {}
        return {
            "reason": d.reason,
            "ac_hvac_mode": d.ac_hvac_mode,
            "ac_target_temp": d.ac_target_temp,
            "ac_fan_mode": d.ac_fan_mode,
            "fan_percentage": d.fan_percentage,
            "required_flow_m3h": d.required_flow_m3h,
            "min_fan_pct": d.min_fan_pct,
            "free_cooling_available": d.free_cooling_available,
            "outdoor_source": self.coordinator.outdoor_source,
            "error_c": d.error_c,
            "integral_offset": round(self.coordinator.engine_state.integral_offset, 2),
        }
