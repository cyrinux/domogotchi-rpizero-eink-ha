"""JSON payload builders for retained state and telemetry."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Sequence

from domogotchi import __version__
from domogotchi.config.model import Config
from domogotchi.domain.emotion import Emotion, ResolvedEmotion
from domogotchi.domain.notification import Notification
from domogotchi.domain.state import HomeState
from domogotchi.domain.telemetry import TelemetrySnapshot
from domogotchi.health.score import HealthResult
from domogotchi.utils import isoformat, json_dumps


def build_state_payload(
    *,
    device_id: str,
    now: datetime,
    emotion: ResolvedEmotion,
    scene: str,
    character: str,
    display_mode: str,
    manual_override: Optional[Emotion],
    sleep_mode: bool,
    health: HealthResult,
    notification: Optional[Notification],
    home: HomeState,
    connected: bool,
    home_fresh: bool,
    active_rules: Sequence[str] = (),
    effective_display_mode: Optional[str] = None,
) -> str:
    last_update = home.updated_at or home.received_at
    payload: dict[str, Any] = {
        "device_id": device_id,
        "version": __version__,
        "timestamp": isoformat(now),
        "emotion": emotion.emotion.value,
        "emotion_label": emotion.emotion.value,
        "message": emotion.message,
        "source": emotion.source,
        "priority": emotion.priority,
        "severity": emotion.severity,
        "critical": emotion.critical,
        "acknowledged": emotion.acknowledged,
        "scene": scene,
        "character": character,
        "display_mode": display_mode,
        "effective_display_mode": effective_display_mode or display_mode,
        "manual_override": manual_override.value if manual_override else None,
        "sleep_mode": bool(sleep_mode),
        "health": health.to_dict(),
        "notification": notification.to_dict() if notification else None,
        "home": {
            "connected": bool(connected),
            "fresh": bool(home_fresh),
            "last_update": isoformat(last_update) if last_update else None,
            "age_s": int(home.age_seconds(now)) if home.age_seconds(now) is not None else None,
            "presence": home.presence,
            "people_home": home.people_home,
            "sensors": {
                key: {
                    "value": reading.value,
                    "state": reading.state,
                    "unit": reading.unit,
                }
                for key, reading in home.sensors.items()
            },
        },
        "rules_active": list(active_rules),
    }
    return json_dumps(payload)


def build_telemetry_payload(telemetry: TelemetrySnapshot, *, version: str = __version__) -> str:
    payload = telemetry.to_dict()
    payload["version"] = version
    return json_dumps(payload)


def build_event_payload(
    event: str,
    *,
    now: datetime,
    details: Optional[dict[str, Any]] = None,
) -> str:
    payload = {
        "event": event,
        "timestamp": isoformat(now),
        "version": __version__,
    }
    if details:
        payload.update(details)
    return json_dumps(payload)


def build_availability_payload(online: bool) -> str:
    return "online" if online else "offline"


def build_discovery_payloads(
    config: Config, topics: Any, character_ids: Sequence[str]
) -> list[tuple[str, str]]:
    """Return retained Home Assistant discovery configs as (topic, payload)."""
    from domogotchi.mqtt.discovery import build_discovery_entries

    return [
        (
            topics.discovery_topic(config.mqtt.discovery_prefix, component, object_id),
            json_dumps(payload),
        )
        for component, object_id, payload in build_discovery_entries(config, topics, character_ids)
    ]
