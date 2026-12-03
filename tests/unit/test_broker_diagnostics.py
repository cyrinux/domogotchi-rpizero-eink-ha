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


def test_make_readable_opens_the_path_to_other_users(tmp_path):
    """Ubuntu's mosquitto drops privileges, so 0700 test dirs become EACCES.

    CI showed `openat(".../m.conf", O_RDONLY) = -1 EACCES` even though the
    broker ran as the same user: the tmp tree was mode 0700 and the process
    had dropped to the "mosquitto" account. start_broker() widens the mode.
    """
    mosquitto_mod = pytest.importorskip("test_mosquitto")
    directory = tmp_path / "a" / "b"
    directory.mkdir(parents=True)
    for path in (tmp_path, tmp_path / "a", directory):
        path.chmod(0o700)
    config = directory / "mosquitto.conf"
    config.write_text("listener 0 127.0.0.1\n", encoding="utf-8")
    config.chmod(0o600)

    mosquitto_mod._make_readable(config)

    for path in (tmp_path, tmp_path / "a", directory):
        assert path.stat().st_mode & 0o001, f"{path} must be traversable"
    assert config.stat().st_mode & 0o004, "config must be readable"
