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
# The public archive at raspbian.raspberrypi.com is the default. Plain HTTP is
# deliberate: this is what Raspbian's own sources.list uses, and the host
# refuses HTTPS connections from GitHub runners and from this workstation
# (checked 2026-12-03; HTTP answers 200, HTTPS closes the connection).  The
# suite metadata is verified by apt's InRelease signature, not by TLS.
RASPIAN_MIRROR="${DOMOGOTCHI_RASPIAN_MIRROR:-http://raspbian.raspberrypi.com/raspbian/}"
DEBIAN_MIRROR="${DOMOGOTCHI_DEBIAN_MIRROR:-http://deb.debian.org/debian}"
# lgpio and its gpiozero shim (python3-lgpio, python3-rpi-lgpio) are only in
# Raspberry Pi's own archive, which is where Raspberry Pi OS installs them from;
# neither Raspbian nor Debian trixie ships them (checked 2026-12-03).
RPI_ARCHIVE="${DOMOGOTCHI_RPI_ARCHIVE:-http://archive.raspberrypi.com/debian}"
# Raspbian signs its suites with its own key (0x9165938D90FDDD2E, the Raspbian
# archive key), not Debian's. The key is vendored so builds are reproducible
# and do not depend on fetching it separately.
RASPIAN_KEYRING="${DOMOGOTCHI_RASPIAN_KEYRING:-${ROOT}/docker/base/raspbian-archive-keyring.gpg}"
# Used by the second install pass, which adds the Debian pool and Raspberry
# Pi's archive as signature-verified sources.
DEBIAN_KEYRING="${DOMOGOTCHI_DEBIAN_KEYRING:-/usr/share/keyrings/debian-archive-keyring.gpg}"
RPI_KEYRING="${DOMOGOTCHI_RPI_KEYRING:-${ROOT}/docker/base/raspberrypi-archive-keyring.gpg}"
OUTPUT=""
SKIP_APT=0
DATE="${DOMOGOTCHI_BASE_DATE:-$(date -u +%Y-%m-%d)}"

# The same runtime dependency set scripts/install.sh installs on the host, so
# the container and the native install behave identically.
PACKAGES=(
  python3 python3-pil python3-yaml python3-spidev python3-gpiozero
  python3-paho-mqtt python3-smbus2 ca-certificates tzdata
)
# These are only in Raspberry Pi's archive, not Raspbian/Debian; including them
# in mmdebstrap's apt call would abort ("Unable to locate package"), so they are
# installed in the second pass (see RPI_ARCHIVE).
RPI_PACKAGES=(python3-lgpio python3-rpi-lgpio)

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
for tool in mmdebstrap tar curl gpgv; do
  command -v "$tool" >/dev/null 2>&1 || die "required tool missing: $tool"
done
# Raspbian signs its suites with its own key. mmdebstrap's --keyring and
# --aptopt only configure apt as run by mmdebstrap, which resolves
# Dir::Etc::TrustedParts inside the chroot and ignored the key there, so the
# suite signature is verified with gpgv before the mirror is trusted.
WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/domogotchi-base.XXXXXX")"
ROOTFS="${WORKDIR}/rootfs"
cleanup() { rm -rf "$WORKDIR"; }
trap cleanup EXIT

MMDEBSTRAP_ARGS=()
SETUP_HOOKS=()
MIRROR_ARG="$RASPIAN_MIRROR"
if [ -s "$RASPIAN_KEYRING" ]; then
  # The suite signature is checked here, independently of apt, before apt is
  # allowed to use the mirror (see the gpgv call below). apt itself is given
  # [trusted=yes] because mmdebstrap's temporary apt config resolves
  # Dir::Etc::TrustedParts inside the chroot and did not pick a key up
  # (NO_PUBKEY 9165938D90FDDD2E); the raspbian-archive-keyring package,
  # installed by the build itself, provides the key for later apt runs.
  MIRROR_ARG="deb [trusted=yes] ${RASPIAN_MIRROR} ${SUITE} main contrib non-free rpi firmware"

  # No key is copied into the chroot: /etc/apt/trusted.gpg.d/
  # raspbian-archive-keyring.gpg is a conffile owned by the
  # raspbian-archive-keyring package, and overwriting it makes dpkg prompt
  # ("Y/I/N/O/D/Z") and abort without a TTY, taking apt/apt-utils down
  # ("Sub-process env returned an error code"). The suite is verified below
  # with gpgv instead; the package installs its own key for later apt runs.
  log "verifying ${RASPIAN_MIRROR%/}/dists/${SUITE}/InRelease"
  VERIFY_INRELEASE="${WORKDIR}/InRelease"
  curl -fsSL -o "$VERIFY_INRELEASE" "${RASPIAN_MIRROR%/}/dists/${SUITE}/InRelease" \
    || die "cannot download ${RASPIAN_MIRROR%/}/dists/${SUITE}/InRelease"
  gpgv --keyring "$RASPIAN_KEYRING" "$VERIFY_INRELEASE" >/dev/null 2>&1 \
    || die "Raspbian ${SUITE} InRelease signature does not verify with ${RASPIAN_KEYRING}"
  log "Raspbian ${SUITE} InRelease signature verified with the vendored key"
else
  warn "no Raspbian keyring given; Raspbian apt sources will be [trusted=yes]"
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

if [ "$SKIP_APT" -eq 0 ]; then
  install -d -m 0755 "$ROOTFS"
  log "mmdebstrap ${SUITE}/${ARCH} from ${RASPIAN_MIRROR}"
  mmdebstrap \
    --variant=minbase \
    --architectures="$ARCH" \
    --components="main contrib non-free non-free-firmware" \
    --include="$(IFS=,; printf '%s' "${PACKAGES[*]}")" \
    "${MMDEBSTRAP_ARGS[@]}" "${SETUP_HOOKS[@]}" \
    --chrooted-customize-hook='install -d -m 0755 /opt/domogotchi /etc/domogotchi /var/lib/domogotchi /run/domogotchi' \
    "$SUITE" "$ROOTFS" "$MIRROR_ARG"
fi

# Packages neither Raspbian nor Debian carry are installed in a second pass,
# from the Debian pool and from Raspberry Pi's archive (see RPI_ARCHIVE).
write_extra_sources() {
  # Signature-verified sources: each archive gets its own keyring, so nothing
  # is installed as [trusted=yes].
  local keyring_dir="$ROOTFS/usr/share/keyrings"
  install -d -m 0755 "$keyring_dir"
  [ -s "$RPI_KEYRING" ] || die "missing Raspberry Pi archive keyring: ${RPI_KEYRING}"
  install -m 0644 "$RPI_KEYRING" "$keyring_dir/raspberrypi-archive-keyring.gpg"
  local debian_key=""
  if [ -s "$DEBIAN_KEYRING" ]; then
    install -m 0644 "$DEBIAN_KEYRING" "$keyring_dir/debian-archive-keyring.gpg"
    debian_key="signed-by=/usr/share/keyrings/debian-archive-keyring.gpg"
  fi
  install -d -m 0755 "$ROOTFS/etc/apt/sources.list.d"
  local sources="$ROOTFS/etc/apt/sources.list.d/domogotchi-extra.list"
  : > "$sources"
  # Each line carries its own option list; an empty %s would leave a stray
  # space and apt reports "Malformed entry ... (URI parse)".
  if [ -n "$debian_key" ]; then
    printf 'deb [%s] %s %s main\n' "$debian_key" "$DEBIAN_MIRROR" "$SUITE" >> "$sources"
  else
    printf 'deb %s %s main\n' "$DEBIAN_MIRROR" "$SUITE" >> "$sources"
  fi
  printf 'deb [signed-by=/usr/share/keyrings/raspberrypi-archive-keyring.gpg] %s %s main\n' \
    "$RPI_ARCHIVE" "$SUITE" >> "$sources"
}

missing=()
for package in "${PACKAGES[@]}" "${RPI_PACKAGES[@]}"; do
  if ! chroot "$ROOTFS" dpkg -s "$package" >/dev/null 2>&1; then
    missing+=("$package")
  fi
done
if [ "${#missing[@]}" -gt 0 ]; then
  log "installing from Debian/Raspberry Pi archive: ${missing[*]}"
  write_extra_sources
  chroot "$ROOTFS" /usr/bin/env DEBIAN_FRONTEND=noninteractive apt-get update -qq >&2
  for package in "${missing[@]}"; do
    chroot "$ROOTFS" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
      apt-get install -y -qq "$package" >&2 || die "could not install ${package}"
  done
  rm -f "$ROOTFS/etc/apt/sources.list.d/domogotchi-extra.list"
fi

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
