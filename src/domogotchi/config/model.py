"""Validated, immutable configuration model."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional

from domogotchi.domain.emotion import Emotion
from domogotchi.domain.scene import Scene
from domogotchi.hardware.models import DisplayInfo, default_spi_speed_hz, resolve_display_model
from domogotchi.rules.model import RuleConfig


class ConfigError(ValueError):
    """Actionable configuration error with a dotted path and message."""

    def __init__(self, path: str, message: str):
        self.path = path
        self.message = message
        super().__init__(f"{path}: {message}")


@dataclass(frozen=True)
class DeviceConfig:
    id: str = "home"
    name: str = "Domogotchi"
    language: str = "en"
    timezone: Optional[str] = None
    character: str = "cat"
    default_mode: str = "pet"
    persist_runtime: bool = True
    state_file: str = "/var/lib/domogotchi/runtime.json"


@dataclass(frozen=True)
class DisplayConfig:
    model: str = "waveshare_2in13_v4"
    orientation: int = 0
    width: Optional[int] = None
    height: Optional[int] = None
    spi_bus: int = 0
    spi_device: int = 0
    # None means "use DEFAULT_SPI_SPEED_HZ for this panel revision" (2 MHz on
    # the V2 panel, 4 MHz otherwise).  The loader always fills this in.
    spi_max_speed_hz: Optional[int] = None
    min_refresh_interval: float = 15.0
    critical_min_refresh_interval: float = 2.0
    full_refresh_interval: float = 86400.0
    partial_refresh_limit: int = 80
    sleep_after: float = 0.0
    sleep_at_night: bool = False
    show_clock: bool = True
    show_weather: bool = False

    @property
    def info(self) -> DisplayInfo:
        return resolve_display_model(self.model)

    @property
    def effective_width(self) -> int:
        return int(self.width or self.info.width)

    @property
    def effective_height(self) -> int:
        return int(self.height or self.info.height)

    @property
    def effective_spi_speed_hz(self) -> int:
        return int(self.spi_max_speed_hz or default_spi_speed_hz(self.info.key))

    @property
    def is_simulator(self) -> bool:
        return self.info.driver == "simulated"


@dataclass(frozen=True)
class TlsConfig:
    enabled: bool = False
    ca_cert: Optional[str] = None
    certfile: Optional[str] = None
    keyfile: Optional[str] = None
    insecure: bool = False


@dataclass(frozen=True)
class MqttConfig:
    enabled: bool = True
    host: str = "localhost"
    port: int = 1883
    username: Optional[str] = None
    password: Optional[str] = None
    password_file: Optional[str] = None
    client_id: Optional[str] = None
    prefix: str = "domogotchi"
    discovery_prefix: str = "homeassistant"
    discovery_enabled: bool = True
    home_state_topic: Optional[str] = None
    ha_status_topic: str = "homeassistant/status"
    qos: int = 1
    retain_state: bool = True
    retain_discovery: bool = True
    keepalive: int = 60
    protocol: str = "3.1.1"
    reconnect_min: float = 1.0
    reconnect_max: float = 120.0
    connect_timeout: float = 10.0
    command_max_age: float = 300.0
    stale_after: float = 180.0
    rediscovery_interval: float = 3600.0
    tls: TlsConfig = field(default_factory=TlsConfig)


@dataclass(frozen=True)
class NightConfig:
    enabled: bool = True
    start: str = "22:00"
    end: str = "07:00"
    mode: str = "night"
    emotion: Emotion = Emotion.SLEEPY


@dataclass(frozen=True)
class QuietHoursConfig:
    enabled: bool = False
    start: str = "22:00"
    end: str = "07:00"
    suppress_noncritical_notifications: bool = True
    force_night_mode: bool = False


@dataclass(frozen=True)
class HomeConfig:
    mode: str = "direct"
    rules: tuple[RuleConfig, ...] = ()
    default_emotion: Emotion = Emotion.HAPPY
    bored_after: float = 1800.0
    message_rotate_interval: float = 300.0
    night: NightConfig = field(default_factory=NightConfig)
    quiet_hours: QuietHoursConfig = field(default_factory=QuietHoursConfig)


@dataclass(frozen=True)
class EmotionsConfig:
    messages: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    random_messages: bool = True
    seed: Optional[int] = None


@dataclass(frozen=True)
class HealthConfig:
    enabled: bool = True
    weights: Mapping[str, float] = field(
        default_factory=lambda: {
            "air_quality": 1.0,
            "thermal": 1.0,
            "humidity": 1.0,
            "security": 1.5,
            "energy": 0.5,
            "tasks": 0.5,
            "devices": 0.5,
        }
    )
    disabled: tuple[str, ...] = ()
    min_categories: int = 2
    thresholds: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class NotificationConfig:
    default_duration: float = 300.0
    warning_duration: float = 600.0
    critical_duration: float = 1800.0
    max_stored: int = 10
    max_lifetime: float = 86400.0
    suppress_noncritical_during_quiet_hours: bool = True
    notify_entity: bool = True


@dataclass(frozen=True)
class ButtonConfig:
    pin: int
    action: str
    edge: str = "falling"
    bounce_ms: int = 250
    long_press_ms: int = 0


@dataclass(frozen=True)
class SysfsBatteryConfig:
    capacity_file: Optional[str] = None
    status_file: Optional[str] = None
    voltage_file: Optional[str] = None


@dataclass(frozen=True)
class Ina219Config:
    bus: int = 1
    address: int = 0x43
    shunt_ohms: float = 0.1
    max_voltage: float = 4.2
    min_voltage: float = 3.0


@dataclass(frozen=True)
class BatteryConfig:
    provider: str = "none"
    poll_interval: float = 60.0
    sysfs: SysfsBatteryConfig = field(default_factory=SysfsBatteryConfig)
    ina219: Ina219Config = field(default_factory=Ina219Config)


@dataclass(frozen=True)
class SimulatorConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    open_browser: bool = False
    save_frames: bool = False
    frames_dir: str = "simulator-frames"
    inject_home_state: bool = True


@dataclass(frozen=True)
class LoggingConfig:
    level: str = "INFO"
    format: str = "text"
    file: Optional[str] = None
    max_bytes: int = 1_000_000
    backup_count: int = 3


@dataclass(frozen=True)
class CharactersConfig:
    custom_dirs: tuple[str, ...] = ()
    allow_png: bool = True


@dataclass(frozen=True)
class Config:
    device: DeviceConfig = field(default_factory=DeviceConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    mqtt: MqttConfig = field(default_factory=MqttConfig)
    home: HomeConfig = field(default_factory=HomeConfig)
    emotions: EmotionsConfig = field(default_factory=EmotionsConfig)
    health: HealthConfig = field(default_factory=HealthConfig)
    notifications: NotificationConfig = field(default_factory=NotificationConfig)
    buttons: tuple[ButtonConfig, ...] = ()
    battery: BatteryConfig = field(default_factory=BatteryConfig)
    simulator: SimulatorConfig = field(default_factory=SimulatorConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    characters: CharactersConfig = field(default_factory=CharactersConfig)
    scenes: Mapping[str, Scene] = field(default_factory=dict)
    source_path: Optional[Path] = None
    base_dir: Path = field(default_factory=Path.cwd)

    def safe_dict(self) -> dict[str, Any]:
        """Configuration representation for diagnostics; secrets are redacted."""
        mqtt = self.mqtt
        return {
            "device": {
                "id": self.device.id,
                "name": self.device.name,
                "language": self.device.language,
                "timezone": self.device.timezone,
                "character": self.device.character,
                "default_mode": self.device.default_mode,
            },
            "display": {
                "model": self.display.model,
                "orientation": self.display.orientation,
                "width": self.display.effective_width,
                "height": self.display.effective_height,
                "spi_max_speed_hz": self.display.effective_spi_speed_hz,
                "min_refresh_interval": self.display.min_refresh_interval,
                "full_refresh_interval": self.display.full_refresh_interval,
                "partial_refresh_limit": self.display.partial_refresh_limit,
                "sleep_after": self.display.sleep_after,
            },
            "mqtt": {
                "enabled": mqtt.enabled,
                "host": mqtt.host,
                "port": mqtt.port,
                "username": mqtt.username,
                "password": "<redacted>" if (mqtt.password or mqtt.password_file) else None,
                "tls": mqtt.tls.enabled,
                "prefix": mqtt.prefix,
                "discovery_prefix": mqtt.discovery_prefix,
                "home_state_topic": self.home_state_topic,
            },
            "home": {
                "default_emotion": self.home.default_emotion.value,
                "rules": [rule.id for rule in self.home.rules],
                "night": {
                    "enabled": self.home.night.enabled,
                    "start": self.home.night.start,
                    "end": self.home.night.end,
                },
                "quiet_hours": {
                    "enabled": self.home.quiet_hours.enabled,
                    "start": self.home.quiet_hours.start,
                    "end": self.home.quiet_hours.end,
                },
            },
            "health": {"enabled": self.health.enabled, "weights": dict(self.health.weights)},
            "battery": {"provider": self.battery.provider},
            "characters": {"custom_dirs": list(self.characters.custom_dirs)},
            "source_path": str(self.source_path) if self.source_path else None,
        }

    @property
    def home_state_topic(self) -> str:
        return self.mqtt.home_state_topic or f"{self.mqtt.prefix}/home/state"

    @property
    def state_file(self) -> Optional[Path]:
        if not self.device.persist_runtime:
            return None
        path = Path(self.device.state_file)
        if path.is_absolute():
            return path
        return self.base_dir / path
