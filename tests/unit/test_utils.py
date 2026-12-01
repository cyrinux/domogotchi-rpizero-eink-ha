"""Tests for duration/datetime parsing and time windows."""

from __future__ import annotations

from datetime import datetime, time, timezone

import pytest

from domogotchi.utils import (
    clamp,
    coerce_float,
    format_duration,
    normalize_bool,
    normalize_key,
    parse_datetime,
    parse_duration,
    parse_time_of_day,
    time_in_windows,
    truncate,
)


def test_parse_duration_forms():
    assert parse_duration(30) == 30
    assert parse_duration("90s") == 90
    assert parse_duration("2m") == 120
    assert parse_duration("1h30m") == 5400
    assert parse_duration("1d") == 86400
    assert parse_duration(None, 5) == 5
    with pytest.raises(ValueError):
        parse_duration("soon")
    with pytest.raises(ValueError):
        parse_duration(-1)


def test_parse_datetime_iso_and_epoch():
    parsed = parse_datetime("2026-01-01T12:00:00Z")
    assert parsed == datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert parse_datetime("1767268800") == datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert parse_datetime("nonsense") is None
    assert parse_datetime(None) is None


def test_time_windows_wrap_and_weekdays():
    moment = datetime(2026, 1, 1, 23, 30, tzinfo=timezone.utc)  # Thursday
    assert time_in_windows(moment, ["22:00-07:00"])
    assert not time_in_windows(moment, ["07:00-22:00"])
    assert time_in_windows(moment, ["22:00-07:00"], ["thu"])
    assert not time_in_windows(moment, ["22:00-07:00"], ["mon"])


def test_parse_time_of_day():
    assert parse_time_of_day("22:00") == time(22, 0)
    with pytest.raises(ValueError):
        parse_time_of_day("25:00")


def test_misc_utils():
    assert normalize_key("Indoor Temperature!") == "indoor_temperature"
    assert normalize_bool("ON") is True
    assert normalize_bool("off") is False
    assert coerce_float("21.5") == 21.5
    assert coerce_float(True) is None
    assert clamp(120, 0, 100) == 100
    assert format_duration(3661) == "1h 01m"
    assert truncate("hello world", 8) == "hello w…"
