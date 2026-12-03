# Desktop simulator

The simulator runs the complete application without SPI, GPIO or a Raspberry Pi.
It uses the same production `Renderer`, character packs, emotion engine, rule
engine, notification manager, health scorer and MQTT code.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m domogotchi simulate --config examples/config.simulator.yaml
```

Open <http://127.0.0.1:8080/>. The local preview binds to loopback by default.
There is no authentication, so do not expose it to untrusted networks without a
reverse proxy or firewall.

Without a config file:

```bash
domogotchi simulate --no-mqtt
```

## Preview features

- Exact 1-bit panel frame served as `/frame.png`.
- Live state, health breakdown, home state, telemetry, MQTT status and recent
  events at `/api/state`.
- Emotion override with an optional message, notification form with
  title/severity/emotion/duration, display mode, character, sleep switch,
  refresh, acknowledge, MQTT disconnect/reconnect.
- Structured home-state JSON injection and quick household-event buttons (CO₂,
  leak, smoke, vacuum, dishes, arrival, empty home).
- Arbitrary simulator resolution (32–1024 pixels per side) via CLI flags or the
  web form; layouts and fonts scale automatically.
- Battery injection for a mock battery provider.
- Save a frame PNG from the UI; optionally save every rendered frame with
  `--save-frames --frames-dir DIR`.
- Simulated MQTT disconnection even when MQTT is disabled, to exercise offline
  mode.

## CLI examples

```bash
# 320x200 simulated panel
domogotchi simulate --width 320 --height 200 --no-mqtt

# Save every frame
domogotchi simulate --save-frames --frames-dir simulator-frames

# Open the browser automatically
domogotchi simulate --open

# Render one frame directly (no web server)
domogotchi render --emotion sick --character robot --mode pet --output sick.png

# Render a preview gallery for every character/emotion
domogotchi preview --out preview --character all --mode pet --emotion all
```

## HTTP API

The preview is intentionally tiny and has no external JS dependencies.

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/` | GET | Local control panel |
| `/frame.png` | GET | Latest exact panel frame |
| `/api/state` | GET | JSON state snapshot |
| `/api/command` | POST | `{action, payload}` where action is emotion/message/scene/character/mode/notification/refresh/acknowledge/sleep |
| `/api/home` | POST | Inject structured home state JSON |
| `/api/mqtt` | POST | `{"connected": false/true}` simulate disconnect/reconnect |
| `/api/battery` | POST | `{percent, charging}` for a mock battery |
| `/api/resolution` | POST | `{width, height}` change simulated frame size |
| `/api/save` | POST | `{name}` save current frame PNG |

Commands go through the same MQTT payload parser as production, so invalid
values/expiries are rejected. The preview API is for development only.

## MQTT in the simulator

If the configured broker is available, the simulator uses the real
`MqttTransport` and can be controlled/discovered by Home Assistant exactly like
the Pi. If `mqtt.enabled: false` or `--no-mqtt`, it uses an in-memory transport;
the UI can still simulate a disconnection. In automatic mode without fresh home
state the simulator shows the offline/waiting view until you send home state.

## Container

A desktop-only container is provided:

```bash
docker build -f Dockerfile.simulator -t domogotchi-sim .
docker run --rm -p 8080:8080 domogotchi-sim
```

or `docker compose up --build`. The image runs `domogotchi simulate --no-mqtt`
and exposes port 8080. This is a development convenience; the device itself
can also run the application in a container, see [Docker](docker.md).

## Tests

Simulator HTTP tests start the same server on a free loopback port and exercise
commands, notifications, home state, MQTT disconnection and resolution changes.
They do not require SPI/GPIO. See `tests/unit/test_simulator.py`.
