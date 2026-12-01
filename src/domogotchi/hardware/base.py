"""Display backend interface and memory/simulator display."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PIL import Image

from domogotchi.config.model import Config
from domogotchi.hardware.models import DisplayInfo, resolve_display_model


class DisplayError(RuntimeError):
    """A recoverable display failure (SPI, busy pin or driver import)."""


@dataclass(frozen=True)
class DisplayCapabilities:
    model: str
    width: int
    height: int
    partial_refresh: bool
    recommended_full_refresh: float
    recommended_partial_limit: int


class DisplayBackend:
    @property
    def capabilities(self) -> DisplayCapabilities:
        raise NotImplementedError

    def initialize(self) -> None:
        raise NotImplementedError

    def display(self, image: Image.Image, *, partial: bool = True) -> None:
        raise NotImplementedError

    def sleep(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


def orient_for_panel(image: Image.Image, orientation: int) -> Image.Image:
    """Rotate a logical frame for the configured panel orientation.

    0 and 180 keep the landscape frame; 90 and 270 produce the portrait buffer
    that Waveshare drivers accept directly.  Positive values are degrees
    counter-clockwise, matching Pillow's ``Image.rotate``.
    """
    if image.mode != "1":
        image = image.convert("1")
    if orientation == 0:
        return image.copy()
    return image.rotate(orientation, expand=True)


class SimulatedDisplay(DisplayBackend):
    """Stores exact panel frames, optionally saves PNGs, and never touches SPI."""

    def __init__(
        self,
        config: Config,
        *,
        save_frames: bool = False,
        frames_dir: Optional[Path] = None,
        on_frame: Optional[Callable[[Image.Image], None]] = None,
    ):
        self.config = config
        self.info = resolve_display_model("simulator")
        self._width = config.display.effective_width
        self._height = config.display.effective_height
        self._image: Optional[Image.Image] = None
        self._lock = threading.Lock()
        self._save_frames = save_frames
        self._frames_dir = Path(frames_dir or config.simulator.frames_dir)
        self._on_frame = on_frame
        self._counter = 0
        self.asleep = False
        self.refresh_count = 0
        self.full_refresh_count = 0

    @property
    def capabilities(self) -> DisplayCapabilities:
        return DisplayCapabilities(
            model="simulator",
            width=self._width,
            height=self._height,
            partial_refresh=True,
            recommended_full_refresh=self.info.recommended_full_refresh,
            recommended_partial_limit=self.info.recommended_partial_limit,
        )

    def initialize(self) -> None:
        self.asleep = False

    def display(self, image: Image.Image, *, partial: bool = True) -> None:
        panel = orient_for_panel(image, self.config.display.orientation)
        with self._lock:
            self._image = panel.copy()
            self.refresh_count += 1
            if not partial:
                self.full_refresh_count += 1
            self.asleep = False
            counter = self._counter
            self._counter += 1
        if self._save_frames:
            self._frames_dir.mkdir(parents=True, exist_ok=True)
            panel.save(self._frames_dir / f"frame-{counter:06d}.png")
        if self._on_frame is not None:
            self._on_frame(panel)

    def sleep(self) -> None:
        self.asleep = True

    def close(self) -> None:
        self.asleep = True

    def current_frame(self) -> Optional[Image.Image]:
        with self._lock:
            return self._image.copy() if self._image is not None else None

    def resize(self, width: int, height: int) -> None:
        self._width = max(32, min(1024, int(width)))
        self._height = max(32, min(1024, int(height)))
        with self._lock:
            self._image = None
        self.asleep = False

    def save_current(self, path: Path) -> Optional[Path]:
        frame = self.current_frame()
        if frame is None:
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.save(path)
        return path


class MemoryDisplay(DisplayBackend):
    """Tiny in-memory display for tests and CLI snapshot rendering."""

    def __init__(self, info: DisplayInfo, orientation: int = 0):
        self.info = info
        self.orientation = orientation
        self.frames: list[Image.Image] = []
        self.asleep = False

    @property
    def capabilities(self) -> DisplayCapabilities:
        return DisplayCapabilities(
            model=self.info.key,
            width=self.info.width,
            height=self.info.height,
            partial_refresh=self.info.partial_refresh,
            recommended_full_refresh=self.info.recommended_full_refresh,
            recommended_partial_limit=self.info.recommended_partial_limit,
        )

    def initialize(self) -> None:
        self.asleep = False

    def display(self, image: Image.Image, *, partial: bool = True) -> None:
        self.frames.append(orient_for_panel(image, self.orientation))
        self.asleep = False

    def sleep(self) -> None:
        self.asleep = True

    def close(self) -> None:
        pass

    @property
    def last(self) -> Optional[Image.Image]:
        return self.frames[-1] if self.frames else None


class SimulatorClock:
    """Small helper used in hardware tests to avoid sleeping."""

    def __init__(self):
        self._start = time.monotonic()

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._start
