"""Smoke tests for the SD-card image builder helpers (no image build/download)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from domogotchi.config.loader import load_config

ROOT = Path(__file__).resolve().parents[2]


def test_build_image_help():
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "build-image.sh"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "dd-able" in result.stdout
    assert "--wifi-ssid" in result.stdout
    assert "--mqtt-host" in result.stdout


def test_scripts_have_valid_bash_syntax():
    for script in ("install.sh", "uninstall.sh", "build-image.sh", "image-firstboot.sh"):
        result = subprocess.run(
            ["bash", "-n", str(ROOT / "scripts" / script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr


def test_provision_config_helper(tmp_path):
    env = dict(os.environ)
    env.update(
        {
            "PROV_OUTPUT": str(tmp_path / "provision.yaml"),
            "PROV_DEVICE_ID": "test-pet",
            "PROV_DEVICE_NAME": "Test Pet",
            "PROV_LANGUAGE": "fr",
            "PROV_CHARACTER": "ghost",
            "PROV_DEFAULT_MODE": "dashboard",
            "PROV_TIMEZONE": "Europe/Paris",
            "PROV_DISPLAY_MODEL": "waveshare_2in13_v3",
            "PROV_ORIENTATION": "180",
            "PROV_MQTT_HOST": "broker.local",
            "PROV_MQTT_PORT": "1884",
            "PROV_MQTT_USERNAME": "pet",
            "PROV_HOME_MODE": "automatic",
        }
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_provision_config.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    config = load_config(tmp_path / "provision.yaml")
    assert config.device.id == "test-pet"
    assert config.device.name == "Test Pet"
    assert config.device.language == "fr"
    assert config.device.character == "ghost"
    assert config.device.default_mode == "dashboard"
    assert config.display.model == "waveshare_2in13_v3"
    assert config.mqtt.host == "broker.local"
    assert config.mqtt.port == 1884
    assert config.home.mode == "automatic"
