"""Coordinator for the Room Climate Controller integration."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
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

        self.active: bool = True
        self.hvac_mode: str = MODE_HEAT_COOL
        self.last_active_mode: str = MODE_HEAT_COOL
        self.target_temp: float = float(self._cfg(CONF_TARGET_TEMP, DEFAULT_TARGET_TEMP))
        self.occupants: int = int(self._cfg(CONF_OCCUPANTS, DEFAULT_OCCUPANTS))
        self.night_mode_override: bool | None = None
        self.manual_override: bool = False
        self._devices_were_unavailable: bool = False

        self._unsub_listeners: list[Any] = []

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )

        # React quickly to window/door state changes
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

    def _cfg(self, key: str, default: Any = None) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        return self.entry.data.get(key, default)

    @callback
    def async_cleanup(self) -> None:
        """Unsubscribe listeners."""
        for unsub in self._unsub_listeners:
            unsub()
        self._unsub_listeners.clear()

    @callback
    def _on_contact_change(self, _event: Event) -> None:
        self.hass.async_create_task(self.async_request_refresh())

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

    def _check_manual_override(self) -> bool:
        if not self._is_power_available() or self.engine_state.power_paused:
            return False
        if not self._cfg(CONF_MANUAL_OVERRIDE_PAUSES, DEFAULT_MANUAL_OVERRIDE_PAUSES):
            return False
        if not self.active or self.hvac_mode == MODE_OFF:
            return False
        if self.engine_state.last_ac_mode is None or self.engine_state.needs_device_resync:
            return False

        ac_state = self.hass.states.get(self._cfg(CONF_AC_ENTITY))
        fan_state = self.hass.states.get(self._cfg(CONF_FAN_ENTITY))
        if (ac_state and ac_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)) or (
            fan_state and fan_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ):
            self._devices_were_unavailable = True
            return False

        if self._devices_were_unavailable:
            self._devices_were_unavailable = False
            self.engine_state.needs_device_resync = True
            return False

        if ac_state and ac_state.state != self.engine_state.last_ac_mode:
            return True

        if fan_state:
            cur_pct = int(fan_state.attributes.get("percentage") or 0)
            if (
                self.engine_state.last_fan_pct is not None
                and abs(cur_pct - self.engine_state.last_fan_pct) > 10
            ):
                return True
        return False

    async def _apply_decision(self, decision: ControlDecision) -> None:
        ac_entity = self._cfg(CONF_AC_ENTITY)
        fan_entity = self._cfg(CONF_FAN_ENTITY)

        force_resync = self.engine_state.needs_device_resync

        # Apply AC commands on change or forced power-recovery resync
        ac_state = self.hass.states.get(ac_entity) if ac_entity else None
        if ac_entity and ac_state and ac_state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            cur_mode = ac_state.state
            cur_temp = ac_state.attributes.get("temperature")
            cur_fan = ac_state.attributes.get("fan_mode")
            supported_fans = ac_state.attributes.get("fan_modes") or []

            if force_resync or cur_mode != decision.ac_hvac_mode:
                await self.hass.services.async_call(
                    "climate",
                    "set_hvac_mode",
                    {"entity_id": ac_entity, "hvac_mode": decision.ac_hvac_mode},
                    blocking=True,
                )

            if (
                decision.ac_hvac_mode in (MODE_COOL, MODE_HEAT)
                and decision.ac_target_temp is not None
                and (force_resync or cur_temp != decision.ac_target_temp)
            ):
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
                and (force_resync or cur_fan != decision.ac_fan_mode)
            ):
                await self.hass.services.async_call(
                    "climate",
                    "set_fan_mode",
                    {"entity_id": ac_entity, "fan_mode": decision.ac_fan_mode},
                    blocking=True,
                )

        # Apply recuperator fan commands on change or forced power-recovery resync
        fan_state = self.hass.states.get(fan_entity) if fan_entity else None
        if fan_entity and fan_state and fan_state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            cur_pct = int(fan_state.attributes.get("percentage") or 0)
            if decision.fan_percentage <= 0:
                if force_resync or fan_state.state == STATE_ON:
                    await self.hass.services.async_call(
                        "fan",
                        "turn_off",
                        {"entity_id": fan_entity},
                        blocking=True,
                    )
            else:
                if (
                    force_resync
                    or abs(cur_pct - decision.fan_percentage) >= 5
                    or fan_state.state != STATE_ON
                ):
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
                if desired_preset and (force_resync or cur_preset != desired_preset):
                    await self.hass.services.async_call(
                        "fan",
                        "set_preset_mode",
                        {"entity_id": fan_entity, "preset_mode": desired_preset},
                        blocking=True,
                    )

        if force_resync and decision.status != "paused_power":
            self.engine_state.needs_device_resync = False

        self.engine_state.last_ac_mode = decision.ac_hvac_mode
        self.engine_state.last_ac_temp = decision.ac_target_temp
        self.engine_state.last_fan_pct = decision.fan_percentage

    async def _async_update_data(self) -> ControlDecision:
        cfg = self._build_config()
        effective_mode = self.hvac_mode if self.active else MODE_OFF

        if self.manual_override and effective_mode != MODE_OFF:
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
                reason="Paused due to manual device override",
            )

        if self._check_manual_override():
            self.manual_override = True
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
                reason="Manual change detected on AC or recuperator",
            )

        ac_state = self.hass.states.get(self._cfg(CONF_AC_ENTITY))
        ac_min = float(ac_state.attributes.get("min_temp", 16.0)) if ac_state else 16.0
        ac_max = float(ac_state.attributes.get("max_temp", 30.0)) if ac_state else 30.0
        ac_step = float(ac_state.attributes.get("target_temp_step", 1.0)) if ac_state else 1.0
        ac_modes = ac_state.attributes.get("hvac_modes", []) if ac_state else []

        inp = ClimateInput(
            room_temp=self._read_float(self._cfg(CONF_TEMP_SENSOR)),
            room_humidity=self._read_float(self._cfg(CONF_HUMIDITY_SENSOR)),
            outdoor_temp=self._read_float(self._cfg(CONF_OUTDOOR_TEMP_SENSOR)),
            outdoor_humidity=self._read_float(self._cfg(CONF_OUTDOOR_HUMIDITY_SENSOR)),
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
        self.active = active
        self.manual_override = False
        if active and self.hvac_mode == MODE_OFF:
            self.hvac_mode = self.last_active_mode
        if not active:
            self.engine_state.last_ac_mode = None
            self.engine_state.last_fan_pct = None
        await self.async_request_refresh()

    async def async_set_hvac_mode(self, mode: str) -> None:
        self.manual_override = False
        if mode == MODE_OFF:
            self.active = False
        else:
            self.active = True
            self.hvac_mode = mode
            self.last_active_mode = mode
        await self.async_request_refresh()

    async def async_set_target_temp(self, temp: float) -> None:
        self.target_temp = round(max(15.0, min(30.0, temp)), 1)
        await self.async_request_refresh()

    async def async_step_temp(self, direction: int) -> None:
        await self.async_set_target_temp(self.target_temp + direction * self.temp_step)

    async def async_set_occupants(self, count: int) -> None:
        self.occupants = max(0, min(10, int(count)))
        await self.async_request_refresh()

    async def async_set_night_mode(self, enabled: bool | None) -> None:
        self.night_mode_override = enabled
        await self.async_request_refresh()
