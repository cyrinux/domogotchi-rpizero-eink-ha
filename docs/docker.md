# Docker payload

Pwnagotchi shipped as a container image: updating meant `docker pull`, not a
reflash. Domogotchi can do the same. The application image (the "payload")
contains the app and its runtime dependencies; the host keeps only
configuration, state and the systemd units that start the container.

The native installer remains the simplest path and needs no container runtime.
Both modes share the same `config.yaml`, MQTT topics and Home Assistant
discovery.

## Why a custom base image

| Base | Result on a Pi Zero W (ARMv6) |
| --- | --- |
| Debian `armhf` (arm/v7) | SIGILL: ARMv6 has no ARMv7 instructions |
| official `python` image (arm/v7) | same |
| balena `raspberrypi` | no longer maintained |
| **Raspbian trixie armhf, built here** | armv6l userspace, same packages as `scripts/install.sh` |

`docker/base/build-rootfs.sh` builds a minbase Raspbian trixie rootfs with
`mmdebstrap --architectures=armhf` from `raspbian.raspberrypi.com` (plain
HTTP: that host refuses HTTPS, as Raspbian's own `sources.list` shows), then
installs the runtime dependency set (`python3`, `python3-pil`, `python3-yaml`,
`python3-spidev`, `python3-gpiozero`, `python3-lgpio`, `python3-rpi-lgpio`,
`python3-paho-mqtt`, `python3-smbus2`) and imports it as
`domogotchi-base:<date>` with platform `linux/arm/v6`.

`python3-lgpio` and `python3-rpi-lgpio` are **not** in Raspbian or Debian
trixie; they come from Raspberry Pi's own archive (`archive.raspberrypi.com`),
which is where Raspberry Pi OS installs them from. The base build adds that
archive for its second install pass, and `scripts/install.sh` adds it too when
the packages are missing — without lgpio, gpiozero has no pin factory and the
panel cannot be driven, so this is not an optional package.
`docker/base/Dockerfile` wraps that rootfs in a `FROM scratch` image so the
base carries image metadata (PATH, labels) and its platform.

The base is rebuilt **monthly**, not on every push: pulling it on the device is
the expensive part of an update. Application changes only rebuild the final
wheel layer.

## Image layout

```text
docker/Dockerfile
  FROM domogotchi-base:trixie          base + runtime packages   (changes monthly)
  RUN apt-get install …                Debian runtime packages
  RUN useradd domogotchi (uid 997)
  COPY dist/domogotchi-py3-none-any.whl + pip install --no-deps   (changes per release)
```

Because the wheel is the last layer, `docker pull` for a new release downloads
only that layer. The image runs as non-root uid/gid `997`, logs to stdout
(`DOMOGOTCHI_CONTAINER=1` disables the rotated log file, Docker captures the
output into the journal), and defaults to
`ENTRYPOINT ["domogotchi"]` / `CMD ["run", "--config", "/etc/domogotchi/config.yaml"]`.

## Run contract

`systemd/domogotchi-docker.service` runs:

```text
docker run --rm --name domogotchi --network host \
  --device /dev/spidev0.0 --device /dev/gpiochip0 --device /dev/gpiomem --device /dev/i2c-1 \
  --group-add <host gpio/spi/i2c GIDs> --user 997:997 \
  --cap-drop ALL --security-opt no-new-privileges \
  --read-only --tmpfs /run/domogotchi -e LG_WD=/run/domogotchi -e GPIOZERO_PIN_FACTORY=lgpio \
  -v /etc/domogotchi:/etc/domogotchi:ro -v /var/lib/domogotchi:/var/lib/domogotchi \
  --env-file /etc/domogotchi/secrets.env ${IMAGE}:${TAG}
```

- **Host networking** is required for Wi-Fi RSSI (`/proc/net/wireless`) and
  the hostname in telemetry; there is no port to publish.
- **Devices**: the panel needs SPI, GPIO and `/dev/gpiomem`; the PiSugar/INA219
  battery needs `i2c-1`.
- **Groups**: `scripts/install.sh --docker` replaces the placeholder GIDs with
  the host's `gpio`, `spi` and `i2c` group ids.
- `IMAGE` and `TAG` come from `/etc/domogotchi/container.env`
  (written by `install.sh --docker`).
- `--read-only` with a `tmpfs` for `/run/domogotchi`: lgpio writes its
  notification pipes into `LG_WD`, nothing else needs to be writable except the
  bind-mounted state directory.

**If the panel misbehaves inside the container**, run the unit once with
`--privileged` (what pwnagotchi used) to separate driver problems from
device-access problems, then tighten again. `domogotchi display-test` run
inside the container is a quick check; `domogotchi doctor` reports GPIO device
access, the pin factory and the lgpio working directory.

## Installing

```bash
git clone https://github.com/cyrinux/domogotchi-rpizero-eink-ha.git
cd domogotchi
sudo ./scripts/install.sh --docker --container-tar /boot/firmware/domogotchi-image.tar.gz
# or, without a local tarball:
sudo ./scripts/install.sh --docker
```

`install.sh --docker`:

1. installs `docker.io` (and leaves `docker.service` enabled),
2. creates the `gpio`/`spi`/`i2c` groups and `/var/lib/domogotchi` owned by
   uid/gid 997,
3. enables SPI and I2C in `config.txt` (backup kept),
4. writes `/etc/domogotchi/config.yaml` (root-owned, world-readable inside the
   container) and `secrets.env`,
5. loads the tarball or pulls `${IMAGE}:${TAG}`,
6. removes any native `domogotchi.service`, installs and enables the container
   unit plus the daily update timer.

Run it again to upgrade the host side; run `scripts/domogotchi-update` to
upgrade the image.

## Updates and rollback

`scripts/domogotchi-update` (installed as `/usr/local/bin/domogotchi-update`,
run daily by `systemd/domogotchi-update.timer`, or by hand):

1. `docker pull ${IMAGE}:${TAG}`;
2. tags the image the healthy container is running as `:previous`;
3. if the pulled image differs, restarts the container unit;
4. if the container is not up after 90 s, tags `:previous` back to the release
   tag, restarts and tries again; a failed rollback exits 2;
5. `docker image prune -f` once the new container is healthy.

`--force` restarts even when the digest is unchanged. A failed pull keeps the
running version and exits non-zero, which marks the timer unit failed:

```bash
systemctl list-timers domogotchi-update.timer
journalctl -u domogotchi-update.service -n 50
```

Manual rollback: `docker tag domogotchi:previous domogotchi:latest` then
`sudo systemctl restart domogotchi-docker`.

## Versioning and tags

The application version lives in `pyproject.toml`. Git tags cannot be the
source of truth on their own: the SD-card payload and CI build from a git
archive, which has no `.git`, so `setuptools-scm` would silently produce
`0.0.0` wheels. Instead `scripts/build-release-wheel.sh --version <tag>` copies
the tree, stamps `pyproject.toml` and `__init__.py` in the copy and builds the
wheel there, so `domogotchi version` inside the image matches the image tag.
Image tags are:

- `vX.Y.Z` — a release tag;
- `latest` — what devices that do not pin a tag follow;
- the commit SHA — for reproducing a specific build.

`/etc/domogotchi/container.env` selects which tag a device follows.

## Building locally

Building for ARMv6 on an aarch64/amd64 workstation needs qemu user emulation:

```bash
docker run --privileged --rm tonistiigi/binfmt --install arm/v6
sudo ./docker/base/build-rootfs.sh            # once a month (root)
cp docker/base/domogotchi-base-$(date -u +%F).tar docker/base/domogotchi-base.tar
docker buildx build --platform linux/arm/v6 -f docker/base/Dockerfile \
  -t domogotchi-base:trixie docker/base/
./scripts/build-release-wheel.sh --version "$(git describe --tags)"
docker build --platform linux/arm/v6 -t domogotchi:latest .
docker run --rm --platform linux/arm/v6 domogotchi:latest version
```

CI does the same steps on Forgejo Actions (`.forgejo/workflows/`) and GitHub
Actions (`.github/workflows/`); see [CI](ci.md). The image is published to the
Forgejo container registry as `{server}/{owner}/{repo}` and to `ghcr.io` as
`ghcr.io/{owner}/{repo}`.

## Limits

- **Not validated on physical hardware by this repository.** CI builds the
  image and smoke-tests `version`, `validate-config` and `render` under qemu;
  SPI/GPIO only exist on the device.
- Docker on a 512 MB ARMv6 board under trixie is untested here; if it proves
  too heavy, podman with a quadlet unit can run the same image.
- lgpio inside a container with only `--device` access is untested;
  `--privileged` is the known-good reference from pwnagotchi.
- The container still writes runtime state to `/var/lib/domogotchi` (bind
  mount), so it survives container restarts and updates.
