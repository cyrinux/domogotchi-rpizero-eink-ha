"""Pure telemetry snapshot shared by rendering, MQTT and the simulator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional


@dataclass(frozen=True)
class TelemetrySnapshot:
    wifi_rssi: Optional[int] = None
    uptime_s: Optional[float] = None
    cpu_temp_c: Optional[float] = None
    battery_percent: Optional[int] = None
    charging: Optional[bool] = None
    version: str = "0.0.0"
    captured_at: Optional[datetime] = None
    hostname: Optional[str] = None

    @property
    def battery_supported(self) -> bool:
        return self.battery_percent is not None or self.charging is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "wifi_rssi": self.wifi_rssi,
            "uptime_s": int(self.uptime_s) if self.uptime_s is not None else None,
            "cpu_temp_c": round(self.cpu_temp_c, 1) if self.cpu_temp_c is not None else None,
            "battery_percent": self.battery_percent,
            "charging": self.charging,
            "version": self.version,
            "hostname": self.hostname,
            "captured_at": self.captured_at.isoformat() if self.captured_at else None,
        }
