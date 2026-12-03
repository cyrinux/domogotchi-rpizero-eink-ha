# Domogotchi application image — the "payload", like the pwnagotchi image.
#
# Target hardware: Raspberry Pi Zero W Rev 1.1 (ARMv6, 512 MB).  Debian armhf
# and the official `python` images are arm/v7 and crash on ARMv6, so the base
# is our own Raspbian trixie rootfs (see docker/base/).
#
# Layer order is deliberate: the base, then every runtime dependency, then the
# pure-Python application wheel LAST.  An update therefore only downloads the
# final (tiny) layer.
#
# Build:
#   docker build --platform linux/arm/v6 -t domogotchi:latest .
#   docker buildx build --platform linux/arm/v6 -t domogotchi:vX.Y.Z --push .
#
# Run contract (see systemd/domogotchi-docker.service):
#   docker run --rm --name domogotchi --network host \
#     --device /dev/spidev0.0 --device /dev/gpiochip0 --device /dev/gpiomem \
#     --device /dev/i2c-1 --read-only --tmpfs /run/domogotchi \
#     -e LG_WD=/run/domogotchi -e GPIOZERO_PIN_FACTORY=lgpio \
#     -v /etc/domogotchi:/etc/domogotchi:ro -v /var/lib/domogotchi:/var/lib/domogotchi \
#     --env-file /etc/domogotchi/secrets.env domogotchi:latest
FROM domogotchi-base:trixie

LABEL org.opencontainers.image.title="Domogotchi" \
      org.opencontainers.image.description="A virtual pet for your smart home on a Waveshare e-paper HAT" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/cyrinux/domogotchi-rpizero-eink-ha"

# Runtime dependencies, identical to scripts/install.sh: Debian packages avoid
# compiling native wheels on the ARMv6 Zero.  They live in this layer so an
# application update does not reinstall them.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 python3-pil python3-yaml python3-spidev python3-gpiozero \
      python3-lgpio python3-rpi-lgpio python3-paho-mqtt python3-smbus2 \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/*

# Dedicated unprivileged account (gid/uid 997 to match the host groups the
# docker unit joins) and the directories shared with the host.
RUN groupadd --system --gid 997 domogotchi \
 && useradd --system --uid 997 --gid 997 --home-dir /var/lib/domogotchi \
      --shell /usr/sbin/nologin domogotchi \
 && install -d -o domogotchi -g domogotchi -m 0750 /var/lib/domogotchi \
 && install -d -o root -g domogotchi -m 0755 /etc/domogotchi \
 && install -d -o domogotchi -g domogotchi -m 0770 /run/domogotchi

# The wheel is built on the CI host.  `pyproject.toml` carries a static version
# because a git archive has no tags to derive it from; CI stamps the git tag
# into it before building the wheel (the archive is a copy, the repository is
# never touched), so `domogotchi version` matches the image tag.
ARG WHEEL=dist/domogotchi-py3-none-any.whl
# The version the wheel was stamped with; CI passes the tag it is building.
# The build fails when they disagree, so an image can never be tagged vX.Y.Z
# while reporting a different `domogotchi version`.
ARG VERSION=0.0.0
COPY ${WHEEL} /tmp/domogotchi.whl
# Debian trixie's python3 is externally managed (PEP 668); the wheel is pure
# Python with no dependencies to install, so break-system-packages is safe and
# keeps the layer tiny.
RUN python3 -m pip install --no-cache-dir --no-deps --break-system-packages /tmp/domogotchi.whl \
 && if [ "${VERSION}" != "0.0.0" ]; then
      installed="$(domogotchi version)";
      echo "wheel version: ${installed} (expected ${VERSION})";
      [ "${installed}" = "${VERSION}" ] || { echo "version mismatch: build-release-wheel.sh --version ${VERSION} first" >&2; exit 1; };
    fi \
 && rm -f /tmp/domogotchi.whl

WORKDIR /var/lib/domogotchi

# Log to stdout/stderr only; Docker captures it into the systemd journal.
ENV DOMOGOTCHI_CONTAINER=1 \
    LG_WD=/run/domogotchi \
    GPIOZERO_PIN_FACTORY=lgpio \
    PYTHONUNBUFFERED=1

USER domogotchi

# `run` by default; `--config` is explicit so `docker run IMAGE
# validate-config` and friends work as expected.
ENTRYPOINT ["domogotchi"]
CMD ["run", "--config", "/etc/domogotchi/config.yaml"]
