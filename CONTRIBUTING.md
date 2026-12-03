# Contributing to Domogotchi

Thanks for helping make a small, maintainable smart-home pet. Domogotchi targets
the original Raspberry Pi Zero W and must stay lightweight, offline-capable and
easy to reason about.

## Development setup

```bash
git clone https://github.com/cyrinux/domogotchi-rpizero-eink-ha.git
cd domogotchi
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m domogotchi simulate --config examples/config.simulator.yaml
```

Python 3.9+ is required. CI (Forgejo Actions, see [CI](docs/ci.md)) tests
Python 3.9, 3.11, 3.12 and 3.13 on Linux.
Avoid syntax/type features that break 3.9 at runtime; use
`from __future__ import annotations` when using modern annotations.

## Code style

- Ruff is the linter and formatter: `make lint`, `make format`.
- Keep modules focused; do not add heavyweight frameworks, Electron, local LLMs,
  unnecessary databases or browser rendering.
- Keep the application able to run without internet, GPIO or SPI.
- Do not log passwords, tokens or secret values.
- Keep e-paper costs in mind: no continuous animation loops or fast refresh
  loops. New visual behavior must go through the renderer and refresh policy.
- Prefer clear dataclasses, explicit interfaces and deterministic behavior over
  premature abstraction.

## Tests

```bash
make test          # unit + snapshot comparisons
make integration   # Mosquitto-backed tests (skip if mosquitto is absent)
make snapshots     # intentionally rewrite rendering snapshots
make wheel         # release wheel stamped with the git tag
make image         # generic, credential-free SD image
```

Image and container build tests (`pytest -m e2e`, `tests/unit/test_image_e2e.py`)
are skipped unless `DOMOGOTCHI_E2E_BASE` points at a pinned Raspberry Pi OS
`.img.xz`; CI downloads it.

Use an injected clock for timing tests. Do not sleep in unit tests unless testing
the simulator HTTP server. Mosquitto integration tests start a real broker on a
free port and are marked `integration`.

### Rendering snapshots

Rendering snapshots live in `tests/snapshots/` and compare exact 1-bit pixels.
When you intentionally change layout/art:

```bash
make snapshots
git diff --stat tests/snapshots
```

Inspect the changed PNGs before committing. Add snapshots for new modes,
characters, locales or resolutions when appropriate. Do not update snapshots to
hide an accidental regression.

## Adding features

### New emotion

1. Add it to `Emotion` and `EMOTION_SPECS` in `domain/emotion.py` with priority,
   severity, critical flag, default duration and prop.
2. Add expressions for every built-in character pack (shared expression
   vocabulary), and an ASCII face.
3. Add labels and at least three messages to `locales/en.yaml` and
   `locales/fr.yaml`.
4. Consider a sample rule/blueprint and docs table entry.
5. Add unit/snapshot coverage and update the HA discovery enum options (derived
   automatically).

### New character pack

- For a built-in pack, subclass `PixelCharacter` or implement `CharacterPack`,
  draw the 30×20-ish pixel art, and register it in `BUILTIN_PACKS`.
- For a user pack, document the manifest format and test
  `domogotchi characters`/rendering.
- All 19 emotions must be supported or covered by a fallback.
- Keep the creature central and high-contrast on a 1-bit screen.

### New display

Implement `DisplayBackend`, add a `DisplayInfo` entry, document the revision,
pins and refresh behavior, and add a hardware validation checklist. Keep refresh
policy decisions in the adapter; the renderer must remain hardware-independent.

### New data source/battery provider

Define a small interface and keep failures non-fatal. Do not let optional
hardware imports run on desktop/simulator paths. Add configuration validation and
tests with fakes where possible.

### Home Assistant examples

Blueprints and packages must be ready-to-use YAML. Prefer direct-mode MQTT
commands or the structured home-state package; never publish the entire Home
Assistant database. Do not require HACS. Critical alert semantics must match the
app: acknowledging a notification does not resolve the underlying condition.

## Hardware and safety

- Do not claim physical hardware validation you have not performed.
- The health score is playful, not a safety/medical assessment.
- Do not add offensive-security functionality or require monitor mode/Bettercap.
- Respect third-party licenses and attributions.

## Pull requests

- Keep diffs focused and readable; use conventional commits (`fix:`, `feat:`,
  `docs:`, `test:`, `ci:`, `chore:`).
- Describe behavior changes, test evidence and any hardware used. Do not claim
  a physical validation you have not run.
- Update `CHANGELOG.md` for user-visible changes under `## [Unreleased]`.
- Write the test first for behaviour changes (the display, image and updater
  suites are good examples of fakes/stubs that need no hardware).
- Run `make check`, `shellcheck scripts/*.sh`, and the integration tests when
  touching MQTT.
- For shell changes, keep `shellcheck` clean and guard every expanded variable
  (first boot runs under `set -u`; see `scripts/image-firstboot.sh`).
- For new assets, confirm they are original or properly licensed and add
  attribution.
- Releases: bump the version in `pyproject.toml` and
  `src/domogotchi/__init__.py`, tag `vX.Y.Z`; see the release checklist in
  [CI](docs/ci.md).

By contributing, you agree that your original code and assets are licensed under
the project's MIT license.
