"""Scene definitions received from configuration or MQTT."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from domogotchi.domain.emotion import Emotion, coerce_emotion
from domogotchi.utils import normalize_key, parse_duration

VALID_MODES = ("auto", "pet", "dashboard", "notification", "night", "offline")


@dataclass(frozen=True)
class Scene:
    name: str
    emotion: Optional[Emotion] = None
    message: Optional[str] = None
    display_mode: Optional[str] = None
    priority: int = 680
    duration: Optional[float] = None
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    source: str = "config"

    @property
    def key(self) -> str:
        return normalize_key(self.name)

    def expired(self, now: datetime) -> bool:
        return self.expires_at is not None and now >= self.expires_at

    @classmethod
    def from_payload(
        cls,
        payload: Any,
        *,
        now: Optional[datetime] = None,
        default_priority: int = 680,
    ) -> Scene:
        if isinstance(payload, str):
            return cls(name=payload.strip(), created_at=now)
        if not isinstance(payload, dict):
            raise ValueError("scene payload must be a name or an object")
        name = str(payload.get("name") or payload.get("scene") or "").strip()
        if not name:
            raise ValueError("scene requires a non-empty 'name'")
        emotion = coerce_emotion(payload.get("emotion"))
        if payload.get("emotion") is not None and emotion is None:
            raise ValueError(f"unknown scene emotion {payload.get('emotion')!r}")
        mode = payload.get("mode", payload.get("display_mode"))
        if mode is not None:
            mode = normalize_key(mode)
            if mode not in VALID_MODES:
                raise ValueError(f"unknown scene display mode {mode!r}")
        duration = (
            parse_duration(payload.get("duration")) if payload.get("duration") is not None else None
        )
        expires_at = None
        if duration is not None and now is not None:
            expires_at = now + _delta(duration)
        return cls(
            name=name,
            emotion=emotion,
            message=payload.get("message"),
            display_mode=mode,
            priority=int(payload.get("priority", default_priority)),
            duration=duration,
            created_at=now,
            expires_at=expires_at,
            source=str(payload.get("source", "mqtt")),
        )


def _delta(seconds: float):
    from datetime import timedelta

    return timedelta(seconds=float(seconds))
