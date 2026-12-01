"""Character pack interface and shared pixel-character base class."""

from __future__ import annotations

from domogotchi.characters.expressions import EXPRESSIONS, Expression
from domogotchi.characters.painter import PixelPainter, draw_face
from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion, coerce_emotion
from domogotchi.render.canvas import Canvas
from domogotchi.render.font import DEFAULT_FONT
from domogotchi.render.layout import Rect


class CharacterPackError(ValueError):
    pass


class CharacterPack:
    """A character pack renders one expression per supported emotion."""

    id: str = "abstract"
    name: str = "Abstract"
    author: str = "Domogotchi contributors"
    version: str = "1.0"
    description: str = ""

    def available_emotions(self) -> set[Emotion]:
        return set(ALL_EMOTIONS)

    def render(self, canvas: Canvas, rect: Rect, emotion: Emotion | str) -> None:
        raise NotImplementedError

    def validate(self) -> None:
        missing = set(ALL_EMOTIONS) - self.available_emotions()
        if missing:
            raise CharacterPackError(
                f"character {self.id!r} is missing expressions for: "
                f"{', '.join(sorted(item.value for item in missing))}"
            )

    def _coerce(self, emotion: Emotion | str) -> Emotion:
        parsed = coerce_emotion(emotion)
        if parsed is None:
            raise CharacterPackError(f"unknown emotion {emotion!r}")
        return parsed


class PixelCharacter(CharacterPack):
    """Base class for the built-in procedural pixel characters."""

    grid_width = 30
    grid_height = 20
    eye_left = 10
    eye_right = 20
    eye_y = 9
    mouth_x = 15
    mouth_y = 13

    def render(self, canvas: Canvas, rect: Rect, emotion: Emotion | str) -> None:
        parsed = self._coerce(emotion)
        expression = EXPRESSIONS[parsed]
        offset = _POSE_OFFSETS.get(expression.pose, (0, 0))
        shifted = rect
        if offset != (0, 0):
            x = max(canvas.bounds.x, min(rect.x + offset[0], canvas.bounds.right - rect.w))
            y = max(canvas.bounds.y, min(rect.y + offset[1], canvas.bounds.bottom - rect.h))
            shifted = Rect(x, y, rect.w, rect.h)
        painter = PixelPainter(canvas, shifted, self.grid_width, self.grid_height)
        self.draw_body(painter, parsed)
        self.draw_character_face(painter, expression, parsed)

    def draw_body(self, painter: PixelPainter, emotion: Emotion) -> None:
        raise NotImplementedError

    def draw_character_face(
        self, painter: PixelPainter, expression: Expression, emotion: Emotion
    ) -> None:
        draw_face(
            painter,
            eyes=expression.eyes,
            mouth=expression.mouth,
            eye_left=self.eye_left,
            eye_right=self.eye_right,
            eye_y=self.eye_y,
            mouth_x=self.mouth_x,
            mouth_y=self.mouth_y,
            brows=expression.brows,
        )


_POSE_OFFSETS = {
    "normal": (0, 0),
    "bounce": (0, -2),
    "slumped": (0, 1),
    "curled": (0, 2),
    "proud": (0, -1),
}


class AsciiCharacter(CharacterPack):
    """The classic, immediately recognizable ASCII creature."""

    id = "ascii"
    name = "Classic ASCII"
    author = "Domogotchi contributors"
    version = "1.0"
    description = "A friendly face made only of characters, inspired by terminal companions."

    def render(self, canvas: Canvas, rect: Rect, emotion: Emotion | str) -> None:
        from domogotchi.characters.expressions import ASCII_FACES

        parsed = self._coerce(emotion)
        face = ASCII_FACES[parsed]
        border = "+" + "-" * (len(face) + 2) + "+"
        lines = [border, "| " + face + " |", border]
        max_width = max(DEFAULT_FONT.measure(line, 1) for line in lines)
        max_height = len(lines) * DEFAULT_FONT.height + (len(lines) - 1) * 2
        scale = 1
        for candidate in (4, 3, 2, 1):
            if max_width * candidate <= rect.w and max_height * candidate <= rect.h:
                scale = candidate
                break
        y = rect.y + max(0, (rect.h - max_height * scale) // 2)
        for index, line in enumerate(lines):
            canvas.text(
                line,
                rect.x + (rect.w - DEFAULT_FONT.measure(line, scale)) // 2,
                y + index * (DEFAULT_FONT.height + 2) * scale,
                scale=scale,
            )
