"""Tests for rule timing, priorities, hysteresis, notifications and actions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from domogotchi.config.loader import load_config_from_dict
from domogotchi.config.model import ConfigError
from domogotchi.domain.state import HomeState
from domogotchi.i18n import Translator
from domogotchi.rules.engine import RuleEngine

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_config(rules, *, mode="automatic"):
    return load_config_from_dict(
        {
            "home": {"mode": mode, "rules": rules},
            "notifications": {
                "max_lifetime": 3600,
                "default_duration": 300,
                "warning_duration": 300,
            },
        },
        base_dir="/tmp",
    )


def state(**sensors):
    return HomeState.from_payload({"sensors": sensors}, received_at=NOW)


def test_for_duration_and_hysteresis():
    config = make_config(
        [
            {
                "id": "co2_high",
                "when": {"sensor": "co2", "above": 1200},
                "emotion": "sick",
                "for": 120,
                "hysteresis": 300,
                "notify": {"title": "CO2", "message": "Open a window", "severity": "warning"},
            }
        ]
    )
    engine = RuleEngine(config, Translator("en"))
    outcome = engine.evaluate(state(co2=1300), NOW)
    assert outcome.requests == []  # minimum duration not reached
    assert outcome.notifications == []
    outcome = engine.evaluate(state(co2=1300), NOW + timedelta(seconds=60))
    assert outcome.requests == []
    outcome = engine.evaluate(state(co2=1300), NOW + timedelta(seconds=121))
    assert len(outcome.requests) == 1
    assert outcome.requests[0].emotion.value == "sick"
    assert len(outcome.notifications) == 1
    assert outcome.notifications[0].title == "CO2"
    assert outcome.notifications[0].expires_at == NOW + timedelta(seconds=121 + 300)
    # Hysteresis keeps the rule active until 900.
    assert engine.evaluate(state(co2=1100), NOW + timedelta(seconds=180)).requests == []
    assert engine.active_rules()[0].id == "co2_high"
    outcome = engine.evaluate(state(co2=850), NOW + timedelta(seconds=200))
    assert outcome.events[-1].kind == "rule_deactivated"
    assert engine.active_rules() == []


def test_edge_one_shot_suppression_and_cooldown():
    config = make_config(
        [
            {
                "id": "dishes",
                "when": {"sensor": "dishwasher", "equals": "done"},
                "emotion": "proud",
                "edge": True,
                "duration": 100,
                "cooldown": 600,
            }
        ]
    )
    engine = RuleEngine(config, Translator("en"))
    assert len(engine.evaluate(state(dishwasher="done"), NOW).requests) == 1
    # Condition remains true: the edge rule must not re-fire every tick.
    assert engine.evaluate(state(dishwasher="done"), NOW + timedelta(seconds=10)).requests == []
    # Duration ends; suppressed until the condition goes false.
    outcome = engine.evaluate(state(dishwasher="done"), NOW + timedelta(seconds=101))
    assert outcome.events[-1].kind == "rule_deactivated"
    assert engine.evaluate(state(dishwasher="done"), NOW + timedelta(seconds=200)).requests == []
    # Condition clears, then can fire again only after cooldown.
    engine.evaluate(state(dishwasher="idle"), NOW + timedelta(seconds=300))
    assert engine.evaluate(state(dishwasher="done"), NOW + timedelta(seconds=400)).requests == []
    assert (
        len(engine.evaluate(state(dishwasher="done"), NOW + timedelta(seconds=710)).requests) == 1
    )


def test_time_window_and_missing_values():
    config = make_config(
        [
            {
                "id": "night_air",
                "when": {"sensor": "co2", "above": 1200},
                "emotion": "sick",
                "window": "22:00-07:00",
            },
            {
                "id": "missing_alert",
                "when": {"sensor": "co2", "present": False},
                "emotion": "confused",
            },
        ]
    )
    engine = RuleEngine(config, Translator("en"))
    engine.evaluate(state(co2=1500), NOW)
    assert engine.active_rules() == []
    engine.evaluate(state(), NOW + timedelta(hours=10))
    assert engine.active_rules()[0].id == "missing_alert"
    engine.evaluate(state(co2=1500), NOW + timedelta(hours=10, seconds=1))
    assert [rule.id for rule in engine.active_rules()] == ["night_air"]


def test_rule_mode_and_scene_actions_and_priority():
    config = make_config(
        [
            {
                "id": "low_priority",
                "when": {"sensor": "noise", "above": 50},
                "emotion": "angry",
                "priority": 100,
                "mode": "dashboard",
            },
            {
                "id": "high_priority",
                "when": {"sensor": "noise", "above": 50},
                "emotion": "panicked",
                "priority": 900,
                "critical": True,
                "mode": "pet",
                "scene": "alert",
                "notify": {"severity": "critical", "message": "Too loud"},
            },
        ]
    )
    engine = RuleEngine(config, Translator("en"))
    outcome = engine.evaluate(state(noise=90), NOW)
    requests = engine.active_requests(NOW)
    assert {request.emotion.value for request in requests} == {"angry", "panicked"}
    assert outcome.mode == "pet"  # highest priority rule wins
    assert outcome.scene == "alert"
    # Critical request sorts first regardless of the other request.
    from domogotchi.domain.emotion import pick_request

    assert pick_request(requests).emotion.value == "panicked"


def test_notification_expiry_is_validated_by_config():
    with pytest.raises(ConfigError):
        make_config(
            [
                {
                    "id": "bad",
                    "when": {"sensor": "x", "equals": 1},
                    "emotion": "happy",
                    "notify": {"expires_after": 999999, "message": "too long"},
                }
            ]
        )


def test_active_requests_expire_with_duration():
    config = make_config(
        [
            {
                "id": "excited",
                "when": {"sensor": "presence", "equals": "home"},
                "emotion": "excited",
                "edge": True,
                "duration": 60,
            }
        ]
    )
    engine = RuleEngine(config, Translator("en"))
    engine.evaluate(state(presence="home"), NOW)
    assert len(engine.active_requests(NOW + timedelta(seconds=30))) == 1
    assert engine.active_requests(NOW + timedelta(seconds=61)) == []
