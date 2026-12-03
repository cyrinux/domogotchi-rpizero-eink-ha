"""Waveshare 2.13 inch display adapter around the official drivers.

The vendored files in ``waveshare_epd/`` stay byte-identical to upstream; every
adaptation lives here:

* SPI bus/device/clock come from configuration (the V2 panel ran at 2 MHz under
  pwnagotchi, the upstream drivers hard-code 4 MHz);
* the driver's unbounded ``ReadBusy`` wait is wrapped with a timeout, so a wrong
  panel revision fails with an actionable ``DisplayError`` instead of hanging
  the process before MQTT starts;
* gpiozero/lgpio failures (``BadPinFactory``, ``GPIOZeroError``) are mapped to
  ``DisplayError`` instead of crash-looping the service;
* the V2 refresh sequence matches pwnagotchi: ``init(FULL)``, ``Clear(0xFF)``,
  ``init(PART)`` once, then ``displayPartial`` for every frame, with a full
  refresh only every ``partial_refresh_limit`` frames, after sleep and on SPI
  recovery.
"""

from __future__ import annotations

import importlib
import logging
import time
from typing import Any, NamedTuple, Optional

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

EPDCONFIG_MODULE = "domogotchi.hardware.waveshare_epd.epdconfig"

_DRIVER_MODULES = {
    "waveshare_2in13_v2": "domogotchi.hardware.waveshare_epd.epd2in13_V2",
    "waveshare_2in13_v3": "domogotchi.hardware.waveshare_epd.epd2in13_V3",
    "waveshare_2in13_v4": "domogotchi.hardware.waveshare_epd.epd2in13_V4",
}

# Panel RAM value for white, matching the official drivers' Clear() call.  On
# mode-1 images (0 = black, 255 = white) the panel expects the buffer inverted,
# so a raw 0xFF RAM value keeps stale pixels from showing during boot.
_WHITE_RAM = 0xFF

# How long to wait for the BUSY pin to release before declaring the panel
# unresponsive.  A full refresh takes several seconds; 10 s is generous.
BUSY_TIMEOUT_S = 10.0
_BUSY_TIMEOUT_MARKER = "_domogotchi_busy_timeout"
_LGPIO_PIPE_PREFIX = ".lgd-nfy"


def driver_module_name(model_key: str) -> str:
    """Dotted module path of the official driver used for ``model_key``."""
    return _DRIVER_MODULES.get(model_key, "(none: simulated backend)")


def load_driver_module(model_key: str) -> Any:
    return importlib.import_module(_DRIVER_MODULES[model_key])


def load_epdconfig() -> Any:
    return importlib.import_module(EPDCONFIG_MODULE)


# ---------------------------------------------------------------------------
# Error mapping
# ---------------------------------------------------------------------------


def _gpiozero_class(name: str) -> Optional[type]:
    try:
        exc_module = importlib.import_module("gpiozero.exc")
    except ImportError:
        return None
    exc = getattr(exc_module, name, None)
    return exc if isinstance(exc, type) else None


def gpiozero_exceptions() -> tuple[type, ...]:
    """Exception classes gpiozero raises when the pin factory cannot open GPIO.

    Resolved lazily because gpiozero is not installed on desktops/CI: the
    names are matched instead, so ``BadPinFactory`` (an ``ImportError``
    subclass) and ``GPIOZeroError`` are recognised even when the real module is
    absent (for example inside a minimal container).
    """
    found: list[type] = []
    for name in ("GPIOZeroError", "BadPinFactory", "PinFactoryFallback"):
        exc = _gpiozero_class(name)
        if exc is not None:
            found.append(exc)
    return tuple(found)


def _is_gpio_error(exc: BaseException) -> bool:
    if type(exc).__name__ in ("GPIOZeroError", "BadPinFactory", "PinFactoryFallback"):
        return True
    return bool(gpiozero_exceptions()) and isinstance(exc, gpiozero_exceptions())


def describe_pin_factory() -> str:
    """Best-effort description of the gpiozero pin factory in use."""
    try:
        gpiozero = importlib.import_module("gpiozero")
    except ImportError:
        return "gpiozero is not installed"
    pin_factory = getattr(gpiozero, "pin_factory", None)
    if pin_factory is None:
        return "gpiozero pin factory unknown (no pin has been requested yet)"
    return f"{type(pin_factory).__name__} ({pin_factory!r})"


def _gpio_error(exc: BaseException, *, context: str) -> Optional[DisplayError]:
    """Convert a gpiozero error to a ``DisplayError`` naming the pin factory."""
    if not _is_gpio_error(exc):
        return None
    factory = describe_pin_factory()
    return DisplayError(
        f"{context}: GPIO unavailable ({type(exc).__name__}: {exc}). Pin factory: {factory}. "
        "Ensure /dev/gpiochip0 is accessible to this process, GPIOZERO_PIN_FACTORY is set "
        "(lgpio on Raspberry Pi OS), python3-lgpio/python3-rpi-lgpio are installed and the "
        "lgpio working directory (LG_WD) is writable. "
        "In a container, pass --device /dev/gpiochip0."
    )


def _import_error(exc: ImportError, *, context: str) -> Optional[DisplayError]:
    """Explain an ImportError raised by the driver or its GPIO layer."""
    if _is_gpio_error(exc):
        return _gpio_error(exc, context=context)
    if not isinstance(exc, ImportError):
        return None
    return DisplayError(
        f"{context}: a hardware module is missing ({exc}). Install python3-spidev, "
        "python3-gpiozero and python3-lgpio (or python3-rpi-lgpio), and enable SPI "
        "with raspi-config (dtparam=spi=on)."
    )


def _as_display_error(exc: BaseException, *, context: str) -> Optional[DisplayError]:
    """Return a ``DisplayError`` for a hardware-layer exception, else ``None``."""
    if isinstance(exc, DisplayError):
        return exc
    if isinstance(exc, ImportError) or _is_gpio_error(exc):
        return _import_error(exc, context=context)  # type: ignore[arg-type]
    if isinstance(exc, (OSError, RuntimeError, AttributeError, TypeError, ValueError)):
        return DisplayError(f"{context}: {exc}")
    return None


# ---------------------------------------------------------------------------
# Busy timeout
# ---------------------------------------------------------------------------


def run_with_busy_timeout(driver: Any, timeout_s: float = BUSY_TIMEOUT_S) -> None:
    """Wait for BUSY to release, raising ``DisplayError`` after ``timeout_s``.

    ``driver`` is the EPD instance; its ``digital_read``/``delay_ms`` methods
    are proxied through to the module-level ``epdconfig`` functions by the
    official drivers, so this reimplements ``ReadBusy`` with a bound.
    """
    started = time.monotonic()
    while driver.digital_read(driver.busy_pin) == 1:  # 0: idle, 1: busy
        if time.monotonic() - started >= timeout_s:
            raise DisplayError(
                f"panel BUSY pin did not release within {timeout_s:g}s; the configured "
                "display.model probably does not match the panel revision (try "
                "`domogotchi display-test --model v2|v3|v4`), or the ribbon cable/wiring "
                "is faulty"
            )
        driver.delay_ms(10)


def _patch_busy_timeout(driver: Any, timeout_s: float = BUSY_TIMEOUT_S) -> None:
    existing = getattr(driver, "ReadBusy", None)
    if existing is not None and getattr(existing, _BUSY_TIMEOUT_MARKER, False):
        return

    def read_busy_with_timeout() -> None:
        run_with_busy_timeout(driver, timeout_s)

    read_busy_with_timeout._domogotchi_busy_timeout = True  # type: ignore[attr-defined]
    driver.ReadBusy = read_busy_with_timeout


# ---------------------------------------------------------------------------
# Boot frame
# ---------------------------------------------------------------------------


class BootFrameResult(NamedTuple):
    """What ``blank_boot_frame`` did and whether the panel can be reused."""

    blanked: bool
    reusable: bool
    detail: str


def _configure_spi(model_key: str, *, spi_bus: int, spi_device: int, spi_speed_hz: Optional[int]):
    epdconfig = load_epdconfig()
    if spi_speed_hz is None:
        from domogotchi.hardware.models import default_spi_speed_hz

        spi_speed_hz = default_spi_speed_hz(model_key)
    epdconfig.configure_spi(spi_bus, spi_device, int(spi_speed_hz))
    return epdconfig


def blank_boot_frame(
    epd_module: Any,
    display_info: Any,
    *,
    spi_bus: int = 0,
    spi_device: int = 0,
    spi_speed_hz: Optional[int] = None,
    delay_s: float = 0.0,
    reuse: bool = False,
    busy_timeout_s: float = BUSY_TIMEOUT_S,
) -> BootFrameResult:
    """Drive the panel white at start.

    Used by ``domogotchi run`` before the first tick so the image left in panel
    RAM by the previous run does not stay on screen.  The clear is issued twice
    so both the visible refresh and the panel RAM end up white.  ``reuse``
    keeps the driver initialized and returns it to the caller (``domogotchi run``
    continues in the same process); otherwise the panel enters deep sleep for
    power saving.  Driver, GPIO and import errors are logged and reported in the
    result instead of raised, so a slow, busy or miswired panel never prevents
    the app from starting.
    """
    context = "startup blank frame"
    try:
        _configure_spi(
            display_info.key,
            spi_bus=spi_bus,
            spi_device=spi_device,
            spi_speed_hz=spi_speed_hz,
        )
        driver = epd_module.EPD()
        _patch_busy_timeout(driver, busy_timeout_s)
        # Clear twice: the first refresh repaints the stale image, the second
        # guarantees the visible output and panel RAM (0x24) end up white.
        if display_info.key == "waveshare_2in13_v2":
            driver.init(driver.FULL_UPDATE)
            driver.Clear(_WHITE_RAM)
            driver.Clear(_WHITE_RAM)
            if reuse:
                _restore_partial_lut(driver)
            else:
                driver.init(driver.PART_UPDATE)
        else:
            driver.init()
            driver.Clear(_WHITE_RAM)
            driver.Clear(_WHITE_RAM)
        if delay_s > 0:
            time.sleep(delay_s)
        if reuse:
            return BootFrameResult(True, True, "panel cleared and left ready")
        driver.sleep()
        return BootFrameResult(True, False, "panel cleared and put to sleep")
    except Exception as exc:
        mapped = _as_display_error(exc, context=context)
        detail = str(mapped) if mapped is not None else f"{type(exc).__name__}: {exc}"
        LOG.warning("could not blank the panel at start: %s", detail)
        return BootFrameResult(False, False, f"blanking failed: {detail}")


def _restore_partial_lut(driver: Any) -> None:
    """Switch the V2 panel back to the partial LUT without a second init.

    A repeated ``init()`` re-asserts the full-update window/cursor, and on some
    V2 revisions that sequence leaves the panel blank after the clear, so only
    the LUT registers (VCOM, 0x32, 0x37, 0x22/0x20, border) are rewritten.
    """
    driver.send_command(0x2C)
    driver.send_data(0x26)
    driver.ReadBusy()
    driver.send_command(0x32)
    for count in range(70):
        driver.send_data(driver.lut_partial_update[count])
    driver.send_command(0x37)
    for value in (0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00):
        driver.send_data(value)
    driver.send_command(0x22)
    driver.send_data(0xC0)
    driver.send_command(0x20)
    driver.ReadBusy()
    driver.send_command(0x3C)
    driver.send_data(0x01)


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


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
        self._boot_frame_active = False
        self.driver_kind = info.key.replace("waveshare_2in13_", "")
        self.driver_module = driver_module_name(info.key)

    def take_over_boot_frame(self, driver: Any, epdconfig: Any) -> None:
        """Adopt the driver left initialized by ``blank_boot_frame(reuse=True)``.

        The blanked panel is already at ``init(PART)`` with the partial LUT, so
        ``initialize()`` must not reset it; the first frame is painted with
        ``displayPartial``, exactly like pwnagotchi's first frame.
        """
        self.driver = driver
        self.epdconfig = epdconfig
        _patch_busy_timeout(driver, BUSY_TIMEOUT_S)
        self._initialized = True
        self._boot_frame_active = True
        self._needs_full = False
        self._partial_count = 0
        self._last_full_at = time.monotonic()

    def initialize(self) -> None:
        if self._initialized:
            if self._boot_frame_active:
                self._boot_frame_active = False
                LOG.debug("using panel state left by the startup blank frame")
            return
        self._initialize_hardware()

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

    def _initialize_hardware(self) -> None:
        context = f"cannot initialize {self.info.key}"
        try:
            driver_module = load_driver_module(self.info.key)
            self.epdconfig = _configure_spi(
                self.info.key,
                spi_bus=self.config.display.spi_bus,
                spi_device=self.config.display.spi_device,
                spi_speed_hz=self.config.display.effective_spi_speed_hz,
            )
            self.driver = driver_module.EPD()
            _patch_busy_timeout(self.driver, BUSY_TIMEOUT_S)
            self._initialize_driver()
            self._initialized = True
            LOG.info(
                "initialized Waveshare display: model=%s (%s), driver=%s, spi=%d.%d at %d Hz",
                self.info.key,
                self.info.label,
                self.driver_module,
                self.config.display.spi_bus,
                self.config.display.spi_device,
                self.config.display.effective_spi_speed_hz,
            )
        except Exception as exc:
            self._initialized = False
            mapped = _as_display_error(exc, context=context)
            if mapped is None:
                raise
            raise mapped from exc

    def _initialize_driver(self) -> None:
        assert self.driver is not None
        if self.driver_kind == "v2":
            # Pwnagotchi-compatible bring-up: full init + clear, then the
            # partial LUT.  Every later full refresh uses display(), never a
            # re-init (a re-init can leave V2 panels blank after the clear).
            self.driver.init(self.driver.FULL_UPDATE)
            self.driver.Clear(_WHITE_RAM)
            self.driver.init(self.driver.PART_UPDATE)
        else:
            self.driver.init()
            self.driver.Clear(_WHITE_RAM)

    def display(self, image: Image.Image, *, partial: bool = True) -> None:
        if self._closed:
            raise DisplayError("display is closed")
        if not self._initialized:
            self.initialize()
        full = self._should_full_refresh(partial)
        panel = orient_for_panel(image, self.config.display.orientation)
        context = "display refresh failed"
        try:
            if self.driver_kind == "v2":
                self._display_v2(panel, full)
            else:
                self._display_v3_v4(panel, full)
            self._record_refresh(full)
        except Exception as exc:
            LOG.error("%s: %s; reinitializing SPI", context, exc)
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
                mapped = _as_display_error(retry_exc, context=context)
                raise DisplayError(f"{context} twice: {mapped or retry_exc}") from retry_exc

    def _display_v2(self, image: Image.Image, full: bool) -> None:
        assert self.driver is not None
        buffer = self.driver.getbuffer(image)
        if full:
            self.driver.display(buffer)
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
            try:
                # The blank frame may already have deep-slept the panel; the
                # driver's module_exit() must still run to release GPIO/SPI.
                self.driver.sleep()
            except RuntimeError as exc:
                if not self._boot_frame_active:
                    raise
                LOG.debug("panel already asleep before shutdown: %s", exc)
            self._initialized = False
            self._boot_frame_active = False
            self._needs_full = True
            LOG.debug("display entered deep sleep")
        except Exception as exc:
            mapped = _as_display_error(exc, context="display sleep failed")
            LOG.warning("%s", mapped or exc)
            self._initialized = False

    def close(self) -> None:
        if self._closed:
            return
        self.sleep()
        self._closed = True
