"""Waveshare adapter refresh policy tests using a fake official driver."""

from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from domogotchi.config.loader import load_config_from_dict
from domogotchi.hardware import waveshare
from domogotchi.hardware.base import DisplayError
from domogotchi.hardware.models import default_spi_speed_hz


class FakeDriver:
    FULL_UPDATE = 0
    PART_UPDATE = 1

    def __init__(self):
        self.calls: list[tuple] = []
        self.buffer_sizes: list[tuple[int, int]] = []
        self.fail_partial_once = False

    def init(self, *args):
        self.calls.append(("init", *args))

    def Clear(self, color=0xFF):
        self.calls.append(("clear", color))

    def getbuffer(self, image):
        self.buffer_sizes.append(image.size)
        self.calls.append(("getbuffer", image.size))
        return bytes(image.tobytes())

    def display(self, buffer):
        self.calls.append(("display", len(buffer)))

    def displayPartial(self, buffer):
        self.calls.append(("displayPartial", len(buffer)))
        if self.fail_partial_once:
            self.fail_partial_once = False
            raise OSError("fake SPI error")

    def sleep(self):
        self.calls.append(("sleep",))


@pytest.fixture
def fake_driver(monkeypatch):
    driver = FakeDriver()
    driver_module = SimpleNamespace(EPD=lambda: driver)
    epdconfig = SimpleNamespace(
        configure_spi=lambda bus, device, max_speed_hz=None: driver.calls.append(
            ("spi", bus, device)
        )
    )
    import importlib

    real_import = importlib.import_module

    def fake_import(name, package=None):
        if name.endswith("epdconfig"):
            return epdconfig
        if name == "fake-waveshare-driver":
            return driver_module
        return real_import(name, package)

    monkeypatch.setattr(waveshare.importlib, "import_module", fake_import)
    monkeypatch.setitem(waveshare._DRIVER_MODULES, "waveshare_2in13_v4", "fake-waveshare-driver")
    return driver


def make_display(model="v4", *, partial_limit=80, full_interval=86400, orientation=0):
    config = load_config_from_dict(
        {
            "device": {"persist_runtime": False},
            "display": {
                "model": model,
                "orientation": orientation,
                "partial_refresh_limit": partial_limit,
                "full_refresh_interval": full_interval,
            },
        },
        base_dir="/tmp",
    )
    return waveshare.WaveshareDisplay(config)


def image():
    return Image.new("1", (250, 122), 1)


def test_capabilities_and_initialization(fake_driver):
    display = make_display()
    assert display.capabilities.model == "waveshare_2in13_v4"
    assert display.capabilities.partial_refresh is True
    display.initialize()
    assert ("init",) in fake_driver.calls
    assert ("clear", 0xFF) in fake_driver.calls
    assert ("spi", 0, 0) in fake_driver.calls
    display.close()


def test_partial_and_periodic_full_refresh(fake_driver, monkeypatch):
    display = make_display(partial_limit=2)
    display.initialize()
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert fake_driver.calls[0][0] == "getbuffer"
    assert fake_driver.calls[1][0] == "display"  # first frame is always full
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "displayPartial"]
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "displayPartial"]
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "display"]  # limit reached


def test_full_refresh_interval(fake_driver, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(waveshare.time, "monotonic", lambda: now[0])
    display = make_display(partial_limit=100, full_interval=10)
    display.initialize()
    display.display(image(), partial=True)
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "displayPartial"]
    now[0] += 11
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "display"]


def test_sleep_wakes_with_full_refresh(fake_driver):
    display = make_display()
    display.initialize()
    display.display(image(), partial=True)
    display.sleep()
    assert ("sleep",) in fake_driver.calls
    assert display._initialized is False
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    call_names = [call[0] for call in fake_driver.calls]
    assert "init" in call_names
    assert "clear" in call_names
    assert "getbuffer" in call_names
    assert call_names[-1] == "display"


def test_spi_error_recovery(fake_driver):
    display = make_display()
    display.initialize()
    display.display(image(), partial=True)
    fake_driver.fail_partial_once = True
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    # The adapter reinitializes and retries with a full refresh.
    assert ("display",) in [(call[0],) for call in fake_driver.calls]
    assert any(call[0] == "init" for call in fake_driver.calls)


def test_v2_init_and_display_sequence(fake_driver, monkeypatch):
    """Pwnagotchi sequence: one init(FULL)/Clear/init(PART), then displayPartial."""
    _use_v2(monkeypatch, fake_driver)
    display = make_display("v2", partial_limit=80)
    display.initialize()
    assert ("init", 0) in fake_driver.calls
    assert ("clear", 0xFF) in fake_driver.calls
    assert ("init", 1) in fake_driver.calls
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    # No per-frame re-init.  A fresh start (not a boot-frame takeover) still
    # paints its first frame as a full refresh, with displayPartial afterwards.
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "display"]


def test_orientation_90_passes_portrait_buffer(fake_driver):
    display = make_display(orientation=90)
    display.initialize()
    display.display(image(), partial=True)
    assert fake_driver.buffer_sizes[-1] == (122, 250)


def test_closed_display_refuses_refresh(fake_driver):
    display = make_display()
    display.initialize()
    display.close()
    with pytest.raises(DisplayError):
        display.display(image(), partial=True)


def test_blank_boot_frame_whites_then_sleeps(fake_driver, monkeypatch):
    sleeps = []
    monkeypatch.setattr(waveshare.time, "sleep", lambda seconds: sleeps.append(seconds))
    epd_module = SimpleNamespace(EPD=lambda: fake_driver)
    info = SimpleNamespace(key="waveshare_2in13_v3")
    result = waveshare.blank_boot_frame(epd_module, info, spi_bus=0, spi_device=1, delay_s=1.5)
    assert fake_driver.calls == [
        ("spi", 0, 1),
        ("init",),
        ("clear", 0xFF),
        ("clear", 0xFF),
        ("sleep",),
    ]
    assert sleeps == [1.5]
    assert result == waveshare.BootFrameResult(True, False, "panel cleared and put to sleep")


def test_blank_boot_frame_reuse_leaves_panel_awake(fake_driver):
    epd_module = SimpleNamespace(EPD=lambda: fake_driver)
    result = waveshare.blank_boot_frame(
        epd_module, SimpleNamespace(key="waveshare_2in13_v4"), reuse=True
    )
    assert [call[0] for call in fake_driver.calls] == ["spi", "init", "clear", "clear"]
    assert result.blanked and result.reusable


def test_blank_boot_frame_v2_restores_partial_lut(fake_driver):
    epd_module = SimpleNamespace(EPD=lambda: fake_driver)
    info = SimpleNamespace(key="waveshare_2in13_v2")
    waveshare.blank_boot_frame(epd_module, info)
    assert [call[0] for call in fake_driver.calls] == [
        "spi",
        "init",
        "clear",
        "clear",
        "init",
        "sleep",
    ]
    assert fake_driver.calls[1] == ("init", 0)
    assert fake_driver.calls[4] == ("init", 1)
    fake_driver.calls.clear()
    waveshare.blank_boot_frame(epd_module, info, reuse=True)
    # Reuse path rewrites the partial LUT registers instead of a second init,
    # and it must not patch ReadBusy with a timeout on the fake driver's
    # behalf before the adapter sees it.
    assert [call[0] for call in fake_driver.calls] == ["spi", "init", "clear", "clear"]
    assert ("init", 1) not in fake_driver.calls


def test_blank_boot_frame_reports_errors_instead_of_raising(fake_driver):
    class Exploding(FakeDriver):
        def init(self, *args):
            raise OSError("spi busy")

    result = waveshare.blank_boot_frame(
        SimpleNamespace(EPD=lambda: Exploding()), SimpleNamespace(key="waveshare_2in13_v4")
    )
    assert result.blanked is False and result.reusable is False
    assert "spi busy" in result.detail


def test_display_takes_over_boot_frame(fake_driver):
    display = make_display()
    epdconfig = SimpleNamespace(configure_spi=lambda bus, device: None)
    display.take_over_boot_frame(fake_driver, epdconfig)
    assert display._initialized is True
    fake_driver.calls.clear()
    display.initialize()  # already ready: no second init/clear before frame one
    assert fake_driver.calls == []
    display.display(image(), partial=True)
    assert ("init",) not in fake_driver.calls  # init is only reached through display()
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "displayPartial"]


def test_sleep_after_boot_frame_already_asleep_still_releases(fake_driver):
    class SleepTwice(FakeDriver):
        def sleep(self):
            self.calls.append(("sleep",))
            if sum(1 for call in self.calls if call[0] == "sleep") > 1:
                raise RuntimeError("module_exit called twice")

    driver = SleepTwice()
    display = make_display()
    display.take_over_boot_frame(driver, SimpleNamespace(configure_spi=lambda *a: None))
    display.initialize()  # first frame consumes the boot-frame state
    assert display._boot_frame_active is False
    display.display(image(), partial=True)
    driver.calls.clear()
    display.sleep()
    assert display._initialized is False


# ---------------------------------------------------------------------------
# V2 (pwnagotchi-compatible) sequence
# ---------------------------------------------------------------------------


def _use_v2(monkeypatch, driver):
    """Point the V2 driver key at a module factory returning ``driver``."""

    real_import = importlib.import_module

    def fake_import(name, package=None):
        if name == "fake-waveshare-v2":
            return SimpleNamespace(EPD=lambda: driver)
        return real_import(name, package)

    monkeypatch.setattr(waveshare.importlib, "import_module", fake_import)
    monkeypatch.setitem(waveshare._DRIVER_MODULES, "waveshare_2in13_v2", "fake-waveshare-v2")
    return driver


def test_v2_first_frame_never_reinits_after_takeover(fake_driver, monkeypatch):
    """Pwnagotchi paints its first frame with displayPartial; never re-init."""
    _use_v2(monkeypatch, fake_driver)
    display = make_display("v2")
    epdconfig = SimpleNamespace(configure_spi=lambda bus, device: None)
    display.take_over_boot_frame(fake_driver, epdconfig)
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "displayPartial"]


def test_v2_first_frame_does_clear_on_a_fresh_start(fake_driver, monkeypatch):
    """A fresh start paints a full refresh, but never by re-running init()."""
    _use_v2(monkeypatch, fake_driver)
    display = make_display("v2")
    display.initialize()
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    # init(FULL)/Clear is the adapter's own bring-up, not a per-frame reset;
    # a full frame uses display(), which is the official full-refresh path.
    assert not any(call[0] == "init" for call in fake_driver.calls)
    assert ("clear", 0xFF) not in fake_driver.calls
    assert [call[0] for call in fake_driver.calls] == ["getbuffer", "display"]


def test_v2_initialize_is_init_full_clear_init_partial(fake_driver, monkeypatch):
    _use_v2(monkeypatch, fake_driver)
    display = make_display("v2")
    display.initialize()
    assert fake_driver.calls == [
        ("spi", 0, 0),
        ("init", 0),
        ("clear", 0xFF),
        ("init", 1),
    ]
    display.close()


def test_v2_full_refresh_every_partial_refresh_limit(fake_driver, monkeypatch):
    _use_v2(monkeypatch, fake_driver)
    display = make_display("v2", partial_limit=2)
    display.initialize()
    fake_driver.calls.clear()
    names = []
    display.display(image(), partial=True)
    names.append([call[0] for call in fake_driver.calls])
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    names.append([call[0] for call in fake_driver.calls])
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    names.append([call[0] for call in fake_driver.calls])
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    names.append([call[0] for call in fake_driver.calls])
    assert names[0] == ["getbuffer", "display"]
    assert names[3] == ["getbuffer", "display"]
    # No re-init after a full refresh either.
    assert all("init" not in calls and "clear" not in calls for calls in names)


def test_v2_wake_after_sleep_uses_full_refresh(fake_driver, monkeypatch):
    _use_v2(monkeypatch, fake_driver)
    display = make_display("v2")
    display.initialize()
    display.display(image(), partial=True)
    display.sleep()
    fake_driver.calls.clear()
    display.display(image(), partial=True)
    names = [call[0] for call in fake_driver.calls]
    # A fresh hardware bring-up is required after deep sleep, and the first
    # frame must be a full refresh.
    assert names[0] == "spi"
    assert "init" in names
    assert names[-1] == "display"


# ---------------------------------------------------------------------------
# Busy timeout
# ---------------------------------------------------------------------------


class StuckBusyDriver(FakeDriver):
    """A driver whose BUSY pin never releases (wrong panel revision)."""

    def __init__(self):
        super().__init__()
        self.read_busy_calls = 0

    def ReadBusy(self):
        self.read_busy_calls += 1
        raise AssertionError("the unbounded ReadBusy must never be used")


class SlowBusyDriver(FakeDriver):
    def __init__(self, *, stuck):
        super().__init__()
        self.stuck = stuck
        self.reads = 0

    def digital_read(self, pin):
        self.reads += 1
        if self.stuck:
            return 1
        return 1 if self.reads < 4 else 0

    def delay_ms(self, ms):
        pass

    def ReadBusy(self):
        self.reads += 1  # never called: the adapter patches it


def test_stuck_busy_pin_raises_display_error(monkeypatch):
    driver = SlowBusyDriver(stuck=True)
    driver.busy_pin = 24
    with pytest.raises(DisplayError) as excinfo:
        waveshare.run_with_busy_timeout(driver, timeout_s=0.0)
    assert "busy" in str(excinfo.value).lower()


def test_releasing_busy_pin_returns(monkeypatch):
    driver = SlowBusyDriver(stuck=False)
    driver.busy_pin = 24
    waveshare.run_with_busy_timeout(driver, timeout_s=10.0)
    assert driver.reads == 4


def test_busy_timeout_uses_monotonic_clock(monkeypatch):
    now = [0.0]
    driver = SlowBusyDriver(stuck=True)
    driver.busy_pin = 24
    driver.delay_ms = lambda ms: now.__setitem__(0, now[0] + ms / 1000.0)
    monkeypatch.setattr(waveshare.time, "monotonic", lambda: now[0])
    with pytest.raises(DisplayError):
        waveshare.run_with_busy_timeout(driver, timeout_s=1.0)
    assert 1.0 <= now[0] < 2.0


def test_initialize_patches_read_busy_with_timeout(fake_driver):
    display = make_display()
    display.initialize()
    assert getattr(fake_driver.ReadBusy, waveshare._BUSY_TIMEOUT_MARKER, False)


def test_driver_files_stay_byte_identical_to_vendor():
    """The vendored Waveshare files are never edited to add a timeout."""
    source = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "domogotchi"
        / "hardware"
        / "waveshare_epd"
        / "epd2in13_V2.py"
    ).read_text(encoding="utf-8")
    assert "monotonic" not in source
    assert "timeout" not in source.lower()


# ---------------------------------------------------------------------------
# GPIO errors
# ---------------------------------------------------------------------------


class BadPinFactory(ImportError):
    """Mirror of gpiozero.exc.BadPinFactory (an ImportError subclass)."""


class GPIOZeroError(RuntimeError):
    """Mirror of gpiozero.exc.GPIOZeroError."""


def make_gpio_raising(monkeypatch, exc):
    """Patch the driver's GPIO layer so creating LEDs raises ``exc``."""

    def fail():
        raise exc

    module = SimpleNamespace(EPD=fail)
    monkeypatch.setitem(waveshare._DRIVER_MODULES, "waveshare_2in13_v4", "gpio-failing-driver")
    import importlib

    real_import = importlib.import_module

    def fake_import(name, package=None):
        if name.endswith("epdconfig"):
            return SimpleNamespace(configure_spi=lambda bus, device, max_speed_hz=None: None)
        if name == "gpio-failing-driver":
            return module
        return real_import(name, package)

    monkeypatch.setattr(waveshare.importlib, "import_module", fake_import)


def test_bad_pin_factory_becomes_display_error(monkeypatch):
    make_gpio_raising(monkeypatch, BadPinFactory("Unable to load any default pin factory"))
    display = make_display()
    with pytest.raises(DisplayError) as excinfo:
        display.initialize()
    message = str(excinfo.value)
    assert "pin factory" in message.lower()
    assert "BadPinFactory" in message


def test_gpiozero_error_becomes_display_error(monkeypatch):
    make_gpio_raising(monkeypatch, GPIOZeroError("can not open gpiochip"))
    display = make_display()
    with pytest.raises(DisplayError) as excinfo:
        display.initialize()
    message = str(excinfo.value)
    assert "gpiochip" in message
    assert "GPIOZeroError" in message


def test_blank_boot_frame_reports_pin_factory_failure(monkeypatch):
    import importlib

    make_gpio_raising(monkeypatch, BadPinFactory("Unable to load any default pin factory"))
    epd_module = SimpleNamespace(EPD=lambda: _raise(BadPinFactory("boom")))
    result = waveshare.blank_boot_frame(
        epd_module, SimpleNamespace(key="waveshare_2in13_v4"), reuse=True
    )
    assert result.blanked is False and result.reusable is False
    assert "BadPinFactory" in result.detail
    _ = importlib


def _raise(exc):
    raise exc


# ---------------------------------------------------------------------------
# SPI speed
# ---------------------------------------------------------------------------


def test_spi_speed_defaults_to_2mhz_for_v2_and_4mhz_otherwise():
    assert default_spi_speed_hz("waveshare_2in13_v2") == 2_000_000
    assert default_spi_speed_hz("waveshare_2in13_v3") == 4_000_000
    assert default_spi_speed_hz("waveshare_2in13_v4") == 4_000_000
    assert default_spi_speed_hz("simulator") == 4_000_000


def test_display_passes_configured_spi_speed(fake_driver, monkeypatch):
    display = make_display("v4")
    seen = {}
    epdconfig = SimpleNamespace(
        configure_spi=lambda bus, device, max_speed_hz=None: seen.update(
            bus=bus, device=device, max_speed_hz=max_speed_hz
        )
    )
    import importlib

    real_import = importlib.import_module

    def fake_import(name, package=None):
        if name.endswith("epdconfig"):
            return epdconfig
        return real_import(name, package)

    monkeypatch.setattr(waveshare.importlib, "import_module", fake_import)
    display.initialize()
    assert seen == {"bus": 0, "device": 0, "max_speed_hz": 4_000_000}
    display.close()


def test_logs_selected_model_and_driver(fake_driver, caplog):
    display = make_display("v4")
    with caplog.at_level("INFO"):
        display.initialize()
    assert "model=waveshare_2in13_v4" in caplog.text
    assert "driver=" in caplog.text
    assert "spi=0.0 at 4000000 Hz" in caplog.text
    display.close()


def test_boot_frame_takeover_also_patches_busy_timeout(fake_driver):
    display = make_display()
    display.take_over_boot_frame(fake_driver, SimpleNamespace(configure_spi=lambda *a: None))
    assert getattr(fake_driver.ReadBusy, waveshare._BUSY_TIMEOUT_MARKER, False)
