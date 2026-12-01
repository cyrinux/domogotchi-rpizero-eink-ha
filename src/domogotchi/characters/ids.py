"""Built-in character pack identifiers and manifest discovery (no Pillow import)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import yaml

BUILTIN_CHARACTER_IDS = ("ascii", "cat", "robot", "ghost", "hamster")


def discover_character_ids(directories: Iterable[Path]) -> set[str]:
    """Read manifest ids from extra character directories, ignoring broken ones."""
    found: set[str] = set()
    for directory in directories:
        if not directory.is_dir():
            continue
        for manifest in sorted(directory.glob("*/manifest.yaml")):
            try:
                with manifest.open("r", encoding="utf-8") as handle:
                    data = yaml.safe_load(handle) or {}
            except (OSError, yaml.YAMLError):
                continue
            if not isinstance(data, dict):
                continue
            identifier = str(data.get("id") or manifest.parent.name).strip().lower()
            if identifier:
                found.add(identifier)
    return found

