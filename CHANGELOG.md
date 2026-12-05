# Changelog

All notable changes to **Room Climate Controller** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
