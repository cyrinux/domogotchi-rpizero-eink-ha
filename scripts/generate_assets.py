#!/usr/bin/env python3
"""Generate committed original character assets and documentation previews.

This script is intentionally deterministic: it uses the production character
renderer for built-in packs and a small original procedural blob for the custom
PNG example pack. Run from the repository root:

    python scripts/generate_assets.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from domogotchi.characters.registry import CharacterRegistry
from domogotchi.config.loader import load_config_from_dict
from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion
from domogotchi.render.canvas import Canvas
from domogotchi.render.layout import Rect

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets" / "characters"
DOCS_IMAGES = ROOT / "docs" / "images"
CUSTOM_PACK = ROOT / "characters" / "pixel-blob"

# Original blob face vocabulary, deliberately simple and readable at 1-bit.
BLOB_EYES = {
    Emotion.HAPPY: "happy",
    Emotion.EXCITED: "wide",
    Emotion.SLEEPY: "half",
    Emotion.SLEEPING: "closed",
    Emotion.SAD: "sad",
    Emotion.SWEATING: "wide",
    Emotion.SICK: "cross",
    Emotion.THIRSTY: "sad",
    Emotion.UNCOMFORTABLE: "squint",
    Emotion.ANGRY: "angry",
    Emotion.PROUD: "happy",
    Emotion.WORRIED: "wide",
    Emotion.SCARED: "wide",
    Emotion.PANICKED: "wide",
    Emotion.CONFUSED: "lookup",
    Emotion.BUSY: "focused",
    Emotion.THINKING: "lookup",
    Emotion.LOVE: "heart",
    Emotion.BORED: "half",
}
BLOB_MOUTHS = {
    Emotion.HAPPY: "smile",
    Emotion.EXCITED: "open",
    Emotion.SLEEPY: "yawn",
    Emotion.SLEEPING: "small",
    Emotion.SAD: "frown",
    Emotion.SWEATING: "small",
    Emotion.SICK: "wavy",
    Emotion.THIRSTY: "tongue",
    Emotion.UNCOMFORTABLE: "grit",
    Emotion.ANGRY: "grit",
    Emotion.PROUD: "smile",
    Emotion.WORRIED: "small",
    Emotion.SCARED: "scream",
    Emotion.PANICKED: "scream",
    Emotion.CONFUSED: "wavy",
    Emotion.BUSY: "flat",
    Emotion.THINKING: "small",
    Emotion.LOVE: "smile",
    Emotion.BORED: "flat",
}


def built_in_previews() -> None:
    config = load_config_from_dict({"device": {"persist_runtime": False}}, base_dir=ROOT)
    registry = CharacterRegistry.from_config(config)
    for pack_id in registry.ids():
        directory = ASSETS / pack_id
        directory.mkdir(parents=True, exist_ok=True)
        pack = registry.get(pack_id)
        for emotion in ALL_EMOTIONS:
            canvas = Canvas(120, 84)
            pack.render(canvas, Rect(14, 10, 92, 64), emotion)
            canvas.save(directory / f"{emotion.value}.png")


def draw_blob(emotion: Emotion) -> Image.Image:
    canvas = Canvas(80, 64)
    draw = ImageDraw.Draw(canvas.image)
    # Body: a slightly lopsided original blob drawn with filled/outlined shapes.
    draw.ellipse([9, 10, 71, 60], fill=0)
    draw.ellipse([13, 8, 31, 24], fill=0)
    draw.ellipse([49, 8, 67, 24], fill=0)
    draw.ellipse([18, 13, 29, 21], fill=1)
    draw.ellipse([51, 13, 62, 21], fill=1)
    # Feet.
    draw.ellipse([20, 54, 33, 62], fill=0)
    draw.ellipse([47, 54, 60, 62], fill=0)

    eyes = BLOB_EYES[emotion]
    eye_positions = ((31, 31), (49, 31))
    for x, y in eye_positions:
        if eyes == "closed":
            draw.line([(x - 4, y), (x + 4, y)], fill=1, width=2)
        elif eyes == "half":
            draw.rectangle([x - 4, y + 1, x + 4, y + 3], fill=1)
        elif eyes == "sad":
            draw.ellipse([x - 4, y - 1, x + 4, y + 4], fill=1)
        elif eyes == "wide":
            draw.ellipse([x - 5, y - 5, x + 5, y + 6], fill=1)
            draw.ellipse([x - 2, y - 2, x + 2, y + 3], fill=0)
        elif eyes == "cross":
            draw.line([(x - 4, y - 4), (x + 4, y + 4)], fill=1, width=2)
            draw.line([(x + 4, y - 4), (x - 4, y + 4)], fill=1, width=2)
        elif eyes == "angry":
            draw.line([(x - 4, y - 3), (x + 4, y + 1)], fill=1, width=2)
        elif eyes == "squint":
            draw.rectangle([x - 4, y, x + 4, y + 2], fill=1)
        elif eyes == "lookup":
            draw.ellipse([x - 2, y - 3, x + 3, y + 3], fill=1)
        elif eyes == "focused":
            draw.rectangle([x - 3, y - 2, x + 3, y + 3], fill=1)
        elif eyes == "heart":
            points = [(x, y + 4), (x - 5, y - 1), (x - 2, y - 5), (x, y - 2), (x + 2, y - 5), (x + 5, y - 1)]
            draw.polygon(points, fill=1)
        else:
            draw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=1)

    mouth_x, mouth_y = 40, 43
    mouth = BLOB_MOUTHS[emotion]
    if mouth == "smile":
        draw.arc([mouth_x - 7, mouth_y - 6, mouth_x + 7, mouth_y + 4], 10, 170, fill=1, width=2)
    elif mouth == "open":
        draw.ellipse([mouth_x - 6, mouth_y - 6, mouth_x + 6, mouth_y + 4], fill=1)
        draw.ellipse([mouth_x - 3, mouth_y - 1, mouth_x + 3, mouth_y + 3], fill=0)
    elif mouth == "frown":
        draw.arc([mouth_x - 7, mouth_y, mouth_x + 7, mouth_y + 9], 190, 350, fill=1, width=2)
    elif mouth == "yawn":
        draw.ellipse([mouth_x - 4, mouth_y - 3, mouth_x + 4, mouth_y + 4], fill=1)
    elif mouth == "small":
        draw.line([(mouth_x - 3, mouth_y), (mouth_x + 3, mouth_y)], fill=1, width=2)
    elif mouth == "wavy":
        draw.line([(mouth_x - 6, mouth_y), (mouth_x - 3, mouth_y + 3), (mouth_x, mouth_y), (mouth_x + 3, mouth_y + 3), (mouth_x + 6, mouth_y)], fill=1, width=2)
    elif mouth == "tongue":
        draw.arc([mouth_x - 7, mouth_y - 6, mouth_x + 7, mouth_y + 4], 10, 170, fill=1, width=2)
        draw.rectangle([mouth_x - 2, mouth_y + 2, mouth_x + 2, mouth_y + 7], fill=1)
    elif mouth == "grit":
        draw.rectangle([mouth_x - 6, mouth_y - 2, mouth_x + 6, mouth_y + 3], outline=1, width=2)
        draw.line([(mouth_x - 2, mouth_y - 2), (mouth_x - 2, mouth_y + 3)], fill=1)
        draw.line([(mouth_x + 2, mouth_y - 2), (mouth_x + 2, mouth_y + 3)], fill=1)
    elif mouth == "scream":
        draw.ellipse([mouth_x - 7, mouth_y - 6, mouth_x + 7, mouth_y + 9], fill=1)
        draw.ellipse([mouth_x - 3, mouth_y - 2, mouth_x + 3, mouth_y + 4], fill=0)
    elif mouth == "flat":
        draw.line([(mouth_x - 4, mouth_y), (mouth_x + 4, mouth_y)], fill=1, width=2)
    else:
        draw.line([(mouth_x - 3, mouth_y), (mouth_x + 3, mouth_y)], fill=1, width=2)
    return canvas.image


def custom_pack() -> None:
    assets = CUSTOM_PACK / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for emotion in ALL_EMOTIONS:
        draw_blob(emotion).save(assets / f"{emotion.value}.png")
    manifest = """id: pixel-blob
name: Pixel Blob
description: A cheerful original blob example for custom PNG character packs.
author: Domogotchi contributors
version: 1.0
format: png
fallback: happy
size: [80, 64]
expressions:
"""
    for emotion in ALL_EMOTIONS:
        manifest += f"  {emotion.value}: assets/{emotion.value}.png\n"
    (CUSTOM_PACK / "manifest.yaml").write_text(manifest, encoding="utf-8")


def docs_images() -> None:
    DOCS_IMAGES.mkdir(parents=True, exist_ok=True)
    snapshots = ROOT / "tests" / "snapshots"
    for name in (
        "pet-cat-happy",
        "dashboard-cat-happy",
        "notification-cat-panicked",
        "night-cat-sleeping",
        "offline-cat-confused",
        "pet-ascii-happy",
        "pet-robot-happy",
        "pet-ghost-happy",
        "pet-hamster-happy",
    ):
        source = snapshots / f"{name}.png"
        if source.is_file():
            shutil.copyfile(source, DOCS_IMAGES / f"{name}.png")
    # Character montage: one happy frame per built-in pack plus the blob.
    rows = []
    for directory in sorted(ASSETS.iterdir()):
        happy = directory / "happy.png"
        if happy.is_file():
            rows.append(Image.open(happy))
    blob = CUSTOM_PACK / "assets" / "happy.png"
    if blob.is_file():
        rows.append(Image.open(blob))
    if rows:
        width = max(image.width for image in rows)
        height = sum(image.height for image in rows)
        montage = Image.new("1", (width, height), 1)
        y = 0
        for image in rows:
            montage.paste(image, (0, y))
            y += image.height
        montage.save(DOCS_IMAGES / "characters-montage.png")


def main() -> None:
    built_in_previews()
    custom_pack()
    docs_images()
    print(f"Wrote built-in previews to {ASSETS}")
    print(f"Wrote custom example pack to {CUSTOM_PACK}")
    print(f"Wrote documentation images to {DOCS_IMAGES}")


if __name__ == "__main__":
    main()
