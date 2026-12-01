"""One consistent expression vocabulary shared by every character pack."""

from __future__ import annotations

from dataclasses import dataclass

from domogotchi.domain.emotion import Emotion


@dataclass(frozen=True)
class Expression:
    eyes: str
    mouth: str
    brows: str | None = None
    pose: str = "normal"


EXPRESSIONS: dict[Emotion, Expression] = {
    Emotion.HAPPY: Expression("happy", "smile"),
    Emotion.EXCITED: Expression("wide", "open_smile", pose="bounce"),
    Emotion.SLEEPY: Expression("half", "yawn", pose="slumped"),
    Emotion.SLEEPING: Expression("closed", "small", pose="curled"),
    Emotion.SAD: Expression("sad", "frown", pose="slumped"),
    Emotion.SWEATING: Expression("wide", "small", brows="worried", pose="slumped"),
    Emotion.SICK: Expression("cross", "wavy", pose="slumped"),
    Emotion.THIRSTY: Expression("sad", "tongue", brows="worried"),
    Emotion.UNCOMFORTABLE: Expression("squint", "grit", brows="worried"),
    Emotion.ANGRY: Expression("angry", "grit", brows="angry"),
    Emotion.PROUD: Expression("happy", "smile", pose="proud"),
    Emotion.WORRIED: Expression("wide", "small", brows="worried"),
    Emotion.SCARED: Expression("wide", "scream", brows="worried", pose="bounce"),
    Emotion.PANICKED: Expression("wide", "scream", brows="worried", pose="bounce"),
    Emotion.CONFUSED: Expression("lookup", "wavy", pose="slumped"),
    Emotion.BUSY: Expression("focused", "flat"),
    Emotion.THINKING: Expression("lookup", "small"),
    Emotion.LOVE: Expression("heart", "smile", pose="bounce"),
    Emotion.BORED: Expression("half", "flat", pose="slumped"),
}

# ASCII faces used by the classic pack.  Every emotion has a distinct face.
ASCII_FACES: dict[Emotion, str] = {
    Emotion.HAPPY: "( ^_^ )",
    Emotion.EXCITED: "( ^o^ )",
    Emotion.SLEEPY: "( -_- )z",
    Emotion.SLEEPING: "( u_u )",
    Emotion.SAD: "( ;_; )",
    Emotion.SWEATING: "( ;o; )",
    Emotion.SICK: "( x_x )",
    Emotion.THIRSTY: "( o_o )~",
    Emotion.UNCOMFORTABLE: "( >_< )",
    Emotion.ANGRY: "( >_< )#",
    Emotion.PROUD: "( ^_^ )/",
    Emotion.WORRIED: "( o_o )?",
    Emotion.SCARED: "( O_O )!",
    Emotion.PANICKED: "( >O< )!!",
    Emotion.CONFUSED: "( o_O )?",
    Emotion.BUSY: "( -_- )~",
    Emotion.THINKING: "( o_o )...",
    Emotion.LOVE: "( ^3^ )",
    Emotion.BORED: "( -_- )",
}
