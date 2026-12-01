"""Host telemetry for Wi-Fi, CPU temperature, uptime and battery."""

from __future__ import annotations

import logging
import os
import socket
from datetime import datetime
from pathlib import Path
from typing import Optional

from domogotchi import __version__
from domogotchi.config.model import Config
from domogotchi.domain.telemetry import TelemetrySnapshot
from domogotchi.hardware.battery import BatteryProvider, BatteryStatus, make_battery
from domogotchi.utils import coerce_float

LOG = logging.getLogger(__name__)


class TelemetryCollector:
    def __init__(self, config: Config, battery: Optional[BatteryProvider] = None):
        self.config = config
        self.battery = battery if battery is not None else make_battery(config.battery)
        self._started_at = datetime.now().astimezone()

    def collect(
        self, now: Optional[datetime] = None, battery: Optional[BatteryStatus] = None
    ) -> TelemetrySnapshot:
        now = now or datetime.now().astimezone()
        status = battery if battery is not None else self._safe_battery()
        return TelemetrySnapshot(
            wifi_rssi=read_wifi_rssi(),
            uptime_s=read_uptime(),
            cpu_temp_c=read_cpu_temperature(),
            battery_percent=status.percent if status else None,
            charging=status.charging if status else None,
            version=__version__,
            captured_at=now,
            hostname=socket.gethostname(),
        )

    def _safe_battery(self) -> Optional[BatteryStatus]:
        try:
            return self.battery.read()
        except Exception:
            LOG.exception("battery provider failed")
            return None


def read_wifi_rssi(interface: Optional[str] = None) -> Optional[int]:
    path = Path("/proc/net/wireless")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines[2:]:
        parts = line.replace(":", " ").split()
        if len(parts) < 4:
            continue
        if interface and parts[0] != interface:
            continue
        try:
            value = int(float(parts[3].rstrip(".")))
        except ValueError:
            continue
        # Linux reports dBm; sanity check against common Wi-Fi ranges.
        if -120 <= value <= 0:
            return value
    return None


def read_uptime() -> Optional[float]:
    try:
        text = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
        return float(text)
    except (OSError, ValueError, IndexError):
        return None


def read_cpu_temperature() -> Optional[float]:
    candidates = [
        "/sys/class/thermal/thermal_zone0/temp",
        "/sys/class/hwmon/hwmon0/temp1_input",
    ]
    for candidate in candidates:
        try:
            raw = Path(candidate).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        value = coerce_float(raw)
        if value is None:
            continue
        if value > 1000:
            value /= 1000.0
        if -20 <= value <= 150:
            return round(value, 1)
    return None


def read_load_average() -> Optional[float]:
    try:
        return os.getloadavg()[0]
    except (OSError, AttributeError):
        return None
