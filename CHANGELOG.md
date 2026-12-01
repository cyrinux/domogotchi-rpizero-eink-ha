# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
semantic versioning.

## [0.1.0] — 2026-01-01

Initial release.

### Added

- Complete Python application with a single event-driven loop and testable
  clock, display backend and MQTT transport interfaces.
- Nineteen emotions with deterministic priority resolution, critical overrides,
  durations, expiry, randomized/localized messages and acknowledgement
  semantics.
- Five original character packs (ASCII, cat, robot, ghost, hamster) with
  consistent expressions for all emotions and shared monochrome props.
- Manifest-driven custom PNG character packs with validation, fallback
  expressions, path traversal protection and nearest-neighbor scaling.
- Production 1-bit renderer with an original 5×7 bitmap font, proportional
  layout/scaling, five display modes (pet, dashboard, notification, night,
  offline) and snapshot coverage for multiple resolutions.
- Declarative rule engine: numeric/equality comparisons, AND/OR/NOT,
  three-valued missing-data semantics, hysteresis, minimum duration, cooldown,
  edge one-shot rules, time windows/weekdays, priorities, scene/mode actions and
  notification expiry. No Python expressions are executed from configuration.
- Home health score with weighted categories, configurable thresholds, explicit
  insufficient-data reporting and never treating missing data as healthy.
- MQTT transport with authentication, TLS, IPv4/IPv6/DNS, Last Will and
  Testament availability, automatic reconnection, MQTTv5 retained-command
  handling, timestamp/expiry validation and one-shot command policy.
- Native Home Assistant MQTT Discovery with unique ids, availability, device
  metadata and entities for emotion/message/scene/health/Wi-Fi/uptime/version/
  CPU temperature/optional battery/charging, refresh/acknowledge buttons,
  character/mode/manual-emotion selects, sleep switch and notify entity.
  Rediscovery on broker reconnect and Home Assistant birth messages.
- Structured home-state JSON input, deterministic rule evaluation, offline/
  waiting behavior and stale-data handling.
- E-paper optimization: frame comparison, event-driven rendering, minimum and
  critical refresh intervals, partial refresh, periodic full refresh, ghosting
  mitigation, display sleep and SPI error recovery/backoff.
- Official Waveshare V2/V3/V4 drivers vendored with MIT headers and light
  adaptations for lazy imports and configurable SPI bus/device.
- Optional GPIO buttons (press/long-press), sysfs and experimental INA219
  battery providers, and host telemetry (Wi-Fi RSSI, uptime, CPU temperature).
- Desktop simulator with exact production frames, local web preview, PNG frame
  saving, emotion/event/home-state injection, MQTT disconnection simulation,
  arbitrary resolutions, character previews and no GPIO/SPI dependency.
- CLI commands: run, simulate, validate-config, doctor, characters, render,
  preview, display-test, discovery, version.
- Idempotent install/uninstall scripts, hardened systemd unit, non-root service
  account, SPI/I2C enablement, protected secrets file support and upgrade docs.
- Rootless raw SD-card image builder that downloads Raspberry Pi OS Lite,
  injects Domogotchi, WiFi/MQTT/login provisioning, enables SPI and produces a
  dd-able `.img`/`.img.xz` with first-boot installation.
- Example configurations (automatic and simulator), a Home Assistant package
  that aggregates selected sensors into structured MQTT home state, and
  fourteen automation blueprints covering the requested scenarios, including a
  setup blueprint for automatic-mode home state publication.
- Unit tests with an injected clock, Mosquitto integration tests, rendering
  snapshots, simulator HTTP tests, GitHub Actions CI, Docker-based desktop
  simulator, architecture/hardware/configuration/MQTT/HA/character/health/
  simulator/installation/troubleshooting documentation, CONTRIBUTING and
  third-party attributions.
- MIT license for original application code and assets.

### Known limitations

- Physical Waveshare panels, GPIO buttons and UPS HATs are not validated by CI;
  hardware validation is a manual process (see `docs/hardware.md`).
- The INA219 battery provider is experimental and untested on physical UPS HATs.
- 90°/270° display orientation is supported by rendering but not physically
  validated on every panel revision.
- The original ARMv6 Pi Zero W is a build target; CI runs on x86 Linux only.
- Home Assistant blueprints/packages are examples; entity ids and units must be
  adapted to each installation.
- The home health score is a playful indicator, not a medical or safety
  assessment.
