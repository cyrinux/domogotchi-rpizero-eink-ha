#!/usr/bin/env bash
# Enable USB gadget Ethernet on a Raspberry Pi Zero boot partition.
#
#   scripts/enable-usb-gadget-boot.sh CONFIG_TXT CMDLINE_FRAGMENT_OUT
#
# Appends dtoverlay=dwc2 under [all] in CONFIG_TXT (idempotent) and writes the
# kernel command-line fragment that loads g_ether with stable, randomly
# generated, locally administered unicast MAC addresses, so the host keeps the
# same interface name/MAC between boots. The usb0 IP address itself is set by
# the cloud-init network-config.

set -euo pipefail

CONFIG="${1:?usage: enable-usb-gadget-boot.sh CONFIG_TXT CMDLINE_FRAGMENT_OUT}"
FRAGMENT="${2:?usage: enable-usb-gadget-boot.sh CONFIG_TXT CMDLINE_FRAGMENT_OUT}"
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

if ! has_global_line 'dtoverlay=dwc2' "$CONFIG"; then
  printf '\n[all]\n# Domogotchi: USB gadget Ethernet (usb0)\ndtoverlay=dwc2\n' >> "$CONFIG"
fi

random_mac() {
  # 0x02 prefix: locally administered, unicast.
  printf '02:%s\n' "$(od -An -N5 -tx1 /dev/urandom | tr -s ' \n' ':' | sed 's/^://; s/:$//')"
}

printf 'modules-load=dwc2,g_ether g_ether.host_addr=%s g_ether.dev_addr=%s\n' \
  "$(random_mac)" "$(random_mac)" > "$FRAGMENT"
