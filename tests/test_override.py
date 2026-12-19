"""Unit tests for manual override detection in RoomClimateCoordinator."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "room_climate"


def _load_coordinator_module():
    # Stub minimal homeassistant modules
    ha = types.ModuleType("homeassistant")
    sys.modules.setdefault("homeassistant", ha)

    ce = types.ModuleType("homeassistant.config_entries")
    ce.ConfigEntry = object
    sys.modules["homeassistant.config_entries"] = ce

    hc = types.ModuleType("homeassistant.const")
    hc.STATE_ON = "on"
    hc.STATE_UNAVAILABLE = "unavailable"
    hc.STATE_UNKNOWN = "unknown"
    sys.modules["homeassistant.const"] = hc

    core = types.ModuleType("homeassistant.core")
    core.Event = object
    core.HomeAssistant = object
    core.callback = lambda fn: fn
    sys.modules["homeassistant.core"] = core

    helpers = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers

    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_track_state_change_event = lambda hass, entities, cb: (lambda: None)
    sys.modules["homeassistant.helpers.event"] = ev

    st = types.ModuleType("homeassistant.helpers.storage")
    _shared_store: dict[str, Any] = {}

    class _FakeStore:
        def __class_getitem__(cls, _item):
            return cls

        def __init__(self, hass, version, key):
            self._key = key

        async def async_load(self):
            return _shared_store.get(self._key)

        async def async_save(self, data):
            _shared_store[self._key] = dict(data)

    st.Store = _FakeStore
    st._shared_store = _shared_store
    sys.modules["homeassistant.helpers.storage"] = st

    uc = types.ModuleType("homeassistant.helpers.update_coordinator")

    class _FakeDUC:
        def __class_getitem__(cls, _item):
            return cls

        def __init__(self, hass, logger, name, update_interval):
            self.hass = hass
            self.data = None

        def async_set_updated_data(self, data):
            self.data = data

        async def async_request_refresh(self):
            pass

    uc.DataUpdateCoordinator = _FakeDUC
    sys.modules["homeassistant.helpers.update_coordinator"] = uc

    pkg = types.ModuleType("room_climate")
    pkg.__path__ = [str(ROOT)]
    sys.modules["room_climate"] = pkg

    for name in ("const", "engine", "coordinator"):
        spec = importlib.util.spec_from_file_location(f"room_climate.{name}", ROOT / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        sys.modules[f"room_climate.{name}"] = mod
        spec.loader.exec_module(mod)

    return sys.modules["room_climate.coordinator"]


@dataclass
class _FakeState:
    state: str
    attributes: dict[str, Any]
    entity_id: str = ""


class _FakeStates:
    def __init__(self, mapping: dict[str, _FakeState]) -> None:
        self._map = mapping

    def get(self, entity_id: str | None) -> _FakeState | None:
        return self._map.get(entity_id or "")

    def async_all(self, domain: str | None = None):
        result = []
        for eid, st in self._map.items():
            if domain is None or eid.startswith(f"{domain}."):
                st.entity_id = eid
                result.append(st)
        return result


class _FakeHass:
    def __init__(self, states: dict[str, _FakeState]) -> None:
        self.states = _FakeStates(states)

    def async_create_task(self, coro):
        coro.close()


@dataclass
class _FakeEntry:
    entry_id: str
    data: dict[str, Any]
    options: dict[str, Any]


class TestManualOverride(unittest.TestCase):
    def setUp(self) -> None:
        self.coord_mod = _load_coordinator_module()
        self.entry = _FakeEntry(
            entry_id="test_entry",
            data={
                "room_name": "Спальня",
                "ac_entity": "climate.ch7",
                "fan_entity": "fan.ventoxx_harmony_fan",
                "fan_mode": "supply_only",
            },
            options={"manual_override_pauses": True},
        )
        self.states: dict[str, _FakeState] = {
            "climate.ch7": _FakeState("unavailable", {}),
            "fan.ventoxx_harmony_fan": _FakeState(
                "on",
                {
                    "percentage": 66,
                    "percentage_step": 100 / 3,
                    "preset_mode": "intake",
                    "preset_modes": ["recuperation", "intake", "exhaust"],
                },
            ),
        }
        self.hass = _FakeHass(self.states)
        self.coord = self.coord_mod.RoomClimateCoordinator(self.hass, self.entry)
        self.coord.active = True
        self.coord.engine_state.last_ac_mode = "cool"
        self.coord.engine_state.last_fan_pct = 63
        self.coord.engine_state.last_fan_preset = "intake"
        self.coord._last_ac_command_ts = 0.0
        self.coord._last_fan_command_ts = 0.0

    def test_no_false_positive_with_discrete_ventoxx_speed_and_unavailable_ac(self) -> None:
        self.assertFalse(self.coord._check_manual_override())

    def test_manual_preset_change_detected_even_when_ac_unavailable(self) -> None:
        self.states["fan.ventoxx_harmony_fan"].attributes["preset_mode"] = "recuperation"
        self.assertTrue(self.coord._check_manual_override())

    def test_manual_speed_change_detected_even_when_ac_unavailable(self) -> None:
        self.states["fan.ventoxx_harmony_fan"].attributes["percentage"] = 33
        self.assertTrue(self.coord._check_manual_override())

    def test_manual_fan_turn_off_detected_even_when_ac_unavailable(self) -> None:
        self.states["fan.ventoxx_harmony_fan"].state = "off"
        self.assertTrue(self.coord._check_manual_override())

    def test_turn_off_due_to_manual_override_disables_active(self) -> None:
        self.states["fan.ventoxx_harmony_fan"].attributes["preset_mode"] = "exhaust"
        self.coord._turn_off_due_to_manual_override()
        self.assertFalse(self.coord.active)
        self.assertTrue(self.coord.manual_override)
        self.assertEqual(self.coord.data.status, "manual_override")

    def test_state_persists_across_restart(self) -> None:
        async def _run():
            # Change target temp to 21.5 and turn off smart climate
            await self.coord.async_set_target_temp(21.5)
            await self.coord.async_set_occupants(2)
            await self.coord.async_set_active(False)

            # Simulate HA restart with a fresh coordinator instance
            fresh = self.coord_mod.RoomClimateCoordinator(self.hass, self.entry)
            await fresh.async_load_state()
            self.assertFalse(fresh.active)
            self.assertEqual(fresh.target_temp, 21.5)
            self.assertEqual(fresh.occupants, 2)

            # Turning it back on keeps 21.5 (does not reset to 24.0)
            await fresh.async_set_active(True)
            self.assertTrue(fresh.active)
            self.assertEqual(fresh.target_temp, 21.5)

        asyncio.run(_run())

    def test_outdoor_fallback_to_weather_forecast(self) -> None:
        self.entry.data["outdoor_temp_sensor"] = "sensor.outdoor_t"
        self.entry.data["outdoor_humidity_sensor"] = "sensor.outdoor_h"
        self.states["sensor.outdoor_t"] = _FakeState("unavailable", {})
        self.states["sensor.outdoor_h"] = _FakeState("unavailable", {})
        self.states["weather.forecast_home"] = _FakeState(
            "cloudy", {"temperature": 14.5, "humidity": 68}
        )

        # Auto-fallback to first available weather.* entity when outdoor sensor is unavailable
        t, h, src = self.coord._read_outdoor_climate()
        self.assertEqual(t, 14.5)
        self.assertEqual(h, 68.0)
        self.assertIn("weather", src)

        # When outdoor sensor recovers, sensor takes priority over weather
        self.states["sensor.outdoor_t"] = _FakeState("16.2", {})
        self.states["sensor.outdoor_h"] = _FakeState("55", {})
        t2, h2, src2 = self.coord._read_outdoor_climate()
        self.assertEqual(t2, 16.2)
        self.assertEqual(h2, 55.0)
        self.assertEqual(src2, "sensor")


if __name__ == "__main__":
    unittest.main()
