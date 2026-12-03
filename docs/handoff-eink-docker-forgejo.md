# Handoff: fix the e-ink panel, ship the app as a Docker image, build with Forgejo Actions

Repo: `/home/cyril/personal/domogotchi-rpizezro-ha` (branch `main`, clean).

> **Device findings** — none yet. Phase 0 has not been run on the hardware from
> this workstation; everything below still comes from reading the code and the
> two SD images. When Phase 0 is done, paste the command outputs here
> (`/proc/cmdline`, `journalctl -b -u domogotchi`, `domogotchi doctor`,
> `systemctl show domogotchi -p DevicePolicy -p DeviceAllow`, the result of
> `display-test --model v2|v3|v4` as root and inside the sandbox) and mark
> each suspected cause confirmed or ruled out. Nothing in Phases 1–4 claims
> physical validation.

## Context

Domogotchi replaces a pwnagotchi on the same hardware: Raspberry Pi Zero W Rev 1.1 (ARMv6, 512 MB), Waveshare 2.13" e-ink HAT, PiSugar 3. The e-ink panel worked under pwnagotchi and shows nothing under domogotchi. Nothing has been diagnosed on the device yet; everything below comes from reading the code and both SD images (`pwnagotchi-backup.img`, `domogotchi.img`).

Three outcomes are wanted:

1. The panel works.
2. The app ("payload") ships as a Docker image, as the old pwnagotchi did, so an update is a pull instead of a reflash.
3. Forgejo Actions build the container image and the SD-card image.

Decisions already taken with the user:

- Assume the panel is a **V2** (not confirmed from the sticker); provide a way to try each revision on the device.
- CI builds a **generic, credential-free** SD image; a local script injects Wi-Fi/MQTT/login before flashing.
- Docker is **installed at first boot** (the rootless boot-partition builder is kept); the app container is loaded from a tarball on the boot partition.

## What the two images show

| | pwnagotchi (works) | domogotchi (blank) |
|---|---|---|
| OS / kernel | Raspbian 10 buster, 5.10.103 | Raspbian 13 trixie armhf, 6.18 |
| Runtime | `docker run --privileged --network host`, root, image `cyrinux/pwnagotchi` (balena raspberrypi base, arm v6) | systemd unit, user `domogotchi`, heavy sandbox |
| Panel driver | `waveshare_2` = 2.13" **V2**, software LUT | `waveshare_2in13_v4` |
| GPIO | RPi.GPIO 0.7.0 | gpiozero 2.0.1 → lgpio (rpi-lgpio shim) |
| SPI | bus 0, dev 0, **2 MHz** | bus 0, dev 0, **4 MHz** |
| Pins (BCM) | RST 17, DC 25, CS 8, BUSY 24 | same, plus PWR 18 |
| Render sequence | `init(FULL)`, `Clear(0xFF)`, `init(PART)`, then `displayPartial` only (upstream 1.5.5; the file itself was unreadable) | extra init/clear cycle on the first frame |
| App in image | yes | no, installed at first boot over the network |

Caveat: `pwnagotchi-backup.img` is truncated at 8.93 GiB, so `ui/hw/waveshare2.py` could not be read; the V2 init constants were recovered from the `.pyc` of `libs/waveshare/v2/waveshare.py`.

## Suspected causes (none verified on hardware)

1. **First boot never completes.** `scripts/image-firstboot.sh:234` expands `$APP_USER`, which is never defined, under `set -euo pipefail`. The script aborts before `on_success`, so `systemd.run=` stays in `cmdline.txt`. If so the service never starts at all. Confirmed by reading; effect on boot not observed.
2. **Wrong panel driver.** Every default is V4 (`config/model.py:38`, `config/loader.py:381`, `scripts/build-image.sh:43`, `scripts/render_provision_config.py:40`, `examples/config.yaml:23`).
3. **`ProtectClock=true`** (`systemd/domogotchi.service:35`) implies a `DeviceAllow` entry, which under the default device policy closes `/dev/spidev0.0`, `/dev/gpiochip0`, `/dev/gpiomem` to the service.
4. **lgpio needs a writable working directory** for its `.lgd-nfy*` pipes; the unit runs in read-only `/opt/domogotchi` with no `LG_WD`.
5. **gpiozero errors are not caught.** `BadPinFactory` is an `ImportError` and `GPIOZeroError` is not in the except tuple at `hardware/waveshare.py:88`, so `run` crash-loops.
6. **`ReadBusy()` has no timeout** in the vendored drivers; a wrong driver hangs the process before MQTT starts.
7. **V2 first frame** re-runs `init(FULL)`/`Clear` after takeover (`hardware/waveshare.py:232-241`), unlike pwnagotchi.
8. SPI at 4 MHz versus 2 MHz.

## Phase 0: diagnose on the device (do this first, about 30 minutes)

Do not write code before this; it decides which of the fixes below matter.

1. Boot the current SD, SSH in. `cat /proc/cmdline`: is `systemd.run=` still there? `systemctl status domogotchi`, `journalctl -b -u domogotchi`, and the first-boot log.
2. `ls -l /dev/spidev0.0 /dev/gpiochip0 /dev/gpiomem`; `domogotchi doctor`.
3. As root, from `/tmp`, with `display.model: waveshare_2in13_v2`: `domogotchi display-test`. Repeat with v3 and v4. Record which one draws.
4. If v2 draws as root, repeat as the service user inside the sandbox: `systemctl show domogotchi -p DevicePolicy -p DeviceAllow`, then start the service and look for `Unable to load any default pin factory`, `can not open gpiochip`, `PinFactoryFallback`.
5. Write the findings into the handoff doc under a "Device findings" heading.

## Phase 1: display fix (TDD; tests in `tests/unit/test_waveshare_adapter.py` with the existing `FakeDriver`)

- `scripts/image-firstboot.sh`: define `APP_USER` (or drop the line; `install.sh` already sets ownership). Add a `shellcheck`-clean guard so an unbound variable cannot recur.
- Display model: make it an explicit, required choice at provisioning time (no silent V4 default in `build-image.sh` / `render_provision_config.py`); this device uses `waveshare_2in13_v2`. Keep the library default but log the selected model and driver module at start.
- `domogotchi display-test --model <key>`: override the config model so each revision can be tried without editing files (`cli.py:456`).
- SPI speed: add `display.spi_max_speed_hz` to `DisplayConfig` (`config/model.py`, `config/loader.py:_parse_display`), default 2 MHz for V2 and 4 MHz otherwise; extend `epdconfig.configure_spi()` (`waveshare_epd/epdconfig.py:45`, used at `:153`).
- V2 sequence in `WaveshareDisplay` (`hardware/waveshare.py`): match pwnagotchi: `init(FULL)`, `Clear(0xFF)`, `init(PART)` once, then `displayPartial`; a full refresh only every `partial_refresh_limit` frames and after sleep. Remove the first-frame re-init.
- Busy timeout: wrap the wait in the adapter (subclass or patch `ReadBusy` at driver creation, keeping the vendored files byte-identical to upstream) and raise `DisplayError` after about 10 s.
- Error handling: catch `ImportError` and `gpiozero.GPIOZeroError` in `blank_boot_frame` and `_initialize_hardware`, convert to `DisplayError` with the pin-factory name in the message.
- `diagnostics.py:_check_waveshare`: check `/dev/gpiochip0` access, the resolved gpiozero pin factory, and write access to the lgpio working directory.
- Native unit (`systemd/domogotchi.service`), kept as the non-Docker install path: remove `ProtectClock`, set `Environment=LG_WD=/run/domogotchi` and `GPIOZERO_PIN_FACTORY=lgpio`, add `i2c` to the groups.
- Docs: `docs/display.md`, `docs/troubleshooting.md`, `docs/hardware.md`, `VERSIONS.md` (record the confirmed revision).

## Phase 2: Docker payload

**Base image.** The CPU is ARMv6: Debian `armhf` and the official `python` images (arm/v7) crash on it, and balena base images are no longer maintained. Build an own base from Raspbian trixie, which is the same package set `scripts/install.sh:74-83` already relies on:

- `docker/base/Dockerfile` + `docker/base/build-rootfs.sh`: `mmdebstrap --variant=minbase --architectures=armhf trixie` from `raspbian.raspberrypi.com/raspbian` with the Raspbian keyring, imported as `domogotchi-base:<date>` with platform `linux/arm/v6`. Rebuilt monthly, not on every push.
- `docker/Dockerfile`: `FROM domogotchi-base`; apt `python3 python3-pil python3-yaml python3-spidev python3-gpiozero python3-lgpio python3-rpi-lgpio python3-paho-mqtt python3-smbus2`; then `pip install --no-deps` of the pure wheel as the last layer, so an update downloads only that layer. Non-root user, `ENTRYPOINT ["domogotchi"]`, `CMD ["run","--config","/etc/domogotchi/config.yaml"]`. Log to stdout.
- Spike before committing to this base: confirm `docker.io` from Raspbian trixie runs on the Zero W and measure idle RAM. Fallback if it does not: podman with a quadlet unit, same image.

**Run contract** (new `systemd/domogotchi-docker.service`, `/etc/domogotchi/container.env` with `IMAGE` and `TAG`):

```
docker run --rm --name domogotchi --network host \
  --device /dev/spidev0.0 --device /dev/gpiochip0 --device /dev/gpiomem --device /dev/i2c-1 \
  --group-add <host gpio/spi/i2c GIDs> --cap-drop ALL --security-opt no-new-privileges \
  --read-only --tmpfs /run/domogotchi -e LG_WD=/run/domogotchi -e GPIOZERO_PIN_FACTORY=lgpio \
  -v /etc/domogotchi:/etc/domogotchi:ro -v /var/lib/domogotchi:/var/lib/domogotchi \
  --env-file /etc/domogotchi/secrets.env ${IMAGE}:${TAG}
```

Host networking is needed for Wi-Fi RSSI and the hostname (`hardware/telemetry.py`). If the panel misbehaves in the container, test once with `--privileged` (what pwnagotchi used) to separate driver problems from device-access problems, then tighten again.

**Updates.** `scripts/domogotchi-update` + `systemd/domogotchi-update.timer` (daily, also runnable by hand): `docker pull`; if the digest changed, tag the running one `:previous`, restart, and roll back to `:previous` if the container is not up after 90 s. `docker image prune` afterwards. Optional later: an MQTT/HA button to trigger it.

**Versioning.** Switch `pyproject.toml` from static `0.1.0` to git tags (setuptools-scm); image tags `vX.Y.Z`, `latest`, and the commit SHA.

**Host changes.** `scripts/install.sh` gains `--docker`: apt `docker.io`, host user/groups, `/etc/domogotchi`, `/var/lib/domogotchi`, SPI/I2C in `config.txt`, the docker unit and timer, `docker load` of a tarball if present, else pull. `uninstall.sh` mirrors it. Replace the "No Docker is required on the Pi" statements (`README.md:138`, `docs/hardware.md:23`, `docs/architecture.md:145`, `docs/simulator.md:99`); new `docs/docker.md`.

## Phase 3: SD image, generic plus local provisioning

- `scripts/build-image.sh --generic`: no Wi-Fi, MQTT or password inputs, never prints a generated password. Boot partition gets `domogotchi-firstboot.sh`, the host scripts and units, and `domogotchi-image.tar.gz` (`docker save` output, expected 100-150 MB; the boot partition is 512 MB) instead of the repo tarball.
- Pin the base OS: dated `raspios_lite_armhf` URL plus SHA256 check (today: moving `_latest` URL, no checksum, `build-image.sh:24,198`).
- Fix the payload excludes (`build-image.sh:298-303` misses `.venv*`, `.uv-python`, `build/`, `dist/`, `.serena`).
- New `scripts/provision-image.sh IMAGE`: the credential-injecting half of today's script (reuse its boot-partition extract/`mcopy`/write-back code and `render_network_config.py`, `render_provision_config.py`); `--display-model` is mandatory. Runs rootless on the workstation.
- `scripts/image-firstboot.sh`: refuse to run with a clear message if the image was not provisioned; then network, `install.sh --docker`, `docker load`, validate config, `on_success`.
- `docs/sdcard-image.md` rewritten for the two-step flow; `Makefile` targets `image`, `provision`, `docker`.

## Phase 4: Forgejo Actions (`.forgejo/workflows/`)

Registry host is derived from the server URL, so nothing instance-specific is hard-coded. Needs a runner with Docker access and `qemu-arm` binfmt (the workstation is aarch64; many ARMv8 cores cannot run 32-bit code natively), plus a `REGISTRY_TOKEN` secret with package-write scope.

- `ci.yml`: port of `.github/workflows/ci.yml` (lint, unit matrix, mosquitto integration, simulator smoke, wheel build). Differences: explicit job container image, install `shellcheck` and `mosquitto` without `sudo`, no reliance on `setup-python` cache.
- `container.yml`: on push to `main` and on tags. Register binfmt, `buildx build --platform linux/arm/v6`, push to the Forgejo container registry; smoke test `docker run --platform linux/arm/v6 <image> version` and `validate-config` under qemu. Separate monthly/manual job for the base image.
- `image.yml`: on tags and manual dispatch. Pull the container just built, `docker save`, run `build-image.sh --generic --xz`, upload the `.img.xz` and its SHA256 as an artifact and attach to the release. Use Forgejo's own `upload-artifact` and release actions (`code.forgejo.org/forgejo/...`); GitHub's v4 artifact action does not work on Forgejo.
- Keep `.github/workflows/ci.yml` only while GitHub is still a remote; add the Forgejo remote (the only remote today is GitHub).

## Order and dependencies

Phase 0 → Phase 1 (panel working natively, smallest change) → Phase 2 → Phase 3 → Phase 4. Phase 4's `ci.yml` can be done any time. Follow the repo rules: tests first, code review after each phase, conventional commits.

## Verification

- Unit: `make check` green; new tests for the V2 sequence, busy timeout, gpiozero error mapping, SPI speed config, `display-test --model`, generic build refusing secrets, provision script output (boot partition contents checked with `mdir`/`mtype`).
- Shell: `shellcheck scripts/*.sh`; `bash -u` dry run of `image-firstboot.sh` with a stub root.
- Container: arm/v6 image runs `version`, `validate-config`, `render` under qemu in CI.
- Device, native: after Phase 1, `domogotchi display-test` draws; service shows the pet within a minute of boot; `domogotchi test-message` updates the panel; panel survives `sleep_after` and wakes.
- Device, Docker: flash generic image → `provision-image.sh` → first boot completes and `systemd.run=` is gone from `/proc/cmdline`; pet appears; `docker stats` idle RAM noted; push a new tag → `domogotchi-update` pulls and the panel shows the new version; a deliberately broken tag rolls back.
- Forgejo: all three workflows green on the instance; the released `.img.xz` contains no credentials (`mdir` on the boot partition).

## Open risks

- Panel revision is assumed, not read from the sticker.
- Docker on a 512 MB ARMv6 board under trixie is untested here; podman is the fallback.
- lgpio inside a container with only `--device` access is untested; `--privileged` is the known-good reference from pwnagotchi.
- Runner capabilities on the Forgejo instance (Docker socket, binfmt, artifact size limit for a ~600 MB file) are unknown.

## What changed (implementation log)

Kept here so this document stays a truthful record of the work, not of the original plan.

| Area | Handoff item | Outcome |
|---|---|---|
| Phase 0 | diagnose on the device | **Not done.** No hardware access from the workstation. The "Device findings" section above is still empty; `display-test --model` is ready for it. |
| 1 first boot | `APP_USER` undefined under `set -u` | Fixed. The script sets its own defaults first, then refuses to run if any expanded variable is unset; a stub-root `bash -u` run and a unit test lock this in. |
| 1 model choice | no silent V4 default | Fixed in `render_provision_config.py` (`PROV_DISPLAY_MODEL` required) and `build-image.sh`/`provision-image.sh` (`--display-model` mandatory). The library default stays, and `--model` on `display-test` tries each revision. |
| 1 `display-test --model` | add the flag | Added; prints the model, driver module and SPI clock. |
| 1 SPI speed | `display.spi_max_speed_hz` | Added (2 MHz V2, 4 MHz otherwise), passed through `epdconfig.configure_spi`. |
| 1 V2 sequence | match pwnagotchi | Implemented: `init(FULL)`, `Clear`, `init(PART)` once, then `displayPartial`; full refreshes use `display()` with no per-frame `init()`. |
| 1 busy timeout | bound `ReadBusy` | Wrapped in the adapter (10 s), drivers stay byte-identical to upstream. |
| 1 GPIO errors | map to `DisplayError` | Done, naming the resolved pin factory. |
| 1 diagnostics | gpiochip/pin factory/`LG_WD` | Done, plus the SPI clock. |
| 1 native unit | drop `ProtectClock`, `LG_WD`, i2c | Done. |
| 2 base image | own Raspbian trixie arm/v6 base | `docker/base/build-rootfs.sh` + `docker/base/Dockerfile`; rebuilt monthly in CI. Not yet built on real hardware. |
| 2 app image | last-layer wheel | `docker/Dockerfile`; asserts the stamped version. |
| 2 run contract | the documented `docker run` | `systemd/domogotchi-docker.service` (native unit conflicts with it). |
| 2 updates | pull, `:previous`, rollback | `scripts/domogotchi-update` + timer; tested with stubs. |
| 2 versioning | git tags | **Changed approach:** `pyproject.toml` keeps a static version because a git archive has no tags (setuptools-scm silently built `0.0.0` wheels); `scripts/build-release-wheel.sh` stamps the tag into a copy and CI passes it. |
| 2 host changes | `install.sh --docker` | Done, with `uninstall.sh` mirroring it; docs updated. |
| 3 generic image | `--generic` default | Done: no credential prompts, container tarball + host bundle. |
| 3 pinned base OS | dated URL + SHA256 | Done (`raspios_lite_armhf-2026-12-02`, `a1ae8cf4…`); an explicit `--image` warns unless `--sha256` is given. |
| 3 payload excludes | `.venv*`, `.uv-python`, `build`, `dist`, `.serena` | Done in both the image builder and the native installer. |
| 3 provision script | `provision-image.sh` | Done, rootless, with `mdir`/`mtype` verification and no secret ever printed. |
| 4 Forgejo | `ci.yml`, `container.yml`, `image.yml` | Done. Actions are fully qualified `https://data.forgejo.org/...@tag`; artifacts use `forgejo/upload-artifact@v4`, releases `actions/forgejo-release@v2.13.4`. Registry host derived from `FORGEJO_SERVER_URL`. |
| 4 GitHub | same artifacts on GitHub | Added at the user's request: `.github/workflows/container.yml` (ghcr.io, qemu via `docker/setup-qemu-action`, metadata/buildx/login actions) and `.github/workflows/image.yml` (artifact + `softprops/action-gh-release`). The credential/payload check moved to the shared `scripts/check-generic-image.py` used by both forges. |
| 4 remote | add the Forgejo remote | **Not done** (the remote URL is not known here); GitHub stays a remote and `.github/workflows/ci.yml` is kept. |

### Verification performed here

- `make check`: ruff, format and 253 unit tests (2 e2e skipped without a base).
- Real end-to-end run against the **downloaded** pinned release image:
  `build-image.sh --generic` succeeded with the checksum verified, the boot
  partition had no credential files, `provision-image.sh --display-model v2`
  wrote the marker and credential files, the rendered config loaded with
  `load_config` (V2, 2 MHz SPI), and a second provisioning was refused;
  `image-firstboot.sh -u` refused the unprovisioned tree and proceeded on the
  provisioned one.
- The `image.yml` credential check was run against both images (generic passes,
  provisioned fails). It ignores Raspberry Pi OS's stock commented-out
  `network-config`.
- Updater, install.sh (container branch), image builder, provisioner, workflows:
  static/unit tests (no Docker daemon, systemd or hardware available here).

### Not verified here

- Device diagnosis (Phase 0) and any physical display/container/update check.
- Building the Raspbian trixie base and the ARMv6 image (no usable container
  runtime in this environment; CI has to run them).
- Shellcheck (not installed and not fetchable offline here); CI runs it.
- Forgejo runner capabilities (Docker socket, binfmt, artifact size).
