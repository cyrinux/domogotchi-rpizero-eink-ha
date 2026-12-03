# SD card image: build generic, provision locally

The SD-card flow has two steps, on purpose:

1. **Build a generic image** (`scripts/build-image.sh`) — no Wi-Fi, MQTT,
   login or display settings, never a generated password. This is what CI
   releases, so a published `.img.xz` contains no credentials.
2. **Provision it locally** (`scripts/provision-image.sh`) — inject Wi-Fi,
   MQTT, login and display settings plus a `domogotchi-provisioned` marker,
   then flash.

Both scripts run on a normal Linux/macOS/NixOS workstation **without root**.

On first boot the image configures Wi-Fi, loads the application **container
image** from a tarball on the boot partition, installs the host scripts and
systemd units, validates the configuration and reboots into the service.
Installation needs internet access on first boot (apt for `docker.io`); the
pet then works fully offline.

> Neither script has been booted on physical hardware by this repository. Test
> on a spare SD card and verify the display revision/orientation with
> `domogotchi display-test --model v2|v3|v4`.

## Requirements

- `sfdisk`, `dd`, `mtools` (`mcopy`/`mtype`/`mdir`), `python3`, `tar`, `base64`,
  `openssl`, `curl`, `xz`, `sha256sum` (or `shasum`).
- ~4 GB free disk for the decompressed image.
- Network access for the pinned base image, unless you pass a local `--image`.

The base OS is **pinned** (release date + SHA256). The moving
`raspios_lite_armhf_latest` alias is deliberately not the default: an unpinned
base silently changes the kernel and firmware under a released image. Current
pin (see `DEFAULT_IMAGE_URL`/`DEFAULT_IMAGE_SHA256` in `build-image.sh`):

```text
raspios_lite_armhf-2026-12-02/2026-12-02-raspios-trixie-armhf-lite.img.xz
sha256 a1ae8cf488df333c994c21f84cc7dd6bb68941167878075e7609f3415e63afbf
```

A base image built from `--image PATH` is accepted, but without the pinned
checksum it only warns; pass `--sha256 HEX` (or `.sha256` file content) to
verify it.

## Step 1: build the generic image

```bash
# Recommended: ship the application as a container image.
./scripts/build-image.sh \
  --container-image domogotchi-image.tar.gz \
  --output domogotchi-generic.img --xz
```

`--container-image` accepts a `docker save` tarball (the `.tar.gz` made by
`docker save IMAGE | gzip`) or an image reference that will be saved locally.
The tarball is expected to be 100–150 MB; the script refuses anything above
400 MB because the boot partition is 512 MB.

`make image` is the same command without `--container-image`; it then falls
back to the legacy source payload and warns. `make docker` builds
`domogotchi:latest` for ARMv6 so you can `docker save` it yourself.

The boot partition gets:

- `domogotchi-firstboot.sh` — the first-boot hook run from `systemd.run=`;
- `domogotchi-host/` — `scripts/install.sh`, the updater, the uninstaller and
  the systemd units (so the host does not need the repository);
- `domogotchi-image.tar.gz` — the application container image, or
  `domogotchi-payload.tar.gz` for a source-based image;
- `config.txt` edits: `dtparam=spi=on`.

No Wi-Fi, MQTT, login or password files are written.

### Legacy one-step build

`--provisioned` still builds an image that asks for Wi-Fi/MQTT/login/display
details now and injects them directly, then adds the same marker. It is
convenient locally, but the resulting image **contains credentials** — do not
publish it.

## Step 2: provision the image

```bash
./scripts/provision-image.sh \
  --display-model v2 \
  --wifi-ssid 'MyHome' --wifi-country FR \
  --hostname domogotchi --pi-user pi \
  --device-id living-room --device-name 'Living Room Pet' \
  --orientation 180 --language en --character cat --home-mode automatic \
  --mqtt-host 192.168.1.10 --mqtt-port 1883 --mqtt-username domogotchi \
  domogotchi-generic.img
```

- `--display-model` is **mandatory** (`v2`, `v3` or `v4`); there is no default
  because provisioning the wrong revision leaves the panel blank. Confirm the
  HAT revision with `domogotchi display-test --model` on the device.
- Passwords are prompted (not echoed) or read from `WIFI_PASSWORD`,
  `MQTT_PASSWORD`, `PI_PASSWORD`. A generated login password is written to the
  image but **never printed**; recover it from `::/userconf.txt` on the boot
  partition or reset it with `passwd` on the device.
- An `.xz`/`.zip` input is decompressed next to the original; an `.img` is
  modified in place.
- The script refuses an image that is already provisioned (use `--force`) or
  that is not a Domogotchi image (`::/domogotchi-firstboot.sh` missing), then
  checks the result with `mdir`/`mtype`.

Optional hardware flags: `--rtc CHIP` (`mcp7941x`, `ds3231`, `pcf8523`…),
`--usb-gadget`/`--usb-address` (USB Ethernet gadget on the Zero's data port,
default `10.3.14.15/24`; give the computer `10.3.14.1/24` and
`ssh pi@10.3.14.15` — useful when Wi-Fi never comes up).

**AP compatibility notes** (seen with a Turris/OpenWrt AP on the IOT SSID):

- The access point must transmit in the same country: a router left on its
  default (often `US`) with a Pi at `--wifi-country FR` can fail the Wi-Fi
  association and leave `wlan0` without a lease.
- `trucmuche (iot)` uses WPA3 SAE in mixed mode with `sae_pwe=2` (H2E only);
  Raspberry Pi OS `wpa_supplicant` supports it, but older firmware images may
  negotiate a different SAE method and fail.
- If the Pi never appears in the AP's DHCP logs, first boot likely never
  reached the network: read `/boot/firmware/domogotchi-firstboot.log` and use
  the USB gadget to inspect it offline.

Wi-Fi and `usb0` go in the boot partition's cloud-init `network-config`, which
Raspberry Pi OS Trixie applies on first boot, before the Domogotchi first-boot
script runs. That file holds the Wi-Fi password, so it is deleted once
provisioning succeeds.

## Flash

```bash
sudo dd if=domogotchi-generic.img of=/dev/sdX bs=4M conv=fsync status=progress
sync
```

Double-check `/dev/sdX` before running `dd`; it is destructive.

## First boot

1. Raspberry Pi OS creates the login user from `userconf.txt`, enables SSH and
   uses the cloud-init network-config.
2. `domogotchi-firstboot.sh` refuses with a clear log line if the image was not
   provisioned. Otherwise it sets the hostname, waits for the network, installs
   `docker.io` via `scripts/install.sh --docker --no-start`, loads the container
   tarball, validates the configuration inside the image, removes
   `systemd.run=` from `cmdline.txt`, deletes the boot-partition credential
   files and reboots.
3. The container service starts and the pet appears within a minute.
4. `ssh pi@domogotchi.local`, then `journalctl -u domogotchi-docker -f`.
5. Edit `/etc/domogotchi/config.yaml` for real Home Assistant entities/rules.

A failed first boot keeps `systemd.run=` so the next boot retries; read
`/boot/firmware/domogotchi-firstboot.log`.

## What gets customized

- `device.id`, name, language, character, default mode, timezone.
- `display.model` (mandatory) and orientation.
- MQTT host/port/username; the password goes to `/etc/domogotchi/secrets.env`
  on first boot.
- Wi-Fi (SSID/password/country), optional USB gadget address.
- Login user/password and SSH.
- Hostname.
- Optional RTC overlay and I2C.

## Security and limitations

- Credentials exist in the boot FAT partition between provisioning and the
  successful first boot; wipe or reformat the card afterwards if that matters.
- First-boot install time on a Pi Zero W is dominated by `apt` (a few minutes);
  the container image itself is only loaded, not built.
- The device must reach the MQTT broker. On a segmented network the firewall
  must allow `<iot subnet> -> <broker ip>:<broker port>/tcp`.
- The image is based on Raspberry Pi OS and retains its licenses alongside
  Domogotchi's MIT code.
- Neither script validates physical hardware.

## CI

`.forgejo/workflows/image.yml` builds the generic image with the container
image, compresses it, publishes it as an artifact, attaches it to the release
with its `.sha256`, and checks the boot partition contains no credentials
(`mdir`/`mtype`).
