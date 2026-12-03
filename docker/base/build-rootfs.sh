#!/usr/bin/env bash
# Build the Domogotchi base image: a minimal, credential-free Raspbian trixie
# armhf rootfs for the Raspberry Pi Zero W (ARMv6).
#
# Why not an off-the-shelf base:
#   * Debian armhf (arm/v7) and the official `python` images need ARMv7 and
#     crash with SIGILL on the ARMv6 Zero W;
#   * balena base images are no longer maintained;
#   * Raspberry Pi OS itself is armhf but built for armv6l, which is exactly
#     the package set `scripts/install.sh` already relies on.
#
# This is the ONLY build step that needs root, mmdebstrap and qemu
# (binfmt_misc registered): it imports the rootfs as `domogotchi-base:<date>`.
# It is rebuilt monthly by CI, not on every push, because pulling it on the
# device is the expensive part of an update.
#
# Usage:
#   sudo ./docker/base/build-rootfs.sh [--output PATH] [--mirror URL]
#                                     [--suite trixie] [--skip-apt]
#
# Environment:
#   DOMOGOTCHI_BASE_DATE   tag suffix (default: today, YYYY-MM-DD)
#   DOMOGOTCHI_RASPIAN_MIRROR  Raspbian suite URL (default: below)
#   DOMOGOTCHI_DEBIAN_MIRROR   Debian pool URL (default: deb.debian.org)
#
# Output: docker/base/domogotchi-base-<date>.tar (imported with
# `docker import ... domogotchi-base:<date>` / see `--output -`).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SUITE="${DOMOGOTCHI_SUITE:-trixie}"
ARCH="armhf"
# Raspbian carries the Raspberry Pi kernels/firmware and the armv6-tuned
# packages; Debian's pool supplies everything Raspbian does not ship.
# The public archive at raspbian.raspberrypi.com is the default; the
# archive.raspbian.org fallback no longer serves current suites (checked
# 2026-12-02).  Override the keyring if your mirror needs one.
RASPIAN_MIRROR="${DOMOGOTCHI_RASPIAN_MIRROR:-https://raspbian.raspberrypi.com/raspbian/}"
DEBIAN_MIRROR="${DOMOGOTCHI_DEBIAN_MIRROR:-https://deb.debian.org/debian}"
RASPIAN_KEYRING="${DOMOGOTCHI_RASPIAN_KEYRING:-}"
OUTPUT=""
SKIP_APT=0
DATE="${DOMOGOTCHI_BASE_DATE:-$(date -u +%Y-%m-%d)}"

# The same runtime dependency set scripts/install.sh installs on the host, so
# the container and the native install behave identically.
PACKAGES=(
  python3 python3-pil python3-yaml python3-spidev python3-gpiozero
  python3-lgpio python3-rpi-lgpio python3-paho-mqtt python3-smbus2
  ca-certificates tzdata
)

log() { printf '\033[1;36m[base]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[base]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[base]\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Build the Domogotchi Raspbian trixie armhf base image.

Options:
  --output PATH          rootfs tar output (default docker/base/domogotchi-base-DATE.tar)
  --mirror URL           Raspbian suite mirror
  --suite NAME           Raspbian suite (default trixie)
  --skip-apt             reuse an existing rootfs dir instead of mmdebstrap
  --date YYYY-MM-DD      tag suffix (default today, UTC)
  -h, --help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --output) OUTPUT="$2"; shift 2 ;;
    --mirror) RASPIAN_MIRROR="$2"; shift 2 ;;
    --suite) SUITE="$2"; shift 2 ;;
    --skip-apt) SKIP_APT=1; shift ;;
    --date) DATE="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  die "mmdebstrap needs root (and binfmt_misc registered for armhf)"
fi
for tool in mmdebstrap tar; do
  command -v "$tool" >/dev/null 2>&1 || die "required tool missing: $tool"
done
MMDEBSTRAP_ARGS=()
if [ -n "$RASPIAN_KEYRING" ]; then
  [ -s "$RASPIAN_KEYRING" ] || die "missing Raspbian keyring: ${RASPIAN_KEYRING}"
  MMDEBSTRAP_ARGS+=(--keyring="$RASPIAN_KEYRING")
else
  # The official Raspberry Pi mirror is not covered by the Debian keyring;
  # trust it explicitly for this build (the rootfs is only built in CI).
  MMDEBSTRAP_ARGS+=(--keyring=/usr/share/keyrings/debian-archive-keyring.gpg)
  warn "no Raspbian keyring given; apt will use [trusted=yes] for ${RASPIAN_MIRROR}"
fi
# mmdebstrap runs the target's maintainer scripts under qemu; without the
# armhf binfmt handler every package postinst fails with "Exec format error".
if ! grep -qs '^enabled' /proc/sys/fs/binfmt_misc/qemu-arm; then
  warn "qemu-arm binfmt_misc does not appear to be registered; package postinstalls will fail"
fi

if [ -z "$OUTPUT" ]; then
  mkdir -p "${ROOT}/docker/base"
  OUTPUT="${ROOT}/docker/base/domogotchi-base-${DATE}.tar"
fi

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/domogotchi-base.XXXXXX")"
ROOTFS="${WORKDIR}/rootfs"
cleanup() { rm -rf "$WORKDIR"; }
trap cleanup EXIT

if [ "$SKIP_APT" -eq 0 ]; then
  install -d -m 0755 "$ROOTFS"
  log "mmdebstrap ${SUITE}/${ARCH} from ${RASPIAN_MIRROR}"
  mmdebstrap \
    --variant=minbase \
    --architectures="$ARCH" \
    --components="main contrib non-free non-free-firmware" \
    --include="$(IFS=,; printf '%s' "${PACKAGES[*]}")" \
    "${MMDEBSTRAP_ARGS[@]}" \
    --chrooted-customize-hook='install -d -m 0755 /opt/domogotchi /etc/domogotchi /var/lib/domogotchi /run/domogotchi' \
    "$SUITE" "$ROOTFS" "$RASPIAN_MIRROR"
fi

# Debian packages Raspbian does not carry (e.g. python3-paho-mqtt on some
# suites) are installed from the Debian pool in a second pass.
for package in "${PACKAGES[@]}"; do
  if ! chroot "$ROOTFS" dpkg -s "$package" >/dev/null 2>&1; then
    log "installing ${package} from Debian ${SUITE}"
    printf 'deb [trusted=yes] %s %s main\n' "$DEBIAN_MIRROR" "$SUITE" > "$ROOTFS/etc/apt/sources.list.d/domogotchi-debian.list"
    chroot "$ROOTFS" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
      apt-get update -qq >&2
    chroot "$ROOTFS" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
      apt-get install -y -qq "$package" >&2 || die "could not install ${package}"
    rm -f "$ROOTFS/etc/apt/sources.list.d/domogotchi-debian.list"
  fi
done

# Keep the image small: no apt lists/caches, no docs, no stale logs.
log "cleaning the rootfs"
chroot "$ROOTFS" rm -rf /var/lib/apt/lists/* /var/cache/apt/* /usr/share/doc/* /var/log/* 2>/dev/null || true

log "archiving ${ROOTFS} -> ${OUTPUT}"
tar -C "$ROOTFS" --numeric-owner -cf "$OUTPUT" .
log "done: ${OUTPUT}"
cat <<EOF

Import it as the base image (platform linux/arm/v6):
  docker import --platform linux/arm/v6 '${OUTPUT}' domogotchi-base:${DATE}
or let docker/Dockerfile build it through docker/base/Dockerfile.

On the device, pull/load it and the application image only; the base image is
rebuilt monthly, not on every push.
EOF
