"""Rectangle, layout and canvas helper tests."""

from __future__ import annotations

import pytest
from PIL import Image

from domogotchi.render.canvas import Canvas
from domogotchi.render.font import DEFAULT_FONT
from domogotchi.render.layout import Rect, grid, split_with_sizes


def test_rect_geometry_and_inset():
    rect = Rect(10, 20, 100, 50)
    assert rect.right == 110
    assert rect.bottom == 70
    assert rect.center == (60, 45)
    assert rect.inset(5) == Rect(15, 25, 90, 40)
    assert rect.inset_lrtb(2, 3, 4, 5) == Rect(12, 23, 94, 42)
    assert rect.center_box(20, 10) == Rect(50, 40, 20, 10)
    assert rect.at(0, 0) == Rect(0, 0, 100, 50)
    assert rect.with_height(10) == Rect(10, 20, 100, 10)


def test_rect_anchor_and_clamp():
    rect = Rect(10, 20, 100, 50)
    assert rect.anchor(20, 10, "left", "top") == Rect(10, 20, 20, 10)
    assert rect.anchor(20, 10, "right", "bottom") == Rect(90, 60, 20, 10)
    assert rect.clamp(Rect(0, 0, 50, 30)) == Rect(10, 20, 40, 10)
    with pytest.raises(ValueError):
        Rect(0, 0, -1, 10)


def test_splits_and_grid():
    rect = Rect(0, 0, 100, 60)
    left, right = rect.split_h((1, 3), gap=4)
    assert left.w + 4 + right.w == 100
    assert left.w == 24
    assert right.w == 72
    top, bottom = rect.split_v((2, 1), gap=0)
    assert top.h == 40 and bottom.h == 20
    cells = grid(rect, 2, 3, gap=2)
    assert len(cells) == 2 and len(cells[0]) == 3
    assert sum(cell.w for cell in cells[0]) + 2 * 2 == 100
    fixed = split_with_sizes(rect, [10, 20, 30], gap=1)
    assert [part.w for part in fixed] == [10, 20, 30]
    assert fixed[0].x == 0 and fixed[1].x == 11 and fixed[2].x == 32


def test_canvas_primitives_and_text():
    canvas = Canvas(60, 30)
    canvas.fill(Rect(2, 2, 10, 5))
    assert canvas.image.getpixel((2, 2)) == 0
    canvas.pixel(50, 20)
    assert canvas.image.getpixel((50, 20)) == 0
    canvas.hline(0, 10, 20, dash=4)
    canvas.vline(30, 0, 10)
    canvas.outline(Rect(35, 10, 10, 8), width=2)
    canvas.text("Hi", 2, 14, scale=1)
    canvas.text_block("A longer message", Rect(0, 16, 40, 14), max_lines=2)
    assert DEFAULT_FONT.measure("Hi") > 0
    assert canvas.image.mode == "1"
    saved = canvas.copy()
    assert saved.image is not canvas.image
    before = canvas.image.getpixel((0, 0))
    canvas.invert(Rect(0, 0, 2, 2))
    assert canvas.image.getpixel((0, 0)) != before


def test_canvas_paste_and_patterns():
    canvas = Canvas(40, 30)
    source = Image.new("1", (4, 4), 1)
    source.putpixel((0, 0), 0)
    canvas.paste(source, 3, 3)
    assert canvas.image.getpixel((3, 3)) == 0
    canvas.pattern("checker")
    canvas.pattern("stripes")
    canvas.pattern("border")
    canvas.pattern("white")
    canvas.pattern("black")
    with pytest.raises(ValueError):
        canvas.pattern("unknown")


def test_font_truncation_and_ellipsis():
    assert DEFAULT_FONT.truncate("abcdefghij", 20) == "ab…"
    assert DEFAULT_FONT.wrap("one two three four", 40, max_lines=2)
    assert DEFAULT_FONT.max_chars(30) >= 1
    assert DEFAULT_FONT.line_height() >= DEFAULT_FONT.height
