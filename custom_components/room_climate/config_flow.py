"""Config flow for Room Climate Controller."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    selector,
)

from .const import (
    CONF_AC_ENTITY,
    CONF_CO2_SENSOR,
    CONF_DAY_AC_FAN_MODE,
    CONF_DEADBAND,
    CONF_DOOR_BEHAVIOR,
    CONF_DOOR_SENSOR,
    CONF_FAN_ENTITY,
    CONF_FAN_MAX_FLOW,
    CONF_FAN_MODE,
    CONF_HUMIDITY_SENSOR,
    CONF_HYSTERESIS,
    CONF_MANUAL_OVERRIDE_PAUSES,
    CONF_MAX_OUTDOOR_HUMIDITY,
    CONF_NIGHT_AC_FAN_MODE,
    CONF_NIGHT_END,
    CONF_NIGHT_MAX_FAN_PCT,
    CONF_NIGHT_START,
    CONF_OCCUPANTS,
    CONF_OUTDOOR_HUMIDITY_SENSOR,
    CONF_OUTDOOR_TEMP_SENSOR,
    CONF_POWER_RESTORE_DELAY,
    CONF_POWER_SENSOR,
    CONF_ROOM_NAME,
    CONF_ROOM_VOLUME,
    CONF_TARGET_TEMP,
    CONF_TEMP_SENSOR,
    CONF_TEMP_STEP,
    CONF_WEATHER_ENTITY,
    CONF_WINDOW_CLOSE_DELAY,
    CONF_WINDOW_OPEN_DELAY,
    CONF_WINDOW_SENSOR,
    DEFAULT_DAY_AC_FAN_MODE,
    DEFAULT_DEADBAND,
    DEFAULT_DOOR_BEHAVIOR,
    DEFAULT_FAN_MAX_FLOW,
    DEFAULT_FAN_MODE,
    DEFAULT_HYSTERESIS,
    DEFAULT_MANUAL_OVERRIDE_PAUSES,
    DEFAULT_MAX_OUTDOOR_HUMIDITY,
    DEFAULT_NIGHT_AC_FAN_MODE,
    DEFAULT_NIGHT_END,
    DEFAULT_NIGHT_MAX_FAN_PCT,
    DEFAULT_NIGHT_START,
    DEFAULT_OCCUPANTS,
    DEFAULT_POWER_RESTORE_DELAY,
    DEFAULT_ROOM_VOLUME,
    DEFAULT_TARGET_TEMP,
    DEFAULT_TEMP_STEP,
    DEFAULT_WINDOW_CLOSE_DELAY,
    DEFAULT_WINDOW_OPEN_DELAY,
    DOMAIN,
    DOOR_BEHAVIOR_PAUSE,
    DOOR_BEHAVIOR_WIDER,
    FAN_MODE_REVERSE,
    FAN_MODE_SUPPLY,
)

CONF_AREA_ID = "area_id"


def _area_entity_ids(hass: HomeAssistant, area_id: str | None) -> list[str]:
    """Return all entity_ids assigned to area_id (directly or via device)."""
    if not area_id:
        return []
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    result: list[str] = []
    for entry in ent_reg.entities.values():
        if entry.disabled_by is not None:
            continue
        ent_area = entry.area_id
        if ent_area is None and entry.device_id:
            dev = dev_reg.async_get(entry.device_id)
            if dev:
                ent_area = dev.area_id
        if ent_area == area_id:
            result.append(entry.entity_id)
    return result


def _filtered_entities(
    hass: HomeAssistant,
    area_entities: list[str],
    domain: str,
    device_class: str | None = None,
) -> list[str] | None:
    """Filter area_entities by domain and optional device_class. Returns None if empty."""
    if not area_entities:
        return None
    matched: list[str] = []
    for eid in area_entities:
        if not eid.startswith(f"{domain}."):
            continue
        if device_class is not None:
            st = hass.states.get(eid)
            if st is None or st.attributes.get("device_class") != device_class:
                continue
        matched.append(eid)
    return matched or None


def _entity_sel(
    domain: str,
    include_entities: list[str] | None = None,
) -> selector.EntitySelector:
    cfg: dict[str, Any] = {"domain": domain}
    if include_entities:
        cfg["include_entities"] = include_entities
    return selector.EntitySelector(selector.EntitySelectorConfig(**cfg))


def _sensor_sel(
    device_class: str,
    include_entities: list[str] | None = None,
) -> selector.EntitySelector:
    cfg: dict[str, Any] = {"domain": "sensor", "device_class": device_class}
    if include_entities:
        cfg["include_entities"] = include_entities
    return selector.EntitySelector(selector.EntitySelectorConfig(**cfg))


def _select_sel(options: list[str], translation_key: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            translation_key=translation_key,
            mode=selector.SelectSelectorMode.LIST,
        )
    )


def _number_box(
    min_val: float,
    max_val: float,
    step: float = 1,
    unit: str | None = None,
) -> selector.NumberSelector:
    cfg: dict[str, Any] = {
        "min": min_val,
        "max": max_val,
        "step": step,
        "mode": selector.NumberSelectorMode.BOX,
    }
    if unit:
        cfg["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))


class RoomClimateConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Room Climate Controller."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._area_id: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Step 1: Select room (Area) from Home Assistant areas."""
        if user_input is not None:
            self._area_id = user_input[CONF_AREA_ID]
            area_reg = ar.async_get(self.hass)
            area = area_reg.async_get_area(self._area_id) if self._area_id else None
            self._data[CONF_AREA_ID] = self._area_id
            self._data[CONF_ROOM_NAME] = area.name if area else (self._area_id or "Room")
            return await self.async_step_devices()

        schema = vol.Schema(
            {
                vol.Required(CONF_AREA_ID): selector.AreaSelector(),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_devices(self, user_input: dict[str, Any] | None = None):
        """Step 2: Select room sensors (filtered by Area), outdoor sensors, AC & fan."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_physics()

        area_ents = _area_entity_ids(self.hass, self._area_id)

        room_temp_ents = _filtered_entities(self.hass, area_ents, "sensor", "temperature")
        room_hum_ents = _filtered_entities(self.hass, area_ents, "sensor", "humidity")
        room_ac_ents = _filtered_entities(self.hass, area_ents, "climate")
        room_fan_ents = _filtered_entities(self.hass, area_ents, "fan")
        room_bin_ents = _filtered_entities(self.hass, area_ents, "binary_sensor")
        room_co2_ents = _filtered_entities(self.hass, area_ents, "sensor", "carbon_dioxide")

        schema = vol.Schema(
            {
                vol.Required(CONF_ROOM_NAME, default=self._data.get(CONF_ROOM_NAME, "Спальня")): str,
                vol.Required(CONF_TEMP_SENSOR): _sensor_sel("temperature", room_temp_ents),
                vol.Optional(CONF_HUMIDITY_SENSOR): _sensor_sel("humidity", room_hum_ents),
                vol.Required(CONF_AC_ENTITY): _entity_sel("climate", room_ac_ents),
                vol.Required(CONF_FAN_ENTITY): _entity_sel("fan", room_fan_ents),
                vol.Optional(CONF_WINDOW_SENSOR): _entity_sel("binary_sensor", room_bin_ents),
                vol.Optional(CONF_DOOR_SENSOR): _entity_sel("binary_sensor", room_bin_ents),
                vol.Optional(CONF_CO2_SENSOR): _sensor_sel("carbon_dioxide", room_co2_ents),
                vol.Required(CONF_OUTDOOR_TEMP_SENSOR): _sensor_sel("temperature"),
                vol.Optional(CONF_OUTDOOR_HUMIDITY_SENSOR): _sensor_sel("humidity"),
                vol.Optional(CONF_WEATHER_ENTITY): _entity_sel("weather"),
                vol.Optional(CONF_POWER_SENSOR): _entity_sel("binary_sensor"),
            }
        )
        return self.async_show_form(step_id="devices", data_schema=schema)

    async def async_step_physics(self, user_input: dict[str, Any] | None = None):
        """Step 3: Room volume, airflow, and control tuning."""
        if user_input is not None:
            self._data.update(user_input)
            return self.async_create_entry(
                title=self._data[CONF_ROOM_NAME],
                data=self._data,
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_ROOM_VOLUME, default=DEFAULT_ROOM_VOLUME): _number_box(5, 500, 1, "m³"),
                vol.Required(CONF_FAN_MAX_FLOW, default=DEFAULT_FAN_MAX_FLOW): _number_box(5, 500, 1, "m³/h"),
                vol.Required(CONF_FAN_MODE, default=DEFAULT_FAN_MODE): _select_sel(
                    [FAN_MODE_SUPPLY, FAN_MODE_REVERSE], "fan_mode"
                ),
                vol.Required(CONF_OCCUPANTS, default=DEFAULT_OCCUPANTS): _number_box(0, 10, 1),
                vol.Required(CONF_TARGET_TEMP, default=DEFAULT_TARGET_TEMP): _number_box(15.0, 30.0, 0.5, "°C"),
                vol.Required(CONF_TEMP_STEP, default=DEFAULT_TEMP_STEP): _number_box(0.1, 2.0, 0.1, "°C"),
                vol.Required(CONF_NIGHT_MAX_FAN_PCT, default=DEFAULT_NIGHT_MAX_FAN_PCT): _number_box(
                    10, 100, 5, "%"
                ),
            }
        )
        return self.async_show_form(step_id="physics", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return RoomClimateOptionsFlow(config_entry)


class RoomClimateOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for Room Climate Controller."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry

    def _val(self, key: str, default: Any) -> Any:
        return self._entry.options.get(key, self._entry.data.get(key, default))

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        area_ents = _area_entity_ids(self.hass, self._entry.data.get(CONF_AREA_ID))
        room_bin_ents = _filtered_entities(self.hass, area_ents, "binary_sensor")
        room_co2_ents = _filtered_entities(self.hass, area_ents, "sensor", "carbon_dioxide")

        ac_entity = self._val(CONF_AC_ENTITY, None)
        ac_state = self.hass.states.get(ac_entity) if ac_entity else None
        raw_fan_modes = (
            ac_state.attributes.get("fan_modes")
            if ac_state and ac_state.attributes.get("fan_modes")
            else ["auto", "quiet", "low", "medium", "high"]
        )
        ac_fan_options = [str(m) for m in raw_fan_modes]
        for cur in (
            self._val(CONF_NIGHT_AC_FAN_MODE, DEFAULT_NIGHT_AC_FAN_MODE),
            self._val(CONF_DAY_AC_FAN_MODE, DEFAULT_DAY_AC_FAN_MODE),
        ):
            if cur and str(cur) not in ac_fan_options:
                ac_fan_options.append(str(cur))

        ac_fan_sel = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=ac_fan_options,
                mode=selector.SelectSelectorMode.DROPDOWN,
                custom_value=True,
            )
        )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_DOOR_SENSOR,
                    description={"suggested_value": self._val(CONF_DOOR_SENSOR, None)},
                ): _entity_sel("binary_sensor", room_bin_ents),
                vol.Optional(
                    CONF_CO2_SENSOR,
                    description={"suggested_value": self._val(CONF_CO2_SENSOR, None)},
                ): _sensor_sel("carbon_dioxide", room_co2_ents),
                vol.Optional(
                    CONF_WEATHER_ENTITY,
                    description={"suggested_value": self._val(CONF_WEATHER_ENTITY, None)},
                ): _entity_sel("weather"),
                vol.Optional(
                    CONF_POWER_SENSOR,
                    description={"suggested_value": self._val(CONF_POWER_SENSOR, None)},
                ): _entity_sel("binary_sensor"),
                vol.Required(
                    CONF_POWER_RESTORE_DELAY,
                    default=self._val(CONF_POWER_RESTORE_DELAY, DEFAULT_POWER_RESTORE_DELAY),
                ): _number_box(0, 600, 10, "s"),
                vol.Required(
                    CONF_ROOM_VOLUME, default=self._val(CONF_ROOM_VOLUME, DEFAULT_ROOM_VOLUME)
                ): _number_box(5, 500, 1, "m³"),
                vol.Required(
                    CONF_FAN_MAX_FLOW, default=self._val(CONF_FAN_MAX_FLOW, DEFAULT_FAN_MAX_FLOW)
                ): _number_box(5, 500, 1, "m³/h"),
                vol.Required(
                    CONF_FAN_MODE, default=self._val(CONF_FAN_MODE, DEFAULT_FAN_MODE)
                ): _select_sel([FAN_MODE_SUPPLY, FAN_MODE_REVERSE], "fan_mode"),
                vol.Required(
                    CONF_TEMP_STEP, default=self._val(CONF_TEMP_STEP, DEFAULT_TEMP_STEP)
                ): _number_box(0.1, 2.0, 0.1, "°C"),
                vol.Required(
                    CONF_DEADBAND, default=self._val(CONF_DEADBAND, DEFAULT_DEADBAND)
                ): _number_box(0.1, 3.0, 0.1, "°C"),
                vol.Required(
                    CONF_HYSTERESIS, default=self._val(CONF_HYSTERESIS, DEFAULT_HYSTERESIS)
                ): _number_box(0.1, 2.0, 0.1, "°C"),
                vol.Required(
                    CONF_WINDOW_OPEN_DELAY,
                    default=self._val(CONF_WINDOW_OPEN_DELAY, DEFAULT_WINDOW_OPEN_DELAY),
                ): _number_box(0, 600, 5, "s"),
                vol.Required(
                    CONF_WINDOW_CLOSE_DELAY,
                    default=self._val(CONF_WINDOW_CLOSE_DELAY, DEFAULT_WINDOW_CLOSE_DELAY),
                ): _number_box(0, 600, 5, "s"),
                vol.Required(
                    CONF_DOOR_BEHAVIOR,
                    default=self._val(CONF_DOOR_BEHAVIOR, DEFAULT_DOOR_BEHAVIOR),
                ): _select_sel([DOOR_BEHAVIOR_WIDER, DOOR_BEHAVIOR_PAUSE], "door_behavior"),
                vol.Required(
                    CONF_MAX_OUTDOOR_HUMIDITY,
                    default=self._val(CONF_MAX_OUTDOOR_HUMIDITY, DEFAULT_MAX_OUTDOOR_HUMIDITY),
                ): _number_box(30, 100, 1, "%"),
                vol.Required(
                    CONF_NIGHT_START, default=self._val(CONF_NIGHT_START, DEFAULT_NIGHT_START)
                ): str,
                vol.Required(
                    CONF_NIGHT_END, default=self._val(CONF_NIGHT_END, DEFAULT_NIGHT_END)
                ): str,
                vol.Required(
                    CONF_NIGHT_MAX_FAN_PCT,
                    default=self._val(CONF_NIGHT_MAX_FAN_PCT, DEFAULT_NIGHT_MAX_FAN_PCT),
                ): _number_box(10, 100, 5, "%"),
                vol.Required(
                    CONF_NIGHT_AC_FAN_MODE,
                    default=self._val(CONF_NIGHT_AC_FAN_MODE, DEFAULT_NIGHT_AC_FAN_MODE),
                ): ac_fan_sel,
                vol.Required(
                    CONF_DAY_AC_FAN_MODE,
                    default=self._val(CONF_DAY_AC_FAN_MODE, DEFAULT_DAY_AC_FAN_MODE),
                ): ac_fan_sel,
                vol.Required(
                    CONF_MANUAL_OVERRIDE_PAUSES,
                    default=self._val(CONF_MANUAL_OVERRIDE_PAUSES, DEFAULT_MANUAL_OVERRIDE_PAUSES),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
