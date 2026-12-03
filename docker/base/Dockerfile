# Scratch-only base image built from the rootfs produced by
# docker/base/build-rootfs.sh.  It only adds the image metadata a rootfs tar
# does not carry (PATH, entrypoint, platform hints) — no packages, so pulling
# it on the device is a single layer.
#
# A scratch image built from a tar has no platform metadata, so it must be
# built with an explicit --platform; buildx records it in the manifest.
#
# Build (CI, with qemu-arm binfmt registered):
#   cp docker/base/domogotchi-base-<date>.tar docker/base/domogotchi-base.tar
#   docker buildx build --platform linux/arm/v6 \
#     -f docker/base/Dockerfile -t domogotchi-base:<date> docker/base/
FROM scratch

ARG ROOTFS=domogotchi-base.tar
ARG TARGETPLATFORM=linux/arm/v6
# The rootfs tar must be in the build context (docker/base/).
ADD ${ROOTFS} /

ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive

# Document what this image can run on: the kernel comes from the host Pi Zero W
# (armv6l), so it must never be run on an arm/v7-only kernel.
LABEL org.opencontainers.image.title="Domogotchi base (Raspbian trixie armhf)" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.description="Minimal Raspbian trixie armhf rootfs for ARMv6 (Raspberry Pi Zero W)"

CMD ["/bin/sh"]
