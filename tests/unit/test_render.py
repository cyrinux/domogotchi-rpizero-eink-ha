"""Rendering engine and committed snapshot tests."""

from __future__ import annotations

from dataclasses import replace

import pytest

from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion
from domogotchi.render.renderer import MODES, Renderer
from domogotchi.render.sample import demo_context, sample_notification
from tests.conftest import assert_snapshot


def context(config, registry, translator, **kwargs):
    return demo_context(config, registry, translator, **kwargs)


@pytest.mark.parametrize(
    "character,emotion,mode,name",
    [
        ("cat", Emotion.HAPPY, "pet", "pet-cat-happy"),
        ("ascii", Emotion.HAPPY, "pet", "pet-ascii-happy"),
        ("robot", Emotion.HAPPY, "pet", "pet-robot-happy"),
        ("ghost", Emotion.HAPPY, "pet", "pet-ghost-happy"),
        ("hamster", Emotion.HAPPY, "pet", "pet-hamster-happy"),
        ("cat", Emotion.SICK, "pet", "pet-cat-sick"),
        ("cat", Emotion.LOVE, "pet", "pet-cat-love"),
        ("cat", Emotion.HAPPY, "dashboard", "dashboard-cat-happy"),
        ("cat", Emotion.SLEEPING, "night", "night-cat-sleeping"),
        ("cat", Emotion.PANICKED, "notification", "notification-cat-panicked"),
        ("cat", Emotion.CONFUSED, "offline", "offline-cat-confused"),
    ],
)
def test_snapshots_250x122(
    config, registry, translator, snapshots_dir, update_snapshots, character, emotion, mode, name
):
    notification = sample_notification(Emotion.PANICKED) if mode == "notification" else None
    ctx = context(
        config,
        registry,
        translator,
        character=character,
        emotion=emotion,
        mode=mode,
        notification=notification,
    )
    if mode == "offline":
        ctx = replace(ctx, mqtt_connected=False, home_data_age=None, last_home_update=None)
    image = Renderer(config).render(ctx)
    assert image.size == (250, 122)
    assert image.mode == "1"
    assert any(pixel == 0 for pixel in image.getdata())
    assert_snapshot(image, name, snapshots_dir, update_snapshots)


def test_small_display_layout(config, registry, translator, snapshots_dir, update_snapshots):
    small = replace(
        config,
        display=replace(config.display, model="simulator", width=212, height=104),
    )
    for mode, name in (("pet", "pet-212x104"), ("dashboard", "dashboard-212x104")):
        ctx = context(small, registry, translator, mode=mode)
        image = Renderer(small).render(ctx)
        assert image.size == (212, 104)
        assert_snapshot(image, name, snapshots_dir, update_snapshots)


def test_orientation_and_resolution_do_not_crash(config, registry, translator):
    for width, height in ((320, 200), (128, 64), (250, 122)):
        sized = replace(
            config,
            display=replace(config.display, model="simulator", width=width, height=height),
        )
        for mode in MODES:
            emotion = Emotion.SLEEPING if mode == "night" else Emotion.HAPPY
            ctx = context(
                sized,
                registry,
                translator,
                mode=mode,
                emotion=emotion,
                notification=sample_notification() if mode == "notification" else None,
            )
            if mode == "offline":
                ctx = replace(ctx, mqtt_connected=False, home_data_age=None, last_home_update=None)
            image = Renderer(sized).render(ctx)
            assert image.size == (width, height)


def test_every_character_and_emotion_renders(config, registry, translator):
    for pack_id in registry.ids():
        for emotion in ALL_EMOTIONS:
            ctx = context(config, registry, translator, character=pack_id, emotion=emotion)
            image = Renderer(config).render(ctx)
            assert image.size == (250, 122)
            assert any(pixel == 0 for pixel in image.getdata())


def test_french_messages_render(config, registry, french_translator):
    ctx = context(config, registry, french_translator, emotion=Emotion.SICK)
    image = Renderer(config).render(ctx)
    assert any(pixel == 0 for pixel in image.getdata())
