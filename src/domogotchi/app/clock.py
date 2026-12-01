"""Clocks that make timing behavior testable without sleeping."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone


class Clock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return time.monotonic()


class FakeClock(Clock):
    def __init__(self, start: datetime | None = None):
        self._now = start or datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        self._monotonic = 1000.0

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=float(seconds))
        self._monotonic += float(seconds)

    def set(self, moment: datetime) -> None:
        self._now = moment


class ManualClock(Clock):
    """A clock whose values are set explicitly by a test or simulator."""

    def __init__(self, now: datetime | None = None, monotonic: float = 0.0):
        self._now = now or datetime.now(timezone.utc)
        self._monotonic = monotonic

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=float(seconds))
        self._monotonic += float(seconds)
