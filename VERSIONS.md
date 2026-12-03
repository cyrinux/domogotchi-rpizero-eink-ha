# Device versions — extracted from `pwnagotchi-backup.img`

Source: the raw SD-card image of the previously working gadget (hostname **pwnziux**).
The ext4 root partition was read directly from the image (read-only, no mount);
last recorded activity in the logs is **2024-09-29 10:41 UTC**.

> Note: the backup is truncated — it is a 8.93 GiB file while the ext4 filesystem
> declares 29.3 GiB, so files whose inodes live in the missing tail (e.g. `/opt`,
> `/var/lib/pwnagotchi/peers`, `/var/lib/pwnagotchi/handshakes`) cannot be read.

## Hardware

| Item | Value |
|---|---|
| Board | Raspberry Pi Zero W Rev 1.1 (BCM2835, armv6l, 512 MB) |
| e-paper display | Waveshare 2.13" (`PWNAGOTCHI_DISPLAY_TYPE=waveshare_2`), rotation `180` |
| Wi-Fi chip | BCM43430/1 (`brcmfmac43430-sdio`), BCM43430/1 FWID 01-f8a78378 |
| Wi-Fi monitor mode | Nexmon-patched brcmfmac (see Nexmon below) |
| Battery | PiSugar 3 (I²C bus 0x01 addr 0x57), pisugar-server 1.7.1 |
| SD card | SD16G |
| Host Wi-Fi MAC | b8:27:eb:18:6c:4f |

## Operating system (host)

| Item | Value |
|---|---|
| Distro | Raspbian GNU/Linux 10 (buster) (`/etc/os-release` in this image is corrupted, `/etc/issue` + tailscale hostinfo agree) |
| Debian version | 10.13 |
| Kernel | Linux `5.10.103+` built Tue Mar 8 12:19:18 GMT, build #1529 |
| VC firmware | 2023-05-09T12:18:12 |
| Machine-id | `fcd3b5b908d4f46b01839ec266ee732a` |
| Hostname | `pwnziux` |
| Timezone | `Etc/UTC` |
| Keyboard layout | fr (pc105) |

### Key APT packages

| Package | Version |
|---|---|
| `raspberrypi-kernel` | 1:1.20230509~buster-1 |
| `raspberrypi-bootloader` | 1:1.20230509~buster-1 |
| `docker-ce` | 5:26.1.4-1~raspbian.10~buster |
| `docker-ce-cli` | 5:26.1.4-1~raspbian.10~buster |
| `containerd.io` | 1.6.33-1 |
| `docker-buildx-plugin` | 0.14.1-1~raspbian.10~buster |
| `docker-compose-plugin` | 2.27.1-1~raspbian.10~buster |
| `tailscale` | 1.74.1 |
| `pisugar-server` | 1.7.1 |
| `pisugar-poweroff` | 1.7.1 |
| `bluez` | 5.50-1.2~deb10u5 |
| `bluez-firmware` | 1.2-4+rpt8 |
| `avahi-daemon` | 0.7-4+deb10u3 |
| `openssh-server` | 1:7.9p1-10+deb10u4 |
| `dnsmasq` | 2.80-1+rpt1+deb10u1 |
| `libc6` | 2.28-10+rpt2+rpi1+deb10u2 |
| `iw` | 5.0.1-1 |
| `wireless-tools` | 30~pre9-13 |
| `python3` | 3.7.3-1 |
| `python3.7` | 3.7.3-2+deb10u7 |
| `python3-spidev` | 20200602~200721-1~buster |
| `python3-rpi.gpio` | 0.7.0-0.1~bpo10+4 |
| `python3-gpiozero` | 1.6.2-1 |
| `i2c-tools` | 4.1-1 |
| `raspi-config` | 20210212 |
| `firmware-atheros` | 1:20190114+really20220913-0+deb10u1+rpt1 |
| `firmware-realtek` | 1:20190114+really20220913-0+deb10u1+rpt1 |
| *all packages installed* | 592 |

## Pwnagotchi application

| Item | Value |
|---|---|
| Docker image | `cyrinux/pwnagotchi:latest` |
| Image ID | `sha256:6ca086342a5fa50d3173898f3ccdeabaf8d3d5cf221fb74a84efc2c2e8b9122f` |
| Image built | 2024-09-19T17:34:45.502909035Z (38 layers, 91 build steps) |
| Image architecture | arm |
| Base image | balena `raspberrypi` (architecture `rpi`) |
| Container OS | Raspbian GNU/Linux 10 (buster) |
| Python in image | 3.7 (PIL/Pillow on host `8.2.0`) |
| Entrypoint | `/usr/local/bin/container-init`, healthcheck `container-healthcheck` every 10 s |
| Docker engine | 26.1.4 |
| Container started | 2024-09-29T10:06:34.528849Z (running, privileged, `--network host`) |
| Auto-update script | `/usr/local/bin/pwnagotchi-update` → `docker pull docker.io/cyrinux/pwnagotchi:latest` |
| Nexmon tree | `https://github.com/cyrinux/nexmon.git` @ `cea7c4b952b3e67110dc1032b8996dae0db9a857` |
| Cypress NVRAM (OpenWrt) | `de707b6d535e566479c2ed3e1d09ae5393aa7db3` |
| PiSugar installer pinned | 1.7.1 |

### Runtime state

| Item | Value |
|---|---|
| Pwnagotchi name | `pwnziux` |
| Brain born at | 2021-01-25 19:19 UTC |
| Epochs lived / trained | 49 / 49 |
| Rewards | best 0.025952380952380952 / worst -9e+19 |
| Experience | level 10, exp 92, total 1098 |
| Fingerprint | `c753871fd97a236514e146eddd06331d49b07d42c91858b9b87f2512a3b174d6` |
| Grid enrolment | unit_id 43398, unit_ident `pwnziux@c753871fd97a236514e146eddd06331d49b07d42c91858b9b87f2512a3b174d6`, token expired 2024-09-29T10:24:47Z |

### Enabled plugins (container env, `/etc/pwnagotchi.env` overrides the image defaults)

| Plugin | Image default | Host env file |
|---|---|---|
| `PLUGIN_GRID_ENABLED` | true | (unchanged) |
| `PLUGIN_LED_ENABLED` | true | (unchanged) |
| `PLUGIN_MEMTEMP_ENABLED` | true | (unchanged) |
| `PLUGIN_SESSION_STATS_ENABLED` | true | (unchanged) |
| `PLUGIN_EXPERIENCE_ENABLED` | true | true |
| `PAW_GPS_ENABLED` | true | true |
| `WEBGPSMAP_ENABLED` | false | true |
| `WPASEC_ENABLED` | false | true |
| `ONLINEHASHCRACK_ENABLED` | false | true |
| `QUICKDIC_ENABLED` | false | false |
| `PISUGAR_ENABLED` | false | true |
| `UPS_LITE_ENABLED` | false | false |

## Notes for the Domogotchi re-flash

- The reference working stack is **Raspbian 10 (buster), kernel 5.10.103+, Raspberry Pi Zero W Rev 1.1**; Domogotchi targets Python ≥ 3.9 and Pillow ≥ 10.4, so it will not run on this exact buster/Python 3.7 image unmodified.
- Display is the classic **Waveshare 2.13" V2** panel at 250×122 with `orientation: 180` — this matches Domogotchi `waveshare_2in13_v2` (or v3/v4 depending on the physical revision printed on the HAT).
- The Nexmon-patched kernel/firmware (`firmware-brcm80211` held) was only needed for Pwnagotchi monitor mode; Domogotchi needs the stock `wlan0` client interface instead.
- PiSugar 3 stays useful for battery telemetry; the host had `pisugar-server 1.7.1` with auth `pwnagotchi/pwnagotchi` — change it.
- Secrets present in the backup (`/etc/pwnagotchi.env`, `/var/lib/pwnagotchi/id_rsa`, `.api-enrollment.json` JWT, PiSugar credentials) should be treated as compromised if the card was ever shared.

## Display revision — decision for Domogotchi

| Item | Value |
|---|---|
| Revision used by pwnagotchi | `waveshare_2` = Waveshare 2.13" **V2** (software LUT, 2 MHz SPI) |
| Domogotchi `display.model` | `waveshare_2in13_v2` |
| Domogotchi `display.spi_max_speed_hz` | `2000000` (V2 default; V3/V4 default to 4000000) |
| Domogotchi `display.orientation` | `180` |
| Status | **Assumed, not confirmed on hardware.** The sticker was not read; the revision is inferred from the pwnagotchi image (`.pyc` of `libs/waveshare/v2/waveshare.py`). |

Confirm on the device with `domogotchi display-test --model v2` and repeat with
`--model v3` / `--model v4`; whichever draws is the revision to keep in
`/etc/domogotchi/config.yaml`. The boot sequence used for V2 is the pwnagotchi
one (`init(FULL)`, `Clear(0xFF)`, `init(PART)`, then `displayPartial`), see
[docs/display.md](docs/display.md).
