"""Character registry: built-in packs plus validated user packs."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

from domogotchi.characters.base import CharacterPack, CharacterPackError
from domogotchi.characters.builtin import BUILTIN_PACKS
from domogotchi.characters.custom import MANIFEST_FILENAME, load_character_pack
from domogotchi.characters.ids import BUILTIN_CHARACTER_IDS


class CharacterRegistry:
    def __init__(self, packs: Optional[Iterable[CharacterPack]] = None):
        self._packs: dict[str, CharacterPack] = {}
        for pack in packs if packs is not None else BUILTIN_PACKS.values():
            self.register(pack)
        for pack in self._packs.values():
            pack.validate()

    def register(self, pack: CharacterPack) -> None:
        if pack.id in self._packs:
            raise CharacterPackError(f"duplicate character pack id {pack.id!r}")
        self._packs[pack.id] = pack

    def get(self, identifier: str) -> CharacterPack:
        try:
            return self._packs[str(identifier).strip().lower()]
        except KeyError as exc:
            raise CharacterPackError(
                f"unknown character pack {identifier!r}; available: {', '.join(self.ids())}"
            ) from exc

    def ids(self) -> list[str]:
        return sorted(self._packs)

    def all(self) -> list[CharacterPack]:
        return [self._packs[key] for key in self.ids()]

    def has(self, identifier: str) -> bool:
        return str(identifier).strip().lower() in self._packs

    @classmethod
    def from_config(cls, config) -> CharacterRegistry:
        registry = cls()
        for directory in config.characters.custom_dirs:
            path = Path(directory)
            if not path.is_dir():
                raise CharacterPackError(f"custom character directory not found: {path}")
            for manifest in sorted(path.glob(f"*/{MANIFEST_FILENAME}")):
                pack = load_character_pack(manifest.parent, allow_png=config.characters.allow_png)
                registry.register(pack)
        _ = BUILTIN_CHARACTER_IDS  # built-ins are always available
        return registry
