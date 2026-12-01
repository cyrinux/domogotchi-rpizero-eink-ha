# Domogotchi Home Assistant examples

These files are examples, not a HACS integration. Domogotchi uses native MQTT
Discovery, so Home Assistant creates a device automatically once the app is
connected to the broker.

## Direct mode (simplest)

Use the blueprints in `blueprints/automation/domogotchi/` and point the inputs
at your entities. A blueprint publishes an emotion or notification straight to
`domogotchi/<device_id>/.../set`. No template package is needed.

## Automatic mode

Include `packages/domogotchi_home_state.yaml` in your Home Assistant package
configuration and edit the entity IDs at the top of the automation. It publishes
only the selected sensors to `domogotchi/home/state`; it deliberately does not
dump the entire state database. Domogotchi's declarative rules then decide the
emotion.

The package uses a 30-second heartbeat so that stale or unavailable sensors are
visible to the pet rather than silently looking healthy. Change the heartbeat,
entity IDs and units to match your installation.

## Blueprints

| Blueprint | Purpose |
| --- | --- |
| Automatic mode setup | Publishes structured home state from selected entities for rules |
| CO₂ alerts with hysteresis | Sick above 1200 ppm for two minutes; happy below 900 ppm |
| Temperature and humidity | Sweating/thirsty/sad/uncomfortable moods with recovery |
| Water leak | Critical scared notification; clear and acknowledge |
| Washing machine completed | Proud moment when laundry finishes |
| Dishwasher completed | Proud moment when dishes finish |
| Arrival and departure | Excited on arrival, sleeping when away |
| Robot vacuum activity | Busy while cleaning, happy when docked |
| Weather-based moods | Optional moods from weather condition/temperature |
| Energy consumption alerts | Warning when power stays above a threshold |
| Security alerts | Critical panicked alert for smoke/security sensors |
| Night mode | Sleep switch/mode at night and restore in the morning |
| Custom notifications | Send a custom title/message/severity from an event |
| Generic external monitoring | Warning/critical notifications for any binary sensor |

Import a blueprint from Home Assistant's UI or copy the YAML into
`config/blueprints/automation/domogotchi/`. Set the Domogotchi **device id** to
the same value as `device.id` in the Domogotchi configuration (default `home`).

Blueprints publish one-shot commands. They do not set the MQTT retain flag, so
stale alerts are not replayed when Home Assistant restarts. Acknowledging a
critical notification clears only the notification; the underlying rule or
condition remains active in Domogotchi.

## Optional personality messages

You can send a custom `message` field alongside an emotion. For external LLM
personality generation, call `mqtt.publish` from an automation or external
service; the model must run outside the Raspberry Pi. Domogotchi itself never
calls an LLM and works fully offline.
