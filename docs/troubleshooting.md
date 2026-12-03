# Troubleshooting

Start with:

```bash
sudo systemctl status domogotchi
journalctl -u domogotchi -f
/opt/domogotchi/venv/bin/domogotchi doctor --config /etc/domogotchi/config.yaml
/opt/domogotchi/venv/bin/domogotchi validate-config --config /etc/domogotchi/config.yaml
```

`doctor` reports Python/package versions, SPI/GPIO dependencies, SPI device,
hardware groups, state/log paths, locale, character packs, battery, time zone and
MQTT reachability. It never prints secrets.

## Nothing appears on the e-paper display

- Confirm the display model (`v2`, `v3` or `v4`) matches the HAT revision.
  The panel revision is printed on the back of the module or in the Waveshare
  documentation.
- Confirm SPI is enabled: `ls /dev/spidev0.0`; run `sudo raspi-config` → Interface
  Options → SPI if missing, then reboot.
- Confirm the service account is in `gpio`/`spi` groups:
  `id domogotchi`.
- Run `domogotchi display-test --config ...`. It initializes the driver and shows
  patterns. If it fails, the error includes dependency/wiring hints.
- Check the ribbon cable orientation and the HAT seating.
- If you see a blank but powered panel, try a full refresh by restarting the
  service or pressing the Refresh button.
- At boot the app draws a frame immediately, even with no MQTT broker or Home
  Assistant data: header with device name + clock, an **OFFLINE** screen with
  `DISCONNECTED`/`WAITING` and `LAST SEEN --`, plus Wi-Fi bars and battery in
  the footer. Seeing that confirms the panel works; a still-blank panel is a
  hardware/driver issue, not a Home Assistant one.
- If the image is upside down, set `display.orientation` (usually 180 for the
  Pwnagotchi mounting).
- If an old/power-on image stays visible before the first frame, check
  `journalctl -u domogotchi` for `startup blank frame: ...` and
  `initialized Waveshare ... display`. A failed blank (`could not blank the
  panel at start`) is non-fatal: the app still starts and the first frame does a
  full refresh.
- Some panels need a longer busy wait; the official driver is used and the app
  retries SPI errors. Check logs for `display refresh failed` and `display
  recovered`.

### Diagnosing a blank panel on the service (not just as root)

`display-test` run as root proves the panel and wiring; the service runs as the
`domogotchi` user inside a systemd sandbox, which can still close the hardware.

1. `journalctl -b -u domogotchi | grep -E 'initialized Waveshare|blank frame|pin factory'`.
   The `initialized Waveshare display: model=… driver=… spi=… at … Hz` line
   confirms which revision and driver the service actually uses.
2. `systemctl show domogotchi -p DevicePolicy -p DeviceAllow`. Under the default
   device policy (`DevicePolicy=auto`) `DeviceAllow=` entries *close* everything
   else. `ProtectClock=true` adds `DeviceAllow=char-rtc r` implicitly, which
   closes `/dev/spidev0.0`, `/dev/gpiochip0` and `/dev/gpiomem`. The shipped unit
   no longer sets it; do not add `ProtectClock` or `PrivateDevices`.
3. Look for `Unable to load any default pin factory`, `can not open gpiochip`
   or `PinFactoryFallback`. The adapter now reports these as a `display:` error
   with the pin factory name. Fixes: `Environment=GPIOZERO_PIN_FACTORY=lgpio`,
   `Environment=LG_WD=/run/domogotchi` with `RuntimeDirectory=domogotchi`,
   `python3-lgpio`/`python3-rpi-lgpio`, and the `gpio`/`spi`/`i2c` groups.
   lgpio writes `.lgd-nfy*` pipes into `$LG_WD`; a read-only working directory
   (`/opt/domogotchi`) breaks it.
4. `domogotchi doctor` now checks `/dev/gpiochip0` access, the resolved gpiozero
   pin factory and write access to the lgpio working directory.
5. The panel BUSY pin never releasing gives
   `panel BUSY pin did not release within 10s` after about ten seconds instead of
   hanging forever — a strong hint that `display.model` is the wrong revision.
   Try `domogotchi display-test --model v2|v3|v4`.
6. If the panel works as root but not in the container, run the unit once with
   `--privileged` (what pwnagotchi used) to separate driver problems from
   device-access problems (see [Docker](docker.md)).

## Ghosting / faint partial updates

E-paper panels accumulate ghosting. The app forces full refreshes after
`display.partial_refresh_limit` partial updates and every
`display.full_refresh_interval` seconds. Lower these values if needed, or run a
manual refresh. V2/V3/V4 panel behavior differs; use the revision-specific
recommendations. Avoid very short refresh intervals.

## Service exits or restarts repeatedly

- Check `journalctl -u domogotchi`.
- Configuration errors are printed with dotted paths; run
  `validate-config`.
- Missing hardware dependencies produce an actionable display error; the app
  should continue running headless and retry. Install `python3-spidev` and
  `python3-gpiozero`.
- A permission error on `/var/lib/domogotchi` or logs usually means the service
  account/groups or StateDirectory setup are wrong. Re-run the installer.
- The app catches display/MQTT failures internally; a crash is usually a Python
  dependency or config problem, not a temporary hardware issue.

## MQTT connection problems

- `doctor` checks TCP reachability; verify host/port/DNS/IPv6.
- Check broker logs and credentials. Use `mosquitto_sub`/`mosquitto_pub` from
  the Pi to confirm auth/TLS.
- TLS: verify CA/cert/key paths and certificate names; do not use insecure mode
  in production.
- Multiple devices need unique `device.id` and client ids.
- On reconnect, Domogotchi republishes availability, state and discovery. Check
  the retained availability topic is `online`.
- If the broker restarts, Paho reconnects with backoff; no restart should be
  needed.
- Commands older than `mqtt.command_max_age` are rejected; check sender clocks.
  Retained command messages without timestamps are ignored by design.

## Home Assistant does not discover the device

- Ensure Home Assistant's MQTT integration points at the same broker.
- Ensure MQTT discovery is enabled in Home Assistant and
  `mqtt.discovery_enabled` is true.
- Subscribe to `homeassistant/#` to see retained discovery configs.
- Check `domogotchi/<device>/availability` is `online`.
- If you changed `device.id`, old retained discovery topics remain; remove the
  old device or clear retained topics.
- Home Assistant birth message triggers rediscovery; you can also restart the
  service.

## Wrong emotion or unstable mood

- In automatic mode, check the structured home state topic and the rule's
  thresholds/hysteresis.
- Missing sensors produce unknown and do not fire rules by default; use
  `on_missing` deliberately.
- Critical alerts override manual/sleep/night; check active rules/notifications
  in the state payload and events.
- Manual emotion override may still be active (`manual_override` in state);
  send `emotion/set` `auto`.
- Sleep mode/quiet hours suppress noncritical notifications; critical alerts
  remain visible.
- The state payload includes `source` and `priority` to explain the resolution.

## Notification does not appear

- Expired/too-long notifications are rejected; check the command timestamps and
  `notifications.max_lifetime`.
- Noncritical notifications are stored but hidden during sleep/quiet hours.
- Critical notifications should always appear; if not, verify the JSON severity
  is exactly `critical`.
- A retained old notification command is deliberately ignored; publish it without
  retain or with a fresh timestamp.

## Buttons do not work

- Buttons must be wired to ground (active-low) with internal pull-ups.
- Ensure `RPi.GPIO` is installed and the service account is in the `gpio` group.
- Check for duplicate pin configuration (`validate-config` rejects duplicates).
- On a desktop, buttons are unavailable and the app logs a warning; use the
  simulator UI instead.

## Battery readings are missing or wrong

- Battery entities are only discovered when `battery.provider` is not `none`.
- `sysfs` paths depend on your UPS HAT; verify the files exist and contain
  capacity/status/voltage.
- `ina219` is experimental and requires `smbus2`, I2C enabled and the right bus
  address/shunt/voltage range. Validate with `i2cdetect -y 1`.
- Provider failures are non-fatal; the app continues without battery data.

## Simulator issues

- If the port is busy, use `--port 8092` or another free port.
- The preview has no authentication; bind to `127.0.0.1` unless protected.
- If the frame does not update, check the app process/log and that `/api/state`
  responds.
- For a completely offline run use `--no-mqtt`; automatic mode without injected
  home state shows the offline/waiting view by design.
- In a container, use `-p 8080:8080` and open `http://127.0.0.1:8080/`.

## Logs and diagnostics privacy

Passwords/secrets are filtered from logs. `doctor` only reports reachability and
dependency status. If you share logs in an issue, still review them for local
hostnames, broker addresses or entity names.
