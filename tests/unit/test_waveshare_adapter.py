"""Waveshare adapter refresh policy tests using a fake official driver."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PIL import Image

from domogotchi.config.loader import load_config_from_dict
from domogotchi.hardware import waveshare
from domogotchi.hardware.base import DisplayError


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
        configure_spi=lambda bus, device: driver.calls.append(("spi", bus, device))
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


def test_v2_init_and_display_sequence(fake_driver):
    monkeypatch = pytest.MonkeyPatch()
    try:
        import importlib

        real_import = importlib.import_module

        def fake_import(name, package=None):
            if name.endswith("epdconfig"):
                return SimpleNamespace(configure_spi=lambda bus, device: None)
            if name == "fake-waveshare-v2":
                return SimpleNamespace(EPD=lambda: fake_driver)
            return real_import(name, package)

        monkeypatch.setattr(waveshare.importlib, "import_module", fake_import)
        monkeypatch.setitem(waveshare._DRIVER_MODULES, "waveshare_2in13_v2", "fake-waveshare-v2")
        display = make_display("v2", partial_limit=80)
        display.initialize()
        assert ("init", 0) in fake_driver.calls
        assert ("init", 1) in fake_driver.calls
        fake_driver.calls.clear()
        display.display(image(), partial=True)
        assert ("init", 0) in fake_driver.calls  # first frame full
        assert ("display",) in [(call[0],) for call in fake_driver.calls]
        assert ("init", 1) in fake_driver.calls  # restore partial LUT
        fake_driver.calls.clear()
        display.display(image(), partial=True)
        assert [call[0] for call in fake_driver.calls] == ["getbuffer", "displayPartial"]
    finally:
        monkeypatch.undo()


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
    # which would re-assert the full-update window and can blank the panel.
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
    assert ("display",) in [(call[0],) for call in fake_driver.calls]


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
