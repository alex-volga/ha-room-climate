"""Virtual climate entity for Room Climate Controller."""

from __future__ import annotations

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_HUMIDITY_SENSOR,
    CONF_TEMP_SENSOR,
    DOMAIN,
    MODE_COOL,
    MODE_HEAT,
    MODE_HEAT_COOL,
    MODE_OFF,
    STATUS_AC_COOLING,
    STATUS_AC_HEATING,
    STATUS_FREE_COOLING,
    STATUS_FREE_HEATING,
)
from .coordinator import RoomClimateCoordinator
from .entity import RoomClimateEntity

_HA_TO_MODE = {
    HVACMode.OFF: MODE_OFF,
    HVACMode.HEAT_COOL: MODE_HEAT_COOL,
    HVACMode.COOL: MODE_COOL,
    HVACMode.HEAT: MODE_HEAT,
}

_MODE_TO_HA = {v: k for k, v in _HA_TO_MODE.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: RoomClimateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([RoomClimateThermostat(coordinator)])


class RoomClimateThermostat(RoomClimateEntity, ClimateEntity):
    """Virtual thermostat coordinating AC and recuperator."""

    _attr_translation_key = "thermostat"
    _attr_name = None
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [
        HVACMode.OFF,
        HVACMode.HEAT_COOL,
        HVACMode.COOL,
        HVACMode.HEAT,
    ]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_min_temp = 16.0
    _attr_max_temp = 30.0

    def __init__(self, coordinator: RoomClimateCoordinator) -> None:
        super().__init__(coordinator, "climate")

    @property
    def target_temperature_step(self) -> float:
        return self.coordinator.temp_step

    @property
    def current_temperature(self) -> float | None:
        return self.coordinator._read_float(self.coordinator._cfg(CONF_TEMP_SENSOR))

    @property
    def current_humidity(self) -> float | None:
        return self.coordinator._read_float(self.coordinator._cfg(CONF_HUMIDITY_SENSOR))

    @property
    def target_temperature(self) -> float:
        return self.coordinator.target_temp

    @property
    def hvac_mode(self) -> HVACMode:
        if not self.coordinator.active:
            return HVACMode.OFF
        return _MODE_TO_HA.get(self.coordinator.hvac_mode, HVACMode.HEAT_COOL)

    @property
    def hvac_action(self) -> HVACAction:
        if not self.coordinator.active or self.coordinator.data is None:
            return HVACAction.OFF
        status = self.coordinator.data.status
        if status == STATUS_AC_COOLING:
            return HVACAction.COOLING
        if status == STATUS_AC_HEATING:
            return HVACAction.HEATING
        if status in (STATUS_FREE_COOLING, STATUS_FREE_HEATING):
            return HVACAction.FAN
        if status == MODE_OFF:
            return HVACAction.OFF
        return HVACAction.IDLE

    async def async_set_temperature(self, **kwargs) -> None:
        if "temperature" in kwargs and kwargs["temperature"] is not None:
            await self.coordinator.async_set_target_temp(float(kwargs["temperature"]))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.coordinator.async_set_hvac_mode(_HA_TO_MODE[hvac_mode])

    async def async_turn_on(self) -> None:
        await self.coordinator.async_set_active(True)

    async def async_turn_off(self) -> None:
        await self.coordinator.async_set_active(False)
