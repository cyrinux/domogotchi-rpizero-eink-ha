"""End-to-end SD image build + provisioning, checked with mdir/mtype.

Marked `e2e` and skipped unless a pinned base image and mtools are available:
  DOMOGOTCHI_E2E_BASE=/path/to/pinned-raspios.img.xz pytest -m e2e
CI runs it explicitly with the downloaded release image.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from domogotchi.config.loader import load_config

ROOT = Path(__file__).resolve().parents[2]
BASE = os.environ.get("DOMOGOTCHI_E2E_BASE", "")
BASE_SHA = os.environ.get("DOMOGOTCHI_E2E_BASE_SHA256", "")

pytestmark = pytest.mark.e2e

needs_tools = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("sfdisk", "dd", "mcopy", "mtype", "mdir", "xz"))
    or not BASE
    or not Path(BASE).is_file(),
    reason="needs mtools, sfdisk, xz and DOMOGOTCHI_E2E_BASE",
)


def _run(args, **kwargs):
    return subprocess.run(
        args, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, **kwargs
    )


def _boot_partition(image: Path, out: Path) -> Path:
    import json

    table = json.loads(_run(["sfdisk", "-J", str(image)]).stdout)
    boot = table["partitiontable"]["partitions"][0]
    _run(
        [
            "dd",
            f"if={image}",
            f"of={out}",
            "bs=512",
            f"skip={boot['start']}",
            f"count={boot['size']}",
            "status=none",
        ]
    )
    return out


def _listing(boot: Path) -> str:
    return _run(["mdir", "-i", str(boot), "::/"]).stdout


def _read(boot: Path, name: str) -> str:
    return _run(["mtype", "-i", str(boot), f"::{name}"]).stdout


def _fake_container(path: Path) -> Path:
    """A tiny but structurally valid `docker save | gzip` archive."""
    work = path.parent / "img"
    work.mkdir()
    (work / "manifest.json").write_text('{"Config":"c.json","RepoTags":["domogotchi:latest"]}')
    (work / "c.json").write_text("{}")
    (work / "layer.tar").write_bytes(b"\0" * 1024)
    _run(
        [
            "tar",
            "-C",
            str(work),
            "-cf",
            str(work / "img.tar"),
            "manifest.json",
            "c.json",
            "layer.tar",
        ]
    )
    with path.open("wb") as handle:
        subprocess.run(
            ["gzip", "-c", str(work / "img.tar")],
            stdout=handle,
            check=True,
            stdin=subprocess.DEVNULL,
        )
    return path


@needs_tools
def test_generic_image_contains_no_credentials(tmp_path):
    tarball = _fake_container(tmp_path / "container.tar.gz")
    image = tmp_path / "generic.img"
    args = [str(ROOT / "scripts" / "build-image.sh")]
    if BASE_SHA:
        args += ["--sha256", BASE_SHA]
    args += [
        "--image",
        BASE,
        "--container-image",
        str(tarball),
        "--output",
        str(image),
    ]
    result = _run(args)
    assert result.returncode == 0, result.stderr
    boot = _boot_partition(image, tmp_path / "boot.img")
    listing = _listing(boot)
    for name in (
        "domogotchi-firstboot.sh",
        "domogotchi-image.tar.gz",
        "domogotchi-host",
    ):
        assert name.upper()[:8] in listing.upper(), name
    # Credential-bearing files must be absent.
    for secret in (
        "USERCONF",
        " WPA_SUPP",
        "DOMOGOTCHI-PROVISION.ENV",
        "DOMOGOTCHI-PROVISION.YAML",
        "DOMOGOTCHI-SECRETS.ENV",
        "DOMOGOTCHI-PROVISIONED",
    ):
        assert secret not in listing.upper().replace(".", " "), secret
    cmdline = _read(boot, "cmdline.txt")
    assert "systemd.run=/boot/firmware/domogotchi-firstboot.sh" in cmdline
    config = _read(boot, "config.txt")
    assert "dtparam=spi=on" in config


@needs_tools
def test_provisioned_image_selects_the_display_and_refuses_a_second_run(tmp_path):
    tarball = _fake_container(tmp_path / "container.tar.gz")
    image = tmp_path / "provisioned.img"
    build = _run(
        [
            str(ROOT / "scripts" / "build-image.sh"),
            "--image",
            BASE,
            "--container-image",
            str(tarball),
            "--output",
            str(image),
        ]
    )
    assert build.returncode == 0, build.stderr
    env = {
        **os.environ,
        "WIFI_PASSWORD": "wifi-secret-e2e",
        "MQTT_PASSWORD": "mqtt-secret-e2e",
        "PI_PASSWORD": "pi-secret-e2e",
    }
    provision = _run(
        [
            str(ROOT / "scripts" / "provision-image.sh"),
            "--display-model",
            "v2",
            "--wifi-ssid",
            "e2e-home",
            "--mqtt-host",
            "broker.e2e",
            "--device-id",
            "e2e",
            str(image),
        ],
        env=env,
    )
    assert provision.returncode == 0, provision.stderr
    # Secrets never reach the terminal.
    for secret in ("wifi-secret-e2e", "mqtt-secret-e2e", "pi-secret-e2e"):
        assert secret not in provision.stdout + provision.stderr

    boot = _boot_partition(image, tmp_path / "pboot.img")
    listing = _listing(boot).upper()
    for name in ("PROVISIONED", "USERCONF", "SSH", "WPA_SUPP", "DOMOGOTCHI-SECRETS.ENV"):
        assert name[:8] in listing, name
    rendered = tmp_path / "rendered.yaml"
    rendered.write_text(_read(boot, "domogotchi-provision.yaml"))
    config = load_config(rendered)
    assert config.display.model == "waveshare_2in13_v2"
    assert config.display.spi_max_speed_hz == 2_000_000
    assert config.device.id == "e2e"
    assert config.mqtt.host == "broker.e2e"

    second = _run(
        [
            str(ROOT / "scripts" / "provision-image.sh"),
            "--display-model",
            "v2",
            "--skip-wifi",
            str(image),
        ],
        env=env,
    )
    assert second.returncode != 0
    assert "already provisioned" in second.stderr
