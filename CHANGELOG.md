# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
semantic versioning.

## [Unreleased]

### Fixed

- CI: `docker/base/build-rootfs.sh` was committed without the executable bit,
  so the base-image job failed with "Permission denied"; scripts are now
  executable in git and a test checks it.
- CI: the Mosquitto integration tests failed on Ubuntu 26.04 because its
  AppArmor profile confines mosquitto to `/etc/mosquitto/{*,conf.d/**,certs}`;
  configs in pytest's tmp dir, `/tmp`, `$HOME` or `/etc/mosquitto/<subdir>` are
  denied. Test brokers now stage their files into `/etc/mosquitto/conf.d/`
  under unique names when the profile is present, and clean them up.
- The container base build now installs `python3-lgpio` and
  `python3-rpi-lgpio` from Raspberry Pi's archive; neither Raspbian nor Debian
  trixie ships them, and `scripts/install.sh` failed the install instead of
  continuing without a pin factory (which leaves the panel blank).
- The Raspbian mirror defaults to plain HTTP, since
  `raspbian.raspberrypi.com` refuses HTTPS connections.
- CI: the container workflow failed with `project.version must be pep440`
  because the repository has no tags and CI passed a bare commit SHA to
  `build-release-wheel.sh`. The script now normalises every `git describe`
  shape to PEP 440, validates it, prints `RELEASE_VERSION` for the Dockerfile
  build-arg, and the workflows pass that normalised value. CI also gains a
  diagnostic step for the Mosquitto environment.
- CI: the Mosquitto integration tests failed on GitHub's root-running
  `ubuntu-latest` runner. Mosquitto drops to the `mosquitto` user when started
  as root, could not write its `log_dest file` in pytest's tmp dir, and exited
  before listening. The test brokers now log to stdout; the helpers also report
  the broker's stderr and exit status instead of a bare timeout, and no longer
  accept a listener owned by another process.
- CI: the GitHub Python 3.9 job failed on the new `ubuntu-latest` (26.04),
  which has no setup-python build for 3.9; it now pins `ubuntu-24.04`. The
  version test no longer imports `tomllib` unconditionally (`tomli` fallback),
  so the 3.9 suite passes again.
- First boot no longer aborts on the undefined `APP_USER` under `set -u`
  (`scripts/image-firstboot.sh`), which left `systemd.run=` in `cmdline.txt`
  forever and prevented the service from ever starting. A guard now fails
  fast with a log message if any expanded variable is unset.
- The native systemd unit no longer sets `ProtectClock=true`: it implicitly
  adds a `DeviceAllow` entry that closes `/dev/spidev0.0`, `/dev/gpiochip0` and
  `/dev/gpiomem` to the service, which left the e-paper panel blank. The unit
  also sets `GPIOZERO_PIN_FACTORY=lgpio` and `LG_WD=/run/domogotchi` (lgpio
  needs a writable working directory) and adds `i2c` to the groups.
- The V2 panel uses the pwnagotchi-compatible sequence: `init(FULL)`,
  `Clear(0xFF)`, `init(PART)` once, then `displayPartial` for every frame. A
  full refresh (every `partial_refresh_limit` frames, after sleep and after an
  SPI error) uses `display()` and never re-runs `init()` per frame.
- The panel BUSY wait is bounded at 10 s: a wrong `display.model` now raises a
  `DisplayError` instead of hanging the process before MQTT starts.
- gpiozero/lgpio failures (`BadPinFactory`, `GPIOZeroError`) are reported as
  `DisplayError` naming the resolved pin factory instead of crash-looping the
  service.

### Added

- Forgejo Actions in `.forgejo/workflows/`: `ci.yml` (lint, Python matrix,
  Mosquitto, simulator, release wheel, SD image e2e), `container.yml` (ARMv6
  image built with binfmt/qemu and pushed to the Forgejo registry, plus a
  monthly base-image rebuild) and `image.yml` (generic `.img.xz`, artifact and
  release attachment, credential check of the boot partition).
- `docs/ci.md`: runner requirements, workflow descriptions, release checklist.
- GitHub Actions mirrors of the container and SD image workflows
  (`.github/workflows/container.yml` → `ghcr.io`, `.github/workflows/image.yml`
  → artifact plus GitHub release); the Forgejo and GitHub workflows share one
  credential checker, `scripts/check-generic-image.py`.

- `scripts/build-image.sh --generic` (now the default) builds a credential-free
  image: no Wi-Fi/MQTT/login prompts, never a generated password, and the
  boot partition gets the container image tarball plus the host scripts/units
  instead of the repository. `--provisioned` keeps the legacy one-step flow.
- `scripts/provision-image.sh IMAGE` injects Wi-Fi/MQTT/login/display settings
  and the `domogotchi-provisioned` marker on the workstation (rootless), with
  `--display-model` mandatory; it refuses an already provisioned image and
  verifies the result with `mdir`/`mtype`.
- The SD image pins the Raspberry Pi OS release (date + SHA256) instead of the
  moving `_latest` alias; `--sha256` verifies a custom base image.
- `scripts/build-release-wheel.sh` builds the release wheel with the git tag
  stamped into a copy of the tree.
- `make image`, `make provision`, `make docker`, `make wheel` targets.
- An `e2e` test suite that builds and provisions a full image against the
  pinned base and checks the boot partition with `mdir`/`mtype`; it is skipped
  unless `DOMOGOTCHI_E2E_BASE` points at the release image.

- Docker payload: a `linux/arm/v6` application image (`docker/Dockerfile`) built
  on a self-built Raspbian trixie base (`docker/base/`), because Debian armhf and
  the official `python` images are arm/v7 and crash on the ARMv6 Zero W.
- `install.sh --docker` installs the host side (docker.io, groups,
  `/etc/domogotchi`, `/var/lib/domogotchi`, SPI/I2C, container unit, daily update
  timer) and loads or pulls the image; `uninstall.sh` mirrors it.
- `systemd/domogotchi-docker.service` (host networking, GPIO/SPI/I2C devices,
  read-only rootfs, lgpio working directory) and the update units.
- `scripts/domogotchi-update` pulls the image, keeps the running one as
  `:previous`, restarts, and rolls back if the new container does not come up
  within 90 s; `domogotchi-update.timer` runs it daily.
- `DOMOGOTCHI_CONTAINER=1` logging mode: stdout only, no unusable log file.
- `docs/docker.md`.
- `display.spi_max_speed_hz` (default 2 MHz on V2, 4 MHz on V3/V4) and
  `epdconfig.configure_spi(bus, device, max_speed_hz)`.
- `domogotchi display-test --model v2|v3|v4` to try each panel revision without
  editing the configuration; the command prints the model, driver and SPI clock.
- `domogotchi doctor` checks `/dev/gpiochip0` access, the gpiozero pin factory,
  write access to the lgpio working directory and the effective SPI clock.
- The selected display model, driver module and SPI settings are logged at
  start-up.
- `scripts/render_provision_config.py` requires `PROV_DISPLAY_MODEL`; there is
  no silent V4 default anymore.
- "Device findings" section in the e-ink handoff document (pending hardware
  diagnosis).

### Changed

- `examples/config.yaml` selects `waveshare_2in13_v2`, the revision the
  reference device used under pwnagotchi (see `VERSIONS.md`; still to be
  confirmed on hardware with `display-test --model`).

## [0.1.0] — 2026-01-01

Initial release.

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
