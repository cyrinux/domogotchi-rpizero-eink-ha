"""In-memory transport used by tests and fully offline simulator sessions."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Optional

from domogotchi.mqtt.base import ConnectionCallback, MessageCallback


@dataclass
class PublishedMessage:
    topic: str
    payload: str
    retain: bool
    qos: int


@dataclass
class FakeTransport:
    connection_callback: Optional[ConnectionCallback] = None
    message_callback: Optional[MessageCallback] = None
    auto_connect: bool = True
    connected: bool = False
    published: Deque[PublishedMessage] = field(default_factory=lambda: deque(maxlen=1000))
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def start(self) -> None:
        if self.auto_connect:
            self.connect()

    def connect(self) -> None:
        with self._lock:
            self.connected = True
        if self.connection_callback is not None:
            self.connection_callback(True)

    def disconnect(self) -> None:
        with self._lock:
            self.connected = False
        if self.connection_callback is not None:
            self.connection_callback(False)

    def stop(self) -> None:
        self.disconnect()

    def disconnect_for_simulation(self) -> None:
        self.disconnect()

    def reconnect_after_simulation(self) -> None:
        self.connect()

    def publish(self, topic: str, payload: str, *, retain: bool = False, qos: int = 0) -> bool:
        if not self.connected:
            return False
        with self._lock:
            self.published.append(PublishedMessage(topic, payload, retain, qos))
        return True

    def deliver(self, topic: str, payload: str | bytes, *, retain: bool = False) -> None:
        if self.message_callback is None:
            return
        data = payload.encode("utf-8") if isinstance(payload, str) else payload
        self.message_callback(topic, data, retain)

    def messages(self, topic: Optional[str] = None) -> list[PublishedMessage]:
        with self._lock:
            items = list(self.published)
        return [item for item in items if topic is None or item.topic == topic]

    def last(self, topic: str) -> Optional[PublishedMessage]:
        items = self.messages(topic)
        return items[-1] if items else None
