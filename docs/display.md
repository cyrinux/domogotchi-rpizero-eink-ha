# Display engine and e-paper policy

The display engine is one production renderer used by the physical panel, the
simulator, CLI rendering and snapshot tests. There is no separate simulator
drawing implementation.

## Layout

Frames are composed in a logical landscape coordinate space (250 × 122 by
default) and converted to 1-bit before being handed to the driver. Layout uses
proportional rectangles and `split_h`/`split_v` helpers instead of hardcoded
positions, so the same layouts scale from 212 × 104 up to larger simulator
sizes. Margins, header/footer heights and bitmap font scale derive from the
actual frame dimensions.

### Pet mode

- Large creature centered in the body area.
- One or two short message lines below it.
- Small status line: indoor temperature/humidity/CO2, health, Wi-Fi and battery.
- Header with device name and optional clock; optional weather in the footer.

### Dashboard mode

- Smaller creature on the left, message underneath.
- Right-hand metric rows: temperature, humidity, CO2, home health and current
  household activity.
- Footer shows the current scene and age of the last home state.

### Notification mode

- Emotion-appropriate creature and optional prop on the left.
- Severity label, large title (wrapped up to two lines), multiline message and
  acknowledgement/expiry hint.
- Critical notifications use a shortened refresh floor and are never suppressed
  by quiet hours or sleep mode.

### Night mode

- Big clock and minimal chrome.
- Sleeping/default creature.
- No sensor dashboard clutter; display may enter deep sleep after idle time
  when `display.sleep_at_night` is enabled.

### Offline mode

- Confused or thinking creature depending on whether MQTT is disconnected or
  merely stale.
- Connection status and timestamp of the last valid home state.
- If the user manually selected an emotion or a noncritical notification exists,
  that content may be shown instead while the connection issue persists; critical
  alerts always win.

## First frame at boot (works without MQTT)

The very first tick after start always paints a complete frame — no Home
Assistant data, MQTT broker or automation is required. That frame tells you the
device is alive:

- **Header**: device name (uppercased from `device.name`) on the left and the
  `HH:MM` clock (from `display.show_clock`, default `true`) on the right.
- **Body**: without fresh data the display mode is `offline`, so you see the
  **OFFLINE** title, the creature, a status line (`DISCONNECTED` when MQTT is
  down, `WAITING` when connected but no fresh home state yet) and
  `LAST SEEN --`.
- **Footer**: battery percentage when a battery provider is configured plus the
  Wi-Fi signal bars when `/proc/net/wireless` reports an RSSI.

If the panel stays blank after boot, treat it as a wiring/driver problem, not a
Home Assistant one: check `domogotchi display-test`, SPI and the ribbon cable
(see `troubleshooting.md`).

### Blanking the panel at boot

The panel keeps the last image in its RAM through power cycles, so without help
you would see yesterday's frame until the first tick. `domogotchi run`
therefore blanks the panel in-process before the first tick: it initializes the
driver, drives the panel white (`Clear(0xFF)`) and immediately paints the first
frame, all inside the same service start. There is no separate
`ExecStartPre` process, so the window where the panel is white without anyone
holding GPIO/SPI is only the driver hand-off, and the first tick runs
immediately after `start()` instead of waiting for the one-second wake-up.

On the V2 panel the boot clear uses a full update, and the partial LUT is
rewritten register-by-register instead of calling `init()` a second time — a
repeated init re-asserts the full-update window/cursor and on some V2 revisions
leaves the panel blank after the clear. If the blank fails (SPI busy, GPIO
not ready), it is logged and the app starts normally; the first frame still
does a full refresh.

### V2 refresh sequence (pwnagotchi-compatible)

The V2 panel is brought up exactly as pwnagotchi did it:
`init(FULL_UPDATE)`, `Clear(0xFF)`, `init(PART_UPDATE)` once, then
`displayPartial()` for every frame. A full refresh is requested only every
`display.partial_refresh_limit` frames, after sleep/wake and after an SPI
error, and it uses the driver's `display()` call — the adapter never re-runs
`init()` per frame, because that sequence is known to leave some V2 revisions
blank. Starting through the boot-frame takeover (`domogotchi run`) paints the
first frame as a partial update, like pwnagotchi. V3/V4 use the upstream driver
sequence and the first frame is a full refresh.

Both paths keep every vendored driver file byte-identical to upstream. The
adaptations that matter for the panel are in the adapter:

- **SPI clock**: `display.spi_max_speed_hz` (default 2 MHz on V2, 4 MHz on
  V3/V4).
- **BUSY timeout**: the driver's unbounded `ReadBusy()` wait is wrapped with a
  10-second bound; a panel that never releases BUSY raises `DisplayError`
  ("the configured display.model probably does not match the panel revision")
  instead of hanging the process before MQTT starts.
- **GPIO errors**: `gpiozero.BadPinFactory` / `GPIOZeroError` (an unreadable
  `/dev/gpiochip0`, a missing lgpio working directory, a wrong
  `GPIOZERO_PIN_FACTORY`) are converted to `DisplayError` naming the resolved
  pin factory, instead of crash-looping the service.
- **Startup log**: the selected model, driver module, SPI bus/device and clock
  are logged at `INFO` when the panel initializes.

### Trying each panel revision

The panel revision printed on the back of the HAT module can be uncertain.
`display-test` accepts `--model` so each revision can be tried without editing
`config.yaml`:

```bash
sudo /opt/domogotchi/venv/bin/domogotchi display-test --model v2 --pattern text
sudo /opt/domogotchi/venv/bin/domogotchi display-test --model v3 --pattern text
sudo /opt/domogotchi/venv/bin/domogotchi display-test --model v4 --pattern text
```

Whichever command draws is the right revision; set it in `display.model`. An
unset `--model` uses the configured value.

`domogotchi blank-display` performs the same clear as a standalone command and
then puts the panel in deep sleep, for when you want the screen blank without
running the app (e.g. before shutdown):

```bash
/opt/domogotchi/venv/bin/domogotchi blank-display --config /etc/domogotchi/config.yaml [--settle 1]
```

`--settle` waits before deep sleep so the visible flash completes. On the
simulator model the command is a no-op.

## Fonts

The renderer ships an original hand-authored 5 × 7 monochrome bitmap font
(uppercase, lowercase, digits and punctuation) with integer scaling. There are
no anti-aliased system fonts, no font files at runtime and no subpixel
rendering. Text wraps and truncates with an ellipsis to fit rectangles. Accented
Latin characters are normalized to their base letters for the compact font.

## E-paper optimization

- **Frame comparison**: the raw 1-bit buffer is hashed; identical frames are not
  sent to the panel.
- **Event-driven rendering**: the app renders only when a display-relevant
  signature changes, when forced (refresh button/command), or on scheduled
  minute/telemetry changes. There is no animation loop.
- **Minimum intervals**: `display.min_refresh_interval` for normal updates;
  `display.critical_min_refresh_interval` for critical alerts. These floors
  protect the panel and reduce power use.
- **Partial refresh**: supported models use the official driver's partial path.
  The app requests partial updates when the backend supports them; on V2 the
  adapter never re-runs `init()` per frame (see above).
- **Full refresh**: startup, wake from sleep, SPI recovery, every
  `display.partial_refresh_limit` partial updates and every
  `display.full_refresh_interval` seconds.
- **Ghosting mitigation**: periodic full refresh plus display sleep; the V2/V3/
  V4 revisions have different panel behavior, so both limits are configurable.
- **Display sleep**: `display.sleep_after` idle seconds calls the driver's deep
  sleep. New content re-initializes and performs a full refresh.
- **SPI error recovery**: a refresh failure is logged, published as an event and
  retried with exponential backoff. The application never crashes because of a
  panel or SPI error; MQTT/commands continue to work.
- **Critical priority**: critical notifications bypass the normal minimum
  interval but still respect a small floor and the frame comparison.
- **Night mode**: minimal content and optional sleep reduce updates overnight.

## Orientation

`display.orientation` rotates the logical frame counter-clockwise by 0, 90, 180
or 270 degrees. 0/180 stay landscape for the driver's internal panel rotation;
90/270 produce the portrait buffer the official driver accepts directly. The
usual Pwnagotchi mounting uses 180. Test your mounting/orientation physically
(see [hardware](hardware.md)).

## Display backend interface

A display backend provides:

```python
class DisplayBackend:
    capabilities: DisplayCapabilities
    def initialize(self) -> None: ...
    def display(self, image, *, partial: bool = True) -> None: ...
    def sleep(self) -> None: ...
    def close(self) -> None: ...
```

`WaveshareDisplay` owns the official driver import, orientation, partial/full
policy and recovery. `SimulatedDisplay` stores the exact panel frame, optionally
saves PNGs and serves it through the simulator web UI. `MemoryDisplay` is used by
tests and CLI rendering.

To add a new panel, implement the interface, add a `DisplayInfo` model, and
choose it in `display.model`. Keep refresh-policy decisions in the adapter so
the renderer stays hardware-independent.

## Renderer interface

```python
class Renderer:
    def render(self, context: RenderContext) -> Image.Image: ...
```

`RenderContext` is immutable and contains the resolved emotion, character pack,
home state, health result, telemetry, notification, scene, locale, timestamp,
connection freshness and configuration. The renderer never reads MQTT or GPIO
directly. This makes frames deterministic and testable.

## Snapshot tests

Committed snapshots under `tests/snapshots/` cover every display mode, every
built-in character pack, a French frame and multiple resolutions. Regenerate
them intentionally with:

```bash
make snapshots
```

Review pixel changes before committing. CI compares exact 1-bit pixels.
