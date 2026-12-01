"""Declarative, three-valued condition trees.

No Python expressions are ever evaluated from configuration.  A leaf reads one
sensor from the structured home state; all/any/not nodes combine leaves.  The
third truth value keeps unavailable sensors from accidentally satisfying a
negation or a rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Optional, Sequence, Union

from domogotchi.domain.state import SensorReading
from domogotchi.utils import normalize_bool, normalize_key


class Truth(str, Enum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"

    def __bool__(self) -> bool:  # pragma: no cover - guard against misuse
        raise TypeError("Truth must be compared explicitly; use t is Truth.TRUE")


AND_KEYS = {"all", "and"}
OR_KEYS = {"any", "or"}
NOT_KEYS = {"not"}
NUMERIC_OPS = {"above", "below", "gte", "lte", "greater_than", "less_than", "at_least", "at_most"}
EQUALITY_OPS = {"equals", "eq", "not_equals", "ne", "in", "not_in", "present", "absent"}
OP_ALIASES = {
    ">": "above",
    "gt": "above",
    "greater_than": "above",
    "<": "below",
    "lt": "below",
    "less_than": "below",
    ">=": "gte",
    "ge": "gte",
    "at_least": "gte",
    "<=": "lte",
    "le": "lte",
    "at_most": "lte",
    "=": "equals",
    "==": "equals",
    "eq": "equals",
    "!=": "not_equals",
    "ne": "not_equals",
    "not_equals": "not_equals",
    "in": "in",
    "not_in": "not_in",
    "present": "present",
    "absent": "absent",
}
MISSING_MODES = {"unknown", "true", "false", "ignore"}


class ConditionSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class Leaf:
    sensor: str
    op: str
    value: Any = None
    hysteresis: Optional[float] = None
    on_missing: Optional[str] = None

    def evaluate(self, reading_lookup, *, active: bool, rule_hysteresis: float) -> Truth:
        reading = reading_lookup(self.sensor) if callable(reading_lookup) else reading_lookup
        if self.op in {"present", "absent"}:
            expected = normalize_bool(self.value)
            if expected is None:
                return Truth.UNKNOWN
            present = reading.available
            result = present if self.op == "present" else not present
            if not expected:
                result = not result
            return Truth.TRUE if result else Truth.FALSE
        if not reading.available:
            return self._missing_result()
        if self.op in NUMERIC_OPS:
            actual = reading.numeric
            if actual is None:
                return self._missing_result()
            threshold = _numeric(self.value, "threshold")
            hysteresis = self.hysteresis if self.hysteresis is not None else rule_hysteresis
            if active and hysteresis > 0:
                if self.op == "above":
                    threshold -= hysteresis
                elif self.op == "below":
                    threshold += hysteresis
                elif self.op == "gte":
                    threshold -= hysteresis
                elif self.op == "lte":
                    threshold += hysteresis
            if self.op == "above":
                return Truth.TRUE if actual > threshold else Truth.FALSE
            if self.op == "below":
                return Truth.TRUE if actual < threshold else Truth.FALSE
            if self.op == "gte":
                return Truth.TRUE if actual >= threshold else Truth.FALSE
            if self.op == "lte":
                return Truth.TRUE if actual <= threshold else Truth.FALSE
        if self.op == "equals":
            return Truth.TRUE if _equal(reading, self.value) else Truth.FALSE
        if self.op == "not_equals":
            return Truth.TRUE if not _equal(reading, self.value) else Truth.FALSE
        if self.op == "in":
            options = self.value if isinstance(self.value, (list, tuple, set)) else [self.value]
            return Truth.TRUE if any(_equal(reading, option) for option in options) else Truth.FALSE
        if self.op == "not_in":
            options = self.value if isinstance(self.value, (list, tuple, set)) else [self.value]
            return (
                Truth.TRUE
                if not any(_equal(reading, option) for option in options)
                else Truth.FALSE
            )
        return Truth.UNKNOWN

    def _missing_result(self) -> Truth:
        if self.on_missing == "true":
            return Truth.TRUE
        if self.on_missing == "false":
            return Truth.FALSE
        if self.on_missing == "ignore":
            return Truth.UNKNOWN
        return Truth.UNKNOWN

    def describe(self) -> str:
        if self.op == "present":
            return f"{self.sensor} is present"
        if self.op == "absent":
            return f"{self.sensor} is missing"
        return f"{self.sensor} {self.op} {self.value!r}"


@dataclass(frozen=True)
class All:
    children: tuple[Condition, ...]

    def evaluate(self, reading_lookup, *, active: bool, rule_hysteresis: float) -> Truth:
        results = [
            child.evaluate(reading_lookup, active=active, rule_hysteresis=rule_hysteresis)
            for child in self.children
        ]
        if any(result is Truth.FALSE for result in results):
            return Truth.FALSE
        if all(result is Truth.TRUE for result in results):
            return Truth.TRUE
        return Truth.UNKNOWN

    def describe(self, indent: int = 0) -> str:
        pad = "  " * indent
        body = "\n".join(child.describe(indent + 1) for child in self.children)
        return f"{pad}ALL:\n{body}"


@dataclass(frozen=True)
class AnyOf:
    children: tuple[Condition, ...]

    def evaluate(self, reading_lookup, *, active: bool, rule_hysteresis: float) -> Truth:
        results = [
            child.evaluate(reading_lookup, active=active, rule_hysteresis=rule_hysteresis)
            for child in self.children
        ]
        if any(result is Truth.TRUE for result in results):
            return Truth.TRUE
        if all(result is Truth.FALSE for result in results):
            return Truth.FALSE
        return Truth.UNKNOWN

    def describe(self, indent: int = 0) -> str:
        pad = "  " * indent
        body = "\n".join(child.describe(indent + 1) for child in self.children)
        return f"{pad}ANY:\n{body}"


@dataclass(frozen=True)
class Not:
    child: Condition

    def evaluate(self, reading_lookup, *, active: bool, rule_hysteresis: float) -> Truth:
        result = self.child.evaluate(reading_lookup, active=active, rule_hysteresis=rule_hysteresis)
        if result is Truth.TRUE:
            return Truth.FALSE
        if result is Truth.FALSE:
            return Truth.TRUE
        return Truth.UNKNOWN

    def describe(self, indent: int = 0) -> str:
        pad = "  " * indent
        return f"{pad}NOT:\n{self.child.describe(indent + 1)}"


Condition = Union[Leaf, All, AnyOf, Not]


def parse_condition(data: Any, path: str = "when") -> Condition:
    if not isinstance(data, Mapping):
        raise ConditionSyntaxError(f"{path}: condition must be an object")
    keys = {normalize_key(key): value for key, value in data.items()}

    for key in keys:
        if key in AND_KEYS:
            return All(tuple(_children(keys[key], f"{path}.all")))
        if key in OR_KEYS:
            return AnyOf(tuple(_children(keys[key], f"{path}.any")))
        if key in NOT_KEYS:
            return Not(parse_condition(keys[key], f"{path}.not"))

    sensor = keys.pop("sensor", None) or keys.pop("entity", None)
    if sensor is None:
        raise ConditionSyntaxError(f"{path}: expected 'sensor', 'all', 'any' or 'not'")
    sensor_key = normalize_key(sensor)
    if not sensor_key:
        raise ConditionSyntaxError(f"{path}.sensor: sensor name must not be empty")

    on_missing = keys.pop("on_missing", None)
    if on_missing is not None:
        on_missing = normalize_key(on_missing)
        if on_missing not in MISSING_MODES:
            raise ConditionSyntaxError(f"{path}.on_missing: must be one of {sorted(MISSING_MODES)}")

    hysteresis = keys.pop("hysteresis", None)
    if hysteresis is not None:
        try:
            hysteresis = float(hysteresis)
        except (TypeError, ValueError) as exc:
            raise ConditionSyntaxError(f"{path}.hysteresis: must be a number") from exc
        if hysteresis < 0:
            raise ConditionSyntaxError(f"{path}.hysteresis: must not be negative")

    explicit_op = keys.pop("op", None)
    explicit_value = keys.pop("value", None)

    present = keys.pop("present", None)
    absent = keys.pop("absent", None)
    operators = {
        key: value
        for key, value in keys.items()
        if key in NUMERIC_OPS or key in EQUALITY_OPS or key in OP_ALIASES
    }
    other = {
        key: value for key, value in keys.items() if key not in operators and key not in {"unit"}
    }
    if other:
        raise ConditionSyntaxError(f"{path}: unknown leaf option(s) {', '.join(sorted(other))}")
    if present is not None and absent is not None:
        raise ConditionSyntaxError(f"{path}: use either 'present' or 'absent', not both")
    if present is not None:
        return Leaf(sensor_key, "present", present, hysteresis, on_missing)
    if absent is not None:
        return Leaf(sensor_key, "absent", absent, hysteresis, on_missing)

    if explicit_op is not None:
        op = OP_ALIASES.get(normalize_key(explicit_op), normalize_key(explicit_op))
        if op not in NUMERIC_OPS | EQUALITY_OPS:
            raise ConditionSyntaxError(f"{path}.op: unsupported operator {explicit_op!r}")
        if explicit_value is None:
            raise ConditionSyntaxError(f"{path}.op requires a 'value'")
        if len(operators) > 0:
            raise ConditionSyntaxError(f"{path}: use either 'op'+'value' or a named operator")
        return Leaf(sensor_key, op, explicit_value, hysteresis, on_missing)

    if len(operators) == 0:
        raise ConditionSyntaxError(f"{path}: expected one of {sorted(NUMERIC_OPS | EQUALITY_OPS)}")
    if len(operators) > 1:
        raise ConditionSyntaxError(
            f"{path}: only one operator is allowed per leaf ({', '.join(sorted(operators))})"
        )
    raw_op, value = next(iter(operators.items()))
    op = OP_ALIASES.get(raw_op, raw_op)
    if op in NUMERIC_OPS:
        try:
            _numeric(value, "threshold")
        except ConditionSyntaxError as exc:
            raise ConditionSyntaxError(f"{path}.{raw_op}: {exc}") from exc
    return Leaf(sensor_key, op, value, hysteresis, on_missing)


def _children(value: Any, path: str) -> Sequence[Condition]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ConditionSyntaxError(f"{path}: must be a non-empty list of conditions")
    return [parse_condition(item, f"{path}[{index}]") for index, item in enumerate(value)]


def _numeric(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ConditionSyntaxError(f"{label} must be numeric, not a boolean")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConditionSyntaxError(f"{label} must be numeric") from exc


def _equal(reading: SensorReading, expected: Any) -> bool:
    if isinstance(expected, bool):
        actual = reading.boolean
        return actual is not None and actual is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        actual = reading.numeric
        return actual is not None and actual == float(expected)
    if isinstance(expected, str):
        actual = reading.text
        if actual is None:
            return False
        if normalize_key(actual) == normalize_key(expected):
            return True
        actual_bool = normalize_bool(actual)
        expected_bool = normalize_bool(expected)
        return actual_bool is not None and actual_bool is expected_bool
    if expected is None:
        return not reading.available
    return reading.value == expected
