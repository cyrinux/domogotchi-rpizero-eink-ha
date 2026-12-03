"""Configuration validation tests."""

from __future__ import annotations

import pytest

from domogotchi.config.loader import load_config, load_config_from_dict
from domogotchi.config.model import ConfigError
from domogotchi.domain.emotion import Emotion


def test_defaults_are_documented():
    config = load_config_from_dict({}, base_dir="/tmp")
    assert config.device.id == "home"
    assert config.device.name == "Domogotchi"
    assert config.device.language == "en"
    assert config.device.character == "cat"
    assert config.display.model == "waveshare_2in13_v4"
    assert config.home.mode == "direct"
    assert config.home.rules == ()
    assert config.health.enabled
    assert config.mqtt.port == 1883
    assert config.mqtt.prefix == "domogotchi"


def test_full_valid_configuration(tmp_path):
    characters = tmp_path / "characters"
    characters.mkdir()
    config = load_config_from_dict(
        {
            "version": 1,
            "device": {
                "id": "living-room",
                "name": "Living Room Pet",
                "language": "fr",
                "timezone": "Europe/Paris",
                "character": "ghost",
                "default_mode": "dashboard",
                "persist_runtime": False,
            },
            "display": {
                "model": "v3",
                "orientation": 180,
                "min_refresh_interval": 30,
                "full_refresh_interval": 43200,
                "partial_refresh_limit": 50,
            },
            "mqtt": {
                "host": "mqtt.local",
                "port": 1884,
                "username": "pet",
                "password": "secret",
                "prefix": "home/pets",
                "discovery_prefix": "ha",
                "protocol": "5",
                "qos": 0,
                "retain_state": True,
                "tls": {"enabled": False},
            },
            "home": {
                "mode": "automatic",
                "default_emotion": "happy",
                "rules": [
                    {
                        "id": "co2",
                        "when": {
                            "all": [
                                {"sensor": "co2", "above": 1200},
                                {"sensor": "presence", "equals": "home"},
                            ]
                        },
                        "emotion": "sick",
                        "for": "2m",
                        "hysteresis": 300,
                        "notify": {
                            "title": "CO2",
                            "message": "Open a window",
                            "severity": "warning",
                        },
                    }
                ],
                "night": {"start": "23:00", "end": "06:30"},
                "quiet_hours": {"enabled": True, "start": "22:00", "end": "07:00"},
            },
            "emotions": {"messages": {"happy": ["A bespoke happy message"]}, "seed": 42},
            "health": {
                "enabled": True,
                "weights": {"air_quality": 2.0},
                "disabled": ["energy"],
                "min_categories": 3,
            },
            "notifications": {
                "default_duration": 120,
                "warning_duration": 300,
                "max_lifetime": 3600,
            },
            "buttons": [
                {"pin": 5, "action": "refresh"},
                {"pin": 6, "action": "emotion:love"},
            ],
            "battery": {
                "provider": "sysfs",
                "sysfs": {"capacity_file": "/sys/class/power_supply/battery/capacity"},
            },
            "simulator": {"host": "0.0.0.0", "port": 9000},
            "logging": {"level": "DEBUG", "format": "json"},
            "characters": {"custom_dirs": [str(characters)]},
            "scenes": {"welcome": {"emotion": "excited", "mode": "pet", "duration": 60}},
        },
        base_dir=tmp_path,
    )
    assert config.device.id == "living-room"
    assert config.device.language == "fr"
    assert config.display.model == "waveshare_2in13_v3"
    assert config.display.orientation == 180
    assert config.mqtt.password == "secret"
    assert config.mqtt.protocol == "5"
    assert config.home.mode == "automatic"
    assert config.home.rules[0].for_seconds == 120
    assert config.home.night.start == "23:00"
    assert config.emotions.messages["happy"] == ("A bespoke happy message",)
    assert config.health.weights["air_quality"] == 2.0
    assert config.health.disabled == ("energy",)
    assert [button.action for button in config.buttons] == ["refresh", "emotion:love"]
    assert config.scenes["welcome"].emotion is Emotion.EXCITED
    assert config.scenes["welcome"].duration == 60
    assert "secret" not in str(config.safe_dict())


def test_unknown_keys_are_rejected_with_paths():
    with pytest.raises(ConfigError, match="unknown top-level"):
        load_config_from_dict({"mystery": True})
    with pytest.raises(ConfigError, match="unknown option"):
        load_config_from_dict({"device": {"identifer": "pet"}})
    with pytest.raises(ConfigError, match="unknown option"):
        load_config_from_dict({"mqtt": {"tls": {"cafile": "x"}}})
    with pytest.raises(ConfigError, match="unknown option"):
        load_config_from_dict(
            {
                "home": {
                    "rules": [
                        {
                            "id": "x",
                            "when": {"sensor": "a", "equals": 1},
                            "emotion": "happy",
                            "typo": 1,
                        }
                    ]
                }
            }
        )


def test_device_validation():
    with pytest.raises(ConfigError, match="device"):
        load_config_from_dict({"device": {"id": "Not Valid!"}})
    with pytest.raises(ConfigError, match="language"):
        load_config_from_dict({"device": {"language": "de"}})
    with pytest.raises(ConfigError, match="character"):
        load_config_from_dict({"device": {"character": "dragon"}})
    with pytest.raises(ConfigError, match="timezone"):
        load_config_from_dict({"device": {"timezone": "Mars/Olympus"}})
    with pytest.raises(ConfigError, match="default_mode"):
        load_config_from_dict({"device": {"default_mode": "cinema"}})


def test_display_validation():
    with pytest.raises(ConfigError, match="display"):
        load_config_from_dict({"display": {"model": "unknown"}})
    with pytest.raises(ConfigError, match="orientation"):
        load_config_from_dict({"display": {"orientation": 45}})
    with pytest.raises(ConfigError, match="only supported with the 'simulator'"):
        load_config_from_dict({"display": {"width": 200}})
    with pytest.raises(ConfigError, match="between 32 and 1024"):
        load_config_from_dict({"display": {"model": "simulator", "width": 5, "height": 122}})
    config = load_config_from_dict(
        {"display": {"model": "sim", "orientation": 90, "width": 320, "height": 200}}
    )
    assert config.display.model == "simulator"
    assert config.display.effective_width == 320


def test_home_rules_validation():
    with pytest.raises(ConfigError, match="unknown emotion"):
        load_config_from_dict(
            {
                "home": {
                    "rules": [
                        {"id": "x", "when": {"sensor": "a", "equals": 1}, "emotion": "elated"}
                    ]
                }
            }
        )
    with pytest.raises(ConfigError, match="duplicate rule id"):
        load_config_from_dict(
            {
                "home": {
                    "rules": [
                        {"id": "x", "when": {"sensor": "a", "equals": 1}, "emotion": "happy"},
                        {"id": "x", "when": {"sensor": "b", "equals": 1}, "emotion": "sad"},
                    ]
                }
            }
        )
    with pytest.raises(ConfigError, match="at least one action"):
        load_config_from_dict(
            {"home": {"rules": [{"id": "x", "when": {"sensor": "a", "equals": 1}}]}}
        )
    with pytest.raises(ConfigError, match="home"):
        load_config_from_dict({"home": {"mode": "magic"}})


def test_health_and_notification_validation():
    with pytest.raises(ConfigError, match="unknown category"):
        load_config_from_dict({"health": {"weights": {"mood": 1}}})
    with pytest.raises(ConfigError, match="unknown threshold"):
        load_config_from_dict({"health": {"thresholds": {"thermal": {"hot": 30}}}})
    with pytest.raises(ConfigError, match="must not exceed"):
        load_config_from_dict({"notifications": {"max_lifetime": 60, "default_duration": 120}})


def test_buttons_and_battery_validation():
    with pytest.raises(ConfigError, match="pin 5 is already configured"):
        load_config_from_dict({"buttons": [{"pin": 5}, {"pin": 5}]})
    with pytest.raises(ConfigError, match="unsupported action"):
        load_config_from_dict({"buttons": [{"pin": 5, "action": "party"}]})
    with pytest.raises(ConfigError, match="provider 'sysfs'"):
        load_config_from_dict({"battery": {"provider": "sysfs"}})
    with pytest.raises(ConfigError, match="max_voltage"):
        load_config_from_dict(
            {"battery": {"provider": "ina219", "ina219": {"max_voltage": 3.0, "min_voltage": 4.0}}}
        )


def test_password_file_and_environment(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("hunter2\n", encoding="utf-8")
    secret.chmod(0o600)
    config = load_config_from_dict({"mqtt": {"password_file": str(secret)}}, base_dir=tmp_path)
    assert config.mqtt.password == "hunter2"
    assert "hunter2" not in str(config.safe_dict())

    with pytest.raises(ConfigError, match="not both"):
        load_config_from_dict(
            {"mqtt": {"password": "a", "password_file": str(secret)}}, base_dir=tmp_path
        )

    env = {
        "DOMOGOTCHI_MQTT_HOST": "broker",
        "DOMOGOTCHI_MQTT_PORT": "1885",
        "DOMOGOTCHI_MQTT_USERNAME": "user",
        "DOMOGOTCHI_MQTT_PASSWORD": "env-secret",
        "DOMOGOTCHI_DEVICE_ID": "env-device",
        "DOMOGOTCHI_LANGUAGE": "fr",
        "DOMOGOTCHI_LOG_LEVEL": "ERROR",
    }
    config = load_config_from_dict({}, base_dir=tmp_path)
    from domogotchi.config.loader import _apply_environment

    config = _apply_environment(config, env, tmp_path)
    assert config.mqtt.host == "broker"
    assert config.mqtt.port == 1885
    assert config.mqtt.password == "env-secret"
    assert config.device.id == "env-device"
    assert config.device.language == "fr"
    assert config.logging.level == "ERROR"


def test_config_file_path_errors(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.yaml")
    path = tmp_path / "config.yaml"
    path.write_text("device:\n  id: test\n", encoding="utf-8")
    config = load_config(path)
    assert config.device.id == "test"
    assert config.source_path == path.resolve()


def test_environment_language_and_button_character_validation(tmp_path):
    from domogotchi.config.loader import load_config

    path = tmp_path / "config.yaml"
    path.write_text("buttons:\n  - pin: 5\n    action: character:missing\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown character"):
        load_config(path)
    from domogotchi.config.loader import _apply_environment

    config = load_config_from_dict({}, base_dir=tmp_path)
    with pytest.raises(ConfigError, match="DOMOGOTCHI_LANGUAGE"):
        _apply_environment(config, {"DOMOGOTCHI_LANGUAGE": "de"}, tmp_path)


def test_spi_max_speed_defaults_follow_the_panel_revision(tmp_path):
    v2 = load_config_from_dict({"display": {"model": "v2"}}, base_dir=tmp_path)
    v3 = load_config_from_dict({"display": {"model": "v3"}}, base_dir=tmp_path)
    sim = load_config_from_dict({"display": {"model": "simulator"}}, base_dir=tmp_path)
    # The V2 panel worked at 2 MHz under pwnagotchi; do not regress that.
    assert v2.display.spi_max_speed_hz == 2_000_000
    assert v3.display.spi_max_speed_hz == 4_000_000
    assert sim.display.spi_max_speed_hz == 4_000_000


def test_spi_max_speed_is_configurable(tmp_path):
    config = load_config_from_dict(
        {"display": {"model": "v2", "spi_max_speed_hz": 1000000}}, base_dir=tmp_path
    )
    assert config.display.spi_max_speed_hz == 1_000_000


@pytest.mark.parametrize("value", [0, -1, "fast", True])
def test_spi_max_speed_rejects_bad_values(tmp_path, value):
    with pytest.raises(ConfigError, match="spi_max_speed_hz"):
        load_config_from_dict(
            {"display": {"model": "v2", "spi_max_speed_hz": value}}, base_dir=tmp_path
        )


def test_safe_dict_includes_spi_speed(tmp_path):
    config = load_config_from_dict({"display": {"model": "v2"}}, base_dir=tmp_path)
    assert config.safe_dict()["display"]["spi_max_speed_hz"] == 2_000_000
