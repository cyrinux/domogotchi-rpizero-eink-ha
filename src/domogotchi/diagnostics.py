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
from domogotchi.i18n import Translator
from domogotchi.utils import local_timezone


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
    if Path(device).exists():
        checks.append(Check("SPI device", "OK", device))
    else:
        checks.append(
            Check("SPI device", "FAIL", f"{device} not found; enable SPI in raspi-config")
        )
    gpio_access = any(Path(path).exists() for path in ("/dev/gpiomem", "/dev/mem"))
    checks.append(
        Check(
            "GPIO access",
            "OK" if gpio_access else "WARN",
            "/dev/gpiomem" if gpio_access else "no GPIO device",
        )
    )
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
