"""Deterministic sample frames used by snapshot tests, docs and CLI previews."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, Sequence

from domogotchi.characters.base import CharacterPack
from domogotchi.characters.registry import CharacterRegistry
from domogotchi.config.model import Config
from domogotchi.domain.emotion import Emotion, EmotionRequest
from domogotchi.domain.notification import Notification
from domogotchi.domain.state import HomeState
from domogotchi.domain.telemetry import TelemetrySnapshot
from domogotchi.health.score import HealthScorer
from domogotchi.i18n import Translator
from domogotchi.render.context import RenderContext

SAMPLE_TIME = datetime(2026, 1, 1, 20, 30, tzinfo=timezone.utc)


def sample_home() -> HomeState:
    return HomeState.from_payload(
        {
            "timestamp": SAMPLE_TIME.isoformat(),
            "presence": "home",
            "people_home": 2,
            "sensors": {
                "temperature": {"value": 21.4, "unit": "C"},
                "humidity": {"value": 46, "unit": "%"},
                "co2": {"value": 812, "unit": "ppm"},
                "pm25": {"value": 8},
                "power": {"value": 240, "unit": "W"},
            },
            "activities": {"vacuum": "cleaning"},
            "tasks": {"dishwasher": "done"},
            "security": {"water_leak": False, "smoke": False},
            "devices": {"broker": True, "sensor": True},
            "weather": {"condition": "clear", "temperature": 12},
        },
        received_at=SAMPLE_TIME,
    )


def sample_notification(emotion: Emotion = Emotion.PANICKED) -> Notification:
    return Notification.create(
        id="sample-notification",
        title="SMOKE DETECTED",
        message="Check the kitchen and ventilate the house.",
        severity="critical",
        emotion=emotion,
        created_at=SAMPLE_TIME,
        expires_at=datetime(2026, 1, 1, 21, 0, tzinfo=timezone.utc),
        source="sample",
    )


def demo_context(
    config: Config,
    registry: CharacterRegistry,
    translator: Translator,
    *,
    mode: str = "pet",
    emotion: Emotion = Emotion.HAPPY,
    message: Optional[str] = None,
    character: Optional[str] = None,
    notification: Optional[Notification] = None,
    now: Optional[datetime] = None,
    home: Optional[HomeState] = None,
    battery: Optional[int] = 87,
    wifi: Optional[int] = -61,
) -> RenderContext:
    now = now or SAMPLE_TIME
    home = home or sample_home()
    pack: CharacterPack = registry.get(character or config.device.character)
    request = EmotionRequest.from_spec(emotion, source="demo", now=now)
    resolved = request.resolve(message or translator.messages(emotion)[0])
    health = HealthScorer(config.health).score(home)
    telemetry = TelemetrySnapshot(
        wifi_rssi=wifi,
        uptime_s=12345,
        cpu_temp_c=47.3,
        battery_percent=battery,
        charging=False,
        version="0.1.0",
        captured_at=now,
    )
    return RenderContext(
        mode=mode,
        emotion=resolved,
        character=pack,
        home=home,
        health=health,
        telemetry=telemetry,
        notification=notification,
        scene="home",
        device_name=config.device.name,
        now=now,
        translator=translator,
        config=config,
        mqtt_connected=True,
        home_data_age=30,
        last_home_update=now,
        sleep_mode=False,
        quiet_hours=False,
    )


def render_demo_frames(
    config: Config,
    registry: CharacterRegistry,
    translator: Translator,
    *,
    modes: Sequence[str] = ("pet", "dashboard", "night", "notification", "offline"),
    character: Optional[str] = None,
) -> list[tuple[str, object]]:
    from domogotchi.render.renderer import Renderer

    renderer = Renderer(config)
    notification = sample_notification()
    frames = []
    for mode in modes:
        emotion = (
            Emotion.SLEEPING
            if mode == "night"
            else Emotion.CONFUSED
            if mode == "offline"
            else Emotion.HAPPY
        )
        context = demo_context(
            config,
            registry,
            translator,
            mode=mode,
            emotion=emotion,
            notification=notification if mode == "notification" else None,
            character=character,
        )
        frames.append((mode, renderer.render(context)))
    return frames
