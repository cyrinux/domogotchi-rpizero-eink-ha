#!/usr/bin/env bash
# Provision a generic Domogotchi SD image with Wi-Fi, MQTT, login and display
# settings, on the workstation, WITHOUT root.
#
# `scripts/build-image.sh --generic` (and the released image) deliberately
# contains no credentials.  This script is the second half: it extracts the FAT
# boot partition from the .img (or .img.xz), writes the provisioning files, adds
# the `domogotchi-provisioned` marker and writes the partition back.  The
# first-boot script refuses to run without that marker.
#
# Usage:
#   ./scripts/provision-image.sh --display-model v2 \
#       --wifi-ssid 'MyHome' --mqtt-host 192.168.1.10 IMAGE
#
# IMAGE is the generic .img (it is modified in place) or an .img.xz/.zip, in
# which case a new uncompressed IMAGE is written next to it.  Run --help for
# every option.
#
# Secrets are read from the terminal (not echoed) or from environment variables
# (WIFI_PASSWORD, MQTT_PASSWORD, PI_PASSWORD).  Nothing secret is printed.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKDIR=""
KEEP_WORKDIR=0

IMAGE=""
BOOT_PATH="${BOOT_PATH:-/boot/firmware}"
FORCE=0
DISPLAY_MODEL=""
ORIENTATION=180
WIFI_SSID="${WIFI_SSID:-}"
WIFI_PASSWORD="${WIFI_PASSWORD:-}"
WIFI_COUNTRY="${WIFI_COUNTRY:-FR}"
SKIP_WIFI=0
SSH_ENABLED=1
TARGET_HOSTNAME="${TARGET_HOSTNAME:-domogotchi}"
PI_USER="${PI_USER:-pi}"
PI_PASSWORD="${PI_PASSWORD:-}"
DEVICE_ID="${DEVICE_ID:-home}"
DEVICE_NAME="${DEVICE_NAME:-Domogotchi}"
LANGUAGE="${LANGUAGE:-en}"
CHARACTER="${CHARACTER:-cat}"
HOME_MODE="${HOME_MODE:-automatic}"
DEFAULT_MODE="${DEFAULT_MODE:-pet}"
TIMEZONE="${TIMEZONE:-Europe/Paris}"
MQTT_HOST="${MQTT_HOST:-192.168.1.10}"
MQTT_PORT="${MQTT_PORT:-1883}"
MQTT_USERNAME="${MQTT_USERNAME:-domogotchi}"
MQTT_PASSWORD="${MQTT_PASSWORD:-}"
RTC_CHIP="${RTC_CHIP:-}"
USB_GADGET=0
USB_ADDRESS="${USB_ADDRESS:-10.3.14.15/24}"

log() { printf '\033[1;36m[provision-image]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[provision-image]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[provision-image]\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Provision a generic Domogotchi SD image (no root required).

Required:
  --display-model MODEL     waveshare_2in13_v2/v3/v4 — the HAT revision;
                            MANDATORY (the wrong driver leaves the panel blank;
                            confirm with `domogotchi display-test --model`)
  IMAGE                     generic .img (modified in place) or .img.xz

Network:
  --wifi-ssid NAME          WiFi SSID (prompted if omitted; --skip-wifi for Ethernet)
  --wifi-password PASS      WiFi password (preferred: prompt or WIFI_PASSWORD env)
  --wifi-country CC         regulatory country (default FR)
  --skip-wifi               assume Ethernet
  --usb-gadget              enable USB gadget Ethernet (dwc2 + g_ether)
  --usb-address CIDR        usb0 address (default 10.3.14.15/24)
  --rtc CHIP                enable an I2C RTC via dtoverlay=i2c-rtc,CHIP

Login:
  --pi-user NAME            login user created on first boot (default pi)
  --pi-password PASS        login password (prompted/generated when omitted;
                            never printed)
  --no-ssh                  do not enable SSH

Domogotchi:
  --device-id ID            MQTT device id (default home)
  --device-name NAME        friendly name
  --language en|fr          UI language
  --character ID            character pack id
  --orientation DEG         display orientation (default 180)
  --home-mode direct|automatic
  --default-mode MODE       initial display mode (default pet)
  --timezone IANA_ZONE      e.g. Europe/Paris
  --mqtt-host HOST          broker host (default 192.168.1.10)
  --mqtt-port PORT          broker port (default 1883)
  --mqtt-username USER      broker username
  --mqtt-password PASS      broker password (prefer prompt or MQTT_PASSWORD env)

Other:
  --boot-path PATH          boot file system path in cmdline.txt (default /boot/firmware;
                            used when --usb-gadget edits the kernel command line)
  --force                   provision again even if the image already is
  --keep-workdir            keep the temporary work directory
  -h, --help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --display-model) DISPLAY_MODEL="$2"; shift 2 ;;
    --orientation) ORIENTATION="$2"; shift 2 ;;
    --wifi-ssid) WIFI_SSID="$2"; shift 2 ;;
    --wifi-password) WIFI_PASSWORD="$2"; shift 2 ;;
    --wifi-country) WIFI_COUNTRY="$2"; shift 2 ;;
    --skip-wifi) SKIP_WIFI=1; shift ;;
    --usb-gadget) USB_GADGET=1; shift ;;
    --usb-address) USB_ADDRESS="$2"; shift 2 ;;
    --rtc) RTC_CHIP="$2"; shift 2 ;;
    --hostname) TARGET_HOSTNAME="$2"; shift 2 ;;
    --pi-user) PI_USER="$2"; shift 2 ;;
    --pi-password) PI_PASSWORD="$2"; shift 2 ;;
    --no-ssh) SSH_ENABLED=0; shift ;;
    --device-id) DEVICE_ID="$2"; shift 2 ;;
    --device-name) DEVICE_NAME="$2"; shift 2 ;;
    --language) LANGUAGE="$2"; shift 2 ;;
    --character) CHARACTER="$2"; shift 2 ;;
    --home-mode) HOME_MODE="$2"; shift 2 ;;
    --default-mode) DEFAULT_MODE="$2"; shift 2 ;;
    --timezone) TIMEZONE="$2"; shift 2 ;;
    --mqtt-host) MQTT_HOST="$2"; shift 2 ;;
    --mqtt-port) MQTT_PORT="$2"; shift 2 ;;
    --mqtt-username) MQTT_USERNAME="$2"; shift 2 ;;
    --mqtt-password) MQTT_PASSWORD="$2"; shift 2 ;;
    --boot-path) BOOT_PATH="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    --keep-workdir) KEEP_WORKDIR=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $1 (see --help)" ;;
    *)
      [ -z "$IMAGE" ] || die "only one IMAGE argument is accepted"
      IMAGE="$1"
      shift
      ;;
  esac
done

if [ -z "$IMAGE" ]; then
  die "IMAGE is required (the generic .img or .img.xz); see --help"
fi
if [ -z "$DISPLAY_MODEL" ]; then
  die "--display-model is MANDATORY (waveshare_2in13_v2, v3 or v4): the wrong driver leaves the panel blank"
fi
case "$(printf '%s' "$DISPLAY_MODEL" | tr '[:upper:]' '[:lower:]')" in
  v2|waveshare_v2|waveshare_2|waveshare_2in13_v2) DISPLAY_MODEL=waveshare_2in13_v2 ;;
  v3|waveshare_v3|waveshare_2in13_v3) DISPLAY_MODEL=waveshare_2in13_v3 ;;
  v4|waveshare_v4|waveshare_2in13_v4) DISPLAY_MODEL=waveshare_2in13_v4 ;;
  *) die "invalid --display-model ${DISPLAY_MODEL}: use v2, v3 or v4" ;;
esac
if [ "$USB_GADGET" -eq 1 ] && [[ ! "$USB_ADDRESS" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$ ]]; then
  die "--usb-address must be IPv4 CIDR such as 10.3.14.15/24"
fi
if [ -n "$RTC_CHIP" ] && [[ ! "$RTC_CHIP" =~ ^[a-z0-9]+$ ]]; then
  die "--rtc must be an i2c-rtc overlay chip name such as mcp7941x, ds3231 or pcf8523"
fi
[ -f "$IMAGE" ] || die "image not found: ${IMAGE}"

for tool in sfdisk dd mcopy mtype mdir python3 base64 openssl; do
  command -v "$tool" >/dev/null 2>&1 || die "required tool missing: $tool"
done

# Decompress .xz/.zip next to the original (the original is kept).
IMAGE_IS_XZ=0
case "$IMAGE" in
  *.xz) IMAGE_IS_XZ=1 ;;
  *.zip)
    command -v unzip >/dev/null 2>&1 || die "unzip is required for .zip images"
    ;;
esac

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/domogotchi-provision.XXXXXX")"
cleanup() {
  if [ "$KEEP_WORKDIR" -eq 0 ] && [ -n "$WORKDIR" ] && [ -d "$WORKDIR" ]; then
    rm -rf "$WORKDIR"
  fi
}
trap cleanup EXIT

ORIGINAL="$IMAGE"
case "$IMAGE" in
  *.xz)
    log "Decompressing ${ORIGINAL}"
    xz -dc "$ORIGINAL" > "$WORKDIR/base.img"
    IMAGE="${ORIGINAL%.xz}"
    ;;
  *.zip)
    log "Extracting ${ORIGINAL}"
    unzip -p "$ORIGINAL" '*.img' > "$WORKDIR/base.img"
    IMAGE="${ORIGINAL%.zip}.img"
    ;;
  *)
    cp "$ORIGINAL" "$WORKDIR/base.img"
    ;;
esac
if [ "$IMAGE_IS_XZ" -eq 1 ] || [[ "$ORIGINAL" == *.zip ]]; then
  if [ -e "$IMAGE" ] && [ "$FORCE" -eq 0 ]; then
    die "output image already exists: ${IMAGE} (remove it or pass --force)"
  fi
fi
BASE_IMG="$WORKDIR/base.img"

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
[ -n "$BOOT_START" ] || die "could not identify the boot partition"
log "Boot partition: start=${BOOT_START} size=${BOOT_SIZE} sectors"

log "Extracting the boot partition"
dd if="$BASE_IMG" of="$WORKDIR/boot.img" bs=512 skip="$BOOT_START" count="$BOOT_SIZE" status=none
[ -s "$WORKDIR/boot.img" ] || die "empty boot partition extract"

if mdir -i "$WORKDIR/boot.img" ::/domogotchi-provisioned >/dev/null 2>&1 && [ "$FORCE" -eq 0 ]; then
  die "this image is already provisioned (::/domogotchi-provisioned exists); pass --force to provision it again"
fi
if ! mdir -i "$WORKDIR/boot.img" ::/domogotchi-firstboot.sh >/dev/null 2>&1; then
  die "this does not look like a Domogotchi image: ::/domogotchi-firstboot.sh is missing"
fi
# Warn when the image was released with host/device settings baked in.
if mdir -i "$WORKDIR/boot.img" ::/domogotchi-provision.env >/dev/null 2>&1; then
  warn "the image already carries provisioning files; they will be overwritten"
fi

if [ "$SKIP_WIFI" -eq 0 ] && [ -z "$WIFI_SSID" ] && [ -t 0 ]; then
  read -r -p "WiFi SSID (leave empty for Ethernet): " WIFI_SSID
fi
if [ "$SKIP_WIFI" -eq 0 ] && [ -n "$WIFI_SSID" ] && [ -z "$WIFI_PASSWORD" ]; then
  if [ -t 0 ]; then
    read -r -s -p "WiFi password for ${WIFI_SSID}: " WIFI_PASSWORD
    echo
  fi
  [ -n "$WIFI_PASSWORD" ] || die "WiFi password is required when an SSID is set"
fi
if [ -z "$PI_PASSWORD" ]; then
  if [ -t 0 ]; then
    read -r -s -p "Login password for ${PI_USER} (empty = generate): " PI_PASSWORD
    echo
  fi
  if [ -z "$PI_PASSWORD" ]; then
    PI_PASSWORD="$(openssl rand -base64 12 | tr -d '/+=' | cut -c1-14)"
    GENERATED_PASSWORD=1
  fi
fi
if [ -z "$MQTT_PASSWORD" ] && [ -t 0 ]; then
  read -r -s -p "MQTT password (empty = no password): " MQTT_PASSWORD
  echo
fi
if [ -z "$PI_USER" ] || [[ ! "$PI_USER" =~ ^[a-z][a-z0-9-]*$ ]]; then
  die "pi user must start with a lowercase letter and contain only lowercase letters, digits or hyphens"
fi

log "Rendering the Domogotchi configuration (${DISPLAY_MODEL})"
PROV_OUTPUT="$WORKDIR/provision.yaml" \
PROV_DEVICE_ID="$DEVICE_ID" PROV_DEVICE_NAME="$DEVICE_NAME" \
PROV_LANGUAGE="$LANGUAGE" PROV_CHARACTER="$CHARACTER" \
PROV_DEFAULT_MODE="$DEFAULT_MODE" \
PROV_TIMEZONE="$TIMEZONE" PROV_DISPLAY_MODEL="$DISPLAY_MODEL" \
PROV_ORIENTATION="$ORIENTATION" PROV_MQTT_HOST="$MQTT_HOST" \
PROV_MQTT_PORT="$MQTT_PORT" PROV_MQTT_USERNAME="$MQTT_USERNAME" \
PROV_HOME_MODE="$HOME_MODE" \
python3 "$ROOT/scripts/render_provision_config.py" >/dev/null \
  || die "could not render the configuration"

log "Writing credentials and network configuration"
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
# Generated by scripts/provision-image.sh; keep this file private.
DOMOGOTCHI_MQTT_USERNAME=${MQTT_USERNAME}
DOMOGOTCHI_MQTT_PASSWORD=${MQTT_PASSWORD}
EOF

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
if { [ "$SKIP_WIFI" -eq 0 ] && [ -n "$WIFI_SSID" ]; } || [ -n "$NETCFG_USB" ]; then
  log "Rendering the cloud-init network-config"
  NETCFG_OUTPUT="$WORKDIR/network-config" \
  NETCFG_WIFI_SSID="$([ "$SKIP_WIFI" -eq 0 ] && printf '%s' "$WIFI_SSID")" \
  NETCFG_WIFI_PASSWORD="$WIFI_PASSWORD" NETCFG_WIFI_COUNTRY="$WIFI_COUNTRY" \
  NETCFG_USB_ADDRESS="$NETCFG_USB" \
  python3 "$ROOT/scripts/render_network_config.py" || die "invalid network settings"
fi

log "Writing the boot partition"
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/provision.env" ::/domogotchi-provision.env
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/provision.yaml" ::/domogotchi-provision.yaml
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/secrets.env" ::/domogotchi-secrets.env
if [ -f "$WORKDIR/userconf.txt" ]; then
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/userconf.txt" ::/userconf.txt
fi
if [ "$SSH_ENABLED" -eq 1 ]; then mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/ssh" ::/ssh; fi
if [ -f "$WORKDIR/network-config" ]; then
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/network-config" ::/network-config
fi
if [ -f "$WORKDIR/wpa_supplicant.conf" ]; then
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/wpa_supplicant.conf" ::/wpa_supplicant.conf
fi

if [ "$USB_GADGET" -eq 1 ]; then
  if ! grep -qF "systemd.run=${BOOT_PATH}/domogotchi-firstboot.sh" <(mtype -i "$WORKDIR/boot.img" ::/cmdline.txt 2>/dev/null); then
    warn "cmdline.txt does not run the first-boot hook from ${BOOT_PATH}; check --boot-path"
  fi
  log "Enabling USB gadget Ethernet in config.txt"
  mcopy -o -i "$WORKDIR/boot.img" ::/config.txt "$WORKDIR/config.txt"
  "$ROOT/scripts/enable-usb-gadget-boot.sh" "$WORKDIR/config.txt" "$WORKDIR/cmdline.txt.gadget"
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/config.txt" ::/config.txt
  mcopy -o -i "$WORKDIR/boot.img" ::/cmdline.txt "$WORKDIR/cmdline.txt"
  CMDLINE="$(tr -d '\n' < "$WORKDIR/cmdline.txt")"
  if [[ "$CMDLINE" != *"g_ether"* ]]; then
    printf '%s %s\n' "$CMDLINE" "$(cat "$WORKDIR/cmdline.txt.gadget")" > "$WORKDIR/cmdline.txt"
    mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/cmdline.txt" ::/cmdline.txt
  fi
fi
if [ -n "$RTC_CHIP" ]; then
  log "Enabling I2C RTC (${RTC_CHIP})"
  mcopy -o -i "$WORKDIR/boot.img" ::/config.txt "$WORKDIR/config.txt"
  "$ROOT/scripts/enable-rtc-config.sh" "$WORKDIR/config.txt" "$RTC_CHIP"
  mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/config.txt" ::/config.txt
fi

# The marker that lets first boot run (it refuses without it).
: > "$WORKDIR/provisioned"
mcopy -o -i "$WORKDIR/boot.img" "$WORKDIR/provisioned" ::/domogotchi-provisioned

log "Writing the boot partition back into the image"
dd if="$WORKDIR/boot.img" of="$BASE_IMG" bs=512 seek="$BOOT_START" conv=notrunc status=none
if [ "$BASE_IMG" != "$IMAGE" ]; then
  mv "$BASE_IMG" "$IMAGE"
fi

log "Checking the boot partition contents"
mdir -i "$WORKDIR/boot.img" ::/ | tee "$WORKDIR/boot-listing.txt" >/dev/null
for entry in domogotchi-provisioned domogotchi-provision.env domogotchi-provision.yaml \
  domogotchi-secrets.env domogotchi-firstboot.sh; do
  if ! grep -qF "$entry" "$WORKDIR/boot-listing.txt"; then
    die "expected ${entry} is missing from the provisioned boot partition"
  fi
done
if ! mtype -i "$WORKDIR/boot.img" ::/domogotchi-provision.yaml 2>/dev/null | grep -qF "model: \"${DISPLAY_MODEL}\""; then
  die "the provisioned config does not select ${DISPLAY_MODEL}"
fi

log "Image provisioned: ${IMAGE}"
if [ "${GENERATED_PASSWORD:-0}" = "1" ]; then
  warn "Generated login password for ${PI_USER} was written to the image but is NOT printed here."
  warn "To recover it, mount the boot partition and read ::/userconf.txt, or reset it on the device with 'passwd'."
fi
cat <<EOF

Write it to an SD card (replace /dev/sdX):
  sudo dd if='${IMAGE}' of=/dev/sdX bs=4M conv=fsync status=progress
  sync

On first boot it configures Wi-Fi, loads the container image, installs the host
scripts and reboots into the service. Then:
  ssh ${PI_USER}@${TARGET_HOSTNAME}.local
  journalctl -u domogotchi-docker -f

The Wi-Fi/MQTT/login files on the boot partition are deleted once provisioning
succeeds. Display model: ${DISPLAY_MODEL} (verify with 'domogotchi display-test').
EOF
