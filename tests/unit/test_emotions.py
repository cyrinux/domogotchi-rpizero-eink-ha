"""Emotion priority, override, expiry and message tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from domogotchi.config.loader import load_config_from_dict
from domogotchi.domain.emotion import (
    Emotion,
    EmotionRequest,
    pick_request,
)
from domogotchi.domain.notification import NotificationSeverity
from domogotchi.domain.state import HomeState
from domogotchi.emotions.engine import (
    EmotionEngine,
    EmotionInputs,
    manual_emotion_request,
    notification_emotion_request,
)
from domogotchi.i18n import Translator

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def engine(config=None):
    config = config or load_config_from_dict(
        {"home": {"mode": "automatic"}, "emotions": {"seed": 7}}, base_dir="/tmp"
    )
    return EmotionEngine(config, Translator("en"))


def inputs(**kwargs):
    defaults = {
        "now": NOW,
        "home": HomeState.empty(received_at=NOW),
        "connected": True,
        "home_fresh": True,
    }
    defaults.update(kwargs)
    return EmotionInputs(**defaults)


def test_default_emotion_and_message_rotation():
    e = engine()
    resolved = e.resolve(inputs())
    assert resolved.emotion is Emotion.HAPPY
    first = resolved.message
    assert first
    # A new emotion picks a new message; the same emotion keeps it until rotation.
    assert e.resolve(inputs(now=NOW + timedelta(seconds=10))).message == first
    rotated = e.resolve(inputs(now=NOW + timedelta(seconds=301)))
    assert rotated.message != first


def test_manual_override_beats_normal_rule_but_not_critical():
    e = engine()
    sick = EmotionRequest.from_spec(Emotion.SICK, "rule:sick", now=NOW)
    manual = manual_emotion_request(Emotion.HAPPY, now=NOW)
    resolved = e.resolve(inputs(requests=[sick], manual_override=manual))
    assert resolved.emotion is Emotion.HAPPY
    assert resolved.source == "manual"

    panic = EmotionRequest.from_spec(Emotion.PANICKED, "rule:smoke", now=NOW, critical=True)
    resolved = e.resolve(inputs(requests=[panic], manual_override=manual))
    assert resolved.emotion is Emotion.PANICKED
    assert resolved.critical


def test_sleep_mode_and_night_precedence():
    e = engine()
    sick = EmotionRequest.from_spec(Emotion.SICK, "rule:sick", now=NOW)
    resolved = e.resolve(inputs(requests=[sick], sleep_mode=True))
    assert resolved.emotion is Emotion.SLEEPING
    # Manual still wins over the sleep switch, but a critical alert does not.
    manual = manual_emotion_request(Emotion.HAPPY, now=NOW)
    assert (
        e.resolve(inputs(requests=[sick], sleep_mode=True, manual_override=manual)).emotion
        is Emotion.HAPPY
    )
    # Nighttime sleepy vs presence away: away sleeping wins.
    away = HomeState.from_payload({"presence": "away"}, received_at=NOW)
    resolved = e.resolve(inputs(home=away, night=True))
    assert resolved.emotion is Emotion.SLEEPING


def test_connection_and_waiting():
    e = engine()
    assert e.resolve(inputs(connected=False)).emotion is Emotion.CONFUSED
    assert e.resolve(inputs(home_fresh=False)).emotion is Emotion.THINKING
    panic = EmotionRequest.from_spec(Emotion.PANICKED, "rule:smoke", now=NOW, critical=True)
    assert e.resolve(inputs(connected=False, requests=[panic])).emotion is Emotion.PANICKED


def test_expiry_and_manual_expiry():
    e = engine()
    request = EmotionRequest.from_spec(
        Emotion.EXCITED, "rule:arrival", now=NOW, expires_at=NOW + timedelta(seconds=5)
    )
    assert e.resolve(inputs(requests=[request], now=NOW)).emotion is Emotion.EXCITED
    assert (
        e.resolve(inputs(requests=[request], now=NOW + timedelta(seconds=6))).emotion
        is Emotion.HAPPY
    )
    manual = manual_emotion_request(Emotion.LOVE, now=NOW, duration=30)
    assert e.resolve(inputs(manual_override=manual, now=NOW)).emotion is Emotion.LOVE
    assert (
        e.resolve(inputs(manual_override=manual, now=NOW + timedelta(seconds=31))).emotion
        is Emotion.HAPPY
    )


def test_notification_emotion_priority_and_severity():
    e = engine()
    warning = notification_emotion_request(
        emotion=Emotion.WORRIED,
        severity=NotificationSeverity.WARNING,
        source="notification:1",
        now=NOW,
        expires_at=NOW + timedelta(minutes=1),
    )
    info = notification_emotion_request(
        emotion=Emotion.HAPPY,
        severity=NotificationSeverity.INFO,
        source="notification:2",
        now=NOW,
        expires_at=NOW + timedelta(minutes=1),
    )
    requests = [warning, info]
    assert requests[0] is not None
    assert pick_request([request for request in requests if request]).emotion is Emotion.WORRIED
    assert e.resolve(inputs(notification_request=warning)).emotion is Emotion.WORRIED


def test_resolution_is_deterministic_for_equal_priority():
    a = EmotionRequest.from_spec(Emotion.BUSY, "rule:b", now=NOW, priority=500)
    b = EmotionRequest.from_spec(Emotion.ANGRY, "rule:a", now=NOW, priority=500)
    chosen = pick_request([a, b])
    assert chosen is not None
    assert chosen.source == "rule:a"
