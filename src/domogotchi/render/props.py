"""Shared monochrome props that give each emotion a little extra character."""

from __future__ import annotations

from typing import Optional

from domogotchi.render.canvas import Canvas
from domogotchi.render.layout import Rect

PROP_SPRITES: dict[str, tuple[str, ...]] = {
    "heart": (
        "##.##",
        "#####",
        "#####",
        ".###.",
        "..#..",
    ),
    "sweat": (
        "..#..",
        ".##..",
        "###..",
        ".###.",
        "..#..",
    ),
    "drop": (
        "..#..",
        "..#..",
        ".###.",
        "#####",
        ".###.",
    ),
    "zzz": (
        "####.",
        "...#.",
        "..#..",
        ".#...",
        "####.",
    ),
    "bubbles": (
        ".###..",
        "#...#.",
        "#...#.",
        ".###..",
        "...##.",
        "..#.#.",
        "...##.",
    ),
    "rain": (
        "#####",
        "..#..",
        ".#.#.",
        "..#..",
        ".#.#.",
    ),
    "steam": (
        "..#..#..",
        ".#..#...",
        "#..#..#.",
        ".#..#...",
        "..#..#..",
    ),
    "warning": (
        "...#...",
        "..###..",
        ".#####.",
        "##...##",
        "##.#.##",
        "#######",
    ),
    "alarm": (
        "..#..",
        ".###.",
        "#####",
        "#####",
        "..#..",
        "..#..",
        "..#..",
    ),
    "question": (
        ".###.",
        "#...#",
        "....#",
        "...#.",
        "..#..",
        ".....",
        "..#..",
    ),
    "dots": (
        ".....",
        ".....",
        ".....",
        "#####",
        ".....",
        ".....",
        ".....",
    ),
    "motion": (
        "#...#",
        ".#..#",
        "..#.#",
        "...#.",
        "..#.#",
        ".#..#",
        "#...#",
    ),
    "sparkle": (
        "..#..",
        "..#..",
        "#####",
        "..#..",
        "..#..",
    ),
    "tear": (
        "..#..",
        ".###.",
        "#####",
        ".###.",
        "..#..",
        "..#..",
    ),
}

PROP_SCALE = {
    "heart": 1,
    "sweat": 1,
    "drop": 1,
    "zzz": 1,
    "bubbles": 1,
    "rain": 1,
    "steam": 1,
    "warning": 1,
    "alarm": 1,
    "question": 1,
    "dots": 1,
    "motion": 1,
    "sparkle": 1,
    "tear": 1,
}


def prop_size(prop: str, scale: int = 1) -> tuple[int, int]:
    rows = PROP_SPRITES.get(prop)
    if not rows:
        return 0, 0
    return max(len(row) for row in rows) * scale, len(rows) * scale


def draw_prop(
    canvas: Canvas,
    rect: Rect,
    prop: Optional[str],
    *,
    scale: int = 1,
    corner: str = "top-right",
) -> None:
    """Draw a prop near a creature rectangle, clipped to the screen."""
    if not prop:
        return
    rows = PROP_SPRITES.get(prop)
    if not rows:
        return
    width, height = prop_size(prop, scale)
    margin = max(1, scale)
    if corner == "top-right":
        x = rect.right - width - margin
        y = rect.y + margin
    elif corner == "top-left":
        x = rect.x + margin
        y = rect.y + margin
    elif corner == "bottom-right":
        x = rect.right - width - margin
        y = rect.bottom - height - margin
    else:
        x = rect.x + margin
        y = rect.bottom - height - margin
    canvas.sprite(rows, x, y, scale=scale)
