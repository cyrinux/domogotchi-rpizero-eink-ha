#!/usr/bin/env bash
# Idempotent Domogotchi uninstaller.
#
# Usage: sudo ./scripts/uninstall.sh [--purge]
#
# By default the application and systemd unit are removed, while configuration,
# runtime state and logs are preserved. --purge removes those too and deletes
# the dedicated service account.

set -euo pipefail

APP_USER="domogotchi"
APP_DIR="/opt/domogotchi"
CONFIG_DIR="/etc/domogotchi"
STATE_DIR="/var/lib/domogotchi"
LOG_DIR="/var/log/domogotchi"
SERVICE_NAME="domogotchi"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    -h|--help)
      cat <<'EOF'
Domogotchi uninstaller

  --purge   also remove /etc/domogotchi, /var/lib/domogotchi,
            /var/log/domogotchi and the domogotchi service account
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
  log "Purging configuration, state and logs"
  rm -rf "$CONFIG_DIR" "$STATE_DIR" "$LOG_DIR"
  if id -u "$APP_USER" >/dev/null 2>&1; then
    userdel "$APP_USER" 2>/dev/null || true
  fi
else
  log "Preserved ${CONFIG_DIR}, ${STATE_DIR} and ${LOG_DIR} (use --purge to remove them)"
fi

log "Domogotchi uninstalled. SPI remains enabled in config.txt; disable it with raspi-config if desired."
