"""Home state parsing and rule condition evaluation tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from domogotchi.domain.state import HomeState, HomeStateError, SensorReading
from domogotchi.rules.conditions import (
    All,
    AnyOf,
    ConditionSyntaxError,
    Leaf,
    Not,
    Truth,
    parse_condition,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def reading(value, state="ok"):
    return SensorReading("x", value, state=state)


def test_sensor_reading_states():
    assert reading(5).available
    assert reading(5).numeric == 5
    assert not reading(None, "missing").available
    assert not reading("unavailable", "unavailable").available
    assert reading("ON").boolean is True
    assert reading("21.5").numeric == 21.5


def test_home_state_parse_and_aliases():
    state = HomeState.from_payload(
        {
            "timestamp": NOW.isoformat(),
            "presence": True,
            "people_home": "2",
            "sensors": {
                "indoor_temperature": {"value": 21.5, "unit": "C"},
                "humidity": 45,
                "co2": {"value": "812", "state": "ok"},
                "water_leak": "off",
                "broken": {"state": "unavailable"},
            },
            "activities": {"robot_vacuum": "cleaning"},
            "tasks": {"Dishwasher": "done"},
            "devices": {"broker": "online", "sensor": False},
        },
        received_at=NOW,
    )
    assert state.presence == "home"
    assert state.people_home == 2
    assert state.numeric("temperature") == 21.5
    assert state.numeric("humidity") == 45
    assert state.numeric("co2") == 812
    assert state.boolean("water_leak") is False
    assert state.reading("broken").available is False
    assert state.text("vacuum") == "cleaning"
    assert state.text("dishwasher") == "done"
    assert state.known_device_ratio() == 0.5
    assert state.age_seconds(NOW) == 0
    assert not state.is_stale(NOW, 60)
    assert state.is_stale(NOW + timedelta(seconds=120), 60)


def test_home_state_rejects_future_timestamps():
    with pytest.raises(HomeStateError):
        HomeState.from_payload(
            {"timestamp": (NOW + timedelta(seconds=500)).isoformat()},
            received_at=NOW,
        )


def test_home_state_rejects_bad_sections():
    with pytest.raises(HomeStateError):
        HomeState.from_payload({"sensors": []}, received_at=NOW)
    with pytest.raises(HomeStateError):
        HomeState.from_payload({"activities": "cleaning"}, received_at=NOW)


def test_leaf_numeric_and_hysteresis():
    leaf = Leaf("co2", "above", 1200)
    assert leaf.evaluate(reading(1300), active=False, rule_hysteresis=0) is Truth.TRUE
    assert leaf.evaluate(reading(1300), active=False, rule_hysteresis=300) is Truth.TRUE
    assert leaf.evaluate(reading(1150), active=False, rule_hysteresis=300) is Truth.FALSE
    assert leaf.evaluate(reading(1150), active=True, rule_hysteresis=300) is Truth.TRUE
    assert leaf.evaluate(reading(850), active=True, rule_hysteresis=300) is Truth.FALSE


def test_leaf_missing_semantics():
    leaf = Leaf("co2", "below", 900)
    assert leaf.evaluate(reading(None, "missing"), active=False, rule_hysteresis=0) is Truth.UNKNOWN
    assert leaf.evaluate(reading(None, "missing"), active=False, rule_hysteresis=0) is Truth.UNKNOWN
    assert (
        Leaf("co2", "below", 900, on_missing="true").evaluate(
            reading(None), active=False, rule_hysteresis=0
        )
        is Truth.TRUE
    )
    assert (
        Leaf("co2", "below", 900, on_missing="false").evaluate(
            reading(None), active=False, rule_hysteresis=0
        )
        is Truth.FALSE
    )


def test_presence_and_boolean_equality():
    assert (
        Leaf("x", "present", True).evaluate(reading(None), active=False, rule_hysteresis=0)
        is Truth.FALSE
    )
    assert (
        Leaf("x", "present", True).evaluate(reading(1), active=False, rule_hysteresis=0)
        is Truth.TRUE
    )
    assert (
        Leaf("x", "absent", True).evaluate(reading(None), active=False, rule_hysteresis=0)
        is Truth.TRUE
    )
    assert (
        Leaf("x", "equals", True).evaluate(reading("on"), active=False, rule_hysteresis=0)
        is Truth.TRUE
    )
    assert (
        Leaf("x", "not_equals", True).evaluate(reading("off"), active=False, rule_hysteresis=0)
        is Truth.TRUE
    )


def test_logical_trees_tristate():
    true = Leaf("a", "equals", 1)
    false = Leaf("b", "equals", 2)
    unknown = Leaf("c", "equals", 1)
    lookup = lambda key: {  # noqa: E731
        "a": reading(1),
        "b": reading(3),
        "c": reading(None, "missing"),
    }[key]
    assert All((true, false)).evaluate(lookup, active=False, rule_hysteresis=0) is Truth.FALSE
    assert AnyOf((true, false)).evaluate(lookup, active=False, rule_hysteresis=0) is Truth.TRUE
    assert Not(false).evaluate(lookup, active=False, rule_hysteresis=0) is Truth.TRUE
    assert Not(unknown).evaluate(lookup, active=False, rule_hysteresis=0) is Truth.UNKNOWN
    assert All((true, unknown)).evaluate(lookup, active=False, rule_hysteresis=0) is Truth.UNKNOWN
    assert (
        AnyOf((false, unknown)).evaluate(lookup, active=False, rule_hysteresis=0) is Truth.UNKNOWN
    )


def test_parse_condition_forms_and_errors():
    condition = parse_condition(
        {
            "all": [
                {"sensor": "co2", "above": 1200},
                {"any": [{"sensor": "leak", "equals": True}, {"entity": "temp", "below": 10}]},
                {"not": {"sensor": "window", "equals": True}},
            ]
        }
    )
    assert isinstance(condition, All)
    assert condition.children[1].__class__ is AnyOf
    assert condition.children[2].__class__ is Not
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"sensor": "co2"})
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"sensor": "co2", "above": "hot"})
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"sensor": "co2", "above": 1, "below": 2})
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"all": []})
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"sensor": "co2", "on_missing": "banana", "above": 1})


def test_present_absent_false_semantics():
    assert (
        Leaf("x", "present", False).evaluate(reading(1), active=False, rule_hysteresis=0)
        is Truth.FALSE
    )
    assert (
        Leaf("x", "present", False).evaluate(reading(None), active=False, rule_hysteresis=0)
        is Truth.TRUE
    )
    assert (
        Leaf("x", "absent", False).evaluate(reading(1), active=False, rule_hysteresis=0)
        is Truth.TRUE
    )
    assert (
        Leaf("x", "absent", False).evaluate(reading(None), active=False, rule_hysteresis=0)
        is Truth.FALSE
    )


def test_parse_operator_aliases_and_membership():
    leaf = parse_condition({"sensor": "x", "op": ">", "value": 10})
    assert isinstance(leaf, Leaf)
    assert leaf.op == "above"
    assert leaf.evaluate(reading(11), active=False, rule_hysteresis=0) is Truth.TRUE
    in_leaf = parse_condition({"sensor": "presence", "in": ["home", "arriving"]})
    assert in_leaf.evaluate(reading("home"), active=False, rule_hysteresis=0) is Truth.TRUE
    not_in_leaf = parse_condition({"sensor": "presence", "not_in": ["away"]})
    assert not_in_leaf.evaluate(reading("home"), active=False, rule_hysteresis=0) is Truth.TRUE
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"sensor": "x", "op": "~", "value": 1})
    with pytest.raises(ConditionSyntaxError):
        parse_condition({"sensor": "x", "above": 1, "bogus": 2})
