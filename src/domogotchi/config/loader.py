"""YAML configuration loading and strict, actionable validation."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from domogotchi.characters.ids import (
    BUILTIN_CHARACTER_IDS,
    discover_character_ids,
)
from domogotchi.config.model import (
    BatteryConfig,
    ButtonConfig,
    CharactersConfig,
    Config,
    ConfigError,
    DeviceConfig,
    DisplayConfig,
    EmotionsConfig,
    HealthConfig,
    HomeConfig,
    Ina219Config,
    LoggingConfig,
    MqttConfig,
    NightConfig,
    NotificationConfig,
    QuietHoursConfig,
    SimulatorConfig,
    SysfsBatteryConfig,
    TlsConfig,
)
from domogotchi.domain.emotion import coerce_emotion
from domogotchi.domain.scene import Scene
from domogotchi.hardware.models import (
    VALID_ORIENTATIONS,
    default_spi_speed_hz,
    resolve_display_model,
)
from domogotchi.health.categories import (
    DEFAULT_HEALTH_THRESHOLDS,
    DEFAULT_HEALTH_WEIGHTS,
    HEALTH_CATEGORIES,
)
from domogotchi.i18n import available_languages
from domogotchi.rules.model import (
    VALID_DISPLAY_MODES,
    RuleConfigError,
    parse_rules,
)
from domogotchi.utils import parse_time_of_day

LOG = logging.getLogger(__name__)

TOP_LEVEL_KEYS = {
    "version",
    "device",
    "display",
    "mqtt",
    "home",
    "emotions",
    "health",
    "notifications",
    "buttons",
    "battery",
    "simulator",
    "logging",
    "characters",
    "scenes",
}
TOPIC_RE = re.compile(r"^[^#+\s]+$")
DEVICE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
BASIC_BUTTON_ACTIONS = {
    "refresh",
    "acknowledge",
    "sleep_toggle",
    "next_character",
    "next_mode",
    "toggle_night",
}
BATTERY_PROVIDERS = ("none", "sysfs", "ina219", "mock")


def resolve_config_path(
    explicit: Optional[str | Path] = None, env: Optional[Mapping[str, str]] = None
) -> Optional[Path]:
    env = env if env is not None else os.environ
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    elif env.get("DOMOGOTCHI_CONFIG"):
        candidates.append(Path(env["DOMOGOTCHI_CONFIG"]))
    else:
        candidates.extend([Path("/etc/domogotchi/config.yaml"), Path("config.yaml")])
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    if explicit:
        raise ConfigError("config", f"configuration file not found: {explicit}")
    return None


def load_config(
    config_path: Optional[str | Path] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    base_dir: Optional[Path] = None,
) -> Config:
    """Load YAML configuration, apply environment overrides, and validate it.

    A missing file returns documented defaults.  This makes simulator and CLI
    rendering usable without a configuration file while ``domogotchi run``
    still reports a clear error when a path was explicitly requested.
    """
    environment = dict(os.environ if env is None else env)
    path = resolve_config_path(config_path, environment)
    directory = (base_dir or (path.parent if path else Path.cwd())).resolve()
    data: dict[str, Any] = {}
    if path is not None:
        data = _load_yaml(path)

    config = load_config_from_dict(data, base_dir=directory, source_path=path)
    config = _apply_environment(config, environment, directory)
    config = _resolve_secrets(config, directory)
    _validate_cross_fields(config)
    return config


def load_config_from_dict(
    data: Mapping[str, Any],
    *,
    base_dir: Optional[Path] = None,
    source_path: Optional[Path] = None,
) -> Config:
    directory = Path(base_dir or Path.cwd()).resolve()
    if not isinstance(data, Mapping):
        raise ConfigError("config", "top-level YAML document must be a mapping")
    normalized = dict(data)
    unknown = set(normalized) - TOP_LEVEL_KEYS
    if unknown:
        raise ConfigError(
            "config",
            f"unknown top-level option(s): {', '.join(sorted(unknown))}. "
            f"Valid sections are: {', '.join(sorted(TOP_LEVEL_KEYS - {'version'}))}",
        )
    version = normalized.get("version", 1)
    if version != 1:
        raise ConfigError("version", f"unsupported configuration version {version!r}; expected 1")

    device = _parse_device(_section(normalized, "device", _DEVICE_KEYS, "device"), directory)
    display = _parse_display(_section(normalized, "display", _DISPLAY_KEYS, "display"))
    mqtt = _parse_mqtt(_section(normalized, "mqtt", _MQTT_KEYS, "mqtt"), directory)
    home = _parse_home(_section(normalized, "home", _HOME_KEYS, "home"))
    emotions = _parse_emotions(_section(normalized, "emotions", _EMOTIONS_KEYS, "emotions"))
    health = _parse_health(_section(normalized, "health", _HEALTH_KEYS, "health"))
    notifications = _parse_notifications(
        _section(normalized, "notifications", _NOTIFICATIONS_KEYS, "notifications")
    )
    buttons = _parse_buttons(normalized.get("buttons"))
    battery = _parse_battery(_section(normalized, "battery", _BATTERY_KEYS, "battery"))
    simulator = _parse_simulator(_section(normalized, "simulator", _SIMULATOR_KEYS, "simulator"))
    logging_config = _parse_logging(
        _section(normalized, "logging", _LOGGING_KEYS, "logging"), directory
    )
    characters = _parse_characters(
        _section(normalized, "characters", _CHARACTERS_KEYS, "characters"), directory
    )
    scenes = _parse_scenes(_raw_mapping(normalized, "scenes", "scenes"))

    available_ids = set(BUILTIN_CHARACTER_IDS) | discover_character_ids(
        [Path(item) for item in characters.custom_dirs]
    )
    if device.character not in available_ids:
        raise ConfigError(
            "device.character",
            f"unknown character pack {device.character!r}; available: "
            f"{', '.join(sorted(available_ids))}",
        )
    for button in buttons:
        if button.action.startswith("character:"):
            character_id = button.action.split(":", 1)[1]
            if character_id not in available_ids:
                raise ConfigError(
                    f"buttons[{button.pin}].action",
                    f"unknown character pack {character_id!r}; available: "
                    f"{', '.join(sorted(available_ids))}",
                )
    if device.language not in available_languages():
        raise ConfigError(
            "device.language",
            f"unknown language {device.language!r}; available: "
            f"{', '.join(sorted(available_languages()))}",
        )
    if device.default_mode not in VALID_DISPLAY_MODES:
        raise ConfigError(
            "device.default_mode",
            f"unsupported mode {device.default_mode!r}; choose from {', '.join(VALID_DISPLAY_MODES)}",
        )
    for rule in home.rules:
        if (
            rule.notify
            and rule.notify.expires_after is not None
            and rule.notify.expires_after > notifications.max_lifetime
        ):
            raise ConfigError(
                f"home.rules[{rule.id}].notify.expires_after",
                f"must not exceed notifications.max_lifetime ({notifications.max_lifetime:g}s)",
            )
        if rule.duration is not None and rule.duration > notifications.max_lifetime:
            raise ConfigError(
                f"home.rules[{rule.id}].duration",
                f"must not exceed notifications.max_lifetime ({notifications.max_lifetime:g}s)",
            )

    return Config(
        device=device,
        display=display,
        mqtt=mqtt,
        home=home,
        emotions=emotions,
        health=health,
        notifications=notifications,
        buttons=buttons,
        battery=battery,
        simulator=simulator,
        logging=logging_config,
        characters=characters,
        scenes=scenes,
        source_path=source_path,
        base_dir=directory,
    )


# ---------------------------------------------------------------------------
# Section parsers
# ---------------------------------------------------------------------------

_DEVICE_KEYS = {
    "id",
    "name",
    "language",
    "timezone",
    "character",
    "default_mode",
    "persist_runtime",
    "state_file",
}
_DISPLAY_KEYS = {
    "model",
    "orientation",
    "width",
    "height",
    "spi_bus",
    "spi_device",
    "spi_max_speed_hz",
    "min_refresh_interval",
    "critical_min_refresh_interval",
    "full_refresh_interval",
    "partial_refresh_limit",
    "sleep_after",
    "sleep_at_night",
    "show_clock",
    "show_weather",
}
_MQTT_KEYS = {
    "enabled",
    "host",
    "port",
    "username",
    "password",
    "password_file",
    "client_id",
    "prefix",
    "discovery_prefix",
    "discovery_enabled",
    "home_state_topic",
    "ha_status_topic",
    "qos",
    "retain_state",
    "retain_discovery",
    "keepalive",
    "protocol",
    "reconnect_min",
    "reconnect_max",
    "connect_timeout",
    "command_max_age",
    "stale_after",
    "rediscovery_interval",
    "tls",
}
_TLS_KEYS = {"enabled", "ca_cert", "certfile", "keyfile", "insecure"}
_HOME_KEYS = {
    "mode",
    "rules",
    "default_emotion",
    "bored_after",
    "message_rotate_interval",
    "night",
    "quiet_hours",
}
_NIGHT_KEYS = {"enabled", "start", "end", "mode", "emotion"}
_QUIET_KEYS = {
    "enabled",
    "start",
    "end",
    "suppress_noncritical_notifications",
    "force_night_mode",
}
_EMOTIONS_KEYS = {"messages", "random_messages", "seed"}
_HEALTH_KEYS = {"enabled", "weights", "disabled", "min_categories", "thresholds"}
_NOTIFICATIONS_KEYS = {
    "default_duration",
    "warning_duration",
    "critical_duration",
    "max_stored",
    "max_lifetime",
    "suppress_noncritical_during_quiet_hours",
    "notify_entity",
}
_BUTTON_KEYS = {"pin", "action", "edge", "bounce_ms", "long_press_ms"}
_BATTERY_KEYS = {"provider", "poll_interval", "sysfs", "ina219"}
_SYSFS_KEYS = {"capacity_file", "status_file", "voltage_file"}
_INA219_KEYS = {"bus", "address", "shunt_ohms", "max_voltage", "min_voltage"}
_SIMULATOR_KEYS = {
    "host",
    "port",
    "open_browser",
    "save_frames",
    "frames_dir",
    "inject_home_state",
}
_LOGGING_KEYS = {"level", "format", "file", "max_bytes", "backup_count"}
_CHARACTERS_KEYS = {"custom_dirs", "allow_png"}
_SCENES_KEYS: set[str] = set()  # scene names are user-defined


def _parse_device(data: Mapping[str, Any], base_dir: Path) -> DeviceConfig:
    device_id = _text(data.get("id"), "device.id", default="home")
    if not DEVICE_ID_RE.match(device_id):
        suggestion = re.sub(r"[^a-z0-9]+", "-", device_id.lower()).strip("-") or "home"
        raise ConfigError(
            "device.id",
            f"invalid id {device_id!r}; use lowercase letters, digits, '-' or '_' "
            f"(for example {suggestion!r})",
        )
    name = _text(data.get("name"), "device.name", default="Domogotchi")
    if len(name) > 64:
        raise ConfigError("device.name", "must be at most 64 characters")
    language = _text(data.get("language"), "device.language", default="en").lower()
    timezone = _optional_text(data.get("timezone"), "device.timezone")
    if timezone is not None:
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(
                "device.timezone",
                f"unknown IANA time zone {timezone!r} (for example Europe/Paris)",
            ) from exc
    character = _text(data.get("character"), "device.character", default="cat").lower()
    default_mode = _text(data.get("default_mode"), "device.default_mode", default="pet").lower()
    persist_runtime = _boolean(data.get("persist_runtime"), "device.persist_runtime", True)
    state_file = _optional_text(data.get("state_file"), "device.state_file")
    if state_file is None:
        state_file = "/var/lib/domogotchi/runtime.json" if os.name != "nt" else "runtime.json"
    return DeviceConfig(
        id=device_id,
        name=name,
        language=language,
        timezone=timezone,
        character=character,
        default_mode=default_mode,
        persist_runtime=persist_runtime,
        state_file=state_file,
    )


def _parse_display(data: Mapping[str, Any]) -> DisplayConfig:
    model_text = _text(data.get("model"), "display.model", default="waveshare_2in13_v4")
    try:
        info = resolve_display_model(model_text)
    except ValueError as exc:
        raise ConfigError("display.model", str(exc)) from exc
    orientation = _integer(data.get("orientation"), "display.orientation", 0)
    if orientation not in VALID_ORIENTATIONS:
        raise ConfigError(
            "display.orientation",
            f"must be one of {', '.join(str(item) for item in VALID_ORIENTATIONS)}",
        )
    width = _optional_integer(data.get("width"), "display.width")
    height = _optional_integer(data.get("height"), "display.height")
    if info.driver != "simulated" and (width is not None or height is not None):
        raise ConfigError(
            "display.width",
            "custom width/height are only supported with the 'simulator' display model; "
            "Waveshare panels have fixed resolution",
        )
    if (width is not None and not 32 <= width <= 1024) or (
        height is not None and not 32 <= height <= 1024
    ):
        raise ConfigError("display.width", "simulator dimensions must be between 32 and 1024")
    full_refresh = _number(
        data.get("full_refresh_interval"),
        "display.full_refresh_interval",
        info.recommended_full_refresh,
    )
    if full_refresh <= 0:
        raise ConfigError("display.full_refresh_interval", "must be greater than zero")
    partial_limit = _integer(
        data.get("partial_refresh_limit"),
        "display.partial_refresh_limit",
        info.recommended_partial_limit,
    )
    if partial_limit < 1:
        raise ConfigError("display.partial_refresh_limit", "must be at least 1")
    spi_max_speed_hz = _optional_integer(data.get("spi_max_speed_hz"), "display.spi_max_speed_hz")
    if spi_max_speed_hz is None:
        spi_max_speed_hz = default_spi_speed_hz(info.key)
    elif not 100_000 <= spi_max_speed_hz <= 20_000_000:
        raise ConfigError(
            "display.spi_max_speed_hz",
            "must be between 100000 and 20000000 (Hz); the V2 panel is reliable at 2000000",
        )
    return DisplayConfig(
        model=info.key,
        orientation=orientation,
        width=width,
        height=height,
        spi_bus=_integer(data.get("spi_bus"), "display.spi_bus", 0),
        spi_device=_integer(data.get("spi_device"), "display.spi_device", 0),
        spi_max_speed_hz=spi_max_speed_hz,
        min_refresh_interval=_non_negative(
            data.get("min_refresh_interval"), "display.min_refresh_interval", 15.0
        ),
        critical_min_refresh_interval=_non_negative(
            data.get("critical_min_refresh_interval"),
            "display.critical_min_refresh_interval",
            2.0,
        ),
        full_refresh_interval=full_refresh,
        partial_refresh_limit=partial_limit,
        sleep_after=_non_negative(data.get("sleep_after"), "display.sleep_after", 0.0),
        sleep_at_night=_boolean(data.get("sleep_at_night"), "display.sleep_at_night", False),
        show_clock=_boolean(data.get("show_clock"), "display.show_clock", True),
        show_weather=_boolean(data.get("show_weather"), "display.show_weather", False),
    )


def _parse_mqtt(data: Mapping[str, Any], base_dir: Path) -> MqttConfig:
    enabled = _boolean(data.get("enabled"), "mqtt.enabled", True)
    host = _text(data.get("host"), "mqtt.host", default="localhost")
    port = _integer(data.get("port"), "mqtt.port", 1883)
    if not 1 <= port <= 65535:
        raise ConfigError("mqtt.port", "must be between 1 and 65535")
    username = _optional_text(data.get("username"), "mqtt.username")
    password = _optional_text(data.get("password"), "mqtt.password")
    password_file = _optional_text(data.get("password_file"), "mqtt.password_file")
    if password and password_file:
        raise ConfigError(
            "mqtt.password_file",
            "set either 'password' or 'password_file', not both "
            "(environment variables override both)",
        )
    client_id = _optional_text(data.get("client_id"), "mqtt.client_id")
    prefix = _topic_prefix(data.get("prefix"), "mqtt.prefix", "domogotchi")
    discovery_prefix = _topic_prefix(
        data.get("discovery_prefix"), "mqtt.discovery_prefix", "homeassistant"
    )
    home_state_topic = _optional_topic(data.get("home_state_topic"), "mqtt.home_state_topic", None)
    ha_status_topic = _optional_topic(
        data.get("ha_status_topic"),
        "mqtt.ha_status_topic",
        "homeassistant/status",
        allow_empty=True,
    )
    protocol_text = _text(data.get("protocol"), "mqtt.protocol", default="3.1.1").lower()
    protocol_map = {
        "3": "3.1.1",
        "3.1": "3.1.1",
        "3.1.1": "3.1.1",
        "v311": "3.1.1",
        "mqttv311": "3.1.1",
        "5": "5",
        "v5": "5",
        "mqttv5": "5",
    }
    if protocol_text not in protocol_map:
        raise ConfigError(
            "mqtt.protocol", f"unsupported protocol {protocol_text!r}; use '3.1.1' or '5'"
        )
    qos = _integer(data.get("qos"), "mqtt.qos", 1)
    if qos not in (0, 1, 2):
        raise ConfigError("mqtt.qos", "must be 0, 1 or 2")
    keepalive = _integer(data.get("keepalive"), "mqtt.keepalive", 60)
    if not 5 <= keepalive <= 3600:
        raise ConfigError("mqtt.keepalive", "must be between 5 and 3600 seconds")
    reconnect_min = _non_negative(data.get("reconnect_min"), "mqtt.reconnect_min", 1.0)
    reconnect_max = _non_negative(data.get("reconnect_max"), "mqtt.reconnect_max", 120.0)
    if reconnect_max < reconnect_min:
        raise ConfigError("mqtt.reconnect_max", "must be greater than or equal to reconnect_min")
    tls = _parse_tls(_subscript(data, "tls", _TLS_KEYS, "mqtt.tls"), base_dir)
    if password_file:
        password_file_path = _resolve_path(password_file, base_dir, "mqtt.password_file")
        _check_secret_permissions(password_file_path)
        try:
            loaded_password = password_file_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ConfigError(
                "mqtt.password_file", f"cannot read secret file: {exc.strerror or exc}"
            ) from exc
        if not loaded_password:
            raise ConfigError("mqtt.password_file", "secret file is empty")
        password = loaded_password
    return MqttConfig(
        enabled=enabled,
        host=host,
        port=port,
        username=username,
        password=password,
        password_file=password_file,
        client_id=client_id,
        prefix=prefix,
        discovery_prefix=discovery_prefix,
        discovery_enabled=_boolean(data.get("discovery_enabled"), "mqtt.discovery_enabled", True),
        home_state_topic=home_state_topic,
        ha_status_topic=ha_status_topic,
        qos=qos,
        retain_state=_boolean(data.get("retain_state"), "mqtt.retain_state", True),
        retain_discovery=_boolean(data.get("retain_discovery"), "mqtt.retain_discovery", True),
        keepalive=keepalive,
        protocol=protocol_map[protocol_text],
        reconnect_min=reconnect_min,
        reconnect_max=reconnect_max,
        connect_timeout=_positive(data.get("connect_timeout"), "mqtt.connect_timeout", 10.0),
        command_max_age=_non_negative(data.get("command_max_age"), "mqtt.command_max_age", 300.0),
        stale_after=_non_negative(data.get("stale_after"), "mqtt.stale_after", 180.0),
        rediscovery_interval=_non_negative(
            data.get("rediscovery_interval"), "mqtt.rediscovery_interval", 3600.0
        ),
        tls=tls,
    )


def _parse_tls(data: Mapping[str, Any], base_dir: Path) -> TlsConfig:
    enabled = _boolean(data.get("enabled"), "mqtt.tls.enabled", False)
    ca_cert = _optional_text(data.get("ca_cert"), "mqtt.tls.ca_cert")
    certfile = _optional_text(data.get("certfile"), "mqtt.tls.certfile")
    keyfile = _optional_text(data.get("keyfile"), "mqtt.tls.keyfile")
    if bool(certfile) != bool(keyfile):
        raise ConfigError("mqtt.tls.certfile", "certfile and keyfile must be set together")
    ca_path = _resolve_path(ca_cert, base_dir, "mqtt.tls.ca_cert") if ca_cert else None
    cert_path = _resolve_path(certfile, base_dir, "mqtt.tls.certfile") if certfile else None
    key_path = _resolve_path(keyfile, base_dir, "mqtt.tls.keyfile") if keyfile else None
    if enabled:
        for label, path in (("ca_cert", ca_path), ("certfile", cert_path), ("keyfile", key_path)):
            if path is not None and not path.is_file():
                raise ConfigError(f"mqtt.tls.{label}", f"file not found: {path}")
    return TlsConfig(
        enabled=enabled,
        ca_cert=str(ca_path) if ca_path else None,
        certfile=str(cert_path) if cert_path else None,
        keyfile=str(key_path) if key_path else None,
        insecure=_boolean(data.get("insecure"), "mqtt.tls.insecure", False),
    )


def _parse_home(data: Mapping[str, Any]) -> HomeConfig:
    default_emotion_value = data.get("default_emotion", "happy")
    default_emotion = coerce_emotion(default_emotion_value)
    if default_emotion is None:
        raise ConfigError("home.default_emotion", f"unknown emotion {default_emotion_value!r}")
    try:
        rules = parse_rules(data.get("rules", ()), "home.rules")
    except RuleConfigError as exc:
        raise ConfigError("home.rules", str(exc)) from exc
    mode = _text(data.get("mode"), "home.mode", default="direct").lower()
    if mode not in ("direct", "automatic"):
        raise ConfigError("home.mode", "must be 'direct' or 'automatic'")
    night = _parse_night(_subscript(data, "night", _NIGHT_KEYS, "home.night"))
    quiet = _parse_quiet_hours(_subscript(data, "quiet_hours", _QUIET_KEYS, "home.quiet_hours"))
    return HomeConfig(
        mode=mode,
        rules=rules,
        default_emotion=default_emotion,
        bored_after=_non_negative(data.get("bored_after"), "home.bored_after", 1800.0),
        message_rotate_interval=_non_negative(
            data.get("message_rotate_interval"), "home.message_rotate_interval", 300.0
        ),
        night=night,
        quiet_hours=quiet,
    )


def _parse_night(data: Mapping[str, Any]) -> NightConfig:
    enabled = _boolean(data.get("enabled"), "home.night.enabled", True)
    start = _time_text(data.get("start"), "home.night.start", "22:00")
    end = _time_text(data.get("end"), "home.night.end", "07:00")
    if start == end:
        raise ConfigError("home.night.end", "night start and end must differ")
    mode = _text(data.get("mode"), "home.night.mode", default="night").lower()
    if mode not in ("night", "auto", "pet", "dashboard"):
        raise ConfigError("home.night.mode", "must be one of night, auto, pet, dashboard")
    emotion_value = data.get("emotion", "sleepy")
    emotion = coerce_emotion(emotion_value)
    if emotion is None:
        raise ConfigError("home.night.emotion", f"unknown emotion {emotion_value!r}")
    return NightConfig(enabled=enabled, start=start, end=end, mode=mode, emotion=emotion)


def _parse_quiet_hours(data: Mapping[str, Any]) -> QuietHoursConfig:
    enabled = _boolean(data.get("enabled"), "home.quiet_hours.enabled", False)
    start = _time_text(data.get("start"), "home.quiet_hours.start", "22:00")
    end = _time_text(data.get("end"), "home.quiet_hours.end", "07:00")
    if start == end:
        raise ConfigError("home.quiet_hours.end", "quiet hours start and end must differ")
    return QuietHoursConfig(
        enabled=enabled,
        start=start,
        end=end,
        suppress_noncritical_notifications=_boolean(
            data.get("suppress_noncritical_notifications"),
            "home.quiet_hours.suppress_noncritical_notifications",
            True,
        ),
        force_night_mode=_boolean(
            data.get("force_night_mode"), "home.quiet_hours.force_night_mode", False
        ),
    )


def _parse_emotions(data: Mapping[str, Any]) -> EmotionsConfig:
    raw_messages = data.get("messages", {})
    if raw_messages is None:
        raw_messages = {}
    if not isinstance(raw_messages, Mapping):
        raise ConfigError("emotions.messages", "must be an object of emotion -> list of messages")
    messages: dict[str, tuple[str, ...]] = {}
    for emotion_key, values in raw_messages.items():
        emotion = coerce_emotion(emotion_key)
        if emotion is None:
            raise ConfigError(
                f"emotions.messages.{emotion_key}", f"unknown emotion {emotion_key!r}"
            )
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, (list, tuple)) or not values:
            raise ConfigError(
                f"emotions.messages.{emotion_key}", "must be a non-empty list of strings"
            )
        cleaned = tuple(str(value).strip() for value in values if str(value).strip())
        if not cleaned:
            raise ConfigError(f"emotions.messages.{emotion_key}", "contains no non-empty messages")
        messages[emotion.value] = cleaned
    seed = _optional_integer(data.get("seed"), "emotions.seed")
    return EmotionsConfig(
        messages=messages,
        random_messages=_boolean(data.get("random_messages"), "emotions.random_messages", True),
        seed=seed,
    )


def _parse_health(data: Mapping[str, Any]) -> HealthConfig:
    enabled = _boolean(data.get("enabled"), "health.enabled", True)
    raw_weights = data.get("weights", {})
    if raw_weights is None:
        raw_weights = {}
    if not isinstance(raw_weights, Mapping):
        raise ConfigError("health.weights", "must be an object of category -> number")
    weights = dict(DEFAULT_HEALTH_WEIGHTS)
    for key, value in raw_weights.items():
        normalized = str(key).strip().lower()
        if normalized not in HEALTH_CATEGORIES:
            raise ConfigError(
                f"health.weights.{key}",
                f"unknown category; use one of {', '.join(HEALTH_CATEGORIES)}",
            )
        weights[normalized] = _non_negative(value, f"health.weights.{key}", 0.0)
    raw_disabled = data.get("disabled", ())
    if raw_disabled is None:
        raw_disabled = ()
    if not isinstance(raw_disabled, (list, tuple)):
        raise ConfigError("health.disabled", "must be a list of categories")
    disabled = []
    for value in raw_disabled:
        normalized = str(value).strip().lower()
        if normalized not in HEALTH_CATEGORIES:
            raise ConfigError(
                "health.disabled",
                f"unknown category {value!r}; use one of {', '.join(HEALTH_CATEGORIES)}",
            )
        disabled.append(normalized)
    min_categories = _integer(data.get("min_categories"), "health.min_categories", 2)
    if not 0 <= min_categories <= len(HEALTH_CATEGORIES):
        raise ConfigError(
            "health.min_categories", f"must be between 0 and {len(HEALTH_CATEGORIES)}"
        )
    thresholds = {key: dict(value) for key, value in DEFAULT_HEALTH_THRESHOLDS.items()}
    raw_thresholds = data.get("thresholds", {})
    if raw_thresholds is None:
        raw_thresholds = {}
    if not isinstance(raw_thresholds, Mapping):
        raise ConfigError("health.thresholds", "must be an object of category -> thresholds")
    for key, values in raw_thresholds.items():
        normalized = str(key).strip().lower()
        if normalized not in HEALTH_CATEGORIES:
            raise ConfigError(
                f"health.thresholds.{key}",
                f"unknown category; use one of {', '.join(HEALTH_CATEGORIES)}",
            )
        if not isinstance(values, Mapping):
            raise ConfigError(f"health.thresholds.{key}", "must be an object")
        for threshold_key, value in values.items():
            if threshold_key not in thresholds[normalized]:
                allowed = ", ".join(sorted(thresholds[normalized])) or "none"
                raise ConfigError(
                    f"health.thresholds.{key}.{threshold_key}",
                    f"unknown threshold; allowed: {allowed}",
                )
            thresholds[normalized][threshold_key] = _number(
                value, f"health.thresholds.{key}.{threshold_key}", 0.0
            )
    return HealthConfig(
        enabled=enabled,
        weights=weights,
        disabled=tuple(sorted(set(disabled))),
        min_categories=min_categories,
        thresholds=thresholds,
    )


def _parse_notifications(data: Mapping[str, Any]) -> NotificationConfig:
    max_lifetime = _non_negative(data.get("max_lifetime"), "notifications.max_lifetime", 86400.0)
    if max_lifetime < 1:
        raise ConfigError("notifications.max_lifetime", "must be at least 1 second")
    values = {
        "default_duration": _non_negative(
            data.get("default_duration"), "notifications.default_duration", 300.0
        ),
        "warning_duration": _non_negative(
            data.get("warning_duration"), "notifications.warning_duration", 600.0
        ),
        "critical_duration": _non_negative(
            data.get("critical_duration"), "notifications.critical_duration", 1800.0
        ),
    }
    for key, value in values.items():
        if value > max_lifetime:
            raise ConfigError(
                f"notifications.{key}",
                f"must not exceed notifications.max_lifetime ({max_lifetime:g}s)",
            )
    max_stored = _integer(data.get("max_stored"), "notifications.max_stored", 10)
    if max_stored < 1 or max_stored > 100:
        raise ConfigError("notifications.max_stored", "must be between 1 and 100")
    return NotificationConfig(
        default_duration=values["default_duration"],
        warning_duration=values["warning_duration"],
        critical_duration=values["critical_duration"],
        max_stored=max_stored,
        max_lifetime=max_lifetime,
        suppress_noncritical_during_quiet_hours=_boolean(
            data.get("suppress_noncritical_during_quiet_hours"),
            "notifications.suppress_noncritical_during_quiet_hours",
            True,
        ),
        notify_entity=_boolean(data.get("notify_entity"), "notifications.notify_entity", True),
    )


def _parse_buttons(data: Any) -> tuple[ButtonConfig, ...]:
    if data is None:
        return ()
    if not isinstance(data, list):
        raise ConfigError("buttons", "must be a list of button objects")
    buttons: list[ButtonConfig] = []
    pins = set()
    for index, item in enumerate(data):
        path = f"buttons[{index}]"
        if not isinstance(item, Mapping):
            raise ConfigError(path, "must be an object")
        unknown = set(item) - _BUTTON_KEYS
        if unknown:
            raise ConfigError(path, f"unknown option(s): {', '.join(sorted(unknown))}")
        pin = _integer(item.get("pin"), f"{path}.pin", None)
        if pin is None or not 0 <= pin <= 27:
            raise ConfigError(f"{path}.pin", "must be a GPIO BCM pin between 0 and 27")
        if pin in pins:
            raise ConfigError(f"{path}.pin", f"pin {pin} is already configured")
        pins.add(pin)
        action = _text(item.get("action"), f"{path}.action", default="refresh")
        if action not in BASIC_BUTTON_ACTIONS and not any(
            action.startswith(prefix) for prefix in ("emotion:", "character:", "mode:")
        ):
            raise ConfigError(
                f"{path}.action",
                "unsupported action; use refresh, acknowledge, sleep_toggle, "
                "next_character, next_mode, toggle_night, emotion:<name>, "
                "character:<id> or mode:<name>",
            )
        if action.startswith("emotion:"):
            emotion = coerce_emotion(action.split(":", 1)[1])
            if emotion is None:
                raise ConfigError(f"{path}.action", "unknown emotion in action")
        if action.startswith("mode:"):
            mode = action.split(":", 1)[1]
            if mode not in VALID_DISPLAY_MODES:
                raise ConfigError(f"{path}.action", "unknown display mode in action")
        edge = _text(item.get("edge"), f"{path}.edge", default="falling").lower()
        if edge not in ("rising", "falling", "both"):
            raise ConfigError(f"{path}.edge", "must be rising, falling or both")
        bounce_ms = _integer(item.get("bounce_ms"), f"{path}.bounce_ms", 250)
        long_press_ms = _integer(item.get("long_press_ms"), f"{path}.long_press_ms", 0)
        if bounce_ms < 0 or long_press_ms < 0:
            raise ConfigError(f"{path}.bounce_ms", "button timings must not be negative")
        buttons.append(
            ButtonConfig(
                pin=pin,
                action=action,
                edge=edge,
                bounce_ms=bounce_ms,
                long_press_ms=long_press_ms,
            )
        )
    return tuple(buttons)


def _parse_battery(data: Mapping[str, Any]) -> BatteryConfig:
    provider = _text(data.get("provider"), "battery.provider", default="none").lower()
    if provider not in BATTERY_PROVIDERS:
        raise ConfigError(
            "battery.provider", f"unsupported provider; use one of {', '.join(BATTERY_PROVIDERS)}"
        )
    sysfs_data = _subscript(data, "sysfs", _SYSFS_KEYS, "battery.sysfs")
    ina_data = _subscript(data, "ina219", _INA219_KEYS, "battery.ina219")
    sysfs = SysfsBatteryConfig(
        capacity_file=_optional_text(
            sysfs_data.get("capacity_file"), "battery.sysfs.capacity_file"
        ),
        status_file=_optional_text(sysfs_data.get("status_file"), "battery.sysfs.status_file"),
        voltage_file=_optional_text(sysfs_data.get("voltage_file"), "battery.sysfs.voltage_file"),
    )
    if provider == "sysfs" and not (sysfs.capacity_file or sysfs.voltage_file):
        raise ConfigError(
            "battery.sysfs",
            "provider 'sysfs' requires capacity_file and/or voltage_file",
        )
    address = _integer(ina_data.get("address"), "battery.ina219.address", 0x43)
    if not 0x03 <= address <= 0x77:
        raise ConfigError("battery.ina219.address", "must be a 7-bit I2C address (0x03-0x77)")
    max_voltage = _number(ina_data.get("max_voltage"), "battery.ina219.max_voltage", 4.2)
    min_voltage = _number(ina_data.get("min_voltage"), "battery.ina219.min_voltage", 3.0)
    if max_voltage <= min_voltage:
        raise ConfigError("battery.ina219.max_voltage", "must be greater than min_voltage")
    return BatteryConfig(
        provider=provider,
        poll_interval=_non_negative(data.get("poll_interval"), "battery.poll_interval", 60.0),
        sysfs=sysfs,
        ina219=Ina219Config(
            bus=_integer(ina_data.get("bus"), "battery.ina219.bus", 1),
            address=address,
            shunt_ohms=_number(ina_data.get("shunt_ohms"), "battery.ina219.shunt_ohms", 0.1),
            max_voltage=max_voltage,
            min_voltage=min_voltage,
        ),
    )


def _parse_simulator(data: Mapping[str, Any]) -> SimulatorConfig:
    port = _integer(data.get("port"), "simulator.port", 8080)
    if not 1 <= port <= 65535:
        raise ConfigError("simulator.port", "must be between 1 and 65535")
    return SimulatorConfig(
        host=_text(data.get("host"), "simulator.host", default="127.0.0.1"),
        port=port,
        open_browser=_boolean(data.get("open_browser"), "simulator.open_browser", False),
        save_frames=_boolean(data.get("save_frames"), "simulator.save_frames", False),
        frames_dir=_text(
            data.get("frames_dir"), "simulator.frames_dir", default="simulator-frames"
        ),
        inject_home_state=_boolean(
            data.get("inject_home_state"), "simulator.inject_home_state", True
        ),
    )


def _parse_logging(data: Mapping[str, Any], base_dir: Path) -> LoggingConfig:
    level = _text(data.get("level"), "logging.level", default="INFO").upper()
    if level not in LOG_LEVELS:
        raise ConfigError("logging.level", f"must be one of {', '.join(LOG_LEVELS)}")
    output_format = _text(data.get("format"), "logging.format", default="text").lower()
    if output_format not in ("text", "json"):
        raise ConfigError("logging.format", "must be 'text' or 'json'")
    file_value = _optional_text(data.get("file"), "logging.file")
    file_path = str(_resolve_path(file_value, base_dir, "logging.file")) if file_value else None
    max_bytes = _integer(data.get("max_bytes"), "logging.max_bytes", 1_000_000)
    if max_bytes < 1:
        raise ConfigError("logging.max_bytes", "must be at least 1 byte")
    backup_count = _integer(data.get("backup_count"), "logging.backup_count", 3)
    if backup_count < 0:
        raise ConfigError("logging.backup_count", "must not be negative")
    return LoggingConfig(
        level=level,
        format=output_format,
        file=file_path,
        max_bytes=max_bytes,
        backup_count=backup_count,
    )


def _parse_characters(data: Mapping[str, Any], base_dir: Path) -> CharactersConfig:
    raw_dirs = data.get("custom_dirs", ())
    if raw_dirs is None:
        raw_dirs = ()
    if not isinstance(raw_dirs, (list, tuple)):
        raise ConfigError("characters.custom_dirs", "must be a list of directories")
    custom_dirs = []
    for index, value in enumerate(raw_dirs):
        path = _resolve_path(str(value), base_dir, f"characters.custom_dirs[{index}]")
        if not path.is_dir():
            raise ConfigError(f"characters.custom_dirs[{index}]", f"directory not found: {path}")
        custom_dirs.append(str(path))
    return CharactersConfig(
        custom_dirs=tuple(custom_dirs),
        allow_png=_boolean(data.get("allow_png"), "characters.allow_png", True),
    )


def _parse_scenes(data: Mapping[str, Any]) -> dict[str, Scene]:
    scenes: dict[str, Scene] = {}
    seen: set[str] = set()
    for name, definition in data.items():
        if not isinstance(definition, Mapping):
            raise ConfigError(f"scenes.{name}", "must be an object")
        payload = dict(definition)
        payload.setdefault("name", str(name))
        try:
            scene = Scene.from_payload(payload, now=None)
        except ValueError as exc:
            raise ConfigError(f"scenes.{name}", str(exc)) from exc
        if scene.key in seen:
            raise ConfigError(f"scenes.{name}", "duplicate scene name")
        seen.add(scene.key)
        scenes[scene.key] = scene
    return scenes


# ---------------------------------------------------------------------------
# Environment, secrets and cross-field validation
# ---------------------------------------------------------------------------


def _apply_environment(config: Config, env: Mapping[str, str], base_dir: Path) -> Config:
    device = config.device
    mqtt = config.mqtt
    logging_config = config.logging
    if env.get("DOMOGOTCHI_DEVICE_ID"):
        device = replace(device, id=env["DOMOGOTCHI_DEVICE_ID"].strip())
        if not DEVICE_ID_RE.match(device.id):
            raise ConfigError(
                "DOMOGOTCHI_DEVICE_ID",
                f"invalid id {device.id!r}; use lowercase letters, digits, '-' or '_'",
            )
    if env.get("DOMOGOTCHI_DEVICE_NAME"):
        device = replace(device, name=env["DOMOGOTCHI_DEVICE_NAME"].strip())
    if env.get("DOMOGOTCHI_LANGUAGE"):
        language = env["DOMOGOTCHI_LANGUAGE"].strip().lower()
        if language not in available_languages():
            raise ConfigError(
                "DOMOGOTCHI_LANGUAGE",
                f"unknown language {language!r}; available: "
                f"{', '.join(sorted(available_languages()))}",
            )
        device = replace(device, language=language)
    if env.get("DOMOGOTCHI_MQTT_HOST"):
        mqtt = replace(mqtt, host=env["DOMOGOTCHI_MQTT_HOST"].strip())
    if env.get("DOMOGOTCHI_MQTT_PORT"):
        try:
            port = int(env["DOMOGOTCHI_MQTT_PORT"])
        except ValueError as exc:
            raise ConfigError(
                "DOMOGOTCHI_MQTT_PORT", "must be an integer between 1 and 65535"
            ) from exc
        if not 1 <= port <= 65535:
            raise ConfigError("DOMOGOTCHI_MQTT_PORT", "must be between 1 and 65535")
        mqtt = replace(mqtt, port=port)
    if env.get("DOMOGOTCHI_MQTT_USERNAME"):
        mqtt = replace(mqtt, username=env["DOMOGOTCHI_MQTT_USERNAME"])
    if env.get("DOMOGOTCHI_MQTT_PASSWORD"):
        mqtt = replace(mqtt, password=env["DOMOGOTCHI_MQTT_PASSWORD"])
    if env.get("DOMOGOTCHI_MQTT_PREFIX"):
        mqtt = replace(
            mqtt,
            prefix=_topic_prefix(
                env["DOMOGOTCHI_MQTT_PREFIX"], "DOMOGOTCHI_MQTT_PREFIX", "domogotchi"
            ),
        )
    if env.get("DOMOGOTCHI_LOG_LEVEL"):
        level = env["DOMOGOTCHI_LOG_LEVEL"].strip().upper()
        if level not in LOG_LEVELS:
            raise ConfigError("DOMOGOTCHI_LOG_LEVEL", f"must be one of {', '.join(LOG_LEVELS)}")
        logging_config = replace(logging_config, level=level)
    return replace(
        config,
        device=device,
        mqtt=mqtt,
        logging=logging_config,
        base_dir=base_dir,
    )


def _resolve_secrets(config: Config, base_dir: Path) -> Config:
    mqtt = config.mqtt
    if mqtt.password_file and not mqtt.password:
        path = _resolve_path(mqtt.password_file, base_dir, "mqtt.password_file")
        _check_secret_permissions(path)
        try:
            password = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ConfigError(
                "mqtt.password_file", f"cannot read secret file: {exc.strerror or exc}"
            ) from exc
        if not password:
            raise ConfigError("mqtt.password_file", "secret file is empty")
        mqtt = replace(mqtt, password=password)
    return replace(config, mqtt=mqtt)


def _validate_cross_fields(config: Config) -> None:
    if (
        config.display.is_simulator
        and config.display.width is None
        and config.display.height is None
    ):
        # Simulator defaults to the standard 2.13in resolution.
        pass
    if config.home.quiet_hours.enabled and config.home.quiet_hours.force_night_mode:
        # Nothing to check; documented in configuration.md.
        pass
    if config.notifications.notify_entity and not config.mqtt.enabled:
        LOG.debug("MQTT notify entity is enabled but MQTT is disabled")


def _check_secret_permissions(path: Path) -> None:
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        return
    if mode & 0o077:
        LOG.warning(
            "MQTT password file %s is accessible by group/others (mode %03o); "
            "chmod 600 is recommended",
            path,
            mode,
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except OSError as exc:
        raise ConfigError("config", f"cannot read configuration: {exc.strerror or exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(
            "config",
            f"invalid YAML: {exc}. Check indentation and quoting near the reported line",
        ) from exc
    if not isinstance(data, dict):
        raise ConfigError("config", "top-level YAML document must be a mapping")
    return data


def _section(data: Mapping[str, Any], key: str, allowed: set[str], path: str) -> dict[str, Any]:
    value = data.get(key)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(path, "must be an object")
    unknown = set(value) - allowed
    if unknown:
        raise ConfigError(path, f"unknown option(s): {', '.join(sorted(unknown))}")
    return dict(value)


def _raw_mapping(data: Mapping[str, Any], key: str, path: str) -> dict[str, Any]:
    value = data.get(key)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(path, "must be an object")
    return dict(value)


def _subscript(data: Mapping[str, Any], key: str, allowed: set[str], path: str) -> dict[str, Any]:
    value = data.get(key)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(path, "must be an object")
    unknown = set(value) - allowed
    if unknown:
        raise ConfigError(path, f"unknown option(s): {', '.join(sorted(unknown))}")
    return dict(value)


def _text(value: Any, path: str, default: Optional[str] = None) -> str:
    if value is None:
        if default is None:
            raise ConfigError(path, "is required")
        return default
    if not isinstance(value, str):
        raise ConfigError(path, f"must be a string, got {type(value).__name__}")
    text = value.strip()
    if not text:
        if default is None:
            raise ConfigError(path, "must not be empty")
        return default
    return text


def _optional_text(value: Any, path: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ConfigError(path, f"must be a string, got {type(value).__name__}")
    text = value.strip()
    return text or None


def _boolean(value: Any, path: str, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ConfigError(path, f"must be true or false, got {value!r}")
    return value


def _integer(value: Any, path: str, default: Optional[int]) -> Optional[int]:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(path, f"must be an integer, got {value!r}")
    return int(value)


def _optional_integer(value: Any, path: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(path, f"must be an integer, got {value!r}")
    return int(value)


def _number(value: Any, path: str, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(path, f"must be a number, got {value!r}")
    return float(value)


def _non_negative(value: Any, path: str, default: float) -> float:
    result = _number(value, path, default)
    if result < 0:
        raise ConfigError(path, "must not be negative")
    return result


def _positive(value: Any, path: str, default: float) -> float:
    result = _number(value, path, default)
    if result <= 0:
        raise ConfigError(path, "must be greater than zero")
    return result


def _time_text(value: Any, path: str, default: str) -> str:
    text = _text(value, path, default=default)
    try:
        parse_time_of_day(text)
    except ValueError as exc:
        raise ConfigError(path, str(exc)) from exc
    return text


def _topic_prefix(value: Any, path: str, default: str) -> str:
    text = _text(value, path, default=default).strip("/")
    if not TOPIC_RE.match(text):
        raise ConfigError(path, "must not contain '+', '#', whitespace or empty levels")
    return text


def _optional_topic(
    value: Any, path: str, default: Optional[str], *, allow_empty: bool = False
) -> Optional[str]:
    text = _optional_text(value, path)
    if text is None:
        return default
    if allow_empty and text == "":
        return ""
    text = text.strip("/")
    if not TOPIC_RE.match(text):
        raise ConfigError(path, "must not contain '+', '#', whitespace or empty levels")
    return text


def _resolve_path(value: str, base_dir: Path, path: str) -> Path:
    try:
        candidate = Path(value).expanduser()
    except (TypeError, ValueError) as exc:
        raise ConfigError(path, f"invalid path {value!r}") from exc
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve()
