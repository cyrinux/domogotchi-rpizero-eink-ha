"""MQTT topics, command parsing, discovery and payload tests."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from domogotchi.config.loader import load_config_from_dict
from domogotchi.domain.emotion import ALL_EMOTIONS
from domogotchi.domain.notification import NotificationSeverity
from domogotchi.domain.state import HomeState
from domogotchi.domain.telemetry import TelemetrySnapshot
from domogotchi.health.score import HealthScorer
from domogotchi.mqtt.commands import (
    AcknowledgeCommand,
    CommandError,
    NotificationCommand,
    RefreshCommand,
    SetCharacterCommand,
    SetEmotionCommand,
    SetMessageCommand,
    SetModeCommand,
    SetSceneCommand,
    SetSleepCommand,
    parse_command,
)
from domogotchi.mqtt.discovery import build_discovery_entries
from domogotchi.mqtt.payloads import (
    build_event_payload,
    build_state_payload,
    build_telemetry_payload,
)
from domogotchi.mqtt.topics import Topics

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def config():
    return load_config_from_dict(
        {"device": {"id": "living-room"}, "notifications": {"max_lifetime": 3600}},
        base_dir="/tmp",
    )


@pytest.fixture
def topics(config):
    return Topics.from_config(config)


def parse(topic, payload, *, retained=False, config=None, topics=None):
    config = config or load_config_from_dict({}, base_dir="/tmp")
    topics = topics or Topics.from_config(config)
    return parse_command(
        topic,
        payload,
        now=NOW,
        topics=topics,
        max_age=300,
        retained=retained,
        notification_config=config.notifications,
    )


def test_default_topic_structure(config):
    topics = Topics.from_config(config)
    assert topics.availability == "domogotchi/living-room/availability"
    assert topics.state == "domogotchi/living-room/state"
    assert topics.telemetry == "domogotchi/living-room/telemetry"
    assert topics.emotion_set == "domogotchi/living-room/emotion/set"
    assert topics.message_set == "domogotchi/living-room/message/set"
    assert topics.scene_set == "domogotchi/living-room/scene/set"
    assert topics.character_set == "domogotchi/living-room/character/set"
    assert topics.mode_set == "domogotchi/living-room/mode/set"
    assert topics.notification_set == "domogotchi/living-room/notification/set"
    assert topics.refresh_set == "domogotchi/living-room/refresh/set"
    assert topics.acknowledge_set == "domogotchi/living-room/acknowledge/set"
    assert topics.sleep_set == "domogotchi/living-room/sleep/set"
    assert topics.events == "domogotchi/living-room/events"
    assert topics.discovery_topic("homeassistant", "sensor", "emotion") == (
        "homeassistant/sensor/domogotchi_living-room/emotion/config"
    )


def test_emotion_command_plain_json_and_auto(config, topics):
    command = parse(topics.emotion_set, "happy", config=config, topics=topics)
    assert isinstance(command, SetEmotionCommand)
    assert command.emotion is not None and command.emotion.value == "happy"
    command = parse(
        topics.emotion_set,
        json.dumps({"emotion": "sick", "message": "Fresh air!", "duration": 30}),
        config=config,
        topics=topics,
    )
    assert command.emotion.value == "sick"
    assert command.message == "Fresh air!"
    assert command.expires_at == NOW + timedelta(seconds=30)
    auto = parse(topics.emotion_set, "auto", config=config, topics=topics)
    assert auto.emotion is None
    with pytest.raises(CommandError, match="unknown emotion"):
        parse(topics.emotion_set, "elated", config=config, topics=topics)


def test_commands_validate_staleness_retained_and_expiry(config, topics):
    old = {"timestamp": (NOW - timedelta(hours=1)).isoformat(), "emotion": "happy"}
    with pytest.raises(CommandError, match="stale"):
        parse(topics.emotion_set, json.dumps(old), config=config, topics=topics)
    with pytest.raises(CommandError, match="retained"):
        parse(topics.emotion_set, "happy", retained=True, config=config, topics=topics)
    with pytest.raises(CommandError, match="expired"):
        parse(
            topics.emotion_set,
            json.dumps(
                {"emotion": "happy", "expires_at": (NOW - timedelta(seconds=1)).isoformat()}
            ),
            config=config,
            topics=topics,
        )
    fresh_retained = {
        "emotion": "happy",
        "timestamp": (NOW - timedelta(seconds=5)).isoformat(),
    }
    command = parse(
        topics.emotion_set, json.dumps(fresh_retained), retained=True, config=config, topics=topics
    )
    assert command.emotion.value == "happy"
    with pytest.raises(CommandError, match="too long"):
        parse(
            topics.emotion_set,
            json.dumps({"emotion": "happy", "duration": 999999}),
            config=config,
            topics=topics,
        )


def test_other_command_types(config, topics):
    message = parse(topics.message_set, "Hello", config=config, topics=topics)
    assert isinstance(message, SetMessageCommand)
    assert message.message == "Hello"

    scene = parse(topics.scene_set, "welcome", config=config, topics=topics)
    assert isinstance(scene, SetSceneCommand)
    assert scene.scene.name == "welcome"

    character = parse(topics.character_set, "my-ghost", config=config, topics=topics)
    assert isinstance(character, SetCharacterCommand)
    assert character.character == "my-ghost"

    mode = parse(topics.mode_set, "dashboard", config=config, topics=topics)
    assert isinstance(mode, SetModeCommand)
    assert mode.mode == "dashboard"
    with pytest.raises(CommandError, match="display mode"):
        parse(topics.mode_set, "cinema", config=config, topics=topics)

    refresh = parse(topics.refresh_set, "refresh", config=config, topics=topics)
    assert isinstance(refresh, RefreshCommand)

    acknowledge = parse(topics.acknowledge_set, "all", config=config, topics=topics)
    assert isinstance(acknowledge, AcknowledgeCommand)
    assert acknowledge.all

    sleep = parse(topics.sleep_set, "ON", config=config, topics=topics)
    assert isinstance(sleep, SetSleepCommand)
    assert sleep.sleep is True
    with pytest.raises(CommandError, match="true/false"):
        parse(topics.sleep_set, "maybe", config=config, topics=topics)

    with pytest.raises(CommandError, match="unknown command topic"):
        parse("domogotchi/living-room/unknown/set", "x", config=config, topics=topics)
    with pytest.raises(CommandError, match="empty"):
        parse(topics.emotion_set, "", config=config, topics=topics)
    with pytest.raises(CommandError, match="invalid JSON"):
        parse(topics.emotion_set, "{broken", config=config, topics=topics)


def test_notification_command(config, topics):
    command = parse(
        topics.notification_set,
        json.dumps(
            {
                "title": "Leak",
                "message": "Water in the basement",
                "severity": "critical",
                "emotion": "scared",
                "duration": 60,
            }
        ),
        config=config,
        topics=topics,
    )
    assert isinstance(command, NotificationCommand)
    assert command.notification.title == "Leak"
    assert command.notification.severity is NotificationSeverity.CRITICAL
    assert command.notification.emotion.value == "scared"
    assert command.notification.expires_at == NOW + timedelta(seconds=60)

    plain = parse(topics.notification_set, "Hello human", config=config, topics=topics)
    assert plain.notification.message == "Hello human"
    with pytest.raises(CommandError, match="message"):
        parse(
            topics.notification_set, json.dumps({"title": "No body"}), config=config, topics=topics
        )


def test_discovery_entities_are_unique_and_complete(config):
    topics = Topics.from_config(config)
    entries = build_discovery_entries(config, topics, ["ascii", "cat", "ghost"])
    object_ids = [object_id for _, object_id, _ in entries]
    assert len(object_ids) == len(set(object_ids))
    required = {
        "emotion",
        "message",
        "scene",
        "health_score",
        "wifi_signal",
        "uptime",
        "version",
        "cpu_temperature",
        "refresh",
        "acknowledge",
        "character",
        "display_mode",
        "emotion_override",
        "sleep_mode",
        "notification",
    }
    assert required <= set(object_ids)
    unique_ids = [payload["unique_id"] for _, _, payload in entries]
    assert len(unique_ids) == len(set(unique_ids))
    for component, _object_id, payload in entries:
        assert payload["platform"] == component
        assert payload["unique_id"].startswith("domogotchi_living-room_")
        assert payload["availability"][0]["topic"] == topics.availability
        assert payload["device"]["identifiers"] == ["domogotchi_living-room"]
    by_id = {object_id: payload for _, object_id, payload in entries}
    assert by_id["emotion"]["device_class"] == "enum"
    assert by_id["emotion"]["options"] == [emotion.value for emotion in ALL_EMOTIONS]
    assert by_id["character"]["options"] == ["ascii", "cat", "ghost"]
    assert by_id["emotion_override"]["options"] == ["auto"] + [
        emotion.value for emotion in ALL_EMOTIONS
    ]
    assert by_id["display_mode"]["options"] == [
        "auto",
        "pet",
        "dashboard",
        "notification",
        "night",
        "offline",
    ]
    assert by_id["notification"]["command_topic"] == topics.notification_set


def test_discovery_battery_and_notify_configuration():
    battery_config = load_config_from_dict(
        {"battery": {"provider": "mock"}, "notifications": {"notify_entity": False}},
        base_dir="/tmp",
    )
    topics = Topics.from_config(battery_config)
    entries = build_discovery_entries(battery_config, topics, ["cat"])
    object_ids = {object_id for _, object_id, _ in entries}
    assert {"battery", "charging"} <= object_ids
    assert "notification" not in object_ids

    no_battery = load_config_from_dict({}, base_dir="/tmp")
    entries = build_discovery_entries(no_battery, Topics.from_config(no_battery), ["cat"])
    assert "battery" not in {object_id for _, object_id, _ in entries}


def test_state_and_telemetry_payloads(config):
    home = HomeState.from_payload(
        {"sensors": {"temperature": 21}, "presence": "home"}, received_at=NOW
    )
    from domogotchi.domain.emotion import Emotion, EmotionRequest

    resolved = EmotionRequest.from_spec(Emotion.HAPPY, "test", now=NOW).resolve("Hello")
    strict_health = load_config_from_dict({"health": {"min_categories": 4}}, base_dir="/tmp")
    payload = json.loads(
        build_state_payload(
            device_id="living-room",
            now=NOW,
            emotion=resolved,
            scene="home",
            character="cat",
            display_mode="auto",
            manual_override=None,
            sleep_mode=False,
            health=HealthScorer(strict_health.health).score(home),
            notification=None,
            home=home,
            connected=True,
            home_fresh=True,
            active_rules=[],
        )
    )
    assert payload["emotion"] == "happy"
    assert payload["message"] == "Hello"
    assert payload["health"]["status"] == "insufficient_data"
    assert payload["home"]["sensors"]["temperature"]["value"] == 21
    assert payload["notification"] is None
    assert "password" not in json.dumps(payload)

    telemetry = json.loads(
        build_telemetry_payload(
            TelemetrySnapshot(
                wifi_rssi=-61, uptime_s=123, cpu_temp_c=44.2, battery_percent=87, charging=True
            )
        )
    )
    assert telemetry["wifi_rssi"] == -61
    assert telemetry["battery_percent"] == 87
    event = json.loads(build_event_payload("hello", now=NOW, details={"x": 1}))
    assert event["event"] == "hello"
    assert event["x"] == 1
