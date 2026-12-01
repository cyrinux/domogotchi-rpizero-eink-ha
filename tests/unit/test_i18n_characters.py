"""Localization and character pack tests."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from PIL import Image

from domogotchi.characters.base import CharacterPackError
from domogotchi.characters.builtin import BUILTIN_PACKS
from domogotchi.characters.custom import load_character_pack
from domogotchi.characters.registry import CharacterRegistry
from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion
from domogotchi.i18n import LocaleError, Translator, available_languages
from domogotchi.render.canvas import Canvas
from domogotchi.render.layout import Rect


def test_both_locales_cover_every_emotion():
    assert set(available_languages()) == {"en", "fr"}
    for language in ("en", "fr"):
        translator = Translator(language)
        translator.validate()
        for emotion in ALL_EMOTIONS:
            assert translator.emotion_label(emotion)
            messages = translator.messages(emotion)
            assert len(messages) >= 3
            assert all(message.strip() for message in messages)


def test_unknown_language_and_overrides(tmp_path):
    with pytest.raises(LocaleError):
        Translator("de")
    translator = Translator("en", message_overrides={"happy": ["Custom joy"]})
    assert translator.messages(Emotion.HAPPY) == ["Custom joy"]
    assert translator.t("ui.health") == "HEALTH"
    assert translator.t("ui.missing", default="FALLBACK") == "FALLBACK"


def test_translation_formatting():
    translator = Translator("fr")
    assert translator.emotion_label(Emotion.PANICKED) == "Paniqué"
    assert translator.severity_label("critical") == "CRITIQUE"


def test_builtin_characters_render_all_emotions():
    canvas = Canvas(250, 122)
    rect = Rect(70, 20, 110, 70)
    for pack in BUILTIN_PACKS.values():
        for emotion in ALL_EMOTIONS:
            canvas.fill(canvas.bounds, 1)
            pack.render(canvas, rect, emotion)
            black = sum(1 for pixel in canvas.image.getdata() if pixel == 0)
            assert black > 5, f"{pack.id}/{emotion.value} produced an empty frame"
    # Every ASCII face should be distinct.
    from domogotchi.characters.expressions import ASCII_FACES

    assert len(set(ASCII_FACES.values())) == len(ALL_EMOTIONS)


def _write_png(path: Path, color: tuple[int, int, int] = (0, 0, 0)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (10, 8), (255, 255, 255))
    image.putpixel((2, 2), color)
    image.putpixel((7, 5), color)
    image.save(path)


def test_custom_png_pack_and_fallback(tmp_path):
    pack_dir = tmp_path / "custom"
    assets = pack_dir / "assets"
    _write_png(assets / "happy.png")
    _write_png(assets / "sad.png", (255, 0, 0))
    manifest = {
        "id": "mypet",
        "name": "My Pet",
        "format": "png",
        "fallback": "happy",
        "expressions": {"happy": "assets/happy.png", "sad": "assets/sad.png"},
    }
    (pack_dir / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    pack = load_character_pack(pack_dir)
    assert pack.id == "mypet"
    assert pack.available_emotions() == {Emotion.HAPPY, Emotion.SAD}
    canvas = Canvas(250, 122)
    pack.render(canvas, Rect(80, 20, 90, 70), Emotion.SAD)
    assert any(pixel == 0 for pixel in canvas.image.getdata())
    # Missing emotion falls back to the configured image.
    pack.render(canvas, Rect(80, 20, 90, 70), Emotion.ANGRY)

    registry = CharacterRegistry(packs=[pack])
    assert registry.get("mypet") is pack


def test_custom_pack_validation_errors(tmp_path):
    pack_dir = tmp_path / "bad"
    pack_dir.mkdir()
    _write_png(pack_dir / "happy.png")
    (pack_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "bad",
                "format": "png",
                "expressions": {"happy": "happy.png", "wibble": "happy.png"},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CharacterPackError, match="unknown emotion"):
        load_character_pack(pack_dir)

    (pack_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "bad",
                "format": "png",
                "expressions": {"happy": "../escape.png"},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CharacterPackError, match="escapes"):
        load_character_pack(pack_dir)

    (pack_dir / "manifest.yaml").write_text(
        yaml.safe_dump({"id": "bad", "format": "svg", "expressions": {"happy": "happy.png"}}),
        encoding="utf-8",
    )
    with pytest.raises(CharacterPackError, match="unsupported format"):
        load_character_pack(pack_dir)


def test_registry_rejects_duplicate_ids(tmp_path):
    from domogotchi.characters.builtin import CatCharacter

    with pytest.raises(CharacterPackError, match="duplicate"):
        CharacterRegistry(packs=[CatCharacter(), CatCharacter()])


def test_example_custom_pack_loads():
    pack_dir = Path(__file__).resolve().parents[2] / "characters" / "pixel-blob"
    pack = load_character_pack(pack_dir)
    assert pack.id == "pixel-blob"
    assert pack.name == "Pixel Blob"
    assert len(pack.available_emotions()) == len(ALL_EMOTIONS)
    canvas = Canvas(120, 84)
    for emotion in ALL_EMOTIONS:
        canvas.fill(canvas.bounds, 1)
        pack.render(canvas, Rect(14, 10, 92, 64), emotion)
        assert any(pixel == 0 for pixel in canvas.image.getdata())
