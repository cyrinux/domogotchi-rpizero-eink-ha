"""Transport interface."""

from __future__ import annotations

from typing import Callable, Protocol

MessageCallback = Callable[[str, bytes, bool], None]
ConnectionCallback = Callable[[bool], None]


class Transport(Protocol):
    connected: bool

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def publish(self, topic: str, payload: str, *, retain: bool = False, qos: int = 0) -> bool: ...
