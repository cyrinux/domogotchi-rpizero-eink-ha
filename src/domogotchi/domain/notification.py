"""Notifications and acknowledgement semantics."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from typing import Iterable, Optional

from domogotchi.domain.emotion import Emotion, coerce_emotion
from domogotchi.utils import normalize_key


class NotificationSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"

    def __str__(self) -> str:  # pragma: no cover
        return self.value


SEVERITY_RANK = {
    NotificationSeverity.INFO: 100,
    NotificationSeverity.WARNING: 500,
    NotificationSeverity.CRITICAL: 1000,
}


def coerce_severity(value: object) -> NotificationSeverity:
    if isinstance(value, NotificationSeverity):
        return value
    if isinstance(value, str):
        normalized = normalize_key(value)
        for severity in NotificationSeverity:
            if severity.value == normalized:
                return severity
        if normalized in {"warn", "alert"}:
            return NotificationSeverity.WARNING
        if normalized in {"error", "panic", "emergency"}:
            return NotificationSeverity.CRITICAL
    return NotificationSeverity.INFO


@dataclass(frozen=True)
class Notification:
    id: str
    title: str
    message: str
    severity: NotificationSeverity = NotificationSeverity.INFO
    emotion: Optional[Emotion] = None
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    acknowledged: bool = False
    source: str = "mqtt"
    prop: Optional[str] = None

    @classmethod
    def create(
        cls,
        *,
        title: str,
        message: str,
        severity: object = NotificationSeverity.INFO,
        emotion: object = None,
        created_at: Optional[datetime] = None,
        expires_at: Optional[datetime] = None,
        source: str = "mqtt",
        id: Optional[str] = None,
        prop: Optional[str] = None,
    ) -> Notification:
        return cls(
            id=id or uuid.uuid4().hex[:12],
            title=str(title).strip() or "Domogotchi",
            message=str(message).strip(),
            severity=coerce_severity(severity),
            emotion=coerce_emotion(emotion),
            created_at=created_at,
            expires_at=expires_at,
            source=source,
            prop=prop,
        )

    @property
    def critical(self) -> bool:
        return self.severity is NotificationSeverity.CRITICAL

    @property
    def priority(self) -> int:
        return SEVERITY_RANK[self.severity]

    def expired(self, now: datetime) -> bool:
        return self.expires_at is not None and now >= self.expires_at

    def with_acknowledged(self, acknowledged: bool = True) -> Notification:
        return replace(self, acknowledged=acknowledged)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "message": self.message,
            "severity": self.severity.value,
            "emotion": self.emotion.value if self.emotion else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "acknowledged": self.acknowledged,
            "source": self.source,
        }


@dataclass
class NotificationManager:
    """Keeps recent notifications, never conflating acknowledgement with resolution.

    Acknowledging marks the notification as seen.  Rules and the underlying
    sensor conditions are owned elsewhere and are deliberately untouched.
    """

    max_stored: int = 10
    _items: list[Notification] = field(default_factory=list)
    _last_acknowledged: Optional[Notification] = None

    def add(
        self,
        notification: Notification,
        *,
        now: datetime,
        quiet_hours: bool = False,
        suppress_noncritical_quiet_hours: bool = True,
    ) -> Notification:
        if notification.expired(now):
            raise ValueError("notification is already expired")
        duplicate = next((item for item in self._items if item.id == notification.id), None)
        if duplicate is not None and not duplicate.acknowledged:
            return duplicate
        self._items = [item for item in self._items if not item.expired(now)]
        self._items.append(notification)
        self._items.sort(key=lambda item: (item.created_at or now), reverse=True)
        overflow = self._items[: -self.max_stored] if self.max_stored > 0 else []
        if overflow:
            self._items = self._items[-self.max_stored :]
        # Quiet hours only affect presentation; the notification is still stored.
        _ = quiet_hours and suppress_noncritical_quiet_hours
        return notification

    def purge(self, now: datetime) -> None:
        self._items = [item for item in self._items if not item.expired(now)]

    def current(self, now: datetime, *, include_acknowledged: bool = False) -> Optional[Notification]:
        self.purge(now)
        candidates = [
            item
            for item in self._items
            if (include_acknowledged or not item.acknowledged) and not item.expired(now)
        ]
        if not candidates:
            return None
        candidates.sort(
            key=lambda item: (
                0 if item.critical else 1,
                -item.priority,
                -(item.created_at.timestamp() if item.created_at else 0),
            )
        )
        return candidates[0]

    def unacknowledged(self, now: datetime) -> list[Notification]:
        self.purge(now)
        return [item for item in self._items if not item.acknowledged]

    def acknowledge(self, now: datetime, notification_id: Optional[str] = None) -> list[Notification]:
        self.purge(now)
        acknowledged: list[Notification] = []
        updated: list[Notification] = []
        target = notification_id
        if target is None:
            current = self.current(now)
            if current is None:
                return []
            target = current.id
        for item in self._items:
            if item.id == target and not item.acknowledged:
                item = item.with_acknowledged()
                acknowledged.append(item)
            updated.append(item)
        self._items = updated
        if acknowledged:
            self._last_acknowledged = acknowledged[-1]
        return acknowledged

    def acknowledge_all(self, now: datetime) -> list[Notification]:
        self.purge(now)
        acknowledged = []
        updated = []
        for item in self._items:
            if not item.acknowledged:
                item = item.with_acknowledged()
                acknowledged.append(item)
            updated.append(item)
        self._items = updated
        if acknowledged:
            self._last_acknowledged = acknowledged[-1]
        return acknowledged

    def latest(self, now: datetime) -> Optional[Notification]:
        self.purge(now)
        return self._items[0] if self._items else None

    @property
    def last_acknowledged(self) -> Optional[Notification]:
        return self._last_acknowledged

    def all(self) -> Iterable[Notification]:
        return tuple(self._items)

    def critical_active(self, now: datetime) -> Optional[Notification]:
        current = self.current(now)
        return current if current and current.critical else None
