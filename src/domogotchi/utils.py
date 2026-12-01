"""Small shared utilities with no third-party dependencies."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, time, timedelta, timezone
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc
_DURATION_RE = re.compile(
    r"^\s*(?:(?P<days>\d+(?:\.\d+)?)d)?\s*(?:(?P<hours>\d+(?:\.\d+)?)h)?"
    r"\s*(?:(?P<minutes>\d+(?:\.\d+)?)m)?\s*(?:(?P<seconds>\d+(?:\.\d+)?)s)?\s*$",
    re.IGNORECASE,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def parse_datetime(value: Any) -> Optional[datetime]:
    """Parse ISO-8601 or epoch seconds. Returns an aware UTC datetime or None."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return ensure_aware(value).astimezone(UTC)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return ensure_aware(datetime.fromisoformat(text)).astimezone(UTC)
        except ValueError:
            pass
        try:
            return datetime.fromtimestamp(float(text), UTC)
        except (ValueError, OverflowError, OSError):
            return None
    return None


def parse_duration(value: Any, default: Optional[float] = None) -> Optional[float]:
    """Parse ``120``, ``"90s"``, ``"2m"``, ``"1h30m"`` or ``"1d"`` into seconds."""
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError("duration must be a number or a duration string")
    if isinstance(value, (int, float)):
        seconds = float(value)
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("duration must be a finite non-negative number")
        return seconds
    if isinstance(value, str):
        text = value.strip()
        try:
            seconds = float(text)
            if seconds < 0:
                raise ValueError
            return seconds
        except ValueError:
            pass
        match = _DURATION_RE.match(text)
        if match and any(match.groupdict().values()):
            total = 0.0
            for unit, factor in (("days", 86400), ("hours", 3600), ("minutes", 60), ("seconds", 1)):
                part = match.group(unit)
                if part:
                    total += float(part) * factor
            return total
    raise ValueError(f"invalid duration {value!r}; use seconds or e.g. '2m', '1h30m'")


def parse_time_of_day(value: Any) -> time:
    if isinstance(value, time):
        return value
    if not isinstance(value, str):
        raise ValueError(f"invalid time {value!r}; expected HH:MM")
    parts = value.strip().split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f"invalid time {value!r}; expected HH:MM")
    try:
        hour, minute = int(parts[0]), int(parts[1])
        second = int(parts[2]) if len(parts) == 3 else 0
    except ValueError as exc:
        raise ValueError(f"invalid time {value!r}; expected HH:MM") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ValueError(f"invalid time {value!r}; out of range")
    return time(hour, minute, second)


def time_in_windows(
    moment: datetime, windows: Iterable[str], weekdays: Optional[Iterable[str]] = None
) -> bool:
    """Return True if ``moment`` falls in any ``HH:MM-HH:MM`` window (wrap supported)."""
    if weekdays is not None:
        names = [str(day).lower()[:3] for day in weekdays]
        if names and moment.strftime("%a").lower()[:3] not in names:
            return False
    current = moment.time()
    for window in windows:
        try:
            start_text, end_text = str(window).split("-", 1)
            start = parse_time_of_day(start_text)
            end = parse_time_of_day(end_text)
        except ValueError:
            continue
        if start <= end:
            if start <= current < end:
                return True
        elif current >= start or current < end:
            return True
    return False


def local_timezone(name: Optional[str]) -> timezone | ZoneInfo:
    if not name:
        return datetime.now().astimezone().tzinfo or UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalize_key(value: Any) -> str:
    text = str(value).strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def normalize_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {
            "on",
            "true",
            "yes",
            "1",
            "open",
            "detected",
            "active",
            "home",
            "running",
            "online",
            "available",
        }:
            return True
        if text in {
            "off",
            "false",
            "no",
            "0",
            "closed",
            "clear",
            "inactive",
            "away",
            "idle",
            "offline",
            "unavailable",
        }:
            return False
    return None


def json_dumps(payload: Any) -> str:
    return json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str
    )


def coerce_float(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
        return result if math.isfinite(result) else None
    if isinstance(value, str):
        try:
            result = float(value.strip())
        except ValueError:
            return None
        return result if math.isfinite(result) else None
    return None


def truncate(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[: limit - 1].rstrip() + "…"


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def isoformat(moment: datetime) -> str:
    return ensure_aware(moment).astimezone(UTC).isoformat().replace("+00:00", "Z")


def minutes_since(moment: datetime, now: datetime) -> int:
    return max(0, int((now - moment).total_seconds() // 60))


def daypart(moment: datetime) -> str:
    hour = moment.hour
    if hour < 6:
        return "night"
    if hour < 12:
        return "morning"
    if hour < 18:
        return "afternoon"
    return "evening"


def safe_divide(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def utc_timestamp(moment: datetime) -> float:
    return ensure_aware(moment).timestamp()


def seconds_between(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds()


def add_seconds(moment: datetime, seconds: Optional[float]) -> Optional[datetime]:
    if seconds is None:
        return None
    return moment + timedelta(seconds=float(seconds))
