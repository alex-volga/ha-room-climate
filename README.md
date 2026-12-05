# Room Climate Controller

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A Home Assistant custom integration that maintains a stable room temperature and fresh air quality by coordinating an **air conditioner** (`climate`) and a **heat-recovery ventilator / recuperator** (`fan`), using external room and outdoor temperature/humidity sensors, window/door contact sensors, and optional $\text{CO}_2$ sensing.

Designed to be configured per room through the Home Assistant UI (**Area-filtered Config Flow**).

---

## Key Features

- **Per-Room UI Setup (Area-Filtered):** Pick a Home Assistant Area in Step 1, and room sensors, AC, recuperator, and contact sensors are automatically filtered by that Area.
- **Dynamic AC Setpoint Compensation (PI Loop):** Compensates for discrepancies between the AC's internal thermistor and your real room sensor, smoothly adjusting the AC target temperature to minimize compressor short-cycling.
- **Fresh Air & Room Volume Physics:** Calculates required fresh air (`25 m³/h` per occupant, or `0.2 × room_volume` when unoccupied), accounting for recuperator mode (`supply_only` factor `1.0` or `reverse` push-pull factor `0.5`) and optional $\text{CO}_2$ sensor feedback.
- **Free-Cooling & Free-Heating:** Uses outdoor temperature and humidity checks to boost the recuperator when outdoor air helps reach the target before engaging the AC.
- **Window Ventilation Debounce:** Pauses both AC and recuperator after a configurable open delay (default `30s`) and resumes after close stabilization (`15s`).
- **Optional Door Sensor:** Reduces recuperator airflow when the door is open and either widens AC hysteresis or pauses the AC.
- **Night Noise Limit:** Caps recuperator fan percentage and switches the AC fan to quiet/low mode during configured night hours or via a dedicated `Night mode` switch.
- **Dedicated UI Controls:** Includes a virtual `climate` entity, `Active` & `Night mode` switches, `Cooler` / `Warmer` step buttons (default `0.5°C`), `Occupants` number entity, and a diagnostic `Status` sensor.

---

## Entities Created Per Room

| Entity | Description |
| --- | --- |
| `climate.<room>_climate` | Virtual thermostat (`off`, `heat_cool`, `cool`, `heat`) with `0.5°C` step |
| `switch.<room>_climate_active` | Master on/off toggle for the room climate mode |
| `switch.<room>_climate_night_mode` | Night noise limit toggle |
| `button.<room>_climate_cooler` | Decreases target temperature by configured step (`-0.5°C`) |
| `button.<room>_climate_warmer` | Increases target temperature by configured step (`+0.5°C`) |
| `number.<room>_climate_occupants` | Number of people in the room (`0–10`) for fresh-air calculation |
| `sensor.<room>_climate_status` | Current state (`idle`, `free_cooling`, `ac_cooling`, `paused_window`, etc.) + diagnostics |

---

## Installation via HACS (Custom Repository)

1. Open **HACS** in Home Assistant.
2. Go to **Integrations** → click the top-right **⋮** menu → **Custom repositories**.
3. Add repository URL: `https://github.com/alex-volga/ha-room-climate` with category **Integration**.
4. Search for **Room Climate Controller** in HACS and click **Download**.
5. Restart Home Assistant.
6. Go to **Settings → Devices & Services → Add Integration → Room Climate Controller** and configure your room.

---

## Dashboard Card Example

See [`lovelace_bedroom_card.yaml`](lovelace_bedroom_card.yaml) for a ready-to-use Lovelace card with the master toggle, thermostat, status badge, occupants counter, and **Cooler / Warmer** step buttons.

---

## Running Unit Tests

```bash
python3 -m unittest discover -s tests -v
```
