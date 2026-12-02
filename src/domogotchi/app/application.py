"""The Domogotchi application loop: state, rules, emotions, rendering and MQTT."""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections import deque
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Optional

from domogotchi import __version__
from domogotchi.app.clock import Clock
from domogotchi.characters.registry import CharacterRegistry
from domogotchi.config.model import Config
from domogotchi.domain.emotion import Emotion, EmotionRequest, ResolvedEmotion
from domogotchi.domain.notification import Notification, NotificationManager, NotificationSeverity
from domogotchi.domain.scene import Scene
from domogotchi.domain.state import HomeState, HomeStateError
from domogotchi.domain.telemetry import TelemetrySnapshot
from domogotchi.emotions.engine import (
    EmotionEngine,
    EmotionInputs,
    manual_emotion_request,
    notification_emotion_request,
)
from domogotchi.hardware.base import DisplayBackend, DisplayError, SimulatedDisplay
from domogotchi.hardware.battery import BatteryProvider, MockBattery, make_battery
from domogotchi.hardware.buttons import ButtonManager
from domogotchi.hardware.telemetry import TelemetryCollector
from domogotchi.hardware.waveshare import WaveshareDisplay
from domogotchi.health.score import HealthResult, HealthScorer
from domogotchi.i18n import Translator
from domogotchi.mqtt.commands import (
    AcknowledgeCommand,
    Command,
    CommandError,
    NotificationCommand,
    RefreshCommand,
    SetCharacterCommand,
    SetEmotionCommand,
    SetMessageCommand,
    SetModeCommand,
    SetSceneCommand,
    SetSleepCommand,
    parse_command,
)
from domogotchi.mqtt.fake import FakeTransport
from domogotchi.mqtt.payloads import (
    build_discovery_payloads,
    build_event_payload,
    build_state_payload,
    build_telemetry_payload,
)
from domogotchi.mqtt.topics import Topics
from domogotchi.mqtt.transport import MqttTransport
from domogotchi.render.context import RenderContext
from domogotchi.render.renderer import Renderer
from domogotchi.rules.engine import RuleEngine, RuleEvent
from domogotchi.utils import add_seconds, isoformat, local_timezone, time_in_windows

LOG = logging.getLogger(__name__)


class Application:
    def __init__(
        self,
        config: Config,
        *,
        clock: Optional[Clock] = None,
        display: Optional[DisplayBackend] = None,
        transport: Any = None,
        translator: Optional[Translator] = None,
        registry: Optional[CharacterRegistry] = None,
        battery: Optional[BatteryProvider] = None,
        telemetry: Optional[TelemetryCollector] = None,
    ):
        self.config = config
        self.clock = clock or Clock()
        self.tz = local_timezone(config.device.timezone)
        self.translator = translator or Translator(
            config.device.language, message_overrides=config.emotions.messages
        )
        self.registry = registry or CharacterRegistry.from_config(config)
        self.display = display or self._make_display()
        self.topics = Topics.from_config(config)
        self.battery = battery if battery is not None else make_battery(config.battery)
        self.telemetry_collector = telemetry or TelemetryCollector(config, self.battery)
        self.renderer = Renderer(config)
        self.health_scorer = HealthScorer(config.health)
        self.rule_engine = RuleEngine(config, self.translator)
        self.emotion_engine = EmotionEngine(config, self.translator)
        self.notifications = NotificationManager(max_stored=config.notifications.max_stored)
        self.transport = transport or self._make_transport()
        if hasattr(self.transport, "message_callback"):
            self.transport.message_callback = self._on_mqtt_message
        if hasattr(self.transport, "connection_callback"):
            self.transport.connection_callback = self._on_mqtt_connection

        self.character_id = config.device.character
        self.manual_request: Optional[EmotionRequest] = None
        self.scene = Scene(name="home")
        self.mode_override: Optional[str] = None
        self.sleep_mode = False
        self.message_override: Optional[str] = None
        self.message_expires_at: Optional[datetime] = None
        self._rule_mode: Optional[str] = None
        self._rule_scene: Optional[str] = None

        self.home = HomeState.empty()
        self._last_home_update: Optional[datetime] = None
        self._last_activity_at = self.clock.now()
        self.mqtt_connected = False
        self._simulated_disconnected = False
        self._discovery_needed = True
        self._last_discovery_monotonic = 0.0
        self._last_telemetry_collect = 0.0
        self._last_telemetry_publish = 0.0
        self._telemetry_interval = (
            max(5.0, config.battery.poll_interval) if config.battery.provider != "none" else 30.0
        )
        self._telemetry_dirty = True
        self._state_dirty = True
        self._last_state_payload: Optional[str] = None
        self._last_state_fingerprint: Optional[str] = None
        self._last_state_publish_monotonic = 0.0
        self._state_publish_interval = 60.0
        self._last_telemetry_payload: Optional[str] = None
        self._last_discovery_payloads: list[tuple[str, str]] = []

        self.resolved: Optional[ResolvedEmotion] = None
        self.display_mode = "pet"
        self.health = self.health_scorer.score(self.home)
        self.telemetry = TelemetrySnapshot(version=__version__, captured_at=self.clock.now())
        self._last_signature: Optional[tuple] = None
        self._last_frame_hash: Optional[bytes] = None
        self._last_display_monotonic = 0.0
        self._dirty = True
        self._force_refresh = True
        self._display_asleep = False
        self._display_error_count = 0
        self._display_retry_at = 0.0
        self._last_minute = ""
        self._runtime_error_logged = False
        self._runtime_dirty = False

        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._state_lock = threading.RLock()
        self.events: Deque[dict[str, Any]] = deque(maxlen=50)
        self.buttons: Optional[ButtonManager] = None

        self._load_runtime()
        self._load_scene()

    # ------------------------------------------------------------------
    # Construction helpers
    # ------------------------------------------------------------------

    def _make_display(self) -> DisplayBackend:
        if self.config.display.is_simulator:
            return SimulatedDisplay(
                self.config,
                save_frames=self.config.simulator.save_frames,
            )
        return WaveshareDisplay(self.config)

    def _make_transport(self):
        if not self.config.mqtt.enabled:
            return FakeTransport(auto_connect=False)
        return MqttTransport(
            self.config,
            self.topics,
            message_callback=self._on_mqtt_message,
            connection_callback=self._on_mqtt_connection,
        )

    def _load_scene(self) -> None:
        definition = self.config.scenes.get("home")
        self.scene = definition or Scene(name="home")

    def _load_runtime(self) -> None:
        path = self.config.state_file
        if path is None or not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            LOG.warning("ignoring unreadable runtime state %s: %s", path, exc)
            return
        if not isinstance(data, dict):
            LOG.warning("ignoring runtime state %s: expected a JSON object", path)
            return
        character = data.get("character")
        if isinstance(character, str) and self.registry.has(character):
            self.character_id = character
        mode = data.get("display_mode")
        if mode in {"auto", "pet", "dashboard", "notification", "night", "offline"}:
            self.mode_override = None if mode == "auto" else mode
        self.sleep_mode = bool(data.get("sleep_mode", False))
        emotion_value = data.get("manual_override")
        emotion = None
        if isinstance(emotion_value, str):
            from domogotchi.domain.emotion import coerce_emotion

            emotion = coerce_emotion(emotion_value)
        expires_at = data.get("manual_override_expires_at")
        if emotion is not None:
            try:
                from domogotchi.utils import parse_datetime

                expiry = parse_datetime(expires_at)
            except ValueError:
                expiry = None
            now = self.clock.now()
            if expiry is None or expiry > now:
                self.manual_request = EmotionRequest.from_spec(
                    emotion,
                    source="manual",
                    now=now,
                    priority=700,
                    expires_at=expiry,
                    critical=False,
                )

    def _save_runtime(self, *, force: bool = False) -> None:
        path = self.config.state_file
        if path is None or (not force and not self._runtime_dirty):
            return
        data = {
            "version": 1,
            "character": self.character_id,
            "display_mode": self.mode_override or "auto",
            "sleep_mode": self.sleep_mode,
            "manual_override": self.manual_request.emotion.value if self.manual_request else None,
            "manual_override_expires_at": (
                isoformat(self.manual_request.expires_at)
                if self.manual_request and self.manual_request.expires_at
                else None
            ),
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".tmp")
            temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temporary.replace(path)
            self._runtime_dirty = False
        except OSError as exc:
            if not self._runtime_error_logged:
                LOG.warning("cannot persist runtime settings to %s: %s", path, exc)
                self._runtime_error_logged = True

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        try:
            self.display.initialize()
        except DisplayError as exc:
            LOG.error("display initialization failed; will retry on refresh: %s", exc)
            self._publish_event("display_error", {"message": str(exc)})
        self.buttons = ButtonManager(self.config.buttons, self._button_action)
        self.buttons.start()
        if self.config.mqtt.enabled:
            self.transport.start()
        else:
            LOG.info("MQTT disabled; running in local-only mode")
        self._collect_telemetry(self.clock.now(), force=True)
        self._wake.set()

    def run(self, stop_event: Optional[threading.Event] = None) -> None:
        self.start()
        try:
            # Paint right away instead of waiting for the first one-second wake-up
            # (systemd only reports "active" once run() is executing).
            try:
                self.tick()
            except Exception:
                LOG.exception("first application tick failed; continuing")
            while not self._stop.is_set() and (stop_event is None or not stop_event.is_set()):
                self._wake.wait(timeout=1.0)
                self._wake.clear()
                try:
                    self.step()
                except Exception:
                    LOG.exception("unhandled application tick error; continuing")
                    self._display_retry_at = self.clock.monotonic() + 5.0
        finally:
            self.stop()

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            if self.buttons is not None:
                self.buttons.close()
        except Exception:
            LOG.exception("button shutdown error")
        try:
            self.transport.stop()
        except Exception:
            LOG.exception("MQTT shutdown error")
        try:
            self.display.sleep()
            self.display.close()
        except Exception:
            LOG.exception("display shutdown error")
        self._save_runtime(force=True)
        LOG.info("Domogotchi stopped")

    def step(self) -> None:
        if self.buttons is not None:
            for action in self.buttons.poll(self.clock.monotonic()):
                self._button_action(action)
        self._process_queue()
        self.tick()

    # ------------------------------------------------------------------
    # Public simulator/test helpers
    # ------------------------------------------------------------------

    def submit_home_state(self, payload: dict[str, Any] | str) -> None:
        self._queue.put(("home", payload))
        self._wake.set()

    def submit_command(self, command: Command) -> None:
        self._queue.put(("command", command))
        self._wake.set()

    def submit_mqtt_disconnect(self) -> None:
        self._queue.put(("simulated_connection", False))
        self._wake.set()

    def submit_mqtt_reconnect(self) -> None:
        self._queue.put(("simulated_connection", True))
        self._wake.set()

    def snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            current = self.notifications.current(self.clock.now())
            latest = self.notifications.latest(self.clock.now())
            effective = self.display_mode
            return {
                "device": {
                    "id": self.config.device.id,
                    "name": self.config.device.name,
                    "version": __version__,
                },
                "emotion": self.resolved.emotion.value if self.resolved else None,
                "message": self.resolved.message if self.resolved else None,
                "source": self.resolved.source if self.resolved else None,
                "critical": self.resolved.critical if self.resolved else False,
                "scene": self.scene.name,
                "character": self.character_id,
                "display_mode": self.mode_override or "auto",
                "effective_display_mode": effective,
                "sleep_mode": self.sleep_mode,
                "manual_override": self.manual_request.emotion.value
                if self.manual_request
                else None,
                "health": self.health.to_dict(),
                "notification": (current or latest).to_dict() if (current or latest) else None,
                "home": self.home.to_dict(),
                "telemetry": self.telemetry.to_dict(),
                "mqtt": {
                    "enabled": self.config.mqtt.enabled,
                    "connected": self._effective_connected(),
                    "simulated_disconnected": self._simulated_disconnected,
                },
                "display": {
                    "model": self.config.display.model,
                    "width": self.config.display.effective_width,
                    "height": self.config.display.effective_height,
                    "orientation": self.config.display.orientation,
                },
                "events": list(self.events)[-20:],
                "characters": self.registry.ids(),
                "scenes": sorted(self.config.scenes),
            }

    def save_frame(self, path: str | Path) -> Path | None:
        path = Path(path)
        if isinstance(self.display, SimulatedDisplay):
            return self.display.save_current(path)
        return None

    def set_simulator_resolution(self, width: int, height: int) -> None:
        with self._state_lock:
            display = replace(
                self.config.display,
                width=max(32, min(1024, int(width))),
                height=max(32, min(1024, int(height))),
                model="simulator",
            )
            self.config = replace(self.config, display=display)
            if isinstance(self.display, SimulatedDisplay):
                self.display.resize(display.effective_width, display.effective_height)
            self.renderer = Renderer(self.config)
            self._last_frame_hash = None
            self._last_signature = None
            self._dirty = True
            self._force_refresh = True
            self._display_asleep = False
        self._wake.set()

    def set_simulated_battery(self, percent: int, charging: bool) -> None:
        if isinstance(self.battery, MockBattery):
            self.battery.set(int(percent), bool(charging))
            self._collect_telemetry(self.clock.now(), force=True)
            self._telemetry_dirty = True
        self._wake.set()

    def set_simulated_telemetry(self, values: dict[str, Any]) -> None:
        """Inject Wi-Fi/CPU values for a fully fake desktop preview."""
        self.telemetry = replace(
            self.telemetry,
            wifi_rssi=values.get("wifi_rssi", self.telemetry.wifi_rssi),
            cpu_temp_c=values.get("cpu_temp_c", self.telemetry.cpu_temp_c),
            uptime_s=values.get("uptime_s", self.telemetry.uptime_s),
            captured_at=self.clock.now(),
        )
        self._telemetry_dirty = True
        self._wake.set()

    # ------------------------------------------------------------------
    # Queue and callbacks
    # ------------------------------------------------------------------

    def _on_mqtt_message(self, topic: str, payload: bytes, retain: bool) -> None:
        now = self.clock.now()
        if self.config.mqtt.ha_status_topic and topic == self.config.mqtt.ha_status_topic:
            text = payload.decode("utf-8", errors="replace").strip().lower()
            if text == "online":
                self._queue.put(("rediscover", None))
                self._wake.set()
            return
        if topic == self.config.home_state_topic:
            self._queue.put(("home", payload))
            self._wake.set()
            return
        if topic in self.topics.command_topics:
            try:
                command = parse_command(
                    topic,
                    payload,
                    now=now,
                    topics=self.topics,
                    max_age=self.config.mqtt.command_max_age,
                    retained=retain,
                    notification_config=self.config.notifications,
                )
            except CommandError as exc:
                LOG.warning("rejected MQTT command on %s: %s", topic, exc)
                self._queue.put(("command_error", str(exc)))
                self._wake.set()
                return
            self._queue.put(("command", command))
            self._wake.set()
            return
        if topic.startswith(f"{self.config.mqtt.prefix}/") and topic.endswith("/events"):
            return  # outbound-only event stream
        LOG.debug("ignoring MQTT message on %s", topic)

    def _on_mqtt_connection(self, connected: bool) -> None:
        self._queue.put(("connection", connected))
        self._wake.set()

    def _process_queue(self) -> None:
        while True:
            try:
                kind, value = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                self._apply_queue_item(kind, value)
            except Exception:
                LOG.exception("error applying %s item", kind)

    def _apply_queue_item(self, kind: str, value: Any) -> None:
        now = self.clock.now()
        if kind == "home":
            self._apply_home_payload(value, now)
        elif kind == "command":
            self._apply_command(value, now)
        elif kind == "connection":
            self._apply_connection(bool(value), now)
        elif kind == "simulated_connection":
            self._simulated_disconnected = not bool(value)
            if self.config.mqtt.enabled:
                if value:
                    if hasattr(self.transport, "reconnect_after_simulation"):
                        self.transport.reconnect_after_simulation()
                else:
                    if hasattr(self.transport, "disconnect_for_simulation"):
                        self.transport.disconnect_for_simulation()
            self._publish_event(
                "mqtt_simulated_connected" if value else "mqtt_simulated_disconnected",
                {"connected": bool(value)},
            )
            self._wake.set()
        elif kind == "rediscover":
            self._discovery_needed = True
            self._wake.set()
        elif kind == "command_error":
            self._publish_event("command_rejected", {"reason": value})
        elif kind == "action":
            self._button_action(str(value))

    def _apply_connection(self, connected: bool, now: datetime) -> None:
        if connected != self.mqtt_connected:
            self.mqtt_connected = connected
            self._discovery_needed = True
            self._state_dirty = True
            self._telemetry_dirty = True
            self._publish_event(
                "mqtt_connected" if connected else "mqtt_disconnected",
                {"connected": connected},
            )
            LOG.info("MQTT connection state changed to %s", "online" if connected else "offline")
        self._wake.set()

    def _apply_home_payload(self, payload: Any, now: datetime) -> None:
        try:
            if isinstance(payload, bytes):
                payload = payload.decode("utf-8")
            if isinstance(payload, str):
                payload = json.loads(payload)
            if not isinstance(payload, dict):
                raise HomeStateError("home state payload must be a JSON object")
            state = HomeState.from_payload(payload, received_at=now)
        except (json.JSONDecodeError, ValueError, HomeStateError) as exc:
            LOG.warning("ignoring invalid home state payload: %s", exc)
            self._publish_event("home_state_invalid", {"reason": str(exc)})
            return
        self.home = state
        self._last_home_update = state.updated_at or now
        self._last_activity_at = now
        LOG.debug("received home state with %d sensors", len(state.sensors))
        self._wake.set()

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    def _apply_command(self, command: Command, now: datetime) -> None:
        if isinstance(command, SetEmotionCommand):
            if command.emotion is None:
                self.manual_request = None
            else:
                expires_at = command.expires_at
                if expires_at is None and command.duration:
                    expires_at = add_seconds(now, command.duration)
                self.manual_request = EmotionRequest.from_spec(
                    command.emotion,
                    source="manual",
                    now=now,
                    priority=700,
                    message=command.message,
                    expires_at=expires_at,
                    critical=False,
                )
            self._runtime_dirty = True
            self._publish_event(
                "manual_emotion",
                {"emotion": command.emotion.value if command.emotion else "auto"},
            )
        elif isinstance(command, SetMessageCommand):
            self.message_override = command.message
            self.message_expires_at = command.expires_at
            self._publish_event("message_override", {"message": command.message})
        elif isinstance(command, SetSceneCommand):
            self._apply_scene_command(command.scene, now)
        elif isinstance(command, SetCharacterCommand):
            pack = self.registry.get(command.character)
            self.character_id = pack.id
            self._runtime_dirty = True
            self._publish_event("character_changed", {"character": pack.id})
        elif isinstance(command, SetModeCommand):
            self.mode_override = None if command.mode == "auto" else command.mode
            self._runtime_dirty = True
            self._publish_event("display_mode_changed", {"mode": command.mode})
        elif isinstance(command, NotificationCommand):
            notification = command.notification
            self.notifications.add(notification, now=now)
            self._publish_event(
                "notification_received",
                {
                    "id": notification.id,
                    "title": notification.title,
                    "severity": notification.severity.value,
                    "expires_at": isoformat(notification.expires_at)
                    if notification.expires_at
                    else None,
                },
            )
        elif isinstance(command, RefreshCommand):
            self._force_refresh = True
        elif isinstance(command, AcknowledgeCommand):
            acknowledged = (
                self.notifications.acknowledge_all(now)
                if command.all
                else self.notifications.acknowledge(now, command.notification_id)
            )
            for item in acknowledged:
                self._publish_event(
                    "notification_acknowledged",
                    {"id": item.id, "severity": item.severity.value},
                )
            if not acknowledged:
                LOG.debug("acknowledge command found no active notification")
        elif isinstance(command, SetSleepCommand):
            self.sleep_mode = command.sleep
            self._runtime_dirty = True
            self._publish_event("sleep_mode_changed", {"sleep": command.sleep})
        self._wake.set()

    def _apply_scene_command(self, scene: Scene, now: datetime) -> None:
        definition = self.config.scenes.get(scene.key)
        merged = scene
        if definition is not None:
            merged = Scene(
                name=scene.name,
                emotion=scene.emotion or definition.emotion,
                message=scene.message or definition.message,
                display_mode=scene.display_mode or definition.display_mode,
                priority=scene.priority or definition.priority,
                duration=scene.duration if scene.duration is not None else definition.duration,
                created_at=now,
                expires_at=scene.expires_at,
                source=scene.source,
            )
        else:
            merged = replace(merged, created_at=now)
        if merged.duration and merged.expires_at is None:
            merged = replace(merged, expires_at=add_seconds(now, merged.duration))
        self.scene = merged
        self._publish_event(
            "scene_changed",
            {"scene": merged.name, "emotion": merged.emotion.value if merged.emotion else None},
        )

    def _button_action(self, action: str) -> None:
        now = self.clock.now()
        self._dirty = True
        if action == "refresh":
            self._force_refresh = True
        elif action == "acknowledge":
            for item in self.notifications.acknowledge_all(now):
                self._publish_event("notification_acknowledged", {"id": item.id})
        elif action == "sleep_toggle":
            self.sleep_mode = not self.sleep_mode
            self._runtime_dirty = True
        elif action == "next_character":
            ids = self.registry.ids()
            index = (ids.index(self.character_id) + 1) % len(ids) if ids else 0
            if ids:
                self.character_id = ids[index]
                self._runtime_dirty = True
        elif action == "next_mode":
            modes = ["auto", "pet", "dashboard", "night"]
            current = self.mode_override or "auto"
            next_mode = (
                modes[(modes.index(current) + 1) % len(modes)] if current in modes else "auto"
            )
            self.mode_override = None if next_mode == "auto" else next_mode
            self._runtime_dirty = True
        elif action == "toggle_night":
            self.mode_override = None if self.mode_override == "night" else "night"
            self._runtime_dirty = True
        elif action.startswith("emotion:"):
            emotion = action.split(":", 1)[1]
            from domogotchi.domain.emotion import coerce_emotion

            parsed = coerce_emotion(emotion)
            if parsed:
                self.manual_request = manual_emotion_request(parsed, now=now)
                self._runtime_dirty = True
        elif action.startswith("character:"):
            identifier = action.split(":", 1)[1]
            if self.registry.has(identifier):
                self.character_id = identifier
                self._runtime_dirty = True
        elif action.startswith("mode:"):
            mode = action.split(":", 1)[1]
            self.mode_override = None if mode == "auto" else mode
            self._runtime_dirty = True
        self._wake.set()

    # ------------------------------------------------------------------
    # Main tick
    # ------------------------------------------------------------------

    def tick(self, now: Optional[datetime] = None) -> None:
        with self._state_lock:
            now = (now or self.clock.now()).astimezone(timezone.utc)
            local_now = now.astimezone(self.tz)
            monotonic = self.clock.monotonic()
            connected = self._effective_connected()
            home_age = self.home.age_seconds(now)
            home_fresh = (
                self.home.received_at is not None
                and home_age is not None
                and home_age <= self.config.mqtt.stale_after
            )
            quiet_hours = self._in_quiet_hours(local_now)
            night = self._in_night(local_now) or (
                quiet_hours and self.config.home.quiet_hours.force_night_mode
            )

            self._expire_overrides(now)
            self._collect_telemetry(now)

            requests: list[EmotionRequest] = []
            if self.config.home.mode == "automatic" and connected and home_fresh:
                outcome = self.rule_engine.evaluate(self.home, local_now)
                for notification in outcome.notifications:
                    self.notifications.add(notification, now=local_now)
                    self._publish_event(
                        "rule_notification",
                        {
                            "id": notification.id,
                            "rule_id": notification.source,
                            "severity": notification.severity.value,
                        },
                    )
                for event in outcome.events:
                    self._publish_rule_event(event, local_now)
                self._rule_mode = outcome.mode
                if outcome.scene:
                    definition = self.config.scenes.get(outcome.scene.lower().replace(" ", "_"))
                    if definition:
                        self.scene = definition
                    else:
                        self.scene = Scene(name=outcome.scene, created_at=local_now)
                requests = self.rule_engine.active_requests(local_now)
            elif self.config.home.mode == "automatic":
                requests = self.rule_engine.active_requests(local_now)
                self._rule_mode = None
            else:
                self._rule_mode = None

            self.notifications.purge(local_now)
            current_notification = self.notifications.current(local_now)
            latest_notification = self.notifications.latest(local_now)
            notification_suppressed = (
                current_notification is not None
                and not current_notification.critical
                and (
                    (
                        quiet_hours
                        and self.config.notifications.suppress_noncritical_during_quiet_hours
                    )
                    or self.sleep_mode
                )
            )
            critical_rule = any(
                request.critical and not request.expired(local_now) for request in requests
            )
            critical_notification = (
                current_notification is not None and current_notification.critical
            )

            mode = self._pick_display_mode(
                connected=connected,
                home_fresh=home_fresh,
                night=night,
                quiet_hours=quiet_hours,
                current_notification=current_notification,
                notification_suppressed=notification_suppressed,
                critical_rule=critical_rule,
                critical_notification=critical_notification,
            )
            self.display_mode = mode

            notification_request = None
            if mode == "notification" and current_notification is not None:
                notification_emotion = (
                    current_notification.emotion
                    or {
                        NotificationSeverity.INFO: Emotion.HAPPY,
                        NotificationSeverity.WARNING: Emotion.WORRIED,
                        NotificationSeverity.CRITICAL: Emotion.PANICKED,
                    }[current_notification.severity]
                )
                notification_request = notification_emotion_request(
                    emotion=notification_emotion,
                    severity=current_notification.severity,
                    source=f"notification:{current_notification.id}",
                    now=local_now,
                    expires_at=current_notification.expires_at,
                )

            scene_request = None
            if self.scene.emotion is not None and not self.scene.expired(local_now):
                scene_request = EmotionRequest.from_spec(
                    self.scene.emotion,
                    source=f"scene:{self.scene.key}",
                    now=local_now,
                    priority=self.scene.priority,
                    message=self.scene.message,
                    expires_at=self.scene.expires_at,
                    critical=False,
                )

            idle_seconds = max(0.0, (local_now - self._last_activity_at).total_seconds())
            inputs = EmotionInputs(
                now=local_now,
                home=self.home,
                requests=requests,
                manual_override=self.manual_request
                if self.manual_request and not self.manual_request.expired(local_now)
                else None,
                scene_request=scene_request,
                notification_request=notification_request,
                connected=connected,
                home_fresh=home_fresh if self.config.home.mode == "automatic" else True,
                night=night,
                sleep_mode=self.sleep_mode,
                quiet_hours=quiet_hours,
                idle_seconds=idle_seconds,
                default_emotion=self.config.home.default_emotion,
            )
            resolved = self.emotion_engine.resolve(inputs)
            if (
                self.message_override
                and self.message_expires_at is not None
                and self.message_expires_at <= local_now
            ):
                self.message_override = None
                self.message_expires_at = None
            if self.message_override and not resolved.critical:
                resolved = replace(resolved, message=self.message_override)
            if (
                mode == "offline"
                and not resolved.critical
                and self.manual_request is None
                and self.scene.emotion is None
            ):
                offline_emotion = Emotion.CONFUSED if not connected else Emotion.THINKING
                offline_message = (
                    self.translator.messages(offline_emotion)[0]
                    if self.translator.messages(offline_emotion)
                    else self.translator.emotion_label(offline_emotion)
                )
                resolved = ResolvedEmotion(
                    emotion=offline_emotion,
                    message=offline_message,
                    source="offline",
                    priority=160 if not connected else 120,
                    severity=30,
                    critical=False,
                    since=self.resolved.since
                    if self.resolved and self.resolved.emotion is offline_emotion
                    else local_now,
                    expires_at=None,
                    acknowledged=False,
                )
            self.resolved = resolved

            health = self.health_scorer.score(self.home)
            self.health = health
            self._save_runtime()

            signature = self._render_signature(
                mode, resolved, current_notification, local_now, home_age
            )
            if signature != self._last_signature:
                self._last_signature = signature
                self._dirty = True
                self._wake.set()
            self._render_if_needed(
                mode=mode,
                resolved=resolved,
                notification=current_notification,
                health=health,
                local_now=local_now,
                home_age=home_age,
                connected=connected,
                quiet_hours=quiet_hours,
                monotonic=monotonic,
            )
            self._publish_state(
                local_now=local_now,
                resolved=resolved,
                health=health,
                notification=current_notification or latest_notification,
                connected=connected,
                home_fresh=home_fresh,
                active_rules=(
                    self.rule_engine.active_rules() if self.config.home.mode == "automatic" else []
                ),
                monotonic=monotonic,
            )
            self._publish_telemetry_if_due(monotonic)
            self._publish_discovery_if_due(monotonic, connected)
            self._maybe_sleep_display(local_now, night, current_notification, monotonic)
            self._last_minute = local_now.strftime("%H:%M")

    def _pick_display_mode(
        self,
        *,
        connected: bool,
        home_fresh: bool,
        night: bool,
        quiet_hours: bool,
        current_notification: Optional[Notification],
        notification_suppressed: bool,
        critical_rule: bool,
        critical_notification: bool,
    ) -> str:
        if critical_notification:
            return "notification"
        if critical_rule:
            # A critical rule wins over manual/sleep/night.  If an active
            # notification exists, it is still less important than the rule.
            return "pet"
        if self.sleep_mode:
            return "night"
        if self.mode_override:
            return self.mode_override
        if self.scene.display_mode:
            return self.scene.display_mode
        if quiet_hours and self.config.home.quiet_hours.force_night_mode:
            return "night"
        # A concrete notification is more useful than the offline screen; it is
        # already subject to sleep/quiet-hours suppression above.
        if current_notification is not None and not notification_suppressed:
            return "notification"
        if self.config.mqtt.enabled and not connected:
            return "offline"
        if self.config.home.mode == "automatic" and not home_fresh:
            return "offline"
        if self._rule_mode:
            return self._rule_mode
        if night:
            return self.config.home.night.mode
        default = self.config.device.default_mode
        return "pet" if default == "auto" else default

    def _effective_connected(self) -> bool:
        if self._simulated_disconnected:
            return False
        if not self.config.mqtt.enabled:
            return True
        return self.mqtt_connected

    def _in_quiet_hours(self, moment: datetime) -> bool:
        quiet = self.config.home.quiet_hours
        if not quiet.enabled:
            return False
        return time_in_windows(moment, [f"{quiet.start}-{quiet.end}"])

    def _in_night(self, moment: datetime) -> bool:
        night = self.config.home.night
        if not night.enabled:
            return False
        return time_in_windows(moment, [f"{night.start}-{night.end}"])

    def _expire_overrides(self, now: datetime) -> None:
        if self.manual_request and self.manual_request.expired(now):
            self.manual_request = None
            self._runtime_dirty = True
        if self.message_override and self.message_expires_at and self.message_expires_at <= now:
            self.message_override = None
            self.message_expires_at = None
        if self.scene.expired(now):
            self.scene = Scene(name="home")
            self._publish_event("scene_expired", {"scene": "home"})

    def _collect_telemetry(self, now: datetime, *, force: bool = False) -> None:
        monotonic = self.clock.monotonic()
        if not force and monotonic - self._last_telemetry_collect < self._telemetry_interval:
            return
        self._last_telemetry_collect = monotonic
        snapshot = replace(self.telemetry_collector.collect(now), version=__version__)
        if snapshot != self.telemetry:
            self.telemetry = snapshot
            self._telemetry_dirty = True
            self._wake.set()

    def _render_signature(
        self,
        mode: str,
        resolved: ResolvedEmotion,
        notification: Optional[Notification],
        local_now: datetime,
        home_age: Optional[float],
    ) -> tuple:
        clock_text = ""
        if self.config.display.show_clock and mode in {"pet", "dashboard", "night"}:
            clock_text = local_now.strftime("%H:%M")
        signature: list[Any] = [
            mode,
            resolved.emotion.value,
            resolved.source,
            resolved.acknowledged,
            self.character_id,
            self.scene.name,
            self.sleep_mode,
            clock_text,
        ]
        if mode in {"pet", "dashboard"}:
            signature.extend(
                [
                    resolved.message,
                    self._temperature_text(),
                    self._humidity_text(),
                    self._co2_text(),
                    self.health.display_score,
                    self.telemetry.battery_percent,
                    self.telemetry.wifi_rssi,
                    self._activity_text(),
                ]
            )
            if self.config.display.show_weather:
                signature.append(self._weather_text())
        elif mode == "notification":
            if notification is not None:
                signature.extend(
                    [
                        notification.id,
                        notification.title,
                        notification.message,
                        notification.severity.value,
                        notification.acknowledged,
                        notification.expires_at.strftime("%H:%M")
                        if notification.expires_at
                        else "",
                    ]
                )
        elif mode == "offline":
            signature.extend(
                [
                    self._effective_connected(),
                    int(home_age) if home_age is not None else None,
                    self._last_home_update.strftime("%d/%m %H:%M")
                    if self._last_home_update
                    else None,
                ]
            )
        elif mode == "night":
            signature.append(self.telemetry.battery_percent)
        return tuple(signature)

    def _render_if_needed(
        self,
        *,
        mode: str,
        resolved: ResolvedEmotion,
        notification: Optional[Notification],
        health: HealthResult,
        local_now: datetime,
        home_age: Optional[float],
        connected: bool,
        quiet_hours: bool,
        monotonic: float,
    ) -> None:
        critical = resolved.critical or (notification is not None and notification.critical)
        min_interval = (
            self.config.display.critical_min_refresh_interval
            if critical
            else self.config.display.min_refresh_interval
        )
        if self._display_retry_at and monotonic < self._display_retry_at:
            return
        if self._display_retry_at and monotonic >= self._display_retry_at:
            self._display_retry_at = 0.0
            self._force_refresh = True
            self._dirty = True
        if not self._dirty and not self._force_refresh:
            return
        if not self._force_refresh and monotonic - self._last_display_monotonic < min_interval:
            return
        context = RenderContext(
            mode=mode,
            emotion=resolved,
            character=self.registry.get(self.character_id),
            home=self.home,
            health=health,
            telemetry=self.telemetry,
            notification=notification,
            scene=self.scene.name,
            device_name=self.config.device.name,
            now=local_now,
            translator=self.translator,
            config=self.config,
            mqtt_connected=connected,
            home_data_age=home_age,
            last_home_update=self._last_home_update,
            sleep_mode=self.sleep_mode,
            quiet_hours=quiet_hours,
            manual_override=self.manual_request.emotion if self.manual_request else None,
        )
        try:
            image = self.renderer.render(context)
        except Exception:
            LOG.exception("rendering failed")
            self._display_retry_at = monotonic + 10.0
            return
        frame_hash = image.tobytes()
        if frame_hash == self._last_frame_hash and not self._force_refresh:
            self._dirty = False
            self._force_refresh = False
            return
        partial = (
            not self._force_refresh
            and not self._display_asleep
            and self.display.capabilities.partial_refresh
        )
        if self._display_asleep:
            try:
                self.display.initialize()
            except DisplayError as exc:
                LOG.warning("could not wake display: %s", exc)
        try:
            self.display.display(image, partial=partial)
        except DisplayError as exc:
            self._display_error_count += 1
            delay = min(120.0, 2.0 ** min(self._display_error_count, 6))
            self._display_retry_at = monotonic + delay
            LOG.error("display refresh failed (retry in %.0fs): %s", delay, exc)
            self._publish_event("display_error", {"message": str(exc), "retry_in_s": delay})
            self._dirty = True
            return
        self._last_frame_hash = frame_hash
        self._last_display_monotonic = monotonic
        self._display_asleep = False
        self._display_error_count = 0
        self._dirty = False
        self._force_refresh = False
        self._last_signature = self._render_signature(
            mode, resolved, notification, local_now, home_age
        )

    def _maybe_sleep_display(
        self,
        local_now: datetime,
        night: bool,
        notification: Optional[Notification],
        monotonic: float,
    ) -> None:
        if notification is not None and notification.critical:
            return
        threshold = self.config.display.sleep_after
        if self.config.display.sleep_at_night and night:
            threshold = max(60.0, threshold or 60.0)
            if threshold > 300.0:
                threshold = 300.0
        if threshold <= 0 or self._display_asleep:
            return
        if monotonic - self._last_display_monotonic >= threshold:
            try:
                self.display.sleep()
                self._display_asleep = True
                LOG.debug("display sleeping after %.0fs idle", threshold)
            except Exception:
                LOG.exception("display sleep failed")
        _ = local_now

    # ------------------------------------------------------------------
    # Publishing
    # ------------------------------------------------------------------

    def _publish_state(
        self,
        *,
        local_now: datetime,
        resolved: ResolvedEmotion,
        health: HealthResult,
        notification: Optional[Notification],
        connected: bool,
        home_fresh: bool,
        active_rules: list,
        monotonic: float,
    ) -> None:
        payload = build_state_payload(
            device_id=self.config.device.id,
            now=local_now,
            emotion=resolved,
            scene=self.scene.name,
            character=self.character_id,
            display_mode=self.mode_override or "auto",
            manual_override=self.manual_request.emotion if self.manual_request else None,
            sleep_mode=self.sleep_mode,
            health=health,
            notification=notification,
            home=self.home,
            connected=connected,
            home_fresh=home_fresh,
            active_rules=[rule.id for rule in active_rules],
            effective_display_mode=self.display_mode,
        )
        fingerprint = _state_fingerprint(payload)
        due = (
            fingerprint != self._last_state_fingerprint
            or self._state_dirty
            or monotonic - self._last_state_publish_monotonic >= self._state_publish_interval
        )
        if due:
            self._last_state_payload = payload
            self._last_state_fingerprint = fingerprint
            self._state_dirty = False
            self._last_state_publish_monotonic = monotonic
            if connected and self.config.mqtt.enabled:
                self.transport.publish(
                    self.topics.state,
                    payload,
                    retain=self.config.mqtt.retain_state,
                    qos=self.config.mqtt.qos,
                )

    def _publish_telemetry_if_due(self, monotonic: float) -> None:
        if (
            not self._telemetry_dirty
            and monotonic - self._last_telemetry_publish < self._telemetry_interval
        ):
            return
        payload = build_telemetry_payload(self.telemetry)
        if payload == self._last_telemetry_payload and not self._telemetry_dirty:
            return
        self._last_telemetry_payload = payload
        self._telemetry_dirty = False
        self._last_telemetry_publish = monotonic
        if self._effective_connected() and self.config.mqtt.enabled:
            self.transport.publish(
                self.topics.telemetry,
                payload,
                retain=False,
                qos=self.config.mqtt.qos,
            )

    def _publish_discovery_if_due(self, monotonic: float, connected: bool) -> None:
        if not self.config.mqtt.enabled or not self.config.mqtt.discovery_enabled or not connected:
            return
        due = self._discovery_needed or (
            self.config.mqtt.rediscovery_interval > 0
            and monotonic - self._last_discovery_monotonic >= self.config.mqtt.rediscovery_interval
        )
        if not due:
            return
        payloads = build_discovery_payloads(self.config, self.topics, self.registry.ids())
        for topic, payload in payloads:
            self.transport.publish(
                topic,
                payload,
                retain=self.config.mqtt.retain_discovery,
                qos=self.config.mqtt.qos,
            )
        self._last_discovery_payloads = payloads
        self._last_discovery_monotonic = monotonic
        self._discovery_needed = False
        LOG.info("published %d Home Assistant discovery entities", len(payloads))

    def _publish_rule_event(self, event: RuleEvent, now: datetime) -> None:
        self._publish_event(
            event.kind,
            {
                "rule_id": event.rule_id,
                "emotion": event.emotion,
                "reason": event.reason,
            },
        )
        _ = now

    def _publish_event(self, event: str, details: Optional[dict[str, Any]] = None) -> None:
        now = self.clock.now()
        self.events.append({"event": event, "timestamp": isoformat(now), **(details or {})})
        if not self.config.mqtt.enabled:
            return
        if not self._effective_connected():
            return
        payload = build_event_payload(event, now=now, details=details)
        self.transport.publish(
            self.topics.events,
            payload,
            retain=False,
            qos=self.config.mqtt.qos,
        )

    # ------------------------------------------------------------------
    # Small display text helpers (used for change detection)
    # ------------------------------------------------------------------

    def _temperature_text(self) -> Optional[str]:
        value = self.home.numeric("temperature")
        return f"{value:.0f}°" if value is not None else None

    def _humidity_text(self) -> Optional[str]:
        value = self.home.numeric("humidity")
        return f"{value:.0f}%" if value is not None else None

    def _co2_text(self) -> Optional[str]:
        value = self.home.numeric("co2")
        return f"{value:.0f}" if value is not None else None

    def _weather_text(self) -> Optional[str]:
        value = self.home.numeric("weather_temperature")
        if value is not None:
            return f"{value:.0f}°"
        return self.home.reading("weather").text

    def _activity_text(self) -> str:
        for key in ("vacuum", "washing_machine", "dishwasher"):
            value = self.home.activities.get(key) or self.home.tasks.get(key)
            if value:
                return str(value).upper()
        return self.scene.name.upper()


def _state_fingerprint(payload: str) -> str:
    """Fingerprint a state payload without volatile freshness timestamps."""
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return payload
    data.pop("timestamp", None)
    home = data.get("home")
    if isinstance(home, dict):
        home.pop("age_s", None)
    return json.dumps(data, sort_keys=True)
