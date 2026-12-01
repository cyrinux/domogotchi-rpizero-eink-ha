# Emotions and behavior

Every emotion has a facial expression (consistent across all character packs),
optional shared props, a severity, a priority, a default lifetime and localized
personality messages. The engine is data-driven and extensible; adding an
emotion means adding it to the catalog, locale catalogs, expression map and
optional rules/blueprints.

| Emotion | ID | Example trigger | Priority | Severity | Critical | Default duration |
| --- | --- | --- | ---: | ---: | --- | --- |
| Happy | `happy` | Everything normal | 10 | 5 | No | indefinite |
| Excited | `excited` | Someone arrives home | 180 | 20 | No | 120s |
| Sleepy | `sleepy` | Nighttime | 100 | 10 | No | indefinite |
| Sleeping | `sleeping` | Nobody home / sleep switch | 90 | 5 | No | indefinite |
| Sad | `sad` | Low indoor temperature | 350 | 40 | No | indefinite |
| Sweating | `sweating` | High indoor temperature | 300 | 35 | No | indefinite |
| Sick | `sick` | Poor indoor air quality | 600 | 70 | No | indefinite |
| Thirsty | `thirsty` | Low humidity / dry plant | 400 | 45 | No | indefinite |
| Uncomfortable | `uncomfortable` | Excessive humidity | 500 | 55 | No | indefinite |
| Angry | `angry` | Excessive noise | 550 | 65 | No | indefinite |
| Proud | `proud` | Dishwasher/washing machine done | 200 | 25 | No | 300s |
| Worried | `worried` | Window left open | 450 | 50 | No | indefinite |
| Scared | `scared` | Water leak detected | 950 | 95 | **Yes** | indefinite |
| Panicked | `panicked` | Smoke/critical security alert | 1000 | 100 | **Yes** | indefinite |
| Confused | `confused` | Home Assistant connection lost | 140 | 30 | No | indefinite |
| Busy | `busy` | Robot vacuum cleaning | 250 | 30 | No | indefinite |
| Thinking | `thinking` | Waiting for fresh sensor data | 120 | 10 | No | indefinite |
| Love | `love` | Optional positive interaction | 160 | 15 | No | 180s |
| Bored | `bored` | No significant household activity | 80 | 5 | No | indefinite |

Priority values are defaults for rule-driven requests; a rule can override
`priority` and `severity`. Default durations are used for edge rules and
transient interactions.

## Expression consistency

All built-in packs implement the same expression vocabulary (normal/happy/
closed/half/wide/sad/angry/cross/heart/lookup/squint/focused/dizzy eyes;
smile/open/frown/flat/wavy/grit/tongue/yawn/scream/small/smirk mouths; brows;
pose). Custom PNG packs must provide an image for every supported emotion or a
fallback image. The shared props (sweat, zzz, heart, warning, question, motion,
etc.) are rendered by the production renderer, not by individual packs.

## Resolution order

For each tick, the engine gathers requests from rules, scenes, manual overrides,
notifications, sleep mode, night/presence/idle defaults and connection state.
Requests carry source, priority, severity, creation time and optional expiry.
Resolution sorts by:

1. **critical** flag (real critical alerts first; manual overrides are never
   treated as real critical alerts),
2. priority (descending),
3. severity (descending),
4. source id (stable tie-break),
5. emotion id (stable tie-break).

The result is deterministic even when several household events compete.

Special priorities:

- manual override: 700
- scene: 680 (configurable)
- sleep switch: 650
- connection lost: 160
- waiting for fresh data: 120
- night: 100
- presence away: 110
- idle/bored: 80
- notification expression: info 600, warning 700, critical 1000
- critical rule emotions: 950/1000

Consequences:

- **Critical alerts override all emotions, manual modes, sleep mode, quiet hours
  and night mode.** A critical notification uses notification mode; a critical
  rule without a notification shows the critical creature in pet mode.
- A manual emotion override beats ordinary rules and sleep mode but not real
  critical alerts.
- Sleep mode forces the sleeping emotion (unless manual/critical) and night mode.
- Night-time is sleepy, and away-from-home is sleeping; an away home at night
  still sleeps.
- Direct mode requires no home state; automatic mode with no fresh state shows
  thinking/offline rather than pretending the house is healthy.
- A concrete non-critical notification is shown if it is not suppressed by sleep
  mode or quiet hours; offline mode returns after it expires/acknowledges.

## Messages

Messages are selected from the locale catalog (`locales/en.yaml`,
`locales/fr.yaml`) or user overrides in `emotions.messages`. Random selection is
stable for an emotion until `home.message_rotate_interval` (default 300s), then a
different message is chosen. Rule/notification/manual messages take precedence.
The bitmap font is ASCII-oriented; accented French characters are normalized to
their base letters for crisp 5×7 rendering.

Example messages include:

- "I can breathe again!"
- "Could you open a window?"
- "It's getting hot in here..."
- "The dishes are ready!"
- "Welcome home, human!"
- "Nobody here but me."
- "The robots are cleaning!"
- "Something is leaking!"
- "I can't hear Home Assistant."

## Durations and expiry

Rule requests can expire (`duration`, or an edge rule's effective duration).
Notification requests expire according to their configured TTL. Message
overrides and manual overrides may expire. Every incoming MQTT notification with
an `expires_at` or `duration` is checked; expired/stale commands are rejected,
and retained one-shot commands without a timestamp are ignored to prevent old
messages appearing after a reconnect.

## Acknowledgement semantics

Acknowledging a notification marks that notification as seen. It does **not**
clear the underlying rule or sensor condition. The critical emotion continues to
be selected while the rule remains active, and the display returns to pet mode
with the critical creature (or the next notification). This is intentional: a
human dismissing a banner is not the same as the house becoming safe.

## Localization

English and French ship in the package. `device.language` selects the locale.
UI labels, severity names and all emotion messages are localized. Additional
locales can be added as YAML files in the package (see
[CONTRIBUTING](../CONTRIBUTING.md)); the loader validates that every emotion has
a label and non-empty messages.

## Optional personality generation

Domogotchi itself does not call an LLM and works offline. External systems may
send a custom `message` field with an emotion or notification. If you want an AI
Task or external LLM to write in-character messages, run it outside the Pi and
publish the result over MQTT. This is optional and never required for the pet's
behavior.
