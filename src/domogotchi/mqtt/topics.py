"""Configurable MQTT topic map with strict validation."""

from __future__ import annotations

from dataclasses import dataclass

from domogotchi.config.model import Config


@dataclass(frozen=True)
class Topics:
    prefix: str
    device_id: str

    def __post_init__(self) -> None:
        if not self.prefix or "+" in self.prefix or "#" in self.prefix:
            raise ValueError("invalid MQTT topic prefix")
        if not self.device_id or "/" in self.device_id:
            raise ValueError("invalid MQTT device id")

    @classmethod
    def from_config(cls, config: Config) -> Topics:
        return cls(config.mqtt.prefix.strip("/"), config.device.id)

    @property
    def base(self) -> str:
        return f"{self.prefix}/{self.device_id}"

    @property
    def availability(self) -> str:
        return f"{self.base}/availability"

    @property
    def state(self) -> str:
        return f"{self.base}/state"

    @property
    def telemetry(self) -> str:
        return f"{self.base}/telemetry"

    @property
    def events(self) -> str:
        return f"{self.base}/events"

    @property
    def emotion_set(self) -> str:
        return f"{self.base}/emotion/set"

    @property
    def message_set(self) -> str:
        return f"{self.base}/message/set"

    @property
    def scene_set(self) -> str:
        return f"{self.base}/scene/set"

    @property
    def character_set(self) -> str:
        return f"{self.base}/character/set"

    @property
    def mode_set(self) -> str:
        return f"{self.base}/mode/set"

    @property
    def notification_set(self) -> str:
        return f"{self.base}/notification/set"

    @property
    def refresh_set(self) -> str:
        return f"{self.base}/refresh/set"

    @property
    def acknowledge_set(self) -> str:
        return f"{self.base}/acknowledge/set"

    @property
    def sleep_set(self) -> str:
        return f"{self.base}/sleep/set"

    @property
    def command_topics(self) -> tuple[str, ...]:
        return (
            self.emotion_set,
            self.message_set,
            self.scene_set,
            self.character_set,
            self.mode_set,
            self.notification_set,
            self.refresh_set,
            self.acknowledge_set,
            self.sleep_set,
        )

    def discovery_topic(self, discovery_prefix: str, component: str, object_id: str) -> str:
        return f"{discovery_prefix}/{component}/domogotchi_{self.device_id}/{object_id}/config"

    def describe(self) -> dict[str, str]:
        return {
            "availability": self.availability,
            "state": self.state,
            "telemetry": self.telemetry,
            "events": self.events,
            "emotion_set": self.emotion_set,
            "message_set": self.message_set,
            "scene_set": self.scene_set,
            "character_set": self.character_set,
            "mode_set": self.mode_set,
            "notification_set": self.notification_set,
            "refresh_set": self.refresh_set,
            "acknowledge_set": self.acknowledge_set,
            "sleep_set": self.sleep_set,
        }
