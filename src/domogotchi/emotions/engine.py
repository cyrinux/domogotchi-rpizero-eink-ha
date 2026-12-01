"""Deterministic emotion resolution with randomized but stable messages."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from domogotchi.config.model import Config
from domogotchi.domain.emotion import (
    EMOTION_SPECS,
    Emotion,
    EmotionRequest,
    ResolvedEmotion,
    pick_request,
)
from domogotchi.domain.notification import NotificationSeverity
from domogotchi.domain.state import HomeState
from domogotchi.i18n import Translator
from domogotchi.utils import add_seconds


@dataclass(frozen=True)
class EmotionInputs:
    now: datetime
    home: HomeState
    requests: Sequence[EmotionRequest] = ()
    manual_override: Optional[EmotionRequest] = None
    scene_request: Optional[EmotionRequest] = None
    notification_request: Optional[EmotionRequest] = None
    connected: bool = True
    home_fresh: bool = True
    night: bool = False
    sleep_mode: bool = False
    quiet_hours: bool = False
    idle_seconds: Optional[float] = None
    default_emotion: Emotion = Emotion.HAPPY


class EmotionEngine:
    """Resolve competing emotion requests and choose a human message."""

    def __init__(
        self, config: Config, translator: Translator, *, rng: Optional[random.Random] = None
    ):
        self.config = config
        self.translator = translator
        self.rng = rng or random.Random(config.emotions.seed)
        self._current: Optional[ResolvedEmotion] = None
        self._message_chosen_at: Optional[datetime] = None
        self._last_index: dict[Emotion, int] = {}

    def resolve(self, inputs: EmotionInputs) -> ResolvedEmotion:
        candidates = self._build_candidates(inputs)
        candidates = [request for request in candidates if not request.expired(inputs.now)]
        selected = pick_request(candidates)
        if selected is None:
            selected = EmotionRequest.from_spec(
                inputs.default_emotion,
                source="default",
                now=inputs.now,
                priority=max(1, EMOTION_SPECS[inputs.default_emotion].priority),
            )
        message = self._choose_message(selected, inputs.now)
        current = selected.resolve(message)
        if (
            self._current is not None
            and self._current.emotion is current.emotion
            and self._current.source == current.source
            and self._current.message == current.message
        ):
            current = ResolvedEmotion(
                emotion=current.emotion,
                message=current.message,
                source=current.source,
                priority=current.priority,
                severity=current.severity,
                critical=current.critical,
                since=self._current.since,
                expires_at=current.expires_at,
                acknowledged=current.acknowledged,
                props=current.props,
            )
        self._current = current
        return current

    def _build_candidates(self, inputs: EmotionInputs) -> list[EmotionRequest]:
        candidates: list[EmotionRequest] = []
        # Real critical rule requests are included first; sorting still decides.
        candidates.extend(inputs.requests)

        if inputs.notification_request is not None:
            candidates.append(inputs.notification_request)
        if inputs.scene_request is not None:
            candidates.append(inputs.scene_request)
        if inputs.manual_override is not None:
            candidates.append(inputs.manual_override)

        if inputs.sleep_mode:
            candidates.append(
                EmotionRequest.from_spec(
                    Emotion.SLEEPING,
                    source="sleep_mode",
                    now=inputs.now,
                    priority=650,
                    message=None,
                )
            )
        if not inputs.connected:
            candidates.append(
                EmotionRequest.from_spec(
                    Emotion.CONFUSED,
                    source="connection",
                    now=inputs.now,
                    priority=160,
                    message=None,
                )
            )
        elif not inputs.home_fresh:
            candidates.append(
                EmotionRequest.from_spec(
                    Emotion.THINKING,
                    source="waiting",
                    now=inputs.now,
                    priority=120,
                    message=None,
                )
            )
        if inputs.night and not inputs.sleep_mode:
            candidates.append(
                EmotionRequest.from_spec(
                    self.config.home.night.emotion,
                    source="night",
                    now=inputs.now,
                    priority=100,
                    message=None,
                )
            )
        presence = inputs.home.presence
        if presence == "away":
            candidates.append(
                EmotionRequest.from_spec(
                    Emotion.SLEEPING,
                    source="presence",
                    now=inputs.now,
                    priority=110,
                )
            )
        if (
            inputs.idle_seconds is not None
            and inputs.idle_seconds >= self.config.home.bored_after > 0
        ):
            candidates.append(
                EmotionRequest.from_spec(
                    Emotion.BORED,
                    source="idle",
                    now=inputs.now,
                    priority=80,
                )
            )
        candidates.append(
            EmotionRequest.from_spec(
                inputs.default_emotion,
                source="default",
                now=inputs.now,
                priority=10,
            )
        )
        return candidates

    def _choose_message(self, request: EmotionRequest, now: datetime) -> str:
        if request.message:
            return str(request.message)
        messages = self.translator.messages(request.emotion)
        if not messages:
            return self.translator.emotion_label(request.emotion)
        if not self.config.emotions.random_messages:
            return messages[0]
        same_emotion = self._current is not None and self._current.emotion is request.emotion
        rotate = self.config.home.message_rotate_interval
        if same_emotion and self._message_chosen_at is not None:
            elapsed = (now - self._message_chosen_at).total_seconds()
            if rotate > 0 and elapsed < rotate:
                return self._current.message
        if len(messages) == 1:
            chosen = messages[0]
        else:
            last = self._last_index.get(request.emotion)
            index = self.rng.randrange(0, len(messages))
            if index == last:
                index = (index + 1) % len(messages)
            chosen = messages[index]
            self._last_index[request.emotion] = index
        self._message_chosen_at = now
        return chosen


def notification_emotion_request(
    *,
    emotion: Optional[Emotion],
    severity: NotificationSeverity,
    source: str,
    now: datetime,
    expires_at: Optional[datetime],
    message: Optional[str] = None,
) -> Optional[EmotionRequest]:
    """Build the expression request that accompanies a displayed notification."""
    if emotion is None:
        return None
    priority = {
        NotificationSeverity.INFO: 600,
        NotificationSeverity.WARNING: 700,
        NotificationSeverity.CRITICAL: 1000,
    }[severity]
    return EmotionRequest.from_spec(
        emotion,
        source=source,
        now=now,
        priority=priority,
        severity=100 if severity is NotificationSeverity.CRITICAL else None,
        message=message,
        expires_at=expires_at,
        critical=severity is NotificationSeverity.CRITICAL,
    )


def manual_emotion_request(
    emotion: Emotion,
    *,
    now: datetime,
    duration: Optional[float] = None,
    message: Optional[str] = None,
    priority: int = 700,
) -> EmotionRequest:
    return EmotionRequest.from_spec(
        emotion,
        source="manual",
        now=now,
        priority=priority,
        message=message,
        expires_at=add_seconds(now, duration) if duration else None,
        critical=False,
    )
