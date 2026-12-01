"""Emotion catalog and immutable emotion request/state objects."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from typing import Optional


class Emotion(str, Enum):
    HAPPY = "happy"
    EXCITED = "excited"
    SLEEPY = "sleepy"
    SLEEPING = "sleeping"
    SAD = "sad"
    SWEATING = "sweating"
    SICK = "sick"
    THIRSTY = "thirsty"
    UNCOMFORTABLE = "uncomfortable"
    ANGRY = "angry"
    PROUD = "proud"
    WORRIED = "worried"
    SCARED = "scared"
    PANICKED = "panicked"
    CONFUSED = "confused"
    BUSY = "busy"
    THINKING = "thinking"
    LOVE = "love"
    BORED = "bored"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


ALL_EMOTIONS: tuple[Emotion, ...] = tuple(Emotion)
EMOTION_BY_VALUE = {emotion.value: emotion for emotion in ALL_EMOTIONS}


def coerce_emotion(value: object) -> Optional[Emotion]:
    if isinstance(value, Emotion):
        return value
    if isinstance(value, str):
        return EMOTION_BY_VALUE.get(value.strip().lower())
    return None


@dataclass(frozen=True)
class EmotionSpec:
    emotion: Emotion
    priority: int
    severity: int
    critical: bool = False
    default_duration: Optional[float] = None
    prop: Optional[str] = None

    @property
    def value(self) -> str:
        return self.emotion.value

    @property
    def label_key(self) -> str:
        return f"emotions.{self.emotion.value}.label"


EMOTION_SPECS: dict[Emotion, EmotionSpec] = {
    Emotion.HAPPY: EmotionSpec(Emotion.HAPPY, priority=10, severity=5),
    Emotion.EXCITED: EmotionSpec(
        Emotion.EXCITED, priority=180, severity=20, default_duration=120, prop="sparkle"
    ),
    Emotion.SLEEPY: EmotionSpec(Emotion.SLEEPY, priority=100, severity=10, prop="zzz"),
    Emotion.SLEEPING: EmotionSpec(Emotion.SLEEPING, priority=90, severity=5, prop="zzz"),
    Emotion.SAD: EmotionSpec(Emotion.SAD, priority=350, severity=40, prop="rain"),
    Emotion.SWEATING: EmotionSpec(Emotion.SWEATING, priority=300, severity=35, prop="sweat"),
    Emotion.SICK: EmotionSpec(Emotion.SICK, priority=600, severity=70, prop="bubbles"),
    Emotion.THIRSTY: EmotionSpec(Emotion.THIRSTY, priority=400, severity=45, prop="drop"),
    Emotion.UNCOMFORTABLE: EmotionSpec(
        Emotion.UNCOMFORTABLE, priority=500, severity=55, prop="sweat"
    ),
    Emotion.ANGRY: EmotionSpec(Emotion.ANGRY, priority=550, severity=65, prop="steam"),
    Emotion.PROUD: EmotionSpec(
        Emotion.PROUD, priority=200, severity=25, default_duration=300, prop="sparkle"
    ),
    Emotion.WORRIED: EmotionSpec(Emotion.WORRIED, priority=450, severity=50, prop="question"),
    Emotion.SCARED: EmotionSpec(
        Emotion.SCARED, priority=950, severity=95, critical=True, prop="warning"
    ),
    Emotion.PANICKED: EmotionSpec(
        Emotion.PANICKED, priority=1000, severity=100, critical=True, prop="alarm"
    ),
    Emotion.CONFUSED: EmotionSpec(Emotion.CONFUSED, priority=140, severity=30, prop="question"),
    Emotion.BUSY: EmotionSpec(Emotion.BUSY, priority=250, severity=30, prop="motion"),
    Emotion.THINKING: EmotionSpec(Emotion.THINKING, priority=120, severity=10, prop="dots"),
    Emotion.LOVE: EmotionSpec(
        Emotion.LOVE, priority=160, severity=15, default_duration=180, prop="heart"
    ),
    Emotion.BORED: EmotionSpec(Emotion.BORED, priority=80, severity=5, prop="dots"),
}

CRITICAL_EMOTIONS: frozenset[Emotion] = frozenset(
    emotion for emotion, spec in EMOTION_SPECS.items() if spec.critical
)

# Priorities for non-rule requests.  Real critical alerts (>= 950) always win.
PRIORITY_CONNECTION = 160
PRIORITY_MANUAL = 700
PRIORITY_SCENE = 680
PRIORITY_SLEEP_SWITCH = 650
PRIORITY_NOTIFICATION_INFO = 300
PRIORITY_NOTIFICATION_WARNING = 500
PRIORITY_NOTIFICATION_CRITICAL = 990
PRIORITY_THINKING = 120


@dataclass(frozen=True)
class EmotionRequest:
    """A request to display an emotion, with provenance and lifecycle."""

    emotion: Emotion
    source: str
    priority: int
    severity: int
    message: Optional[str] = None
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    critical: bool = False
    rule_id: Optional[str] = None
    acknowledged: bool = False
    props: tuple[str, ...] = ()

    @classmethod
    def from_spec(
        cls,
        emotion: Emotion,
        source: str,
        *,
        now: Optional[datetime] = None,
        priority: Optional[int] = None,
        severity: Optional[int] = None,
        message: Optional[str] = None,
        expires_at: Optional[datetime] = None,
        critical: Optional[bool] = None,
        rule_id: Optional[str] = None,
    ) -> EmotionRequest:
        spec = EMOTION_SPECS[emotion]
        return cls(
            emotion=emotion,
            source=source,
            priority=spec.priority if priority is None else priority,
            severity=spec.severity if severity is None else severity,
            message=message,
            created_at=now,
            expires_at=expires_at,
            critical=spec.critical if critical is None else critical,
            rule_id=rule_id,
            props=(spec.prop,) if spec.prop else (),
        )

    def with_message(self, message: Optional[str]) -> EmotionRequest:
        return replace(self, message=message)

    def with_acknowledged(self, acknowledged: bool = True) -> EmotionRequest:
        return replace(self, acknowledged=acknowledged)

    def expired(self, now: datetime) -> bool:
        return self.expires_at is not None and now >= self.expires_at

    def resolve(self, message: str) -> ResolvedEmotion:
        return ResolvedEmotion(
            emotion=self.emotion,
            message=message,
            source=self.source,
            priority=self.priority,
            severity=self.severity,
            critical=self.critical,
            since=self.created_at,
            expires_at=self.expires_at,
            acknowledged=self.acknowledged,
            props=self.props,
        )


@dataclass(frozen=True)
class ResolvedEmotion:
    emotion: Emotion
    message: str
    source: str
    priority: int
    severity: int
    critical: bool
    since: Optional[datetime]
    expires_at: Optional[datetime]
    acknowledged: bool = False
    props: tuple[str, ...] = ()

    @property
    def spec(self) -> EmotionSpec:
        return EMOTION_SPECS[self.emotion]


def resolution_key(request: EmotionRequest) -> tuple:
    """Stable ordering: critical, priority, severity, source, emotion id."""
    return (
        0 if request.critical else 1,
        -request.priority,
        -request.severity,
        request.source,
        request.emotion.value,
    )


def pick_request(requests: list[EmotionRequest]) -> Optional[EmotionRequest]:
    if not requests:
        return None
    return sorted(requests, key=resolution_key)[0]


def is_critical(emotion: Emotion) -> bool:
    return emotion in CRITICAL_EMOTIONS
