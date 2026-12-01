"""Optional battery/UPS providers.  All hardware access is lazy and optional."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol

from domogotchi.config.model import BatteryConfig
from domogotchi.utils import clamp, coerce_float

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class BatteryStatus:
    percent: Optional[int] = None
    charging: Optional[bool] = None
    voltage: Optional[float] = None
    source: str = "unknown"


class BatteryProvider(Protocol):
    def read(self) -> Optional[BatteryStatus]: ...


class NullBattery:
    def read(self) -> Optional[BatteryStatus]:
        return None


class MockBattery:
    """Deterministic simulator battery, controlled by the local preview."""

    def __init__(self, percent: int = 87, charging: bool = False):
        self.percent = percent
        self.charging = charging
        self.voltage = 3.9

    def set(self, percent: int, charging: bool, voltage: Optional[float] = None) -> None:
        self.percent = int(clamp(percent, 0, 100))
        self.charging = bool(charging)
        if voltage is not None:
            self.voltage = float(voltage)

    def read(self) -> Optional[BatteryStatus]:
        return BatteryStatus(
            percent=self.percent,
            charging=self.charging,
            voltage=self.voltage,
            source="mock",
        )


class SysfsBattery:
    """Generic sysfs/capacity provider for UPS HATs that expose plain files."""

    def __init__(self, config: BatteryConfig):
        self.config = config

    def read(self) -> Optional[BatteryStatus]:
        sysfs = self.config.sysfs
        percent = _read_int(sysfs.capacity_file) if sysfs.capacity_file else None
        voltage = _read_voltage(sysfs.voltage_file) if sysfs.voltage_file else None
        charging = _read_charging(sysfs.status_file) if sysfs.status_file else None
        if percent is None and voltage is not None:
            percent = _voltage_to_percent(
                voltage, self.config.ina219.min_voltage, self.config.ina219.max_voltage
            )
        if percent is None and charging is None and voltage is None:
            return None
        return BatteryStatus(
            percent=percent,
            charging=charging,
            voltage=voltage,
            source="sysfs",
        )


class Ina219Battery:
    """Minimal INA219 UPS provider (common on Waveshare/PiSugar-style HATs).

    This path is optional and has not been validated against physical hardware;
    it is documented as experimental.  Configuration supplies the voltage range
    used to estimate a percentage.
    """

    def __init__(self, config: BatteryConfig):
        self.config = config
        self._bus = None

    def read(self) -> Optional[BatteryStatus]:
        try:
            from smbus2 import SMBus  # type: ignore
        except ImportError:
            LOG.debug("smbus2 is not installed; INA219 battery unavailable")
            return None
        try:
            if self._bus is None:
                self._bus = SMBus(self.config.ina219.bus)
            bus = self._bus
            address = self.config.ina219.address
            # Configuration: 32V range, gain /8, 12-bit ADC both channels.
            _write_register(bus, address, 0x00, 0x399F)
            bus_voltage_raw = _read_register(bus, address, 0x02)
            shunt_raw = _read_register(bus, address, 0x01)
            bus_voltage = (bus_voltage_raw >> 3) * 0.004
            shunt_voltage = _signed16(shunt_raw) * 0.00001
            current_ma = (shunt_voltage / max(0.001, self.config.ina219.shunt_ohms)) * 1000.0
            charging = current_ma > 15.0
            percent = _voltage_to_percent(
                bus_voltage, self.config.ina219.min_voltage, self.config.ina219.max_voltage
            )
            return BatteryStatus(
                percent=percent,
                charging=charging,
                voltage=round(bus_voltage, 3),
                source="ina219",
            )
        except (OSError, ValueError, IndexError) as exc:
            LOG.debug("INA219 read failed: %s", exc)
            return None


def make_battery(config: BatteryConfig) -> BatteryProvider:
    provider = config.provider
    if provider == "sysfs":
        return SysfsBattery(config)
    if provider == "ina219":
        return Ina219Battery(config)
    if provider == "mock":
        return MockBattery()
    return NullBattery()


def _read_int(path: Optional[str]) -> Optional[int]:
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
        value = int(float(text))
    except (OSError, ValueError):
        return None
    return int(clamp(value, 0, 100))


def _read_voltage(path: Optional[str]) -> Optional[float]:
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
        value = float(text)
    except (OSError, ValueError):
        return None
    # Sysfs voltages are usually microvolts or millivolts.
    if value > 100000:
        value /= 1_000_000.0
    elif value > 100:
        value /= 1000.0
    return value


def _read_charging(path: Optional[str]) -> Optional[bool]:
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8").strip().lower()
    except OSError:
        return None
    if text in {"charging", "full", "on", "1", "true", "power_supply"}:
        return True
    if text in {"discharging", "off", "0", "false", "battery"}:
        return False
    return None


def _voltage_to_percent(voltage: float, minimum: float, maximum: float) -> int:
    if maximum <= minimum:
        return 0
    return int(round(clamp((voltage - minimum) / (maximum - minimum) * 100.0, 0.0, 100.0)))


def _write_register(bus, address: int, register: int, value: int) -> None:
    bus.write_i2c_block_data(address, register, [(value >> 8) & 0xFF, value & 0xFF])


def _read_register(bus, address: int, register: int) -> int:
    data = bus.read_i2c_block_data(address, register, 2)
    return (data[0] << 8) | data[1]


def _signed16(value: int) -> int:
    return value - 0x10000 if value >= 0x8000 else value


def battery_to_dict(status: Optional[BatteryStatus]) -> dict:
    if status is None:
        return {"percent": None, "charging": None, "voltage": None, "source": None}
    return {
        "percent": status.percent,
        "charging": status.charging,
        "voltage": status.voltage,
        "source": status.source,
    }


def parse_battery_payload(payload: dict) -> Optional[BatteryStatus]:
    """Simulator helper to inject battery values."""
    percent = coerce_float(payload.get("percent"))
    charging = payload.get("charging")
    voltage = coerce_float(payload.get("voltage"))
    return BatteryStatus(
        percent=int(clamp(percent, 0, 100)) if percent is not None else None,
        charging=bool(charging) if charging is not None else None,
        voltage=voltage,
        source="simulated",
    )
