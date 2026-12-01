#!/usr/bin/env python3
"""Render a provisioned Domogotchi config from the example YAML.

This helper intentionally uses only the standard library so it can run on a
build host with no project virtual environment. It performs targeted textual
replacements on the documented example config rather than regenerating a
minimal file, so the provisioned image keeps the full example rules/scenes.

Environment variables:
  PROV_DEVICE_ID, PROV_DEVICE_NAME, PROV_LANGUAGE, PROV_CHARACTER,
  PROV_DEFAULT_MODE, PROV_TIMEZONE, PROV_DISPLAY_MODEL, PROV_ORIENTATION,
  PROV_MQTT_HOST, PROV_MQTT_PORT, PROV_MQTT_USERNAME, PROV_HOME_MODE,
  PROV_OUTPUT
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "config.yaml"


def quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def main() -> int:
    text = EXAMPLE.read_text(encoding="utf-8")
    replacements = [
        ("  id: living-room", f"  id: {quoted(os.environ.get('PROV_DEVICE_ID', 'home'))}"),
        ("  name: Living Room Pet", f"  name: {quoted(os.environ.get('PROV_DEVICE_NAME', 'Domogotchi'))}"),
        ("  language: en", f"  language: {quoted(os.environ.get('PROV_LANGUAGE', 'en'))}"),
        ("  timezone: Europe/Paris", f"  timezone: {quoted(os.environ.get('PROV_TIMEZONE', 'Europe/Paris'))}"),
        ("  character: cat", f"  character: {quoted(os.environ.get('PROV_CHARACTER', 'cat'))}"),
        ("  default_mode: pet", f"  default_mode: {quoted(os.environ.get('PROV_DEFAULT_MODE', 'pet'))}"),
        ("  model: waveshare_2in13_v4", f"  model: {quoted(os.environ.get('PROV_DISPLAY_MODEL', 'waveshare_2in13_v4'))}"),
        ("  orientation: 180", f"  orientation: {int(os.environ.get('PROV_ORIENTATION', '180'))}"),
        ("  host: 192.168.1.10", f"  host: {quoted(os.environ.get('PROV_MQTT_HOST', '192.168.1.10'))}"),
        ("  port: 1883", f"  port: {int(os.environ.get('PROV_MQTT_PORT', '1883'))}"),
        ("  username: domogotchi", f"  username: {quoted(os.environ.get('PROV_MQTT_USERNAME', 'domogotchi'))}"),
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
        if not isinstance(data, dict) or data.get("device", {}).get("id") != os.environ.get("PROV_DEVICE_ID", "home"):
            print("provision helper: rendered YAML did not validate", file=sys.stderr)
            return 1
    except ImportError:
        pass
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
