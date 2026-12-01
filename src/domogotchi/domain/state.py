"""Immutable structured home state received over MQTT."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional

from domogotchi.utils import (
    coerce_float,
    normalize_bool,
    normalize_key,
    parse_datetime,
)

# Common aliases so users do not have to rename every Home Assistant entity.
SENSOR_ALIASES: dict[str, tuple[str, ...]] = {
    "temperature": ("temperature", "indoor_temperature", "temp", "room_temperature"),
    "humidity": ("humidity", "indoor_humidity", "relative_humidity"),
    "co2": ("co2", "co2_ppm", "carbon_dioxide"),
    "pm25": ("pm25", "pm2_5", "particulate_matter"),
    "noise": ("noise", "sound_level", "decibels", "noise_level"),
    "illuminance": ("illuminance", "lux", "light_level"),
    "power": ("power", "current_power", "power_usage", "energy_power"),
    "energy": ("energy", "energy_today", "daily_energy"),
    "water_leak": ("water_leak", "leak", "water_leak_detected", "moisture"),
    "smoke": ("smoke", "smoke_detected", "smoke_alarm"),
    "window_open": ("window_open", "window", "window_contact"),
    "door_open": ("door_open", "door", "door_contact"),
    "motion": ("motion", "occupancy", "motion_detected"),
    "vacuum": ("vacuum", "robot_vacuum", "vacuum_state"),
    "dishwasher": ("dishwasher", "dishwasher_state"),
    "washing_machine": ("washing_machine", "washer", "washing_machine_state"),
    "plant_moisture": ("plant_moisture", "soil_moisture", "plant_water"),
    "battery": ("battery", "battery_level"),
}

MISSING_STATES = {"missing", "unavailable", "unknown", "none", "null", ""}
VALID_STATES = {"ok", "missing", "unavailable", "unknown"}


class HomeStateError(ValueError):
    """Raised when a home state payload is structurally invalid."""


@dataclass(frozen=True)
class SensorReading:
    key: str
    value: Any = None
    unit: Optional[str] = None
    state: str = "ok"
    updated_at: Optional[datetime] = None
    attributes: Mapping[str, Any] = field(default_factory=dict)

    @property
    def available(self) -> bool:
        return self.state == "ok" and self.value is not None

    @property
    def numeric(self) -> Optional[float]:
        return coerce_float(self.value) if self.available else None

    @property
    def boolean(self) -> Optional[bool]:
        return normalize_bool(self.value) if self.available else None

    @property
    def text(self) -> Optional[str]:
        if not self.available:
            return None
        return str(self.value)

    @classmethod
    def from_payload(cls, key: str, payload: Any) -> SensorReading:
        normalized = normalize_key(key)
        if isinstance(payload, Mapping):
            value = payload.get("value", payload.get("state"))
            raw_state = payload.get("state")
            if raw_state is None:
                state = "ok" if value is not None else "missing"
            else:
                state = normalize_key(raw_state)
                if state not in VALID_STATES:
                    if normalize_bool(raw_state) is not None or coerce_float(raw_state) is not None:
                        # A binary/numeric state field is itself the value.
                        value = raw_state if value is None else value
                        state = "ok" if value is not None else "missing"
                    else:
                        state = "unknown"
            if value is None and state == "ok":
                state = "missing"
            return cls(
                key=normalized,
                value=value,
                unit=payload.get("unit"),
                state=state,
                updated_at=parse_datetime(payload.get("updated_at")),
                attributes={
                    normalize_key(k): v
                    for k, v in payload.items()
                    if normalize_key(k) not in {"value", "state", "unit", "updated_at"}
                },
            )
        if payload is None:
            return cls(key=normalized, value=None, state="missing")
        if isinstance(payload, str) and normalize_key(payload) in MISSING_STATES:
            return cls(key=normalized, value=None, state="unavailable")
        return cls(key=normalized, value=payload, state="ok")


@dataclass(frozen=True)
class HomeState:
    sensors: Mapping[str, SensorReading] = field(default_factory=dict)
    presence: Optional[str] = None
    people_home: Optional[int] = None
    activities: Mapping[str, str] = field(default_factory=dict)
    tasks: Mapping[str, str] = field(default_factory=dict)
    security: Mapping[str, Any] = field(default_factory=dict)
    energy: Mapping[str, float] = field(default_factory=dict)
    weather: Mapping[str, Any] = field(default_factory=dict)
    updated_at: Optional[datetime] = None
    received_at: Optional[datetime] = None
    device_availability: Mapping[str, bool] = field(default_factory=dict)
    raw: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def empty(cls, received_at: Optional[datetime] = None) -> HomeState:
        return cls(received_at=received_at)

    @classmethod
    def from_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        received_at: Optional[datetime] = None,
        max_future_skew: float = 120.0,
    ) -> HomeState:
        if not isinstance(payload, Mapping):
            raise HomeStateError("home state payload must be a JSON object")

        payload_timestamp = parse_datetime(payload.get("timestamp"))
        if payload_timestamp is not None and received_at is not None:
            future = (payload_timestamp - received_at).total_seconds()
            if future > max_future_skew:
                raise HomeStateError(
                    f"home state timestamp is {int(future)}s in the future "
                    f"(max {int(max_future_skew)}s); check the clock"
                )

        raw_sensors = payload.get("sensors", {})
        if raw_sensors is None:
            raw_sensors = {}
        if not isinstance(raw_sensors, Mapping):
            raise HomeStateError("'sensors' must be an object of sensor readings")

        sensors: dict[str, SensorReading] = {}
        for key, value in raw_sensors.items():
            sensors[normalize_key(key)] = SensorReading.from_payload(key, value)

        presence = payload.get("presence")
        if presence is None:
            presence = payload.get("occupancy")
        if isinstance(presence, bool):
            presence = "home" if presence else "away"
        elif presence is not None:
            presence = normalize_key(presence)
            if presence in {"true", "detected"}:
                presence = "home"
            elif presence in {"false", "clear"}:
                presence = "away"

        people_home = payload.get("people_home")
        if people_home is None:
            people_home = payload.get("occupants")
        if people_home is not None:
            number = coerce_float(people_home)
            people_home = int(number) if number is not None else None

        activities = {
            normalize_key(key): normalize_key(value) if isinstance(value, str) else value
            for key, value in _mapping(payload.get("activities"), "activities").items()
        }
        tasks = {
            normalize_key(key): normalize_key(value) if isinstance(value, str) else value
            for key, value in _mapping(payload.get("tasks"), "tasks").items()
        }
        security = {
            normalize_key(key): value
            for key, value in _mapping(payload.get("security"), "security").items()
        }
        energy = {
            normalize_key(key): coerce_float(value)
            for key, value in _mapping(payload.get("energy"), "energy").items()
        }
        energy = {key: value for key, value in energy.items() if value is not None}
        weather = {
            normalize_key(key): value
            for key, value in _mapping(payload.get("weather"), "weather").items()
        }
        device_availability = {}
        for key, value in _mapping(payload.get("devices"), "devices").items():
            normalized = normalize_key(key)
            if isinstance(value, Mapping):
                value = value.get("available", value.get("state", True))
            parsed = normalize_bool(value)
            if parsed is not None:
                device_availability[normalized] = parsed

        return cls(
            sensors=sensors,
            presence=presence,
            people_home=people_home,
            activities=activities,
            tasks=tasks,
            security=security,
            energy=energy,
            weather=weather,
            updated_at=payload_timestamp or received_at,
            received_at=received_at,
            device_availability=device_availability,
            raw=dict(payload),
        )

    def age_seconds(self, now: datetime) -> Optional[float]:
        moment = self.updated_at or self.received_at
        if moment is None:
            return None
        return max(0.0, (now - moment).total_seconds())

    def is_stale(self, now: datetime, stale_after: float) -> bool:
        age = self.age_seconds(now)
        return age is None or age > stale_after

    def reading(self, key: str) -> SensorReading:
        normalized = normalize_key(key)
        if normalized in self.sensors:
            return self.sensors[normalized]

        if normalized == "presence":
            if self.presence is None:
                return SensorReading("presence", state="missing")
            return SensorReading("presence", self.presence)
        if normalized == "people_home":
            if self.people_home is None:
                return SensorReading("people_home", state="missing")
            return SensorReading("people_home", self.people_home)
        if normalized in self.activities:
            return SensorReading(normalized, self.activities[normalized])
        if normalized in self.tasks:
            return SensorReading(normalized, self.tasks[normalized])
        if normalized in self.security:
            return SensorReading(normalized, self.security[normalized])
        if normalized in self.energy:
            return SensorReading(normalized, self.energy[normalized])
        if normalized in self.weather:
            return SensorReading(normalized, self.weather[normalized])
        if normalized.startswith("weather_"):
            leaf = normalized[len("weather_") :]
            if leaf in self.weather:
                return SensorReading(normalized, self.weather[leaf])
        if normalized == "weather":
            return SensorReading("weather", self.weather.get("condition"))

        for alias in SENSOR_ALIASES.get(normalized, ()):
            if alias in self.sensors and self.sensors[alias].available:
                return self.sensors[alias]
            if alias in self.activities:
                return SensorReading(alias, self.activities[alias])
            if alias in self.tasks:
                return SensorReading(alias, self.tasks[alias])
            if alias in self.security:
                return SensorReading(alias, self.security[alias])
            if alias == "presence" and self.presence:
                return SensorReading(alias, self.presence)

        return SensorReading(normalized, state="missing")

    def numeric(self, key: str) -> Optional[float]:
        return self.reading(key).numeric

    def boolean(self, key: str) -> Optional[bool]:
        return self.reading(key).boolean

    def text(self, key: str) -> Optional[str]:
        return self.reading(key).text

    def available_sensor_count(self) -> int:
        return sum(1 for reading in self.sensors.values() if reading.available)

    def known_device_ratio(self) -> Optional[float]:
        if not self.device_availability:
            return None
        available = sum(1 for value in self.device_availability.values() if value)
        return available / len(self.device_availability)

    def to_dict(self, *, compact: bool = False) -> dict[str, Any]:
        sensors = {}
        for reading in self.sensors.values():
            sensors[reading.key] = {
                "value": reading.value,
                "state": reading.state,
                "unit": reading.unit,
                "updated_at": reading.updated_at.isoformat() if reading.updated_at else None,
            }
        if compact:
            return {
                "timestamp": self.updated_at.isoformat() if self.updated_at else None,
                "sensors": sensors,
                "presence": self.presence,
                "activities": dict(self.activities),
            }
        return {
            "timestamp": self.updated_at.isoformat() if self.updated_at else None,
            "received_at": self.received_at.isoformat() if self.received_at else None,
            "sensors": sensors,
            "presence": self.presence,
            "people_home": self.people_home,
            "activities": dict(self.activities),
            "tasks": dict(self.tasks),
            "security": dict(self.security),
            "energy": dict(self.energy),
            "weather": dict(self.weather),
            "devices": dict(self.device_availability),
        }


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise HomeStateError(f"'{name}' must be an object")
    return value
