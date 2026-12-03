# Configuration reference

Domogotchi reads one YAML file at startup. The recommended location is
`/etc/domogotchi/config.yaml`; the CLI also accepts `--config PATH` and the
`DOMOGOTCHI_CONFIG` environment variable. A missing file falls back to the
built-in defaults (useful for rendering and simulator experiments), while an
explicitly requested missing path is an error.

Configuration is validated into immutable dataclasses before any hardware or
network access. Unknown keys are rejected with the dotted path of the offending
option, and type/range errors include an actionable message. Start from
[examples/config.yaml](../examples/config.yaml) or the minimal
[simulator configuration](../examples/config.simulator.yaml).

## Secrets

Never commit real credentials. Three options, in order of precedence:

1. Environment variables (highest priority):

   ```bash
   DOMOGOTCHI_MQTT_USERNAME=domogotchi
   DOMOGOTCHI_MQTT_PASSWORD=...
   ```

   Under systemd, put these in `/etc/domogotchi/secrets.env` (mode 0640,
   root:domogotchi) and point the unit's `EnvironmentFile` at it. The provided
   unit already does this.

2. A protected password file:

   ```yaml
   mqtt:
     username: domogotchi
     password_file: /etc/domogotchi/mqtt-password
   ```

   ```bash
   sudo install -m 0640 -o root -g domogotchi /dev/stdin /etc/domogotchi/mqtt-password
   ```

   Do not set both `password` and `password_file`. A file readable by group or
   others triggers a warning; `chmod 600`/`640` is recommended.

3. Inline `mqtt.password` for quick development only.

Passwords are redacted from diagnostics and structured logs and are never
included in MQTT discovery or state payloads. Environment overrides supported by
the loader:

| Variable | Overrides |
| --- | --- |
| `DOMOGOTCHI_CONFIG` | configuration file path |
| `DOMOGOTCHI_DEVICE_ID` | `device.id` |
| `DOMOGOTCHI_DEVICE_NAME` | `device.name` |
| `DOMOGOTCHI_LANGUAGE` | `device.language` |
| `DOMOGOTCHI_MQTT_HOST` | `mqtt.host` |
| `DOMOGOTCHI_MQTT_PORT` | `mqtt.port` |
| `DOMOGOTCHI_MQTT_USERNAME` | `mqtt.username` |
| `DOMOGOTCHI_MQTT_PASSWORD` | `mqtt.password` |
| `DOMOGOTCHI_MQTT_PREFIX` | `mqtt.prefix` |
| `DOMOGOTCHI_LOG_LEVEL` | `logging.level` |

## Top-level sections

```yaml
version: 1
device: { ... }
display: { ... }
mqtt: { ... }
home: { ... }
emotions: { ... }
health: { ... }
notifications: { ... }
buttons: [ ... ]
battery: { ... }
simulator: { ... }
logging: { ... }
characters: { ... }
scenes: { ... }
```

`version` must be `1` if present. Unknown top-level sections are errors.

## `device`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `id` | string | `home` | MQTT/device identifier; lowercase letters, digits, `-`, `_`, max 64. Must be unique per broker. |
| `name` | string | `Domogotchi` | Friendly name shown on screen and in Home Assistant. |
| `language` | `en`/`fr` | `en` | Locale for emotion labels and messages. |
| `timezone` | IANA zone | local | For night/quiet-hours windows and displayed time. |
| `character` | pack id | `cat` | Built-in or custom character pack. |
| `default_mode` | mode | `pet` | `auto`, `pet`, `dashboard`, `notification`, `night`, `offline`. |
| `persist_runtime` | bool | `true` | Persist character/mode/sleep/manual override in a small JSON file. |
| `state_file` | path | `/var/lib/domogotchi/runtime.json` | Runtime settings file; relative paths resolve to the config directory. |

Runtime persistence never stores one-shot notifications or temporary messages.

## `display`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `model` | string | `waveshare_2in13_v4` | `v2`, `v3`, `v4`, `simulator` and aliases. |
| `orientation` | 0/90/180/270 | `0` | Degrees counter-clockwise applied to the logical frame. |
| `width`, `height` | int | model/default | Simulator-only overrides (32–1024). Not allowed for real panels. |
| `spi_bus`, `spi_device` | int | `0`, `0` | Official driver SPI selection. |
| `spi_max_speed_hz` | int | `2000000` (V2), `4000000` (V3/V4) | SPI clock (100000–20000000). Lower it if the panel shows corruption. |
| `min_refresh_interval` | seconds | `15` | Minimum normal refresh interval. |
| `critical_min_refresh_interval` | seconds | `2` | Floor for critical notifications. |
| `full_refresh_interval` | seconds | `86400` | Periodic full refresh to reduce ghosting. |
| `partial_refresh_limit` | int | model default | Partial updates before a forced full refresh. |
| `sleep_after` | seconds | `0` | Idle seconds before display deep sleep; 0 disables. |
| `sleep_at_night` | bool | `false` | Put the display to sleep during night mode (uses at most 300s). |
| `show_clock` | bool | `true` | Show time in pet/dashboard/night modes. |
| `show_weather` | bool | `false` | Show optional weather temperature/condition in pet footer when home state provides it. |

Orientation and refresh behavior are described in [hardware](hardware.md) and
[display](display.md).

## `mqtt`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `enabled` | bool | `true` | Set false for a fully local simulator run. |
| `host` | string | `localhost` | DNS name, IPv4 or IPv6 address. |
| `port` | int | `1883` | Broker port. |
| `username`, `password`, `password_file` | string | none | Authentication; see secrets above. |
| `client_id` | string | `domogotchi-<device.id>` | MQTT client id; must be unique per broker. |
| `prefix` | topic prefix | `domogotchi` | Base topic; no `+`, `#` or whitespace. |
| `discovery_prefix` | topic prefix | `homeassistant` | Home Assistant discovery prefix. |
| `discovery_enabled` | bool | `true` | Publish native discovery configs. |
| `home_state_topic` | topic | `<prefix>/home/state` | Shared structured home state input for automatic mode. |
| `ha_status_topic` | topic | `homeassistant/status` | Rediscover when Home Assistant publishes `online`; empty disables. |
| `qos` | 0/1/2 | `1` | Publication/subscription QoS. |
| `retain_state` | bool | `true` | Retain the device state topic. |
| `retain_discovery` | bool | `true` | Retain discovery configs (required for HA to keep entities). |
| `keepalive` | seconds | `60` | MQTT keepalive. |
| `protocol` | `3.1.1`/`5` | `3.1.1` | MQTTv5 can suppress retained command delivery (`retainHandling=2`). |
| `reconnect_min`, `reconnect_max` | seconds | `1`, `120` | Paho reconnect backoff. |
| `connect_timeout` | seconds | `10` | Connection timeout. |
| `command_max_age` | seconds | `300` | Reject commands whose timestamp is older than this. |
| `stale_after` | seconds | `180` | Home state is stale after this; automatic mode switches to offline/waiting. |
| `rediscovery_interval` | seconds | `3600` | Periodic rediscovery; 0 disables the interval (connect/birth still rediscover). |
| `tls.enabled` | bool | `false` | Enable TLS. |
| `tls.ca_cert` | path | system CA | CA bundle. |
| `tls.certfile`, `tls.keyfile` | path | none | Client certificate pair (both or neither). |
| `tls.insecure` | bool | `false` | Disable certificate verification; development only. |

TLS paths are resolved relative to the config directory. If TLS is enabled and a
configured certificate file is missing, startup validation fails with the path.

## `home`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `mode` | `direct`/`automatic` | `direct` | Direct commands or declarative home-state rules. |
| `default_emotion` | emotion | `happy` | Fallback emotion when everything is normal. |
| `bored_after` | seconds | `1800` | Idle time before a low-priority bored mood; 0 disables. |
| `message_rotate_interval` | seconds | `300` | Rotate localized messages for a stable emotion; 0 disables. |
| `night.enabled` | bool | `true` | Enable night-time sleepy behavior. |
| `night.start`, `night.end` | `HH:MM` | `22:00`, `07:00` | Night window; wrap-around supported. |
| `night.mode` | mode | `night` | Display mode during night hours (`night`, `auto`, `pet`, `dashboard`). |
| `night.emotion` | emotion | `sleepy` | Emotion during night hours. |
| `quiet_hours.enabled` | bool | `false` | Enable quiet hours. |
| `quiet_hours.start`, `.end` | `HH:MM` | `22:00`, `07:00` | Quiet window. |
| `quiet_hours.suppress_noncritical_notifications` | bool | `true` | Keep info/warning notifications stored but not shown. |
| `quiet_hours.force_night_mode` | bool | `false` | Force night display during quiet hours. |

Critical alerts always override quiet hours and sleep mode.

### Rules

Rules are a list of declarative objects. Conditions evaluate to true, false or
unknown; unknown never fires a rule unless explicitly configured otherwise.

```yaml
home:
  mode: automatic
  rules:
    - id: co2_high                 # unique; letters, digits, . _ -
      description: optional text
      when:
        all:
          - sensor: co2
            above: 1200
          - any:
              - sensor: presence
                equals: home
              - sensor: window_open
                equals: true
          - not:
              sensor: vacation_mode
              equals: true
      for: "2m"                    # minimum continuous true duration
      hysteresis: 300              # relaxed threshold while active
      cooldown: 600                # seconds after firing before another fire
      edge: false                  # true = one-shot on false→true
      duration: 300                # emotion lifetime after activation
      window: "22:00-07:00"        # optional active time window (string or list)
      weekdays: [mon, tue, wed]    # optional day filter
      priority: 600
      severity: 70                 # 0..100 or info/warning/critical
      critical: false
      emotion: sick
      message: Could you open a window?
      mode: dashboard              # optional display mode action
      scene: alert                 # optional scene action
      on_missing: unknown          # unknown, true, false or ignore
      enabled: true
      notify:
        title: Stuffy air
        message: Open a window
        severity: warning
        expires_after: 600
        emotion: worried           # optional notification expression
        prop: warning              # optional shared prop
```

Condition leaf operators:

| YAML key | Meaning |
| --- | --- |
| `above`, `below`, `gte`, `lte` | Numeric comparisons (`>`, `<`, `>=`, `<=`). |
| `equals`, `not_equals` | Equality; booleans normalize `on/off/true/false`, presence normalizes `home/away`. |
| `in`, `not_in` | Value membership in a list. |
| `present: true/false` | Explicit availability check (missing is not unknown here). |
| `absent: true/false` | Inverse of present. |
| `op` + `value` | Alternative single-operator form; aliases such as `>`, `>=`, `==`, `!=` accepted. |
| `on_missing` | Leaf override: `unknown` (default), `true`, `false`, `ignore`. |
| `hysteresis` | Per-leaf override of the rule's hysteresis. |

Logical nodes can use `all`/`and`, `any`/`or`, and `not`. No expressions,
templates or Python are executed from configuration.

Timing semantics:

- `for` requires the condition to be continuously true; unknown/false resets it.
- While a rule is active, numeric `above`/`below`/`gte`/`lte` thresholds relax by
  `hysteresis` (for `above`, the effective threshold is `threshold - hysteresis`;
  for `below`, `threshold + hysteresis`).
- `duration` (or `edge: true` with the emotion's default) expires the emotion
  and suppresses re-firing while the condition stays true. When the condition
  becomes false, the rule can fire again after `cooldown`.
- `window` and `weekdays` use the configured device time zone.
- Missing sensors produce `unknown`, so `not` does not accidentally become true.
- Rules produce emotion requests; the emotion engine resolves competing requests
  by critical flag, priority, severity, then stable source id.
- Acknowledging a notification never deactivates a rule. The underlying condition
  continues to drive the emotion until it clears.

## `emotions`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `messages` | emotion → list | empty | Override built-in localized messages per emotion. |
| `random_messages` | bool | `true` | Pick a random message instead of always the first. |
| `seed` | int | random | Deterministic message selection (useful for tests). |

Message lists must be non-empty. English and French message catalogs ship in the
package; see [emotions](emotions.md).

## `health`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `enabled` | bool | `true` | Compute the home health score. |
| `weights` | category → number | see below | Non-negative weights; partial override merges defaults. |
| `disabled` | list | empty | Categories to exclude. |
| `min_categories` | int | `2` | Minimum available categories before reporting a score. |
| `thresholds` | category → thresholds | defaults | Tunable category thresholds. |

Default weights: air_quality 1.0, thermal 1.0, humidity 1.0, security 1.5,
energy 0.5, tasks 0.5, devices 0.5. Default thresholds and scoring formulas are
in [health score](health-score.md). Missing data is never healthy: unavailable
categories are listed as missing and the score becomes `null` when fewer than
`min_categories` are available.

## `notifications`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `default_duration` | seconds | `300` | Default info notification lifetime. |
| `warning_duration` | seconds | `600` | Warning lifetime. |
| `critical_duration` | seconds | `1800` | Critical lifetime. |
| `max_stored` | int | `10` | Recent notifications retained in memory. |
| `max_lifetime` | seconds | `86400` | Maximum command/rule notification or emotion TTL. |
| `suppress_noncritical_during_quiet_hours` | bool | `true` | Presentation suppression; notifications are still stored. |
| `notify_entity` | bool | `true` | Expose the Home Assistant MQTT notify entity. |

Expiry timestamps from MQTT are validated; an already-expired notification is
rejected. The application caps rule notification TTLs at `max_lifetime`.

## `buttons`

Optional list of objects:

```yaml
buttons:
  - pin: 5
    action: refresh
    edge: falling          # rising, falling or both
    bounce_ms: 250
    long_press_ms: 0
```

See [hardware](hardware.md) for actions and wiring. Duplicate pins are rejected.

## `battery`

```yaml
battery:
  provider: none           # none, sysfs, ina219 or mock
  poll_interval: 60
  sysfs:
    capacity_file: /sys/class/power_supply/ups/capacity
    status_file: /sys/class/power_supply/ups/status
    voltage_file: /sys/class/power_supply/ups/voltage_now
  ina219:
    bus: 1
    address: 0x43
    shunt_ohms: 0.1
    max_voltage: 4.2
    min_voltage: 3.0
```

`sysfs` requires a capacity and/or voltage file. `ina219` is experimental and
optional (`smbus2`). Battery/charging discovery entities are created only when
`provider != none`.

## `simulator`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `host` | string | `127.0.0.1` | Preview bind address. Avoid `0.0.0.0` on untrusted networks (no authentication). |
| `port` | int | `8080` | Preview port. |
| `open_browser` | bool | `false` | Open the local preview. |
| `save_frames` | bool | `false` | Save every rendered panel frame as PNG. |
| `frames_dir` | path | `simulator-frames` | Frame/save directory. |
| `inject_home_state` | bool | `true` | Allow the preview API to inject home state. |

## `logging`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `level` | level | `INFO` | DEBUG, INFO, WARNING, ERROR, CRITICAL. |
| `format` | `text`/`json` | `text` | Structured JSON logs with timestamps, levels, loggers and exceptions. |
| `file` | path | none | Optional rotating file log; parent directories are created when possible. |
| `max_bytes` | int | `1000000` | Rotating file size. |
| `backup_count` | int | `3` | Rotated files retained. |

Secrets are filtered from log messages. Paho's own debug logging is suppressed
above WARNING to avoid noisy protocol dumps.

## `characters`

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `custom_dirs` | list of paths | empty | Directories containing `<pack>/manifest.yaml`. |
| `allow_png` | bool | `true` | Allow manifest PNG packs. |

Custom directories must exist at validation time. See
[character packs](characters.md) for the manifest format.

## `scenes`

Named scene definitions can be selected over MQTT or used by rules:

```yaml
scenes:
  welcome_home:
    emotion: excited
    message: Welcome home, human!
    mode: pet
    duration: 120
    priority: 680
```

Scene names are normalized. A scene can expire; the current scene sensor
reports the active name. Scenes are above automatic rules and below critical
alerts/manual overrides.

## Time and duration formats

Durations accept seconds as numbers or strings such as `"90s"`, `"2m"`,
`"1h30m"` or `"1d"`. Times use `HH:MM` (or `HH:MM:SS`) in the configured time
zone. Windows can wrap midnight (`"22:00-07:00"`).

## Validation commands

```bash
domogotchi validate-config --config /etc/domogotchi/config.yaml
domogotchi validate-config --json --config ...
domogotchi doctor --config /etc/domogotchi/config.yaml
```

Validation failures exit non-zero and include the dotted path of the offending
value. Diagnostics never print passwords, tokens or secret files.
