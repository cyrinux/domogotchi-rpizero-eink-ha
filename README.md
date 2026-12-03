# Domogotchi

> **Take care of your home, and your home takes care of its pet.**

Domogotchi is an open-source virtual pet for your smart home. It turns the
health, mood and activity of a Home Assistant installation into a small
monochrome creature living on a Waveshare 2.13-inch e-paper display. It is
inspired by Pwnagotchi and Tamagotchi, but has no artificial hunger or happiness
mechanics: its emotions come from real household events.

The app is deliberately small: Python 3, Pillow, Paho MQTT, YAML, systemd and
pytest. No Electron, no browser rendering, no local LLM, no database and no
offensive-security code. It runs offline on the local network.

![Pet mode](docs/images/pet-cat-happy.png)

## Why repurpose the old Pwnagotchi?

An original Pwnagotchi is usually a Raspberry Pi Zero W with a Waveshare
2.13-inch e-paper HAT, a battery/UPS and maybe a few buttons. Domogotchi runs on
that exact hardware, including the ARMv6 Pi Zero W, with Raspberry Pi OS Lite
32-bit. You do not need Bettercap, monitor mode or the Pwnagotchi OS. The
installer enables SPI and creates a non-root service account; nothing else is
required.

## Features

- **19 emotions** with consistent expressions, priorities, durations and
  localized messages: happy, excited, sleepy, sleeping, sad, sweating, sick,
  thirsty, uncomfortable, angry, proud, worried, scared, panicked, confused,
  busy, thinking, love and bored.
- **Five original character packs**: classic ASCII, pixel cat, small robot,
  ghost and hamster. Add your own PNG pack with a documented manifest.
- **Five display modes**: pet, dashboard, notification, night and offline.
  Layouts scale automatically from 250 × 122 down to smaller simulator sizes.
- **E-paper first**: frame comparison, event-driven rendering, minimum refresh
  intervals, partial refresh, periodic full refresh, ghosting mitigation,
  display sleep and SPI error recovery.
- **Native Home Assistant MQTT Discovery**: the device and its entities appear
  automatically. No HACS integration is needed.
- **Two operating modes**:
  - *Direct*: Home Assistant sends emotions/notifications explicitly. This is
    the simplest installation.
  - *Automatic*: Domogotchi receives structured home state and evaluates
    declarative rules with thresholds, hysteresis, minimum durations, cooldowns,
    time windows, priorities, AND/OR/NOT and missing sensor handling.
- **Home health score** from air quality, thermal comfort, humidity, security,
  energy, tasks and device availability. Missing data is reported as
  insufficient data, never as healthy.
- **Notifications** with severity, expiry and acknowledgement. Acknowledging a
  critical alert marks the notification only; the underlying rule keeps running.
- **Localization** in English and French, with randomized messages.
- **Desktop simulator**: exact production frames, live local web preview, PNG
  snapshots, simulated MQTT disconnects, arbitrary resolutions, every character
  pack and no GPIO/SPI dependency.
- **Operations**: idempotent installer/uninstaller (native or Docker payload),
  hardened systemd unit, diagnostics, structured logs, graceful shutdown,
  automatic MQTT reconnection and rediscovery after Home Assistant restarts.
- **Extensible**: display drivers, renderer, characters, emotion engine, rule
  evaluation, MQTT transport, discovery, notifications, hardware telemetry,
  battery providers and simulator are separate concerns with documented
  interfaces.
- **Tests and CI**: unit tests with an injected clock, Mosquitto integration
  tests, rendering snapshot tests, an end-to-end SD image test, and Forgejo and
  GitHub Actions (lint, matrix, integration, simulator, container and SD image
  builds).

## Screenshots

| Mode | Preview |
| --- | --- |
| Pet | ![Pet](docs/images/pet-cat-happy.png) |
| Dashboard | ![Dashboard](docs/images/dashboard-cat-happy.png) |
| Notification | ![Notification](docs/images/notification-cat-panicked.png) |
| Night | ![Night](docs/images/night-cat-sleeping.png) |
| Offline | ![Offline](docs/images/offline-cat-confused.png) |

More characters: [ASCII](docs/images/pet-ascii-happy.png),
[robot](docs/images/pet-robot-happy.png), [ghost](docs/images/pet-ghost-happy.png),
[hamster](docs/images/pet-hamster-happy.png).

## Quick start on a desktop

No Raspberry Pi or broker required:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m domogotchi simulate --config examples/config.simulator.yaml
```

Open <http://127.0.0.1:8080/>. The preview uses the same rendering engine as the
physical panel. You can override emotions, send notifications, inject home
state, resize the simulated display, save frames and simulate MQTT
disconnections.

Render one frame directly:

```bash
.venv/bin/python -m domogotchi render --emotion excited --character ghost \
  --mode pet --output frame.png
```

## Install on a Raspberry Pi

Prerequisites:

- Raspberry Pi Zero W (ARMv6), Zero 2 W or another compatible Pi.
- Raspberry Pi OS Lite 32-bit (Bullseye or newer; Python ≥ 3.9).
- Waveshare 2.13-inch monochrome e-paper HAT, V2, V3 or V4.
- Optional: GPIO buttons, UPS/battery HAT.
- USB power or a battery; the app works with USB power alone.

On the Pi:

```bash
git clone https://github.com/cyrinux/domogotchi-rpizero-eink-ha.git
cd domogotchi
sudo ./scripts/install.sh
sudo nano /etc/domogotchi/config.yaml     # device id, broker, display model
sudo nano /etc/domogotchi/secrets.env     # MQTT credentials (or use password_file)
sudo systemctl restart domogotchi
journalctl -u domogotchi -f
```

The installer is idempotent and can be re-run to upgrade. It enables SPI,
installs Python/Pillow/PyYAML/Paho/spidev/gpiozero, creates the unprivileged
`domogotchi` account with only `gpio`/`spi` groups, installs configuration in
`/etc/domogotchi`, state in `/var/lib/domogotchi`, logs in
`/var/log/domogotchi`, and enables a hardened systemd service.

Before starting, validate and diagnose:

```bash
/opt/domogotchi/venv/bin/domogotchi validate-config --config /etc/domogotchi/config.yaml
/opt/domogotchi/venv/bin/domogotchi doctor --config /etc/domogotchi/config.yaml
```

See [installation](docs/installation.md), [hardware](docs/hardware.md) and
[troubleshooting](docs/troubleshooting.md).

### Install as a container (optional)

Like pwnagotchi, Domogotchi can run as a Docker container, so updating is a
`docker pull` instead of a reflash. The image is built for **ARMv6**
(`linux/arm/v6`), because Debian armhf and the usual `python` images are
arm/v7 and crash on the original Zero W.

```bash
sudo ./scripts/install.sh --docker
```

This installs `docker.io`, the container unit and a daily update timer, and
either loads a `docker save` tarball (`--container-tar`) or pulls
`domogotchi:latest`. See [Docker](docs/docker.md) for the image architecture,
the run contract and updates/rollback. The native install above stays the
simplest path and needs no container runtime.

> The container has not been validated on physical hardware by this
> repository. It is built and smoke-tested (under qemu) in CI; on the device,
> `docker run … version` and `validate-config` are the first checks.

### Pre-seeded SD card image

If you prefer to flash a ready-to-provision image instead of installing on the
Pi, build one on your workstation (no root required):

```bash
./scripts/build-image.sh --wifi-ssid 'MyHome' --mqtt-host 192.168.1.10 \
  --mqtt-username domogotchi --output domogotchi.img
sudo dd if=domogotchi.img of=/dev/sdX bs=4M conv=fsync status=progress
```

The image configures WiFi on first boot, installs Domogotchi from a bundled
payload and reboots into the service. First boot needs internet; the pet then
runs offline. Pass WiFi/MQTT/login details at build time or use the prompts.
See [SD card image](docs/sdcard-image.md) for options and limitations.

## Home Assistant

1. Configure Domogotchi's MQTT broker in `config.yaml`.
2. Start the service. On connect, Domogotchi publishes retained MQTT Discovery
   configs under `homeassistant/...`.
3. Home Assistant automatically creates a **Domogotchi** device with sensors for
   emotion, message, scene, health score, Wi-Fi signal, uptime, version, CPU
   temperature and optional battery/charging; buttons for refresh and
   acknowledge; selects for character, display mode and manual emotion; a sleep
   switch; and a notification entity.
4. Use the [example package](examples/homeassistant/packages/domogotchi_home_state.yaml)
   for automatic mode, or import the
   [blueprints](examples/homeassistant/blueprints/automation/domogotchi/) for
   direct mode.

Entities and payloads are documented in [MQTT](docs/mqtt.md) and
[Home Assistant](docs/home-assistant.md). The default topics are:

```text
domogotchi/<device_id>/availability
domogotchi/<device_id>/state
domogotchi/<device_id>/telemetry
domogotchi/<device_id>/emotion/set
domogotchi/<device_id>/message/set
domogotchi/<device_id>/scene/set
domogotchi/<device_id>/character/set
domogotchi/<device_id>/mode/set
domogotchi/<device_id>/notification/set
domogotchi/<device_id>/refresh/set
domogotchi/<device_id>/acknowledge/set
domogotchi/<device_id>/sleep/set
domogotchi/<device_id>/events
```

Commands are one-shot and are never retained by Domogotchi. Timestamps and
expiries are validated so stale retained notifications are not shown after a
reconnect.

## Configuration

Start from [examples/config.yaml](examples/config.yaml), or use
[examples/config.simulator.yaml](examples/config.simulator.yaml) for desktop
development. The full reference is in [configuration](docs/configuration.md).
Configuration is validated at startup with actionable dotted paths. Secrets can
come from `DOMOGOTCHI_MQTT_USERNAME`/`DOMOGOTCHI_MQTT_PASSWORD` or a protected
`mqtt.password_file`; passwords are never logged or published.

Minimal automatic rule example:

```yaml
home:
  mode: automatic
  rules:
    - id: co2_high
      when:
        sensor: co2
        above: 1200
      for: "2m"
      hysteresis: 300
      emotion: sick
      notify:
        title: Stuffy air
        message: Could you open a window?
        severity: warning
        expires_after: 600
```

No arbitrary Python expressions are evaluated from configuration. Conditions
are a tree of sensor leaves and `all`/`any`/`not` nodes evaluated as
true/false/unknown, so missing sensors cannot accidentally satisfy a negation.
Critical alerts override manual modes, sleep mode and quiet hours.

## Documentation

- [Architecture](docs/architecture.md)
- [Hardware compatibility](docs/hardware.md)
- [Configuration reference](docs/configuration.md)
- [Emotions and behavior](docs/emotions.md)
- [Display engine and e-paper policy](docs/display.md)
- [MQTT protocol](docs/mqtt.md)
- [Home Assistant](docs/home-assistant.md)
- [Character packs](docs/characters.md)
- [Home health score](docs/health-score.md)
- [Simulator](docs/simulator.md)
- [Installation and operations](docs/installation.md)
- [Docker payload](docs/docker.md)
- [SD card image builder](docs/sdcard-image.md)
- [CI, releases, Forgejo and GitHub Actions](docs/ci.md)
- [Troubleshooting](docs/troubleshooting.md)

## Development and tests

```bash
make install-dev
make lint
make test
make snapshots
make integration   # needs mosquitto installed
```

Rendering snapshots are committed under `tests/snapshots/`. Mosquitto
integration tests start a real broker on a free port and are skipped when the
`mosquitto` binary is unavailable. Forgejo Actions lints (ruff + shellcheck),
tests Python 3.9–3.13, runs Mosquitto integration and the simulator CLI,
builds the release wheel, builds and provisions a real SD image, and publishes
the ARMv6 container image and the SD image. GitHub Actions mirror all of it
(`ghcr.io` instead of the Forgejo registry). See [CI](docs/ci.md).

**Physical hardware validation is not performed by CI or by the repository
maintainers automatically.** The Waveshare drivers are the official vendored
drivers, but you should test your own panel revision and wiring. See
[hardware](docs/hardware.md) for the manual checklist.

## Repository layout

```text
src/domogotchi/       application, config, emotions, rules, health, render,
                      characters, hardware, MQTT, simulator
tests/                unit, integration and committed rendering snapshots
examples/             YAML configs, Home Assistant package and blueprints
characters/           example custom character pack assets
assets/               generated previews of the original character art
docs/                 architecture, hardware, configuration, MQTT, operations
docker/               ARMv6 application image and the Raspbian trixie base image
scripts/              installer/uninstaller, updater, image builder/provisioner, assets
systemd/              native unit, container unit, daily update timer
.github/workflows/    CI
```

## Safety and scope

The home health score is a playful indicator, **not a medical, safety or
security assessment**. Use certified smoke, leak and security alarms for real
protection; Domogotchi only displays what your home automation tells it.

This project is MIT licensed. Third-party components (Waveshare drivers,
Pillow, Paho MQTT, PyYAML and optional GPIO libraries) retain their own licenses;
see [third-party licenses](THIRD_PARTY_LICENSES.md).

Domogotchi is an independent project, not affiliated with Pwnagotchi,
Waveshare or Home Assistant.
