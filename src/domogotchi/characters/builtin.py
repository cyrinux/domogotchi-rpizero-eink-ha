"""The five original built-in character packs."""

from __future__ import annotations

from domogotchi.characters.base import AsciiCharacter, CharacterPack, PixelCharacter
from domogotchi.characters.expressions import Expression
from domogotchi.characters.painter import PixelPainter, draw_face
from domogotchi.domain.emotion import Emotion
from domogotchi.render.canvas import BLACK, WHITE


class CatCharacter(PixelCharacter):
    id = "cat"
    name = "Pixel Cat"
    description = "A whiskered monochrome cat with a tail for every mood."
    eye_left = 10
    eye_right = 20
    eye_y = 9
    mouth_x = 15
    mouth_y = 13

    def draw_body(self, painter: PixelPainter, emotion: Emotion) -> None:
        p = painter
        # Ears, then the rounded head.
        p.line(3, 6, 6, 1)
        p.line(6, 1, 10, 5)
        p.line(19, 5, 23, 1)
        p.line(23, 1, 26, 6)
        p.rounded_rect(3, 4, 24, 13, radius=4)
        # Inner ears.
        p.pixel(7, 3, WHITE)
        p.pixel(22, 3, WHITE)
        # Whiskers.
        p.hline(0, 9, 3)
        p.hline(0, 12, 3)
        p.hline(27, 9, 3)
        p.hline(27, 12, 3)
        # Chest and front paws.
        p.rounded_rect(10, 16, 10, 3, radius=1)
        p.vline(12, 18, 2)
        p.vline(17, 18, 2)
        # Curled tail.
        p.line(25, 17, 28, 15)
        p.line(28, 15, 27, 19)
        p.line(27, 19, 24, 19)

    def draw_character_face(
        self, painter: PixelPainter, expression: Expression, emotion: Emotion
    ) -> None:
        painter.sprite(["#.#", ".#."], 14, 11)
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


class RobotCharacter(PixelCharacter):
    id = "robot"
    name = "Small Robot"
    description = "A boxy helper with an antenna, rivets and a glowing pixel screen."
    eye_left = 10
    eye_right = 20
    eye_y = 8
    mouth_x = 15
    mouth_y = 11

    def draw_body(self, painter: PixelPainter, emotion: Emotion) -> None:
        p = painter
        # Antenna.
        p.pixel(15, 0)
        p.vline(15, 1, 3)
        p.fill(14, 0, 3, 1)
        # Head and screen.
        p.rounded_rect(4, 3, 22, 12, radius=2)
        p.erase_rect(7, 5, 16, 8)
        p.outline_rect(7, 5, 16, 8)
        # Side ears and bolts.
        p.fill_rect(1, 8, 3, 4)
        p.fill_rect(26, 8, 3, 4)
        p.pixel(5, 5)
        p.pixel(24, 5)
        p.pixel(5, 13)
        p.pixel(24, 13)
        # Neck and shoulders.
        p.vline(15, 15, 2)
        p.rounded_rect(9, 17, 12, 2, radius=1)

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
        # A tiny status LED in the corner of the screen.
        led = WHITE if emotion is Emotion.SLEEPING else BLACK
        painter.pixel(8, 6, led)


class GhostCharacter(PixelCharacter):
    id = "ghost"
    name = "Ghost"
    description = "A soft sheet ghost with a scalloped hem and tiny floating arms."
    eye_left = 11
    eye_right = 19
    eye_y = 7
    mouth_x = 15
    mouth_y = 11

    def draw_body(self, painter: PixelPainter, emotion: Emotion) -> None:
        p = painter
        p.rounded_rect(4, 2, 22, 13, radius=8)
        # Scalloped hem.
        p.hline(4, 14, 22)
        for x in (5, 9, 13, 17, 21):
            p.pixel(x, 15)
            p.pixel(x + 1, 16)
            p.pixel(x + 2, 15)
        # Floating arms.
        p.circle(1, 10, 3)
        p.circle(28, 10, 3)
        # Small highlights.
        p.pixel(7, 4, WHITE)
        p.pixel(8, 3, WHITE)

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


class HamsterCharacter(PixelCharacter):
    id = "hamster"
    name = "Hamster"
    description = "A round cheeked hamster who takes home comfort very seriously."
    eye_left = 10
    eye_right = 20
    eye_y = 8
    mouth_x = 15
    mouth_y = 13

    def draw_body(self, painter: PixelPainter, emotion: Emotion) -> None:
        p = painter
        p.circle(15, 10, 8)
        p.circle(7, 3, 3)
        p.circle(23, 3, 3)
        # Little paws.
        p.circle(8, 18, 2)
        p.circle(22, 18, 2)
        # Cheek fluff and whiskers.
        p.pixel(4, 11)
        p.pixel(26, 11)
        p.hline(0, 12, 3)
        p.hline(0, 14, 3)
        p.hline(27, 12, 3)
        p.hline(27, 14, 3)

    def draw_character_face(
        self, painter: PixelPainter, expression: Expression, emotion: Emotion
    ) -> None:
        # Nose and cheek dimples.
        painter.sprite(["##", "##"], 14, 11)
        painter.pixel(6, 13)
        painter.pixel(24, 13)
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


BUILTIN_PACKS: dict[str, CharacterPack] = {
    "ascii": AsciiCharacter(),
    "cat": CatCharacter(),
    "robot": RobotCharacter(),
    "ghost": GhostCharacter(),
    "hamster": HamsterCharacter(),
}
