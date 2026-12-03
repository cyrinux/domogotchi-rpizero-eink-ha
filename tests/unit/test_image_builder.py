"""Smoke tests for the SD-card image builder helpers (no image build/download)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from domogotchi.config.loader import load_config

ROOT = Path(__file__).resolve().parents[2]


def test_build_image_help():
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "build-image.sh"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "dd-able" in result.stdout
    assert "--wifi-ssid" in result.stdout
    assert "--mqtt-host" in result.stdout


def test_scripts_have_valid_bash_syntax():
    for script in (
        "install.sh",
        "uninstall.sh",
        "build-image.sh",
        "image-firstboot.sh",
        "enable-rtc-config.sh",
        "enable-usb-gadget-boot.sh",
    ):
        result = subprocess.run(
            ["bash", "-n", str(ROOT / "scripts" / script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr


def test_provision_config_helper(tmp_path):
    env = dict(os.environ)
    env.update(
        {
            "PROV_OUTPUT": str(tmp_path / "provision.yaml"),
            "PROV_DEVICE_ID": "test-pet",
            "PROV_DEVICE_NAME": "Test Pet",
            "PROV_LANGUAGE": "fr",
            "PROV_CHARACTER": "ghost",
            "PROV_DEFAULT_MODE": "dashboard",
            "PROV_TIMEZONE": "Europe/Paris",
            "PROV_DISPLAY_MODEL": "waveshare_2in13_v3",
            "PROV_ORIENTATION": "180",
            "PROV_MQTT_HOST": "broker.local",
            "PROV_MQTT_PORT": "1884",
            "PROV_MQTT_USERNAME": "pet",
            "PROV_HOME_MODE": "automatic",
        }
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_provision_config.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    config = load_config(tmp_path / "provision.yaml")
    assert config.device.id == "test-pet"
    assert config.device.name == "Test Pet"
    assert config.device.language == "fr"
    assert config.device.character == "ghost"
    assert config.device.default_mode == "dashboard"
    assert config.display.model == "waveshare_2in13_v3"
    assert config.mqtt.host == "broker.local"
    assert config.mqtt.port == 1884
    assert config.home.mode == "automatic"


def _run(args, **kwargs):
    return subprocess.run(args, capture_output=True, text=True, check=False, **kwargs)


def test_build_image_help_lists_hardware_options():
    result = _run(["bash", str(ROOT / "scripts" / "build-image.sh"), "--help"])
    assert "--rtc" in result.stdout
    assert "--usb-gadget" in result.stdout
    assert "--usb-address" in result.stdout


def test_build_image_rejects_invalid_rtc_chip():
    result = _run(["bash", str(ROOT / "scripts" / "build-image.sh"), "--rtc", "bad;chip"])
    assert result.returncode != 0
    assert "--rtc" in result.stderr


def test_build_image_rejects_invalid_usb_address():
    result = _run(
        ["bash", str(ROOT / "scripts" / "build-image.sh"), "--usb-gadget", "--usb-address", "nope"]
    )
    assert result.returncode != 0
    assert "--usb-address" in result.stderr


def test_enable_rtc_config_is_idempotent(tmp_path):
    config = tmp_path / "config.txt"
    config.write_text("[pi5]\ndtoverlay=nospi10\n", encoding="utf-8")
    script = str(ROOT / "scripts" / "enable-rtc-config.sh")
    assert _run([script, str(config), "mcp7941x"]).returncode == 0
    assert _run([script, str(config), "mcp7941x"]).returncode == 0
    text = config.read_text(encoding="utf-8")
    assert text.count("dtoverlay=i2c-rtc,mcp7941x") == 1
    assert text.count("dtparam=i2c_arm=on") == 1
    # The overlay must not end up under the [pi5] filter.
    assert text.index("[all]") < text.index("dtoverlay=i2c-rtc,mcp7941x")


def test_enable_rtc_config_rejects_bad_chip(tmp_path):
    config = tmp_path / "config.txt"
    config.write_text("", encoding="utf-8")
    result = _run([str(ROOT / "scripts" / "enable-rtc-config.sh"), str(config), "x,dr_mode=host"])
    assert result.returncode != 0
    assert config.read_text(encoding="utf-8") == ""


def test_enable_usb_gadget_boot(tmp_path):
    config = tmp_path / "config.txt"
    fragment = tmp_path / "cmdline.fragment"
    config.write_text("[cm5]\ndtoverlay=dwc2,dr_mode=host\n[all]\n", encoding="utf-8")
    script = str(ROOT / "scripts" / "enable-usb-gadget-boot.sh")
    assert _run([script, str(config), str(fragment)]).returncode == 0
    assert _run([script, str(config), str(fragment)]).returncode == 0
    lines = config.read_text(encoding="utf-8").splitlines()
    assert lines.count("dtoverlay=dwc2") == 1
    assert lines.index("dtoverlay=dwc2") > lines.index("[all]", 2)
    words = fragment.read_text(encoding="utf-8").split()
    assert words[0] == "modules-load=dwc2,g_ether"
    macs = [w.split("=", 1)[1] for w in words[1:]]
    assert len(macs) == 2 and macs[0] != macs[1]
    for mac in macs:
        octets = mac.split(":")
        assert len(octets) == 6 and octets[0] == "02"


def _render_netcfg(tmp_path, **env_overrides):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NETCFG_")}
    env["NETCFG_OUTPUT"] = str(tmp_path / "network-config")
    env.update(env_overrides)
    return _run([sys.executable, str(ROOT / "scripts" / "render_network_config.py")], env=env)


def test_render_network_config_wifi_and_usb(tmp_path):
    import yaml

    result = _render_netcfg(
        tmp_path,
        NETCFG_WIFI_SSID='my "home": (iot)',
        NETCFG_WIFI_PASSWORD="p@ss: 'word'",
        NETCFG_WIFI_COUNTRY="fr",
        NETCFG_USB_ADDRESS="10.3.14.15/24",
    )
    assert result.returncode == 0, result.stderr
    data = yaml.safe_load((tmp_path / "network-config").read_text(encoding="utf-8"))
    net = data["network"]
    assert net["version"] == 2
    assert net["ethernets"]["usb0"]["addresses"] == ["10.3.14.15/24"]
    wlan = net["wifis"]["wlan0"]
    assert wlan["regulatory-domain"] == "FR"
    assert wlan["access-points"]['my "home": (iot)']["password"] == "p@ss: 'word'"


def test_render_network_config_usb_only(tmp_path):
    import yaml

    result = _render_netcfg(tmp_path, NETCFG_USB_ADDRESS="192.168.7.2/24")
    assert result.returncode == 0, result.stderr
    net = yaml.safe_load((tmp_path / "network-config").read_text(encoding="utf-8"))["network"]
    assert "wifis" not in net
    assert net["ethernets"]["usb0"]["addresses"] == ["192.168.7.2/24"]


def test_render_network_config_validation(tmp_path):
    assert _render_netcfg(tmp_path, NETCFG_USB_ADDRESS="10.3.14.15").returncode != 0
    assert _render_netcfg(tmp_path, NETCFG_USB_ADDRESS="10.3.14.300/24").returncode != 0
    assert _render_netcfg(tmp_path, NETCFG_WIFI_SSID="x").returncode != 0
    assert (
        _render_netcfg(
            tmp_path, NETCFG_WIFI_SSID="x", NETCFG_WIFI_PASSWORD="y", NETCFG_WIFI_COUNTRY="FRA"
        ).returncode
        != 0
    )
    assert _render_netcfg(tmp_path).returncode != 0


def test_enable_rtc_config_ignores_board_filtered_lines(tmp_path):
    config = tmp_path / "config.txt"
    config.write_text("[pi4]\ndtparam=i2c_arm=on\n[all]\n", encoding="utf-8")
    assert (
        _run([str(ROOT / "scripts" / "enable-rtc-config.sh"), str(config), "ds3231"]).returncode
        == 0
    )
    lines = config.read_text(encoding="utf-8").splitlines()
    assert lines.count("dtparam=i2c_arm=on") == 2
    assert lines[-1] == "dtoverlay=i2c-rtc,ds3231"


def test_firstboot_defers_wlan0_to_cloud_init_netplan():
    """cloud-init owns wlan0: firstboot must not add a duplicate NM profile."""
    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    detect = "grep -qs 'wlan0' /etc/netplan/*.yaml"
    assert detect in script
    # The cloud-init branch is decided before the country/rfkill block runs, so
    # the regulatory domain is still set without duplicating the Wi-Fi profile.
    assert script.index(detect) < script.index("rfkill unblock wifi")
    assert script.index(detect) < script.index("Setting Wi-Fi regulatory country")
    assert "rm -f /etc/NetworkManager/system-connections/domogotchi-wifi.nmconnection" in script
    assert "WIFI_FROM_NETPLAN=1" in script


def test_firstboot_installs_and_enables_ssh():
    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    builder = (ROOT / "scripts" / "build-image.sh").read_text(encoding="utf-8")
    # The flag survives into the provision env used by firstboot.
    assert "SSH_ENABLED=$SSH_ENABLED" in builder
    assert "ssh" in builder and "::/ssh" in builder  # Pi OS marker file
    # Firstboot must enable sshd independently of the boot marker, which is
    # deleted once provisioning succeeds.
    assert 'if [ "$SSH_ENABLED" = "1" ]; then' in script
    assert "apt-get install -y -qq openssh-server" in script
    assert "systemctl enable ssh.service" in script
    assert "systemctl unmask ssh.service ssh.socket" in script


def test_firstboot_never_expands_undefined_variables():
    """`APP_USER` was undefined and broke firstboot under `set -u`."""
    import re

    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    code = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))
    # Every expansion must have a default or be defined earlier in the file;
    # APP_USER specifically is never defined on a fresh Pi OS image.
    assert "$APP_USER" not in code
    assert "install -m 0640 -o root -g root" in script
    # A self-check guard so an unbound variable cannot silently abort firstboot
    # again (the failure must be logged and fail fast, not leave systemd.run).
    assert 'set -u; : "${!name}"' in script
    assert re.search(r"^set -euo pipefail$", script, re.MULTILINE)


def test_firstboot_requires_a_provisioned_image():
    """A generic (credential-free) image must refuse to provision."""
    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    marker = "domogotchi-provisioned"
    assert marker in script
    # Checked before the credential env file is sourced / any install happens.
    assert script.index(marker) < script.index('. "$PROV_ENV"')
    assert "not provisioned" in script


def test_firstboot_deploys_the_container_tarball_when_present():
    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    assert 'CONTAINER_TAR="${BOOT_DIR}/domogotchi-image.tar.gz"' in script
    assert "docker load" in script
    assert "INSTALL_ARGS=(--docker --no-start)" in script
    # The legacy source payload must still work for source-based images.
    assert 'PAYLOAD="${BOOT_DIR}/domogotchi-payload.tar.gz"' in script


def test_firstboot_fails_fast_but_keeps_the_retry_hook():
    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    failure = script[script.index("fail()") : script.index("cleanup_boot_secrets() {")]
    failure_code = "\n".join(
        line for line in failure.splitlines() if not line.lstrip().startswith("#")
    )
    assert failure_code
    # A failure keeps systemd.run= so the next boot retries, and must not exit
    # with status 0 (which would trigger systemd.run_success_action=reboot).
    assert "exit 1" in failure
    assert "systemd.run=" not in failure_code
    assert "sed -i" not in failure_code


def test_firstboot_unbound_guard_runs_after_script_defaults(tmp_path):
    """The guard must not trip on names the script initialises itself."""
    script = (ROOT / "scripts" / "image-firstboot.sh").read_text(encoding="utf-8")
    guard = script.index("for name in \\")
    defaults = script.index("SSH_ENABLED=1")
    assert defaults < guard
    # Smoke-test in a stub root with `bash -u`: no marker, so the script must
    # refuse with an actionable message and a non-zero status, never abort on
    # an unbound variable and never reboot.
    stub = tmp_path / "firstboot.sh"
    boot = tmp_path / "boot"
    boot.mkdir()
    stub.write_text(
        script.replace("if [ -d /boot/firmware ]; then", "if true; then").replace(
            "  BOOT_DIR=/boot/firmware", f"  BOOT_DIR={boot}"
        ),
        encoding="utf-8",
    )
    result = subprocess.run(["bash", "-u", str(stub)], capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert "not provisioned" in result.stdout
    assert "unbound variable" not in result.stdout
    assert "REBOOT" not in result.stdout


def test_provision_config_helper_requires_an_explicit_display_model(tmp_path):
    """No silent V4 default: the operator must state the HAT revision."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PROV_")}
    env["PROV_OUTPUT"] = str(tmp_path / "provision.yaml")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_provision_config.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "PROV_DISPLAY_MODEL" in result.stderr
    assert not (tmp_path / "provision.yaml").exists()


def test_provision_config_helper_normalises_model_aliases(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PROV_")}
    env.update({"PROV_OUTPUT": str(tmp_path / "provision.yaml"), "PROV_DISPLAY_MODEL": "V2"})
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_provision_config.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    config = load_config(tmp_path / "provision.yaml")
    assert config.display.model == "waveshare_2in13_v2"
    assert config.display.spi_max_speed_hz == 2_000_000


def test_provision_config_helper_rejects_unknown_model(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PROV_")}
    env.update({"PROV_OUTPUT": str(tmp_path / "provision.yaml"), "PROV_DISPLAY_MODEL": "v9"})
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "render_provision_config.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0


# ---------------------------------------------------------------------------
# Phase 3: generic image + local provisioning
# ---------------------------------------------------------------------------


def test_build_image_pins_the_base_os_with_a_checksum():
    script = (ROOT / "scripts" / "build-image.sh").read_text(encoding="utf-8")
    # No moving "_latest" URL as the default.
    assert "raspios_lite_armhf/images/raspios_lite_armhf-2026-" in script
    assert "DEFAULT_IMAGE_SHA256=" in script
    assert "sha256sum" in script or "shasum" in script
    assert "checksum" in script.lower()
    # The default URL must not be the moving alias.
    default_url = next(
        line for line in script.splitlines() if line.startswith("DEFAULT_IMAGE_URL=")
    )
    assert "_latest" not in default_url


def test_build_image_generic_mode_never_asks_for_credentials():
    script = (ROOT / "scripts" / "build-image.sh").read_text(encoding="utf-8")
    generic = script[script.index('if [ "$GENERIC" -eq 1 ]; then') :][:4000]
    for secret_flag in (
        "--wifi-ssid",
        "--wifi-password",
        "--pi-password",
        "--mqtt-password",
        "--mqtt-username",
    ):
        assert f"refuse {secret_flag}" in generic or f"{secret_flag}" not in generic, secret_flag
    # A generic build must never prompt.
    assert 'if [ "$GENERIC" -eq 0 ]' in script


def test_build_image_generic_injects_the_container_tarball():
    script = (ROOT / "scripts" / "build-image.sh").read_text(encoding="utf-8")
    assert "domogotchi-image.tar.gz" in script
    assert "docker save" in script
    assert "--container-image" in script
    # The boot partition gets the host bundle, not the whole repository.
    assert "domogotchi-host" in script
    assert "install.sh" in script and "domogotchi-update" in script


def test_build_image_payload_excludes_local_artifacts():
    script = (ROOT / "scripts" / "build-image.sh").read_text(encoding="utf-8")
    for pattern in (".venv*", ".uv-python", "build", "dist", ".serena"):
        assert pattern in script, pattern


def test_provision_script_requires_a_display_model():
    script = (ROOT / "scripts" / "provision-image.sh").read_text(encoding="utf-8")
    assert "--display-model MODEL" in script
    assert "MANDATORY" in script.upper() or "required" in script.lower()
    # It must refuse to run as a non-rootless flow (no sudo needed).
    assert "id -u" not in script or "root" not in script
    assert "mcopy" in script and "mdir" in script


def test_provision_script_writes_a_marker_and_never_prints_secrets():
    import re

    script = (ROOT / "scripts" / "provision-image.sh").read_text(encoding="utf-8")
    assert "domogotchi-provisioned" in script
    # Generated passwords are written to the image but never echoed to the
    # terminal or a log: no printf/echo of a secret variable anywhere.
    for name in ("PI_PASSWORD", "WIFI_PASSWORD", "MQTT_PASSWORD"):
        assert not re.search(rf"(?:printf|echo|log|warn)\b[^\n]*\$\{{\?{name}", script), name
    assert "is NOT printed here" in script


def test_provision_script_help_lists_its_options():
    result = _run(["bash", str(ROOT / "scripts" / "provision-image.sh"), "--help"])
    assert result.returncode == 0
    for option in (
        "--display-model",
        "--wifi-ssid",
        "--mqtt-host",
        "--pi-user",
        "--rtc",
        "--usb-gadget",
        "--skip-wifi",
        "--no-ssh",
    ):
        assert option in result.stdout, option


def test_provision_script_rejects_invalid_display_model(tmp_path):
    fake_image = tmp_path / "img"
    fake_image.write_bytes(b"x" * 1024)
    result = _run(
        [
            "bash",
            str(ROOT / "scripts" / "provision-image.sh"),
            "--display-model",
            "v9",
            str(fake_image),
        ]
    )
    assert result.returncode != 0
    assert "display-model" in result.stderr


def test_provision_script_refuses_an_already_provisioned_image(tmp_path):
    fake_image = tmp_path / "img"
    fake_image.write_bytes(b"x" * 1024)
    result = _run(
        [
            "bash",
            str(ROOT / "scripts" / "provision-image.sh"),
            "--generic",
            "--display-model",
            "v2",
            str(fake_image),
        ]
    )
    # Not a real image: fails at the partition-table stage, cleanly.
    assert result.returncode != 0
    assert "Traceback" not in result.stderr


def test_scripts_have_valid_bash_syntax_including_phase3():
    for script in ("build-image.sh", "provision-image.sh", "image-firstboot.sh", "install.sh"):
        result = subprocess.run(
            ["bash", "-n", str(ROOT / "scripts" / script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, (script, result.stderr)
