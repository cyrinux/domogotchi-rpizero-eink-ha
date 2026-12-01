"""Diagnostics tests for the `doctor` command."""

from __future__ import annotations

import socket
import threading
from pathlib import Path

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
