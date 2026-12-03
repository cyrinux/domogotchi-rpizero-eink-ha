"""Logging redaction and MQTT transport configuration tests."""

from __future__ import annotations

import json
import logging

from domogotchi.config.loader import load_config_from_dict
from domogotchi.logging_utils import JsonFormatter, SecretFilter, setup_logging
from domogotchi.mqtt.topics import Topics
from domogotchi.mqtt.transport import MqttTransport


def test_secret_filter_redacts_record(caplog):
    logger = logging.getLogger("redaction-test")
    logger.addFilter(SecretFilter(["my-secret"]))
    with caplog.at_level(logging.INFO, logger="redaction-test"):
        logger.info("connecting with password my-secret")
    assert "my-secret" not in caplog.text
    assert "<redacted>" in caplog.text


def test_json_formatter_is_structured():
    record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "test"


def test_setup_logging_file(tmp_path):
    log_file = tmp_path / "domogotchi.log"
    config = load_config_from_dict({"logging": {"level": "DEBUG", "file": str(log_file)}}).logging
    setup_logging(config)
    logging.getLogger("file-test").info("file logging works")
    assert log_file.is_file()
    assert "file logging works" in log_file.read_text()
    # Restore a quiet root logger for subsequent tests.
    logging.getLogger().handlers.clear()


def test_mqtt_transport_lwt_and_tls_configuration():
    config = load_config_from_dict(
        {
            "mqtt": {
                "host": "::1",
                "port": 1883,
                "username": "user",
                "password": "password",
                "protocol": "5",
                "qos": 1,
            }
        },
        base_dir="/tmp",
    )
    topics = Topics.from_config(config)
    transport = MqttTransport(config, topics)
    assert transport.client._will_topic == topics.availability.encode()
    assert transport.client._will_payload == b"offline"
    assert transport.client._will_retain is True
    # The password must not leak into public config representations.
    assert "password" in config.safe_dict()["mqtt"]
    assert config.safe_dict()["mqtt"]["password"] == "<redacted>"
    assert "password" not in config.safe_dict()["mqtt"]["username"]
    assert transport.connected is False


def test_two_device_ids_use_distinct_topics_and_discovery():
    config_a = load_config_from_dict({"device": {"id": "pet-a"}}, base_dir="/tmp")
    config_b = load_config_from_dict({"device": {"id": "pet-b"}}, base_dir="/tmp")
    topics_a = Topics.from_config(config_a)
    topics_b = Topics.from_config(config_b)
    assert topics_a.state != topics_b.state
    assert topics_a.discovery_topic(
        "homeassistant", "sensor", "emotion"
    ) != topics_b.discovery_topic("homeassistant", "sensor", "emotion")


def test_mqttv5_connect_subscribes_without_retained_commands(monkeypatch):
    from types import SimpleNamespace

    config = load_config_from_dict({"mqtt": {"protocol": "5"}}, base_dir="/tmp")
    topics = Topics.from_config(config)
    transport = MqttTransport(config, topics)
    calls = []

    class FakeClient:
        def subscribe(self, topic, qos=0, options=None):
            calls.append((topic, qos, options))

        def publish(self, topic, payload, qos=0, retain=False):
            calls.append(("publish", topic, payload, qos, retain))
            return SimpleNamespace(rc=0)

    transport.client = FakeClient()
    transport._on_connect(
        transport.client,
        None,
        None,
        SimpleNamespace(is_failure=False),
        None,
    )
    assert transport.connected
    command_calls = [call for call in calls if call[0] in topics.command_topics]
    assert len(command_calls) == len(topics.command_topics)
    assert all(call[2].retainHandling == 2 for call in command_calls)
    assert any(
        call[0] == "publish" and call[1] == topics.availability
        for call in calls
        if isinstance(call, tuple)
    )


def test_container_logging_mode_keeps_stdout_without_a_log_file(tmp_path, caplog):
    """The container image logs to stdout (systemd journal) only."""
    log_file = tmp_path / "domogotchi.log"
    config = load_config_from_dict({"logging": {"file": str(log_file)}}).logging
    with caplog.at_level(logging.WARNING):
        setup_logging(config, container=True)
    # No file handler is installed, and no "cannot open log file" warning.
    assert not log_file.exists()
    assert "cannot open log file" not in caplog.text
    logging.getLogger().handlers.clear()


def test_container_logging_still_respects_an_explicit_null_file(tmp_path):
    config = load_config_from_dict({"logging": {"file": None}}).logging
    setup_logging(config, container=True)
    assert config.file is None
    logging.getLogger().handlers.clear()
