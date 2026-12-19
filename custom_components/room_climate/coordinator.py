"""Coordinator for the Room Climate Controller integration."""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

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
    FAN_MODE_REVERSE,
    FAN_MODE_SUPPLY,
    MODE_COOL,
    MODE_HEAT,
    MODE_HEAT_COOL,
    MODE_OFF,
    STATUS_MANUAL_OVERRIDE,
    STATUS_OFF,
    UPDATE_INTERVAL_SECONDS,
)
from .engine import ClimateConfig, ClimateInput, ControlDecision, ControllerState, RoomClimateEngine

_LOGGER = logging.getLogger(__name__)


def _parse_hhmm(value: str) -> tuple[int, int]:
    parts = value.strip().split(":")
    return int(parts[0]), int(parts[1])


def _is_in_night_schedule(start_str: str, end_str: str, now: datetime) -> bool:
    try:
        sh, sm = _parse_hhmm(start_str)
        eh, em = _parse_hhmm(end_str)
    except (ValueError, IndexError):
        return False
    cur = now.hour * 60 + now.minute
    start = sh * 60 + sm
    end = eh * 60 + em
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end


class RoomClimateCoordinator(DataUpdateCoordinator[ControlDecision]):
    """Coordinates sensors, control engine, and AC/recuperator commands."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.room_name: str = self._cfg(CONF_ROOM_NAME, "Room")
        self.engine = RoomClimateEngine()
        self.engine_state = ControllerState()

        self.active: bool = False
        self.hvac_mode: str = MODE_HEAT_COOL
        self.last_active_mode: str = MODE_HEAT_COOL
        self.target_temp: float = float(self._cfg(CONF_TARGET_TEMP, DEFAULT_TARGET_TEMP))
        self.occupants: int = int(self._cfg(CONF_OCCUPANTS, DEFAULT_OCCUPANTS))
        self.night_mode_override: bool | None = None
        self.manual_override: bool = False
        self._pending_turn_off: bool = False
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}_{entry.entry_id}_state"
        )
        self._ac_was_unavailable: bool = False
        self._fan_was_unavailable: bool = False
        self._needs_ac_resync: bool = False
        self._needs_fan_resync: bool = False
        self._applying_commands: bool = False
        self._last_ac_command_ts: float = 0.0
        self._last_fan_command_ts: float = 0.0
        self.outdoor_source: str = "sensor"

        self._unsub_listeners: list[Any] = []

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )

        # React quickly to window/door/power state changes
        watched = [
            e
            for e in (
                self._cfg(CONF_WINDOW_SENSOR),
                self._cfg(CONF_DOOR_SENSOR),
                self._cfg(CONF_POWER_SENSOR),
            )
            if e
        ]
        if watched:
            self._unsub_listeners.append(
                async_track_state_change_event(hass, watched, self._on_contact_change)
            )

        # Watch dependent AC and recuperator entities for manual intervention
        controlled = [
            e
            for e in (
                self._cfg(CONF_AC_ENTITY),
                self._cfg(CONF_FAN_ENTITY),
            )
            if e
        ]
        if controlled:
            self._unsub_listeners.append(
                async_track_state_change_event(hass, controlled, self._on_device_change)
            )

    def _cfg(self, key: str, default: Any = None) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        return self.entry.data.get(key, default)

    async def async_load_state(self) -> None:
        """Restore persisted runtime state before first refresh."""
        data = await self._store.async_load()
        if not isinstance(data, dict):
            return
        if "active" in data:
            self.active = bool(data["active"])
        if data.get("hvac_mode") in (MODE_OFF, MODE_HEAT_COOL, MODE_COOL, MODE_HEAT):
            self.hvac_mode = str(data["hvac_mode"])
        if data.get("last_active_mode") in (MODE_HEAT_COOL, MODE_COOL, MODE_HEAT):
            self.last_active_mode = str(data["last_active_mode"])
        if "target_temp" in data:
            try:
                self.target_temp = round(max(15.0, min(30.0, float(data["target_temp"]))), 1)
            except (ValueError, TypeError):
                pass
        if "occupants" in data:
            try:
                self.occupants = max(0, min(10, int(data["occupants"])))
            except (ValueError, TypeError):
                pass
        if "night_mode_override" in data:
            val = data["night_mode_override"]
            self.night_mode_override = bool(val) if val is not None else None
        if "manual_override" in data:
            self.manual_override = bool(data["manual_override"])

    async def async_save_state(self) -> None:
        """Persist runtime state so it survives HA restarts and option reloads."""
        await self._store.async_save(
            {
                "active": self.active,
                "hvac_mode": self.hvac_mode,
                "last_active_mode": self.last_active_mode,
                "target_temp": self.target_temp,
                "occupants": self.occupants,
                "night_mode_override": self.night_mode_override,
                "manual_override": self.manual_override,
            }
        )

    @callback
    def async_cleanup(self) -> None:
        """Unsubscribe listeners."""
        for unsub in self._unsub_listeners:
            unsub()
        self._unsub_listeners.clear()

    @callback
    def _on_contact_change(self, _event: Event) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    @callback
    def _on_device_change(self, event: Event) -> None:
        """Detect manual changes on AC or recuperator and turn off smart climate."""
        if not self.active or self._applying_commands:
            return

        entity_id = event.data.get("entity_id")
        ac_entity = self._cfg(CONF_AC_ENTITY)
        fan_entity = self._cfg(CONF_FAN_ENTITY)
        now = time.monotonic()

        if entity_id == ac_entity and (now - self._last_ac_command_ts < 4.0):
            return
        if entity_id == fan_entity and (now - self._last_fan_command_ts < 4.0):
            return

        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            if entity_id == ac_entity:
                self._ac_was_unavailable = True
            elif entity_id == fan_entity:
                self._fan_was_unavailable = True
            return

        if old_state is None or old_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            # Device recovered from unavailable -> resync that device instead of turning off
            if entity_id == ac_entity:
                self._ac_was_unavailable = False
                self._needs_ac_resync = True
            elif entity_id == fan_entity:
                self._fan_was_unavailable = False
                self._needs_fan_resync = True
            self.hass.async_create_task(self.async_request_refresh())
            return

        if self._check_manual_override(target_entity=entity_id):
            self._turn_off_due_to_manual_override()

    def _turn_off_due_to_manual_override(self) -> ControlDecision:
        """Turn off smart climate mode without altering AC or recuperator state."""
        _LOGGER.info(
            "Room Climate (%s): manual change detected on dependent device, turning off smart climate",
            self.room_name,
        )
        self.active = False
        self.manual_override = True
        self.engine_state.integral_offset = 0.0
        self.engine_state.active_thermal_mode = None
        self.engine_state.last_ac_mode = None
        self.engine_state.last_ac_temp = None
        self.engine_state.last_fan_pct = None
        self.engine_state.last_fan_preset = None
        decision = ControlDecision(
            status=STATUS_MANUAL_OVERRIDE,
            ac_hvac_mode=MODE_OFF,
            ac_target_temp=None,
            ac_fan_mode=None,
            fan_percentage=0,
            required_flow_m3h=0.0,
            min_fan_pct=0,
            free_cooling_available=False,
            error_c=None,
            reason="Turned off due to manual change on AC or recuperator",
        )
        self.async_set_updated_data(decision)
        self.hass.async_create_task(self.async_save_state())
        return decision

    def _read_float(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    def _read_bool(self, entity_id: str | None) -> bool:
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        if state is None:
            return False
        return state.state == STATE_ON

    def _get_weather_state(self) -> Any | None:
        """Return configured weather entity state, or first available weather.* entity."""
        weather_entity = self._cfg(CONF_WEATHER_ENTITY)
        if weather_entity:
            st = self.hass.states.get(weather_entity)
            if st is not None and st.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
                return st
            return None
        async_all = getattr(self.hass.states, "async_all", None)
        if callable(async_all):
            for st in async_all("weather"):
                if st.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
                    return st
        return None

    def _read_outdoor_climate(self) -> tuple[float | None, float | None, str]:
        """Read outdoor temp/humidity from sensor, falling back to weather entity."""
        temp = self._read_float(self._cfg(CONF_OUTDOOR_TEMP_SENSOR))
        hum = self._read_float(self._cfg(CONF_OUTDOOR_HUMIDITY_SENSOR))
        source = "sensor" if temp is not None else "none"

        if temp is None or hum is None:
            weather_st = self._get_weather_state()
            if weather_st is not None:
                if temp is None:
                    w_temp = weather_st.attributes.get("temperature")
                    if w_temp is not None:
                        try:
                            temp = float(w_temp)
                            source = f"weather ({weather_st.entity_id})" if hasattr(weather_st, "entity_id") else "weather"
                        except (ValueError, TypeError):
                            pass
                if hum is None:
                    w_hum = weather_st.attributes.get("humidity")
                    if w_hum is not None:
                        try:
                            hum = float(w_hum)
                        except (ValueError, TypeError):
                            pass

        return temp, hum, source

    @property
    def is_night_mode(self) -> bool:
        if self.night_mode_override is not None:
            return self.night_mode_override
        return _is_in_night_schedule(
            str(self._cfg(CONF_NIGHT_START, DEFAULT_NIGHT_START)),
            str(self._cfg(CONF_NIGHT_END, DEFAULT_NIGHT_END)),
            datetime.now(),
        )

    @property
    def temp_step(self) -> float:
        return float(self._cfg(CONF_TEMP_STEP, DEFAULT_TEMP_STEP))

    def _build_config(self) -> ClimateConfig:
        return ClimateConfig(
            room_volume=float(self._cfg(CONF_ROOM_VOLUME, DEFAULT_ROOM_VOLUME)),
            fan_max_flow=float(self._cfg(CONF_FAN_MAX_FLOW, DEFAULT_FAN_MAX_FLOW)),
            fan_mode=str(self._cfg(CONF_FAN_MODE, DEFAULT_FAN_MODE)),
            deadband=float(self._cfg(CONF_DEADBAND, DEFAULT_DEADBAND)),
            hysteresis=float(self._cfg(CONF_HYSTERESIS, DEFAULT_HYSTERESIS)),
            window_open_delay=int(self._cfg(CONF_WINDOW_OPEN_DELAY, DEFAULT_WINDOW_OPEN_DELAY)),
            window_close_delay=int(self._cfg(CONF_WINDOW_CLOSE_DELAY, DEFAULT_WINDOW_CLOSE_DELAY)),
            door_behavior=str(self._cfg(CONF_DOOR_BEHAVIOR, DEFAULT_DOOR_BEHAVIOR)),
            max_outdoor_humidity=float(
                self._cfg(CONF_MAX_OUTDOOR_HUMIDITY, DEFAULT_MAX_OUTDOOR_HUMIDITY)
            ),
            night_max_fan_pct=int(self._cfg(CONF_NIGHT_MAX_FAN_PCT, DEFAULT_NIGHT_MAX_FAN_PCT)),
            night_ac_fan_mode=str(self._cfg(CONF_NIGHT_AC_FAN_MODE, DEFAULT_NIGHT_AC_FAN_MODE)),
            day_ac_fan_mode=str(self._cfg(CONF_DAY_AC_FAN_MODE, DEFAULT_DAY_AC_FAN_MODE)),
            power_restore_delay=int(
                self._cfg(CONF_POWER_RESTORE_DELAY, DEFAULT_POWER_RESTORE_DELAY)
            ),
        )

    def _is_power_available(self) -> bool:
        power_entity = self._cfg(CONF_POWER_SENSOR)
        if not power_entity:
            return True
        state = self.hass.states.get(power_entity)
        if state is None:
            return True
        return state.state == STATE_ON

    def _check_manual_override(self, target_entity: str | None = None) -> bool:
        if not self._is_power_available() or self.engine_state.power_paused:
            return False
        if not self._cfg(CONF_MANUAL_OVERRIDE_PAUSES, DEFAULT_MANUAL_OVERRIDE_PAUSES):
            return False
        if not self.active or self.hvac_mode == MODE_OFF:
            return False
        if self._applying_commands or self.engine_state.needs_device_resync:
            return False

        now = time.monotonic()
        ac_entity = self._cfg(CONF_AC_ENTITY)
        fan_entity = self._cfg(CONF_FAN_ENTITY)

        # Check AC independently (an unavailable recuperator must not block AC detection)
        if ac_entity and (target_entity is None or target_entity == ac_entity):
            ac_state = self.hass.states.get(ac_entity)
            if ac_state is None or ac_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                self._ac_was_unavailable = True
            elif self._ac_was_unavailable:
                self._ac_was_unavailable = False
                self._needs_ac_resync = True
            elif (
                not self._needs_ac_resync
                and (now - self._last_ac_command_ts >= 4.0)
                and self.engine_state.last_ac_mode is not None
            ):
                if ac_state.state != self.engine_state.last_ac_mode:
                    return True
                if (
                    self.engine_state.last_ac_mode in (MODE_COOL, MODE_HEAT)
                    and self.engine_state.last_ac_temp is not None
                ):
                    cur_temp = ac_state.attributes.get("temperature")
                    if cur_temp is not None:
                        try:
                            if abs(float(cur_temp) - self.engine_state.last_ac_temp) >= 0.5:
                                return True
                        except (ValueError, TypeError):
                            pass

        # Check recuperator independently (an unavailable AC must not block fan detection)
        if fan_entity and (target_entity is None or target_entity == fan_entity):
            fan_state = self.hass.states.get(fan_entity)
            if fan_state is None or fan_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                self._fan_was_unavailable = True
            elif self._fan_was_unavailable:
                self._fan_was_unavailable = False
                self._needs_fan_resync = True
            elif (
                not self._needs_fan_resync
                and (now - self._last_fan_command_ts >= 4.0)
                and self.engine_state.last_fan_pct is not None
            ):
                expected_on = self.engine_state.last_fan_pct > 0
                is_on = fan_state.state == STATE_ON
                if expected_on != is_on:
                    return True
                cur_pct = int(fan_state.attributes.get("percentage") or 0)
                step = fan_state.attributes.get("percentage_step")
                expected_pct = float(self.engine_state.last_fan_pct)
                tolerance = 10.0
                if step:
                    try:
                        step_f = float(step)
                        if step_f > 0:
                            expected_pct = (
                                min(100.0, math.ceil(expected_pct / step_f) * step_f)
                                if expected_on
                                else 0.0
                            )
                            tolerance = max(10.0, step_f * 0.4)
                    except (ValueError, TypeError):
                        pass
                if abs(cur_pct - expected_pct) > tolerance:
                    return True
                if is_on and self.engine_state.last_fan_preset is not None:
                    cur_preset = fan_state.attributes.get("preset_mode")
                    if cur_preset is not None and cur_preset != self.engine_state.last_fan_preset:
                        return True
        return False

    async def _apply_decision(self, decision: ControlDecision) -> None:
        ac_entity = self._cfg(CONF_AC_ENTITY)
        fan_entity = self._cfg(CONF_FAN_ENTITY)

        force_ac = self.engine_state.needs_device_resync or self._needs_ac_resync
        force_fan = self.engine_state.needs_device_resync or self._needs_fan_resync
        desired_preset: str | None = None
        sent_ac = False
        sent_fan = False
        self._applying_commands = True
        try:
            # Apply AC commands on change or forced recovery resync
            ac_state = self.hass.states.get(ac_entity) if ac_entity else None
            if ac_entity and ac_state and ac_state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                cur_mode = ac_state.state
                cur_temp = ac_state.attributes.get("temperature")
                cur_fan = ac_state.attributes.get("fan_mode")
                supported_fans = ac_state.attributes.get("fan_modes") or []

                if force_ac or cur_mode != decision.ac_hvac_mode:
                    sent_ac = True
                    await self.hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": ac_entity, "hvac_mode": decision.ac_hvac_mode},
                        blocking=True,
                    )

                if (
                    decision.ac_hvac_mode in (MODE_COOL, MODE_HEAT)
                    and decision.ac_target_temp is not None
                    and (force_ac or cur_temp != decision.ac_target_temp)
                ):
                    sent_ac = True
                    await self.hass.services.async_call(
                        "climate",
                        "set_temperature",
                        {"entity_id": ac_entity, "temperature": decision.ac_target_temp},
                        blocking=True,
                    )

                if (
                    decision.ac_fan_mode
                    and decision.ac_hvac_mode != MODE_OFF
                    and decision.ac_fan_mode in supported_fans
                    and (force_ac or cur_fan != decision.ac_fan_mode)
                ):
                    sent_ac = True
                    await self.hass.services.async_call(
                        "climate",
                        "set_fan_mode",
                        {"entity_id": ac_entity, "fan_mode": decision.ac_fan_mode},
                        blocking=True,
                    )
                if force_ac and decision.status != "paused_power":
                    self._needs_ac_resync = False

            # Apply recuperator fan commands on change or forced recovery resync
            fan_state = self.hass.states.get(fan_entity) if fan_entity else None
            if fan_entity and fan_state and fan_state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                cur_pct = int(fan_state.attributes.get("percentage") or 0)
                if decision.fan_percentage <= 0:
                    if force_fan or fan_state.state == STATE_ON:
                        sent_fan = True
                        await self.hass.services.async_call(
                            "fan",
                            "turn_off",
                            {"entity_id": fan_entity},
                            blocking=True,
                        )
                else:
                    if (
                        force_fan
                        or abs(cur_pct - decision.fan_percentage) >= 5
                        or fan_state.state != STATE_ON
                    ):
                        sent_fan = True
                        await self.hass.services.async_call(
                            "fan",
                            "set_percentage",
                            {"entity_id": fan_entity, "percentage": decision.fan_percentage},
                            blocking=True,
                        )

                    # Enforce configured recuperator mode (e.g., Ventoxx "intake" vs "recuperation")
                    supported_presets = fan_state.attributes.get("preset_modes") or []
                    cur_preset = fan_state.attributes.get("preset_mode")
                    configured_mode = str(self._cfg(CONF_FAN_MODE, DEFAULT_FAN_MODE))
                    candidates = (
                        ("intake", "supply", "supply_only")
                        if configured_mode == FAN_MODE_SUPPLY
                        else ("recuperation", "reverse", "heat_recovery")
                    )
                    desired_preset = next((p for p in candidates if p in supported_presets), None)
                    if desired_preset and (force_fan or cur_preset != desired_preset):
                        sent_fan = True
                        await self.hass.services.async_call(
                            "fan",
                            "set_preset_mode",
                            {"entity_id": fan_entity, "preset_mode": desired_preset},
                            blocking=True,
                        )
                if force_fan and decision.status != "paused_power":
                    self._needs_fan_resync = False
        finally:
            now = time.monotonic()
            if sent_ac:
                self._last_ac_command_ts = now
            if sent_fan:
                self._last_fan_command_ts = now
            self._applying_commands = False

        if self.engine_state.needs_device_resync and decision.status != "paused_power":
            self.engine_state.needs_device_resync = False

        self.engine_state.last_ac_mode = decision.ac_hvac_mode
        self.engine_state.last_ac_temp = decision.ac_target_temp
        self.engine_state.last_fan_pct = decision.fan_percentage
        self.engine_state.last_fan_preset = desired_preset if decision.fan_percentage > 0 else None

    async def _async_update_data(self) -> ControlDecision:
        cfg = self._build_config()

        if not self.active:
            if self._pending_turn_off:
                self._pending_turn_off = False
                decision = ControlDecision(
                    status=STATUS_OFF,
                    ac_hvac_mode=MODE_OFF,
                    ac_target_temp=None,
                    ac_fan_mode=None,
                    fan_percentage=0,
                    required_flow_m3h=0.0,
                    min_fan_pct=0,
                    free_cooling_available=False,
                    error_c=None,
                    reason="Mode is turned off",
                )
                await self._apply_decision(decision)
                return decision

            if self.manual_override:
                return ControlDecision(
                    status=STATUS_MANUAL_OVERRIDE,
                    ac_hvac_mode=MODE_OFF,
                    ac_target_temp=None,
                    ac_fan_mode=None,
                    fan_percentage=0,
                    required_flow_m3h=0.0,
                    min_fan_pct=0,
                    free_cooling_available=False,
                    error_c=None,
                    reason="Turned off due to manual change on AC or recuperator",
                )

            return ControlDecision(
                status=STATUS_OFF,
                ac_hvac_mode=MODE_OFF,
                ac_target_temp=None,
                ac_fan_mode=None,
                fan_percentage=0,
                required_flow_m3h=0.0,
                min_fan_pct=0,
                free_cooling_available=False,
                error_c=None,
                reason="Mode is turned off",
            )

        effective_mode = self.hvac_mode

        if self._check_manual_override():
            return self._turn_off_due_to_manual_override()

        ac_state = self.hass.states.get(self._cfg(CONF_AC_ENTITY))
        ac_min = float(ac_state.attributes.get("min_temp", 16.0)) if ac_state else 16.0
        ac_max = float(ac_state.attributes.get("max_temp", 30.0)) if ac_state else 30.0
        ac_step = float(ac_state.attributes.get("target_temp_step", 1.0)) if ac_state else 1.0
        ac_modes = ac_state.attributes.get("hvac_modes", []) if ac_state else []

        outdoor_temp, outdoor_humidity, self.outdoor_source = self._read_outdoor_climate()

        inp = ClimateInput(
            room_temp=self._read_float(self._cfg(CONF_TEMP_SENSOR)),
            room_humidity=self._read_float(self._cfg(CONF_HUMIDITY_SENSOR)),
            outdoor_temp=outdoor_temp,
            outdoor_humidity=outdoor_humidity,
            window_open=self._read_bool(self._cfg(CONF_WINDOW_SENSOR)),
            door_open=self._read_bool(self._cfg(CONF_DOOR_SENSOR)),
            co2_ppm=self._read_float(self._cfg(CONF_CO2_SENSOR)),
            occupants=self.occupants,
            target_temp=self.target_temp,
            hvac_mode=effective_mode,
            night_mode=self.is_night_mode,
            now_ts=time.monotonic(),
            power_available=self._is_power_available(),
            ac_min_temp=ac_min,
            ac_max_temp=ac_max,
            ac_temp_step=ac_step,
            ac_supports_fan_only="fan_only" in ac_modes,
        )

        decision = self.engine.evaluate(cfg, inp, self.engine_state)
        await self._apply_decision(decision)
        return decision

    async def async_set_active(self, active: bool) -> None:
        was_active = self.active
        self.active = active
        self.manual_override = False
        if active:
            self._pending_turn_off = False
            if self.hvac_mode == MODE_OFF:
                self.hvac_mode = self.last_active_mode
        else:
            self._pending_turn_off = was_active
            self.engine_state.last_ac_mode = None
            self.engine_state.last_ac_temp = None
            self.engine_state.last_fan_pct = None
            self.engine_state.last_fan_preset = None
        await self.async_save_state()
        await self.async_request_refresh()

    async def async_set_hvac_mode(self, mode: str) -> None:
        was_active = self.active
        self.manual_override = False
        if mode == MODE_OFF:
            self.active = False
            self._pending_turn_off = was_active
            self.engine_state.last_ac_mode = None
            self.engine_state.last_ac_temp = None
            self.engine_state.last_fan_pct = None
            self.engine_state.last_fan_preset = None
        else:
            self.active = True
            self._pending_turn_off = False
            self.hvac_mode = mode
            self.last_active_mode = mode
        await self.async_save_state()
        await self.async_request_refresh()

    async def async_set_target_temp(self, temp: float) -> None:
        self.target_temp = round(max(15.0, min(30.0, temp)), 1)
        await self.async_save_state()
        await self.async_request_refresh()

    async def async_step_temp(self, direction: int) -> None:
        await self.async_set_target_temp(self.target_temp + direction * self.temp_step)

    async def async_set_occupants(self, count: int) -> None:
        self.occupants = max(0, min(10, int(count)))
        await self.async_save_state()
        await self.async_request_refresh()

    async def async_set_night_mode(self, enabled: bool | None) -> None:
        self.night_mode_override = enabled
        await self.async_save_state()
        await self.async_request_refresh()
