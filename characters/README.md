# Character packs

This directory holds the original example custom PNG pack. The five built-in
packs (ASCII, cat, robot, ghost, hamster) live in `src/domogotchi/characters/`
and are drawn procedurally; generated previews are under
`assets/characters/`.

`pixel-blob/` demonstrates the documented custom pack manifest and PNG layout.
To use custom packs, point `characters.custom_dirs` at the parent directory:

```yaml
characters:
  custom_dirs:
    - /opt/domogotchi/characters
  allow_png: true
```

See [docs/characters.md](../docs/characters.md) for the manifest format and
design guidance.
