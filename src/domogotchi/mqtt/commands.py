"""Validation of MQTT commands, including stale/retained one-shot protection."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Optional, Union

from domogotchi.config.model import NotificationConfig
from domogotchi.domain.emotion import Emotion, coerce_emotion
from domogotchi.domain.notification import Notification, NotificationSeverity, coerce_severity
from domogotchi.domain.scene import VALID_MODES, Scene
from domogotchi.mqtt.topics import Topics
from domogotchi.utils import (
    add_seconds,
    normalize_bool,
    normalize_key,
    parse_datetime,
    parse_duration,
)

MAX_COMMAND_AGE_SKEW = 120.0
MAX_NOTIFICATION_TITLE = 64
MAX_NOTIFICATION_MESSAGE = 500


class CommandError(ValueError):
    pass


@dataclass(frozen=True)
class SetEmotionCommand:
    emotion: Optional[Emotion]
    message: Optional[str] = None
    duration: Optional[float] = None
    expires_at: Optional[datetime] = None
    timestamp: Optional[datetime] = None
    source: str = "mqtt"


@dataclass(frozen=True)
class SetMessageCommand:
    message: str
    duration: Optional[float] = None
    expires_at: Optional[datetime] = None
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class SetSceneCommand:
    scene: Scene
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class SetCharacterCommand:
    character: str
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class SetModeCommand:
    mode: str
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class NotificationCommand:
    notification: Notification
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class RefreshCommand:
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class AcknowledgeCommand:
    notification_id: Optional[str] = None
    all: bool = False
    timestamp: Optional[datetime] = None


@dataclass(frozen=True)
class SetSleepCommand:
    sleep: bool
    timestamp: Optional[datetime] = None


Command = Union[
    SetEmotionCommand,
    SetMessageCommand,
    SetSceneCommand,
    SetCharacterCommand,
    SetModeCommand,
    NotificationCommand,
    RefreshCommand,
    AcknowledgeCommand,
    SetSleepCommand,
]


def parse_command(
    topic: str,
    payload: str | bytes,
    *,
    now: datetime,
    topics: Topics,
    max_age: float = 300.0,
    retained: bool = False,
    notification_config: Optional[NotificationConfig] = None,
) -> Command:
    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CommandError("command payload must be UTF-8 text") from exc
    payload = str(payload).strip()
    if not payload:
        raise CommandError("empty command payload")
    data, plain = _decode(payload)
    _validate_freshness(data, retained=retained, now=now, max_age=max_age)
    handlers = {
        topics.emotion_set: _parse_emotion,
        topics.message_set: _parse_message,
        topics.scene_set: _parse_scene,
        topics.character_set: _parse_character,
        topics.mode_set: _parse_mode,
        topics.notification_set: _parse_notification,
        topics.refresh_set: _parse_refresh,
        topics.acknowledge_set: _parse_acknowledge,
        topics.sleep_set: _parse_sleep,
    }
    handler = handlers.get(topic)
    if handler is None:
        raise CommandError(f"unknown command topic {topic!r}")
    config = notification_config or NotificationConfig()
    return handler(data, plain, now, max_age, config)


def _decode(payload: str) -> tuple[dict[str, Any], Optional[str]]:
    if payload.startswith("{") or payload.startswith("["):
        try:
            decoded = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise CommandError(f"invalid JSON command: {exc.msg} at column {exc.colno}") from exc
        if isinstance(decoded, dict):
            return decoded, None
        if isinstance(decoded, str):
            return {}, decoded
        raise CommandError("command JSON must be an object")
    return {}, payload


def _validate_freshness(
    data: Mapping[str, Any], *, retained: bool, now: datetime, max_age: float
) -> None:
    timestamp = parse_datetime(data.get("timestamp") or data.get("created_at"))
    expires_at = parse_datetime(data.get("expires_at"))
    if timestamp is not None:
        age = (now - timestamp).total_seconds()
        if age > max_age:
            raise CommandError(
                f"stale command ignored: timestamp is {int(age)}s old (max {int(max_age)}s)"
            )
        if age < -MAX_COMMAND_AGE_SKEW:
            raise CommandError(
                f"command timestamp is {-int(age)}s in the future; check the sender clock"
            )
    if expires_at is not None and expires_at <= now:
        raise CommandError("expired command ignored")
    if retained and timestamp is None and expires_at is None:
        raise CommandError(
            "retained command without a timestamp or expiry ignored; "
            "commands are one-shot and must not be retained"
        )


def _timestamp(data: Mapping[str, Any]) -> Optional[datetime]:
    return parse_datetime(data.get("timestamp") or data.get("created_at"))


def _expiry(
    data: Mapping[str, Any],
    *,
    now: datetime,
    default_duration: Optional[float],
    max_lifetime: float,
) -> Optional[datetime]:
    expires_at = parse_datetime(data.get("expires_at"))
    duration_value = data.get("duration", data.get("expires_after", data.get("ttl")))
    try:
        duration = (
            parse_duration(duration_value) if duration_value is not None else default_duration
        )
    except ValueError as exc:
        raise CommandError(str(exc)) from exc
    if expires_at is not None:
        if duration_value is not None:
            raise CommandError("use either expires_at or duration, not both")
        if (expires_at - now).total_seconds() > max_lifetime:
            raise CommandError(f"expiry is too far in the future (max {int(max_lifetime)}s)")
        return expires_at
    if duration is not None:
        if duration > max_lifetime:
            raise CommandError(f"duration is too long (max {int(max_lifetime)}s)")
        return add_seconds(now, duration)
    return None


def _parse_emotion(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> SetEmotionCommand:
    raw = data.get("emotion", data.get("mood", plain))
    if raw is None:
        raise CommandError("emotion command requires an 'emotion' field")
    raw_text = str(raw).strip().lower()
    if raw_text in {"auto", "none", "clear"}:
        return SetEmotionCommand(
            emotion=None, timestamp=_timestamp(data), source=str(data.get("source", "mqtt"))
        )
    emotion = coerce_emotion(raw_text)
    if emotion is None:
        raise CommandError(f"unknown emotion {raw!r}")
    message = data.get("message")
    if message is not None:
        message = str(message).strip()
        if len(message) > 160:
            raise CommandError("emotion message must be at most 160 characters")
    expires_at = _expiry(data, now=now, default_duration=None, max_lifetime=config.max_lifetime)
    duration = data.get("duration", data.get("expires_after", data.get("ttl")))
    try:
        duration_value = parse_duration(duration) if duration is not None else None
    except ValueError as exc:
        raise CommandError(str(exc)) from exc
    return SetEmotionCommand(
        emotion=emotion,
        message=message or None,
        duration=duration_value,
        expires_at=expires_at,
        timestamp=_timestamp(data),
        source=str(data.get("source", "mqtt")),
    )


def _parse_message(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> SetMessageCommand:
    message = data.get("message", plain)
    if message is None:
        raise CommandError("message command requires a 'message' field")
    message = str(message).strip()
    if not message:
        raise CommandError("message must not be empty")
    if len(message) > 160:
        raise CommandError("message must be at most 160 characters")
    return SetMessageCommand(
        message=message,
        expires_at=_expiry(
            data,
            now=now,
            default_duration=config.default_duration,
            max_lifetime=config.max_lifetime,
        ),
        timestamp=_timestamp(data),
    )


def _parse_scene(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> SetSceneCommand:
    if plain is not None:
        scene = Scene(name=plain, created_at=now)
    else:
        try:
            scene = Scene.from_payload(data, now=now)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        if scene.duration and scene.duration > config.max_lifetime:
            raise CommandError(f"scene duration is too long (max {int(config.max_lifetime)}s)")
    return SetSceneCommand(scene=scene, timestamp=_timestamp(data))


def _parse_character(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> SetCharacterCommand:
    character = data.get("character", data.get("pack", plain))
    if character is None:
        raise CommandError("character command requires a 'character' field")
    character = str(character).strip().lower()
    if not character:
        raise CommandError("character must not be empty")
    return SetCharacterCommand(character=character, timestamp=_timestamp(data))


def _parse_mode(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> SetModeCommand:
    mode = data.get("mode", data.get("display_mode", plain))
    if mode is None:
        raise CommandError("mode command requires a 'mode' field")
    mode = normalize_key(mode)
    if mode not in VALID_MODES:
        raise CommandError(f"unknown display mode {mode!r}; use {', '.join(VALID_MODES)}")
    return SetModeCommand(mode=mode, timestamp=_timestamp(data))


def _parse_notification(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> NotificationCommand:
    if plain is not None:
        data = {"message": plain}
    message = data.get("message", data.get("text", data.get("body")))
    if message is None:
        raise CommandError("notification requires a 'message'")
    message = str(message).strip()
    if not message:
        raise CommandError("notification message must not be empty")
    if len(message) > MAX_NOTIFICATION_MESSAGE:
        raise CommandError(
            f"notification message must be at most {MAX_NOTIFICATION_MESSAGE} characters"
        )
    title = str(data.get("title") or "Notification").strip()
    if len(title) > MAX_NOTIFICATION_TITLE:
        raise CommandError(
            f"notification title must be at most {MAX_NOTIFICATION_TITLE} characters"
        )
    severity = coerce_severity(data.get("severity", NotificationSeverity.INFO))
    emotion = data.get("emotion")
    if emotion is not None and coerce_emotion(emotion) is None:
        raise CommandError(f"unknown notification emotion {emotion!r}")
    default_duration = {
        NotificationSeverity.INFO: config.default_duration,
        NotificationSeverity.WARNING: config.warning_duration,
        NotificationSeverity.CRITICAL: config.critical_duration,
    }[severity]
    expires_at = _expiry(
        data, now=now, default_duration=default_duration, max_lifetime=config.max_lifetime
    )
    notification_id = data.get("id")
    if notification_id is not None:
        notification_id = str(notification_id).strip()
        if not notification_id or len(notification_id) > 64:
            raise CommandError("notification id must be 1-64 characters")
    notification = Notification.create(
        id=notification_id,
        title=title,
        message=message,
        severity=severity,
        emotion=emotion,
        created_at=now,
        expires_at=expires_at,
        source=str(data.get("source", "mqtt")),
        prop=data.get("prop"),
    )
    return NotificationCommand(notification=notification, timestamp=_timestamp(data))


def _parse_refresh(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> RefreshCommand:
    return RefreshCommand(timestamp=_timestamp(data))


def _parse_acknowledge(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> AcknowledgeCommand:
    identifier = data.get("id", data.get("notification_id", plain))
    if identifier is None:
        return AcknowledgeCommand(all=False, timestamp=_timestamp(data))
    text = str(identifier).strip().lower()
    if text in {"all", "acknowledge", "ack", "*"}:
        return AcknowledgeCommand(all=True, timestamp=_timestamp(data))
    return AcknowledgeCommand(notification_id=str(identifier).strip(), timestamp=_timestamp(data))


def _parse_sleep(
    data: Mapping[str, Any],
    plain: Optional[str],
    now: datetime,
    max_age: float,
    config: NotificationConfig,
) -> SetSleepCommand:
    raw = data.get("sleep", data.get("enabled", data.get("state", plain)))
    if raw is None:
        raise CommandError("sleep command requires a boolean")
    if isinstance(raw, str) and raw.strip().lower() in {"on", "off"}:
        sleep = raw.strip().lower() == "on"
    else:
        parsed = normalize_bool(raw)
        if parsed is None:
            raise CommandError("sleep command requires true/false or ON/OFF")
        sleep = parsed
    return SetSleepCommand(sleep=sleep, timestamp=_timestamp(data))


def command_to_log(command: Command) -> str:
    """A safe, secret-free representation for structured logs."""
    return command.__class__.__name__
