"""MQTT integration tests against a real Mosquitto broker.

These tests are skipped when the ``mosquitto`` binary is not installed.  CI
installs it explicitly; they are also runnable on a desktop with Mosquitto.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import socket
import subprocess
import time
import uuid
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest

from domogotchi.app.application import Application
from domogotchi.config.loader import load_config_from_dict
from domogotchi.hardware.base import SimulatedDisplay
from domogotchi.mqtt.topics import Topics

pytestmark = pytest.mark.integration

MOSQUITTO = shutil.which("mosquitto")


@pytest.fixture(scope="module")
def broker(tmp_path_factory):
    if MOSQUITTO is None:
        pytest.skip("mosquitto binary is not installed")
    directory = tmp_path_factory.mktemp("mosquitto")
    port = _free_port()
    config = directory / "mosquitto.conf"
    config.write_text(
        "\n".join(
            [
                f"listener {port} 127.0.0.1",
                "allow_anonymous true",
                "persistence false",
                # stdout: no writable log path is allowed under AppArmor
                "log_dest stdout",
            ]
        ),
        encoding="utf-8",
    )
    staged = [stage_broker_file(config)]
    process = start_broker(staged[0], port, staged=staged)
    yield port
    stop_broker(process)
    cleanup_broker_files(staged)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _listener_pids(port: int) -> set[int]:
    """PIDs holding a TCP listening socket on ``port`` (empty when unavailable)."""
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            continue
        inodes = set()
        for line in lines:
            fields = line.split()
            if len(fields) < 10 or fields[3] != "0A":  # 0A = LISTEN
                continue
            local = fields[1]
            if int(local.rsplit(":", 1)[1], 16) == port:
                inodes.add(fields[9])
        if not inodes:
            continue
        for fd_dir in Path("/proc").glob("[0-9]*/fd"):
            try:
                for fd in fd_dir.iterdir():
                    try:
                        target = str(fd.readlink())
                    except OSError:
                        continue
                    if target.startswith("socket:[") and target[8:-1] in inodes:
                        return {int(fd_dir.parent.name)}
            except OSError:
                continue
    return set()


def _owns_listener(port: int, process) -> bool:
    """True when ``process`` (or its pid) is the one listening on ``port``.

    Checking the port alone accepts any listener, including a stale broker left
    by an earlier test: a second broker then "starts" while it actually exited
    with "Address already in use". When /proc is unreadable the pid cannot be
    verified and the port check is used alone.
    """
    pids = _listener_pids(port)
    if not pids:
        return True
    return process.pid in pids or process.pid in _parent_pids(pids)


def _parent_pids(pids: set[int]) -> set[int]:
    parents = set()
    for pid in pids:
        try:
            text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            parents.add(int(text.rsplit(")", 1)[1].split()[1]))
        except (OSError, IndexError, ValueError):
            continue
    return parents


def _wait_port(port: int, timeout: float, process=None) -> None:
    """Wait until this broker listens on ``port``, or explain why nothing does.

    A mosquitto that exits before listening (bad config, unwritable log path,
    missing user, port already taken) must not look like a timeout: the test
    reports the broker's own stderr and exit status instead. A port held by
    another process is not "our" broker either.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            output = ""
            if process.stderr is not None:
                try:
                    output = process.stderr.read().decode("utf-8", "replace").strip()
                except (OSError, ValueError):
                    output = ""
            raise AssertionError(
                f"mosquitto exited with status {process.returncode} before listening on "
                f"port {port}: {output or '<no stderr>'}"
            )
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                if process is None or _owns_listener(port, process):
                    return
        except OSError:
            pass
        time.sleep(0.05)
    output = ""
    if process is not None and process.stderr is not None:
        process.terminate()
        try:
            _, rest = process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            rest = b""
        output = (rest or b"").decode("utf-8", "replace").strip()
    raise AssertionError(
        f"mosquitto did not listen on port {port} within {timeout:g}s "
        f"(another process may hold it): {output or '<no stderr>'}"
    )


# Ubuntu 24.04+ ships an AppArmor profile that confines /usr/sbin/mosquitto and
# only lets it read config files from /etc/mosquitto/* and
# /etc/mosquitto/conf.d/**. A config anywhere else (pytest's tmp dir, /tmp,
# $HOME) is denied with "Unable to open config file", whatever its permissions
# (proven on the GitHub runner with strace). Test brokers therefore stage
# their files in conf.d when the profile is active.
APPARMOR_CONF_DIR = Path("/etc/mosquitto/conf.d")
_APPA_MOR_CONF_SKIP = pytest.mark.skipif(
    not Path("/etc/apparmor.d/mosquitto").is_file(),
    reason="no AppArmor profile confines mosquitto; tmp dirs are fine",
)


def _apparmor_confined() -> bool:
    return Path("/etc/apparmor.d/mosquitto").is_file()


def _sudo(args: list[str]) -> None:
    subprocess.run(["sudo", *args], check=True, stdin=subprocess.DEVNULL)


def stage_broker_file(path: Path) -> Path:
    """Return a path the broker is allowed to read.

    Without an AppArmor profile the file stays where it is. With one, it is
    copied (via sudo) to a unique name under /etc/mosquitto/conf.d and the
    staged copy is returned; the caller removes it when done.
    """
    if not _apparmor_confined():
        return path
    staged = APPARMOR_CONF_DIR / f"domogotchi-test-{uuid.uuid4().hex[:12]}{path.suffix}"
    _sudo(["cp", str(path), str(staged)])
    _sudo(["chmod", "644", str(staged)])
    return staged


def stop_broker(process) -> None:
    """Terminate the broker and remove any files staged for it."""
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    # Drain stderr so the pipe never fills.
    with contextlib.suppress(OSError, ValueError):
        if process.stderr is not None:
            process.stderr.read()
    cleanup_broker_files(getattr(process, "_domogotchi_staged", []))


def cleanup_broker_files(staged: list[Path]) -> None:
    for path in staged:
        if _apparmor_confined() and APPARMOR_CONF_DIR in path.parents:
            subprocess.run(["sudo", "rm", "-f", str(path)], check=False, stdin=subprocess.DEVNULL)


def start_broker(config_file, port: int, timeout: float = 5.0, staged=()):
    """Start mosquitto with the given config and wait for its listener.

    ``staged`` lists paths already copied by :func:`stage_broker_file` (for
    example a password file referenced from the config) so they can be removed
    by :func:`cleanup_broker_files`.
    """
    process = subprocess.Popen(
        [MOSQUITTO, "-c", str(config_file)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
    )
    _wait_port(port, timeout, process=process)
    return process


@contextlib.contextmanager
def broker_for(config_file: Path, port: int, *, extra_files=()):
    """Start a broker whose files are readable under AppArmor; clean up after."""
    staged = [stage_broker_file(path) for path in (config_file, *extra_files)]
    process = start_broker(staged[0], port, staged=staged)
    try:
        yield process
    finally:
        stop_broker(process)
        cleanup_broker_files(staged)


def _wait_until(predicate, timeout=8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


class Collector:
    def __init__(self, port: int):
        self.messages: list[tuple[str, str, bool]] = []
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"test-{time.time_ns()}"
        )
        self.client.on_message = self._on_message
        self.client.connect("127.0.0.1", port, keepalive=10)
        self.client.loop_start()

    def _on_message(self, client, userdata, message):
        self.messages.append(
            (message.topic, message.payload.decode("utf-8", "replace"), bool(message.retain))
        )

    def subscribe(self, topic: str) -> None:
        self.client.subscribe(topic, qos=1)

    def matching(self, topic: str) -> list[tuple[str, str, bool]]:
        return [item for item in self.messages if item[0] == topic]

    def stop(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


def _config(
    port: int,
    tmp_path,
    *,
    rules=(),
    mode="automatic",
    mqtt_password=None,
    device_id="integration-pet",
):
    data = {
        "device": {
            "id": device_id,
            "persist_runtime": False,
            "state_file": str(tmp_path / "runtime.json"),
        },
        "display": {"model": "simulator"},
        "home": {"mode": mode, "rules": list(rules)},
        "battery": {"provider": "mock"},
        "logging": {"level": "WARNING"},
        "mqtt": {
            "host": "127.0.0.1",
            "port": port,
            "prefix": "domogotchi",
            "qos": 1,
            "command_max_age": 300,
            "reconnect_min": 1,
            "reconnect_max": 2,
        },
        "notifications": {
            "max_lifetime": 3600,
            "default_duration": 120,
            "warning_duration": 120,
            "critical_duration": 180,
        },
    }
    return load_config_from_dict(data, base_dir=tmp_path)


def _pump_until(app, predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.step()
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _make_app(config, clock):
    app = Application(config, clock=clock, display=SimulatedDisplay(config))
    app.start()
    assert _pump_until(app, lambda: app.mqtt_connected, 8.0), "app did not connect to broker"
    app.step()
    return app


def test_retained_stale_command_is_ignored(broker, tmp_path, clock):
    config = _config(broker, tmp_path, mode="direct", device_id="stale-pet")
    topics = Topics.from_config(config)
    publisher = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"publisher-{time.time_ns()}"
    )
    publisher.connect("127.0.0.1", broker)
    publisher.loop_start()
    stale = json.dumps(
        {"emotion": "love", "timestamp": (clock.now() - timedelta(hours=2)).isoformat()}
    )
    publisher.publish(topics.emotion_set, stale, qos=1, retain=True).wait_for_publish(2)
    time.sleep(0.2)
    app = _make_app(config, clock)
    assert app.manual_request is None
    assert _wait_until(lambda: app.resolved is not None)
    assert app.resolved.emotion.value == "happy"
    app.stop()
    publisher.loop_stop()
    publisher.disconnect()


def test_command_state_and_availability(broker, tmp_path, clock):
    config = _config(broker, tmp_path, mode="direct", device_id="command-pet")
    topics = Topics.from_config(config)
    collector = Collector(broker)
    collector.subscribe(topics.state)
    collector.subscribe(topics.availability)
    collector.subscribe(f"{config.mqtt.discovery_prefix}/#")
    app = _make_app(config, clock)
    assert _wait_until(lambda: collector.matching(topics.state), 8.0)
    assert _wait_until(lambda: collector.matching(topics.availability), 8.0)
    availability = collector.matching(topics.availability)[-1]
    assert availability[1] == "online"
    # Live availability messages are delivered with retain=false; a late
    # subscriber receives the retained copy and can verify retention.
    late = Collector(broker)
    late.subscribe(topics.availability)
    assert _wait_until(lambda: late.matching(topics.availability), 8.0)
    assert late.matching(topics.availability)[-1][2] is True

    publisher = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"publisher-{time.time_ns()}"
    )
    publisher.connect("127.0.0.1", broker)
    publisher.loop_start()
    command = {"emotion": "proud", "message": "Dishes done", "timestamp": clock.now().isoformat()}
    publisher.publish(topics.emotion_set, json.dumps(command), qos=1).wait_for_publish(2)
    assert _pump_until(app, lambda: app.resolved and app.resolved.emotion.value == "proud", 8.0)
    app.step()
    assert _wait_until(
        lambda: any(
            json.loads(payload).get("emotion") == "proud"
            for _, payload, _ in collector.matching(topics.state)
        ),
        8.0,
    )
    app.stop()
    assert _wait_until(
        lambda: any(
            payload == "offline" for _, payload, _ in collector.matching(topics.availability)
        ),
        8.0,
    )
    publisher.loop_stop()
    publisher.disconnect()
    collector.stop()
    late.stop()


def test_home_state_rules_and_ha_birth_rediscovery(broker, tmp_path, clock):
    rules = [
        {
            "id": "co2_high",
            "when": {"sensor": "co2", "above": 1200},
            "emotion": "sick",
            "for": 30,
            "hysteresis": 300,
            "notify": {"title": "CO2", "message": "Open a window", "severity": "warning"},
        }
    ]
    config = _config(broker, tmp_path, rules=rules, device_id="rule-pet")
    topics = Topics.from_config(config)
    collector = Collector(broker)
    collector.subscribe(topics.state)
    collector.subscribe(f"{config.mqtt.discovery_prefix}/#")
    app = _make_app(config, clock)
    assert _wait_until(lambda: len(collector.messages) >= 10, 8.0)
    discovery_count = len([item for item in collector.messages if "/config" in item[0]])

    publisher = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"publisher-{time.time_ns()}"
    )
    publisher.connect("127.0.0.1", broker)
    publisher.loop_start()
    publisher.publish(
        config.home_state_topic,
        json.dumps(
            {
                "timestamp": clock.now().isoformat(),
                "sensors": {"co2": 1400, "temperature": 21, "humidity": 50},
                "presence": "home",
            }
        ),
        qos=1,
    ).wait_for_publish(2)
    assert _pump_until(app, lambda: app.home.numeric("co2") == 1400, 8.0)
    clock.advance(31)
    app.step()
    assert app.resolved.emotion.value == "sick"
    assert _pump_until(app, lambda: app.notifications.current(app.clock.now()) is not None, 8.0)

    publisher.publish(
        config.home_state_topic, json.dumps({"sensors": {"co2": 800}}), qos=1
    ).wait_for_publish(2)
    assert _pump_until(app, lambda: app.home.numeric("co2") == 800, 8.0)
    app.step()
    # The CO2 rule cleared, but its warning notification is still stored.
    # Acknowledge it before expecting the normal pet mood.
    publisher.publish(topics.acknowledge_set, "all", qos=1).wait_for_publish(2)
    assert _pump_until(app, lambda: app.notifications.current(app.clock.now()) is None, 8.0)
    app.step()
    assert app.resolved.emotion.value == "happy"

    publisher.publish(config.mqtt.ha_status_topic, "online", qos=1)
    assert _pump_until(
        app,
        lambda: (
            len([item for item in collector.messages if "/config" in item[0]]) > discovery_count
        ),
        8.0,
    )
    app.stop()
    publisher.loop_stop()
    publisher.disconnect()
    collector.stop()


def test_two_devices_have_distinct_discovery_topics(broker, tmp_path, clock):
    config_a = _config(broker, tmp_path, mode="direct", device_id="pet-a")
    config_b = _config(broker, tmp_path, mode="direct", device_id="pet-b")
    collector = Collector(broker)
    collector.subscribe("homeassistant/#")
    app_a = _make_app(config_a, clock)
    app_b = _make_app(config_b, clock)
    assert _wait_until(
        lambda: (
            any("domogotchi_pet-a" in topic for topic, _, _ in collector.messages)
            and any("domogotchi_pet-b" in topic for topic, _, _ in collector.messages)
        ),
        8.0,
    )
    app_a.stop()
    app_b.stop()
    collector.stop()


def _start_broker(directory, port):
    config = directory / f"mosquitto-{uuid.uuid4().hex[:8]}.conf"
    config.write_text(
        "\n".join(
            [
                f"listener {port} 127.0.0.1",
                "allow_anonymous true",
                "persistence false",
                "log_dest stdout",
            ]
        ),
        encoding="utf-8",
    )
    staged = [stage_broker_file(config)]
    process = start_broker(staged[0], port, staged=staged)
    process._domogotchi_staged = staged
    return process


def test_reconnects_after_broker_restart(tmp_path, clock):
    if MOSQUITTO is None:
        pytest.skip("mosquitto binary is not installed")
    port = _free_port()
    directory = tmp_path / "broker"
    directory.mkdir()
    process = _start_broker(directory, port)
    config = _config(port, tmp_path, mode="direct", device_id="reconnect-pet")
    topics = Topics.from_config(config)
    app = _make_app(config, clock)
    try:
        assert app.mqtt_connected
        stop_broker(process)
        assert _pump_until(app, lambda: not app.mqtt_connected, 10.0)
        assert app.display_mode == "offline"

        process = _start_broker(directory, port)
        assert _pump_until(app, lambda: app.mqtt_connected, 15.0)
        assert _pump_until(app, lambda: app.display_mode == "pet", 10.0)
        collector = Collector(port)
        collector.subscribe(topics.state)
        assert _pump_until(app, lambda: collector.matching(topics.state), 10.0)
        collector.stop()
    finally:
        app.stop()
        stop_broker(process)


def _start_tls_broker(directory, port):
    cert = directory / "server.pem"
    key = directory / "server.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    config = directory / "mosquitto-tls.conf"
    # Under AppArmor only /etc/mosquitto/conf.d/** is readable, so the certs
    # must be staged next to the config; the returned cert is the staged one.
    staged_cert = stage_broker_file(cert)
    staged_key = stage_broker_file(key)
    config.write_text(
        "\n".join(
            [
                f"listener {port} 127.0.0.1",
                "allow_anonymous true",
                "cafile " + str(staged_cert),
                "certfile " + str(staged_cert),
                "keyfile " + str(staged_key),
                "log_dest stdout",
            ]
        ),
        encoding="utf-8",
    )
    staged = [stage_broker_file(config), staged_cert, staged_key]
    process = start_broker(staged[0], port, staged=staged)
    process._domogotchi_staged = staged
    return process, staged_cert, staged_key


def test_tls_broker_connection(tmp_path, clock):
    if MOSQUITTO is None:
        pytest.skip("mosquitto binary is not installed")
    port = _free_port()
    directory = tmp_path / "tls-broker"
    directory.mkdir()
    process, cert, _key = _start_tls_broker(directory, port)
    try:
        config = _config(port, tmp_path, mode="direct", device_id="tls-pet")
        config = replace(
            config,
            mqtt=replace(
                config.mqtt,
                host="localhost",
                tls=replace(config.mqtt.tls, enabled=True, ca_cert=str(cert)),
            ),
        )
        topics = Topics.from_config(config)
        app = Application(config, clock=clock, display=SimulatedDisplay(config))
        app.start()
        assert _pump_until(app, lambda: app.mqtt_connected, 10.0)
        publisher = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"tls-publisher-{time.time_ns()}"
        )
        publisher.tls_set(ca_certs=str(cert))
        publisher.connect("localhost", port, keepalive=10)
        publisher.loop_start()
        command = {"emotion": "love", "timestamp": clock.now().isoformat()}
        publisher.publish(topics.emotion_set, json.dumps(command), qos=1).wait_for_publish(3)
        assert _pump_until(app, lambda: app.resolved and app.resolved.emotion.value == "love", 10.0)
        app.stop()
        publisher.loop_stop()
        publisher.disconnect()
    finally:
        stop_broker(process)


def _wait_port6(port, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("::1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    return False


def test_ipv6_broker_connection(tmp_path, clock):
    if MOSQUITTO is None:
        pytest.skip("mosquitto binary is not installed")
    port = _free_port()
    directory = tmp_path / "ipv6-broker"
    directory.mkdir()
    config_file = directory / "mosquitto-ipv6.conf"
    config_file.write_text(
        "\n".join(
            [
                f"listener {port} ::1",
                "allow_anonymous true",
                "log_dest stdout",
            ]
        ),
        encoding="utf-8",
    )
    staged = [stage_broker_file(config_file)]
    process = subprocess.Popen(
        [MOSQUITTO, "-c", str(staged[0])],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
    )
    process._domogotchi_staged = staged
    if not _wait_port6(port):
        process.terminate()
        try:
            _, rest = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            rest = b""
        cleanup_broker_files(staged)
        detail = (rest or b"").decode("utf-8", "replace").strip()
        pytest.skip(f"IPv6 loopback is unavailable on this host: {detail or 'no listener'}")
    try:
        config = _config(port, tmp_path, mode="direct", device_id="ipv6-pet")
        config = replace(config, mqtt=replace(config.mqtt, host="::1"))
        topics = Topics.from_config(config)
        app = Application(config, clock=clock, display=SimulatedDisplay(config))
        app.start()
        assert _pump_until(app, lambda: app.mqtt_connected, 10.0)
        publisher = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"ipv6-publisher-{time.time_ns()}"
        )
        publisher.connect("::1", port, keepalive=10)
        publisher.loop_start()
        command = {"emotion": "proud", "timestamp": clock.now().isoformat()}
        publisher.publish(topics.emotion_set, json.dumps(command), qos=1).wait_for_publish(3)
        assert _pump_until(
            app, lambda: app.resolved and app.resolved.emotion.value == "proud", 10.0
        )
        app.stop()
        publisher.loop_stop()
        publisher.disconnect()
    finally:
        stop_broker(process)


def test_authenticated_broker(tmp_path, clock):
    if MOSQUITTO is None or shutil.which("mosquitto_passwd") is None:
        pytest.skip("mosquitto/mosquitto_passwd is not installed")
    port = _free_port()
    directory = tmp_path / "auth-broker"
    directory.mkdir()
    password_file = directory / "passwords"
    subprocess.run(
        ["mosquitto_passwd", "-b", "-c", str(password_file), "pet", "broker-secret"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    staged_password = stage_broker_file(password_file)
    config_file = directory / "mosquitto-auth.conf"
    config_file.write_text(
        "\n".join(
            [
                f"listener {port} 127.0.0.1",
                "allow_anonymous false",
                "password_file " + str(staged_password),
                "log_dest stdout",
            ]
        ),
        encoding="utf-8",
    )
    staged_config = stage_broker_file(config_file)
    process = start_broker(staged_config, port)
    process._domogotchi_staged = [staged_config, staged_password]
    try:
        config = _config(port, tmp_path, mode="direct", device_id="auth-pet")
        config = replace(
            config, mqtt=replace(config.mqtt, username="pet", password="broker-secret")
        )
        topics = Topics.from_config(config)
        app = Application(config, clock=clock, display=SimulatedDisplay(config))
        app.start()
        assert _pump_until(app, lambda: app.mqtt_connected, 10.0)
        publisher = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"auth-publisher-{time.time_ns()}"
        )
        publisher.username_pw_set("pet", "broker-secret")
        publisher.connect("127.0.0.1", port, keepalive=10)
        publisher.loop_start()
        command = {"emotion": "sick", "timestamp": clock.now().isoformat()}
        publisher.publish(topics.emotion_set, json.dumps(command), qos=1).wait_for_publish(3)
        assert _pump_until(app, lambda: app.resolved and app.resolved.emotion.value == "sick", 10.0)
        app.stop()
        publisher.loop_stop()
        publisher.disconnect()
    finally:
        stop_broker(process)


def test_last_will_and_testament(broker, tmp_path):
    # A raw paho client with the same will configuration Domogotchi uses.
    topic = "domogotchi/lwt-test/availability"
    collector = Collector(broker)
    collector.subscribe(topic)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"lwt-{time.time_ns()}")
    client.will_set(topic, "offline", qos=1, retain=True)
    client.connect("127.0.0.1", broker, keepalive=5)
    client.loop_start()
    client.publish(topic, "online", qos=1, retain=True).wait_for_publish(2)
    assert _wait_until(lambda: collector.matching(topic), 8.0)
    # Close the socket without sending DISCONNECT; the broker must publish the LWT.
    sock = client.socket()
    if sock is not None:
        sock.close()
    client.loop_stop()
    assert _wait_until(
        lambda: any(payload == "offline" for _, payload, _ in collector.matching(topic)),
        8.0,
    )
    client.disconnect()
    collector.stop()
