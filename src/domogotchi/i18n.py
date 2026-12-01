"""Small YAML-backed localization layer (English and French included)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import yaml

from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_LANGUAGE = "en"


class LocaleError(ValueError):
    pass


def available_languages(locales_dir: Optional[Path] = None) -> dict[str, str]:
    directory = locales_dir or LOCALES_DIR
    result: dict[str, str] = {}
    for path in sorted(directory.glob("*.yaml")):
        try:
            data = _load_yaml(path)
        except LocaleError:
            continue
        name = str(data.get("meta", {}).get("name", path.stem.title()))
        result[path.stem] = name
    return result


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except OSError as exc:
        raise LocaleError(f"cannot read locale {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise LocaleError(f"invalid locale YAML {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise LocaleError(f"locale {path} must contain a YAML object")
    emotions = data.get("emotions")
    if not isinstance(emotions, dict):
        raise LocaleError(f"locale {path} is missing an 'emotions' object")
    for emotion in ALL_EMOTIONS:
        entry = emotions.get(emotion.value)
        if not isinstance(entry, dict):
            raise LocaleError(f"locale {path} is missing emotion '{emotion.value}'")
        messages = entry.get("messages")
        if not isinstance(messages, list) or not messages:
            raise LocaleError(
                f"locale {path} emotion '{emotion.value}' needs a non-empty messages list"
            )
        for message in messages:
            if not isinstance(message, str) or not message.strip():
                raise LocaleError(
                    f"locale {path} emotion '{emotion.value}' has an empty message"
                )
    return data


class Translator:
    """Loads one locale with an English fallback and optional message overrides."""

    def __init__(
        self,
        language: str = DEFAULT_LANGUAGE,
        *,
        locales_dir: Optional[Path] = None,
        message_overrides: Optional[Mapping[str, Iterable[str]]] = None,
    ):
        self.directory = locales_dir or LOCALES_DIR
        self.language = language
        self._data = _load_yaml(self.directory / f"{language}.yaml") if _exists(
            self.directory / f"{language}.yaml"
        ) else {}
        if not self._data:
            if language != DEFAULT_LANGUAGE:
                raise LocaleError(f"unknown language '{language}'")
            raise LocaleError(f"missing default locale in {self.directory}")
        self._fallback = (
            {}
            if language == DEFAULT_LANGUAGE
            else _load_yaml(self.directory / f"{DEFAULT_LANGUAGE}.yaml")
        )
        self._overrides = {
            str(emotion).strip().lower(): [str(message) for message in messages]
            for emotion, messages in (message_overrides or {}).items()
            if messages
        }
        if not self._fallback and language != DEFAULT_LANGUAGE:
            raise LocaleError(f"missing fallback locale {DEFAULT_LANGUAGE}.yaml")

    def t(self, key: str, default: Optional[str] = None, **values: Any) -> str:
        """Look up a dotted translation key with fallback to English."""
        found = _lookup(self._data, key)
        if found is None:
            found = _lookup(self._fallback, key)
        if found is None:
            found = default if default is not None else key
        found = str(found)
        if values:
            try:
                return found.format(**values)
            except (KeyError, IndexError):
                return found
        return found

    def emotion_label(self, emotion: Emotion | str) -> str:
        value = emotion.value if isinstance(emotion, Emotion) else str(emotion).lower()
        return self.t(f"emotions.{value}.label", default=value.replace("_", " ").title())

    def messages(self, emotion: Emotion | str) -> list[str]:
        value = emotion.value if isinstance(emotion, Emotion) else str(emotion).lower()
        if value in self._overrides:
            return list(self._overrides[value])
        entry = self._data.get("emotions", {}).get(value, {})
        messages = entry.get("messages") if isinstance(entry, dict) else None
        if not messages:
            entry = self._fallback.get("emotions", {}).get(value, {})
            messages = entry.get("messages") if isinstance(entry, dict) else None
        return [str(message) for message in (messages or [self.emotion_label(value)])]

    def severity_label(self, severity: str) -> str:
        return self.t(f"ui.severity.{severity}", default=str(severity).upper())

    def ui(self, key: str, default: Optional[str] = None) -> str:
        return self.t(f"ui.{key}", default=default)

    def available_languages(self) -> dict[str, str]:
        return available_languages(self.directory)

    def validate(self) -> None:
        for emotion in ALL_EMOTIONS:
            if not self.messages(emotion):
                raise LocaleError(f"no messages for emotion {emotion.value}")
            if not self.emotion_label(emotion):
                raise LocaleError(f"no label for emotion {emotion.value}")


def _exists(path: Path) -> bool:
    return path.is_file()


def _lookup(data: Mapping[str, Any], key: str) -> Optional[Any]:
    current: Any = data
    for part in key.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current
