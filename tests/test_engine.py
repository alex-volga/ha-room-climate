"""Unit tests for the pure-Python RoomClimateEngine."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "room_climate"

# Load const and engine without importing homeassistant
pkg = types.ModuleType("room_climate")
pkg.__path__ = [str(ROOT)]
sys.modules["room_climate"] = pkg

const_spec = importlib.util.spec_from_file_location("room_climate.const", ROOT / "const.py")
const_mod = importlib.util.module_from_spec(const_spec)
assert const_spec and const_spec.loader
sys.modules["room_climate.const"] = const_mod
const_spec.loader.exec_module(const_mod)

engine_spec = importlib.util.spec_from_file_location("room_climate.engine", ROOT / "engine.py")
engine_mod = importlib.util.module_from_spec(engine_spec)
assert engine_spec and engine_spec.loader
sys.modules["room_climate.engine"] = engine_mod
engine_spec.loader.exec_module(engine_mod)

ClimateConfig = engine_mod.ClimateConfig
ClimateInput = engine_mod.ClimateInput
ControllerState = engine_mod.ControllerState
RoomClimateEngine = engine_mod.RoomClimateEngine


class TestRoomClimateEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RoomClimateEngine()
        self.cfg = ClimateConfig(
            room_volume=35.0,
            fan_max_flow=60.0,
            fan_mode="supply_only",
            night_max_fan_pct=40,
            window_open_delay=30,
            window_close_delay=15,
        )

    def _make_input(self, **overrides) -> ClimateInput:
        defaults = dict(
            room_temp=22.0,
            room_humidity=50.0,
            outdoor_temp=25.0,
            outdoor_humidity=50.0,
            window_open=False,
            door_open=False,
            co2_ppm=None,
            occupants=2,
            target_temp=22.0,
            hvac_mode="heat_cool",
            night_mode=False,
            now_ts=1000.0,
        )
        defaults.update(overrides)
        return ClimateInput(**defaults)

    def test_off_mode_turns_everything_off(self) -> None:
        state = ControllerState(integral_offset=1.5)
        dec = self.engine.evaluate(self.cfg, self._make_input(hvac_mode="off"), state)
        self.assertEqual(dec.status, "off")
        self.assertEqual(dec.ac_hvac_mode, "off")
        self.assertEqual(dec.fan_percentage, 0)
        self.assertEqual(state.integral_offset, 0.0)

    def test_ventilation_respects_occupants_and_night_cap(self) -> None:
        state = ControllerState()
        # 2 occupants * 25 m3/h = 50 m3/h -> 50/60 = 83%
        dec_day = self.engine.evaluate(self.cfg, self._make_input(night_mode=False), state)
        self.assertEqual(dec_day.min_fan_pct, 83)
        self.assertEqual(dec_day.fan_percentage, 83)

        # Night mode caps at 40%
        dec_night = self.engine.evaluate(self.cfg, self._make_input(night_mode=True), state)
        self.assertEqual(dec_night.min_fan_pct, 40)
        self.assertEqual(dec_night.fan_percentage, 40)

    def test_free_cooling_used_before_ac(self) -> None:
        state = ControllerState()
        # Room 22.9, target 22.0 (error +0.9 > deadband 0.7, <= deadband+0.3=1.0), outdoor 16.0
        dec = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=22.9, outdoor_temp=16.0, outdoor_humidity=55.0),
            state,
        )
        self.assertEqual(dec.status, "free_cooling")
        self.assertEqual(dec.ac_hvac_mode, "off")
        self.assertGreaterEqual(dec.fan_percentage, dec.min_fan_pct)

    def test_free_cooling_blocked_by_high_outdoor_humidity(self) -> None:
        state = ControllerState()
        dec = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=22.9, outdoor_temp=16.0, outdoor_humidity=92.0, room_humidity=45.0),
            state,
        )
        self.assertEqual(dec.status, "ac_cooling")
        self.assertEqual(dec.ac_hvac_mode, "cool")

    def test_ac_dynamic_setpoint_compensation(self) -> None:
        state = ControllerState()
        # Room is 24.0, target 22.0 -> error = +2.0 -> AC target should be pushed below 22.0
        dec = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=24.0, target_temp=22.0, outdoor_temp=30.0),
            state,
        )
        self.assertEqual(dec.status, "ac_cooling")
        self.assertEqual(dec.ac_hvac_mode, "cool")
        self.assertIsNotNone(dec.ac_target_temp)
        self.assertLess(dec.ac_target_temp, 22.0)

    def test_window_open_debounce_and_resume(self) -> None:
        state = ControllerState()
        # t=1000: window opens -> not paused yet
        d1 = self.engine.evaluate(self.cfg, self._make_input(window_open=True, now_ts=1000.0), state)
        self.assertNotEqual(d1.status, "paused_window")

        # t=1035: > 30s -> paused
        d2 = self.engine.evaluate(self.cfg, self._make_input(window_open=True, now_ts=1035.0), state)
        self.assertEqual(d2.status, "paused_window")
        self.assertEqual(d2.ac_hvac_mode, "off")
        self.assertEqual(d2.fan_percentage, 0)

        # t=1040: window closes -> still paused until 15s elapsed
        d3 = self.engine.evaluate(self.cfg, self._make_input(window_open=False, now_ts=1040.0), state)
        self.assertEqual(d3.status, "paused_window")

        # t=1056: > 15s -> resumed
        d4 = self.engine.evaluate(self.cfg, self._make_input(window_open=False, now_ts=1056.0), state)
        self.assertNotEqual(d4.status, "paused_window")

    def test_door_open_reduces_recuperator_and_widens_hysteresis(self) -> None:
        state = ControllerState()
        # Room 22.9, target 22.0 -> normally > 0.7 deadband, but with door open deadband=1.4 -> idle!
        dec = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=22.9, door_open=True),
            state,
        )
        self.assertEqual(dec.status, "idle")
        self.assertEqual(dec.fan_percentage, 0)

    def test_power_outage_and_2min_recovery_resync(self) -> None:
        state = ControllerState()
        # t=1000: power goes out -> paused_power
        d1 = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=24.0, power_available=False, now_ts=1000.0),
            state,
        )
        self.assertEqual(d1.status, "paused_power")
        self.assertTrue(state.power_paused)
        self.assertTrue(state.needs_device_resync)

        # t=1050: power returns, but only 0s elapsed since restore -> still paused
        d2 = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=24.0, power_available=True, now_ts=1050.0),
            state,
        )
        self.assertEqual(d2.status, "paused_power")

        # t=1110: 60s elapsed (< 120s) -> still waiting
        d3 = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=24.0, power_available=True, now_ts=1110.0),
            state,
        )
        self.assertEqual(d3.status, "paused_power")

        # t=1175: 125s elapsed (>= 120s) -> resumed and resync requested
        d4 = self.engine.evaluate(
            self.cfg,
            self._make_input(room_temp=24.0, power_available=True, now_ts=1175.0),
            state,
        )
        self.assertEqual(d4.status, "ac_cooling")
        self.assertFalse(state.power_paused)
        self.assertTrue(state.needs_device_resync)


if __name__ == "__main__":
    unittest.main()
