"""Pure-Python climate & ventilation control engine for Room Climate Controller."""

from __future__ import annotations

from dataclasses import dataclass

from .const import (
    CO2_MAX_PPM,
    CO2_TARGET_PPM,
    DEFAULT_DAY_AC_FAN_MODE,
    DEFAULT_DEADBAND,
    DEFAULT_DOOR_BEHAVIOR,
    DEFAULT_FAN_MAX_FLOW,
    DEFAULT_FAN_MODE,
    DEFAULT_HYSTERESIS,
    DEFAULT_MAX_OUTDOOR_HUMIDITY,
    DEFAULT_NIGHT_AC_FAN_MODE,
    DEFAULT_NIGHT_MAX_FAN_PCT,
    DEFAULT_POWER_RESTORE_DELAY,
    DEFAULT_ROOM_VOLUME,
    DEFAULT_WINDOW_CLOSE_DELAY,
    DEFAULT_WINDOW_OPEN_DELAY,
    DOOR_BEHAVIOR_PAUSE,
    EMPTY_ROOM_ACH,
    FAN_MODE_SUPPLY,
    FRESH_AIR_PER_PERSON_M3H,
    MODE_COOL,
    MODE_HEAT,
    MODE_HEAT_COOL,
    MODE_OFF,
    STATUS_AC_COOLING,
    STATUS_AC_HEATING,
    STATUS_FREE_COOLING,
    STATUS_FREE_HEATING,
    STATUS_IDLE,
    STATUS_OFF,
    STATUS_PAUSED_DOOR,
    STATUS_PAUSED_POWER,
    STATUS_PAUSED_WINDOW,
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _round_to_step(value: float, step: float) -> float:
    if step <= 0:
        return round(value, 1)
    return round(round(value / step) * step, 2)


@dataclass(slots=True)
class ClimateConfig:
    """Static & option-level configuration for a room."""

    room_volume: float = DEFAULT_ROOM_VOLUME
    fan_max_flow: float = DEFAULT_FAN_MAX_FLOW
    fan_mode: str = DEFAULT_FAN_MODE
    deadband: float = DEFAULT_DEADBAND
    hysteresis: float = DEFAULT_HYSTERESIS
    window_open_delay: int = DEFAULT_WINDOW_OPEN_DELAY
    window_close_delay: int = DEFAULT_WINDOW_CLOSE_DELAY
    door_behavior: str = DEFAULT_DOOR_BEHAVIOR
    max_outdoor_humidity: float = DEFAULT_MAX_OUTDOOR_HUMIDITY
    night_max_fan_pct: int = DEFAULT_NIGHT_MAX_FAN_PCT
    night_ac_fan_mode: str = DEFAULT_NIGHT_AC_FAN_MODE
    day_ac_fan_mode: str = DEFAULT_DAY_AC_FAN_MODE
    power_restore_delay: int = DEFAULT_POWER_RESTORE_DELAY


@dataclass(slots=True)
class ClimateInput:
    """Instantaneous sensor and user inputs for one control tick."""

    room_temp: float | None
    room_humidity: float | None
    outdoor_temp: float | None
    outdoor_humidity: float | None
    window_open: bool
    door_open: bool
    co2_ppm: float | None
    occupants: int
    target_temp: float
    hvac_mode: str
    night_mode: bool
    now_ts: float
    power_available: bool = True
    ac_min_temp: float = 16.0
    ac_max_temp: float = 30.0
    ac_temp_step: float = 1.0
    ac_supports_fan_only: bool = True


@dataclass(slots=True)
class ControllerState:
    """Mutable state carried between control ticks."""

    integral_offset: float = 0.0
    active_thermal_mode: str | None = None  # "cool" | "heat" | None
    window_opened_at: float | None = None
    window_closed_at: float | None = None
    window_paused: bool = False
    power_restored_at: float | None = None
    power_paused: bool = False
    needs_device_resync: bool = False
    last_tick_ts: float | None = None
    last_ac_mode: str | None = None
    last_ac_temp: float | None = None
    last_fan_pct: int | None = None
    last_fan_preset: str | None = None


@dataclass(slots=True)
class ControlDecision:
    """Output commands and diagnostics for one control tick."""

    status: str
    ac_hvac_mode: str
    ac_target_temp: float | None
    ac_fan_mode: str | None
    fan_percentage: int
    required_flow_m3h: float
    min_fan_pct: int
    free_cooling_available: bool
    error_c: float | None
    reason: str


class RoomClimateEngine:
    """Stateless-logic evaluator operating on ControllerState."""

    @staticmethod
    def _update_power_pause(
        cfg: ClimateConfig,
        inp: ClimateInput,
        state: ControllerState,
    ) -> bool:
        """Pause during power outage and wait for stable power before resuming."""
        if not inp.power_available:
            state.power_paused = True
            state.power_restored_at = None
            state.needs_device_resync = True
            return True

        if state.power_paused:
            if state.power_restored_at is None:
                state.power_restored_at = inp.now_ts
            if inp.now_ts - state.power_restored_at >= cfg.power_restore_delay:
                state.power_paused = False
                state.power_restored_at = None
                state.needs_device_resync = True
                return False
            return True
        return False

    @staticmethod
    def _update_window_pause(
        cfg: ClimateConfig,
        inp: ClimateInput,
        state: ControllerState,
    ) -> bool:
        """Debounce window open/close events."""
        if inp.window_open:
            state.window_closed_at = None
            if state.window_opened_at is None:
                state.window_opened_at = inp.now_ts
            if inp.now_ts - state.window_opened_at >= cfg.window_open_delay:
                state.window_paused = True
        else:
            state.window_opened_at = None
            if state.window_paused:
                if state.window_closed_at is None:
                    state.window_closed_at = inp.now_ts
                if inp.now_ts - state.window_closed_at >= cfg.window_close_delay:
                    state.window_paused = False
        return state.window_paused

    @staticmethod
    def _compute_ventilation(
        cfg: ClimateConfig,
        inp: ClimateInput,
    ) -> tuple[float, int]:
        """Compute required fresh air (m3/h) and minimum fan percentage."""
        if inp.door_open:
            # Air mixes with apartment; reduce recuperator to minimum.
            return 0.0, 0

        if inp.occupants > 0:
            needed_flow = inp.occupants * FRESH_AIR_PER_PERSON_M3H
        else:
            needed_flow = EMPTY_ROOM_ACH * cfg.room_volume

        flow_factor = 1.0 if cfg.fan_mode == FAN_MODE_SUPPLY else 0.5
        effective_max = max(1.0, cfg.fan_max_flow * flow_factor)
        min_pct = int(round(100.0 * needed_flow / effective_max))
        if inp.occupants > 0:
            min_pct = max(10, min_pct)
        min_pct = int(_clamp(min_pct, 0, 100))

        if inp.co2_ppm is not None and inp.co2_ppm > CO2_TARGET_PPM:
            co2_ratio = _clamp(
                (inp.co2_ppm - CO2_TARGET_PPM) / (CO2_MAX_PPM - CO2_TARGET_PPM),
                0.0,
                1.0,
            )
            co2_pct = int(round(min_pct + (100 - min_pct) * co2_pct_scale(co2_ratio)))
            min_pct = max(min_pct, co2_pct)

        if inp.night_mode:
            min_pct = min(min_pct, cfg.night_max_fan_pct)

        return round(needed_flow, 1), min_pct

    @staticmethod
    def _outdoor_humidity_ok(cfg: ClimateConfig, inp: ClimateInput) -> bool:
        """Return True if outdoor air won't excessively humidify the room."""
        if inp.outdoor_humidity is None:
            return True
        if inp.outdoor_humidity <= cfg.max_outdoor_humidity:
            return True
        if inp.room_humidity is not None and inp.outdoor_humidity <= inp.room_humidity + 10.0:
            return True
        return False

    @staticmethod
    def _determine_thermal_mode(
        hvac_mode: str,
        error: float,
        deadband: float,
        hysteresis: float,
        state: ControllerState,
    ) -> str | None:
        """Select 'cool', 'heat', or None with hysteresis."""
        if hvac_mode == MODE_COOL:
            if state.active_thermal_mode == MODE_COOL:
                if error <= -hysteresis:
                    state.active_thermal_mode = None
            elif error >= hysteresis:
                state.active_thermal_mode = MODE_COOL
            return state.active_thermal_mode

        if hvac_mode == MODE_HEAT:
            if state.active_thermal_mode == MODE_HEAT:
                if error >= hysteresis:
                    state.active_thermal_mode = None
            elif error <= -hysteresis:
                state.active_thermal_mode = MODE_HEAT
            return state.active_thermal_mode

        # MODE_HEAT_COOL
        if state.active_thermal_mode == MODE_COOL:
            if error <= -hysteresis:
                state.active_thermal_mode = None
        elif state.active_thermal_mode == MODE_HEAT:
            if error >= hysteresis:
                state.active_thermal_mode = None

        if state.active_thermal_mode is None:
            if error >= deadband:
                state.active_thermal_mode = MODE_COOL
            elif error <= -deadband:
                state.active_thermal_mode = MODE_HEAT

        return state.active_thermal_mode

    def evaluate(
        self,
        cfg: ClimateConfig,
        inp: ClimateInput,
        state: ControllerState,
    ) -> ControlDecision:
        """Compute one control tick."""
        dt_seconds = 60.0
        if state.last_tick_ts is not None and inp.now_ts > state.last_tick_ts:
            dt_seconds = min(300.0, inp.now_ts - state.last_tick_ts)
        state.last_tick_ts = inp.now_ts
        dt_hours = dt_seconds / 3600.0

        if inp.hvac_mode == MODE_OFF:
            state.integral_offset = 0.0
            state.active_thermal_mode = None
            state.power_paused = False
            state.power_restored_at = None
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

        if self._update_power_pause(cfg, inp, state):
            state.active_thermal_mode = None
            return ControlDecision(
                status=STATUS_PAUSED_POWER,
                ac_hvac_mode=MODE_OFF,
                ac_target_temp=None,
                ac_fan_mode=None,
                fan_percentage=0,
                required_flow_m3h=0.0,
                min_fan_pct=0,
                free_cooling_available=False,
                error_c=None if inp.room_temp is None else round(inp.room_temp - inp.target_temp, 2),
                reason="Waiting for stable grid power",
            )

        if self._update_window_pause(cfg, inp, state):
            state.active_thermal_mode = None
            return ControlDecision(
                status=STATUS_PAUSED_WINDOW,
                ac_hvac_mode=MODE_OFF,
                ac_target_temp=None,
                ac_fan_mode=None,
                fan_percentage=0,
                required_flow_m3h=0.0,
                min_fan_pct=0,
                free_cooling_available=False,
                error_c=None if inp.room_temp is None else round(inp.room_temp - inp.target_temp, 2),
                reason="Window is open (ventilation mode)",
            )

        if inp.door_open and cfg.door_behavior == DOOR_BEHAVIOR_PAUSE:
            state.active_thermal_mode = None
            return ControlDecision(
                status=STATUS_PAUSED_DOOR,
                ac_hvac_mode=MODE_OFF,
                ac_target_temp=None,
                ac_fan_mode=None,
                fan_percentage=0,
                required_flow_m3h=0.0,
                min_fan_pct=0,
                free_cooling_available=False,
                error_c=None if inp.room_temp is None else round(inp.room_temp - inp.target_temp, 2),
                reason="Door is open (pause configured)",
            )

        required_flow, min_fan_pct = self._compute_ventilation(cfg, inp)

        if inp.room_temp is None:
            return ControlDecision(
                status=STATUS_IDLE,
                ac_hvac_mode=MODE_OFF,
                ac_target_temp=None,
                ac_fan_mode=None,
                fan_percentage=min_fan_pct,
                required_flow_m3h=required_flow,
                min_fan_pct=min_fan_pct,
                free_cooling_available=False,
                error_c=None,
                reason="Waiting for room temperature sensor",
            )

        error = inp.room_temp - inp.target_temp
        eff_deadband = cfg.deadband * (2.0 if inp.door_open else 1.0)
        eff_hysteresis = cfg.hysteresis * (2.0 if inp.door_open else 1.0)

        thermal_mode = self._determine_thermal_mode(
            inp.hvac_mode, error, eff_deadband, eff_hysteresis, state
        )

        humidity_ok = self._outdoor_humidity_ok(cfg, inp)
        free_cool_ok = (
            inp.outdoor_temp is not None
            and inp.outdoor_temp <= inp.room_temp - 1.5
            and humidity_ok
        )
        free_heat_ok = (
            inp.outdoor_temp is not None
            and inp.outdoor_temp >= inp.room_temp + 1.5
            and humidity_ok
        )

        ac_fan = cfg.night_ac_fan_mode if inp.night_mode else cfg.day_ac_fan_mode
        idle_ac_mode = "fan_only" if inp.ac_supports_fan_only else MODE_OFF

        if thermal_mode is None:
            # Decay integral gently while idle
            state.integral_offset *= 0.9
            return ControlDecision(
                status=STATUS_IDLE,
                ac_hvac_mode=idle_ac_mode if state.last_ac_mode in (MODE_COOL, MODE_HEAT) else MODE_OFF,
                ac_target_temp=None,
                ac_fan_mode=ac_fan if idle_ac_mode == "fan_only" else None,
                fan_percentage=min_fan_pct,
                required_flow_m3h=required_flow,
                min_fan_pct=min_fan_pct,
                free_cooling_available=free_cool_ok,
                error_c=round(error, 2),
                reason="Temperature within target band",
            )

        # Check if recuperator alone can handle moderate deviation
        if thermal_mode == MODE_COOL and free_cool_ok:
            boosted_fan = int(_clamp(min_fan_pct + abs(error) * 40.0, min_fan_pct, 100))
            if inp.night_mode:
                boosted_fan = min(boosted_fan, cfg.night_max_fan_pct)
            if error <= eff_deadband + 0.3:
                return ControlDecision(
                    status=STATUS_FREE_COOLING,
                    ac_hvac_mode=idle_ac_mode if state.last_ac_mode == MODE_COOL else MODE_OFF,
                    ac_target_temp=None,
                    ac_fan_mode=ac_fan if idle_ac_mode == "fan_only" else None,
                    fan_percentage=boosted_fan,
                    required_flow_m3h=required_flow,
                    min_fan_pct=min_fan_pct,
                    free_cooling_available=True,
                    error_c=round(error, 2),
                    reason="Free-cooling via recuperator",
                )
            fan_pct = boosted_fan
        elif thermal_mode == MODE_HEAT and free_heat_ok:
            boosted_fan = int(_clamp(min_fan_pct + abs(error) * 40.0, min_fan_pct, 100))
            if inp.night_mode:
                boosted_fan = min(boosted_fan, cfg.night_max_fan_pct)
            if abs(error) <= eff_deadband + 0.3:
                return ControlDecision(
                    status=STATUS_FREE_HEATING,
                    ac_hvac_mode=idle_ac_mode if state.last_ac_mode == MODE_HEAT else MODE_OFF,
                    ac_target_temp=None,
                    ac_fan_mode=ac_fan if idle_ac_mode == "fan_only" else None,
                    fan_percentage=boosted_fan,
                    required_flow_m3h=required_flow,
                    min_fan_pct=min_fan_pct,
                    free_cooling_available=False,
                    error_c=round(error, 2),
                    reason="Free-heating via recuperator",
                )
            fan_pct = boosted_fan
        else:
            fan_pct = min_fan_pct

        # PI dynamic setpoint compensation for AC
        state.integral_offset = _clamp(
            state.integral_offset + error * dt_hours * 2.0, -4.0, 4.0
        )
        raw_ac_temp = inp.target_temp - 1.2 * error - state.integral_offset
        ac_target = _round_to_step(raw_ac_temp, inp.ac_temp_step)
        ac_target = _clamp(ac_target, inp.ac_min_temp, inp.ac_max_temp)

        status = STATUS_AC_COOLING if thermal_mode == MODE_COOL else STATUS_AC_HEATING
        return ControlDecision(
            status=status,
            ac_hvac_mode=thermal_mode,
            ac_target_temp=ac_target,
            ac_fan_mode=ac_fan,
            fan_percentage=fan_pct,
            required_flow_m3h=required_flow,
            min_fan_pct=min_fan_pct,
            free_cooling_available=free_cool_ok,
            error_c=round(error, 2),
            reason=f"AC {thermal_mode} with dynamic setpoint {ac_target}°C",
        )


def co2_pct_scale(ratio: float) -> float:
    """Smoothly scale CO2 ratio [0..1]."""
    return _clamp(ratio, 0.0, 1.0)
