"""Proportional boxes and split helpers to avoid hardcoded screen positions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    def __post_init__(self) -> None:
        if self.w < 0 or self.h < 0:
            raise ValueError(f"negative rectangle size: {self.w}x{self.h}")

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    @property
    def empty(self) -> bool:
        return self.w == 0 or self.h == 0

    def inset(self, dx: int, dy: int | None = None) -> Rect:
        dy = dx if dy is None else dy
        return Rect(self.x + dx, self.y + dy, max(0, self.w - 2 * dx), max(0, self.h - 2 * dy))

    def inset_lrtb(self, left: int, top: int, right: int, bottom: int) -> Rect:
        return Rect(
            self.x + left,
            self.y + top,
            max(0, self.w - left - right),
            max(0, self.h - top - bottom),
        )

    def with_height(self, height: int) -> Rect:
        return Rect(self.x, self.y, self.w, max(0, height))

    def with_width(self, width: int) -> Rect:
        return Rect(self.x, self.y, max(0, width), self.h)

    def at(self, x: int, y: int) -> Rect:
        return Rect(x, y, self.w, self.h)

    def center_box(self, width: int, height: int) -> Rect:
        width = min(width, self.w)
        height = min(height, self.h)
        return Rect(
            self.x + (self.w - width) // 2,
            self.y + (self.h - height) // 2,
            width,
            height,
        )

    def anchor(
        self, width: int, height: int, horizontal: str = "center", vertical: str = "center"
    ) -> Rect:
        if horizontal == "left":
            x = self.x
        elif horizontal == "right":
            x = self.right - width
        else:
            x = self.x + (self.w - width) // 2
        if vertical == "top":
            y = self.y
        elif vertical == "bottom":
            y = self.bottom - height
        else:
            y = self.y + (self.h - height) // 2
        return Rect(x, y, width, height)

    def sub(self, x: float, y: float, w: float, h: float) -> Rect:
        """Return a fractional sub-rectangle of this rectangle."""
        return Rect(
            self.x + int(round(self.w * x)),
            self.y + int(round(self.h * y)),
            max(0, int(round(self.w * w))),
            max(0, int(round(self.h * h))),
        )

    def split_h(self, weights: Sequence[float] = (1, 1), gap: int = 0) -> tuple[Rect, ...]:
        return _split(self, weights, gap, axis="h")

    def split_v(self, weights: Sequence[float] = (1, 1), gap: int = 0) -> tuple[Rect, ...]:
        return _split(self, weights, gap, axis="v")

    def clamp(self, bounds: Rect) -> Rect:
        x = max(bounds.x, min(self.x, bounds.right))
        y = max(bounds.y, min(self.y, bounds.bottom))
        right = max(x, min(self.right, bounds.right))
        bottom = max(y, min(self.bottom, bounds.bottom))
        return Rect(x, y, right - x, bottom - y)


def _split(rect: Rect, weights: Sequence[float], gap: int, axis: str) -> tuple[Rect, ...]:
    if not weights:
        return (rect,)
    total = float(sum(weights))
    if total <= 0:
        raise ValueError("split weights must sum to a positive number")
    gap_total = gap * (len(weights) - 1)
    extent = rect.w if axis == "h" else rect.h
    usable = max(0, extent - gap_total)
    if usable == 0:
        return tuple(
            Rect(rect.x, rect.y, 0, rect.h) if axis == "h" else Rect(rect.x, rect.y, rect.w, 0)
            for _ in weights
        )
    result: list[Rect] = []
    cursor = rect.x if axis == "h" else rect.y
    for index, weight in enumerate(weights):
        size = usable if index == len(weights) - 1 else int(round(usable * float(weight) / total))
        size = max(0, min(size, (rect.right - cursor) if axis == "h" else (rect.bottom - cursor)))
        if axis == "h":
            result.append(Rect(cursor, rect.y, size, rect.h))
        else:
            result.append(Rect(rect.x, cursor, rect.w, size))
        cursor += size + gap
    return tuple(result)


def grid(rect: Rect, rows: int, columns: int, gap: int = 0) -> list[list[Rect]]:
    if rows < 1 or columns < 1:
        raise ValueError("grid needs at least one row and one column")
    row_rects = rect.split_v(tuple(1 for _ in range(rows)), gap=gap)
    return [list(row.split_h(tuple(1 for _ in range(columns)), gap=gap)) for row in row_rects]


def split_with_sizes(
    rect: Rect, sizes: Iterable[int], axis: str = "h", gap: int = 0
) -> tuple[Rect, ...]:
    """Split a rect using fixed pixel sizes, shrinking the last item if needed."""
    sizes = [max(0, int(size)) for size in sizes]
    result: list[Rect] = []
    cursor = rect.x if axis == "h" else rect.y
    end = rect.right if axis == "h" else rect.bottom
    for index, size in enumerate(sizes):
        remaining = max(0, end - cursor)
        size = min(size, remaining)
        if axis == "h":
            result.append(Rect(cursor, rect.y, size, rect.h))
        else:
            result.append(Rect(rect.x, cursor, rect.w, size))
        cursor += size
        if index < len(sizes) - 1:
            cursor += gap
    return tuple(result)
