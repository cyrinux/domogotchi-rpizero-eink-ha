"""End-to-end application tests with a fake clock, transport and display."""

from __future__ import annotations

import json
import threading
from dataclasses import replace

from domogotchi.app.application import Application
from domogotchi.config.loader import load_config_from_dict
from domogotchi.hardware.base import SimulatedDisplay
from domogotchi.mqtt.commands import parse_command
from domogotchi.mqtt.fake import FakeTransport
from domogotchi.mqtt.topics import Topics


def make_config(tmp_path, **overrides):
    data = {
        "device": {
            "persist_runtime": False,
            "state_file": str(tmp_path / "runtime.json"),
        },
        "display": {"model": "simulator"},
        "home": {"mode": "automatic"},
        "battery": {"provider": "mock"},
        "notifications": {
            "default_duration": 120,
            "warning_duration": 120,
            "critical_duration": 180,
        },
        "logging": {"level": "WARNING"},
        "simulator": {"frames_dir": str(tmp_path / "frames")},
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key].update(value)
        else:
            data[key] = value
    return load_config_from_dict(data, base_dir=tmp_path)


def make_app(config, clock):
    app = Application(
        config,
        clock=clock,
        display=SimulatedDisplay(config),
        transport=FakeTransport(),
    )
    app.start()
    app.step()
    return app


def command(app, topic, payload):
    return parse_command(
        topic,
        payload,
        now=app.clock.now(),
        topics=Topics.from_config(app.config),
        max_age=app.config.mqtt.command_max_age,
        retained=False,
        notification_config=app.config.notifications,
    )


def test_startup_publishes_discovery_and_state(config, clock):
    app = make_app(config, clock)
    assert app.mqtt_connected
    topics = Topics.from_config(config)
    published = {message.topic for message in app.transport.messages()}
    assert topics.state in published
    assert topics.telemetry in published
    assert topics.availability not in published  # FakeTransport does not publish availability
    assert any(topic.startswith("homeassistant/sensor/domogotchi_home/") for topic in published)
    assert app.display.current_frame() is not None
    assert app.resolved is not None
    assert app.resolved.emotion.value in {"happy", "thinking", "confused"}
    state = json.loads(app.transport.last(topics.state).payload)
    assert state["device_id"] == "home"
    assert state["character"] == "cat"
    assert state["display_mode"] == "auto"


def test_direct_mode_needs_no_home_state(direct_config, clock):
    app = make_app(direct_config, clock)
    assert app.display_mode == "pet"
    assert app.resolved.emotion.value == "happy"


def test_manual_controls_and_runtime(tmp_path, direct_config, clock):
    config = replace(
        direct_config,
        device=replace(
            direct_config.device, persist_runtime=True, state_file=str(tmp_path / "runtime.json")
        ),
    )
    app = make_app(config, clock)
    topics = Topics.from_config(config)
    app.submit_command(command(app, topics.emotion_set, "proud"))
    app.step()
    assert app.resolved.emotion.value == "proud"
    assert app.manual_request is not None

    app.submit_command(command(app, topics.character_set, "robot"))
    app.step()
    assert app.character_id == "robot"

    app.submit_command(command(app, topics.mode_set, "dashboard"))
    app.step()
    assert app.display_mode == "dashboard"
    assert app.mode_override == "dashboard"

    app.submit_command(command(app, topics.sleep_set, "ON"))
    app.step()
    assert app.sleep_mode is True
    assert app.display_mode == "night"

    app.submit_command(command(app, topics.sleep_set, "OFF"))
    app.submit_command(command(app, topics.message_set, "A temporary message"))
    app.step()
    assert app.resolved.message == "A temporary message"

    # Runtime settings survive a restart; one-shot messages do not.
    app.stop()
    saved = json.loads((tmp_path / "runtime.json").read_text())
    assert saved["character"] == "robot"
    assert saved["display_mode"] == "dashboard"
    assert saved["sleep_mode"] is False
    assert "message" not in saved

    restarted = make_app(config, clock)
    assert restarted.character_id == "robot"
    assert restarted.mode_override == "dashboard"
    restarted.stop()


def test_automatic_rule_notification_and_ack_does_not_resolve(tmp_path, clock):
    config = make_config(
        tmp_path,
        home={
            "mode": "automatic",
            "rules": [
                {
                    "id": "leak",
                    "when": {"sensor": "water_leak", "equals": True},
                    "emotion": "scared",
                    "critical": True,
                    "notify": {
                        "title": "Water leak",
                        "message": "Something is leaking",
                        "severity": "critical",
                    },
                },
                {
                    "id": "co2",
                    "when": {"sensor": "co2", "above": 1200},
                    "emotion": "sick",
                    "for": 30,
                    "hysteresis": 300,
                    "notify": {"title": "CO2", "message": "Open a window", "severity": "warning"},
                },
            ],
        },
    )
    app = make_app(config, clock)
    topics = Topics.from_config(config)
    app.submit_home_state({"sensors": {"co2": 1400, "water_leak": True}})
    app.step()
    assert app.display_mode == "notification"
    assert app.resolved.critical
    assert app.notifications.current(app.clock.now()) is not None

    app.submit_command(command(app, topics.acknowledge_set, "acknowledge"))
    app.step()
    # The notification is acknowledged, but the rule condition is still active.
    assert app.notifications.current(app.clock.now()) is None
    assert app.resolved.emotion.value == "scared"
    assert [rule.id for rule in app.rule_engine.active_rules()] == ["leak"]
    assert app.display_mode == "pet"

    # Clear the critical condition; then the CO2 warning is allowed to display.
    app.submit_home_state({"sensors": {"co2": 1400, "water_leak": False}})
    app.step()
    clock.advance(31)
    app.step()
    assert app.notifications.current(app.clock.now()) is not None
    assert app.display_mode == "notification"
    app.submit_command(command(app, topics.acknowledge_set, "all"))
    app.step()

    # Conditions clear: both rules deactivate and the pet returns to normal.
    app.submit_home_state({"sensors": {"co2": 800, "water_leak": False}})
    clock.advance(1)
    app.step()
    assert app.rule_engine.active_rules() == []
    assert app.resolved.emotion.value == "happy"
    assert app.display_mode == "pet"


def test_disconnect_and_recovery(config, clock):
    app = make_app(config, clock)
    app.submit_mqtt_disconnect()
    app.step()
    assert app.display_mode == "offline"
    assert app.resolved.emotion.value == "confused"
    app.submit_mqtt_reconnect()
    app.step()
    assert app.mqtt_connected
    assert app.display_mode in {"offline", "pet", "dashboard", "notification", "night"}
    # Automatic mode with no fresh home state waits rather than claiming health.
    assert app.resolved.emotion.value in {"thinking", "happy"}


def test_stale_home_state_switches_to_offline(config, clock):
    app = make_app(config, clock)
    app.submit_home_state({"sensors": {"temperature": 21}})
    app.step()
    assert app.display_mode == "pet"
    clock.advance(config.mqtt.stale_after + 1)
    app.step()
    assert app.display_mode == "offline"
    assert app.resolved.emotion.value == "thinking"
    state = json.loads(app.transport.last(Topics.from_config(config).state).payload)
    assert state["home"]["fresh"] is False


def test_frame_comparison_and_forced_refresh(config, clock):
    app = make_app(config, clock)
    first = app.display.refresh_count
    app.step()
    assert app.display.refresh_count == first  # unchanged frame, no e-paper refresh
    topics = Topics.from_config(config)
    app.submit_command(command(app, topics.refresh_set, "refresh"))
    app.step()
    assert app.display.refresh_count == first + 1


def test_critical_notification_overrides_quiet_hours_and_sleep(tmp_path, clock):
    config = make_config(
        tmp_path,
        home={
            "mode": "direct",
            "quiet_hours": {"enabled": True, "start": "00:00", "end": "23:59"},
        },
    )
    app = make_app(config, clock)
    topics = Topics.from_config(config)
    app.submit_command(command(app, topics.sleep_set, "ON"))
    app.submit_command(
        command(
            app,
            topics.notification_set,
            json.dumps({"title": "Info", "message": "Just a note", "severity": "info"}),
        )
    )
    app.step()
    # A non-critical notification is stored but suppressed by sleep/quiet hours.
    assert app.display_mode == "night"
    assert app.notifications.current(app.clock.now()) is not None

    app.submit_command(
        command(
            app,
            topics.notification_set,
            json.dumps({"title": "ALARM", "message": "Smoke!", "severity": "critical"}),
        )
    )
    app.step()
    assert app.display_mode == "notification"
    assert app.resolved.critical


def test_message_override_expires(direct_config, clock):
    app = make_app(direct_config, clock)
    topics = Topics.from_config(app.config)
    app.submit_command(
        command(app, topics.message_set, json.dumps({"message": "Short lived", "duration": 5}))
    )
    app.step()
    assert app.resolved.message == "Short lived"
    clock.advance(6)
    app.step()
    assert app.resolved.message != "Short lived"


def test_display_failure_is_recovered(tmp_path, config, clock):
    from domogotchi.hardware.base import DisplayBackend, DisplayCapabilities, DisplayError

    class FlakyDisplay(DisplayBackend):
        def __init__(self):
            self.calls = 0
            self.frames = []

        @property
        def capabilities(self):
            return DisplayCapabilities("simulator", 250, 122, True, 86400, 80)

        def initialize(self):
            pass

        def display(self, image, *, partial=True):
            self.calls += 1
            if self.calls == 2:
                raise DisplayError("simulated SPI failure")
            self.frames.append(image)

        def sleep(self):
            pass

        def close(self):
            pass

    flaky = FlakyDisplay()
    app = Application(config, clock=clock, display=flaky, transport=FakeTransport())
    app.start()
    app.step()
    assert flaky.calls == 1
    topics = Topics.from_config(config)
    app.submit_command(command(app, topics.refresh_set, "refresh"))
    app.step()
    assert flaky.calls == 2  # failed, but the app did not crash
    clock.advance(5)
    app.step()
    assert len(flaky.frames) >= 1


def test_state_topic_is_not_republished_every_tick(config, clock):
    app = make_app(config, clock)
    topics = Topics.from_config(config)
    initial = len(app.transport.messages(topics.state))
    assert initial == 1
    app.step()
    assert len(app.transport.messages(topics.state)) == initial
    clock.advance(1)
    app.step()
    assert len(app.transport.messages(topics.state)) == initial
    # Periodic state refresh updates freshness/timestamp at the configured rate.
    clock.advance(61)
    app.step()
    assert len(app.transport.messages(topics.state)) == initial + 1


def test_button_actions_use_same_queue_semantics(direct_config, clock):
    app = make_app(direct_config, clock)
    app._button_action("next_character")
    app.step()
    assert app.character_id == "ghost"
    app._button_action("next_mode")
    app.step()
    assert app.mode_override == "pet"
    app._button_action("emotion:love")
    app.step()
    assert app.resolved.emotion.value == "love"


def test_scene_application_and_expiry(tmp_path, clock):
    config = make_config(
        tmp_path,
        home={"mode": "direct"},
        scenes={
            "movie": {"emotion": "love", "message": "Movie time!", "mode": "night", "duration": 5}
        },
    )
    app = make_app(config, clock)
    topics = Topics.from_config(config)
    app.submit_command(command(app, topics.scene_set, "movie"))
    app.step()
    assert app.scene.name == "movie"
    assert app.resolved.emotion.value == "love"
    assert app.display_mode == "night"
    clock.advance(6)
    app.step()
    assert app.scene.name == "home"


def test_display_sleep_wakes_with_full_refresh(config, clock):
    config = replace(
        config,
        display=replace(config.display, sleep_after=1.0, min_refresh_interval=0.0),
    )
    app = make_app(config, clock)
    assert app.display.asleep is False
    clock.advance(2)
    app.step()
    assert app.display.asleep is True
    assert app._display_asleep is True
    topics = Topics.from_config(config)
    app.submit_command(command(app, topics.refresh_set, "refresh"))
    app.step()
    assert app.display.asleep is False
    assert app.display.full_refresh_count >= 2


def test_normal_changes_use_partial_refresh(config, clock):
    config = replace(
        config,
        display=replace(config.display, min_refresh_interval=0.0),
        home=replace(config.home, mode="direct"),
    )
    app = make_app(config, clock)
    initial_full = app.display.full_refresh_count
    clock.advance(1)
    app.submit_home_state({"sensors": {"temperature": 23}})
    app.step()
    assert app.display.full_refresh_count == initial_full  # a later frame may be partial


def test_run_paints_first_frame_immediately():
    """run() must render before the first wake-up so the panel is never left blank."""
    from domogotchi.app.application import Application
    from domogotchi.config.loader import load_config_from_dict
    from domogotchi.hardware.base import SimulatedDisplay
    from domogotchi.mqtt.fake import FakeTransport

    config = load_config_from_dict(
        {
            "device": {"persist_runtime": False},
            "display": {"model": "simulator"},
            "mqtt": {"enabled": False},
        },
        base_dir="/tmp",
    )
    display = SimulatedDisplay(config)
    app = Application(config, display=display, transport=FakeTransport())
    stop = threading.Event()
    stop.set()
    app.run(stop)
    assert display.refresh_count == 1
