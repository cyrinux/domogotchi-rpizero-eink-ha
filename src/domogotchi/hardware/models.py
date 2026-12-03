"""Display model registry (pure data; importing this never touches SPI/GPIO)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DisplayInfo:
    key: str
    label: str
    width: int
    height: int
    partial_refresh: bool
    recommended_full_refresh: float
    recommended_partial_limit: int
    driver: str
    description: str


DISPLAY_MODELS: dict[str, DisplayInfo] = {
    "waveshare_2in13_v2": DisplayInfo(
        key="waveshare_2in13_v2",
        label="Waveshare 2.13 inch V2",
        width=250,
        height=122,
        partial_refresh=True,
        recommended_full_refresh=86400,
        recommended_partial_limit=60,
        driver="waveshare",
        description="Monochrome 2.13in panel, official V2 driver, partial refresh supported.",
    ),
    "waveshare_2in13_v3": DisplayInfo(
        key="waveshare_2in13_v3",
        label="Waveshare 2.13 inch V3",
        width=250,
        height=122,
        partial_refresh=True,
        recommended_full_refresh=86400,
        recommended_partial_limit=80,
        driver="waveshare",
        description="Monochrome 2.13in panel, official V3 driver, partial refresh supported.",
    ),
    "waveshare_2in13_v4": DisplayInfo(
        key="waveshare_2in13_v4",
        label="Waveshare 2.13 inch V4",
        width=250,
        height=122,
        partial_refresh=True,
        recommended_full_refresh=86400,
        recommended_partial_limit=80,
        driver="waveshare",
        description="Monochrome 2.13in panel, official V4 driver, partial refresh supported.",
    ),
    "simulator": DisplayInfo(
        key="simulator",
        label="Desktop simulator",
        width=250,
        height=122,
        partial_refresh=True,
        recommended_full_refresh=86400,
        recommended_partial_limit=80,
        driver="simulated",
        description="No SPI or GPIO; renders exact production frames into a local preview.",
    ),
}

DISPLAY_ALIASES = {
    "v2": "waveshare_2in13_v2",
    "waveshare_v2": "waveshare_2in13_v2",
    "waveshare_2": "waveshare_2in13_v2",
    "waveshare_213_v2": "waveshare_2in13_v2",
    "v3": "waveshare_2in13_v3",
    "waveshare_v3": "waveshare_2in13_v3",
    "waveshare_3": "waveshare_2in13_v3",
    "waveshare_213_v3": "waveshare_2in13_v3",
    "v4": "waveshare_2in13_v4",
    "waveshare_v4": "waveshare_2in13_v4",
    "waveshare_213inb_v4": "waveshare_2in13_v4",
    "waveshare_213_v4": "waveshare_2in13_v4",
    "sim": "simulator",
    "desktop": "simulator",
    "mock": "simulator",
}

VALID_ORIENTATIONS = (0, 90, 180, 270)

# Default SPI clock for each panel revision.  Pwnagotchi drove the V2 panel at
# 2 MHz; V3/V4 (and the upstream driver defaults) use 4 MHz.  Kept here rather
# than in `DisplayConfig` so `config/loader.py` can fall back to it without an
# import cycle.
DEFAULT_SPI_SPEED_HZ: dict[str, int] = {
    "waveshare_2in13_v2": 2_000_000,
    "waveshare_2in13_v3": 4_000_000,
    "waveshare_2in13_v4": 4_000_000,
    "simulator": 4_000_000,
}


def default_spi_speed_hz(model: str) -> int:
    """SPI clock in Hz used when ``display.spi_max_speed_hz`` is not set."""
    key = DISPLAY_ALIASES.get(str(model).strip().lower(), str(model).strip().lower())
    return DEFAULT_SPI_SPEED_HZ.get(key, 4_000_000)


def resolve_display_model(model: str) -> DisplayInfo:
    key = str(model).strip().lower()
    key = DISPLAY_ALIASES.get(key, key)
    if key not in DISPLAY_MODELS:
        raise ValueError(
            f"unknown display model {model!r}; choose one of "
            f"{', '.join(sorted(DISPLAY_MODELS))} (aliases: {', '.join(sorted(DISPLAY_ALIASES))})"
        )
    return DISPLAY_MODELS[key]
