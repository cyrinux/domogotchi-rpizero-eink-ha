# Home Assistant integration

Domogotchi uses **native MQTT Discovery**. There is no HACS integration, custom
component, Python dependency in Home Assistant or access to the Home Assistant
state database.

## Setup

1. Configure Domogotchi's `mqtt` section with your broker. Enable discovery
   (default).
2. Ensure Home Assistant's MQTT integration points at the same broker and has
   discovery enabled.
3. Start Domogotchi. It publishes retained discovery configs under
   `homeassistant/...` and publishes `online` availability.
4. Home Assistant creates a device named after `device.name` (for example
   **Living Room Pet**) with the entities below.
5. To remove a device later, clear its retained discovery topics or remove the
   device from Home Assistant's MQTT integration.

Domogotchi republishes discovery on every broker connection, when Home Assistant
publishes `homeassistant/status` = `online`, and periodically. Unique ids use
`domogotchi_<device_id>_<entity>`, so multiple pets on one broker do not collide.

## Entities

| Entity | MQTT platform | State source | Command topic | Notes |
| --- | --- | --- | --- | --- |
| Current emotion | sensor (`enum`) | `state` (`emotion`) | – | Options are all 19 emotion ids |
| Current message | sensor | `state` (`message`) | – | Personality message |
| Current scene | sensor | `state` (`scene`) | – | Active scene name |
| Home health score | sensor (measurement) | `state` (`health.score`) | – | `null`/unknown when insufficient data |
| Wi-Fi signal strength | sensor (`signal_strength`, dBm) | `telemetry` (`wifi_rssi`) | – | Diagnostic |
| System uptime | sensor (`duration`, s) | `telemetry` (`uptime_s`) | – | Diagnostic |
| Software version | sensor | `telemetry` (`version`) | – | Diagnostic |
| CPU temperature | sensor (`temperature`, °C) | `telemetry` (`cpu_temp_c`) | – | Diagnostic |
| Battery | sensor (`battery`, %) | `telemetry` (`battery_percent`) | – | Only when a battery provider is configured |
| Charging | binary_sensor (`battery_charging`) | `telemetry` (`charging`) | – | Only when a battery provider is configured |
| Refresh display | button | – | `refresh/set` | Press payload `refresh` |
| Acknowledge notification | button | – | `acknowledge/set` | Acknowledges current notification |
| Character | select | `state` (`character`) | `character/set` | Built-in and custom pack ids |
| Display mode | select | `state` (`display_mode`) | `mode/set` | `auto`, pet, dashboard, notification, night, offline |
| Manual emotion override | select | `state` (`manual_override` or `auto`) | `emotion/set` | `auto` clears the override |
| Sleep mode | switch | `state` (`sleep_mode`) | `sleep/set` | ON/OFF |
| Notification | notify | – | `notification/set` | `notify.<entity>` sends a plain message; use the JSON command topic for title/severity/emotion |

All entities share the availability topic and device registry entry. Diagnostic
entities can be disabled in Home Assistant if desired.

## Direct mode (simplest)

Set `home.mode: direct`. Home Assistant explicitly decides what the pet should
feel. Use the blueprints in
[`examples/homeassistant/blueprints/automation/domogotchi/`](../examples/homeassistant/blueprints/automation/domogotchi/)
or call the MQTT command topics from any automation:

```yaml
action:
  - service: mqtt.publish
    data:
      topic: domogotchi/living-room/emotion/set
      payload: >-
        {"emotion":"excited","duration":120,"message":"Welcome home, human!"}
```

A blueprint is a one-click automation: choose your device id, sensor and
thresholds, and Home Assistant publishes to the right topic.

## Automatic mode

Set `home.mode: automatic` and add the example package:

```text
examples/homeassistant/packages/domogotchi_home_state.yaml
```

If you prefer a UI-driven setup, import the
`home_state.yaml` blueprint and select your temperature, humidity, CO2,
water-leak, smoke and presence entities; it publishes the same structured state
on a 30-second heartbeat and on selected state changes.

Include it from your configuration (or place it in a `packages/` directory
already included by Home Assistant). It aggregates only the selected entities
into a structured JSON state on `domogotchi/home/state`, with a 30-second
heartbeat. Edit the entity IDs, units and thresholds to match your home. It does
not publish the entire Home Assistant database.

Domogotchi evaluates declarative rules from `home.rules` against that payload.
Rules support thresholds, equality/comparisons, AND/OR/NOT, hysteresis, minimum
duration, cooldown, time windows, priorities, notification expiry, missing
values and critical alerts. See [configuration](configuration.md#rules) and
[MQTT home state](mqtt.md#structured-home-state-automatic-mode).

## Home health score

The health score is optional and playful. It is computed from air quality,
thermal comfort, humidity, security, energy, household tasks and device
availability. Missing data is reported as insufficient data (score `null`), not
as a healthy 100. See [health score](health-score.md). It is not a medical or
safety assessment.

## Notification behaviour

- `notify.<domogotchi_entity>` sends a plain notification message (info
  severity, default TTL). For title/severity/emotion/expiry, use
  `mqtt.publish` to `notification/set` with JSON.
- Quiet hours and sleep mode suppress noncritical notifications but still store
  them; critical notifications are always displayed.
- Acknowledging a critical notification from Home Assistant does **not** clear
  the underlying rule. The critical emotion remains while the rule condition
  stays active; the display returns to pet mode with the critical creature.
- Expired notifications are removed; stale retained commands are rejected so old
  messages do not reappear after a reconnect.

## Multiple Domogotchi devices

Run one device per `device.id`. Each device has separate state, telemetry,
command and discovery topics. All devices can subscribe to the same
`domogotchi/home/state` automatic payload; give each its own rules, language,
display model and character. Do not reuse a `device.id` or a client id on the
same broker.

## Optional AI personality messages

Home Assistant AI Task or an external LLM can generate a personality message and
publish it to `notification/set` or `emotion/set` with a `message` field. This is
entirely optional; the model runs outside the Pi. Domogotchi never calls an AI
service, requires no internet access, and keeps working if the AI integration is
absent.

## Troubleshooting discovery

- Confirm the broker is the same one used by Home Assistant.
- Check retained discovery messages under `homeassistant/...` with
  `mosquitto_sub`.
- Check `domogotchi/<device_id>/availability` is `online`.
- Home Assistant's MQTT integration must have discovery enabled.
- If you change `device.id`, old discovery topics/entities remain retained;
  remove the old device in the MQTT integration or clear the retained topics.
- Check logs: `journalctl -u domogotchi -f`.
