"""A failed mosquitto start must report why, not look like a timeout.

Runs the integration-test helpers directly (no broker assertions): a broker
that exits before listening, an unwritable log destination, and a port already
occupied must all raise with the broker's own stderr.
"""

from __future__ import annotations

import shutil
import socket
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))

# The behavioural tests need a real broker; the invariant test does not.
needs_mosquitto = pytest.mark.skipif(
    shutil.which("mosquitto") is None, reason="mosquitto binary is not installed"
)


def test_test_brokers_do_not_write_log_files():
    """CI runs tests as root; mosquitto then drops to the `mosquitto` user.

    A `log_dest file` in pytest's tmp dir is not writable by that user, and
    mosquitto exits before listening (the GitHub Actions failure). Brokers in
    the integration tests must log to stdout instead.
    """
    import re

    path = ROOT / "tests" / "integration" / "test_mosquitto.py"
    text = path.read_text(encoding="utf-8")
    # Quoted config directives, ignoring any trailing inline comment.
    directives = [
        match.group(1).strip() for match in re.finditer(r'"\s*(log_dest[^"]*?)\s*(?:#.*)?"', text)
    ]
    assert directives, "no log_dest directives found"
    assert set(directives) == {"log_dest stdout"}, directives


mosquitto = pytest.importorskip("shutil").which("mosquitto")
mosquitto_mod = pytest.importorskip("test_mosquitto")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@needs_mosquitto
def test_broker_that_exits_before_listening_reports_stderr(tmp_path):
    """A bad config (unknown option) is a start failure, not a 5 s timeout."""
    mosquitto_mod = pytest.importorskip("test_mosquitto")
    port = free_port()
    config = tmp_path / "bad.conf"
    config.write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous true\nthis_option_does_not_exist true\n",
        encoding="utf-8",
    )
    started = time.monotonic()
    with pytest.raises(AssertionError) as excinfo:
        mosquitto_mod.start_broker(config, port, timeout=5.0)
    message = str(excinfo.value)
    assert "exited with status" in message
    assert "did not listen" not in message
    assert "this_option_does_not_exist" in message or "Unknown" in message
    # Reported promptly, not after the full timeout.
    assert time.monotonic() - started < 4.0


@needs_mosquitto
def test_wait_does_not_accept_a_foreign_listener(tmp_path):
    """Another process on the port must not pass: only *our* broker counts."""
    mosquitto_mod = pytest.importorskip("test_mosquitto")
    port = free_port()
    config = tmp_path / "busy.conf"
    config.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\n", encoding="utf-8")

    first = mosquitto_mod.start_broker(config, port)
    try:
        with pytest.raises(AssertionError) as excinfo:
            mosquitto_mod.start_broker(config, port, timeout=3.0)
        assert "exited with status" in str(excinfo.value)
    finally:
        first.terminate()
        first.wait(timeout=5)


def test_brokers_stage_configs_where_apparmor_allows():
    """Ubuntu confines mosquitto to /etc/mosquitto/* and conf.d/**.

    strace on the GitHub runner showed EACCES for configs owned by the same
    user in /tmp, $HOME and /var/tmp; a config in /etc/mosquitto/conf.d
    starts the broker normally. The integration tests must stage their files
    there when the profile is active.
    """
    text = (ROOT / "tests" / "integration" / "test_mosquitto.py").read_text(encoding="utf-8")
    assert 'APPARMOR_CONF_DIR = Path("/etc/mosquitto/conf.d")' in text
    assert "def stage_broker_file(" in text
    assert "def stop_broker(" in text
    assert "def cleanup_broker_files(" in text
    # Every broker start goes through the staging helper.
    assert "_make_readable" not in text
    assert text.count("stage_broker_file(") >= 4
