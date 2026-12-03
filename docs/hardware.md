# Hardware compatibility

Domogotchi is designed for the hardware people already own for Pwnagotchi: a
Raspberry Pi Zero-family board and a Waveshare 2.13-inch monochrome e-paper HAT.
No buttons, sensors or extra radios are required.

## Raspberry Pi

| Board | Architecture | Status | Notes |
| --- | --- | --- | --- |
| Raspberry Pi Zero W | ARMv6 (armv6l) | Supported target | Use Raspberry Pi OS Lite 32-bit; prefer Debian packages for Pillow/PyYAML/spidev to avoid native builds |
| Raspberry Pi Zero 2 W | ARMv8 (aarch64) in 32-bit OS | Supported target | Raspberry Pi OS Lite 32-bit; same pinout as Zero W |
| Raspberry Pi Zero (no Wi-Fi) | ARMv6 | Works with USB Ethernet or an external network adapter | MQTT needs a network path |
| Raspberry Pi 3/4/5 | armv7l/aarch64 | Should work with the same HAT | Untested by CI; useful for development |

Recommended operating system: **Raspberry Pi OS Lite 32-bit**, Bullseye or newer.
Python 3.9 or newer is required (`zoneinfo`, `Path.is_relative_to`). The
installer uses the Debian `python3-pil`, `python3-yaml`, `python3-spidev`,
`python3-gpiozero` and `python3-rpi.gpio` packages inside a
`--system-site-packages` virtual environment, avoiding source builds on the
original ARMv6 Zero.

Docker is optional: the native installer is the simplest path, and the
application can also run as a container image (like pwnagotchi did) so updates
are a pull instead of a reflash — see [Docker](docker.md). Bettercap, monitor
mode and the Pwnagotchi operating system are not used.

### Dependency availability (ARMv6)

| Component | Pi OS source | Notes |
| --- | --- | --- |
| Python 3.9+ | `python3` | Bullseye/Bookworm/Trixie; Python 3.9 is tested by the project |
| Pillow | `python3-pil` apt (or piwheels wheel) | Avoids compiling on ARMv6 |
| PyYAML | `python3-yaml` apt | Avoids compiling the C extension |
| Paho MQTT | `python3-paho-mqtt` apt or pure-Python pip package | No native extension |
| spidev | `python3-spidev` apt | Optional hardware extra |
| gpiozero | `python3-gpiozero` apt | Official driver GPIO layer (lgpio factory) |
| lgpio | `python3-lgpio` + `python3-rpi-lgpio` apt | gpiozero backend on Bookworm/Trixie |
| RPi.GPIO | `python3-rpi.gpio` apt, optional | Buttons; install failure is non-fatal |
| smbus2 | pip optional extra | Only for the experimental INA219 battery provider |

The installer uses `python3 -m venv --system-site-packages` and installs the
project with `--no-deps`, so it consumes the Debian packages and does not build
Pillow/PyYAML natively. This is the recommended path for the original Zero W.

## E-paper display revisions

| `display.model` | Panel | Resolution | Partial refresh | Driver |
| --- | --- | --- | --- | --- |
| `waveshare_2in13_v2` (aliases `v2`, `waveshare_v2`) | Waveshare 2.13in V2 | 250 × 122 | Yes | Official Waveshare V2 driver |
| `waveshare_2in13_v3` (aliases `v3`, `waveshare_v3`) | Waveshare 2.13in V3 | 250 × 122 | Yes | Official Waveshare V3 driver |
| `waveshare_2in13_v4` (aliases `v4`, `waveshare_v4`) | Waveshare 2.13in V4 | 250 × 122 | Yes | Official Waveshare V4 driver |
| `simulator` | Desktop preview | Configurable | n/a | Production renderer into a simulated backend |

The official driver sources are vendored in
`src/domogotchi/hardware/waveshare_epd/` with their MIT headers preserved. Only
`epdconfig.py` was lightly adapted: hardware imports are lazy and the SPI
bus/device/clock are configurable. Everything else (BUSY timeout, GPIO error
mapping, refresh sequence) lives in the adapter, so the drivers stay
byte-identical to upstream: <https://github.com/waveshareteam/e-Paper>.

The reference unit for this project is a **Raspberry Pi Zero W Rev 1.1** with a
**Waveshare 2.13" V2** panel (`display.model: waveshare_2in13_v2`,
`orientation: 180`), which is the revision pwnagotchi drove at 2 MHz SPI
(`VERSIONS.md`). The revision is assumed from the previous installation, not
read from the sticker: confirm it by trying each revision with
`domogotchi display-test --model v2|v3|v4`.

### Wiring and SPI

The standard Waveshare HAT uses these BCM pins:

| Signal | BCM GPIO |
| --- | --- |
| RST | 17 |
| DC | 25 |
| CS | 8 (SPI CE0) |
| BUSY | 24 |
| PWR | 18 |

Enable SPI with `sudo raspi-config` (Interface Options → SPI → Yes) or the
installer's idempotent `dtparam=spi=on` edit. Check `/dev/spidev0.0` exists.
The service account must be in the `gpio`, `spi` and `i2c` groups; the installer
does this.

### GPIO access and lgpio

On Raspberry Pi OS the official driver talks to GPIO through gpiozero, which
must resolve to the **lgpio** pin factory; the `python3-rpi-lgpio` package
provides the shim on Bookworm/Trixie kernels. lgpio needs:

- the `GPIOZERO_PIN_FACTORY=lgpio` environment (the unit and installer set it),
- a writable working directory for its notification pipes: `LG_WD`
  (the unit sets `LG_WD=/run/domogotchi` with `RuntimeDirectory=domogotchi`),
- access to `/dev/gpiochip0` (group `gpio`).

Systemd's default device policy closes every device not explicitly allowed:
`ProtectClock=true` (or `PrivateDevices=true`) silently closes
`/dev/spidev0.0`, `/dev/gpiochip0` and `/dev/gpiomem`, which makes the panel
stay blank. The shipped unit deliberately omits both; check with
`systemctl show domogotchi -p DevicePolicy -p DeviceAllow`.

### SPI clock

| Revision | Default clock |
| --- | --- |
| V2 (`waveshare_2in13_v2`) | 2 MHz (pwnagotchi's working value) |
| V3, V4 (`waveshare_2in13_v3`, `waveshare_2in13_v4`) | 4 MHz (upstream driver) |

Override with `display.spi_max_speed_hz` if the panel shows corruption.

### Orientation

`display.orientation` accepts 0, 90, 180 and 270 degrees counter-clockwise.
The usual Pwnagotchi mounting uses 180. 90/270 are supported by rendering a
portrait buffer for the driver, but this path has not been physically validated
on every panel revision; check it on your own hardware before relying on it.

### Refresh behavior and ghosting

The adapter enforces:

- partial refresh when the model supports it,
- a full refresh on startup, after sleep/wake, on SPI recovery, after
  `partial_refresh_limit` partial updates, and after
  `full_refresh_interval` seconds,
- a minimum interval between normal refreshes (`min_refresh_interval`),
- a shorter but non-zero floor for critical notifications
  (`critical_min_refresh_interval`),
- frame comparison so identical frames are never sent,
- display deep sleep after `sleep_after` idle seconds.

Waveshare recommends periodic full refreshes to limit ghosting; the defaults
use 24 hours and 80 partial updates. Adjust for your panel's behavior. The app
does not run animations or fast refresh loops.

## Optional buttons

Buttons are optional. Configure a list of BCM pins wired to ground (active-low,
internal pull-up). Supported actions:

- `refresh`
- `acknowledge`
- `sleep_toggle`
- `next_character`
- `next_mode`
- `toggle_night`
- `emotion:<emotion>` (for example `emotion:love`)
- `character:<pack-id>`
- `mode:<auto|pet|dashboard|notification|night|offline>`

Long presses are supported with `long_press_ms`; edges can be `falling`,
`rising` or `both`. GPIO access is lazy: on a desktop or a machine without
`RPi.GPIO`, the service logs a warning and continues normally.

## Optional battery/UPS HATs

Domogotchi works on USB power without any battery hardware. Three providers are
available:

- `none` (default): no battery entities are discovered.
- `sysfs`: read `capacity`, `status` and/or `voltage_now` files from a UPS HAT.
- `ina219`: an experimental I2C INA219 provider using `smbus2`, with a
  configurable voltage range. It has not been validated against physical UPS
  HATs by this project.

`mock` exists for simulator/testing. Battery and charging entities are only
published in Home Assistant discovery when a provider other than `none` is
configured. If a provider fails, the app continues without battery data rather
than crashing.

## Power and performance

- The original ARMv6 Zero W can run Domogotchi; rendering happens only on state
  changes and no animation loop is used.
- A 1-bit 250 × 122 frame is tiny; the app does not use a database or browser
  engine.
- E-paper refresh is the dominant power cost. Use a sensible
  `min_refresh_interval`, enable display sleep for battery operation, and avoid
  frequent message rotation if you need maximum runtime.
- USB power is sufficient. A UPS/battery HAT is optional; do not rely on
  Domogotchi for critical power monitoring.

## Physical validation checklist

CI cannot exercise SPI, GPIO or a real panel. Before declaring an installation
good, manually verify:

1. `domogotchi doctor --config /etc/domogotchi/config.yaml` reports SPI device,
   hardware dependencies and groups as OK (MQTT reachable).
2. `domogotchi display-test --config ...` shows border, stripes, checker and
   text patterns on the panel.
3. The first real frame is upright for your mounting orientation.
4. Partial refreshes look clean and a full refresh clears ghosting after the
   configured interval.
5. Buttons produce the intended actions (if fitted).
6. Battery/charging values are plausible (if fitted).
7. Rebooting the Pi brings the service and pet back automatically.
8. Unplugging the broker/network shows offline mode, then recovery when the
   broker returns.

Record your board/display combination in an issue if you validate it; this
repository does not claim physical validation for any specific panel.
