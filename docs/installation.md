# Installation and operations

## Raspberry Pi installation

Prerequisites:

- Raspberry Pi Zero W (ARMv6), Zero 2 W or a compatible Pi.
- Raspberry Pi OS Lite 32-bit, Bullseye or newer (Python ≥ 3.9).
- Waveshare 2.13-inch monochrome e-paper HAT V2/V3/V4.
- MQTT broker reachable from the Pi (Mosquitto is typical).
- Optional buttons, UPS/battery HAT.

```bash
git clone https://github.com/cyrinux/domogotchi-rpizero-eink-ha.git
cd domogotchi
sudo ./scripts/install.sh
```

The script is idempotent:

1. Installs Debian packages for Python, Pillow, PyYAML, spidev, gpiozero and
   RPi.GPIO (and paho-mqtt when packaged).
2. Creates the `domogotchi` system account, adds only the `gpio`/`spi` groups
   (and optionally `i2c`), and creates `/var/lib/domogotchi`.
3. Enables SPI in `/boot/firmware/config.txt` (backup is made) or
   `/boot/config.txt`; optionally enables I2C with `--enable-i2c`.
4. Copies the app to `/opt/domogotchi`, creates a virtual environment with
   `--system-site-packages`, installs the package without compiling native
   wheels, and checks Pillow/PyYAML/paho imports.
5. Installs `/etc/domogotchi/config.yaml` from the example only if it does not
   exist, and creates an empty `/etc/domogotchi/secrets.env` with restrictive
   permissions.
6. Installs the hardened systemd unit, enables it, restarts the service and
   prints next steps.

Options: `--enable-i2c`, `--skip-apt`, `--no-start`. Use `--skip-apt` only when
all Python/hardware dependencies are already present.

A reboot is required once if SPI/I2C was just enabled.

If you prefer not to install on the Pi interactively, build a pre-seeded SD
card image on your workstation with
[`scripts/build-image.sh`](sdcard-image.md); it asks for WiFi/MQTT details and
produces a raw `.img` (or `.img.xz`) ready for `dd`.

## Configure and validate

```bash
sudo nano /etc/domogotchi/config.yaml
sudo nano /etc/domogotchi/secrets.env
/opt/domogotchi/venv/bin/domogotchi validate-config --config /etc/domogotchi/config.yaml
/opt/domogotchi/venv/bin/domogotchi doctor --config /etc/domogotchi/config.yaml
sudo systemctl restart domogotchi
```

At minimum set:

- `device.id` (unique per broker)
- `mqtt.host`, credentials/secrets, TLS if needed
- `display.model` (v2/v3/v4)
- `home.mode` (`direct` or `automatic`)
- `device.language` and `device.character` if desired

Secrets should be in `/etc/domogotchi/secrets.env` (mode 0640,
root:domogotchi) or a protected `mqtt.password_file`. The systemd unit loads the
secrets file automatically.

## Service management

```bash
sudo systemctl status domogotchi
sudo systemctl restart domogotchi
sudo systemctl stop domogotchi
journalctl -u domogotchi -f
journalctl -u domogotchi --since "1 hour ago"
```

The unit runs as `domogotchi`, not root, with `gpio`/`spi` supplementary groups,
a strict filesystem, no new privileges, and writable access only to
`/var/lib/domogotchi`, `/var/log/domogotchi` and `/run/domogotchi`. It starts on
boot and restarts on failure.

Logs are also written to `/var/log/domogotchi/domogotchi.log` by default with
rotation. Use `logging.format: json` for structured JSON logs.

## CLI commands

After installation, use `/opt/domogotchi/venv/bin/domogotchi` (or activate the
venv). Commands:

```bash
domogotchi run --config /etc/domogotchi/config.yaml
domogotchi simulate --config examples/config.simulator.yaml
domogotchi validate-config --config /etc/domogotchi/config.yaml [--json]
domogotchi doctor --config /etc/domogotchi/config.yaml [--no-mqtt] [--json]
domogotchi characters --config /etc/domogotchi/config.yaml
domogotchi render --emotion happy --character cat --mode pet --output frame.png
domogotchi preview --out preview --character all --mode pet --emotion all
domogotchi display-test --config /etc/domogotchi/config.yaml [--pattern all]
domogotchi blank-display --config /etc/domogotchi/config.yaml [--settle 1]
domogotchi discovery --config /etc/domogotchi/config.yaml
domogotchi version
```

`doctor` checks Python/package versions, SPI/GPIO dependencies, SPI device,
hardware groups, runtime state path, locale, character packs, battery provider,
time zone and MQTT TCP reachability. It never prints secrets.

`display-test` uses the real driver and is intended for a physically connected
panel. With `display.model: simulator` it writes test patterns to PNG files
instead.

`blank-display` drives the panel white and puts it in deep sleep, for when you
want the screen blank without running the app. `domogotchi run` already blanks
the panel in-process before painting its first frame. With
`display.model: simulator` the command is a no-op.

## Upgrade

The installer is idempotent and is the supported upgrade path:

```bash
cd /path/to/domogotchi
git pull --ff-only
sudo ./scripts/install.sh
sudo systemctl restart domogotchi   # installer restarts by default
```

The script preserves `/etc/domogotchi/config.yaml` and secrets. Back up your
configuration before major upgrades. Review `CHANGELOG.md` for behavior changes
(topic payloads, defaults, entity ids).

For a source checkout upgrade without the installer:

```bash
sudo /opt/domogotchi/venv/bin/python -m pip install --no-deps --upgrade /path/to/domogotchi
sudo systemctl restart domogotchi
```

## Uninstall

```bash
sudo ./scripts/uninstall.sh           # removes app + service, keeps config/state/logs
sudo ./scripts/uninstall.sh --purge   # also removes config/state/logs and the service account
```

SPI/I2C enablement in `config.txt` is left in place; disable it with
`raspi-config` if desired. The installer made a backup at
`config.txt.domogotchi.bak`.

## Hardware permissions

- The service account needs `gpio` (GPIO/buttons) and `spi` (panel) groups.
- INA219 battery access needs the `i2c` group and I2C enabled
  (`--enable-i2c`).
- Do not run Domogotchi as root. The provided unit and installer use a dedicated
  account.
- `doctor` reports the missing group/dependency with the Debian package hint.

## Performance and power

- Use `display.min_refresh_interval` to reduce panel writes; e-paper refresh is
  the dominant energy cost.
- `display.sleep_after` enables deep sleep after inactivity; new content wakes
  and full-refreshes.
- Night mode and quiet hours reduce updates and notifications.
- The ARMv6 Zero W can run the app; rendering is event-driven and small.
- Avoid excessive message rotation/clock updates if running from a small
  battery; tune `home.message_rotate_interval` and refresh intervals.

## Offline operation

The app never requires internet access. MQTT can be a local broker, Home
Assistant can be local, and all rendering/locales/assets are packaged. The
optional AI personality feature is external and not required.

## Security notes

- Keep configuration and secrets files owned by root and readable only by the
  `domogotchi` group (`0640`); password files `0600`/`0640`.
- The simulator preview has no authentication; bind it to loopback or protect it
  with a firewall/reverse proxy.
- MQTT TLS is supported, including client certificates. Do not enable
  `tls.insecure` outside development.
- The systemd sandbox is intentionally strict; if you add extra hardware paths,
  extend `ReadWritePaths`/groups thoughtfully.
- Never paste credentials into issues or logs.
