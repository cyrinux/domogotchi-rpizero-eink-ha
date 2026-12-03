#!/usr/bin/env python3
"""Fail when a generic Domogotchi SD image carries credentials or a payload.

Used by the CI SD-image jobs (Forgejo and GitHub). A released image must be
credential-free: it refuses to provision until ``scripts/provision-image.sh``
marks it.

Checks, on the FAT boot partition of an ``.img``:

* absent: ``userconf.txt``, ``wpa_supplicant.conf``, ``domogotchi-provision.env``,
  ``domogotchi-provision.yaml``, ``domogotchi-secrets.env`` and the
  ``domogotchi-provisioned`` marker;
* ``network-config`` may exist (Raspberry Pi OS ships a fully commented-out
  sample), but must contain no active ``password``/``access-points`` line;
* present: the first-boot hook (must mention ``systemd.run``), the host bundle
  (``domogotchi-host/scripts/install.sh`` with the ``--docker`` mode switch) and
  a container tarball or source payload.

Long FAT names are truncated to ``DOMOGO~N`` by ``mdir``, so payload checks
inspect content instead of names.

Usage: scripts/check-generic-image.py IMAGE.img
Requires: sfdisk, dd, mdir, mtype (mtools). Exits non-zero on any finding.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run(args: list[str], *, check: bool = False) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=check).stdout


def boot_partition(image: Path) -> Path:
    """Extract the FAT boot partition to a temporary file."""
    table = json.loads(run(["sfdisk", "-J", str(image)], check=True))["partitiontable"]
    boot = table["partitions"][0]
    fd, name = tempfile.mkstemp(suffix=".img")
    os.close(fd)
    out = Path(name)
    # dd reads/writes files directly; its stdout is empty with status=none.
    subprocess.run(
        [
            "dd",
            f"if={image}",
            f"of={out}",
            "bs=512",
            f"skip={boot['start']}",
            f"count={boot['size']}",
            "status=none",
        ],
        check=True,
    )
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    image = Path(sys.argv[1])
    if not image.is_file():
        print(f"image not found: {image}", file=sys.stderr)
        return 2

    boot = boot_partition(image)
    try:
        listing = run(["mdir", "-i", str(boot), "::/"], check=True).upper()

        def has(name: str) -> bool:
            return any(name in line for line in listing.splitlines())

        for secret in (
            "USERCONF",
            " WPA_SUPP",
            "DOMOGOTCHI-PROVISION.ENV",
            "DOMOGOTCHI-PROVISION.YAML",
            "DOMOGOTCHI-SECRETS.ENV",
            "PROVISIONED",
        ):
            if has(secret):
                print(f"FAIL: generic image contains a credential file: {secret}", file=sys.stderr)
                return 1

        if has("NETWORK-CONFIG"):
            text = run(["mtype", "-i", str(boot), "::/network-config"])
            active = [
                line
                for line in text.splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            if any("password" in line or "access-points" in line for line in active):
                print(
                    "FAIL: generic image contains an active network-config with credentials",
                    file=sys.stderr,
                )
                return 1

        hook = run(["mtype", "-i", str(boot), "::/domogotchi-firstboot.sh"])
        if "systemd.run" not in hook:
            print("FAIL: generic image is missing the firstboot hook", file=sys.stderr)
            return 1
        host = run(["mtype", "-i", str(boot), "::/domogotchi-host/scripts/install.sh"])
        if "--docker) MODE=docker" not in host:
            print("FAIL: generic image is missing the host bundle (install.sh)", file=sys.stderr)
            return 1
        if not any("DOMOGO" in line and "GZ" in line for line in listing.splitlines()):
            print(
                "FAIL: generic image is missing the container tarball or source payload",
                file=sys.stderr,
            )
            return 1
    finally:
        boot.unlink(missing_ok=True)

    print("OK: boot partition has no credentials, firstboot hook and payload present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
