"""Battery providers and optional GPIO button tests."""

from __future__ import annotations

import sys
import types

from domogotchi.config.loader import load_config_from_dict
from domogotchi.hardware.battery import (
    MockBattery,
    SysfsBattery,
    _voltage_to_percent,
    battery_to_dict,
    parse_battery_payload,
)
from domogotchi.hardware.buttons import ButtonManager


def test_mock_battery_and_payload():
    battery = MockBattery()
    status = battery.read()
    assert status.percent == 87
    assert status.source == "mock"
    battery.set(42, True)
    assert battery.read().percent == 42
    assert battery.read().charging is True
    parsed = parse_battery_payload({"percent": 30, "charging": False, "voltage": 3.8})
    assert parsed.percent == 30
    assert parsed.charging is False
    assert battery_to_dict(parsed)["voltage"] == 3.8
    assert _voltage_to_percent(3.6, 3.0, 4.2) == 50


def test_sysfs_battery(tmp_path):
    capacity = tmp_path / "capacity"
    capacity.write_text("55\n", encoding="utf-8")
    status_file = tmp_path / "status"
    status_file.write_text("Charging\n", encoding="utf-8")
    voltage = tmp_path / "voltage"
    voltage.write_text("3900000\n", encoding="utf-8")
    config = load_config_from_dict(
        {
            "battery": {
                "provider": "sysfs",
                "sysfs": {
                    "capacity_file": str(capacity),
                    "status_file": str(status_file),
                    "voltage_file": str(voltage),
                },
            }
        },
        base_dir="/tmp",
    )
    status = SysfsBattery(config.battery).read()
    assert status.percent == 55
    assert status.charging is True
    assert status.voltage == 3.9
    assert status.source == "sysfs"


def test_buttons_poll_press_and_long_press(monkeypatch):
    levels = {5: 1, 6: 1}
    calls = []

    class FakeGPIO:
        BCM = 11
        IN = 1
        PUD_UP = 22

        @staticmethod
        def setwarnings(value):
            pass

        @staticmethod
        def setmode(value):
            pass

        @staticmethod
        def setup(pin, mode, pull_up_down=None):
            pass

        @staticmethod
        def input(pin):
            return levels[pin]

        @staticmethod
        def cleanup(pins):
            calls.append(("cleanup", tuple(pins)))

    fake = types.ModuleType("RPi.GPIO")
    for name in ("BCM", "IN", "PUD_UP", "setwarnings", "setmode", "setup", "input", "cleanup"):
        setattr(fake, name, getattr(FakeGPIO, name))
    package = types.ModuleType("RPi")
    package.__path__ = []
    package.GPIO = fake
    monkeypatch.setitem(sys.modules, "RPi", package)
    monkeypatch.setitem(sys.modules, "RPi.GPIO", fake)

    actions = []
    config = load_config_from_dict(
        {
            "buttons": [
                {"pin": 5, "action": "refresh", "edge": "falling"},
                {"pin": 6, "action": "acknowledge", "long_press_ms": 500},
            ]
        },
        base_dir="/tmp",
    )
    manager = ButtonManager(config.buttons, actions.append)
    manager.start()
    assert manager.available
    assert manager.poll(now=0.0) == []
    levels[5] = 0
    assert manager.poll(now=1.0) == ["refresh"]
    assert manager.poll(now=1.1) == []  # held, no repeat
    levels[5] = 1
    assert manager.poll(now=1.2) == []
    assert manager.poll(now=2.0) == []

    levels[6] = 0
    manager.poll(now=3.0)
    assert manager.poll(now=3.6) == ["acknowledge"]
    assert manager.poll(now=3.7) == []
    levels[6] = 1
    manager.poll(now=4.0)
    manager.close()
