# Character packs

The creature is the central element of every frame. Domogotchi ships five
original interchangeable packs and supports user-provided PNG packs through a
documented manifest.

## Built-in packs

| ID | Name | Style |
| --- | --- | --- |
| `ascii` | Classic ASCII | A friendly character-only face with a bordered terminal body |
| `cat` | Pixel Cat | Whiskered round head, ears, paws and a curled tail |
| `robot` | Small Robot | Boxy head, antenna, bolts, screen face and status LED |
| `ghost` | Ghost | Sheet dome, scalloped hem, floating arms |
| `hamster` | Hamster | Round body, ears, cheeks, nose and little paws |

All packs implement the same expressions for all 19 emotions (happy, excited,
sleepy, sleeping, sad, sweating, sick, thirsty, uncomfortable, angry, proud,
worried, scared, panicked, confused, busy, thinking, love, bored). Shared props
(zzz, sweat, heart, warning, question, motion, bubbles, etc.) are drawn by the
renderer so behavior stays consistent when you switch packs.

The art is original. The built-in packs are drawn procedurally from pixel grids
and primitives, which keeps them crisp at any integer scale and avoids runtime
font/asset dependencies. Generated preview PNGs live under
[`assets/characters/`](../assets/characters/).

Select a pack in configuration:

```yaml
device:
  character: cat
```

or at runtime via the `character/set` MQTT topic / Home Assistant Character
select. Runtime selection is persisted if `device.persist_runtime` is true.

## Custom PNG packs

A custom pack is a directory containing:

```text
my-pack/
  manifest.yaml
  assets/
    happy.png
    sleepy.png
    sick.png
    ...
```

Reference the parent directory in configuration:

```yaml
characters:
  custom_dirs:
    - /opt/domogotchi/characters
  allow_png: true
```

Any directory under a custom dir with a `manifest.yaml` becomes a pack. Custom
pack ids must not collide with built-ins or other custom packs.

### Manifest format

```yaml
id: pixel-blob
name: Pixel Blob
description: A cheerful blob with many moods.
author: Your Name
version: 1.0
format: png
fallback: happy
size: [80, 64]
expressions:
  happy: assets/happy.png
  excited: assets/excited.png
  sleepy: assets/sleepy.png
  sleeping: assets/sleeping.png
  sad: assets/sad.png
  sweating: assets/sweating.png
  sick: assets/sick.png
  thirsty: assets/thirsty.png
  uncomfortable: assets/uncomfortable.png
  angry: assets/angry.png
  proud: assets/proud.png
  worried: assets/worried.png
  scared: assets/scared.png
  panicked: assets/panicked.png
  confused: assets/confused.png
  busy: assets/busy.png
  thinking: assets/thinking.png
  love: assets/love.png
  bored: assets/bored.png
```

Fields:

| Field | Required | Notes |
| --- | --- | --- |
| `id` | yes (or directory name) | Lowercase letters/digits/`-`/`_`, max 49. |
| `name` | recommended | Display name. |
| `description` | no | Shown by `domogotchi characters`. |
| `author` | no | Attribution. |
| `version` | no | Pack version string. |
| `format` | yes | Must be `png`. |
| `expressions` | yes | Mapping of emotion ids to relative PNG paths. |
| `fallback` | no | Emotion whose image is used when another expression is missing. Default `happy`. |
| `size` | no | Informational; images are scaled to the creature rectangle. |
| `license`/`homepage`/`tags` | no | Documentation metadata. |

Every expression path is relative to the pack directory. Absolute paths and
paths escaping the pack directory (`../`) are rejected. PNGs must exist, and
missing expressions are only accepted if the fallback image exists. Images are
thresholded to 1-bit (no dithering) and scaled with nearest-neighbor to preserve
pixel art. Transparent pixels become white; dark pixels become black. Use
high-contrast black-on-white art with generous margins.

Optional per-expression scaling:

```yaml
expressions:
  happy:
    image: assets/happy.png
    scale: 2        # downsample by an integer factor before fitting
```

### Design guidance

- Target a creature area of roughly 90 × 60 pixels on the 250 × 122 screen.
- Keep a consistent silhouette and expression positions across emotions so the
  character remains recognizable.
- Use pure black/white, avoid thin gray lines that threshold badly.
- Leave room for the shared props at the top-right of the creature box.
- Include all 19 expressions for the best result; a fallback is supported but
  makes moods less expressive.
- Test with `domogotchi render --character my-pack --emotion happy` and the
  simulator's Character select.

An example custom pack with generated original PNGs is provided under
[`characters/pixel-blob/`](../characters/pixel-blob/). Copy it, adjust the
manifest/art and point `characters.custom_dirs` at the parent folder.

## Adding a new built-in character

New built-in packs can be added without changing the renderer. Create a class
that subclasses `PixelCharacter` (or implements the `CharacterPack` interface),
provide `id`, `name`, grid dimensions, body drawing and face positions, then
register it in `BUILTIN_PACKS` in `src/domogotchi/characters/builtin.py`.
Implement every emotion or use the shared expression vocabulary. Add snapshot
and montage coverage; see [CONTRIBUTING](../CONTRIBUTING.md).

The renderer interface is:

```python
class CharacterPack:
    id: str
    name: str
    def available_emotions(self) -> set[Emotion]: ...
    def render(self, canvas: Canvas, rect: Rect, emotion: Emotion) -> None: ...
```

Do not embed hardware or MQTT calls in a character pack.
