# Domogotchi architecture

Domogotchi is a small, event-driven Python 3 application. It deliberately avoids
async frameworks, databases and browser rendering. A single process owns the
display; a Paho MQTT network thread feeds it validated commands and home state
through a queue.

## Runtime data flow

```
Home Assistant / external systems
        │  MQTT (state, commands, notifications)
        ▼
  mqtt transport ──► command parser ──► application queue
        │                                   │
        │                          ┌────────┴─────────┐
        │                          ▼                  ▼
        │                    rules engine       manual controls
        │                          │                  │
        │                          └────────┬─────────┘
        │                                   ▼
        │                            emotion engine
        │                                   │
        │                  ┌────────────────┼──────────────────┐
        │                  ▼                ▼                  ▼
        │            notification      home health       telemetry/battery
        │                manager           score               │
        │                  └────────────────┼──────────────────┘
        │                                   ▼
        └──────────────◄───────────── renderer (production engine)
                                            │
                                   display refresh policy
                                            │
                               ┌────────────┴─────────────┐
                               ▼                          ▼
                       Waveshare SPI panel          simulator display
                                                          │
                                                    local web preview
```

The application loop runs on the main thread and wakes at least once per second.
Rendering happens only when the composed frame differs from the last frame and
the refresh policy allows it. MQTT callbacks never touch the display directly;
they put immutable commands on a queue. This keeps SPI traffic off the Paho
network thread and makes the app easy to test with fake clocks and transports.

## Package boundaries

| Package | Responsibility | Does not know about |
| --- | --- | --- |
| `domogotchi.domain` | Immutable home state, emotions, notifications, scenes | YAML, MQTT, Pillow, GPIO |
| `domogotchi.config` | YAML loading, validation, secret handling | Hardware or rendering |
| `domogotchi.emotions` | Deterministic emotion resolution, message selection | MQTT, display drivers |
| `domogotchi.rules` | Declarative condition evaluation, hysteresis, timing | Rendering, MQTT |
| `domogotchi.health` | Home health scoring and insufficient-data reporting | Rendering |
| `domogotchi.characters` | Character pack interface, built-in pixel packs, PNG pack loader | Display drivers |
| `domogotchi.render` | Bitmap fonts, layout, props, production renderer and modes | SPI/GPIO, MQTT |
| `domogotchi.hardware` | Display backends, Waveshare adapter, GPIO buttons, battery, telemetry | Rendering decisions |
| `domogotchi.mqtt` | Topic map, payloads, discovery, Paho transport | Rendering, rules internals |
| `domogotchi.app` | Orchestration, refresh policy, persistence, shutdown | Simulator HTTP details |
| `domogotchi.simulator` | Local preview server and simulator-only inputs | Waveshare drivers |

Third-party Waveshare driver files live in
`domogotchi/hardware/waveshare_epd/` and are kept close to their upstream form.
`hardware/waveshare.py` adapts them to the `DisplayBackend` interface and owns
the refresh policy. No hardware import happens unless a Waveshare backend is
selected, so the simulator and test suite run on any machine.

## Key interfaces

```python
class DisplayBackend(Protocol):
    def initialize(self) -> None: ...
    def display(self, image: Image.Image, *, partial: bool) -> None: ...
    def sleep(self) -> None: ...
    def close(self) -> None: ...

class CharacterPack(Protocol):
    id: str
    name: str
    def available_emotions(self) -> set[str]: ...
    def render(self, canvas: PixelCanvas, rect: Rect, emotion: str) -> None: ...

class BatteryProvider(Protocol):
    def read(self) -> BatteryStatus | None: ...

class Transport(Protocol):
    def start(self) -> None: ...
    def publish(self, topic: str, payload: str, *, retain: bool, qos: int) -> None: ...
    def stop(self) -> None: ...
```

Rules are declarative data, never code. A condition is a tree of sensor leaves
and `all` / `any` / `not` nodes. Evaluation is three-valued
(`true`, `false`, `unknown`) so unavailable sensors cannot silently satisfy a
`not` condition. Numeric leaves support hysteresis while a rule is active.

## Determinism and priorities

Requests for an emotion carry a source, priority, severity, creation time and
optional expiry. Resolution sorts by:

1. critical flag (real alerts always first),
2. priority,
3. severity,
4. source id (stable tie-break),
5. emotion id.

Manual overrides and scenes sit above ordinary automatic rules but below
critical alerts. Sleep mode and quiet hours affect display and notifications,
not the underlying rule state. Acknowledging a critical notification marks the
notification only; the rule continues to drive the emotion until its condition
clears.

## E-paper refresh policy

- Frames are composed in a logical landscape coordinate space and converted to
  1-bit before being handed to the display.
- `FrameComparator` hashes the raw monochrome buffer and skips identical frames.
- `RefreshPolicy` enforces a minimum interval for normal updates. Critical
  notifications may use a shorter critical interval but still obey a floor.
- Waveshare V2, V3 and V4 use their official partial-refresh path. A periodic
  full refresh is scheduled by time and by a partial-refresh counter to limit
  ghosting.
- The panel is put to sleep after a configurable idle period. Any new frame
  wakes and re-initializes it.
- SPI failures are caught, logged, published as an event and retried with
  exponential backoff. A display failure never crashes the pet or MQTT.
- Night mode and unchanged states suppress refreshes rather than polling.

## Configuration and secrets

Configuration is a single YAML file validated into frozen dataclasses before
any hardware or network access. Unknown keys are rejected with a path to the
offending value. MQTT credentials can come from environment variables
(`DOMOGOTCHI_MQTT_USERNAME`, `DOMOGOTCHI_MQTT_PASSWORD`) or a protected file
(`mqtt.password_file`). Secrets are never included in logs, discovery payloads,
state topics or error messages.

## Deployment

Two deployment modes share the same code, configuration and MQTT contract:

- **Native** (default): a systemd unit runs as the unprivileged `domogotchi`
  account with supplementary `gpio`, `spi` and `i2c` groups. The install script
  provisions SPI, an application tree in `/opt/domogotchi`, configuration in
  `/etc/domogotchi` and runtime state in `/var/lib/domogotchi`.
- **Container** (`install.sh --docker`): the application ships as a
  `linux/arm/v6` Docker image, like pwnagotchi did, so an update is `docker
  pull` instead of a reflash. The container unit runs with host networking and
  only the GPIO/SPI/I2C devices, a read-only filesystem and the same
  `/etc/domogotchi` and `/var/lib/domogotchi` mounts. See [Docker](docker.md).

Docker is optional; the native path needs no container runtime. A separate
container image still exists for desktop simulator development.

## Testing strategy

- Pure unit tests with an injected clock for timing, hysteresis and expiry.
- Rendering snapshot tests against committed 1-bit PNGs for every mode and
  character pack at more than one resolution.
- Paho payload tests for command validation, discovery entity definitions and
  topic uniqueness.
- Optional Mosquitto integration tests that start a real broker on a free port.
- Simulator HTTP tests that exercise the same renderer used on hardware.

Physical Waveshare panels are not exercised by CI. Hardware validation remains
a manual step described in `docs/hardware.md`.
