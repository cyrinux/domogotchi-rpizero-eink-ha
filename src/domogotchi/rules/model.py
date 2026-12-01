"""Configuration model for declarative rules and notification actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

from domogotchi.domain.emotion import EMOTION_SPECS, Emotion, coerce_emotion
from domogotchi.domain.notification import NotificationSeverity, coerce_severity
from domogotchi.rules.conditions import Condition, ConditionSyntaxError, parse_condition
from domogotchi.utils import normalize_key, parse_duration, parse_time_of_day

VALID_DISPLAY_MODES = ("auto", "pet", "dashboard", "notification", "night", "offline")
VALID_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class RuleConfigError(ValueError):
    pass


@dataclass(frozen=True)
class NotifyAction:
    title: Optional[str] = None
    message: Optional[str] = None
    severity: NotificationSeverity = NotificationSeverity.INFO
    expires_after: Optional[float] = None
    emotion: Optional[Emotion] = None
    prop: Optional[str] = None


@dataclass(frozen=True)
class RuleConfig:
    id: str
    when: Condition
    emotion: Optional[Emotion] = None
    message: Optional[str] = None
    title: Optional[str] = None
    priority: Optional[int] = None
    severity: Optional[int] = None
    critical: bool = False
    duration: Optional[float] = None
    for_seconds: float = 0.0
    hysteresis: float = 0.0
    cooldown: float = 0.0
    windows: tuple[str, ...] = ()
    weekdays: Optional[tuple[str, ...]] = None
    edge: bool = False
    notify: Optional[NotifyAction] = None
    scene: Optional[str] = None
    mode: Optional[str] = None
    enabled: bool = True
    description: str = ""
    on_missing: str = "unknown"

    @property
    def display_title(self) -> str:
        if self.title:
            return self.title
        if self.emotion:
            return self.emotion.value.replace("_", " ").title()
        return self.id.replace("_", " ").title()

    def effective_priority(self) -> int:
        if self.priority is not None:
            return self.priority
        if self.emotion:
            return EMOTION_SPECS[self.emotion].priority
        return 100

    def effective_severity(self) -> int:
        if self.severity is not None:
            return self.severity
        if self.emotion:
            return EMOTION_SPECS[self.emotion].severity
        return 50

    def effective_critical(self) -> bool:
        if self.critical:
            return True
        if self.emotion:
            return EMOTION_SPECS[self.emotion].critical
        return bool(self.notify and self.notify.severity is NotificationSeverity.CRITICAL)

    def effective_duration(self) -> Optional[float]:
        if self.duration is not None:
            return self.duration
        if self.edge and self.emotion:
            return EMOTION_SPECS[self.emotion].default_duration or 300.0
        return None


def parse_rule(data: Any, path: str = "rule") -> RuleConfig:
    if not isinstance(data, Mapping):
        raise RuleConfigError(f"{path}: rule must be an object")
    known = {
        "id",
        "name",
        "description",
        "when",
        "condition",
        "emotion",
        "mood",
        "message",
        "title",
        "priority",
        "severity",
        "critical",
        "duration",
        "for",
        "min_duration",
        "hysteresis",
        "cooldown",
        "window",
        "time_window",
        "weekdays",
        "days",
        "edge",
        "one_shot",
        "notify",
        "notification",
        "scene",
        "mode",
        "display_mode",
        "enabled",
        "on_missing",
    }
    normalized = {normalize_key(key): value for key, value in data.items()}
    unknown = set(normalized) - known
    if unknown:
        raise RuleConfigError(f"{path}: unknown option(s): {', '.join(sorted(unknown))}")

    rule_id = str(normalized.get("id") or normalized.get("name") or "").strip()
    if not rule_id:
        raise RuleConfigError(f"{path}: rule requires a non-empty 'id'")
    if not all(char.isalnum() or char in "_-." for char in rule_id):
        raise RuleConfigError(
            f"{path}.id: use only letters, digits, dot, dash and underscore"
        )

    when_data = normalized.get("when") or normalized.get("condition")
    if when_data is None:
        raise RuleConfigError(f"{path}.when: a condition is required")
    try:
        condition = parse_condition(when_data, f"{path}.when")
    except ConditionSyntaxError as exc:
        raise RuleConfigError(str(exc)) from exc

    emotion_value = normalized.get("emotion", normalized.get("mood"))
    emotion = None
    if emotion_value is not None:
        emotion = coerce_emotion(emotion_value)
        if emotion is None:
            raise RuleConfigError(
                f"{path}.emotion: unknown emotion {emotion_value!r}; "
                f"choose one of {sorted(item.value for item in Emotion)}"
            )

    notify_data = normalized.get("notify", normalized.get("notification"))
    notify = _parse_notify(notify_data, f"{path}.notify")

    scene = normalized.get("scene")
    if scene is not None:
        scene = str(scene).strip()
        if not scene:
            raise RuleConfigError(f"{path}.scene: must not be empty")

    mode = normalized.get("mode", normalized.get("display_mode"))
    if mode is not None:
        mode = normalize_key(mode)
        if mode not in VALID_DISPLAY_MODES:
            raise RuleConfigError(
                f"{path}.mode: unsupported mode {mode!r}; "
                f"choose one of {', '.join(VALID_DISPLAY_MODES)}"
            )

    for_seconds = _duration(normalized.get("for", normalized.get("min_duration", 0)), f"{path}.for")
    hysteresis = _number(normalized.get("hysteresis", 0), f"{path}.hysteresis", non_negative=True)
    cooldown = _duration(normalized.get("cooldown", 0), f"{path}.cooldown")
    duration = None
    if normalized.get("duration") is not None:
        duration = _duration(normalized["duration"], f"{path}.duration")

    windows = _windows(normalized.get("window", normalized.get("time_window")), f"{path}.window")
    weekdays = _weekdays(normalized.get("weekdays", normalized.get("days")), f"{path}.weekdays")

    on_missing = normalize_key(normalized.get("on_missing", "unknown"))
    if on_missing not in {"unknown", "true", "false", "ignore"}:
        raise RuleConfigError(
            f"{path}.on_missing: must be unknown, true, false or ignore"
        )

    severity = None
    if normalized.get("severity") is not None:
        severity_value = normalized["severity"]
        if isinstance(severity_value, str):
            severity = {
                NotificationSeverity.INFO: 20,
                NotificationSeverity.WARNING: 60,
                NotificationSeverity.CRITICAL: 100,
            }[coerce_severity(severity_value)]
        else:
            severity = int(_number(severity_value, f"{path}.severity"))
            if not 0 <= severity <= 100:
                raise RuleConfigError(f"{path}.severity: must be between 0 and 100")

    if emotion is None and notify is None and scene is None and mode is None:
        raise RuleConfigError(
            f"{path}: a rule needs at least one action (emotion, notify, scene or mode)"
        )

    return RuleConfig(
        id=rule_id,
        when=condition,
        emotion=emotion,
        message=_optional_text(normalized.get("message")),
        title=_optional_text(normalized.get("title")),
        priority=int(normalized["priority"]) if normalized.get("priority") is not None else None,
        severity=severity,
        critical=bool(normalized.get("critical", False)),
        duration=duration,
        for_seconds=for_seconds,
        hysteresis=hysteresis,
        cooldown=cooldown,
        windows=windows,
        weekdays=weekdays,
        edge=bool(normalized.get("edge", normalized.get("one_shot", False))),
        notify=notify,
        scene=scene,
        mode=mode,
        enabled=bool(normalized.get("enabled", True)),
        description=str(normalized.get("description", "")),
        on_missing=on_missing,
    )


def parse_rules(data: Any, path: str = "home.rules") -> tuple[RuleConfig, ...]:
    if data is None:
        return ()
    if not isinstance(data, (list, tuple)):
        raise RuleConfigError(f"{path}: rules must be a list")
    rules = []
    seen = set()
    for index, item in enumerate(data):
        rule = parse_rule(item, f"{path}[{index}]")
        if rule.id in seen:
            raise RuleConfigError(f"{path}: duplicate rule id {rule.id!r}")
        seen.add(rule.id)
        rules.append(rule)
    return tuple(rules)


def _parse_notify(data: Any, path: str) -> Optional[NotifyAction]:
    if data is None or data is False:
        return None
    if data is True:
        return NotifyAction()
    if isinstance(data, str):
        return NotifyAction(message=data)
    if not isinstance(data, Mapping):
        raise RuleConfigError(f"{path}: notify must be true, false, text or an object")
    normalized = {normalize_key(key): value for key, value in data.items()}
    known = {"title", "message", "severity", "expires_after", "expire_after", "duration", "emotion", "prop"}
    unknown = set(normalized) - known
    if unknown:
        raise RuleConfigError(f"{path}: unknown notify option(s): {', '.join(sorted(unknown))}")
    severity = coerce_severity(normalized.get("severity", NotificationSeverity.INFO))
    emotion = None
    if normalized.get("emotion") is not None:
        emotion = coerce_emotion(normalized["emotion"])
        if emotion is None:
            raise RuleConfigError(
                f"{path}.emotion: unknown emotion {normalized['emotion']!r}"
            )
    expires = normalized.get("expires_after", normalized.get("expire_after", normalized.get("duration")))
    return NotifyAction(
        title=_optional_text(normalized.get("title")),
        message=_optional_text(normalized.get("message")),
        severity=severity,
        expires_after=_duration(expires, f"{path}.expires_after") if expires is not None else None,
        emotion=emotion,
        prop=_optional_text(normalized.get("prop")),
    )


def _duration(value: Any, path: str) -> float:
    try:
        result = parse_duration(value, 0.0)
    except ValueError as exc:
        raise RuleConfigError(f"{path}: {exc}") from exc
    return float(result or 0)


def _number(value: Any, path: str, *, non_negative: bool = False) -> float:
    if isinstance(value, bool):
        raise RuleConfigError(f"{path}: must be a number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise RuleConfigError(f"{path}: must be a number") from exc
    if non_negative and result < 0:
        raise RuleConfigError(f"{path}: must not be negative")
    return result


def _windows(value: Any, path: str) -> tuple[str, ...]:
    if value is None:
        return ()
    values = value if isinstance(value, (list, tuple)) else [value]
    result = []
    for index, window in enumerate(values):
        text = str(window).strip()
        if "-" not in text:
            raise RuleConfigError(f"{path}[{index}]: expected HH:MM-HH:MM")
        start, end = text.split("-", 1)
        try:
            parse_time_of_day(start)
            parse_time_of_day(end)
        except ValueError as exc:
            raise RuleConfigError(f"{path}[{index}]: {exc}") from exc
        result.append(text)
    return tuple(result)


def _weekdays(value: Any, path: str) -> Optional[tuple[str, ...]]:
    if value is None:
        return None
    values = value if isinstance(value, (list, tuple)) else [value]
    result = []
    for index, day in enumerate(values):
        normalized = normalize_key(day)[:3]
        if normalized not in VALID_WEEKDAYS:
            raise RuleConfigError(
                f"{path}[{index}]: unknown weekday {day!r}; use mon..sun"
            )
        result.append(normalized)
    return tuple(result)


def _optional_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
