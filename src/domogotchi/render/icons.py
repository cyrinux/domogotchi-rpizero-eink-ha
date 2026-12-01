"""Tiny 1-bit icons used by the status areas and notification headers."""

from __future__ import annotations

from domogotchi.render.canvas import Canvas
from domogotchi.render.layout import Rect

ICONS: dict[str, tuple[str, ...]] = {
    "temperature": (
        "..#..",
        "..##.",
        "..##.",
        "..##.",
        "#.##.",
        "#.##.",
        ".###.",
    ),
    "humidity": (
        "..#..",
        "..#..",
        ".###.",
        "#####",
        "#####",
        ".###.",
        "..#..",
    ),
    "co2": (
        ".###..",
        "#...#.",
        "#...#.",
        "#...#.",
        ".###..",
    ),
    "heart": (
        ".#.#.",
        "#####",
        "#####",
        ".###.",
        "..#..",
    ),
    "wifi": (
        ".###.",
        "#...#",
        ".#.#.",
        "..#..",
        "..#..",
    ),
    "battery": (
        "######.",
        "#....#.",
        "#.ooo#.",
        "#.ooo##",
        "#.ooo#.",
        "#....#.",
        "######.",
    ),
    "clock": (
        ".###.",
        "#...#",
        "#.#.#",
        "#..#.",
        "#...#",
        ".###.",
    ),
    "warning": (
        "..#..",
        ".###.",
        ".###.",
        "#####",
        "..#..",
        "..#..",
    ),
    "check": (
        "....#",
        "...#.",
        "..#..",
        ".#...",
        "#....",
    ),
    "house": (
        "..#..",
        ".###.",
        "#####",
        "#...#",
        "#...#",
        "#####",
    ),
}

WIFI_LEVELS = {
    "bars": (
        (
            ".....",
            ".....",
            ".....",
            ".....",
            "....#",
        ),
        (
            ".....",
            ".....",
            ".....",
            "....#",
            "....#",
        ),
        (
            ".....",
            ".....",
            "...#.",
            "...#.",
            "...#.",
        ),
        (
            ".....",
            "..#..",
            "..#..",
            "..#..",
            "..#..",
        ),
        (
            ".#...",
            ".#...",
            ".#...",
            ".#...",
            ".#...",
        ),
    ),
}


def icon_size(name: str, scale: int = 1) -> tuple[int, int]:
    rows = ICONS.get(name)
    if not rows:
        return 0, 0
    return max(len(row) for row in rows) * scale, len(rows) * scale


def draw_icon(canvas: Canvas, name: str, x: int, y: int, *, scale: int = 1) -> int:
    rows = ICONS.get(name)
    if not rows:
        return 0
    canvas.sprite(rows, x, y, scale=scale)
    return icon_size(name, scale)[0]


def draw_wifi(canvas: Canvas, x: int, y: int, rssi: int | None, *, scale: int = 1) -> int:
    """Draw a compact four-bar signal indicator; returns its width."""
    if rssi is None:
        return draw_icon(canvas, "wifi", x, y, scale=scale)
    if rssi >= -55:
        level = 4
    elif rssi >= -67:
        level = 3
    elif rssi >= -75:
        level = 2
    elif rssi >= -85:
        level = 1
    else:
        level = 0
    # Each bar is one pixel wide, growing from the baseline upward.
    heights = (1, 2, 3, 4)
    for index, height in enumerate(heights):
        xx = x + index * 2 * scale
        if index < level:
            canvas.fill(Rect(xx, y + (4 - height) * scale, scale, height * scale))
        else:
            canvas.pixel(xx, y + 4 * scale)
    return 7 * scale


def draw_battery(canvas: Canvas, x: int, y: int, percent: int | None, *, scale: int = 1) -> int:
    rows = ICONS["battery"]
    canvas.sprite(rows, x, y, scale=scale)
    if percent is not None:
        percent = max(0, min(100, int(percent)))
        fill_width = int(round(4 * percent / 100.0))
        for offset in range(fill_width):
            canvas.fill(Rect(x + (2 + offset) * scale, y + 2 * scale, scale, 3 * scale))
    return 7 * scale
