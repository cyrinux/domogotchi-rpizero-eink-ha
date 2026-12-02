#!/usr/bin/env bash
# First-boot provisioning script placed on the boot partition by
# scripts/build-image.sh.  It configures WiFi, installs Domogotchi from the
# bundled payload, writes MQTT configuration/secrets, then removes itself from
# the kernel command line and reboots.
#
# The script is intentionally self-contained: it runs on a fresh Raspberry Pi
# OS Lite image before Domogotchi exists.  Credentials are stored in a temporary
# boot-partition env file and removed after provisioning.
#
# This file is a template used inside the generated image. It is not meant to be
# executed on a development desktop.

set -euo pipefail

if [ -d /boot/firmware ]; then
  BOOT_DIR=/boot/firmware
else
  BOOT_DIR=/boot
fi
LOG="${BOOT_DIR}/domogotchi-firstboot.log"
PROV_ENV="${BOOT_DIR}/domogotchi-provision.env"
PAYLOAD="${BOOT_DIR}/domogotchi-payload.tar.gz"
PROV_CONFIG="${BOOT_DIR}/domogotchi-provision.yaml"
PROV_SECRETS="${BOOT_DIR}/domogotchi-secrets.env"

log() {
  printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"
}

fail() {
  log "ERROR: $*"
  log "Provisioning did not finish. The image will boot normally; fix the cause and reboot to retry."
  exit 1
}

cleanup_boot_secrets() {
  rm -f "$PROV_ENV" "$PROV_CONFIG" "$PROV_SECRETS" "$PAYLOAD" \
    "${BOOT_DIR}/wpa_supplicant.conf" "${BOOT_DIR}/userconf.txt" \
    "${BOOT_DIR}/network-config" 2>/dev/null || true
}

on_success() {
  # Remove the kernel command line hook so provisioning does not run again.
  if [ -f "${BOOT_DIR}/cmdline.txt" ]; then
    sed -i 's/ systemd\.run=[^ ]*//g; s/ systemd\.run_success_action=[^ ]*//g' \
      "${BOOT_DIR}/cmdline.txt" || true
  fi
  cleanup_boot_secrets
  sync
  log "Domogotchi provisioning complete; rebooting"
  reboot
}

trap 'fail "unexpected error at line $LINENO"' ERR

if [ ! -f "$PROV_ENV" ]; then
  fail "provisioning environment file is missing"
fi
if [ ! -f "$PAYLOAD" ] || [ ! -f "$PROV_CONFIG" ]; then
  fail "provisioning payload/config is missing"
fi
# shellcheck disable=SC1090
. "$PROV_ENV"

decode_b64() {
  printf '%s' "$1" | base64 -d
}

WIFI_SSID="$(decode_b64 "${WIFI_SSID_B64:-}")"
WIFI_PASSWORD="$(decode_b64 "${WIFI_PASSWORD_B64:-}")"
WIFI_COUNTRY="${WIFI_COUNTRY:-00}"
TARGET_HOSTNAME="${TARGET_HOSTNAME:-domogotchi}"
log "First boot: hostname ${TARGET_HOSTNAME}"
hostnamectl set-hostname "$TARGET_HOSTNAME" || true
if [ -f /etc/hostname ]; then
  printf '%s\n' "$TARGET_HOSTNAME" > /etc/hostname
fi
if [ -f /etc/hosts ]; then
  sed -i "s/127\.0\.1\.1.*/127.0.1.1\t${TARGET_HOSTNAME}/" /etc/hosts || true
fi

# A cloud-init network-config on the boot partition already defines wlan0.
# Keep it as the single source of truth: adding a NetworkManager profile on
# top gives systemd-networkd two managers for wlan0, and the extra DHCP client
# requests another lease, which some APs/controllers do not tolerate.
WIFI_FROM_NETPLAN=0
if [ -n "$WIFI_SSID" ] && grep -qs 'wlan0' /etc/netplan/*.yaml; then
  WIFI_FROM_NETPLAN=1
fi
if [ -n "$WIFI_SSID" ]; then
  # Pi OS keeps Wi-Fi soft-blocked until a country is configured.  cloud-init's
  # regulatory-domain covers the first boot, but a fresh install must not rely
  # on it being applied, so set the country again and unblock the radio.
  log "Setting Wi-Fi regulatory country ${WIFI_COUNTRY}"
  iw reg set "$WIFI_COUNTRY" >/dev/null 2>&1 || true
  rfkill unblock wifi >/dev/null 2>&1 || true
  if command -v raspi-config >/dev/null 2>&1; then
    raspi-config nonint do_wifi_country "$WIFI_COUNTRY" >/dev/null 2>&1 || true
  fi
  if [ "$WIFI_FROM_NETPLAN" -eq 1 ] && [ -f /etc/NetworkManager/system-connections/domogotchi-wifi.nmconnection ]; then
    log "Removing the NetworkManager profile that duplicates cloud-init's wlan0"
    rm -f /etc/NetworkManager/system-connections/domogotchi-wifi.nmconnection
    if command -v nmcli >/dev/null 2>&1; then
      nmcli connection reload >/dev/null 2>&1 || true
    fi
  fi
fi
if [ -n "$WIFI_SSID" ] && [ "$WIFI_FROM_NETPLAN" -eq 1 ]; then
  log "Wi-Fi managed by cloud-init network-config; waiting for a lease"
  for attempt in $(seq 1 20); do
    if ping -c 1 -W 2 1.1.1.1 >/dev/null 2>&1 || ping -c 1 -W 2 8.8.8.8 >/dev/null 2>&1; then
      log "Network is reachable"
      break
    fi
    sleep 3
  done
elif [ -n "$WIFI_SSID" ]; then
  log "Configuring Wi-Fi for SSID ${WIFI_SSID}"
  install -d -m 0700 /etc/NetworkManager/system-connections
  if command -v wpa_passphrase >/dev/null 2>&1; then
    WIFI_PSK="$(wpa_passphrase "$WIFI_SSID" "$WIFI_PASSWORD" | awk -F= '/^[[:space:]]*psk=/{print $2}' | tr -d '[:space:]')"
  else
    WIFI_PSK="$WIFI_PASSWORD"
  fi
  cat > /etc/NetworkManager/system-connections/domogotchi-wifi.nmconnection <<EOF
[connection]
id=domogotchi-wifi
type=wifi
autoconnect=true

[wifi]
mode=infrastructure
ssid=${WIFI_SSID}

[wifi-security]
key-mgmt=wpa-psk
psk=${WIFI_PSK}

[ipv4]
method=auto

[ipv6]
method=auto
EOF
  chmod 600 /etc/NetworkManager/system-connections/domogotchi-wifi.nmconnection
  if command -v nmcli >/dev/null 2>&1; then
    systemctl enable NetworkManager >/dev/null 2>&1 || true
    systemctl restart NetworkManager >/dev/null 2>&1 || true
  else
    # Older Bullseye images use wpa_supplicant directly.
    install -d -m 0755 /etc/wpa_supplicant
    if [ -f "${BOOT_DIR}/wpa_supplicant.conf" ]; then
      install -m 0600 "${BOOT_DIR}/wpa_supplicant.conf" /etc/wpa_supplicant/wpa_supplicant.conf
      systemctl enable wpa_supplicant@wlan0 >/dev/null 2>&1 || true
      systemctl restart wpa_supplicant@wlan0 >/dev/null 2>&1 || true
    fi
  fi
  for attempt in $(seq 1 20); do
    if command -v nmcli >/dev/null 2>&1; then
      nmcli connection reload >/dev/null 2>&1 || true
      nmcli connection up domogotchi-wifi >/dev/null 2>&1 || true
    fi
    if ping -c 1 -W 2 1.1.1.1 >/dev/null 2>&1 || ping -c 1 -W 2 8.8.8.8 >/dev/null 2>&1; then
      log "Network is reachable"
      break
    fi
    sleep 3
  done
else
  log "No Wi-Fi credentials supplied; assuming Ethernet networking"
fi

# Wait for apt/network to become usable, with a bounded retry loop.
for attempt in $(seq 1 20); do
  if apt-get update -qq >/dev/null 2>&1; then
    log "apt update succeeded"
    break
  fi
  log "apt update attempt ${attempt} failed; retrying"
  sleep 5
  [ "$attempt" -eq 20 ] && fail "apt update failed; check Wi-Fi/Ethernet and DNS"
done

if [ -n "${RTC_CHIP:-}" ]; then
  log "Configuring hardware clock for I2C RTC ${RTC_CHIP}"
  if dpkg -s fake-hwclock >/dev/null 2>&1; then
    apt-get purge -y -qq fake-hwclock >/dev/null 2>&1 || log "could not remove fake-hwclock"
  fi
  if ! command -v hwclock >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq util-linux-extra >/dev/null 2>&1 \
      || log "could not install hwclock (util-linux-extra)"
  fi
  # Debian's udev helper skips setting the clock under systemd; the RTC is the
  # only time source before Wi-Fi/NTP, so let it run.
  if [ -f /lib/udev/hwclock-set ]; then
    sed -i '/^if \[ -e \/run\/systemd\/system \] ; then$/,/^fi$/ s/^/#/' /lib/udev/hwclock-set || true
  fi
fi

# The userconf/ssh markers are removed above once provisioning succeeds, so
# guarantee SSH on every boot from here on.  This is an early, idempotent step:
# it must not depend on the apt steps that follow.
if [ "${SSH_ENABLED:-1}" = "1" ]; then
  if ! dpkg -s openssh-server >/dev/null 2>&1; then
    log "Installing openssh-server"
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server >/dev/null 2>&1 \
      || log "could not install openssh-server yet; relying on the image's default"
  fi
  # sshd only starts on bookworm+ when the ssh switch is not off.
  systemctl unmask ssh.service ssh.socket >/dev/null 2>&1 || true
  systemctl enable ssh.service >/dev/null 2>&1 || true
  systemctl start ssh.service >/dev/null 2>&1 || systemctl start ssh.socket >/dev/null 2>&1 || true
  log "SSH enabled (sshd on port 22)"
fi

log "Extracting bundled Domogotchi payload"
mkdir -p /opt/domogotchi-src
tar -xzf "$PAYLOAD" -C /opt/domogotchi-src

install -d -m 0755 /etc/domogotchi
install -m 0640 -o root -g root "$PROV_CONFIG" /etc/domogotchi/config.yaml
if [ -f "$PROV_SECRETS" ]; then
  install -m 0640 -o root -g root "$PROV_SECRETS" /etc/domogotchi/secrets.env
fi

log "Installing Domogotchi (this may take several minutes on a Pi Zero)"
if ! /opt/domogotchi-src/scripts/install.sh --no-start; then
  fail "installer failed"
fi
install -d -m 0755 /etc/systemd/system/multi-user.target.wants
ln -sf ../domogotchi.service /etc/systemd/system/multi-user.target.wants/domogotchi.service

chown root:"$APP_USER" /etc/domogotchi/config.yaml /etc/domogotchi/secrets.env 2>/dev/null || true
log "Verifying installation"
if ! /opt/domogotchi/venv/bin/domogotchi validate-config --config /etc/domogotchi/config.yaml; then
  fail "installed configuration did not validate"
fi
systemctl enable domogotchi >/dev/null 2>&1 || true
rm -rf /opt/domogotchi-src
on_success
