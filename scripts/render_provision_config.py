#!/usr/bin/env python3
"""Render a provisioned Domogotchi config from the example YAML.

This helper intentionally uses only the standard library so it can run on a
build host with no project virtual environment. It performs targeted textual
replacements on the documented example config rather than regenerating a
minimal file, so the provisioned image keeps the full example rules/scenes.

The display model is a **required** input: there is no silent V4 default,
because provisioning the wrong revision leaves the panel blank. Aliases such
as ``v2`` are normalised to the canonical ``waveshare_2in13_v2`` key.

Environment variables:
  PROV_DEVICE_ID, PROV_DEVICE_NAME, PROV_LANGUAGE, PROV_CHARACTER,
  PROV_DEFAULT_MODE, PROV_TIMEZONE, PROV_DISPLAY_MODEL (required),
  PROV_ORIENTATION, PROV_MQTT_HOST, PROV_MQTT_PORT, PROV_MQTT_USERNAME,
  PROV_HOME_MODE, PROV_OUTPUT
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "config.yaml"

# Mirrors domogotchi.hardware.models; duplicated to stay standard-library only.
DISPLAY_MODELS = ("waveshare_2in13_v2", "waveshare_2in13_v3", "waveshare_2in13_v4", "simulator")
DISPLAY_ALIASES = {
    "v2": "waveshare_2in13_v2",
    "waveshare_v2": "waveshare_2in13_v2",
    "waveshare_2": "waveshare_2in13_v2",
    "waveshare_213_v2": "waveshare_2in13_v2",
    "v3": "waveshare_2in13_v3",
    "waveshare_v3": "waveshare_2in13_v3",
    "waveshare_213_v3": "waveshare_2in13_v3",
    "v4": "waveshare_2in13_v4",
    "waveshare_v4": "waveshare_2in13_v4",
    "waveshare_213_v4": "waveshare_2in13_v4",
}


def canonical_model(value: str) -> str:
    key = value.strip().lower()
    key = DISPLAY_ALIASES.get(key, key)
    if key not in DISPLAY_MODELS:
        raise ValueError(
            f"unknown display model {value!r}; choose one of "
            f"{', '.join(DISPLAY_MODELS)} (aliases: {', '.join(sorted(DISPLAY_ALIASES))})"
        )
    return key


def quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def replace_display_model(text: str, model: str) -> str:
    """Rewrite the ``model:`` key of the example's display section.

    The example carries trailing comments on that line, so match the key
    itself and the indented comment line under it instead of the whole line.
    """
    lines = text.splitlines()
    in_display = False
    for index, line in enumerate(lines):
        if line.startswith("display:"):
            in_display = True
            continue
        if in_display and line.startswith("  model:"):
            lines[index] = f"  model: {quoted(model)}"
            if index + 1 < len(lines) and lines[index + 1].startswith("   "):
                lines.pop(index + 1)
            return "\n".join(lines) + "\n"
        if in_display and line and not line.startswith((" ", "#")):
            break
    raise ValueError("display.model not found in the example config")


def main() -> int:
    display_model = os.environ.get("PROV_DISPLAY_MODEL", "").strip()
    if not display_model:
        print(
            "PROV_DISPLAY_MODEL is required: state the Waveshare HAT revision "
            "(waveshare_2in13_v2, v3 or v4). There is no default because the "
            "wrong driver leaves the panel blank.",
            file=sys.stderr,
        )
        return 2
    try:
        model = canonical_model(display_model)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    text = EXAMPLE.read_text(encoding="utf-8")
    text = replace_display_model(text, model)
    replacements = [
        ("  id: living-room", f"  id: {quoted(os.environ.get('PROV_DEVICE_ID', 'home'))}"),
        (
            "  name: Living Room Pet",
            f"  name: {quoted(os.environ.get('PROV_DEVICE_NAME', 'Domogotchi'))}",
        ),
        ("  language: en", f"  language: {quoted(os.environ.get('PROV_LANGUAGE', 'en'))}"),
        (
            "  timezone: Europe/Paris",
            f"  timezone: {quoted(os.environ.get('PROV_TIMEZONE', 'Europe/Paris'))}",
        ),
        ("  character: cat", f"  character: {quoted(os.environ.get('PROV_CHARACTER', 'cat'))}"),
        (
            "  default_mode: pet",
            f"  default_mode: {quoted(os.environ.get('PROV_DEFAULT_MODE', 'pet'))}",
        ),
        ("  orientation: 180", f"  orientation: {int(os.environ.get('PROV_ORIENTATION', '180'))}"),
        (
            "  host: 192.168.1.10",
            f"  host: {quoted(os.environ.get('PROV_MQTT_HOST', '192.168.1.10'))}",
        ),
        ("  port: 1883", f"  port: {int(os.environ.get('PROV_MQTT_PORT', '1883'))}"),
        (
            "  username: domogotchi",
            f"  username: {quoted(os.environ.get('PROV_MQTT_USERNAME', 'domogotchi'))}",
        ),
        ("  mode: automatic", f"  mode: {quoted(os.environ.get('PROV_HOME_MODE', 'automatic'))}"),
    ]
    for old, new in replacements:
        if old not in text:
            print(f"provision helper: pattern not found: {old!r}", file=sys.stderr)
            return 1
        text = text.replace(old, new, 1)
    output = Path(os.environ.get("PROV_OUTPUT", "provisioned-config.yaml"))
    output.write_text(text, encoding="utf-8")
    # Validate if PyYAML happens to be available on the build host.
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
        if not isinstance(data, dict) or data.get("device", {}).get("id") != os.environ.get(
            "PROV_DEVICE_ID", "home"
        ):
            print("provision helper: rendered YAML did not validate", file=sys.stderr)
            return 1
        if data.get("display", {}).get("model") != model:
            print("provision helper: display.model was not applied", file=sys.stderr)
            return 1
    except ImportError:
        pass
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
