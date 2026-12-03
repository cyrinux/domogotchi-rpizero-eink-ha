"""Command-line interface for Domogotchi."""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import shlex
import signal
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional, Sequence

from domogotchi import __version__
from domogotchi.app.application import Application
from domogotchi.characters.base import CharacterPackError
from domogotchi.characters.registry import CharacterRegistry
from domogotchi.config.loader import load_config
from domogotchi.config.model import Config, ConfigError
from domogotchi.diagnostics import run_diagnostics
from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion, coerce_emotion
from domogotchi.domain.notification import Notification, coerce_severity
from domogotchi.hardware.base import DisplayError
from domogotchi.hardware.models import default_spi_speed_hz, resolve_display_model
from domogotchi.hardware.waveshare import (
    EPDCONFIG_MODULE,
    WaveshareDisplay,
    blank_boot_frame,
    driver_module_name,
    load_driver_module,
)
from domogotchi.i18n import LocaleError, Translator
from domogotchi.logging_utils import setup_logging
from domogotchi.mqtt.payloads import build_discovery_payloads
from domogotchi.mqtt.topics import Topics
from domogotchi.render.canvas import Canvas
from domogotchi.render.renderer import Renderer
from domogotchi.render.sample import SAMPLE_TIME, demo_context, sample_notification
from domogotchi.rules.model import VALID_DISPLAY_MODES
from domogotchi.simulator.web import run_simulator

LOG = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="domogotchi",
        description="A virtual pet that reflects the health of your smart home.",
    )
    parser.add_argument("--version", action="version", version=f"domogotchi {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="path to config.yaml")
    common.add_argument("--log-level", help="override configured log level")

    run = subparsers.add_parser("run", parents=[common], help="run the service")
    run.add_argument("--simulator", action="store_true", help="use the simulator display backend")
    run.add_argument("--no-mqtt", action="store_true", help="disable MQTT for local testing")
    run.add_argument("--width", type=int, help="simulator width override")
    run.add_argument("--height", type=int, help="simulator height override")

    simulate = subparsers.add_parser(
        "simulate", parents=[common], help="run the local desktop simulator"
    )
    simulate.add_argument("--host", help="preview bind address (default 127.0.0.1)")
    simulate.add_argument("--port", type=int, help="preview port (default 8080)")
    simulate.add_argument("--open", action="store_true", help="open the preview in a browser")
    simulate.add_argument("--width", type=int, default=250, help="simulated screen width")
    simulate.add_argument("--height", type=int, default=122, help="simulated screen height")
    simulate.add_argument(
        "--save-frames", action="store_true", help="save every rendered frame PNG"
    )
    simulate.add_argument("--frames-dir", help="directory for saved frames")
    simulate.add_argument("--no-mqtt", action="store_true", help="fully offline simulator")

    validate = subparsers.add_parser(
        "validate-config", parents=[common], help="validate configuration"
    )
    validate.add_argument("--json", action="store_true", help="print a JSON summary")

    doctor = subparsers.add_parser("doctor", parents=[common], help="run installation diagnostics")
    doctor.add_argument("--json", action="store_true", help="print machine-readable results")
    doctor.add_argument("--no-mqtt", action="store_true", help="skip the broker connectivity check")

    render = subparsers.add_parser("render", parents=[common], help="render one frame to PNG")
    render.add_argument(
        "--emotion", default="happy", choices=[emotion.value for emotion in ALL_EMOTIONS]
    )
    render.add_argument("--mode", default="pet", choices=list(VALID_DISPLAY_MODES))
    render.add_argument("--character", help="character pack id")
    render.add_argument("--message", help="override the emotion message")
    render.add_argument("--locale", choices=["en", "fr"], help="language override")
    render.add_argument("--width", type=int, help="frame width")
    render.add_argument("--height", type=int, help="frame height")
    render.add_argument("--notification-title", help="render a notification-mode title")
    render.add_argument("--severity", default="critical", choices=["info", "warning", "critical"])
    render.add_argument("--output", default="domogotchi.png", help="output PNG path")

    preview = subparsers.add_parser("preview", parents=[common], help="render a preview gallery")
    preview.add_argument("--out", default="preview", help="output directory")
    preview.add_argument("--character", default="all", help="character id or 'all'")
    preview.add_argument("--mode", default="all", choices=["all", *VALID_DISPLAY_MODES])
    preview.add_argument(
        "--emotion", default="all", choices=["all", *[emotion.value for emotion in ALL_EMOTIONS]]
    )
    preview.add_argument("--locale", choices=["en", "fr"], help="language override")
    preview.add_argument("--width", type=int, default=250)
    preview.add_argument("--height", type=int, default=122)

    characters = subparsers.add_parser("characters", parents=[common], help="list character packs")
    characters.add_argument("--json", action="store_true", help="print JSON")

    display_test = subparsers.add_parser(
        "display-test", parents=[common], help="exercise the physical display"
    )
    display_test.add_argument(
        "--pattern",
        default="all",
        choices=["all", "border", "stripes", "checker", "text", "white", "black"],
    )
    display_test.add_argument(
        "--model",
        help="override display.model for this run (v2/v3/v4/simulator or a full key), "
        "so each panel revision can be tried without editing config.yaml",
    )
    display_test.add_argument("--output-dir", help="save simulator/pattern PNGs here")

    blank = subparsers.add_parser(
        "blank-display",
        parents=[common],
        help="drive the e-paper white and put it to sleep (used at service start)",
    )
    blank.add_argument(
        "--settle",
        type=float,
        default=0.0,
        help="seconds to wait after clearing before deep sleep",
    )

    discovery = subparsers.add_parser(
        "discovery", parents=[common], help="print Home Assistant discovery payloads"
    )
    discovery.add_argument("--json", action="store_true", help="print one JSON object")

    test_message = subparsers.add_parser(
        "test-message",
        parents=[common],
        help="print the MQTT payload that shows a custom message on the display",
    )
    test_message.add_argument("--title", default="Domogotchi", help="message title")
    test_message.add_argument("--message", default="Hello from test-message", help="message body")
    test_message.add_argument(
        "--severity",
        default="info",
        choices=["info", "warning", "critical"],
        help="notification severity (critical ignores quiet hours/sleep)",
    )
    test_message.add_argument(
        "--topic", help="override the MQTT command topic (default: <prefix>/<device>/message/set)"
    )

    subparsers.add_parser("version", help="print the version")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except LocaleError as exc:
        print(f"error: language: {exc}", file=sys.stderr)
        return 2
    except CharacterPackError as exc:
        print(f"error: character pack: {exc}", file=sys.stderr)
        return 2
    except DisplayError as exc:
        print(f"error: display: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def _dispatch(args) -> int:
    if args.command == "version":
        print(__version__)
        return 0
    config = load_config(getattr(args, "config", None))
    if args.command == "validate-config":
        setup_logging(config.logging, level_override=args.log_level)
        data = config.safe_dict()
        if args.json:
            print(json.dumps(data, indent=2, default=str))
        else:
            print(f"Configuration is valid: {config.source_path or '(built-in defaults)'}")
            print(f"  device:   {config.device.id} / {config.device.name}")
            print(
                f"  display:  {config.display.model} ({config.display.effective_width}x{config.display.effective_height})"
            )
            print(
                f"  mqtt:     {config.mqtt.host}:{config.mqtt.port} topic prefix {config.mqtt.prefix}"
            )
            print(f"  mode:     {config.home.mode}")
            print(f"  language: {config.device.language}; character: {config.device.character}")
            print(f"  rules:    {len(config.home.rules)}")
        return 0

    if args.command == "doctor":
        setup_logging(config.logging, level_override=args.log_level)
        checks = run_diagnostics(config, check_mqtt=not args.no_mqtt)
        if args.json:
            print(json.dumps([check.__dict__ for check in checks], indent=2))
        else:
            for check in checks:
                print(f"[{check.status:4}] {check.name:28} {check.detail}")
        return 1 if any(check.failed for check in checks) else 0

    if args.command == "characters":
        registry = CharacterRegistry.from_config(config)
        packs = registry.all()
        if args.json:
            print(
                json.dumps(
                    [
                        {
                            "id": pack.id,
                            "name": pack.name,
                            "description": pack.description,
                            "author": pack.author,
                            "version": pack.version,
                        }
                        for pack in packs
                    ],
                    indent=2,
                )
            )
        else:
            for pack in packs:
                print(f"{pack.id:10} {pack.name:20} {pack.description}")
        return 0

    if args.command == "test-message":
        setup_logging(config.logging, level_override=args.log_level)
        return _test_message(config, args)

    if args.command == "discovery":
        topics = Topics.from_config(config)
        registry = CharacterRegistry.from_config(config)
        payloads = build_discovery_payloads(config, topics, registry.ids())
        if args.json:
            print(
                json.dumps(
                    [
                        {"topic": topic, "payload": json.loads(payload)}
                        for topic, payload in payloads
                    ],
                    indent=2,
                )
            )
        else:
            for topic, payload in payloads:
                print(topic)
                print(payload)
                print()
        return 0

    if args.command == "display-test":
        setup_logging(config.logging, level_override=args.log_level)
        return _display_test(config, args)

    if args.command == "blank-display":
        setup_logging(config.logging, level_override=args.log_level)
        return _blank_display(config, args)

    if args.command in ("render", "preview"):
        setup_logging(config.logging, level_override=args.log_level)
        return _render_command(config, args)

    if args.command == "simulate":
        config = _simulator_config(config, args)
        setup_logging(config.logging, level_override=args.log_level)
        app = Application(config)
        run_simulator(
            app,
            host=args.host,
            port=args.port,
            open_browser=args.open,
        )
        return 0

    if args.command == "run":
        if args.simulator or args.width or args.height:
            config = _simulator_config(config, args)
        if args.no_mqtt:
            config = replace(config, mqtt=replace(config.mqtt, enabled=False))
        setup_logging(config.logging, level_override=args.log_level)
        if config.source_path is None:
            LOG.warning("no configuration file found; using built-in defaults")
        app = Application(config)
        _blank_for_run(config, app)
        stop = threading.Event()

        def _signal_handler(signum, frame):
            _ = signum, frame
            LOG.info("shutdown signal received")
            stop.set()

        signal.signal(signal.SIGINT, _signal_handler)
        signal.signal(signal.SIGTERM, _signal_handler)
        LOG.info("starting Domogotchi %s (device %s)", __version__, config.device.id)
        app.run(stop)
        return 0

    raise ValueError(f"unsupported command {args.command}")


def _simulator_config(config: Config, args) -> Config:
    config = replace(config, device=replace(config.device, persist_runtime=False))
    display = replace(
        config.display,
        model="simulator",
        width=getattr(args, "width", None) or config.display.effective_width,
        height=getattr(args, "height", None) or config.display.effective_height,
    )
    config = replace(config, display=display)
    if not config.device.persist_runtime:
        config = replace(config, device=replace(config.device, persist_runtime=False))
    if getattr(args, "no_mqtt", False):
        config = replace(config, mqtt=replace(config.mqtt, enabled=False))
    if getattr(args, "save_frames", False):
        config = replace(
            config,
            simulator=replace(
                config.simulator,
                save_frames=True,
                frames_dir=getattr(args, "frames_dir", None) or config.simulator.frames_dir,
            ),
        )
    return config


def _render_command(config: Config, args) -> int:
    if args.command == "render":
        display = replace(
            config.display,
            model="simulator",
            width=args.width or config.display.effective_width,
            height=args.height or config.display.effective_height,
        )
        config = replace(config, display=display)
        if args.locale:
            config = replace(config, device=replace(config.device, language=args.locale))
        translator = Translator(config.device.language, message_overrides=config.emotions.messages)
        registry = CharacterRegistry.from_config(config)
        emotion = coerce_emotion(args.emotion) or Emotion.HAPPY
        notification = None
        if args.notification_title:
            notification = Notification.create(
                title=args.notification_title,
                message=args.message or "A notification for the e-paper display.",
                severity=coerce_severity(args.severity),
                emotion=emotion,
                created_at=SAMPLE_TIME,
            )
        context = demo_context(
            config,
            registry,
            translator,
            mode=args.mode,
            emotion=emotion,
            message=args.message,
            character=args.character,
            notification=notification,
        )
        if args.mode == "offline":
            context = replace(
                context, mqtt_connected=False, home_data_age=None, last_home_update=None
            )
        if args.mode == "notification" and notification is None:
            notification = sample_notification(emotion)
            context = replace(context, notification=notification)
        image = Renderer(config).render(context)
        output = Path(args.output)
        if output.is_dir() or output.suffix.lower() != ".png":
            output = output / f"{args.emotion}-{args.mode}.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        image.save(output)
        print(str(output))
        return 0

    output_dir = Path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)
    display = replace(config.display, model="simulator", width=args.width, height=args.height)
    config = replace(config, display=display)
    if args.locale:
        config = replace(config, device=replace(config.device, language=args.locale))
    translator = Translator(config.device.language, message_overrides=config.emotions.messages)
    registry = CharacterRegistry.from_config(config)
    characters = registry.ids() if args.character == "all" else [registry.get(args.character).id]
    modes = list(VALID_DISPLAY_MODES) if args.mode == "all" else [args.mode]
    emotions = list(ALL_EMOTIONS) if args.emotion == "all" else [coerce_emotion(args.emotion)]
    renderer = Renderer(config)
    notification = sample_notification()
    montage_rows = []
    for character in characters:
        char_dir = output_dir / character
        char_dir.mkdir(parents=True, exist_ok=True)
        row = []
        for mode in modes:
            for emotion in emotions:
                if emotion is None:
                    continue
                context = demo_context(
                    config,
                    registry,
                    translator,
                    mode=mode,
                    emotion=Emotion.SLEEPING
                    if mode == "night"
                    else Emotion.CONFUSED
                    if mode == "offline"
                    else emotion,
                    notification=notification if mode == "notification" else None,
                    character=character,
                )
                if mode == "offline":
                    context = replace(
                        context, mqtt_connected=False, home_data_age=None, last_home_update=None
                    )
                image = renderer.render(context)
                image.save(char_dir / f"{mode}-{emotion.value}.png")
                if mode == "pet":
                    row.append(image)
        if row:
            montage_rows.append((character, row))
    if montage_rows:
        from PIL import Image

        width = max(len(row) for _, row in montage_rows) * config.display.effective_width
        height = len(montage_rows) * config.display.effective_height
        montage = Image.new("1", (width, height), 1)
        for row_index, (_, row) in enumerate(montage_rows):
            for column_index, image in enumerate(row):
                montage.paste(
                    image,
                    (
                        column_index * config.display.effective_width,
                        row_index * config.display.effective_height,
                    ),
                )
        montage.save(output_dir / "characters-montage.png")
    print(str(output_dir))
    return 0


def _display_test(config: Config, args) -> int:
    if getattr(args, "model", None):
        try:
            model = resolve_display_model(args.model)
        except ValueError as exc:
            raise ConfigError("display.model", str(exc)) from exc
        display_config = replace(config.display, model=model.key)
        if model.key != config.display.model:
            display_config = replace(
                display_config, spi_max_speed_hz=default_spi_speed_hz(model.key)
            )
        config = replace(config, display=display_config)
    info = resolve_display_model(config.display.model)
    print(
        f"display model: {info.key} (driver {driver_module_name(info.key)}), "
        f"SPI {config.display.spi_bus}.{config.display.spi_device} at "
        f"{config.display.effective_spi_speed_hz} Hz"
    )
    patterns = (
        ["border", "stripes", "checker", "text", "white", "black"]
        if args.pattern == "all"
        else [args.pattern]
    )
    if info.driver == "simulated":
        output_dir = Path(args.output_dir or "display-test")
        output_dir.mkdir(parents=True, exist_ok=True)
        for pattern in patterns:
            canvas = Canvas(config.display.effective_width, config.display.effective_height)
            if pattern == "text":
                _draw_test_text(canvas, config)
            else:
                canvas.pattern(pattern)
            canvas.save(output_dir / f"display-test-{pattern}.png")
        print(f"simulator model selected; test frames written to {output_dir}")
        return 0
    display = WaveshareDisplay(config)
    try:
        display.initialize()
        for pattern in patterns:
            canvas = Canvas(config.display.effective_width, config.display.effective_height)
            if pattern == "text":
                _draw_test_text(canvas, config)
            else:
                canvas.pattern(pattern)
            display.display(canvas.image, partial=False)
            print(f"displayed pattern: {pattern}")
            time.sleep(1.5)
    finally:
        display.close()
    return 0


def _test_message(config: Config, args) -> int:
    """Print the payload for ``SetMessageCommand`` as a Home Assistant service call.

    The message command topic accepts either a plain string or a JSON object
    with ``message`` and optional ``title``/``severity``/``duration`` keys.
    """
    topics = Topics.from_config(config)
    topic = args.topic or topics.message_set
    payload = {
        "message": args.message,
        "title": args.title,
        "severity": args.severity,
    }
    print(f"MQTT topic: {topic}")
    print(f"Payload:    {json.dumps(payload)}")
    print()
    print("Raw publish (mosquitto):")
    print(f"  mosquitto_pub -h {config.mqtt.host} -p {config.mqtt.port} -t '{topic}' \\")
    print(f"    -m {shlex.quote(json.dumps(payload))}")
    print()
    print("Home Assistant (Developer tools -> Actions -> YAML mode):")
    print("  action: mqtt.publish")
    print("  data:")
    print(f"    topic: {topic}")
    print(f"    payload: {json.dumps(json.dumps(payload))}")
    print("    qos: 1")
    print()
    print("Or with the notify entity (default: notify.send_message):")
    print("  action: notify.send_message")
    print("  target:")
    print(f"    entity_id: notify.{config.device.id}_notification")
    print("  data:")
    print(f"    message: {json.dumps(args.message)}")
    print(f"    title: {json.dumps(args.title)}")
    print()
    print(f"Home state topic for rule-driven tests: {config.home_state_topic}")
    return 0


def _blank_for_run(config: Config, app: Application) -> None:
    """Replace the stale power-on image with white before the first tick."""
    display = app.display
    if not isinstance(display, WaveshareDisplay):
        return
    info = resolve_display_model(config.display.model)
    epd_module = load_driver_module(info.key)
    result = blank_boot_frame(
        epd_module,
        info,
        spi_bus=config.display.spi_bus,
        spi_device=config.display.spi_device,
        spi_speed_hz=config.display.effective_spi_speed_hz,
        reuse=True,
    )
    if not result.reusable:
        LOG.warning("startup blank frame: %s", result.detail)
        return
    epdconfig = importlib.import_module(EPDCONFIG_MODULE)
    display.take_over_boot_frame(epd_module.EPD(), epdconfig)
    LOG.info("startup blank frame: %s", result.detail)


def _blank_display(config: Config, args) -> int:
    info = resolve_display_model(config.display.model)
    if info.driver == "simulated":
        print("simulator model selected; nothing to blank")
        return 0
    epd_module = load_driver_module(info.key)
    result = blank_boot_frame(
        epd_module,
        info,
        spi_bus=config.display.spi_bus,
        spi_device=config.display.spi_device,
        spi_speed_hz=config.display.effective_spi_speed_hz,
        delay_s=max(0.0, float(args.settle)),
    )
    print(f"display {info.label}: {result.detail}")
    return 0 if result.blanked else 1


def _draw_test_text(canvas: Canvas, config: Config) -> None:
    from domogotchi.render.font import DEFAULT_FONT

    lines = [
        "DOMOGOTCHI",
        "DISPLAY TEST",
        config.display.model.replace("waveshare_", "").upper(),
        f"{config.display.effective_width}x{config.display.effective_height}",
    ]
    scale = 2 if config.display.effective_width >= 200 else 1
    line_height = DEFAULT_FONT.line_height(scale, 2)
    y = max(2, (canvas.height - len(lines) * line_height) // 2)
    for line in lines:
        canvas.text(line, canvas.width // 2, y, scale=scale, anchor="center")
        y += line_height
