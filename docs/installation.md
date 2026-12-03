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

### Container mode

`sudo ./scripts/install.sh --docker` installs the host side of the container
payload instead of a native virtual environment: `docker.io`, the hardware
groups, `/etc/domogotchi` and `/var/lib/domogotchi`, SPI/I2C in `config.txt`,
the container unit and the daily update timer. A `docker save` tarball can be
loaded with `--container-tar PATH`; otherwise the image is pulled. The native
`domogotchi.service` is removed so the two never run at once. See
[Docker](docker.md).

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

The unit runs as `domogotchi`, not root, with `gpio`/`spi`/`i2c` supplementary
groups, a strict filesystem, no new privileges, and writable access only to
`/var/lib/domogotchi`, `/var/log/domogotchi` and `/run/domogotchi`. It sets
`GPIOZERO_PIN_FACTORY=lgpio` and `LG_WD=/run/domogotchi`, and deliberately does
not set `ProtectClock`/`PrivateDevices` (both close the SPI/GPIO devices and
blank the panel). It starts on boot and restarts on failure.

In container mode the same commands manage `domogotchi-docker.service`, and
`systemctl list-timers domogotchi-update.timer` shows the daily image update.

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
domogotchi display-test --config /etc/domogotchi/config.yaml [--pattern all] [--model v2|v3|v4]
domogotchi blank-display --config /etc/domogotchi/config.yaml [--settle 1]
domogotchi discovery --config /etc/domogotchi/config.yaml
domogotchi version
```

`doctor` checks Python/package versions, SPI/GPIO dependencies, the SPI device
and clock, `/dev/gpiochip0` access, the resolved gpiozero pin factory, the lgpio
working directory, hardware groups, runtime state path, locale, character
packs, battery provider, time zone and MQTT TCP reachability. It never prints
secrets.

`display-test` uses the real driver and is intended for a physically connected
panel. With `display.model: simulator` it writes test patterns to PNG files
instead. `--model v2|v3|v4` overrides the configured revision for that run, so
each HAT revision can be tried without editing `config.yaml`; the command
prints the model, driver module and SPI clock it used.

`blank-display` drives the panel white and puts it in deep sleep, for when you
want the screen blank without running the app. `domogotchi run` already blanks
the panel in-process before painting its first frame. With
`display.model: simulator` the command is a no-op.

## Upgrade

Native mode: the installer is idempotent and is the supported upgrade path:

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

Container mode: `sudo domogotchi-update` (also runs daily) pulls the new image,
keeps the running one as `:previous` and rolls back if the new container does
not come up. Change the followed tag in `/etc/domogotchi/container.env`. See
[Docker](docker.md).

## Uninstall

```bash
sudo ./scripts/uninstall.sh           # removes app + service (native or container), keeps config/state/logs
sudo ./scripts/uninstall.sh --purge   # also removes config/state/logs, the service account and the container image
```

The uninstaller detects both modes: it stops and removes the container unit
and update timer as well as the native unit.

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
