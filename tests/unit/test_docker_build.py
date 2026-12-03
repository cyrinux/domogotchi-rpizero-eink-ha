"""Static checks on the container build files (no docker daemon required)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_base_builder_targets_raspbian_trixie_armhf():
    script = read("docker/base/build-rootfs.sh")
    assert "mmdebstrap" in script
    assert "--variant=minbase" in script
    assert '--architectures="$ARCH"' in script
    assert 'ARCH="armhf"' in script
    assert "raspbian.raspberrypi.com/raspbian" in script
    assert "binfmt_misc/qemu-arm" in script


def test_base_builder_installs_the_same_runtime_as_the_installer():
    installer = read("scripts/install.sh")
    base = read("docker/base/build-rootfs.sh")
    app = read("docker/Dockerfile")
    for package in (
        "python3-pil",
        "python3-yaml",
        "python3-spidev",
        "python3-gpiozero",
        "python3-lgpio",
        "python3-rpi-lgpio",
        "python3-paho-mqtt",
    ):
        assert package in installer, package
        assert package in app, package
    assert "python3-smbus2" in base and "python3-smbus2" in app


def test_base_dockerfile_imports_the_rootfs_as_scratch():
    text = read("docker/base/Dockerfile")
    assert "FROM scratch" in text
    assert "ADD ${ROOTFS} /" in text
    assert "--platform linux/arm/v6" in text


def test_app_dockerfile_is_arm_v6_ready_and_non_root():
    text = read("docker/Dockerfile")
    # The base carries armv6 userspace; never `FROM python` (arm/v7 only).
    assert "FROM domogotchi-base" in text
    assert "python:" not in text.replace("python3", "")
    assert "USER domogotchi" in text
    assert 'ENTRYPOINT ["domogotchi"]' in text
    assert 'CMD ["run", "--config", "/etc/domogotchi/config.yaml"]' in text
    assert "DOMOGOTCHI_CONTAINER=1" in text
    assert "LG_WD=/run/domogotchi" in text
    assert "GPIOZERO_PIN_FACTORY=lgpio" in text


def test_app_dockerfile_wheel_is_the_last_layer():
    text = read("docker/Dockerfile")
    wheel_copy = text.index("COPY ${WHEEL}")
    pip_install = text.index("pip install")
    # Dependencies come before the wheel, so an update pulls only the last
    # (tiny) layer.
    assert text.index("apt-get install") < wheel_copy < pip_install
    assert text[wheel_copy:].count("COPY") >= 1


def test_app_dockerfile_uses_a_pinned_base_tag():
    text = read("docker/Dockerfile")
    assert "FROM domogotchi-base:trixie" in text


def test_installer_can_deploy_the_container():
    script = read("scripts/install.sh")
    for fragment in (
        "--docker",
        "docker.io",
        "container.env",
        'CONTAINER_SERVICE_NAME="domogotchi-docker"',
        "domogotchi-update.timer",
        "--container-tar",
    ):
        assert fragment in script, fragment


def test_uninstaller_mirrors_the_container_install():
    script = read("scripts/uninstall.sh")
    for fragment in (
        "domogotchi-docker",
        "domogotchi-update.timer",
        "/usr/local/bin/domogotchi-update",
        "docker image prune",
    ):
        assert fragment in script, fragment


def test_scripts_are_executable_in_git():
    """CI runs these with sudo/exec; mode 644 fails with "Permission denied"."""

    result = subprocess.run(
        ["git", "ls-files", "-s", "scripts", "docker", ".forgejo", ".github"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("not a git checkout")
    problems = []
    for line in result.stdout.splitlines():
        mode, _, _, path = line.split(maxsplit=3)
        if path.endswith((".sh", ".py")) or path.startswith("scripts/"):
            if not os.access(ROOT / path, os.X_OK):
                problems.append(path)
            if mode == "100644" and path.startswith(("scripts/", "docker/")):
                problems.append(f"{path} (mode {mode})")
    assert not problems, problems


def test_base_builder_is_invoked_as_an_executable_by_ci():
    """The base job runs `sudo ./docker/base/build-rootfs.sh` directly."""
    text = read(".github/workflows/container.yml")
    assert "sudo ./docker/base/build-rootfs.sh" in text


def test_lgpio_packages_come_from_the_raspberry_pi_archive():
    """Neither Raspbian nor Debian trixie ships python3-lgpio / rpi-lgpio.

    They are in Raspberry Pi's own archive (archive.raspberrypi.com), where
    Raspberry Pi OS gets them; without them gpiozero cannot drive the panel.
    """
    base = read("docker/base/build-rootfs.sh")
    installer = read("scripts/install.sh")
    assert "archive.raspberrypi.com" in base
    assert "archive.raspberrypi.com" in installer
    assert "python3-lgpio" in base and "python3-rpi-lgpio" in base
    # The installer must not silently continue without lgpio.
    assert "install_lgpio" in installer
    assert 'die "cannot install ${package}' in installer


def test_base_mirror_is_plain_http():
    """raspbian.raspberrypi.com refuses HTTPS (from runners and here)."""
    base = read("docker/base/build-rootfs.sh")
    mirror = next(line for line in base.splitlines() if line.startswith("RASPIAN_MIRROR="))
    assert "https://" not in mirror


def test_base_build_verifies_signatures_with_vendored_keys():
    """Raspbian signs with its own key; Debian's keyring rejects its InRelease.

    Both keys are vendored so builds are reproducible and nothing is installed
    as [trusted=yes].
    """
    script = read("docker/base/build-rootfs.sh")
    assert "raspbian-archive-keyring.gpg" in script
    # The key must NOT be copied over the raspbian-archive-keyring conffile:
    # that makes dpkg prompt and abort without a TTY. Verification is by gpgv.
    assert (
        "copy-in ${KEYRING_DIR}/raspbian-archive-keyring.gpg /etc/apt/trusted.gpg.d/" not in script
    )
    assert "raspbian-archive-keyring/replace-keyring" not in script  # no debconf guess
    # apt cannot resolve the key in mmdebstrap's chroot setup, so the mirror is
    # marked trusted and the InRelease signature is verified independently.
    assert 'gpgv --keyring "$RASPIAN_KEYRING"' in script
    assert "InRelease signature does not verify" in script
    assert "signed-by=/usr/share/keyrings/raspberrypi-archive-keyring.gpg" in script
    for key in ("raspbian-archive-keyring.gpg", "raspberrypi-archive-keyring.gpg"):
        assert (ROOT / "docker" / "base" / key).is_file(), key


def test_vendored_keys_are_binary_for_apt():
    """apt/mmdebstrap need binary keyrings; ASCII-armored keys are rejected.

    An armored key silently fails signature verification ("is not signed"), so
    check the OpenPGP packet header rather than trusting the file name.
    """
    for name in ("raspbian-archive-keyring.gpg", "raspberrypi-archive-keyring.gpg"):
        data = (ROOT / "docker" / "base" / name).read_bytes()
        assert not data.startswith(b"-----BEGIN PGP"), f"{name} must be dearmored"
        assert data[0] & 0x80, f"{name} is not an OpenPGP packet"


def test_base_builder_reaches_mmdebstrap_with_stub_tools(tmp_path):
    """Run the script for real under `bash -u` with stubbed externals.

    `set -u` aborts on a variable used before its assignment (this happened to
    WORKDIR), and syntax checking cannot catch that; running it does. The
    stubs record the mmdebstrap call so the setup hooks can be asserted.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls"
    # curl/gpgv stand in for the suite verification step; chroot must report
    # lgpio as missing so the second pass actually runs (it used to abort on an
    # unbound DEBIAN_KEYRING there); mmdebstrap is recorded for the assertions.
    for tool in ("mmdebstrap", "curl", "gpgv"):
        path = bindir / tool
        record = f'echo "{tool} $*" >> "{calls}"' if tool == "mmdebstrap" else "true"
        path.write_text(f"#!/bin/sh\n{record}\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)
    chroot_stub = bindir / "chroot"
    chroot_stub.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"dpkg -s python3-lgpio"*) exit 1 ;;\n'
        "esac\n"
        f'echo "chroot $*" >> "{calls}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    chroot_stub.chmod(0o755)
    # Keep the repository layout: the script resolves ROOT relative to itself.
    work = tmp_path / "repo"
    base_dir = work / "docker" / "base"
    base_dir.mkdir(parents=True)
    for key in ("raspbian-archive-keyring.gpg", "raspberrypi-archive-keyring.gpg"):
        (base_dir / key).write_bytes((ROOT / "docker" / "base" / key).read_bytes())
    script = read("docker/base/build-rootfs.sh").replace(
        'if [ "$(id -u)" -ne 0 ]; then', "if false; then"
    )
    patched = base_dir / "build-rootfs.sh"
    patched.write_text(script, encoding="utf-8")
    result = subprocess.run(
        ["bash", "-u", str(patched), "--output", str(tmp_path / "base.tar")],
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"},
        timeout=120,
    )
    assert "unbound variable" not in result.stderr, result.stderr[-1500:]
    assert result.returncode == 0, result.stderr[-1500:]
    mmdeb = calls.read_text(encoding="utf-8") if calls.exists() else ""
    assert "--variant=minbase" in mmdeb
    # The second pass ran and used the signed-by sources (DEBIAN_KEYRING,
    # RPI_KEYRING and RPI_ARCHIVE are all defined when it starts).
    assert "chroot" in mmdeb and "install -y -qq python3-lgpio" in mmdeb
    # The suite is verified with gpgv, and the mirror is passed as a one-line
    # trusted source (no key in the chroot, see the keyring test).
    assert "deb [trusted=yes]" in mmdeb


def test_second_pass_sources_are_valid_one_line_apt_entries(tmp_path):
    """An empty option list must not leave a stray space before the URI.

    `printf 'deb %s %s ...' "" URI` emits `deb  URI`, which apt rejects with
    "Malformed entry 1 ... (URI parse)" — the failure seen in CI.
    """
    script = read("docker/base/build-rootfs.sh")
    assert 'if [ -n "$debian_key" ]; then' in script
    assert "printf 'deb [%s] %s %s main\\n'" in script
    assert "printf 'deb %s %s main\\n'" in script
    # Render both branches exactly as the script does and check them.
    for debian_key in ("signed-by=/usr/share/keyrings/debian-archive-keyring.gpg", ""):
        lines = []
        if debian_key:
            lines.append(f"deb [{debian_key}] http://deb.debian.org/debian trixie main")
        else:
            lines.append("deb http://deb.debian.org/debian trixie main")
        lines.append(
            "deb [signed-by=/usr/share/keyrings/raspberrypi-archive-keyring.gpg] "
            "http://archive.raspberrypi.com/debian trixie main"
        )
        for line in lines:
            fields = line.split()
            assert "  " not in line, line
            # One-line source: deb [opts] URI suite component...
            uri_index = 2 if fields[1].startswith("[") else 1
            assert fields[uri_index].startswith("http"), line
            assert fields[uri_index + 1] == "trixie", line
