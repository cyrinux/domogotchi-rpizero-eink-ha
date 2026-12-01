"""Stateful evaluation of declarative home rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from domogotchi.config.model import Config
from domogotchi.domain.emotion import EmotionRequest
from domogotchi.domain.notification import Notification, NotificationSeverity
from domogotchi.domain.state import HomeState
from domogotchi.i18n import Translator
from domogotchi.rules.conditions import Truth
from domogotchi.rules.model import RuleConfig
from domogotchi.utils import add_seconds, isoformat, time_in_windows


@dataclass
class RuleRuntime:
    rule: RuleConfig
    active: bool = False
    candidate_since: Optional[datetime] = None
    active_since: Optional[datetime] = None
    last_fired: Optional[datetime] = None
    last_deactivated: Optional[datetime] = None
    notification_id: Optional[str] = None
    activation_count: int = 0
    suppressed_until_false: bool = False

    @property
    def rule_id(self) -> str:
        return self.rule.id


@dataclass(frozen=True)
class RuleEvent:
    kind: str
    rule_id: str
    at: datetime
    emotion: Optional[str] = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.kind,
            "rule_id": self.rule_id,
            "emotion": self.emotion,
            "reason": self.reason,
            "timestamp": isoformat(self.at),
        }


@dataclass
class RuleOutcome:
    requests: list[EmotionRequest] = field(default_factory=list)
    notifications: list[Notification] = field(default_factory=list)
    events: list[RuleEvent] = field(default_factory=list)
    scene: Optional[str] = None
    mode: Optional[str] = None


class RuleEngine:
    def __init__(self, config: Config, translator: Translator):
        self.config = config
        self.translator = translator
        self.notifications_config = config.notifications
        self.runtimes: dict[str, RuleRuntime] = {
            rule.id: RuleRuntime(rule) for rule in config.home.rules
        }

    def evaluate(self, state: HomeState, now: datetime) -> RuleOutcome:
        outcome = RuleOutcome()
        for runtime in self.runtimes.values():
            event = self._evaluate_one(runtime, state, now, outcome)
            if event:
                outcome.events.append(event)
        self._pick_actions(outcome)
        return outcome

    def active_requests(self, now: datetime) -> list[EmotionRequest]:
        requests = []
        for runtime in self.runtimes.values():
            if not runtime.active:
                continue
            request = self._emotion_request(runtime, now)
            if request is not None and not request.expired(now):
                requests.append(request)
        return requests

    def active_rules(self) -> list[RuleConfig]:
        return [runtime.rule for runtime in self.runtimes.values() if runtime.active]

    def _evaluate_one(
        self, runtime: RuleRuntime, state: HomeState, now: datetime, outcome: RuleOutcome
    ) -> Optional[RuleEvent]:
        rule = runtime.rule
        if not rule.enabled:
            if runtime.active:
                self._deactivate(runtime, now, outcome, reason="disabled")
                return RuleEvent("rule_deactivated", rule.id, now, reason="disabled")
            return None
        if rule.windows and not time_in_windows(now, rule.windows, rule.weekdays):
            if runtime.active:
                self._deactivate(runtime, now, outcome, reason="outside_time_window")
                return RuleEvent("rule_deactivated", rule.id, now, reason="outside_time_window")
            runtime.candidate_since = None
            return None

        truth = rule.when.evaluate(
            state.reading, active=runtime.active, rule_hysteresis=rule.hysteresis
        )
        if truth is Truth.UNKNOWN and rule.on_missing in ("true", "false"):
            truth = Truth.TRUE if rule.on_missing == "true" else Truth.FALSE
        elif truth is Truth.UNKNOWN and rule.on_missing == "ignore":
            return None

        if truth is Truth.TRUE:
            if runtime.active:
                if self._duration_expired(runtime, now, rule):
                    self._deactivate(runtime, now, outcome, reason="duration")
                    runtime.suppressed_until_false = True
                    return RuleEvent("rule_deactivated", rule.id, now, reason="duration")
                return None
            if runtime.suppressed_until_false:
                return None
            if self._in_cooldown(runtime, now, rule):
                runtime.candidate_since = None
                return None
            if runtime.candidate_since is None:
                runtime.candidate_since = now
            if rule.for_seconds > 0:
                elapsed = (now - runtime.candidate_since).total_seconds()
                if elapsed < rule.for_seconds:
                    return None
            self._activate(runtime, now, outcome)
            return RuleEvent(
                "rule_activated",
                rule.id,
                now,
                emotion=rule.emotion.value if rule.emotion else None,
                reason=rule.description or rule.display_title,
            )

        # false or unknown
        runtime.candidate_since = None
        runtime.suppressed_until_false = False
        if runtime.active:
            self._deactivate(runtime, now, outcome, reason=str(truth.value))
            return RuleEvent("rule_deactivated", rule.id, now, reason=str(truth.value))
        return None

    def _activate(self, runtime: RuleRuntime, now: datetime, outcome: RuleOutcome) -> None:
        runtime.active = True
        runtime.active_since = now
        runtime.last_fired = now
        runtime.activation_count += 1
        runtime.suppressed_until_false = False
        request = self._emotion_request(runtime, now)
        if request is not None:
            outcome.requests.append(request)
        notification = self._build_notification(runtime, now)
        if notification is not None:
            runtime.notification_id = notification.id
            outcome.notifications.append(notification)

    def _deactivate(
        self, runtime: RuleRuntime, now: datetime, outcome: RuleOutcome, *, reason: str
    ) -> None:
        _ = outcome
        runtime.active = False
        runtime.active_since = None
        runtime.candidate_since = None
        runtime.last_deactivated = now
        runtime.notification_id = None
        _ = reason

    def _emotion_request(self, runtime: RuleRuntime, now: datetime) -> Optional[EmotionRequest]:
        rule = runtime.rule
        if rule.emotion is None:
            return None
        expires_at = None
        duration = rule.effective_duration()
        if duration is not None:
            anchor = runtime.active_since or now
            expires_at = add_seconds(anchor, duration)
        return EmotionRequest.from_spec(
            rule.emotion,
            source=f"rule:{rule.id}",
            now=runtime.active_since or now,
            priority=rule.effective_priority(),
            severity=rule.effective_severity(),
            message=rule.message,
            expires_at=expires_at,
            critical=rule.effective_critical(),
            rule_id=rule.id,
        )

    def _build_notification(self, runtime: RuleRuntime, now: datetime) -> Optional[Notification]:
        rule = runtime.rule
        if rule.notify is None:
            return None
        action = rule.notify
        severity = action.severity
        ttl = action.expires_after
        if ttl is None:
            ttl = {
                NotificationSeverity.INFO: self.notifications_config.default_duration,
                NotificationSeverity.WARNING: self.notifications_config.warning_duration,
                NotificationSeverity.CRITICAL: self.notifications_config.critical_duration,
            }[severity]
        ttl = min(float(ttl), self.notifications_config.max_lifetime)
        emotion = action.emotion or rule.emotion
        message = action.message or rule.message
        if not message:
            if emotion is not None:
                messages = self.translator.messages(emotion)
                message = messages[0] if messages else self.translator.emotion_label(emotion)
            else:
                message = rule.description or rule.display_title
        title = action.title or rule.title or rule.display_title
        expires_at = add_seconds(now, ttl) if ttl is not None else None
        return Notification.create(
            id=f"rule:{rule.id}:{int(now.timestamp())}:{runtime.activation_count}",
            title=title,
            message=message,
            severity=severity,
            emotion=emotion,
            created_at=now,
            expires_at=expires_at,
            source=f"rule:{rule.id}",
            prop=action.prop,
        )

    def _in_cooldown(self, runtime: RuleRuntime, now: datetime, rule: RuleConfig) -> bool:
        if rule.cooldown <= 0:
            return False
        anchors = [moment for moment in (runtime.last_fired, runtime.last_deactivated) if moment]
        if not anchors:
            return False
        return (now - max(anchors)).total_seconds() < rule.cooldown

    def _duration_expired(self, runtime: RuleRuntime, now: datetime, rule: RuleConfig) -> bool:
        duration = rule.effective_duration()
        if duration is None:
            return False
        return (
            runtime.active_since is not None
            and (now - runtime.active_since).total_seconds() >= duration
        )

    def _pick_actions(self, outcome: RuleOutcome) -> None:
        active = [runtime for runtime in self.runtimes.values() if runtime.active]
        active.sort(
            key=lambda runtime: (
                -runtime.rule.effective_priority(),
                runtime.rule.id,
            )
        )
        for runtime in active:
            if runtime.rule.mode and outcome.mode is None:
                outcome.mode = runtime.rule.mode
            if runtime.rule.scene and outcome.scene is None:
                outcome.scene = runtime.rule.scene
