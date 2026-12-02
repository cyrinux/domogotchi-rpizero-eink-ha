#!/usr/bin/env bash
# Append the I2C bus and i2c-rtc overlay for CHIP to a Raspberry Pi config.txt.
# Idempotent: lines already present are left alone. Lines go under a trailing
# [all] section so model-specific filters above do not swallow them.
#
# Usage: scripts/enable-rtc-config.sh path/to/config.txt CHIP

set -euo pipefail

CONFIG="${1:?usage: enable-rtc-config.sh CONFIG_TXT CHIP}"
CHIP="${2:?usage: enable-rtc-config.sh CONFIG_TXT CHIP}"

if [[ ! "$CHIP" =~ ^[a-z0-9]+$ ]]; then
  echo "invalid RTC chip name: $CHIP" >&2
  exit 2
fi
[ -f "$CONFIG" ] || { echo "config.txt not found: $CONFIG" >&2; exit 2; }

# True when LINE (exact, ignoring surrounding whitespace) is active for every
# board: before any section filter or under [all]. Lines under [pi5], [cm5]...
# only apply to those boards and do not count.
has_global_line() {
  awk -v want="$1" '
    BEGIN { global = 1 }
    { line = $0; gsub(/^[[:space:]]+|[[:space:]]+$/, "", line) }
    line ~ /^\[.*\]$/ { global = (line == "[all]"); next }
    global && line == want { found = 1 }
    END { exit found ? 0 : 1 }
  ' "$2"
}

missing=()
has_global_line 'dtparam=i2c_arm=on' "$CONFIG" || missing+=("dtparam=i2c_arm=on")
has_global_line "dtoverlay=i2c-rtc,${CHIP}" "$CONFIG" || missing+=("dtoverlay=i2c-rtc,${CHIP}")
[ "${#missing[@]}" -eq 0 ] && exit 0

{
  printf '\n[all]\n# Domogotchi: I2C real-time clock\n'
  printf '%s\n' "${missing[@]}"
} >> "$CONFIG"
