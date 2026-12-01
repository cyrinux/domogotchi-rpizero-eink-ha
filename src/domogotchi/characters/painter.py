"""Integer-scaled pixel drawing helpers for character packs."""

from __future__ import annotations

import math

from domogotchi.render.canvas import BLACK, WHITE, Canvas
from domogotchi.render.layout import Rect


class PixelPainter:
    """Draws on a small virtual pixel grid, scaled into a screen rectangle.

    Characters are authored on a coarse grid (for example 32x26).  The grid is
    scaled by an integer factor and centered, which keeps every edge crisp on a
    1-bit display at any resolution.
    """

    def __init__(self, canvas: Canvas, rect: Rect, grid_width: int, grid_height: int):
        self.canvas = canvas
        self.rect = rect
        self.grid_width = grid_width
        self.grid_height = grid_height
        self.unit = max(1, min(rect.w // grid_width, rect.h // grid_height))
        self.width = grid_width * self.unit
        self.height = grid_height * self.unit
        self.x = rect.x + (rect.w - self.width) // 2
        self.y = rect.y + (rect.h - self.height) // 2

    def _screen(self, gx: int, gy: int) -> tuple[int, int]:
        return self.x + gx * self.unit, self.y + gy * self.unit

    def pixel(self, gx: int, gy: int, value: int = BLACK) -> None:
        if 0 <= gx < self.grid_width and 0 <= gy < self.grid_height:
            x, y = self._screen(gx, gy)
            self.canvas.fill(Rect(x, y, self.unit, self.unit), value)

    def fill(self, gx: int, gy: int, gw: int, gh: int, value: int = BLACK) -> None:
        if gw <= 0 or gh <= 0:
            return
        x, y = self._screen(gx, gy)
        self.canvas.fill(Rect(x, y, gw * self.unit, gh * self.unit), value)

    def hline(self, gx: int, gy: int, length: int, value: int = BLACK) -> None:
        self.fill(gx, gy, length, 1, value)

    def vline(self, gx: int, gy: int, length: int, value: int = BLACK) -> None:
        self.fill(gx, gy, 1, length, value)

    def line(self, x0: int, y0: int, x1: int, y1: int, value: int = BLACK) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        error = dx + dy
        while True:
            self.pixel(x0, y0, value)
            if x0 == x1 and y0 == y1:
                break
            double = 2 * error
            if double >= dy:
                error += dy
                x0 += sx
            if double <= dx:
                error += dx
                y0 += sy

    def outline_rect(self, gx: int, gy: int, gw: int, gh: int, value: int = BLACK) -> None:
        self.hline(gx, gy, gw, value)
        self.hline(gx, gy + gh - 1, gw, value)
        self.vline(gx, gy, gh, value)
        self.vline(gx + gw - 1, gy, gh, value)

    def fill_rect(self, gx: int, gy: int, gw: int, gh: int, value: int = BLACK) -> None:
        self.fill(gx, gy, gw, gh, value)

    def rounded_rect(
        self,
        gx: int,
        gy: int,
        gw: int,
        gh: int,
        radius: int,
        *,
        fill_body: bool = False,
        value: int = BLACK,
    ) -> None:
        radius = max(0, min(radius, gw // 2, gh // 2))
        if radius == 0:
            self.outline_rect(gx, gy, gw, gh, value)
            return
        self.hline(gx + radius, gy, gw - 2 * radius, value)
        self.hline(gx + radius, gy + gh - 1, gw - 2 * radius, value)
        self.vline(gx, gy + radius, gh - 2 * radius, value)
        self.vline(gx + gw - 1, gy + radius, gh - 2 * radius, value)
        for i in range(radius + 1):
            offset = int(round(radius - math.sqrt(max(0.0, radius * radius - (radius - i) ** 2))))
            self.pixel(gx + offset, gy + i, value)
            self.pixel(gx + gw - 1 - offset, gy + i, value)
            self.pixel(gx + offset, gy + gh - 1 - i, value)
            self.pixel(gx + gw - 1 - offset, gy + gh - 1 - i, value)
        if fill_body:
            for yy in range(gy + radius, gy + gh - radius):
                self.hline(gx + 1, yy, gw - 2, value)

    def circle(
        self, cx: int, cy: int, radius: int, *, filled: bool = False, value: int = BLACK
    ) -> None:
        radius = max(0, int(radius))
        for dy in range(-radius, radius + 1):
            span = int(round(math.sqrt(max(0, radius * radius - dy * dy))))
            if filled:
                self.hline(cx - span, cy + dy, span * 2 + 1, value)
            else:
                if abs(dy) == radius:
                    self.hline(cx - span, cy + dy, span * 2 + 1, value)
                else:
                    self.pixel(cx - span, cy + dy, value)
                    self.pixel(cx + span, cy + dy, value)

    def erase_rect(self, gx: int, gy: int, gw: int, gh: int) -> None:
        self.fill(gx, gy, gw, gh, WHITE)

    def sprite(self, rows: list[str], gx: int, gy: int) -> None:
        for row_index, row in enumerate(rows):
            for column_index, char in enumerate(row):
                if char == "#":
                    self.pixel(gx + column_index, gy + row_index, BLACK)
                elif char == "o":
                    self.pixel(gx + column_index, gy + row_index, WHITE)


def draw_eye(painter: PixelPainter, cx: int, cy: int, kind: str, side: str = "left") -> None:
    """Draw a 3x3-ish eye centered at grid coordinate (cx, cy)."""
    p = painter
    if kind in {"normal", "focused"}:
        p.fill(cx - 1, cy - 1, 3, 2)
    elif kind == "happy":
        p.pixel(cx, cy - 1)
        p.pixel(cx - 1, cy)
        p.pixel(cx + 1, cy)
    elif kind == "closed":
        p.hline(cx - 1, cy, 3)
    elif kind == "half":
        p.hline(cx - 1, cy, 3)
        p.pixel(cx, cy - 1)
    elif kind == "wide":
        p.outline_rect(cx - 1, cy - 1, 3, 3)
        p.pixel(cx, cy, WHITE)
    elif kind == "sad" or kind == "angry":
        shift = -1 if side == "left" else 1
        p.pixel(cx + shift, cy - 1)
        p.pixel(cx, cy)
        p.pixel(cx - shift, cy + 1)
    elif kind == "cross":
        p.line(cx - 1, cy - 1, cx + 1, cy + 1)
        p.line(cx + 1, cy - 1, cx - 1, cy + 1)
    elif kind == "heart":
        p.sprite(["##.##", ".###.", "..#.."], cx - 2, cy - 1)
    elif kind == "lookup":
        p.fill(cx - 1, cy - 2, 2, 2)
    elif kind == "squint":
        p.hline(cx - 1, cy, 3)
        p.pixel(cx - 1, cy - 1)
        p.pixel(cx + 1, cy - 1)
    elif kind == "dizzy":
        p.sprite(["###", "#..", ".##"], cx - 1, cy - 1)
    elif kind == "wink":
        p.hline(cx - 1, cy, 3)
    else:
        p.fill(cx - 1, cy - 1, 3, 2)


def draw_brow(painter: PixelPainter, cx: int, cy: int, kind: str, side: str = "left") -> None:
    if kind == "angry":
        if side == "left":
            painter.line(cx - 2, cy - 1, cx + 1, cy)
        else:
            painter.line(cx + 2, cy - 1, cx - 1, cy)
    elif kind == "worried":
        if side == "left":
            painter.line(cx - 2, cy, cx + 1, cy - 1)
        else:
            painter.line(cx + 2, cy, cx - 1, cy - 1)
    else:
        painter.hline(cx - 1, cy - 1, 3)


def draw_mouth(painter: PixelPainter, cx: int, cy: int, kind: str) -> None:
    p = painter
    if kind == "smile":
        p.pixel(cx - 2, cy - 1)
        p.pixel(cx + 2, cy - 1)
        p.hline(cx - 1, cy, 3)
    elif kind == "open_smile":
        p.fill(cx - 2, cy - 1, 5, 3)
        p.pixel(cx - 2, cy - 1)
        p.pixel(cx + 2, cy - 1)
        p.pixel(cx - 2, cy + 1, WHITE)
        p.pixel(cx + 2, cy + 1, WHITE)
    elif kind == "frown":
        p.pixel(cx - 2, cy)
        p.pixel(cx + 2, cy)
        p.hline(cx - 1, cy - 1, 3)
    elif kind == "flat":
        p.hline(cx - 2, cy, 5)
    elif kind == "wavy":
        p.pixel(cx - 2, cy)
        p.pixel(cx - 1, cy + 1)
        p.pixel(cx, cy)
        p.pixel(cx + 1, cy + 1)
        p.pixel(cx + 2, cy)
    elif kind == "grit":
        p.outline_rect(cx - 2, cy - 1, 5, 3)
        p.vline(cx - 1, cy, 1)
        p.vline(cx, cy, 1)
        p.vline(cx + 1, cy, 1)
    elif kind == "tongue":
        p.pixel(cx - 2, cy - 1)
        p.pixel(cx + 2, cy - 1)
        p.hline(cx - 1, cy, 3)
        p.fill(cx, cy + 1, 1, 2)
    elif kind == "yawn":
        p.outline_rect(cx - 1, cy - 1, 3, 3)
    elif kind == "scream":
        p.fill(cx - 2, cy - 1, 5, 4)
        p.pixel(cx - 2, cy + 1, WHITE)
        p.pixel(cx + 2, cy + 1, WHITE)
    elif kind == "small":
        p.hline(cx - 1, cy, 3)
    elif kind == "smirk":
        p.pixel(cx - 2, cy)
        p.hline(cx - 1, cy + 1, 3)
        p.pixel(cx + 2, cy)
    elif kind == "pout":
        p.pixel(cx - 1, cy)
        p.pixel(cx + 1, cy)
        p.pixel(cx, cy + 1)
    else:
        p.hline(cx - 1, cy, 3)


def draw_face(
    painter: PixelPainter,
    *,
    eyes: str,
    mouth: str,
    eye_left: int,
    eye_right: int,
    eye_y: int,
    mouth_x: int,
    mouth_y: int,
    brows: str | None = None,
) -> None:
    if brows:
        draw_brow(painter, eye_left, eye_y - 3, brows, "left")
        draw_brow(painter, eye_right, eye_y - 3, brows, "right")
    draw_eye(painter, eye_left, eye_y, eyes, "left")
    draw_eye(painter, eye_right, eye_y, eyes, "right")
    draw_mouth(painter, mouth_x, mouth_y, mouth)
