"""Optional GPIO buttons; gracefully absent on desktop and when permissions fail."""

from __future__ import annotations

import contextlib
import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional

from domogotchi.config.model import ButtonConfig

LOG = logging.getLogger(__name__)


@dataclass
class _ButtonState:
    config: ButtonConfig
    pressed_since: Optional[float] = None
    long_fired: bool = False
    last_pressed: bool = False


class ButtonManager:
    """Polling button reader using BCM numbering and pull-up inputs.

    Buttons are wired to ground (active-low), which is the common Pwnagotchi
    setup.  Actions are delivered as strings to ``on_action``.
    """

    def __init__(
        self,
        buttons: tuple[ButtonConfig, ...],
        on_action: Callable[[str], None],
    ):
        self.buttons = buttons
        self.on_action = on_action
        self._gpio = None
        self._states: list[_ButtonState] = []
        self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> None:
        if not self.buttons:
            return
        try:
            import RPi.GPIO as GPIO  # type: ignore
        except (ImportError, RuntimeError) as exc:
            LOG.warning("GPIO buttons disabled: RPi.GPIO is unavailable (%s)", exc)
            return
        try:
            GPIO.setwarnings(False)
            GPIO.setmode(GPIO.BCM)
            for button in self.buttons:
                GPIO.setup(button.pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            self._gpio = GPIO
            self._states = [_ButtonState(button) for button in self.buttons]
            self._available = True
            LOG.info("GPIO buttons enabled on pins %s", ", ".join(str(b.pin) for b in self.buttons))
        except (RuntimeError, ValueError) as exc:
            LOG.warning("GPIO buttons disabled: %s", exc)
            self._available = False

    def poll(self, now: Optional[float] = None) -> list[str]:
        if not self._available or self._gpio is None:
            return []
        now = time.monotonic() if now is None else now
        actions: list[str] = []
        for state in self._states:
            try:
                level = self._gpio.input(state.config.pin)
            except (RuntimeError, ValueError) as exc:
                LOG.warning("GPIO read failed on pin %s: %s", state.config.pin, exc)
                continue
            pressed = level == 0
            if pressed and not state.last_pressed:
                state.pressed_since = now
                state.long_fired = False
                if state.config.long_press_ms <= 0 and state.config.edge in ("falling", "both"):
                    actions.append(state.config.action)
            elif pressed and state.last_pressed and state.config.long_press_ms > 0:
                if (
                    state.pressed_since is not None
                    and not state.long_fired
                    and (now - state.pressed_since) * 1000 >= state.config.long_press_ms
                ):
                    actions.append(state.config.action)
                    state.long_fired = True
            elif not pressed and state.last_pressed:
                if state.config.edge in ("rising", "both") and not state.long_fired:
                    actions.append(state.config.action)
                state.pressed_since = None
                state.long_fired = False
            state.last_pressed = pressed
        return actions

    def close(self) -> None:
        if self._gpio is not None:
            with contextlib.suppress(RuntimeError, ValueError):
                self._gpio.cleanup([button.pin for button in self.buttons])
        self._available = False
        self._gpio = None
