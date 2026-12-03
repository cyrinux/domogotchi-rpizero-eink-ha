"""The CI credential/payload checker for a generic SD image.

The checker shells out to sfdisk, dd, mdir and mtype. The tests put tiny
stand-ins on PATH that answer from a fixture selected by ``CHK_FIXTURE``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts" / "check-generic-image.py"

GENERIC_LISTING = (
    "DOMOGO~1 SH 11888 domogotchi-firstboot.sh\n"
    "DOMOGO~1 <DIR> domogotchi-host\n"
    "DOMOGO~1 GZ 2097866 domogotchi-image.tar.gz\n"
)
CREDENTIAL_LISTING = GENERIC_LISTING + (
    "USERCONF TXT 100 userconf.txt\nSSH 0 ssh\nPROVISIONED 0 domogotchi-provisioned\n"
)
HOOK = "systemd.run=/boot/firmware/domogotchi-firstboot.sh\n"
INSTALL = "    --docker) MODE=docker; shift ;;\n"
BAD_NETWORK_CONFIG = (
    "network:\n  version: 2\n  wifis:\n    wlan0:\n"
    "      access-points:\n        home:\n          password: secret\n"
)
SAMPLE_NETWORK_CONFIG = "# commented sample\n#network:\n#  wifis:\n"

STUB_TEMPLATE = """#!/usr/bin/env bash
tool="$(basename "$0")"
# mdir/mtype are called as: <tool> -i IMAGE FAT_PATH, so the FAT path is $3.
path="${3:-}"
fixture="${CHK_FIXTURE:-generic}"
out() { printf '%b' "$1"; }
case "$tool" in
  sfdisk)
    echo '{"partitiontable":{"partitions":[{"start":16384,"size":1048576}]}}' ;;
  dd)
    dst=""
    for arg in "$@"; do case "$arg" in of=*) dst="${arg#of=}" ;; esac; done
    printf '%s' "${2}" > "$dst" ;;
  mdir)
    if [ "$fixture" = provisioned ]; then
      out "@CRED_LISTING@"
    elif [ "$fixture" = badnet ]; then
      out "@GEN_LISTING@NETWOR~1 1730 network-config\n"
    else
      out "@GEN_LISTING@NETWOR~1 1730 network-config\n"
    fi ;;
  mtype)
    case "$path" in
      *firstboot*)
        if [ "$fixture" = nohook ]; then echo '#!/bin/sh'; else out "@HOOK@"; fi ;;
      *install.sh*)
        if [ "$fixture" = nohost ]; then echo '# old'; else out "@INSTALL@"; fi ;;
      *network-config*)
        if [ "$fixture" = badnet ]; then out "@BAD_NET@"; else out "@SAMPLE_NET@"; fi ;;
    esac ;;
esac
"""


def make_stub(bin_dir: Path) -> None:
    body = STUB_TEMPLATE
    for key, value in (
        ("@CRED_LISTING@", CREDENTIAL_LISTING),
        ("@GEN_LISTING@", GENERIC_LISTING),
        ("@HOOK@", HOOK),
        ("@INSTALL@", INSTALL),
        ("@BAD_NET@", BAD_NETWORK_CONFIG),
        ("@SAMPLE_NET@", SAMPLE_NETWORK_CONFIG),
    ):
        body = body.replace(key, value.replace("\n", "\\n"))
    for name in ("sfdisk", "dd", "mdir", "mtype"):
        path = bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)


@pytest.fixture
def stub_path(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    make_stub(bin_dir)
    return bin_dir


def run_checker(tmp_path: Path, bin_dir: Path, fixture: str) -> subprocess.CompletedProcess:
    image = tmp_path / "image.img"
    image.write_text(fixture, encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CHK_FIXTURE": fixture}
    return subprocess.run(
        [sys.executable, str(CHECKER), str(image)],
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        env=env,
    )


@pytest.mark.parametrize("fixture", ["generic", "ok"])
def test_generic_image_passes(tmp_path, stub_path, fixture):
    result = run_checker(tmp_path, stub_path, fixture)
    assert result.returncode == 0, result.stderr
    assert "no credentials" in result.stdout


def test_provisioned_image_is_rejected(tmp_path, stub_path):
    result = run_checker(tmp_path, stub_path, "provisioned")
    assert result.returncode == 1
    assert "credential file" in result.stderr


def test_active_network_config_is_rejected(tmp_path, stub_path):
    result = run_checker(tmp_path, stub_path, "badnet")
    assert result.returncode == 1
    assert "network-config" in result.stderr


@pytest.mark.parametrize(
    ("fixture", "message"),
    [("nohook", "firstboot hook"), ("nohost", "host bundle")],
)
def test_missing_payload_is_rejected(tmp_path, stub_path, fixture, message):
    result = run_checker(tmp_path, stub_path, fixture)
    assert result.returncode == 1
    assert message in result.stderr


def test_missing_argument_usage():
    result = subprocess.run(
        [sys.executable, str(CHECKER)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 2
    assert "Usage" in result.stderr


def test_checker_is_executable():
    assert os.access(CHECKER, os.X_OK)
