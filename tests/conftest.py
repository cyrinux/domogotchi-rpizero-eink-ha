"""Shared fixtures for Domogotchi tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from domogotchi.app.clock import FakeClock
from domogotchi.characters.registry import CharacterRegistry
from domogotchi.config.loader import load_config_from_dict
from domogotchi.i18n import Translator
from domogotchi.render.sample import SAMPLE_TIME, sample_home


def pytest_addoption(parser):
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        default=False,
        help="rewrite rendering snapshot PNGs",
    )


@pytest.fixture
def config(tmp_path):
    data = {
        "device": {"persist_runtime": False, "state_file": str(tmp_path / "runtime.json")},
        "display": {"model": "simulator"},
        "home": {"mode": "automatic"},
        "battery": {"provider": "mock"},
        "logging": {"level": "WARNING"},
    }
    return load_config_from_dict(data, base_dir=tmp_path)


@pytest.fixture
def direct_config(config):
    return replace(config, home=replace(config.home, mode="direct"))


@pytest.fixture
def translator():
    return Translator("en")


@pytest.fixture
def french_translator():
    return Translator("fr")


@pytest.fixture
def registry(config):
    return CharacterRegistry.from_config(config)


@pytest.fixture
def clock():
    return FakeClock(SAMPLE_TIME)


@pytest.fixture
def home():
    return sample_home()


@pytest.fixture
def snapshots_dir(request):
    return Path(request.config.rootpath) / "tests" / "snapshots"


@pytest.fixture
def update_snapshots(request):
    return request.config.getoption("--update-snapshots")


def assert_snapshot(image: Image.Image, name: str, snapshots_dir: Path, update: bool) -> None:
    path = snapshots_dir / f"{name}.png"
    if update or not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
        if not update:
            pytest.skip(f"created missing snapshot {path.name}; rerun to compare")
        return
    reference = Image.open(path)
    assert reference.size == image.size, f"{name}: size {image.size} != {reference.size}"
    assert reference.tobytes() == image.tobytes(), (
        f"{name}: pixels changed (rerun with --update-snapshots)"
    )
