"""Manifest-driven PNG character packs for user-provided characters."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml
from PIL import Image

from domogotchi.characters.base import CharacterPack, CharacterPackError
from domogotchi.domain.emotion import ALL_EMOTIONS, Emotion, coerce_emotion
from domogotchi.render.canvas import Canvas
from domogotchi.render.layout import Rect

MANIFEST_FILENAME = "manifest.yaml"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
KNOWN_MANIFEST_KEYS = {
    "id",
    "name",
    "description",
    "author",
    "version",
    "format",
    "expressions",
    "fallback",
    "license",
    "homepage",
    "tags",
    "size",
}


@dataclass(frozen=True)
class ExpressionAsset:
    path: Path
    scale: Optional[int] = None


class PngCharacterPack(CharacterPack):
    def __init__(
        self,
        *,
        identifier: str,
        name: str,
        root: Path,
        expressions: Mapping[Emotion, ExpressionAsset],
        fallback: Emotion,
        description: str = "",
        author: str = "Unknown",
        version: str = "1.0",
    ):
        self.id = identifier
        self.name = name
        self.root = root
        self.expression_assets = dict(expressions)
        self.fallback = fallback
        self.description = description
        self.author = author
        self.version = version
        self._cache: dict[Path, Image.Image] = {}

    def available_emotions(self) -> set[Emotion]:
        return set(self.expression_assets)

    def render(self, canvas: Canvas, rect: Rect, emotion: Emotion | str) -> None:
        parsed = self._coerce(emotion)
        asset = self.expression_assets.get(parsed) or self.expression_assets[self.fallback]
        image = self._load(asset.path)
        if asset.scale:
            width = max(1, image.width // max(1, asset.scale))
            height = max(1, image.height // max(1, asset.scale))
            image = image.resize((width, height), Image.Resampling.NEAREST)
        scale = min(rect.w / image.width, rect.h / image.height)
        if scale <= 0:
            return
        target_width = max(1, min(rect.w, int(round(image.width * scale))))
        target_height = max(1, min(rect.h, int(round(image.height * scale))))
        if (target_width, target_height) != image.size:
            image = image.resize((target_width, target_height), Image.Resampling.NEAREST)
        x = rect.x + (rect.w - target_width) // 2
        y = rect.y + (rect.h - target_height) // 2
        canvas.paste(image, x, y)

    def validate(self) -> None:
        if not self.expression_assets:
            raise CharacterPackError(f"character {self.id!r} has no expression images")
        missing = [emotion for emotion in ALL_EMOTIONS if emotion not in self.expression_assets]
        if missing and self.fallback not in self.expression_assets:
            raise CharacterPackError(
                f"character {self.id!r} is missing expressions for: "
                f"{', '.join(emotion.value for emotion in missing)}"
            )

    def _load(self, path: Path) -> Image.Image:
        cached = self._cache.get(path)
        if cached is not None:
            return cached
        try:
            with Image.open(path) as handle:
                handle.load()
                # Threshold rather than dither so custom pixel art stays crisp.
                gray = handle.convert("L")
                image = gray.convert("1", dither=Image.Dither.NONE)
        except (OSError, ValueError) as exc:
            raise CharacterPackError(f"cannot load character image {path}: {exc}") from exc
        self._cache[path] = image
        return image


def load_character_pack(directory: Path, *, allow_png: bool = True) -> PngCharacterPack:
    manifest_path = directory / MANIFEST_FILENAME
    try:
        with manifest_path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except OSError as exc:
        raise CharacterPackError(f"cannot read manifest {manifest_path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise CharacterPackError(f"invalid manifest YAML {manifest_path}: {exc}") from exc
    if not isinstance(data, Mapping):
        raise CharacterPackError(f"{manifest_path}: manifest must be an object")
    unknown = set(data) - KNOWN_MANIFEST_KEYS
    if unknown:
        raise CharacterPackError(
            f"{manifest_path}: unknown manifest option(s): {', '.join(sorted(unknown))}"
        )
    if not allow_png:
        raise CharacterPackError(
            f"{manifest_path}: PNG character packs are disabled by config characters.allow_png"
        )
    identifier = str(data.get("id") or directory.name).strip().lower()
    if not ID_RE.match(identifier):
        raise CharacterPackError(
            f"{manifest_path}: id {identifier!r} must be lowercase letters, digits, '-' or '_'"
        )
    name = str(data.get("name") or identifier.replace("_", " ").title()).strip()
    fmt = str(data.get("format") or "png").strip().lower()
    if fmt != "png":
        raise CharacterPackError(
            f"{manifest_path}: unsupported format {fmt!r}; only 'png' packs are loadable"
        )
    raw_expressions = data.get("expressions")
    if not isinstance(raw_expressions, Mapping) or not raw_expressions:
        raise CharacterPackError(
            f"{manifest_path}: 'expressions' must map emotion ids to PNG files"
        )
    expressions: dict[Emotion, ExpressionAsset] = {}
    for key, value in raw_expressions.items():
        emotion = coerce_emotion(key)
        if emotion is None:
            raise CharacterPackError(f"{manifest_path}: unknown emotion {key!r} in expressions")
        path_value: Any = value
        asset_scale = None
        if isinstance(value, Mapping):
            path_value = value.get("image")
            asset_scale = value.get("scale")
        if not path_value:
            raise CharacterPackError(
                f"{manifest_path}: expression {emotion.value!r} needs an image path"
            )
        relative = Path(str(path_value))
        if relative.is_absolute():
            raise CharacterPackError(
                f"{manifest_path}: expression {emotion.value!r} must use a relative path"
            )
        image_path = (directory / relative).resolve()
        if not image_path.is_relative_to(directory.resolve()):
            raise CharacterPackError(
                f"{manifest_path}: expression {emotion.value!r} escapes the pack directory"
            )
        if image_path.suffix.lower() != ".png":
            raise CharacterPackError(
                f"{manifest_path}: expression {emotion.value!r} must be a PNG file"
            )
        if not image_path.is_file():
            raise CharacterPackError(
                f"{manifest_path}: expression {emotion.value!r} image not found: {image_path}"
            )
        if asset_scale is not None:
            try:
                asset_scale = int(asset_scale)
            except (TypeError, ValueError) as exc:
                raise CharacterPackError(
                    f"{manifest_path}: expression {emotion.value!r} scale must be an integer"
                ) from exc
            if asset_scale < 1:
                raise CharacterPackError(
                    f"{manifest_path}: expression {emotion.value!r} scale must be at least 1"
                )
        expressions[emotion] = ExpressionAsset(image_path, asset_scale)

    fallback_value = data.get("fallback") or "happy"
    fallback = coerce_emotion(fallback_value)
    if fallback is None:
        raise CharacterPackError(f"{manifest_path}: unknown fallback emotion {fallback_value!r}")
    missing = [emotion for emotion in ALL_EMOTIONS if emotion not in expressions]
    if missing and fallback not in expressions:
        raise CharacterPackError(
            f"{manifest_path}: missing expressions for "
            f"{', '.join(emotion.value for emotion in missing)} "
            f"(add them or provide a fallback expression)"
        )
    pack = PngCharacterPack(
        identifier=identifier,
        name=name,
        root=directory,
        expressions=expressions,
        fallback=fallback,
        description=str(data.get("description") or ""),
        author=str(data.get("author") or "Unknown"),
        version=str(data.get("version") or "1.0"),
    )
    pack.validate()
    return pack
