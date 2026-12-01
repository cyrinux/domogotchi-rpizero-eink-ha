# MQTT protocol

MQTT is the primary communication protocol. Domogotchi publishes its own state
and Home Assistant discovery configs, subscribes to one-shot commands, and (in
automatic mode) consumes a shared structured home-state topic.

## Topic structure

With the default `mqtt.prefix: domogotchi` and `device.id: living-room`:

| Topic | Direction | Retained by Domogotchi | Purpose |
| --- | --- | --- | --- |
| `domogotchi/living-room/availability` | publish | yes | `online` / `offline`; LWT is `offline` |
| `domogotchi/living-room/state` | publish | yes (configurable) | Current emotion, message, scene, mode, health, notification, home summary |
| `domogotchi/living-room/telemetry` | publish | no | Wi-Fi, uptime, CPU temperature, battery, charging, version |
| `domogotchi/living-room/events` | publish | no | Non-retained lifecycle events (rule transitions, notifications, errors) |
| `domogotchi/living-room/emotion/set` | subscribe | no | Manual emotion override or `auto` |
| `domogotchi/living-room/message/set` | subscribe | no | Temporary custom message |
| `domogotchi/living-room/scene/set` | subscribe | no | Apply a scene name or scene object |
| `domogotchi/living-room/character/set` | subscribe | no | Select a character pack |
| `domogotchi/living-room/mode/set` | subscribe | no | Select display mode (`auto`, pet, dashboard, notification, night, offline) |
| `domogotchi/living-room/notification/set` | subscribe | no | Display a notification (also the HA notify entity command topic) |
| `domogotchi/living-room/refresh/set` | subscribe | no | Force a display refresh |
| `domogotchi/living-room/acknowledge/set` | subscribe | no | Acknowledge current/all notifications |
| `domogotchi/living-room/sleep/set` | subscribe | no | Sleep switch (`ON`/`OFF`) |
| `domogotchi/home/state` | subscribe | not by Domogotchi | Shared structured home state for automatic mode (configurable) |
| `homeassistant/<component>/domogotchi_<device_id>/<entity>/config` | publish | yes | Native Home Assistant discovery |

Topic prefixes are configurable. Multiple Domogotchi devices can share a broker
and the same home-state topic; each has its own `<device_id>` state/command
topics and a unique discovery node (`domogotchi_<device_id>`).

## State payload

Example `.../state` retained JSON:

```json
{
  "device_id": "living-room",
  "version": "0.1.0",
  "timestamp": "2026-01-01T20:30:00Z",
  "emotion": "sick",
  "emotion_label": "sick",
  "message": "Could you open a window?",
  "source": "rule:co2_high",
  "priority": 600,
  "severity": 70,
  "critical": false,
  "acknowledged": false,
  "scene": "home",
  "character": "cat",
  "display_mode": "auto",
  "effective_display_mode": "pet",
  "manual_override": null,
  "sleep_mode": false,
  "health": {
    "score": 82,
    "status": "ok",
    "categories": {
      "air_quality": {"score": 72, "weight": 1.0, "detail": "CO2 950ppm"},
      "thermal": {"score": 100, "weight": 1.0, "detail": "21.0C"}
    },
    "missing": ["energy"]
  },
  "notification": {
    "id": "rule:co2_high:1767290000:1",
    "title": "Stuffy air",
    "message": "Could you open a window?",
    "severity": "warning",
    "emotion": "sick",
    "created_at": "2026-01-01T20:30:00Z",
    "expires_at": "2026-01-01T20:40:00Z",
    "acknowledged": false,
    "source": "rule:co2_high"
  },
  "home": {
    "connected": true,
    "fresh": true,
    "last_update": "2026-01-01T20:29:50Z",
    "age_s": 10,
    "presence": "home",
    "people_home": 2,
    "sensors": {
      "temperature": {"value": 21.4, "state": "ok", "unit": "C"},
      "co2": {"value": 950, "state": "ok", "unit": "ppm"}
    }
  },
  "rules_active": ["co2_high"]
}
```

`health.score` is `null` when data is insufficient. Home Assistant numeric
sensors treat a null/None payload as unknown/unavailable rather than healthy.
`notification` may be the latest acknowledged notification so HA can reflect
acknowledgement state.

### Telemetry payload

```json
{
  "wifi_rssi": -61,
  "uptime_s": 12345,
  "cpu_temp_c": 47.3,
  "battery_percent": 87,
  "charging": false,
  "version": "0.1.0",
  "hostname": "raspberrypi",
  "captured_at": "2026-01-01T20:30:00Z"
}
```

### Events payload

```json
{
  "event": "rule_activated",
  "timestamp": "2026-01-01T20:30:00Z",
  "version": "0.1.0",
  "rule_id": "co2_high",
  "emotion": "sick",
  "reason": "CO2 above 1200 ppm for two minutes"
}
```

Events are non-retained and informational. External systems should use the
command topics to change the pet.

## Structured home state (automatic mode)

Domogotchi subscribes to `mqtt.home_state_topic` (default
`domogotchi/home/state`). The payload is a JSON object. Only send selected
sensors—there is no need to publish the whole Home Assistant database.

```json
{
  "timestamp": "2026-01-01T20:30:00Z",
  "presence": "home",
  "people_home": 2,
  "sensors": {
    "temperature": {"value": 21.4, "unit": "C"},
    "humidity": {"value": 46, "unit": "%"},
    "co2": {"value": 812, "unit": "ppm"},
    "pm25": 8,
    "noise": {"value": 45, "unit": "dB"},
    "power": {"value": 240, "unit": "W"},
    "water_leak": false,
    "smoke": false,
    "window_open": false,
    "plant_moisture": {"value": 32, "state": "ok"}
  },
  "activities": {"vacuum": "cleaning"},
  "tasks": {"dishwasher": "done", "washing_machine": "running"},
  "security": {"water_leak": false, "smoke": false},
  "energy": {"power": 240},
  "weather": {"condition": "clear", "temperature": 12},
  "devices": {"broker": true, "living_room_sensor": true}
}
```

Sensor values may be scalars or objects with `value`, `state`, `unit` and
optional `updated_at`/attributes. Supported states are `ok`, `missing`,
`unavailable` and `unknown`; a null value is treated as missing. Common aliases
(`temperature`/`indoor_temperature`/`temp`, `water_leak`/`leak`, etc.) are
resolved by the home state engine.

The `timestamp` is optional; if present it must not be far in the future. Home
state older than `mqtt.stale_after` is treated as stale: automatic mode shows
waiting/offline and rule evaluation freezes rather than pretending missing data
is healthy. A retained old home state after reconnect is displayed as last-known
with its timestamp, not silently treated as fresh.

`presence` accepts `home`/`away` (booleans are normalized). Security keys and
binary sensor values accept `on/off`, `true/false`, `home/away` etc.

## Command payloads

Commands accept plain strings for selects/switches or JSON objects for richer
fields. All commands are one-shot. Domogotchi never publishes or retains them.
A retained command without a timestamp/expiry is ignored; retained commands with
a stale timestamp are rejected. Timestamps older than `mqtt.command_max_age`
(default 300s) and expiries in the past are rejected. This prevents outdated
notifications appearing after a reconnect.

Common JSON metadata fields:

| Field | Description |
| --- | --- |
| `timestamp` / `created_at` | ISO-8601 or epoch; used for stale-command validation |
| `expires_at` | ISO-8601 expiry; rejected if already past |
| `duration` / `expires_after` / `ttl` | Seconds until expiry (mutually exclusive with `expires_at`) |
| `source` | Free-form source label for diagnostics/events |

### Emotion override

Plain payload: `happy`, `sick`, `love`, or `auto` to clear the override.

```json
{"emotion": "sick", "message": "Could you open a window?", "duration": 300}
```

A manual override beats ordinary rules and sleep mode, but real critical alerts
(critical rules/notifications) always take precedence. `auto` returns to normal
resolution. With no duration the override persists (and may be persisted in the
runtime state file) until changed or restarted, depending on configuration.

### Message override

Plain payload: `The robots are cleaning!`

```json
{"message": "Short custom message", "duration": 60}
```

The message applies to the current emotion and expires; it is never retained by
Domogotchi. The maximum length is 160 characters.

### Scene

Plain payload: `welcome_home` (a name from the `scenes` configuration or a
previously sent scene object).

```json
{
  "name": "welcome_home",
  "emotion": "excited",
  "message": "Welcome home, human!",
  "mode": "pet",
  "priority": 680,
  "duration": 120
}
```

Unknown emotion/mode values are rejected. Scenes expire after `duration` and
revert to the default scene. The current scene sensor reports the active name.

### Character

Plain payload: `cat`, `ghost`, `robot`, `ascii`, `hamster` or a custom id.

```json
{"character": "robot"}
```

The id must exist in the registry; otherwise the command is rejected.

### Display mode

Plain payload: `auto`, `pet`, `dashboard`, `notification`, `night` or `offline`.

```json
{"mode": "dashboard"}
```

`auto` clears the manual mode. The state select reports the selected mode; the
`effective_display_mode` field in state reports what is actually being rendered
(critical notifications and offline recovery can temporarily differ).

### Notification

Plain payload: text (displayed as an info notification).

```json
{
  "title": "Laundry ready",
  "message": "I helped with the laundry!",
  "severity": "info",
  "emotion": "proud",
  "duration": 300
}
```

`severity` is `info`, `warning` or `critical`. `emotion` is optional; if omitted,
a severity-appropriate emotion is used for the expression (critical → panicked,
warning → worried, info → happy). `expires_at` or `duration` controls expiry;
the app caps TTLs at `notifications.max_lifetime`. Expired/too-long expiries are
rejected. The notification is stored in memory and never retained on the broker.

### Refresh

Payload `refresh` (button) or `{}`. Forces a frame render; the display may still
coalesce duplicate frames.

### Acknowledge

Plain payload `acknowledge`/`ack`/`all`, or JSON:

```json
{"id": "rule:co2_high:1767290000:1"}
```

Acknowledging marks the notification as seen. It never marks the underlying rule
condition as resolved. Critical rules continue to drive the emotion until their
conditions clear.

### Sleep switch

Plain `ON`/`OFF` or JSON `{"sleep": true}`.

Sleep mode forces night display and sleeping (unless manually overridden or a
critical alert is active). It suppresses noncritical notifications; critical
notifications still display and can wake the display.

## Home Assistant discovery

Discovery configs are published under
`<discovery_prefix>/<component>/domogotchi_<device_id>/<object_id>/config`
with retain enabled. The device has:

- `identifiers: ["domogotchi_<device_id>"]`
- name from `device.name`
- model from the display model, manufacturer Domogotchi, software version
- availability topic with `online`/`offline` and LWT

Entities include emotion/message/scene/health score, Wi-Fi signal strength,
uptime, version, CPU temperature, optional battery/charging, refresh and
acknowledge buttons, character/mode/manual-emotion selects, sleep switch and a
notify entity. See [Home Assistant](home-assistant.md) for the full table.

Discovery is republished on every broker connect, when Home Assistant publishes
its birth message (`homeassistant/status` = `online`), and periodically
(`rediscovery_interval`). This handles broker restarts and Home Assistant
restarts without a custom integration.

## Last Will, availability and reconnection

The broker is configured with a Last Will and Testament on the availability
topic (`offline`, QoS 1, retained). On graceful shutdown Domogotchi publishes
`offline` explicitly before disconnecting. On startup it publishes `online`
retained and its retained state/discovery configs. Paho automatically reconnects
with exponential backoff; on reconnect the app republishes discovery, state and
telemetry. While disconnected it renders offline mode locally; incoming one-shot
commands are not queued indefinitely.

## TLS, authentication and address families

- `mqtt.username`/password or an environment/password file.
- TLS with custom CA, optional client certificate/key, optional insecure mode.
- IPv4, IPv6 and DNS hostnames are passed to Paho's resolver. For an IPv6
  literal, supply it directly (for example `::1` or `2001:db8::10`).
- QoS 0/1/2; default 1. Discovery and state are retained; telemetry/events are
  not.

Never log credentials. Domogotchi redacts configured secrets from logs and
diagnostics and does not publish them in any MQTT payload.

## External systems without dedicated integrations

Any system that can publish MQTT can drive the pet. For example:

```bash
mosquitto_pub -h broker -t domogotchi/living-room/notification/set -q 1 \
  -m '{"title":"Deploy failed","message":"Production rollout failed.","severity":"warning","emotion":"worried","duration":600}'
```

Prometheus/Alertmanager, Kubernetes controllers, Grafana or a shell script can
send notifications or emotions directly. They do not need a Home Assistant
integration or HACS component. To participate in automatic mode, publish the
structured home-state JSON described above on the configured home-state topic.
