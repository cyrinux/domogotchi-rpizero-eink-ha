#!/usr/bin/env bash
# Idempotent Domogotchi installer for Raspberry Pi OS Lite (32-bit).
#
# Usage: sudo ./scripts/install.sh [--enable-i2c] [--skip-apt] [--no-start]
#
# The script creates a dedicated non-root service account, installs the app in
# /opt/domogotchi, configuration in /etc/domogotchi, state/logs in /var/lib and
# /var/log, enables SPI (and optionally I2C), and installs an enabled systemd
# service. It can be safely re-run to upgrade the application.

set -euo pipefail

APP_USER="domogotchi"
APP_DIR="/opt/domogotchi"
CONFIG_DIR="/etc/domogotchi"
STATE_DIR="/var/lib/domogotchi"
LOG_DIR="/var/log/domogotchi"
SERVICE_NAME="domogotchi"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

ENABLE_I2C=0
SKIP_APT=0
NO_START=0

for arg in "$@"; do
  case "$arg" in
    --enable-i2c) ENABLE_I2C=1 ;;
    --skip-apt) SKIP_APT=1 ;;
    --no-start) NO_START=1 ;;
    -h|--help)
      cat <<'EOF'
Domogotchi installer

  --enable-i2c   enable the ARM I2C bus (for optional INA219 UPS HATs)
  --skip-apt     do not run apt-get (dependencies must already be installed)
  --no-start     install and enable the service but do not start/restart it
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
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

if [ "$(uname -m)" != "armv6l" ] && [ "$(uname -m)" != "armv7l" ] && [ "$(uname -m)" != "aarch64" ]; then
  warn "This installer targets Raspberry Pi OS; continuing on $(uname -m) for development."
fi
if [ -r /etc/os-release ]; then
  # shellcheck source=/dev/null
  . /etc/os-release
  log "Operating system: ${PRETTY_NAME:-unknown}"
fi

if [ "$SKIP_APT" -eq 0 ]; then
  if ! command -v apt-get >/dev/null 2>&1; then
    echo "apt-get is required on Raspberry Pi OS. Use --skip-apt only if dependencies are already installed." >&2
    exit 1
  fi
  log "Installing system dependencies"
  apt-get update -qq
  apt-get install -y --no-install-recommends \
    python3 python3-venv python3-pip python3-pil python3-yaml \
    python3-spidev python3-gpiozero ca-certificates
  # RPi.GPIO is optional (buttons/gpiozero backend); do not fail the whole
  # install if the package name is unavailable on a future Raspberry Pi OS.
  apt-get install -y --no-install-recommends python3-rpi.gpio || \
    warn "python3-rpi.gpio is unavailable; GPIO buttons may be disabled."
  if apt-cache show python3-paho-mqtt >/dev/null 2>&1; then
    apt-get install -y --no-install-recommends python3-paho-mqtt
  fi
fi

log "Creating dedicated service account ${APP_USER}"
if ! getent group gpio >/dev/null 2>&1; then groupadd --system gpio; fi
if ! getent group spi >/dev/null 2>&1; then groupadd --system spi; fi
if ! getent group i2c >/dev/null 2>&1; then groupadd --system i2c; fi
if ! id -u "$APP_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$STATE_DIR" --create-home \
    --shell "$(command -v nologin || echo /bin/false)" "$APP_USER"
fi
EXTRA_GROUPS="gpio,spi"
if [ "$ENABLE_I2C" -eq 1 ]; then EXTRA_GROUPS="${EXTRA_GROUPS},i2c"; fi
usermod -aG "$EXTRA_GROUPS" "$APP_USER"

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
  if [ "$ENABLE_I2C" -eq 1 ]; then
    if ! grep -qE '^[[:space:]]*dtparam=i2c_arm=on' "$BOOT_CONFIG"; then
      printf 'dtparam=i2c_arm=on\n' >> "$BOOT_CONFIG"
      log "I2C enabled in ${BOOT_CONFIG} (reboot required)"
    fi
  fi
else
  warn "No Raspberry Pi config.txt found; enable SPI manually (raspi-config)."
fi

log "Installing application files into ${APP_DIR}"
install -d -m 0755 "$APP_DIR"
tar \
  --exclude='.git' --exclude='.venv' --exclude='.uv-cache' --exclude='__pycache__' \
  --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.tmp-research' \
  --exclude='simulator-frames' --exclude='preview' --exclude='tests' \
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
  echo "Python dependencies are incomplete. Re-run without --skip-apt or install Pillow/PyYAML/paho-mqtt." >&2
  exit 1
fi

log "Installing example configuration"
install -d -m 0755 "$CONFIG_DIR"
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
install -d -o "$APP_USER" -g "$APP_USER" -m 0750 "$STATE_DIR" "$LOG_DIR"

log "Installing systemd service"
install -m 0644 -o root -g root "${REPO_DIR}/systemd/domogotchi.service" "$SERVICE_FILE"
if [ "${DOMOGOTCHI_OFFLINE:-0}" = "1" ]; then
  # Building an image in a chroot has no running systemd; enable the unit by
  # creating the multi-user target symlink directly.
  install -d -m 0755 /etc/systemd/system/multi-user.target.wants
  ln -sf ../domogotchi.service /etc/systemd/system/multi-user.target.wants/domogotchi.service
  log "Service enabled for offline image build."
else
  systemctl daemon-reload
  systemctl enable "$SERVICE_NAME" >/dev/null
  if [ "$NO_START" -eq 0 ]; then
    systemctl restart "$SERVICE_NAME"
    log "Service started. Check logs with: journalctl -u ${SERVICE_NAME} -f"
  else
    log "Service enabled but not started (--no-start)."
  fi
fi

cat <<EOF

Next steps:
  1. Edit ${CONFIG_DIR}/config.yaml (device id, MQTT broker, display model).
  2. Put MQTT credentials in ${CONFIG_DIR}/secrets.env or use a password file.
  3. Validate:  ${APP_DIR}/venv/bin/domogotchi validate-config --config ${CONFIG_DIR}/config.yaml
  4. Diagnose:  ${APP_DIR}/venv/bin/domogotchi doctor --config ${CONFIG_DIR}/config.yaml
  5. Reboot once if SPI was just enabled:  sudo reboot

The service runs as ${APP_USER}, not root, with only gpio/spi groups.
EOF
