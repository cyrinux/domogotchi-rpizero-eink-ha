# Build a dd-able SD card image

`scripts/build-image.sh` creates a raw Raspberry Pi OS Lite image with Domogotchi
pre-seeded and WiFi/MQTT provisioning supplied at build time. It runs on a normal
Linux/macOS/NixOS workstation **without root** and outputs a `.img` (optionally
`.img.xz`) ready for `dd`.

The image uses a **first-boot installer**: on the first boot it configures WiFi,
installs Debian/Python dependencies and Domogotchi from the bundled payload, then
reboots into the service. Installation therefore needs internet access on first
boot, but the running pet itself works fully offline afterwards.

> This path has not been booted on physical hardware by this repository. Test it
> on a spare SD card and verify the display revision/orientation. For a fully
> provisioned image built offline, use the normal installer on a Pi or a
> chroot/QEMU workflow.

## Requirements

- `sfdisk`, `dd`, `mtools` (`mcopy`/`mtype`/`mdir`), `python3`, `tar`, `base64`,
  `openssl`, `curl`, `xz`.
- ~4 GB free disk for the decompressed image.
- Network access to download Raspberry Pi OS Lite (`raspios_lite_armhf_latest`,
  currently Raspberry Pi OS Trixie 32-bit) unless you pass a local `--image`.
- A WiFi SSID/password (or Ethernet + `--skip-wifi`).

## Usage

Interactive prompts for WiFi/login/MQTT passwords:

```bash
./scripts/build-image.sh \
  --mqtt-host 192.168.1.10 \
  --mqtt-username domogotchi \
  --output domogotchi.img
```

Non-interactive example (be careful with shell history/passwords):

```bash
WIFI_PASSWORD='wifi-secret' MQTT_PASSWORD='broker-secret' \
./scripts/build-image.sh \
  --wifi-ssid 'MyHome' --wifi-country FR \
  --hostname domogotchi --pi-user pi \
  --device-id living-room --device-name 'Living Room Pet' \
  --display-model waveshare_2in13_v4 --orientation 180 \
  --language en --character cat --home-mode automatic \
  --mqtt-host 192.168.1.10 --mqtt-port 1883 --mqtt-username domogotchi \
  --output domogotchi-living-room.img --xz
```

Optional hardware flags:

- `--rtc CHIP` adds `dtparam=i2c_arm=on` and `dtoverlay=i2c-rtc,CHIP` (for
  example `mcp7941x`, `ds3231`, `pcf8523`) under `[all]` in `config.txt`. First
  boot removes `fake-hwclock` and lets udev set the system clock from the RTC.
- `--usb-gadget` turns the Pi Zero USB **data** port into an Ethernet gadget
  (`dtoverlay=dwc2`, `modules-load=dwc2,g_ether` with stable random MACs). `usb0`
  gets the static address from `--usb-address` (default `10.3.14.15/24`). On
  the computer, give the new USB network interface `10.3.14.1/24` and run
  `ssh pi@10.3.14.15`. This works even if Wi-Fi never connects, so you can read
  `/boot/firmware/domogotchi-firstboot.log` and `journalctl`.

**AP compatibility notes** (seen with a Turris/OpenWrt AP on the IOT SSID):

- The access point must transmit in the same country: a router left on its
  default (often `US`) with a Pi at `--wifi-country FR` can fail the Wi-Fi
  association and leave `wlan0` without a lease. Check
  `uci get wireless.radio1.country` on the AP.
- `trucmuche (iot)` uses WPA3 SAE in mixed mode with `sae_pwe=2` (H2E only);
  Raspberry Pi OS `wpa_supplicant` supports it, but older firmware images may
  negotiate a different SAE method and fail. Test with `nmcli`/`wpa_cli`, or use
  the 2.4 GHz SSID from `--wifi-ssid`.
- If the Pi never appears in the AP's DHCP logs, firstboot likely never reached
  the network: read `/boot/firmware/domogotchi-firstboot.log` and use the USB
  gadget (`--usb-gadget`, `ssh pi@USB_ADDRESS`) to inspect it offline.

Wi-Fi and `usb0` go in the boot partition's cloud-init `network-config`, which
Raspberry Pi OS Trixie applies on first boot, before the Domogotchi first-boot
script runs. That file holds the Wi-Fi password, so it is deleted once
provisioning succeeds.

Write it to an SD card:

```bash
sudo dd if=domogotchi-living-room.img of=/dev/sdX bs=4M conv=fsync status=progress
sync
```

Double-check `/dev/sdX` before running `dd`; it is destructive.

On first boot:

1. Raspberry Pi OS creates the login user from `userconf.txt`, enables SSH (if
   selected), and uses your WiFi credentials.
2. The first-boot script installs dependencies and Domogotchi from the bundled
   payload, validates the configuration, enables the service and reboots.
3. Connect with `ssh pi@domogotchi.local` (or the configured hostname/user) and
   check `journalctl -u domogotchi -f`.
4. Edit `/etc/domogotchi/config.yaml` for real Home Assistant entities/rules and
   `/etc/domogotchi/secrets.env` for broker credentials if you skipped them.

## What gets customized

- `device.id`, name, language, character and default display mode.
- Display model/orientation and SPI enabled in `config.txt`.
- MQTT host/port/username; the password goes to a protected
  `/etc/domogotchi/secrets.env` generated on first boot.
- Example automatic rules/scenes (or direct mode if selected).
- WiFi: NetworkManager keyfile for Bookworm/Trixie and a legacy
  `wpa_supplicant.conf` fallback.
- Login user/password via `userconf.txt`. SSH is enabled by default (`--no-ssh`
  disables it): the `ssh` marker file enables sshd before Domogotchi exists, and
  first boot additionally installs `openssh-server` and enables `ssh.service`,
  so sshd keeps running after provisioning even once the marker is removed.
- Hostname.
- Kernel command line first-boot hook (`systemd.run`) and a bundled payload tar.

After successful provisioning the script removes the boot-partition payload,
WiFi provisioning files, generated config/secrets seed and the command-line
hook, then reboots. If provisioning fails, the boot hook remains so the next
boot can retry; inspect the log on the boot partition.

## Security and limitations

- During the first boot, WiFi/MQTT credentials temporarily exist in the boot FAT
  partition. Remove the SD card/wipe it after provisioning if that is a concern.
- The generated login password is printed only if it was auto-generated; change
  it after first login.
- First-boot install time on a Pi Zero W can be several minutes (apt + venv).
- The device must be able to reach the MQTT broker. On a segmented network
  (e.g. an IOT VLAN), the broker usually sits on another subnet or VLAN, so the
  firewall must allow `<iot subnet> -> <broker ip>:<broker port>/tcp` and the
  router must forward between the zones; a broker bound to `127.0.0.1` is not
  reachable at all. Without this the display stays on its offline screen.
- The script assumes the Raspberry Pi OS boot path `/boot/firmware` by default;
  pass `--boot-path /boot` for older Bullseye images.
- It uses the current official image URL; pass `--image path/to/img.xz` for a
  pinned image and record its checksum yourself.
- It does not validate physical hardware. Verify display model/orientation,
  SPI, buttons and battery on the target device.
- The image is based on Raspberry Pi OS and retains its licenses/attribution
  alongside Domogotchi's MIT code.

## First-boot log

The script writes `domogotchi-firstboot.log` on the boot partition. If the
device does not come up, mount the SD card on a computer and read that file;
it records WiFi setup, apt retries, installer output and validation failures.

## Alternative: fully provisioned image

If you need an image that works immediately without network installation, run
the regular installer on a Raspberry Pi, configure it, and clone the SD card, or
use a chroot/QEMU loop-mount workflow with `scripts/install.sh` and
`DOMOGOTCHI_OFFLINE=1`. The installer supports offline image builds (it creates
the systemd enablement symlink directly). This repository's automated script
deliberately stays rootless and uses first-boot provisioning.
