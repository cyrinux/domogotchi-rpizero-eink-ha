"""Health score and notification manager unit tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from domogotchi.config.loader import load_config_from_dict
from domogotchi.domain.notification import Notification, NotificationManager
from domogotchi.domain.state import HomeState
from domogotchi.health.score import HealthScorer

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_health_insufficient_and_missing_is_not_healthy():
    scorer = HealthScorer()
    result = scorer.score(HomeState.empty(received_at=NOW))
    assert result.score is None
    assert result.status == "insufficient_data"
    assert not result.sufficient
    assert "air_quality" in result.missing

    # Thermal + device availability is still below a stricter minimum.
    partial = HomeState.from_payload({"sensors": {"temperature": 21}}, received_at=NOW)
    strict = load_config_from_dict({"health": {"min_categories": 4}}, base_dir="/tmp")
    result = HealthScorer(strict.health).score(partial)
    assert result.score is None
    assert result.status == "insufficient_data"


def test_health_healthy_home_and_bad_air():
    healthy = HomeState.from_payload(
        {
            "sensors": {
                "temperature": 21,
                "humidity": 50,
                "co2": 700,
                "pm25": 5,
                "power": 200,
            },
            "activities": {},
            "tasks": {"dishwasher": "done"},
            "security": {"water_leak": False, "smoke": False},
            "devices": {"a": True, "b": True},
        },
        received_at=NOW,
    )
    scorer = HealthScorer()
    result = scorer.score(healthy)
    assert result.sufficient
    assert result.score == 100.0

    bad = HomeState.from_payload(
        {
            "sensors": {
                "temperature": 21,
                "humidity": 50,
                "co2": 1500,
                "pm25": 5,
                "power": 200,
            },
            "security": {"water_leak": False, "smoke": False},
            "devices": {"a": True},
        },
        received_at=NOW,
    )
    assert scorer.score(bad).score < result.score


def test_health_security_penalty_and_disabled_categories():
    state = HomeState.from_payload(
        {
            "sensors": {"temperature": 21, "humidity": 50},
            "security": {"smoke": True},
            "devices": {"a": True},
        },
        received_at=NOW,
    )
    scorer = HealthScorer()
    result = scorer.score(state)
    assert result.sufficient
    assert result.categories["security"].score == 0.0

    config = load_config_from_dict(
        {"health": {"disabled": ["security"], "weights": {"thermal": 0}}}, base_dir="/tmp"
    )
    result = HealthScorer(config.health).score(state)
    assert result.categories["security"].score is None
    assert result.categories["thermal"].score is None


def test_health_min_categories_and_custom_thresholds():
    config = load_config_from_dict(
        {
            "health": {
                "min_categories": 4,
                "thresholds": {"thermal": {"temp_min_good": 19, "temp_max_good": 23}},
            }
        },
        base_dir="/tmp",
    )
    state = HomeState.from_payload({"sensors": {"temperature": 25}}, received_at=NOW)
    result = HealthScorer(config.health).score(state)
    assert result.status == "insufficient_data"


def test_notification_manager_priority_ack_and_expiry():
    manager = NotificationManager(max_stored=3)
    info = Notification.create(
        id="info",
        title="Info",
        message="info",
        severity="info",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    warning = Notification.create(
        id="warn",
        title="Warn",
        message="warn",
        severity="warning",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    critical = Notification.create(
        id="crit",
        title="Crit",
        message="crit",
        severity="critical",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    for item in (info, warning, critical):
        manager.add(item, now=NOW)
    assert manager.current(NOW).id == "crit"
    assert [item.id for item in manager.acknowledge(NOW)] == ["crit"]
    assert manager.current(NOW).id == "warn"
    assert manager.latest(NOW).id == "crit"
    assert {item.id for item in manager.acknowledge_all(NOW)} == {"info", "warn"}
    assert manager.current(NOW) is None
    # Expiry purges notifications.
    assert manager.current(NOW + timedelta(minutes=6)) is None
    assert manager.latest(NOW + timedelta(minutes=6)) is None


def test_notification_expired_rejected_and_capped():
    manager = NotificationManager(max_stored=2)
    notification = Notification.create(
        title="Old", message="old", created_at=NOW, expires_at=NOW - timedelta(seconds=1)
    )
    try:
        manager.add(notification, now=NOW)
    except ValueError as exc:
        assert "expired" in str(exc)
    else:
        raise AssertionError("expired notification should be rejected")
    for index in range(4):
        manager.add(
            Notification.create(
                id=f"n{index}", title="N", message="M", created_at=NOW + timedelta(seconds=index)
            ),
            now=NOW + timedelta(seconds=index),
        )
    assert len(list(manager.all())) == 2
