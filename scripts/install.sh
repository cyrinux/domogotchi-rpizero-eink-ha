#!/usr/bin/env bash
# Idempotent Domogotchi installer for Raspberry Pi OS Lite (32-bit).
#
# Usage: sudo ./scripts/install.sh [--enable-i2c] [--skip-apt] [--no-start]
#        sudo ./scripts/install.sh --docker [--container-tar PATH] [--image REF]
#                                  [--tag TAG] [--no-start]
#
# Native mode (default) creates a dedicated non-root service account, installs
# the app in /opt/domogotchi, configuration in /etc/domogotchi, state/logs in
# /var/lib and /var/log, enables SPI (and optionally I2C), and installs an
# enabled systemd service.
#
# --docker mode installs the HOST side of the container payload: docker.io,
# the hardware groups, /etc/domogotchi and /var/lib/domogotchi, SPI/I2C in
# config.txt, the container unit and the update timer.  The application image
# comes from a tarball on the boot partition when one is given (--container-tar,
# what the SD image ships), otherwise it is pulled.
#
# Both modes can be safely re-run to upgrade.

set -euo pipefail

APP_USER="domogotchi"
APP_DIR="/opt/domogotchi"
CONFIG_DIR="/etc/domogotchi"
STATE_DIR="/var/lib/domogotchi"
LOG_DIR="/var/log/domogotchi"
SYSTEMD_DIR="/etc/systemd/system"
SERVICE_NAME="domogotchi"
SERVICE_FILE="${SYSTEMD_DIR}/${SERVICE_NAME}.service"
CONTAINER_SERVICE_NAME="domogotchi-docker"
CONTAINER_SERVICE_FILE="${SYSTEMD_DIR}/${CONTAINER_SERVICE_NAME}.service"
UPDATE_BIN="/usr/local/bin/domogotchi-update"
# The image/container account uses uid/gid 997 so the container can read
# /var/lib/domogotchi and write /run/domogotchi without matching host ids.
CONTAINER_UID="${DOMOGOTCHI_CONTAINER_UID:-997}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

ENABLE_I2C=0
SKIP_APT=0
NO_START=0
MODE=native
CONTAINER_TAR=""
IMAGE="${DOMOGOTCHI_IMAGE:-domogotchi}"
TAG="${DOMOGOTCHI_TAG:-latest}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --enable-i2c) ENABLE_I2C=1; shift ;;
    --skip-apt) SKIP_APT=1; shift ;;
    --no-start) NO_START=1; shift ;;
    --docker) MODE=docker; shift ;;
    --container-tar) CONTAINER_TAR="$2"; shift 2 ;;
    --image) IMAGE="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    -h|--help)
      cat <<'EOF'
Domogotchi installer

Native install (default):
  --enable-i2c   enable the ARM I2C bus (for optional INA219 UPS HATs)
  --skip-apt     do not run apt-get (dependencies must already be installed)

Container install:
  --docker       install the host side and run the app as a container
  --container-tar PATH
                 docker save tarball to load (e.g. from the boot partition);
                 if absent or missing, the image is pulled instead
  --image REF    image repository (default domogotchi)
  --tag TAG      image tag (default latest; releases use vX.Y.Z)

Common:
  --no-start     install and enable the service but do not start/restart it
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run as root: sudo ./scripts/install.sh" >&2
  exit 1
fi

log() { printf '\033[1;36m[domogotchi]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[domogotchi]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[domogotchi]\033[0m %s\n' "$*" >&2; exit 1; }

if [ "$(uname -m)" != "armv6l" ] && [ "$(uname -m)" != "armv7l" ] && [ "$(uname -m)" != "aarch64" ]; then
  warn "This installer targets Raspberry Pi OS; continuing on $(uname -m) for development."
fi
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  log "Operating system: ${PRETTY_NAME:-unknown}"
fi
log "Install mode: ${MODE}"

# ---------------------------------------------------------------------------
# Shared host setup: packages, account/groups, SPI/I2C, config, state
# ---------------------------------------------------------------------------

install_packages() {
  if [ "$SKIP_APT" -eq 0 ]; then
    if ! command -v apt-get >/dev/null 2>&1; then
      die "apt-get is required on Raspberry Pi OS. Use --skip-apt only if dependencies are already installed."
    fi
  fi
  log "Installing system dependencies"
  if [ "$MODE" = native ]; then
    apt-get update -qq
    apt-get install -y --no-install-recommends \
      python3 python3-venv python3-pip python3-pil python3-yaml \
      python3-spidev python3-gpiozero ca-certificates
    # lgpio is the gpiozero backend on Bookworm/Trixie and rpi-lgpio is the
    # shim that makes gpiozero resolve to it. Neither Raspbian nor Debian ships
    # them: they come from Raspberry Pi's own archive, which Raspberry Pi OS
    # normally has configured. Without lgpio gpiozero cannot drive the panel,
    # so this is not optional.
    install_lgpio() {
      local package
      for package in python3-lgpio python3-rpi-lgpio; do
        if apt-get install -y --no-install-recommends "$package"; then
          continue
        fi
        warn "${package} is not in the configured sources; enabling Raspberry Pi's archive"
        install -d -m 0755 /etc/apt/sources.list.d
        if [ ! -f /etc/apt/sources.list.d/raspi.list ] \
           && [ ! -f /etc/apt/sources.list.d/raspi.sources ]; then
          # shellcheck disable=SC1091
          printf 'deb [trusted=yes] http://archive.raspberrypi.com/debian %s main\n' \
            "$( . /etc/os-release && printf '%s' "${VERSION_CODENAME:-bookworm}")" \
            > /etc/apt/sources.list.d/domogotchi-raspi.list
          apt-get update -qq
        fi
        apt-get install -y --no-install-recommends "$package" || \
          die "cannot install ${package}; gpiozero needs an lgpio pin factory for the panel. Enable Raspberry Pi's archive (archive.raspberrypi.com) and re-run."
      done
    }
    install_lgpio
    # RPi.GPIO is optional (buttons/gpiozero backend); do not fail the whole
    # install if the package name is unavailable on a future Raspberry Pi OS.
    apt-get install -y --no-install-recommends python3-rpi.gpio || \
      warn "python3-rpi.gpio is unavailable; GPIO buttons may be disabled."
    if apt-cache show python3-paho-mqtt >/dev/null 2>&1; then
      apt-get install -y --no-install-recommends python3-paho-mqtt
    fi
  else
    apt-get update -qq
    apt-get install -y --no-install-recommends docker.io ca-certificates
  fi
}

setup_groups_and_dirs() {
  log "Creating dedicated groups and directories"
  if ! getent group gpio >/dev/null 2>&1; then groupadd --system gpio; fi
  if ! getent group spi >/dev/null 2>&1; then groupadd --system spi; fi
  if ! getent group i2c >/dev/null 2>&1; then groupadd --system i2c; fi
  install -d -m 0755 "$CONFIG_DIR"
  if [ "$MODE" = native ]; then
    if ! id -u "$APP_USER" >/dev/null 2>&1; then
      useradd --system --home-dir "$STATE_DIR" --create-home \
        --shell "$(command -v nologin || echo /bin/false)" "$APP_USER"
    fi
    usermod -aG gpio,spi,i2c "$APP_USER"
    install -d -o "$APP_USER" -g "$APP_USER" -m 0750 "$STATE_DIR" "$LOG_DIR"
  else
    # The container runs as uid/gid 997; the host directory must be writable
    # by that numeric id (it does not exist as a host user).
    if ! getent group "$CONTAINER_UID" >/dev/null 2>&1; then
      groupadd --system --gid "$CONTAINER_UID" domogotchi-container
    fi
    install -d -m 0750 "$STATE_DIR"
    # chown only matters on a real host account; tolerate exotic filesystems.
    if ! chown "$CONTAINER_UID:$CONTAINER_UID" "$STATE_DIR" 2>/dev/null; then
      warn "could not chown ${STATE_DIR} to ${CONTAINER_UID}; the container may not write runtime state"
    fi
  fi
}

enable_buses() {
  log "Enabling the SPI bus"
  BOOT_CONFIG=""
  for candidate in /boot/firmware/config.txt /boot/config.txt; do
    if [ -f "$candidate" ]; then BOOT_CONFIG="$candidate"; break; fi
  done
  if [ -n "$BOOT_CONFIG" ]; then
    if [ ! -f "${BOOT_CONFIG}.domogotchi.bak" ]; then
      cp -a "$BOOT_CONFIG" "${BOOT_CONFIG}.domogotchi.bak"
    fi
    if grep -qE '^[[:space:]]*dtparam=spi=on' "$BOOT_CONFIG"; then
      log "SPI already enabled in ${BOOT_CONFIG}"
    elif grep -qE '^[[:space:]]*dtparam=spi=off' "$BOOT_CONFIG"; then
      sed -i 's/^[[:space:]]*dtparam=spi=off/dtparam=spi=on/' "$BOOT_CONFIG"
      log "SPI enabled in ${BOOT_CONFIG} (reboot required)"
    else
      printf '\n# Domogotchi: Waveshare e-paper display\ndtparam=spi=on\n' >> "$BOOT_CONFIG"
      log "SPI enabled in ${BOOT_CONFIG} (reboot required)"
    fi
    if [ "$ENABLE_I2C" -eq 1 ] || [ "$MODE" = docker ]; then
      # The container unit passes /dev/i2c-1 (PiSugar/INA219); enabling the bus
      # unconditionally in container mode keeps the device list valid.
      if ! grep -qE '^[[:space:]]*dtparam=i2c_arm=on' "$BOOT_CONFIG"; then
        printf 'dtparam=i2c_arm=on\n' >> "$BOOT_CONFIG"
        log "I2C enabled in ${BOOT_CONFIG} (reboot required)"
      fi
    fi
  else
    warn "No Raspberry Pi config.txt found; enable SPI manually (raspi-config)."
  fi
}

install_config_files() {
  log "Installing configuration in ${CONFIG_DIR}"
  install -d -m 0755 "$CONFIG_DIR"
  if [ "$MODE" = native ]; then
    if [ ! -f "${CONFIG_DIR}/config.yaml" ]; then
      install -m 0640 -o root -g "$APP_USER" "${REPO_DIR}/examples/config.yaml" "${CONFIG_DIR}/config.yaml"
      log "Created ${CONFIG_DIR}/config.yaml from the example; edit it before starting."
    else
      chown root:"$APP_USER" "${CONFIG_DIR}/config.yaml"
      chmod 0640 "${CONFIG_DIR}/config.yaml"
      log "Keeping existing ${CONFIG_DIR}/config.yaml"
    fi
    if [ ! -f "${CONFIG_DIR}/secrets.env" ]; then
      install -m 0640 -o root -g "$APP_USER" /dev/null "${CONFIG_DIR}/secrets.env"
      log "Created ${CONFIG_DIR}/secrets.env (mode 0640). Put MQTT credentials there."
    fi
  else
    if [ ! -f "${CONFIG_DIR}/config.yaml" ]; then
      install -m 0644 -o root -g root "${REPO_DIR}/examples/config.yaml" "${CONFIG_DIR}/config.yaml"
      log "Created ${CONFIG_DIR}/config.yaml from the example; edit it before starting."
    else
      log "Keeping existing ${CONFIG_DIR}/config.yaml"
    fi
    # The container runs as uid ${CONTAINER_UID} and only needs to READ its
    # config/secrets (mounted :ro), so ownership stays root and the mode must
    # not rely on a group match inside the container.
    if ! chown root:root "${CONFIG_DIR}/config.yaml" 2>/dev/null; then
      warn "could not chown ${CONFIG_DIR}/config.yaml"
    fi
    if [ ! -f "${CONFIG_DIR}/secrets.env" ]; then
      install -m 0640 -o root -g root /dev/null "${CONFIG_DIR}/secrets.env"
      log "Created ${CONFIG_DIR}/secrets.env (mode 0640). Put MQTT credentials there."
    fi
    cat > "${CONFIG_DIR}/container.env" <<EOF
# Domogotchi container reference (read by the systemd unit and the updater).
IMAGE=${IMAGE}
TAG=${TAG}
EOF
    chmod 0644 "${CONFIG_DIR}/container.env"
    log "Wrote ${CONFIG_DIR}/container.env (IMAGE=${IMAGE} TAG=${TAG})"
  fi
}

enable_unit() {
  local unit="$1" wants="$2"
  if [ "${DOMOGOTCHI_OFFLINE:-0}" = "1" ]; then
    # Building an image in a chroot has no running systemd; enable the unit by
    # creating the target symlink directly.
    install -d -m 0755 "${SYSTEMD_DIR}/${wants}.wants"
    ln -sf "../${unit}" "${SYSTEMD_DIR}/${wants}.wants/${unit}"
    log "Enabled ${unit} for offline image build."
  else
    systemctl daemon-reload
    systemctl enable "$unit" >/dev/null
  fi
}

# ---------------------------------------------------------------------------
# Native mode
# ---------------------------------------------------------------------------

install_native_payload() {
  log "Installing application files into ${APP_DIR}"
  install -d -m 0755 "$APP_DIR"
  tar \
    --exclude='.git' --exclude='.venv*' --exclude='.uv-python' --exclude='.uv-cache' --exclude='__pycache__' \
    --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.tmp-research' \
    --exclude='simulator-frames' --exclude='preview' --exclude='tests' \
    --exclude='build' --exclude='dist' --exclude='.serena' \
    -C "$REPO_DIR" -cf - . | tar -C "$APP_DIR" -xf -

  log "Preparing the Python virtual environment"
  if [ ! -x "${APP_DIR}/venv/bin/python" ]; then
    python3 -m venv --system-site-packages "${APP_DIR}/venv"
  else
    log "Reusing existing virtual environment"
  fi
  "${APP_DIR}/venv/bin/python" -m pip install --upgrade --quiet pip setuptools wheel

  # Pillow, PyYAML and Paho are available as Debian packages on Raspberry Pi OS.
  # Using --no-deps avoids compiling native wheels on the original ARMv6 Zero.
  if ! "${APP_DIR}/venv/bin/python" -c 'import PIL' >/dev/null 2>&1; then
    if [ "$SKIP_APT" -eq 0 ]; then apt-get install -y --no-install-recommends python3-pil; fi
  fi
  if ! "${APP_DIR}/venv/bin/python" -c 'import yaml' >/dev/null 2>&1; then
    if [ "$SKIP_APT" -eq 0 ]; then apt-get install -y --no-install-recommends python3-yaml; fi
  fi
  if ! "${APP_DIR}/venv/bin/python" -c 'import paho.mqtt.client' >/dev/null 2>&1; then
    "${APP_DIR}/venv/bin/python" -m pip install --quiet 'paho-mqtt>=2.0,<3'
  fi
  "${APP_DIR}/venv/bin/python" -m pip install --quiet --no-deps "$APP_DIR"

  if ! "${APP_DIR}/venv/bin/python" -c 'import PIL, yaml, paho.mqtt.client' >/dev/null 2>&1; then
    die "Python dependencies are incomplete. Re-run without --skip-apt or install Pillow/PyYAML/paho-mqtt."
  fi

  log "Installing systemd service"
  install -m 0644 -o root -g root "${REPO_DIR}/systemd/domogotchi.service" "$SERVICE_FILE"
  # A previous --docker install may have left the container unit enabled.
  disable_container_units
  enable_unit "${SERVICE_NAME}.service" multi-user.target
  if [ "$NO_START" -eq 0 ] && [ "${DOMOGOTCHI_OFFLINE:-0}" != "1" ]; then
    systemctl restart "$SERVICE_NAME"
    log "Service started. Check logs with: journalctl -u ${SERVICE_NAME} -f"
  else
    log "Service enabled but not started."
  fi
}

# ---------------------------------------------------------------------------
# Container mode
# ---------------------------------------------------------------------------

container_group_args() {
  local args=()
  local group
  for group in gpio spi i2c; do
    if getent group "$group" >/dev/null 2>&1; then
      args+=(--group-add "$(getent group "$group" | cut -d: -f3)")
    fi
  done
  printf '%s' "${args[*]}"
}

configure_docker_daemon() {
  # Docker's default bridge needs iptables; with `--network host` the app does
  # not use it.  Keep the daemon default (containers from other projects may
  # need it) and only warn if it cannot start.
  if command -v systemctl >/dev/null 2>&1 && [ "${DOMOGOTCHI_OFFLINE:-0}" != "1" ]; then
    systemctl enable docker >/dev/null 2>&1 || warn "could not enable docker.service"
    systemctl start docker >/dev/null 2>&1 || warn "docker.service did not start; check journalctl -u docker"
  fi
}

load_or_pull_image() {
  local ref="${IMAGE}:${TAG}"
  if [ -n "$CONTAINER_TAR" ] && [ -f "$CONTAINER_TAR" ]; then
    log "Loading ${CONTAINER_TAR}"
    docker load --input "$CONTAINER_TAR" >/dev/null
    # The tarball already carries IMAGE:TAG; keep container.env consistent.
    if ! docker image inspect "$ref" >/dev/null 2>&1; then
      warn "loaded image does not match ${ref}; set IMAGE/TAG in ${CONFIG_DIR}/container.env"
    fi
  else
    if [ -n "$CONTAINER_TAR" ]; then
      warn "container tarball ${CONTAINER_TAR} not found; pulling instead"
    fi
    log "Pulling ${ref} (this can take a while on a Pi Zero)"
    docker pull "$ref" || die "could not pull ${ref}"
  fi
}

install_container_payload() {
  # The container image ships everything; the host only needs the scripts and
  # units that orchestrate it.
  log "Installing host scripts and units for the container payload"
  install -m 0755 "${REPO_DIR}/scripts/domogotchi-update" "$UPDATE_BIN"
  install -m 0644 -o root -g root "${REPO_DIR}/systemd/${CONTAINER_SERVICE_NAME}.service" "$CONTAINER_SERVICE_FILE"
  install -m 0644 -o root -g root "${REPO_DIR}/systemd/domogotchi-update.service" "${SYSTEMD_DIR}/domogotchi-update.service"
  install -m 0644 -o root -g root "${REPO_DIR}/systemd/domogotchi-update.timer" "${SYSTEMD_DIR}/domogotchi-update.timer"

  # Render the run contract with the groups that actually exist on this host.
  local groups
  groups="$(container_group_args)"
  if [ -n "$groups" ]; then
    sed -i "s|--group-add 997 --group-add 998 --group-add 999|${groups}|" "$CONTAINER_SERVICE_FILE"
  fi
  # Match the container user to the host state directory owner.
  sed -i "s|--user 997:997|--user ${CONTAINER_UID}:${CONTAINER_UID}|" "$CONTAINER_SERVICE_FILE"

  disable_native_unit
  enable_unit "${CONTAINER_SERVICE_NAME}.service" multi-user.target
  if [ "${DOMOGOTCHI_OFFLINE:-0}" != "1" ]; then
    systemctl daemon-reload
    enable_unit "domogotchi-update.timer" timers.target
    systemctl restart "domogotchi-update.timer"
    if [ "$NO_START" -eq 0 ]; then
      systemctl restart "$CONTAINER_SERVICE_NAME"
      log "Container service started. Check logs with: journalctl -u ${CONTAINER_SERVICE_NAME} -f"
    else
      log "Container service enabled but not started."
    fi
  else
    enable_unit "domogotchi-update.timer" timers.target
  fi
}

disable_native_unit() {
  if [ -f "$SERVICE_FILE" ]; then
    if [ "${DOMOGOTCHI_OFFLINE:-0}" != "1" ] && command -v systemctl >/dev/null 2>&1; then
      systemctl stop "$SERVICE_NAME" >/dev/null 2>&1 || true
      systemctl disable "$SERVICE_NAME" >/dev/null 2>&1 || true
    fi
    rm -f "$SERVICE_FILE"
    log "Removed the native ${SERVICE_NAME}.service (container mode)"
  fi
}

disable_container_units() {
  if [ -f "$CONTAINER_SERVICE_FILE" ] || [ -f "${SYSTEMD_DIR}/domogotchi-update.timer" ]; then
    if [ "${DOMOGOTCHI_OFFLINE:-0}" != "1" ] && command -v systemctl >/dev/null 2>&1; then
      systemctl stop "$CONTAINER_SERVICE_NAME" >/dev/null 2>&1 || true
      systemctl disable "$CONTAINER_SERVICE_NAME" >/dev/null 2>&1 || true
      systemctl disable --now domogotchi-update.timer >/dev/null 2>&1 || true
    fi
    rm -f "$CONTAINER_SERVICE_FILE" "${SYSTEMD_DIR}/domogotchi-update.service" \
      "${SYSTEMD_DIR}/domogotchi-update.timer"
    log "Removed the container units (native mode)"
  fi
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if [ "$SKIP_APT" -eq 0 ]; then
  install_packages
fi
setup_groups_and_dirs
enable_buses
install_config_files

if [ "$MODE" = native ]; then
  install_native_payload
  cat <<EOF

Next steps:
  1. Edit ${CONFIG_DIR}/config.yaml (device id, MQTT broker, display model).
  2. Put MQTT credentials in ${CONFIG_DIR}/secrets.env or use a password file.
  3. Validate:  ${APP_DIR}/venv/bin/domogotchi validate-config --config ${CONFIG_DIR}/config.yaml
  4. Diagnose:  ${APP_DIR}/venv/bin/domogotchi doctor --config ${CONFIG_DIR}/config.yaml
  5. Reboot once if SPI was just enabled:  sudo reboot

The service runs as ${APP_USER}, not root, with only gpio/spi/i2c groups.
EOF
else
  if ! command -v docker >/dev/null 2>&1; then
    die "docker is not installed (apt install docker.io, or re-run without --skip-apt)"
  fi
  configure_docker_daemon
  load_or_pull_image
  install_container_payload
  cat <<EOF

Next steps:
  1. Edit ${CONFIG_DIR}/config.yaml (device id, MQTT broker, display model).
  2. Put MQTT credentials in ${CONFIG_DIR}/secrets.env.
  3. Validate inside the image:
       docker run --rm --network none -v ${CONFIG_DIR}:/etc/domogotchi:ro \\
         --entrypoint domogotchi ${IMAGE}:${TAG} validate-config --config /etc/domogotchi/config.yaml
  4. Reboot once if SPI/I2C was just enabled:  sudo reboot

The application runs as container ${IMAGE}:${TAG} (uid ${CONTAINER_UID}), with
host networking and only the GPIO/SPI/I2C devices. Update it with:
  sudo ${UPDATE_BIN}          (also runs daily via domogotchi-update.timer)
EOF
fi
