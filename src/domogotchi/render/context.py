"""Immutable input to the renderer; the simulator and hardware share it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from domogotchi.characters.base import CharacterPack
from domogotchi.config.model import Config
from domogotchi.domain.emotion import Emotion, ResolvedEmotion
from domogotchi.domain.notification import Notification
from domogotchi.domain.state import HomeState
from domogotchi.domain.telemetry import TelemetrySnapshot
from domogotchi.health.score import HealthResult
from domogotchi.i18n import Translator


@dataclass(frozen=True)
class RenderContext:
    mode: str
    emotion: ResolvedEmotion
    character: CharacterPack
    home: HomeState
    health: HealthResult
    telemetry: TelemetrySnapshot
    notification: Optional[Notification]
    scene: str
    device_name: str
    now: datetime
    translator: Translator
    config: Config
    mqtt_connected: bool = False
    home_data_age: Optional[float] = None
    last_home_update: Optional[datetime] = None
    sleep_mode: bool = False
    quiet_hours: bool = False
    manual_override: Optional[Emotion] = None
