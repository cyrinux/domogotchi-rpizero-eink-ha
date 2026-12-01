"""1-bit pixel canvas: bitmap text, sprites and simple shapes."""

from __future__ import annotations

from typing import Iterable, Optional, Sequence

from PIL import Image, ImageDraw

from domogotchi.render.font import DEFAULT_FONT, BitmapFont
from domogotchi.render.layout import Rect

BLACK = 0
WHITE = 1


class Canvas:
    """A 1-bit drawing surface with a deliberately tiny API.

    Pillow mode "1" uses 0 for black and 255 for white when converted, but its
    internal pixel values are 0 and 1.  Drawing helpers use 0/1 consistently.
    """

    def __init__(self, width: int, height: int, *, background: int = WHITE):
        if width < 1 or height < 1:
            raise ValueError("canvas dimensions must be positive")
        self.width = width
        self.height = height
        self.image = Image.new("1", (width, height), background)
        self.draw = ImageDraw.Draw(self.image)

    @property
    def bounds(self) -> Rect:
        return Rect(0, 0, self.width, self.height)

    def pixel(self, x: int, y: int, value: int = BLACK) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.image.putpixel((int(x), int(y)), int(bool(value)))

    def fill(self, rect: Rect, value: int = BLACK) -> None:
        if rect.empty:
            return
        self.draw.rectangle(
            [rect.x, rect.y, rect.right - 1, rect.bottom - 1],
            fill=int(bool(value)),
        )

    def outline(self, rect: Rect, value: int = BLACK, width: int = 1) -> None:
        if rect.empty:
            return
        for offset in range(max(1, width)):
            x0, y0 = rect.x + offset, rect.y + offset
            x1, y1 = rect.right - 1 - offset, rect.bottom - 1 - offset
            if x1 < x0 or y1 < y0:
                break
            self.draw.rectangle([x0, y0, x1, y1], outline=int(bool(value)))

    def hline(
        self, x: int, y: int, width: int, value: int = BLACK, dash: Optional[int] = None
    ) -> None:
        if width <= 0 or not (0 <= y < self.height):
            return
        if dash:
            step = max(1, int(dash))
            for offset in range(0, width, step * 2):
                self.draw.line(
                    [(x + offset, y), (min(x + offset + step - 1, x + width - 1), y)],
                    fill=int(bool(value)),
                )
        else:
            self.draw.line([(x, y), (x + width - 1, y)], fill=int(bool(value)))

    def vline(self, x: int, y: int, height: int, value: int = BLACK) -> None:
        if height <= 0 or not (0 <= x < self.width):
            return
        self.draw.line([(x, y), (x, y + height - 1)], fill=int(bool(value)))

    def line(self, x0: int, y0: int, x1: int, y1: int, value: int = BLACK) -> None:
        self.draw.line([(x0, y0), (x1, y1)], fill=int(bool(value)))

    def sprite(
        self,
        rows: Sequence[str],
        x: int,
        y: int,
        *,
        scale: int = 1,
        black: str = "#",
        white: str = "o",
    ) -> None:
        scale = max(1, int(scale))
        for row_index, row in enumerate(rows):
            for column_index, char in enumerate(row):
                if char not in (black, white):
                    continue
                px = x + column_index * scale
                py = y + row_index * scale
                if char == black:
                    self.fill(Rect(px, py, scale, scale), BLACK)
                else:
                    self.fill(Rect(px, py, scale, scale), WHITE)

    def text(
        self,
        text: str,
        x: int,
        y: int,
        *,
        scale: int = 1,
        anchor: str = "left",
        value: int = BLACK,
        font: BitmapFont = DEFAULT_FONT,
    ) -> int:
        """Draw one line of bitmap text and return its advance width."""
        scale = max(1, int(scale))
        width = font.measure(text, scale)
        if anchor == "center":
            x -= width // 2
        elif anchor == "right":
            x -= width
        if y + font.height * scale <= 0:
            return width
        for index, char in enumerate(text):
            glyph = font.glyph_rows(char)
            for row_index, row in enumerate(glyph):
                for column_index, char_pixel in enumerate(row):
                    if char_pixel == "#":
                        px = x + (index * font.advance(scale)) + column_index * scale
                        py = y + row_index * scale
                        self.fill(Rect(px, py, scale, scale), value)
        return width

    def text_block(
        self,
        text: str,
        rect: Rect,
        *,
        scale: int = 1,
        align: str = "left",
        valign: str = "top",
        max_lines: Optional[int] = None,
        line_gap: int = 2,
        value: int = BLACK,
        font: BitmapFont = DEFAULT_FONT,
    ) -> int:
        """Wrap and draw text inside a rectangle; returns the used height."""
        scale = max(1, int(scale))
        lines = font.wrap(text, rect.w, scale, max_lines=max_lines)
        if not lines:
            return 0
        line_height = font.height * scale + line_gap * scale
        total_height = len(lines) * line_height - line_gap * scale
        if valign == "middle":
            y = rect.y + max(0, (rect.h - total_height) // 2)
        elif valign == "bottom":
            y = rect.bottom - total_height
        else:
            y = rect.y
        for index, line in enumerate(lines):
            line_width = font.measure(line, scale)
            if align == "center":
                x = rect.x + max(0, (rect.w - line_width) // 2)
            elif align == "right":
                x = rect.right - line_width
            else:
                x = rect.x
            self.text(line, x, y + index * line_height, scale=scale, value=value, font=font)
        return max(0, min(total_height, rect.h))

    def paste(self, source: Image.Image, x: int, y: int) -> None:
        """Paste a 1-bit image, preserving its white background."""
        if source.mode != "1":
            source = source.convert("1")
        self.image.paste(source, (int(x), int(y)))

    def invert(self, rect: Optional[Rect] = None) -> None:
        area = rect or self.bounds
        for yy in range(area.y, min(area.bottom, self.height)):
            for xx in range(area.x, min(area.right, self.width)):
                self.image.putpixel((xx, yy), 1 - self.image.getpixel((xx, yy)))

    def border(self, rect: Optional[Rect] = None, width: int = 1) -> None:
        self.outline(rect or self.bounds, width=width)

    def save(self, path: str) -> None:
        self.image.save(path)

    def copy(self) -> Canvas:
        clone = Canvas(self.width, self.height)
        clone.image = self.image.copy()
        clone.draw = ImageDraw.Draw(clone.image)
        return clone

    def to_bytes(self) -> bytes:
        return self.image.tobytes()

    def pattern(self, kind: str) -> None:
        """Fill with a diagnostic pattern (used by display-test)."""
        if kind == "stripes":
            for yy in range(self.height):
                if yy % 4 < 2:
                    self.hline(0, yy, self.width)
        elif kind == "checker":
            cell = max(2, min(self.width, self.height) // 16)
            for yy in range(0, self.height, cell):
                for xx in range(0, self.width, cell):
                    if ((xx // cell) + (yy // cell)) % 2 == 0:
                        self.fill(
                            Rect(xx, yy, min(cell, self.width - xx), min(cell, self.height - yy))
                        )
        elif kind == "border":
            self.border(width=2)
            self.hline(0, self.height // 2, self.width)
            self.vline(self.width // 2, 0, self.height)
        elif kind == "white":
            self.fill(self.bounds, WHITE)
        elif kind == "black":
            self.fill(self.bounds, BLACK)
        else:
            raise ValueError("unknown pattern; use stripes, checker, border, white or black")


def blank_canvas(width: int, height: int) -> Canvas:
    return Canvas(width, height)


def sprite_size(rows: Iterable[str], scale: int = 1) -> tuple[int, int]:
    rows = list(rows)
    width = max((len(row) for row in rows), default=0)
    return width * scale, len(rows) * scale
