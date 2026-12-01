"""Simulator HTTP preview tests (the same renderer, no hardware)."""

from __future__ import annotations

import io
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from domogotchi.app.application import Application
from domogotchi.domain.emotion import ALL_EMOTIONS
from domogotchi.hardware.base import SimulatedDisplay
from domogotchi.mqtt.fake import FakeTransport
from domogotchi.simulator.web import make_server


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def simulator(config, clock, tmp_path):
    config = replace(
        config,
        device=replace(config.device, persist_runtime=False),
        simulator=replace(config.simulator, frames_dir=str(tmp_path / "frames")),
    )
    display = SimulatedDisplay(config)
    app = Application(config, clock=clock, display=display, transport=FakeTransport())
    stop = threading.Event()
    thread = threading.Thread(target=app.run, args=(stop,), daemon=True)
    thread.start()
    assert wait_until(lambda: display.current_frame() is not None)
    server = make_server(app, "127.0.0.1", 0)
    server_thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    server_thread.start()
    host, port = server.server_address[:2]
    yield app, f"http://{host}:{port}", server, display
    stop.set()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5.0)


def get_json(url):
    with urllib.request.urlopen(url, timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))


def post_json(url, payload):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))


def test_simulator_serves_preview_and_state(simulator):
    _app, base, _server, _display = simulator
    with urllib.request.urlopen(base + "/", timeout=3) as response:
        html = response.read().decode("utf-8")
    assert "DOMOGOTCHI" in html
    with urllib.request.urlopen(base + "/frame.png", timeout=3) as response:
        data = response.read()
    image = Image.open(io.BytesIO(data))
    assert image.size == (250, 122)
    state = get_json(base + "/api/state")
    assert state["device"]["name"] == "Domogotchi"
    assert set(state["emotions"]) == {emotion.value for emotion in ALL_EMOTIONS}
    assert "pet" in state["modes"]


def test_simulator_commands_and_notification(simulator):
    app, base, _server, _display = simulator
    result = post_json(
        base + "/api/command",
        {"action": "emotion", "payload": {"emotion": "love", "message": "Pixel hearts"}},
    )
    assert result["ok"]
    assert wait_until(lambda: app.snapshot()["emotion"] == "love")

    post_json(
        base + "/api/command",
        {
            "action": "notification",
            "payload": {"title": "Hello", "message": "A notice", "severity": "warning"},
        },
    )
    assert wait_until(lambda: app.snapshot()["notification"] is not None)
    assert app.snapshot()["effective_display_mode"] == "notification"

    post_json(base + "/api/command", {"action": "acknowledge", "payload": "all"})
    assert wait_until(lambda: app.snapshot()["notification"]["acknowledged"])


def test_simulator_home_state_mqtt_and_resolution(simulator, tmp_path):
    app, base, _server, display = simulator
    post_json(
        base + "/api/home",
        {"sensors": {"temperature": 24, "humidity": 48, "co2": 700}, "presence": "home"},
    )
    assert wait_until(lambda: app.snapshot()["home"]["sensors"].get("temperature") is not None)

    post_json(base + "/api/mqtt", {"connected": False})
    assert wait_until(lambda: app.snapshot()["mqtt"]["connected"] is False)
    assert wait_until(lambda: app.snapshot()["effective_display_mode"] == "offline")
    post_json(base + "/api/mqtt", {"connected": True})
    assert wait_until(lambda: app.snapshot()["mqtt"]["connected"] is True)

    post_json(base + "/api/resolution", {"width": 212, "height": 104})
    assert wait_until(lambda: app.snapshot()["display"]["width"] == 212)
    assert wait_until(
        lambda: display.current_frame() is not None and display.current_frame().size == (212, 104)
    )

    saved = post_json(base + "/api/save", {})
    assert Path(saved["path"]).is_file()
    assert saved["path"].endswith(".png")


def test_simulator_battery_and_bad_requests(simulator):
    app, base, _server, _display = simulator
    post_json(base + "/api/battery", {"percent": 42, "charging": True})
    assert wait_until(lambda: app.snapshot()["telemetry"]["battery_percent"] == 42)
    with pytest.raises(urllib.error.HTTPError) as error:
        post_json(base + "/api/command", {"action": "mode", "payload": "cinema"})
    assert error.value.code == 400
