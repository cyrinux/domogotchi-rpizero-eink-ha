"""Diagnostics used by ``domogotchi doctor``; never prints secrets."""

from __future__ import annotations

import importlib.metadata
import os
import socket
import sys
from dataclasses import dataclass
from pathlib import Path

from domogotchi.characters.registry import CharacterRegistry
from domogotchi.config.model import Config
from domogotchi.hardware.models import resolve_display_model
from domogotchi.hardware.waveshare import describe_pin_factory
from domogotchi.i18n import Translator
from domogotchi.utils import local_timezone

# gpiozero/lgpio write small notification pipes (".lgd-nfy*") into $LG_WD, so
# the service's working directory must be writable.  The systemd unit and the
# container set LG_WD=/run/domogotchi.
LGPIO_WORKING_DIR = Path("/run/domogotchi")
GPIO_CHIP_PATHS = (Path("/dev/gpiochip0"), Path("/dev/gpiomem"), Path("/dev/mem"))


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str

    @property
    def ok(self) -> bool:
        return self.status == "OK"

    @property
    def failed(self) -> bool:
        return self.status == "FAIL"


def run_diagnostics(config: Config, *, check_mqtt: bool = True) -> list[Check]:
    checks: list[Check] = []
    version = sys.version_info
    checks.append(
        Check(
            "Python",
            "OK" if version >= (3, 9) else "FAIL",
            f"{version.major}.{version.minor}.{version.micro} (requires >= 3.9)",
        )
    )
    for package in ("Pillow", "paho-mqtt", "PyYAML"):
        try:
            installed = importlib.metadata.version(package)
            checks.append(Check(f"Python package {package}", "OK", installed))
        except importlib.metadata.PackageNotFoundError:
            checks.append(Check(f"Python package {package}", "FAIL", "not installed"))

    info = resolve_display_model(config.display.model)
    checks.append(Check("Display model", "OK", f"{info.label} ({info.width}x{info.height})"))
    if info.driver == "waveshare":
        checks.extend(_check_waveshare(config))
    else:
        checks.append(Check("Display backend", "OK", "simulator (no SPI/GPIO required)"))

    checks.append(_check_state_path(config))
    checks.append(_check_locale(config))
    checks.append(_check_characters(config))
    checks.append(_check_battery(config))
    if config.buttons:
        checks.append(_check_gpio())
    checks.append(_check_timezone(config))
    if check_mqtt:
        checks.append(_check_mqtt(config))
    return checks


def _check_waveshare(config: Config) -> list[Check]:
    checks: list[Check] = []
    for module_name, label in (("spidev", "spidev"), ("gpiozero", "gpiozero")):
        try:
            __import__(module_name)
            checks.append(Check(f"Hardware dependency {label}", "OK", "importable"))
        except ImportError as exc:
            checks.append(
                Check(
                    f"Hardware dependency {label}",
                    "FAIL",
                    f"missing ({exc}); install python3-spidev/python3-gpiozero",
                )
            )
    device = f"/dev/spidev{config.display.spi_bus}.{config.display.spi_device}"
    spi_detail = f"{device} at {config.display.effective_spi_speed_hz} Hz"
    if Path(device).exists():
        checks.append(Check("SPI device", "OK", spi_detail))
    else:
        checks.append(
            Check("SPI device", "FAIL", f"{spi_detail}; not found, enable SPI in raspi-config")
        )
    checks.append(_check_gpiochip())
    checks.append(_check_pin_factory())
    checks.append(_check_lgpio_workdir())
    groups = set(os.getgroups())
    try:
        import grp

        group_names = {grp.getgrgid(group).gr_name for group in groups}
    except (ImportError, KeyError):
        group_names = set()
    if group_names & {"gpio", "spi"}:
        checks.append(
            Check("Hardware groups", "OK", ", ".join(sorted(group_names & {"gpio", "spi"})))
        )
    else:
        checks.append(
            Check(
                "Hardware groups",
                "WARN",
                "service account should be in gpio/spi groups (install script does this)",
            )
        )
    return checks


def _check_gpiochip() -> Check:
    """Check that this process can open a GPIO character device.

    `ProtectClock=true` (or a container without `--device /dev/gpiochip0`)
    closes these devices to the service even when it is in the gpio group.
    """
    existing = [path for path in GPIO_CHIP_PATHS if path.exists()]
    if not existing:
        return Check(
            "GPIO chip", "WARN", "no /dev/gpiochip0, /dev/gpiomem or /dev/mem on this host"
        )
    for path in existing:
        if os.access(path, os.R_OK | os.W_OK):
            return Check("GPIO chip", "OK", f"{path} is readable/writable")
    return Check(
        "GPIO chip",
        "WARN",
        f"{existing[0]} exists but is not accessible to this process "
        "(group ownership, ProtectClock/PrivateDevices in the unit, or a missing "
        "container --device)",
    )


def _check_pin_factory() -> Check:
    """Report the gpiozero pin factory and how it was selected."""
    override = os.environ.get("GPIOZERO_PIN_FACTORY")
    try:
        __import__("gpiozero")
    except ImportError:
        return Check("Pin factory", "FAIL", "gpiozero is not installed")
    factory = describe_pin_factory()
    detail = f"{factory}" + (f" (GPIOZERO_PIN_FACTORY={override})" if override else "")
    if os.environ.get("LG_WD") is None:
        detail += "; LG_WD is unset, so lgpio falls back to its default directory"
    return Check("Pin factory", "OK", detail)


def _check_lgpio_workdir() -> Check:
    """lgpio needs a writable working directory for its notification pipes."""
    path = Path(os.environ.get("LG_WD") or LGPIO_WORKING_DIR)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return Check("lgpio working directory", "WARN", f"cannot create {path}: {exc}")
    if os.access(path, os.W_OK):
        return Check("lgpio working directory", "OK", str(path))
    return Check(
        "lgpio working directory",
        "WARN",
        f"{path} is not writable; set LG_WD to a writable directory (RuntimeDirectory)",
    )


def _check_state_path(config: Config) -> Check:
    path = config.state_file
    if path is None:
        return Check("Runtime state", "OK", "disabled by persist_runtime=false")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return Check("Runtime state", "WARN", f"cannot create {path.parent}: {exc}")
    if os.access(path.parent, os.W_OK):
        return Check("Runtime state", "OK", str(path))
    return Check("Runtime state", "WARN", f"{path.parent} is not writable by this user")


def _check_locale(config: Config) -> Check:
    try:
        translator = Translator(config.device.language)
        translator.validate()
        return Check("Language", "OK", config.device.language)
    except ValueError as exc:
        return Check("Language", "FAIL", str(exc))


def _check_characters(config: Config) -> Check:
    try:
        registry = CharacterRegistry.from_config(config)
        return Check("Character packs", "OK", f"{len(registry.ids())}: {', '.join(registry.ids())}")
    except ValueError as exc:
        return Check("Character packs", "FAIL", str(exc))


def _check_battery(config: Config) -> Check:
    provider = config.battery.provider
    if provider == "none":
        return Check("Battery", "OK", "disabled")
    if provider == "ina219":
        try:
            __import__("smbus2")
        except ImportError:
            return Check("Battery", "FAIL", "smbus2 missing; install domogotchi[ina219]")
        return Check("Battery", "OK", "INA219 provider (experimental)")
    if provider == "sysfs":
        paths = [
            config.battery.sysfs.capacity_file,
            config.battery.sysfs.voltage_file,
            config.battery.sysfs.status_file,
        ]
        existing = [path for path in paths if path and Path(path).exists()]
        if not existing:
            return Check("Battery", "WARN", "no configured sysfs battery files exist")
        return Check("Battery", "OK", f"{len(existing)} sysfs file(s)")
    return Check("Battery", "OK", provider)


def _check_gpio() -> Check:
    try:
        __import__("RPi.GPIO")
        return Check("GPIO buttons", "OK", "RPi.GPIO importable")
    except ImportError:
        return Check("GPIO buttons", "WARN", "RPi.GPIO not installed; buttons will be disabled")


def _check_timezone(config: Config) -> Check:
    try:
        zone = local_timezone(config.device.timezone)
        return Check("Time zone", "OK", str(zone))
    except Exception as exc:
        return Check("Time zone", "WARN", str(exc))


def _check_mqtt(config: Config) -> Check:
    if not config.mqtt.enabled:
        return Check("MQTT", "OK", "disabled by configuration")
    try:
        infos = socket.getaddrinfo(
            config.mqtt.host,
            config.mqtt.port,
            proto=socket.IPPROTO_TCP,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        return Check("MQTT", "FAIL", f"cannot resolve {config.mqtt.host}: {exc}")
    if not infos:
        return Check("MQTT", "FAIL", f"no address for {config.mqtt.host}")
    family, socktype, proto, _, address = infos[0]
    try:
        with socket.socket(family, socktype, proto) as sock:
            sock.settimeout(3.0)
            sock.connect(address)
        return Check("MQTT", "OK", f"{config.mqtt.host}:{config.mqtt.port} reachable")
    except OSError as exc:
        return Check(
            "MQTT", "FAIL", f"cannot connect to {config.mqtt.host}:{config.mqtt.port}: {exc}"
        )
