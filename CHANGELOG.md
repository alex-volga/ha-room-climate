# Changelog

All notable changes to **Room Climate Controller** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.0] - 2026-12-19

### Added
- Automatic fallback to a Home Assistant `weather.*` entity (temperature & humidity) whenever the outdoor temperature/humidity sensor is `unavailable` or `unknown`.
- Optional `weather_entity` selector in Config Flow and Options Flow (if left unset, automatically uses the first available `weather.*` entity in Home Assistant).
- Added `outdoor_source` attribute (`sensor` / `weather (<entity_id>)` / `none`) to the diagnostic status sensor.

## [1.2.2] - 2026-12-19

### Fixed
- Persisted runtime state (`active`, `hvac_mode`, `last_active_mode`, `target_temp`, `occupants`, `night_mode_override`, `manual_override`) via Home Assistant `Store` and restored it before the first refresh on startup.
- Fixed Smart Climate automatically turning ON after a Home Assistant restart or options reload when it was OFF previously (default initial state is now OFF until enabled, and OFF state on startup does not send stray turn-off commands to AC/recuperator).
- Fixed target temperature resetting back to the initial setup value (e.g. `24°C`) after restart or re-enabling.

## [1.2.1] - 2026-12-17

### Fixed
- Fixed manual override detection being disabled when one of the two dependent devices is `unavailable` (e.g., when AC `CH7` is offline, manual changes to the Ventoxx recuperator preset mode/speed now immediately turn off Smart Climate).
- Tracked `unavailable` recovery, resync flags, and 4-second self-command guard windows independently per device (AC vs recuperator).
- Snapped expected recuperator percentage using `percentage_step` (e.g., 3-speed Ventoxx `33% / 66% / 100%`) so discrete speed rounding does not cause false overrides while real speed changes are reliably caught.

## [1.2.0] - 2026-12-16

### Changed
- When a dependent device (AC or recuperator) is changed manually (mode, AC target temperature, fan on/off, speed > 10%, or recuperator preset mode), Smart Climate immediately turns itself **OFF** (`active = False`, `climate` mode `off`, status `manual_override`) without reverting or turning off the user's manual device settings.
- Added real-time state listeners on the AC and recuperator entities with a 5-second self-command guard window and protection against false triggers during power outages or `unavailable` recoveries.

## [1.1.2] - 2026-12-06

### Fixed
- Explicitly enforce the configured recuperator mode (`supply_only` -> `intake` / `supply`, `reverse` -> `recuperation` / `reverse`) via `fan.set_preset_mode` when turning on or updating the recuperator (fixes Ventoxx defaulting to `recuperation` when `supply_only` is selected).

## [1.1.1] - 2026-12-06

### Changed
- Changed `night_ac_fan_mode` and `day_ac_fan_mode` in Options Flow from plain text inputs to a dropdown `SelectSelector` populated dynamically from the configured AC entity's `fan_modes` attribute (with fallback list and `custom_value` support).

## [1.1.0] - 2026-12-06

### Added
- Optional grid power sensor (`power_sensor`, e.g. `binary_sensor.grid_power_status`) and configurable `power_restore_delay` (default `120s` / 2 minutes) for UPS-backed Home Assistant servers.
- Automatic `paused_power` state during outages/flickers without triggering false manual overrides.
- Forced device resync (`needs_device_resync`) after power is stable for 2 minutes or when AC/recuperator recovers from `unavailable`, restoring target mode, setpoint, and fan speed automatically.

## [1.0.2] - 2026-12-05

### Changed
- Replaced `vol.In` with `SelectSelector` (`translation_key`) for recuperator mode and door behavior so options render with localized labels.
- Switched `occupants`, `night_max_fan_pct`, `room_volume`, `fan_max_flow`, and tuning fields to numeric input boxes (`NumberSelectorMode.BOX`) instead of sliders.
- Set `temp_step` input precision to `0.1°C` (`min: 0.1`, `max: 2.0`, `step: 0.1`).

## [1.0.1] - 2026-12-05

### Added
- Complete `options` and `selector` translations in English (`en.json`), Ukrainian (`uk.json`), and Russian (`ru.json`).

## [1.0.0] - 2026-12-05

### Added
- Initial release of Room Climate Controller (`room_climate`).
- Area-filtered Config Flow and Options Flow.
- Virtual `climate` entity, `Active` / `Night mode` switches, `Cooler` / `Warmer` step buttons, `Occupants` number entity, and `Status` diagnostic sensor.
- Hybrid AC PI setpoint compensation + recuperator ventilation & free-cooling/free-heating engine with window debounce and optional door/CO2 sensors.
- Brand assets (`icon.png`, `logo.png`), English documentation, and Lovelace card example.
