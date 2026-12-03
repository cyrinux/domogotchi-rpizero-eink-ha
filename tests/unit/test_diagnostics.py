"""Diagnostics tests for the `doctor` command."""

from __future__ import annotations

import socket
import sys
import threading
import types
from pathlib import Path

from domogotchi import diagnostics
from domogotchi.config.loader import load_config_from_dict
from domogotchi.diagnostics import run_diagnostics


def simulator_config(tmp_path):
    return load_config_from_dict(
        {
            "device": {
                "persist_runtime": True,
                "state_file": str(tmp_path / "runtime.json"),
            },
            "display": {"model": "simulator"},
            "mqtt": {"enabled": False},
            "characters": {"custom_dirs": []},
        },
        base_dir=tmp_path,
    )


def test_simulator_diagnostics_are_clean(tmp_path):
    checks = run_diagnostics(simulator_config(tmp_path), check_mqtt=True)
    assert checks
    assert not any(check.failed for check in checks), [
        (check.name, check.detail) for check in checks if check.failed
    ]
    by_name = {check.name: check for check in checks}
    assert by_name["Display model"].ok
    assert by_name["Display backend"].ok
    assert by_name["Runtime state"].ok
    assert by_name["Language"].ok
    assert by_name["Character packs"].ok
    assert by_name["MQTT"].detail == "disabled by configuration"


def test_mqtt_reachability_check(tmp_path):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    thread = threading.Thread(target=server.accept, daemon=True)
    thread.start()
    config = load_config_from_dict(
        {
            "device": {"persist_runtime": False},
            "display": {"model": "simulator"},
            "mqtt": {"enabled": True, "host": "127.0.0.1", "port": port},
        },
        base_dir=tmp_path,
    )
    checks = run_diagnostics(config, check_mqtt=True)
    mqtt_check = next(check for check in checks if check.name == "MQTT")
    assert mqtt_check.ok
    server.close()


def test_unreachable_mqtt_is_a_failure(tmp_path):
    # Bind then close to obtain a free port without a listener.
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    config = load_config_from_dict(
        {
            "device": {"persist_runtime": False},
            "display": {"model": "simulator"},
            "mqtt": {"enabled": True, "host": "127.0.0.1", "port": port},
        },
        base_dir=tmp_path,
    )
    checks = run_diagnostics(config, check_mqtt=True)
    mqtt_check = next(check for check in checks if check.name == "MQTT")
    assert mqtt_check.failed
    assert "cannot connect" in mqtt_check.detail


def test_state_path_is_created(tmp_path):
    config = simulator_config(tmp_path)
    checks = run_diagnostics(config, check_mqtt=False)
    state = next(check for check in checks if check.name == "Runtime state")
    assert state.ok
    assert Path(config.state_file).parent.is_dir()


def waveshare_config(tmp_path, model="v2"):
    return load_config_from_dict(
        {
            "device": {"persist_runtime": False},
            "display": {"model": model},
            "mqtt": {"enabled": False},
        },
        base_dir=tmp_path,
    )


def test_waveshare_diagnostics_report_gpiochip_and_pin_factory(tmp_path):
    checks = run_diagnostics(waveshare_config(tmp_path), check_mqtt=False)
    by_name = {check.name: check for check in checks}
    assert "GPIO chip" in by_name
    assert "Pin factory" in by_name
    assert "lgpio working directory" in by_name
    # On a desktop / CI runner without a panel these are informational: a
    # WARN must never be reported as FAIL, since the app runs headless.
    assert by_name["GPIO chip"].status in {"OK", "WARN"}
    # LG_WD is usually unset outside systemd/containers; the check then reports
    # the default RuntimeDirectory, which an unprivileged CI user cannot own.
    assert by_name["lgpio working directory"].status in {"OK", "WARN"}


def test_diagnostics_reports_the_configured_spi_speed(tmp_path):
    checks = run_diagnostics(waveshare_config(tmp_path), check_mqtt=False)
    by_name = {check.name: check for check in checks}
    assert "2000000" in by_name["SPI device"].detail


def test_lgpio_working_directory_check_uses_lg_wd(tmp_path, monkeypatch):
    monkeypatch.setenv("LG_WD", str(tmp_path))
    checks = run_diagnostics(waveshare_config(tmp_path), check_mqtt=False)
    check = next(item for item in checks if item.name == "lgpio working directory")
    assert check.ok
    assert str(tmp_path) in check.detail


def test_lgpio_working_directory_warns_when_unwritable(tmp_path, monkeypatch):
    missing = tmp_path / "missing" / "lgwd"
    monkeypatch.setenv("LG_WD", str(missing))

    def refuse(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(diagnostics.Path, "mkdir", refuse)
    checks = run_diagnostics(waveshare_config(tmp_path), check_mqtt=False)
    check = next(item for item in checks if item.name == "lgpio working directory")
    assert check.status == "WARN"
    assert str(missing) in check.detail


def test_gpio_check_skips_when_no_gpio_device(monkeypatch):
    monkeypatch.setattr(diagnostics.Path, "exists", lambda self: False)
    check = diagnostics._check_gpiochip()
    assert check.status == "WARN"
    assert "gpiochip" in check.detail


def test_pin_factory_check_reports_override(monkeypatch):
    monkeypatch.setenv("GPIOZERO_PIN_FACTORY", "lgpio")
    fake = types.ModuleType("gpiozero")
    monkeypatch.setitem(sys.modules, "gpiozero", fake)
    check = diagnostics._check_pin_factory()
    assert "GPIOZERO_PIN_FACTORY=lgpio" in check.detail
    assert check.ok
