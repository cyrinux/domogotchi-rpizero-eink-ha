"""Playful home health score.

This is explicitly an indicator, not a medical or safety assessment.  Missing
data is reported as insufficient data; it is never treated as healthy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from domogotchi.config.model import HealthConfig
from domogotchi.domain.state import HomeState
from domogotchi.health.categories import (
    DEFAULT_HEALTH_THRESHOLDS,
    DEFAULT_HEALTH_WEIGHTS,
    HEALTH_CATEGORIES,
)
from domogotchi.utils import clamp


@dataclass(frozen=True)
class CategoryResult:
    name: str
    score: Optional[float]
    weight: float
    detail: str = ""
    missing: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return self.score is not None and self.weight > 0


@dataclass(frozen=True)
class HealthResult:
    score: Optional[float]
    status: str
    categories: Mapping[str, CategoryResult] = field(default_factory=dict)
    missing: tuple[str, ...] = ()
    max_score: int = 100

    @property
    def sufficient(self) -> bool:
        return self.status == "ok" and self.score is not None

    @property
    def display_score(self) -> str:
        return f"{int(round(self.score))}" if self.score is not None else "--"

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": int(round(self.score)) if self.score is not None else None,
            "status": self.status,
            "categories": {
                name: {
                    "score": int(round(result.score)) if result.score is not None else None,
                    "weight": result.weight,
                    "detail": result.detail,
                }
                for name, result in self.categories.items()
            },
            "missing": list(self.missing),
        }


class HealthScorer:
    def __init__(self, config: Optional[HealthConfig] = None):
        self.config = config or HealthConfig()

    def score(self, state: HomeState) -> HealthResult:
        categories: dict[str, CategoryResult] = {}
        for name in HEALTH_CATEGORIES:
            weight = float(self.config.weights.get(name, DEFAULT_HEALTH_WEIGHTS.get(name, 0.0)))
            if name in self.config.disabled or weight <= 0 or not self.config.enabled:
                categories[name] = CategoryResult(name, None, 0.0, "disabled")
                continue
            thresholds = dict(DEFAULT_HEALTH_THRESHOLDS.get(name, {}))
            thresholds.update(self.config.thresholds.get(name, {}))
            score, detail, missing = _CATEGORY_FUNCTIONS[name](state, thresholds)
            categories[name] = CategoryResult(name, score, weight, detail, missing)

        available = [result for result in categories.values() if result.available]
        if len(available) < self.config.min_categories or not available:
            return HealthResult(
                score=None,
                status="insufficient_data",
                categories=categories,
                missing=tuple(name for name, result in categories.items() if not result.available),
            )
        total_weight = sum(result.weight for result in available)
        weighted = sum((result.score or 0.0) * result.weight for result in available)
        overall = clamp(weighted / total_weight, 0.0, 100.0)
        return HealthResult(
            score=overall,
            status="ok",
            categories=categories,
            missing=tuple(name for name, result in categories.items() if not result.available),
        )


def _air_quality(
    state: HomeState, thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    co2 = state.numeric("co2")
    pm25 = state.numeric("pm25")
    scores = []
    detail = []
    missing = []
    if co2 is not None:
        scores.append(_linear_bad(co2, thresholds["co2_good"], thresholds["co2_bad"]))
        detail.append(f"CO2 {co2:.0f}ppm")
    else:
        missing.append("co2")
    if pm25 is not None:
        scores.append(_linear_bad(pm25, thresholds["pm25_good"], thresholds["pm25_bad"]))
        detail.append(f"PM2.5 {pm25:.0f}")
    else:
        missing.append("pm25")
    if not scores:
        return None, "no air sensor data", tuple(missing)
    return min(scores), ", ".join(detail), tuple(missing)


def _thermal(
    state: HomeState, thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    temperature = state.numeric("temperature")
    if temperature is None:
        return None, "no temperature data", ("temperature",)
    if thresholds["temp_min_good"] <= temperature <= thresholds["temp_max_good"]:
        score = 100.0
    elif temperature < thresholds["temp_min_good"]:
        score = _linear_decline(
            temperature,
            thresholds["temp_min_good"],
            thresholds["temp_min_bad"],
        )
    else:
        score = _linear_decline(
            thresholds["temp_max_good"],
            temperature,
            thresholds["temp_max_bad"],
        )
    return clamp(score, 0.0, 100.0), f"{temperature:.1f}C", ()


def _humidity(
    state: HomeState, thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    humidity = state.numeric("humidity")
    if humidity is None:
        return None, "no humidity data", ("humidity",)
    if thresholds["humidity_min_good"] <= humidity <= thresholds["humidity_max_good"]:
        score = 100.0
    elif humidity < thresholds["humidity_min_good"]:
        score = _linear_decline(
            humidity,
            thresholds["humidity_min_good"],
            thresholds["humidity_min_bad"],
        )
    else:
        score = _linear_decline(
            thresholds["humidity_max_good"],
            humidity,
            thresholds["humidity_max_bad"],
        )
    return clamp(score, 0.0, 100.0), f"{humidity:.0f}%", ()


def _security(
    state: HomeState, thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    keys = ("smoke", "water_leak", "window_open", "door_open")
    readings = {key: state.boolean(key) for key in keys}
    known = {key: value for key, value in readings.items() if value is not None}
    if not known:
        return None, "no security sensor data", keys
    score = 100.0
    if known.get("smoke") or known.get("water_leak"):
        score -= thresholds.get("critical_penalty", 100.0)
        detail = "critical alert"
    else:
        detail = "clear"
    opens = sum(1 for key in ("window_open", "door_open") if known.get(key))
    score -= opens * thresholds.get("open_penalty", 25.0)
    missing = tuple(key for key in keys if key not in known)
    return clamp(score, 0.0, 100.0), detail, missing


def _energy(
    state: HomeState, thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    power = state.numeric("power")
    if power is None:
        energy_today = state.numeric("energy")
        if energy_today is None:
            return None, "no energy data", ("power", "energy")
        power = energy_today * 1000.0 / 24.0
    score = _linear_bad(power, thresholds["power_good"], thresholds["power_bad"])
    return score, f"{power:.0f}W", ()


def _tasks(
    state: HomeState, thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    if not state.tasks:
        return None, "no task data", ("tasks",)
    pending = 0
    for value in state.tasks.values():
        text = str(value).strip().lower()
        if text in {"overdue", "pending", "dirty", "due", "late", "running"}:
            pending += 1
    score = 100.0 - pending * thresholds.get("task_penalty", 50.0)
    return clamp(score, 0.0, 100.0), f"{pending} pending", ()


def _devices(
    state: HomeState, _thresholds: Mapping[str, float]
) -> tuple[Optional[float], str, tuple[str, ...]]:
    ratio = state.known_device_ratio()
    if ratio is not None:
        return ratio * 100.0, f"{ratio * 100:.0f}% available", ()
    if state.sensors:
        ratio = state.available_sensor_count() / len(state.sensors)
        return ratio * 100.0, f"{ratio * 100:.0f}% sensors available", ()
    return None, "no device data", ("devices",)


_CATEGORY_FUNCTIONS = {
    "air_quality": _air_quality,
    "thermal": _thermal,
    "humidity": _humidity,
    "security": _security,
    "energy": _energy,
    "tasks": _tasks,
    "devices": _devices,
}


def _linear_bad(value: float, good: float, bad: float) -> float:
    """100 at/below ``good``, 0 at/above ``bad``."""
    if bad <= good:
        return 0.0 if value >= bad else 100.0
    return clamp((bad - value) / (bad - good) * 100.0, 0.0, 100.0)


def _linear_decline(good: float, value: float, bad: float) -> float:
    """100 at ``good``, 0 at ``bad`` (bad is on the far side of good)."""
    if good == bad:
        return 0.0
    return clamp((bad - value) / (bad - good) * 100.0, 0.0, 100.0)
