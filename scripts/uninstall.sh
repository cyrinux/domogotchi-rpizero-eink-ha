#!/usr/bin/env bash
# Idempotent Domogotchi uninstaller.
#
# Usage: sudo ./scripts/uninstall.sh [--purge]
#
# By default the application and systemd units are removed (native or
# container mode; both are detected), while configuration, runtime state,
# logs and the container image are preserved. --purge removes those too,
# deletes the dedicated service account/group and drops the container image.

set -euo pipefail

APP_USER="domogotchi"
APP_DIR="/opt/domogotchi"
CONFIG_DIR="/etc/domogotchi"
STATE_DIR="/var/lib/domogotchi"
LOG_DIR="/var/log/domogotchi"
SERVICE_NAME="domogotchi"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
CONTAINER_SERVICE_NAME="domogotchi-docker"
CONTAINER_SERVICE_FILE="/etc/systemd/system/${CONTAINER_SERVICE_NAME}.service"
UPDATE_BIN="/usr/local/bin/domogotchi-update"
CONTAINER_UID="${DOMOGOTCHI_CONTAINER_UID:-997}"

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    -h|--help)
      cat <<'EOF'
Domogotchi uninstaller

  --purge   also remove /etc/domogotchi, /var/lib/domogotchi,
            /var/log/domogotchi, the service account, the container image
            (domogotchi:latest and :previous) and the daily update timer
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
  echo "Please run as root: sudo ./scripts/uninstall.sh" >&2
  exit 1
fi

log() { printf '\033[1;36m[domogotchi]\033[0m %s\n' "$*"; }

# Container units first: stop the container before touching shared files.
if [ -f "$CONTAINER_SERVICE_FILE" ] || systemctl list-unit-files "${CONTAINER_SERVICE_NAME}.service" >/dev/null 2>&1; then
  log "Stopping and disabling the container service"
  systemctl stop "$CONTAINER_SERVICE_NAME" 2>/dev/null || true
  systemctl disable "$CONTAINER_SERVICE_NAME" 2>/dev/null || true
  if command -v docker >/dev/null 2>&1; then
    docker stop --time 20 domogotchi >/dev/null 2>&1 || true
    docker rm -f domogotchi >/dev/null 2>&1 || true
  fi
  rm -f "$CONTAINER_SERVICE_FILE"
fi
if systemctl list-unit-files "domogotchi-update.timer" >/dev/null 2>&1; then
  log "Stopping and disabling the update timer"
  systemctl disable --now domogotchi-update.timer 2>/dev/null || true
fi
rm -f /etc/systemd/system/domogotchi-update.service /etc/systemd/system/domogotchi-update.timer "$UPDATE_BIN"

if systemctl list-unit-files "${SERVICE_NAME}.service" >/dev/null 2>&1; then
  log "Stopping and disabling ${SERVICE_NAME}"
  systemctl stop "$SERVICE_NAME" 2>/dev/null || true
  systemctl disable "$SERVICE_NAME" 2>/dev/null || true
fi
rm -f "$SERVICE_FILE"
systemctl daemon-reload 2>/dev/null || true

if [ -d "$APP_DIR" ]; then
  log "Removing ${APP_DIR}"
  rm -rf "$APP_DIR"
fi

if [ "$PURGE" -eq 1 ]; then
  log "Purging configuration, state, logs and the container image"
  rm -rf "$CONFIG_DIR" "$STATE_DIR" "$LOG_DIR"
  if id -u "$APP_USER" >/dev/null 2>&1; then
    userdel "$APP_USER" 2>/dev/null || true
  fi
  if getent group "$CONTAINER_UID" >/dev/null 2>&1; then
    groupdel "$(getent group "$CONTAINER_UID" | cut -d: -f1)" 2>/dev/null || true
  fi
  if command -v docker >/dev/null 2>&1; then
    docker image rm domogotchi:latest domogotchi:previous 2>/dev/null || true
    docker image prune -f >/dev/null 2>&1 || true
  fi
else
  log "Preserved ${CONFIG_DIR}, ${STATE_DIR} and ${LOG_DIR} (use --purge to remove them)"
  log "Preserved the container image (docker image rm domogotchi to drop it)"
fi

log "Domogotchi uninstalled. SPI/I2C remain enabled in config.txt; disable them with raspi-config if desired."
