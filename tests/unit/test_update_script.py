"""The container updater: pull, detect a new digest, restart, roll back.

The script is exercised against POSIX-sh stubs on PATH (`docker`, `systemctl`,
`sleep`).  The fake `sleep` advances a fake clock so the 90-second health wait
finishes instantly and deterministically.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "domogotchi-update"


DOCKER_STUB = """#!/usr/bin/env bash
cmd="$1"; shift
printf 'docker %s %s\n' "$cmd" "$*" >> "$STUB_STATE/calls"
case "$cmd" in
  inspect)
    if [ -f "$STUB_STATE/container_up" ]; then
      # The adapter passes the --format template as its own argument; match
      # on the template text rather than on the argument list.
      printf '%s' "$*" | grep -q 'State.Running' && echo true || cat "$STUB_STATE/running_digest"
      exit 0
    fi
    echo "Error: No such object: domogotchi" >&2
    exit 1
    ;;
  image)
    [ -f "$STUB_STATE/pulled_digest" ] && cat "$STUB_STATE/pulled_digest"
    exit 0
    ;;
  pull)
    [ -f "$STUB_STATE/pull_fail" ] && { echo "pull failed" >&2; exit 1; }
    exit 0
    ;;
  *) exit 0 ;;
esac
"""

SYSTEMCTL_STUB = """#!/usr/bin/env bash
printf 'systemctl %s\n' "$*" >> "$STUB_STATE/calls"
case "$1" in
  is-active)
    [ -f "$STUB_STATE/unit_active" ] && { echo active; exit 0; }
    echo inactive
    exit 3
    ;;
  restart|start)
    [ -f "$STUB_STATE/never_starts" ] || touch "$STUB_STATE/unit_active"
    exit 0
    ;;
  stop)
    rm -f "$STUB_STATE/unit_active"
    exit 0
    ;;
  *) exit 0 ;;
esac
"""

SLEEP_STUB = """#!/usr/bin/env bash
printf 'sleep\n' >> "$STUB_STATE/calls"
clock=$(( $(cat "$STUB_STATE/clock" 2>/dev/null || echo 0) + 1 ))
echo "$clock" > "$STUB_STATE/clock"
if [ -f "$STUB_STATE/comes_up" ] && [ "$clock" -ge 1 ]; then
  touch "$STUB_STATE/container_up"
fi
exit 0
"""


def _prepare(tmp_path: Path, *, flags: dict[str, bool], digests: tuple[str, str]) -> Path:
    state = tmp_path / "state"
    state.mkdir()
    running, pulled = digests
    if running:
        (state / "running_digest").write_text(running, encoding="utf-8")
    if pulled:
        (state / "pulled_digest").write_text(pulled, encoding="utf-8")
    for name in flags:
        (state / name).touch()
    return state


def _run(tmp_path: Path, state: Path, *args: str, env_file: bool = True) -> tuple[int, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in (
        ("docker", DOCKER_STUB),
        ("systemctl", SYSTEMCTL_STUB),
        ("sleep", SLEEP_STUB),
    ):
        path = bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    conf = tmp_path / "container.env"
    if env_file:
        conf.write_text("IMAGE=domogotchi\nTAG=latest\n", encoding="utf-8")
    elif conf.exists():
        conf.unlink()
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "STUB_STATE": str(state),
        "DOMOGOTCHI_CONTAINER_ENV": str(conf),
        "DOMOGOTCHI_SETTLE_SECONDS": "0",
        "DOMOGOTCHI_HEALTH_TIMEOUT_SECONDS": "5",
        "DOMOGOTCHI_POLL_SECONDS": "1",
    }
    result = subprocess.run(
        ["bash", "-u", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )
    calls = (state / "calls").read_text(encoding="utf-8") if (state / "calls").exists() else ""
    return result.returncode, calls + "\n" + result.stdout + result.stderr


def test_script_is_executable_and_valid_bash():
    assert SCRIPT.is_file()
    assert os.access(SCRIPT, os.X_OK)
    assert subprocess.run(["bash", "-n", str(SCRIPT)], check=False).returncode == 0


def test_help_prints_usage(tmp_path):
    state = _prepare(tmp_path, flags={}, digests=("", ""))
    rc, log = _run(tmp_path, state, "--help")
    assert rc == 0
    assert "domogotchi-update" in log


def test_missing_container_env_fails_cleanly(tmp_path):
    state = _prepare(tmp_path, flags={}, digests=("", ""))
    rc, log = _run(tmp_path, state, env_file=False)
    assert rc != 0
    assert "missing" in log


def test_new_digest_retags_and_restarts(tmp_path):
    state = _prepare(tmp_path, flags={"comes_up": True}, digests=("sha256:aaa\n", "sha256:bbb\n"))
    (state / "container_up").touch()
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state)
    assert rc == 0, log
    assert "docker pull domogotchi:latest" in log
    assert "docker inspect --format {{.Image}} domogotchi" in log
    assert "docker image inspect --format {{.Id}} domogotchi:latest" in log
    # The old image is kept under :previous before restarting.
    assert "docker tag sha256:aaa domogotchi:previous" in log
    assert "systemctl restart domogotchi-docker" in log
    assert "update complete" in log
    assert "docker image prune -f" in log


def test_first_install_pulls_and_starts(tmp_path):
    state = _prepare(tmp_path, flags={"comes_up": True}, digests=("", "sha256:bbb\n"))
    rc, log = _run(tmp_path, state)
    assert rc == 0, log
    assert "docker pull domogotchi:latest" in log
    assert "systemctl restart domogotchi-docker" in log
    assert "domogotchi:previous" not in log


def test_unchanged_digest_does_not_restart(tmp_path):
    state = _prepare(tmp_path, flags={}, digests=("sha256:aaa\n", "sha256:aaa\n"))
    (state / "container_up").touch()
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state)
    assert rc == 0, log
    assert "already up to date" in log
    assert "systemctl restart" not in log
    assert "docker pull domogotchi:latest" in log


def test_force_restarts_with_unchanged_digest(tmp_path):
    state = _prepare(tmp_path, flags={"comes_up": True}, digests=("sha256:aaa\n", "sha256:aaa\n"))
    (state / "container_up").touch()
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state, "--force")
    assert rc == 0, log
    assert "systemctl restart domogotchi-docker" in log


def test_broken_release_rolls_back(tmp_path):
    state = _prepare(
        tmp_path, flags={"never_starts": True}, digests=("sha256:aaa\n", "sha256:bbb\n")
    )
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state)
    assert rc != 0, log
    assert "rolling back to domogotchi:previous" in log
    assert "docker tag domogotchi:previous domogotchi:latest" in log
    assert "systemctl restart domogotchi-docker" in log
    # The rollback attempt also never comes up, so the update reports failure.
    assert rc == 2


def test_pull_failure_keeps_the_running_version(tmp_path):
    state = _prepare(tmp_path, flags={"pull_fail": True}, digests=("sha256:aaa\n", "sha256:bbb\n"))
    (state / "container_up").touch()
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state)
    assert rc != 0
    assert "keeping the running version" in log
    assert "systemctl restart" not in log


def _line(log: str, needle: str) -> int:
    for index, line in enumerate(log.splitlines()):
        if needle in line:
            return index
    raise AssertionError(f"not found: {needle}\n{log}")


def test_previous_tag_is_set_before_restart_and_never_pruned_early(tmp_path):
    state = _prepare(tmp_path, flags={"comes_up": True}, digests=("sha256:aaa\n", "sha256:bbb\n"))
    (state / "container_up").touch()
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state)
    assert rc == 0, log
    tag = _line(log, "docker tag sha256:aaa domogotchi:previous")
    restart = _line(log, "systemctl restart domogotchi-docker")
    prune = _line(log, "docker image prune")
    # The rollback target must exist before the service is restarted, and the
    # running image must not be pruned before it has been tagged.
    assert tag < restart < prune


def test_new_image_never_becomes_the_previous_tag(tmp_path):
    state = _prepare(tmp_path, flags={"comes_up": True}, digests=("sha256:aaa\n", "sha256:bbb\n"))
    (state / "container_up").touch()
    (state / "unit_active").touch()
    rc, log = _run(tmp_path, state)
    assert rc == 0, log
    # Only the image the container was running is tagged :previous.
    assert "docker tag sha256:bbb domogotchi:previous" not in log
    assert "docker tag domogotchi:latest domogotchi:previous" not in log
