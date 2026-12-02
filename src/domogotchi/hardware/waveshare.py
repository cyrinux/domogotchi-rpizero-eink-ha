"""Waveshare 2.13 inch display adapter around the official drivers."""

from __future__ import annotations

import importlib
import logging
import time
from typing import Any, Optional

from PIL import Image

from domogotchi.config.model import Config
from domogotchi.hardware.base import (
    DisplayBackend,
    DisplayCapabilities,
    DisplayError,
    orient_for_panel,
)
from domogotchi.hardware.models import resolve_display_model

LOG = logging.getLogger(__name__)

_DRIVER_MODULES = {
    "waveshare_2in13_v2": "domogotchi.hardware.waveshare_epd.epd2in13_V2",
    "waveshare_2in13_v3": "domogotchi.hardware.waveshare_epd.epd2in13_V3",
    "waveshare_2in13_v4": "domogotchi.hardware.waveshare_epd.epd2in13_V4",
}

# Panel RAM value for white, matching the official drivers' Clear() call.  On
# mode-1 images (0 = black, 255 = white) the panel expects the buffer inverted,
# so a raw 0xFF RAM value keeps stale pixels from showing during boot.
_WHITE_RAM = 0xFF


def blank_boot_frame(
    epd_module: Any,
    display_info: Any,
    *,
    spi_bus: int = 0,
    spi_device: int = 0,
    delay_s: float = 0.0,
) -> None:
    """Initialize the panel, drive it white and leave it in deep sleep.

    Used before the application starts (``domogotchi blank-display``) so the
    power-on image left in panel RAM is cleared instead of staying on screen.
    ``delay_s`` waits before sleeping so the e-paper has time to complete the
    refresh.  Errors are raised as :class:`DisplayError`.
    """
    epdconfig = importlib.import_module("domogotchi.hardware.waveshare_epd.epdconfig")
    epdconfig.configure_spi(spi_bus, spi_device)
    driver = epd_module.EPD()
    try:
        if display_info.key == "waveshare_2in13_v2":
            driver.init(driver.FULL_UPDATE)
            driver.Clear(_WHITE_RAM)
            driver.init(driver.PART_UPDATE)
        else:
            driver.init()
            driver.Clear(_WHITE_RAM)
        if delay_s > 0:
            time.sleep(delay_s)
        driver.sleep()
    except (OSError, RuntimeError, AttributeError, TypeError, ValueError) as exc:
        raise DisplayError(f"cannot blank Waveshare display: {exc}") from exc


class WaveshareDisplay(DisplayBackend):
    """Refresh policy owner for V2, V3 and V4 mono 2.13 inch panels."""

    def __init__(self, config: Config):
        self.config = config
        info = resolve_display_model(config.display.model)
        self.info = info
        self.driver = None
        self.epdconfig = None
        self._initialized = False
        self._needs_full = True
        self._partial_count = 0
        self._last_full_at: Optional[float] = None
        self._closed = False
        self.driver_kind = info.key.replace("waveshare_2in13_", "")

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
        if self._initialized:
            return
        try:
            driver_module = importlib.import_module(_DRIVER_MODULES[self.info.key])
            self.epdconfig = importlib.import_module("domogotchi.hardware.waveshare_epd.epdconfig")
            self.epdconfig.configure_spi(
                self.config.display.spi_bus, self.config.display.spi_device
            )
            self.driver = driver_module.EPD()
            self._initialize_driver()
            self._initialized = True
            LOG.info(
                "initialized Waveshare %s display (%s)",
                self.driver_kind.upper(),
                self.info.label,
            )
        except (ImportError, ModuleNotFoundError) as exc:
            raise DisplayError(
                "Waveshare driver dependencies are missing. Install gpiozero and spidev "
                "(Raspberry Pi OS packages python3-gpiozero python3-spidev) and enable SPI "
                "with raspi-config. "
                f"Original error: {exc}"
            ) from exc
        except (OSError, RuntimeError, AttributeError, TypeError, ValueError) as exc:
            self._initialized = False
            raise DisplayError(f"cannot initialize Waveshare display: {exc}") from exc

    def _initialize_driver(self) -> None:
        assert self.driver is not None
        if self.driver_kind == "v2":
            self.driver.init(self.driver.FULL_UPDATE)
            self.driver.Clear(0xFF)
            self.driver.init(self.driver.PART_UPDATE)
        else:
            self.driver.init()
            self.driver.Clear(0xFF)

    def display(self, image: Image.Image, *, partial: bool = True) -> None:
        if self._closed:
            raise DisplayError("display is closed")
        if not self._initialized:
            self.initialize()
        full = self._should_full_refresh(partial)
        panel = orient_for_panel(image, self.config.display.orientation)
        try:
            if self.driver_kind == "v2":
                self._display_v2(panel, full)
            else:
                self._display_v3_v4(panel, full)
            self._record_refresh(full)
        except DisplayError:
            raise
        except (OSError, RuntimeError, AttributeError, TypeError, ValueError) as exc:
            LOG.error("display refresh failed: %s; reinitializing SPI", exc)
            self._initialized = False
            try:
                self.initialize()
                if self.driver_kind == "v2":
                    self._display_v2(panel, True)
                else:
                    self._display_v3_v4(panel, True)
                self._record_refresh(True)
                LOG.info("display recovered after SPI error with a full refresh")
            except Exception as retry_exc:
                raise DisplayError(f"display refresh failed twice: {retry_exc}") from retry_exc

    def _display_v2(self, image: Image.Image, full: bool) -> None:
        assert self.driver is not None
        buffer = self.driver.getbuffer(image)
        if full:
            self.driver.init(self.driver.FULL_UPDATE)
            self.driver.Clear(0xFF)
            self.driver.display(buffer)
            self.driver.init(self.driver.PART_UPDATE)
        else:
            self.driver.displayPartial(buffer)

    def _display_v3_v4(self, image: Image.Image, full: bool) -> None:
        assert self.driver is not None
        buffer = self.driver.getbuffer(image)
        if full:
            self.driver.display(buffer)
        else:
            self.driver.displayPartial(buffer)

    def _should_full_refresh(self, requested_partial: bool) -> bool:
        if self._needs_full or not requested_partial or not self.info.partial_refresh:
            return True
        if self._partial_count >= self.config.display.partial_refresh_limit:
            return True
        return bool(
            self._last_full_at is not None
            and time.monotonic() - self._last_full_at >= self.config.display.full_refresh_interval
        )

    def _record_refresh(self, full: bool) -> None:
        if full:
            self._partial_count = 0
            self._last_full_at = time.monotonic()
            self._needs_full = False
        else:
            self._partial_count += 1

    def sleep(self) -> None:
        if self._closed or not self._initialized:
            return
        try:
            assert self.driver is not None
            self.driver.sleep()
            self._initialized = False
            self._needs_full = True
            LOG.debug("display entered deep sleep")
        except (OSError, RuntimeError, AttributeError) as exc:
            LOG.warning("display sleep failed: %s", exc)
            self._initialized = False

    def close(self) -> None:
        if self._closed:
            return
        self.sleep()
        self._closed = True
