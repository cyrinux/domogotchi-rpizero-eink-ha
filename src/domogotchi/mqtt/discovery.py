"""Native Home Assistant MQTT Discovery definitions (no custom integration)."""

from __future__ import annotations

from typing import Any, Sequence

from domogotchi import __version__
from domogotchi.config.model import Config
from domogotchi.domain.emotion import ALL_EMOTIONS
from domogotchi.hardware.models import resolve_display_model
from domogotchi.mqtt.topics import Topics
from domogotchi.rules.model import VALID_DISPLAY_MODES

DISCOVERY_VERSION = 2


def build_discovery_entries(
    config: Config, topics: Topics, character_ids: Sequence[str]
) -> list[tuple[str, str, dict[str, Any]]]:
    device_id = config.device.id
    device = {
        "identifiers": [f"domogotchi_{device_id}"],
        "name": config.device.name,
        "manufacturer": "Domogotchi",
        "model": resolve_display_model(config.display.model).label,
        "sw_version": __version__,
        "configuration_url": "https://github.com/cyrinux/domogotchi-rpizero-eink-ha",
    }
    availability = [
        {
            "topic": topics.availability,
            "payload_available": "online",
            "payload_not_available": "offline",
        }
    ]
    uid = f"domogotchi_{device_id}"
    base = {
        "availability": availability,
        "availability_mode": "latest",
        "device": device,
        "qos": config.mqtt.qos,
    }
    entries: list[tuple[str, str, dict[str, Any]]] = []

    def add(component: str, object_id: str, name: str, extra: dict[str, Any]) -> None:
        payload = {
            "platform": component,
            "name": name,
            "unique_id": f"{uid}_{object_id}",
            **base,
            **extra,
        }
        entries.append((component, object_id, payload))

    add(
        "sensor",
        "emotion",
        "Emotion",
        {
            "state_topic": topics.state,
            "value_template": "{{ value_json.emotion }}",
            "icon": "mdi:emotion",
            "device_class": "enum",
            "options": [emotion.value for emotion in ALL_EMOTIONS],
        },
    )
    add(
        "sensor",
        "message",
        "Message",
        {
            "state_topic": topics.state,
            "value_template": "{{ value_json.message }}",
            "icon": "mdi:message-text-outline",
        },
    )
    add(
        "sensor",
        "scene",
        "Scene",
        {
            "state_topic": topics.state,
            "value_template": "{{ value_json.scene }}",
            "icon": "mdi:home-outline",
        },
    )
    add(
        "sensor",
        "health_score",
        "Home health score",
        {
            "state_topic": topics.state,
            "value_template": "{{ value_json.health.score }}",
            "icon": "mdi:heart-pulse",
            "state_class": "measurement",
            "suggested_display_precision": 0,
        },
    )
    add(
        "sensor",
        "wifi_signal",
        "Wi-Fi signal strength",
        {
            "state_topic": topics.telemetry,
            "value_template": "{{ value_json.wifi_rssi }}",
            "icon": "mdi:wifi",
            "device_class": "signal_strength",
            "unit_of_measurement": "dBm",
            "state_class": "measurement",
            "entity_category": "diagnostic",
        },
    )
    add(
        "sensor",
        "uptime",
        "Uptime",
        {
            "state_topic": topics.telemetry,
            "value_template": "{{ value_json.uptime_s }}",
            "icon": "mdi:clock-outline",
            "device_class": "duration",
            "unit_of_measurement": "s",
            "entity_category": "diagnostic",
        },
    )
    add(
        "sensor",
        "version",
        "Software version",
        {
            "state_topic": topics.telemetry,
            "value_template": "{{ value_json.version }}",
            "icon": "mdi:information-outline",
            "entity_category": "diagnostic",
        },
    )
    add(
        "sensor",
        "cpu_temperature",
        "CPU temperature",
        {
            "state_topic": topics.telemetry,
            "value_template": "{{ value_json.cpu_temp_c }}",
            "icon": "mdi:thermometer",
            "device_class": "temperature",
            "unit_of_measurement": "°C",
            "state_class": "measurement",
            "entity_category": "diagnostic",
        },
    )
    if config.battery.provider != "none":
        add(
            "sensor",
            "battery",
            "Battery",
            {
                "state_topic": topics.telemetry,
                "value_template": "{{ value_json.battery_percent }}",
                "icon": "mdi:battery",
                "device_class": "battery",
                "unit_of_measurement": "%",
                "state_class": "measurement",
                "entity_category": "diagnostic",
            },
        )
        add(
            "binary_sensor",
            "charging",
            "Charging",
            {
                "state_topic": topics.telemetry,
                "value_template": "{{ 'ON' if value_json.charging == true else 'OFF' if value_json.charging == false else 'unknown' }}",
                "payload_on": "ON",
                "payload_off": "OFF",
                "icon": "mdi:battery-charging",
                "device_class": "battery_charging",
                "entity_category": "diagnostic",
            },
        )
    add(
        "button",
        "refresh",
        "Refresh display",
        {
            "command_topic": topics.refresh_set,
            "payload_press": "refresh",
            "icon": "mdi:refresh",
        },
    )
    add(
        "button",
        "acknowledge",
        "Acknowledge notification",
        {
            "command_topic": topics.acknowledge_set,
            "payload_press": "acknowledge",
            "icon": "mdi:check-circle-outline",
        },
    )
    add(
        "select",
        "character",
        "Character",
        {
            "command_topic": topics.character_set,
            "state_topic": topics.state,
            "value_template": "{{ value_json.character }}",
            "options": list(character_ids),
            "icon": "mdi:account-multiple",
        },
    )
    add(
        "select",
        "display_mode",
        "Display mode",
        {
            "command_topic": topics.mode_set,
            "state_topic": topics.state,
            "value_template": "{{ value_json.display_mode }}",
            "options": list(VALID_DISPLAY_MODES),
            "icon": "mdi:monitor-dashboard",
        },
    )
    add(
        "select",
        "emotion_override",
        "Manual emotion override",
        {
            "command_topic": topics.emotion_set,
            "state_topic": topics.state,
            "value_template": "{{ value_json.manual_override if value_json.manual_override else 'auto' }}",
            "options": ["auto"] + [emotion.value for emotion in ALL_EMOTIONS],
            "icon": "mdi:emoticon-outline",
        },
    )
    add(
        "switch",
        "sleep_mode",
        "Sleep mode",
        {
            "command_topic": topics.sleep_set,
            "state_topic": topics.state,
            "value_template": "{{ 'ON' if value_json.sleep_mode else 'OFF' }}",
            "payload_on": "ON",
            "payload_off": "OFF",
            "state_on": "ON",
            "state_off": "OFF",
            "icon": "mdi:sleep",
        },
    )
    if config.notifications.notify_entity:
        add(
            "notify",
            "notification",
            "Notification",
            {
                "command_topic": topics.notification_set,
            },
        )
    return entries


def discovery_count(config: Config) -> int:
    """Number of entities Home Assistant will discover for this configuration."""
    # Character options do not affect the count; use an empty list safely.
    return len(build_discovery_entries(config, Topics.from_config(config), []))
