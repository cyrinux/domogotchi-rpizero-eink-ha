"""Static checks on the systemd units (no systemd required)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNIT_DIR = ROOT / "systemd"


def read_unit(name: str) -> str:
    return (UNIT_DIR / name).read_text(encoding="utf-8")


def _directives(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if not line.lstrip().startswith("#")]


def test_native_unit_keeps_gpio_devices_open():
    directives = _directives(read_unit("domogotchi.service"))
    # ProtectClock implies DeviceAllow=char-rtc r and closes spidev/gpiochip to
    # the service; that is what left the panel blank on the device.
    assert not any(line.startswith(("ProtectClock=", "PrivateDevices=")) for line in directives)
    assert not any(line.startswith("DeviceAllow=") for line in directives)


def test_native_unit_sets_lgpio_environment_and_groups():
    text = read_unit("domogotchi.service")
    assert "Environment=GPIOZERO_PIN_FACTORY=lgpio" in text
    assert "Environment=LG_WD=/run/domogotchi" in text
    assert "RuntimeDirectory=domogotchi" in text
    read_write = next(line for line in _directives(text) if line.startswith("ReadWritePaths="))
    assert "/run/domogotchi" in read_write
    assert "SupplementaryGroups=gpio spi i2c" in text
    assert "User=domogotchi" in text


def test_docker_unit_uses_the_documented_run_contract():
    text = read_unit("domogotchi-docker.service")
    for fragment in (
        "docker run --rm --name domogotchi",
        "--network host",
        "--device /dev/spidev0.0",
        "--device /dev/gpiochip0",
        "--device /dev/gpiomem",
        "--device /dev/i2c-1",
        "--cap-drop ALL",
        "--security-opt no-new-privileges",
        "--read-only",
        "--tmpfs /run/domogotchi",
        "-e LG_WD=/run/domogotchi",
        "-e GPIOZERO_PIN_FACTORY=lgpio",
        "-v /etc/domogotchi:/etc/domogotchi:ro",
        "-v /var/lib/domogotchi:/var/lib/domogotchi",
        "--env-file /etc/domogotchi/secrets.env",
        "${IMAGE}:${TAG}",
    ):
        assert fragment in text, fragment


def test_docker_unit_is_restartable_and_does_not_conflict_with_native():
    text = read_unit("domogotchi-docker.service")
    assert "Restart=always" in text
    assert "ExecStop=/usr/bin/docker stop --time 20 domogotchi" in text
    # The native unit and the container unit must never run at the same time.
    assert "Conflicts=domogotchi.service" in text
    assert "EnvironmentFile=-/etc/domogotchi/container.env" in text


def test_update_units_exist():
    service = read_unit("domogotchi-update.service")
    assert "domogotchi-update" in service.split("ExecStart=")[1].splitlines()[0]
    assert "Type=oneshot" in service
    timer = read_unit("domogotchi-update.timer")
    assert "OnCalendar=daily" in timer
    assert "Unit=domogotchi-update.service" in timer
