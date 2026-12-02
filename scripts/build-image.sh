#!/usr/bin/env bash
# Build a dd-able Raspberry Pi OS Lite image for Domogotchi.
#
# The script runs on a normal Linux/macOS/NixOS workstation WITHOUT root: it
# downloads the official Raspberry Pi OS Lite 32-bit image, injects the app
# payload plus WiFi/MQTT first-boot provisioning into the boot partition, and
# writes a raw .img (optionally .img.xz). On first boot the image configures
# WiFi, installs Domogotchi (apt + virtualenv) and reboots into the pet.
#
# This is a "seed" image: application installation completes on first boot and
# requires network access to Debian/PyPI. If you need a fully provisioned image
# built offline, use the normal installer on a Pi or a chroot/QEMU workflow.
#
# Usage:
#   ./scripts/build-image.sh --wifi-ssid MyWiFi --wifi-password 'secret' \
#       --mqtt-host 192.168.1.10 --mqtt-username domogotchi --mqtt-password 'broker' \
#       --output domogotchi.img
#
# Run with --help for all options.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEFAULT_IMAGE_URL="https://downloads.raspberrypi.com/raspios_lite_armhf_latest"
WORKDIR=""
KEEP_WORKDIR=0
IMAGE_SOURCE=""
OUTPUT=""
COMPRESS_XZ=0
SKIP_WIFI=0
SSH_ENABLED=1

WIFI_SSID="${WIFI_SSID:-}"
WIFI_PASSWORD="${WIFI_PASSWORD:-}"
WIFI_COUNTRY="${WIFI_COUNTRY:-FR}"
TARGET_HOSTNAME="${TARGET_HOSTNAME:-domogotchi}"
PI_USER="${PI_USER:-pi}"
PI_PASSWORD="${PI_PASSWORD:-}"
DEVICE_ID="${DEVICE_ID:-home}"
DEVICE_NAME="${DEVICE_NAME:-Domogotchi}"
LANGUAGE="${LANGUAGE:-en}"
CHARACTER="${CHARACTER:-cat}"
DISPLAY_MODEL="${DISPLAY_MODEL:-waveshare_2in13_v4}"
ORIENTATION="${ORIENTATION:-180}"
HOME_MODE="${HOME_MODE:-automatic}"
DEFAULT_MODE="${DEFAULT_MODE:-pet}"
TIMEZONE="${TIMEZONE:-Europe/Paris}"
BOOT_PATH="${BOOT_PATH:-/boot/firmware}"
MQTT_HOST="${MQTT_HOST:-192.168.1.10}"
MQTT_PORT="${MQTT_PORT:-1883}"
MQTT_USERNAME="${MQTT_USERNAME:-domogotchi}"
MQTT_PASSWORD="${MQTT_PASSWORD:-}"
RTC_CHIP="${RTC_CHIP:-}"
USB_GADGET=0
USB_ADDRESS="${USB_ADDRESS:-10.3.14.15/24}"

log() { printf '\033[1;36m[build-image]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[build-image]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[build-image]\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Build a dd-able Domogotchi Raspberry Pi OS Lite image.

Options:
  --image PATH|URL          official .img/.img.xz or URL (default: latest Lite)
  --output PATH             output raw image (default: domogotchi-raspios-lite.img)
  --xz                      also produce OUTPUT.xz
  --wifi-ssid NAME          WiFi SSID (prompted if omitted; requires password)
  --wifi-password PASS      WiFi password (prefer prompt or WIFI_PASSWORD env)
  --wifi-country CC         regulatory country (default FR)
  --skip-wifi               assume Ethernet
  --hostname NAME           hostname (default domogotchi)
  --pi-user NAME            login user created on first boot (default pi)
  --pi-password PASS        login password (prompted/generated when omitted)
  --no-ssh                  do not enable SSH
  --device-id ID            Domogotchi MQTT device id (default home)
  --device-name NAME        friendly name
  --language en|fr          UI language
  --character ID            built-in/custom character id
  --display-model MODEL     waveshare_2in13_v2/v3/v4 (default v4)
  --orientation DEG         display orientation (default 180)
  --home-mode direct|automatic
  --default-mode MODE       initial display mode (default pet)
  --rtc CHIP                enable an I2C RTC via dtoverlay=i2c-rtc,CHIP
                            (e.g. mcp7941x, ds3231, pcf8523); default none
  --usb-gadget              enable USB gadget Ethernet (dwc2 + g_ether) on the
                            USB data port, with usb0 on a static address
  --usb-address CIDR        usb0 address (default 10.3.14.15/24; give the
                            host side another address in the same subnet)
  --boot-path PATH          boot mount path in the target image (default /boot/firmware)
  --timezone IANA_ZONE      e.g. Europe/Paris
  --mqtt-host HOST          broker host (default 192.168.1.10)
  --mqtt-port PORT          broker port (default 1883)
  --mqtt-username USER      broker username
  --mqtt-password PASS      broker password (prefer prompt or MQTT_PASSWORD env)
  --keep-workdir            keep the temporary work directory
  -h, --help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --image) IMAGE_SOURCE="$2"; shift 2 ;;
    --output) OUTPUT="$2"; shift 2 ;;
    --xz) COMPRESS_XZ=1; shift ;;
    --wifi-ssid) WIFI_SSID="$2"; shift 2 ;;
    --wifi-password) WIFI_PASSWORD="$2"; shift 2 ;;
    --wifi-country) WIFI_COUNTRY="$2"; shift 2 ;;
    --skip-wifi) SKIP_WIFI=1; shift ;;
    --hostname) TARGET_HOSTNAME="$2"; shift 2 ;;
    --pi-user) PI_USER="$2"; shift 2 ;;
    --pi-password) PI_PASSWORD="$2"; shift 2 ;;
    --no-ssh) SSH_ENABLED=0; shift ;;
    --device-id) DEVICE_ID="$2"; shift 2 ;;
    --device-name) DEVICE_NAME="$2"; shift 2 ;;
    --language) LANGUAGE="$2"; shift 2 ;;
    --character) CHARACTER="$2"; shift 2 ;;
    --display-model) DISPLAY_MODEL="$2"; shift 2 ;;
    --orientation) ORIENTATION="$2"; shift 2 ;;
    --home-mode) HOME_MODE="$2"; shift 2 ;;
    --default-mode) DEFAULT_MODE="$2"; shift 2 ;;
    --boot-path) BOOT_PATH="$2"; shift 2 ;;
    --rtc) RTC_CHIP="$2"; shift 2 ;;
    --usb-gadget) USB_GADGET=1; shift ;;
    --usb-address) USB_ADDRESS="$2"; shift 2 ;;
    --timezone) TIMEZONE="$2"; shift 2 ;;
    --mqtt-host) MQTT_HOST="$2"; shift 2 ;;
    --mqtt-port) MQTT_PORT="$2"; shift 2 ;;
    --mqtt-username) MQTT_USERNAME="$2"; shift 2 ;;
    --mqtt-password) MQTT_PASSWORD="$2"; shift 2 ;;
    --keep-workdir) KEEP_WORKDIR=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

if [ "$USB_GADGET" -eq 1 ] && [[ ! "$USB_ADDRESS" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$ ]]; then
  die "--usb-address must be IPv4 CIDR such as 10.3.14.15/24"
fi
if [ -n "$RTC_CHIP" ] && [[ ! "$RTC_CHIP" =~ ^[a-z0-9]+$ ]]; then
  die "--rtc must be an i2c-rtc overlay chip name such as mcp7941x, ds3231 or pcf8523"
fi

for tool in sfdisk dd mcopy mtype python3 tar base64 openssl curl xz; do
  command -v "$tool" >/dev/null 2>&1 || die "required tool missing: $tool"
done

if [ "$SKIP_WIFI" -eq 0 ]; then
  if [ -z "$WIFI_SSID" ]; then
    if [ -t 0 ]; then
      read -r -p "WiFi SSID (leave empty for Ethernet): " WIFI_SSID
    fi
  fi
  if [ -n "$WIFI_SSID" ] && [ -z "$WIFI_PASSWORD" ]; then
    if [ -t 0 ]; then
      read -r -s -p "WiFi password for ${WIFI_SSID}: " WIFI_PASSWORD; echo
    fi
    [ -n "$WIFI_PASSWORD" ] || die "WiFi password is required when an SSID is set"
  fi
fi
if [ -z "$PI_PASSWORD" ]; then
  if [ -t 0 ]; then
    read -r -s -p "Login password for ${PI_USER} (empty = generate): " PI_PASSWORD; echo
  fi
  if [ -z "$PI_PASSWORD" ]; then
    PI_PASSWORD="$(openssl rand -base64 12 | tr -d '/+=' | cut -c1-14)"
    GENERATED_PASSWORD=1
  fi
fi
if [ -z "$MQTT_PASSWORD" ] && [ -t 0 ]; then
  read -r -s -p "MQTT password (empty = no password): " MQTT_PASSWORD; echo
fi

if [ -z "$PI_USER" ] || [[ ! "$PI_USER" =~ ^[a-z][a-z0-9-]*$ ]]; then
  die "pi user must start with a lowercase letter and contain only lowercase letters, digits or hyphens"
fi

if [ -z "$OUTPUT" ]; then
  OUTPUT="$ROOT/domogotchi-raspios-lite.img"
fi
if [ -e "$OUTPUT" ]; then
  die "output already exists: $OUTPUT (choose another --output or remove it)"
fi

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/domogotchi-image.XXXXXX")"
cleanup() {
  if [ "$KEEP_WORKDIR" -eq 0 ] && [ -n "$WORKDIR" ] && [ -d "$WORKDIR" ]; then
    rm -rf "$WORKDIR"
  fi
}
trap cleanup EXIT

log "Fetching Raspberry Pi OS Lite image"
IMAGE_XZ=""
if [ -n "$IMAGE_SOURCE" ] && [[ "$IMAGE_SOURCE" == http* ]]; then
  IMAGE_XZ="$WORKDIR/download.img.xz"
  curl -fL --retry 3 -o "$IMAGE_XZ" "$IMAGE_SOURCE"
elif [ -n "$IMAGE_SOURCE" ]; then
  case "$IMAGE_SOURCE" in
    *.xz) IMAGE_XZ="$IMAGE_SOURCE" ;;
    *.img) cp "$IMAGE_SOURCE" "$WORKDIR/base.img" ;;
    *) die "--image must be an .img, .img.xz or HTTP(S) URL" ;;
  esac
else
  IMAGE_XZ="$WORKDIR/download.img.xz"
  curl -fL --retry 3 -o "$IMAGE_XZ" "$DEFAULT_IMAGE_URL"
fi
if [ -n "$IMAGE_XZ" ]; then
  log "Decompressing image"
  xz -dc "$IMAGE_XZ" > "$WORKDIR/base.img"
fi
BASE_IMG="$WORKDIR/base.img"
[ -f "$BASE_IMG" ] || die "base image missing"

log "Reading partition table"
read -r BOOT_START BOOT_SIZE <<EOF
$(python3 - "$BASE_IMG" <<'PY'
import json, subprocess, sys
data = json.loads(subprocess.check_output(["sfdisk", "-J", sys.argv[1]]))
parts = data["partitiontable"]["partitions"]
boot = next((p for p in parts if str(p.get("type", "")).lower() in {"c", "e"} or p.get("name") == "bootfs"), None)
if boot is None:
    boot = parts[0]
print(boot["start"], boot["size"])
PY
)
EOF
[ -n "$BOOT_START" ] || die "could not identify boot partition"
log "Boot partition: start=${BOOT_START} size=${BOOT_SIZE} sectors"

log "Extracting boot partition"
dd if="$BASE_IMG" of="$WORKDIR/boot.img" bs=512 skip="$BOOT_START" count="$BOOT_SIZE" status=none
[ -s "$WORKDIR/boot.img" ] || die "empty boot partition extract"

log "Rendering provisioned configuration"
PROV_OUTPUT="$WORKDIR/provision.yaml" \
PROV_DEVICE_ID="$DEVICE_ID" PROV_DEVICE_NAME="$DEVICE_NAME" \
PROV_LANGUAGE="$LANGUAGE" PROV_CHARACTER="$CHARACTER" \
PROV_DEFAULT_MODE="$DEFAULT_MODE" \
PROV_TIMEZONE="$TIMEZONE" PROV_DISPLAY_MODEL="$DISPLAY_MODEL" \
PROV_ORIENTATION="$ORIENTATION" PROV_MQTT_HOST="$MQTT_HOST" \
PROV_MQTT_PORT="$MQTT_PORT" PROV_MQTT_USERNAME="$MQTT_USERNAME" \
PROV_HOME_MODE="$HOME_MODE" \
python3 "$ROOT/scripts/render_provision_config.py" >/dev/null

log "Generating first-boot credentials/configuration"
WIFI_SSID_B64="$(printf '%s' "$WIFI_SSID" | base64 | tr -d '\n')"
WIFI_PASSWORD_B64="$(printf '%s' "$WIFI_PASSWORD" | base64 | tr -d '\n')"
MQTT_USERNAME_B64="$(printf '%s' "$MQTT_USERNAME" | base64 | tr -d '\n')"
MQTT_PASSWORD_B64="$(printf '%s' "$MQTT_PASSWORD" | base64 | tr -d '\n')"
cat > "$WORKDIR/provision.env" <<EOF
WIFI_SSID_B64=$WIFI_SSID_B64
WIFI_PASSWORD_B64=$WIFI_PASSWORD_B64
WIFI_COUNTRY=$WIFI_COUNTRY
TARGET_HOSTNAME=$TARGET_HOSTNAME
MQTT_USERNAME_B64=$MQTT_USERNAME_B64
MQTT_PASSWORD_B64=$MQTT_PASSWORD_B64
RTC_CHIP=$RTC_CHIP
SSH_ENABLED=$SSH_ENABLED
EOF
cat > "$WORKDIR/secrets.env" <<EOF
# Generated by scripts/build-image.sh; keep this file private.
DOMOGOTCHI_MQTT_USERNAME=${MQTT_USERNAME}
DOMOGOTCHI_MQTT_PASSWORD=${MQTT_PASSWORD}
EOF

# Login user for the Pi OS image (headless setup).
PASSWORD_HASH="$(openssl passwd -6 "$PI_PASSWORD")"
printf '%s:%s\n' "$PI_USER" "$PASSWORD_HASH" > "$WORKDIR/userconf.txt"
if [ "$SSH_ENABLED" -eq 1 ]; then : > "$WORKDIR/ssh"; fi

if [ "$SKIP_WIFI" -eq 0 ] && [ -n "$WIFI_SSID" ]; then
  python3 - "$WORKDIR/wpa_supplicant.conf" "$WIFI_SSID" "$WIFI_PASSWORD" "$WIFI_COUNTRY" <<'PY'
import json, sys
path, ssid, password, country = sys.argv[1:5]
with open(path, "w", encoding="utf-8") as handle:
    handle.write("country=" + country + "\n")
    handle.write("ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev\n")
    handle.write("update_config=1\nnetwork={\n")
    handle.write("  ssid=" + json.dumps(ssid, ensure_ascii=False) + "\n")
    handle.write("  psk=" + json.dumps(password, ensure_ascii=False) + "\n}\n")
PY
fi

NETCFG_USB=""
if [ "$USB_GADGET" -eq 1 ]; then NETCFG_USB="$USB_ADDRESS"; fi
if [ -n "$WIFI_SSID" ] || [ -n "$NETCFG_USB" ]; then
  log "Rendering cloud-init network-config"
  NETCFG_OUTPUT="$WORKDIR/network-config" \
  NETCFG_WIFI_SSID="$([ "$SKIP_WIFI" -eq 0 ] && printf '%s' "$WIFI_SSID")" \
  NETCFG_WIFI_PASSWORD="$WIFI_PASSWORD" NETCFG_WIFI_COUNTRY="$WIFI_COUNTRY" \
  NETCFG_USB_ADDRESS="$NETCFG_USB" \
  python3 "$ROOT/scripts/render_network_config.py" || die "invalid network settings"
fi

log "Creating application payload"
tar \
  --exclude='.git' --exclude='.venv' --exclude='.uv-cache' --exclude='__pycache__' \
  --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.tmp-research' \
  --exclude='simulator-frames' --exclude='preview' --exclude='tests' \
  --exclude='*.img' --exclude='*.img.xz' --exclude='domogotchi-raspios-lite.img' \
  -C "$ROOT" -czf "$WORKDIR/payload.tar.gz" .

log "Injecting first-boot files into boot partition"
mcopy -o -i "$WORKDIR/boot.img" "$ROOT/scripts/image-firstboot.sh" ::/domogotchi-firstboot.sh
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/provision.env" ::/domogotchi-provision.env
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/provision.yaml" ::/domogotchi-provision.yaml
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/secrets.env" ::/domogotchi-secrets.env
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/payload.tar.gz" ::/domogotchi-payload.tar.gz
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/userconf.txt" ::/userconf.txt
if [ "$SSH_ENABLED" -eq 1 ]; then mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/ssh" ::/ssh; fi
if [ -f "$WORKDIR/network-config" ]; then
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/network-config" ::/network-config
fi
if [ -f "$WORKDIR/wpa_supplicant.conf" ]; then
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/wpa_supplicant.conf" ::/wpa_supplicant.conf
fi

log "Enabling SPI and first-boot script in config.txt/cmdline.txt"
mcopy -o -i "$WORKDIR/boot.img" ::/config.txt "$WORKDIR/config.txt"
if ! grep -qE '^[[:space:]]*dtparam=spi=on' "$WORKDIR/config.txt"; then
  if grep -qE '^[[:space:]]*dtparam=spi=off' "$WORKDIR/config.txt"; then
    sed -i 's/^[[:space:]]*dtparam=spi=off/dtparam=spi=on/' "$WORKDIR/config.txt"
  else
    printf '\n# Domogotchi: Waveshare e-paper\ndtparam=spi=on\n' >> "$WORKDIR/config.txt"
  fi
fi
if [ -n "$RTC_CHIP" ]; then
  log "Enabling I2C RTC (${RTC_CHIP})"
  "$ROOT/scripts/enable-rtc-config.sh" "$WORKDIR/config.txt" "$RTC_CHIP"
fi
if [ "$USB_GADGET" -eq 1 ]; then
  log "Enabling USB gadget Ethernet (usb0 ${USB_ADDRESS})"
  "$ROOT/scripts/enable-usb-gadget-boot.sh" "$WORKDIR/config.txt" "$WORKDIR/cmdline.txt.gadget"
fi
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/config.txt" ::/config.txt

mcopy -o -i "$WORKDIR/boot.img" ::/cmdline.txt "$WORKDIR/cmdline.txt"
CMDLINE="$(tr -d '\n' < "$WORKDIR/cmdline.txt")"
if [ -f "$WORKDIR/cmdline.txt.gadget" ] && [[ "$CMDLINE" != *"g_ether"* ]]; then
  CMDLINE="$CMDLINE $(cat "$WORKDIR/cmdline.txt.gadget")"
  printf '%s\n' "$CMDLINE" > "$WORKDIR/cmdline.txt"
fi
if ! grep -q 'domogotchi-firstboot.sh' "$WORKDIR/cmdline.txt"; then
  printf '%s systemd.run=%s/domogotchi-firstboot.sh systemd.run_success_action=reboot\n' "$CMDLINE" "$BOOT_PATH" > "$WORKDIR/cmdline.txt"
fi
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/cmdline.txt" ::/cmdline.txt

log "Writing boot partition back into image"
dd if="$WORKDIR/boot.img" of="$BASE_IMG" bs=512 seek="$BOOT_START" conv=notrunc status=none
mv "$BASE_IMG" "$OUTPUT"

if [ "$COMPRESS_XZ" -eq 1 ]; then
  log "Compressing ${OUTPUT}.xz"
  xz -T0 -c "$OUTPUT" > "${OUTPUT}.xz"
fi

log "Image ready: $OUTPUT"
if [ "${GENERATED_PASSWORD:-0}" = "1" ]; then
  warn "Generated login password for ${PI_USER}: ${PI_PASSWORD}  (change it after first login)"
fi
cat <<EOF

Write it to an SD card (replace /dev/sdX):
  sudo dd if='${OUTPUT}' of=/dev/sdX bs=4M conv=fsync status=progress
  sync

The first boot configures Wi-Fi, installs dependencies/Domogotchi and reboots
into the service. Installation needs internet access. Watch the boot log on the
boot partition or:
  ssh ${PI_USER}@${TARGET_HOSTNAME}.local   # once first boot finishes
  journalctl -u domogotchi -f

Edit /etc/domogotchi/config.yaml after first boot if you skipped MQTT options.
This script is not a physical-hardware validation; verify your display revision
and mounting orientation.
EOF
