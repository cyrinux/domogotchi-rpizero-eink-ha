# Continuous integration

The project builds and tests on two forges, with equivalent workflows:

| | Forgejo Actions | GitHub Actions |
| --- | --- | --- |
| Directory | `.forgejo/workflows/` | `.github/workflows/` |
| CI | `ci.yml` | `ci.yml` |
| Container image | `container.yml` → `{server}/{owner}/{repo}` | `container.yml` → `ghcr.io/{owner}/{repo}` |
| Base image | `container.yml` `base` job → `{server}/{owner}/{repo}-base` | `container.yml` `base` job → `ghcr.io/{owner}/{repo}-base` |
| SD image | `image.yml` | `image.yml` |
| Release assets | `actions/forgejo-release` | `softprops/action-gh-release` |
| Credential check | `scripts/check-generic-image.py` | `scripts/check-generic-image.py` |

Both forges build the same ARMv6 image from the same `docker/Dockerfile` and
the same generic SD image, and both verify the boot partition with the shared
checker before publishing.

**First run:** the container workflow pulls a monthly base image that does not
exist until the `base` job has run once. Start it manually — Forgejo: run
`container.yml` with `build_base=true`; GitHub: Actions → *Container image* →
*Run workflow* with `build_base` checked. Monthly schedules rebuild it after
that.

## Forgejo Actions

## Runner requirements

| Need | Why |
| --- | --- |
| Docker or Podman backend | every job runs in an explicit job container |
| `tonistiigi/binfmt` with `arm/v6` | the workstation is usually ARMv8; many ARMv8 cores cannot execute ARMv6 code natively, so the container image is built and tested under qemu |
| Network access | base images, apt, pip, the pinned Raspberry Pi OS download |
| Large artifact allowance | the SD image artifact is ~600 MB (the `.img.xz`) |
| Secrets | `REGISTRY_TOKEN` (a user token with package write scope) and `REGISTRY_USER` (its username) |

Nothing instance-specific is hard-coded: the registry host is derived from the
runner-provided `FORGEJO_SERVER_URL` and the image is named after the
repository, `"{server}/{owner}/{repo}"`, which auto-links it to the repository's
Packages tab. For a separate base image the convention is
`"{server}/{owner}/{repo}-base"`.

Every `uses:` is written as a fully qualified URL
(`https://data.forgejo.org/...@tag`) because Forgejo prefixes bare references
with `DEFAULT_ACTIONS_URL`, which an administrator may change.

## Workflows

### `ci.yml`

Port of the GitHub workflow:

- **lint**: ruff check/format and shellcheck (`scripts/*.sh`,
  `docker/base/build-rootfs.sh`, `scripts/domogotchi-update`) on
  `python:3.12-bookworm`;
- **test**: unit and snapshot tests on the Python 3.9 / 3.11 / 3.12 / 3.13
  container images (one job per version instead of setup-python). GitHub runs
  the same matrix, but pins Python 3.9 to `ubuntu-24.04`: `ubuntu-latest` is
  now 26.04, for which setup-python ships no Python 3.9 build;
- **integration**: Mosquitto from distro packages (no sudo);
- **simulator-smoke**: validate, render and preview;
- **build**: sdist/wheel, the release wheel stamped with `git describe`, and an
  install-from-wheel check;
- **image-e2e**: downloads the pinned Raspberry Pi OS image, checks its
  SHA256, builds the generic SD image and provisions it, verifying the boot
  partition with `mdir`/`mtype` (`pytest -m e2e`).

### `container.yml`

On push to `main`, on `v*` tags and manually:

1. registers qemu-arm binfmt;
2. builds the release wheel with the tag as version;
3. pulls the monthly base image (`...-base:<YYYY-MM>`, falling back to
   `...-base:latest`);
4. `buildx build --platform linux/arm/v6` and pushes `vX.Y.Z`, `latest` and
   `sha-<12>` tags;
5. smoke-tests the pushed image under qemu: `version`, `validate-config` and
   `render`.

A scheduled job (first of the month, 04:00 UTC, and manual) rebuilds the
Raspbian trixie base image with `docker/base/build-rootfs.sh`, pushes it as
`...-base:<YYYY-MM>` and `...-base:latest`, and checks the Python imports.

### `image.yml`

On `v*` tags and manual dispatch:

1. pulls the container image for the tag (or `latest`);
2. `docker save` it, then `scripts/build-image.sh --container-image … --xz`;
3. writes the `.sha256`;
4. fails if the boot partition contains any credential file, an active
   `network-config`, or lacks the first-boot hook, the container tarball and the
   host bundle (the stock, fully commented-out Raspberry Pi OS
   `network-config` is not a credential);
5. uploads the `.img.xz` and `.sha256` as an artifact (Forgejo's
   `forgejo/upload-artifact@v4`; GitHub's v4 artifact action does not work on
   Forgejo);
6. on a tag, attaches both files to the release with
   `actions/forgejo-release@v2.13.4`.

## Release checklist

1. Bump `version` in `pyproject.toml` and `__version__` in
   `src/domogotchi/__init__.py`, update `CHANGELOG.md`.
2. Commit, then `git tag -a vX.Y.Z -m "Domogotchi vX.Y.Z"` and push the tag.
3. `container.yml` publishes `vX.Y.Z`, `latest` and `sha-*`.
4. `image.yml` builds and attaches `domogotchi-generic.img.xz` and its checksum;
   verify with `mdir`/`mtype` that the boot partition has no credentials.
5. Devices running `domogotchi-update` pull within a day (or `sudo
   domogotchi-update` immediately); devices on `:previous` rollbacks are safe.

## Python 3.9

Python 3.9 reached end of life in October 2025, but it is still the version
Raspberry Pi OS **Bullseye** ships, so the project keeps supporting it:

- GitHub's `ubuntu-latest` (26.04) has no setup-python build for 3.9, so that
  matrix entry pins `ubuntu-24.04`. `tests/unit/test_github_workflows.py`
  checks the pin against GitHub's published versions manifest.
- Tests run on 3.9 in CI; `tomllib` is 3.11+, so the version test falls back
  to `tomli` (declared in the `dev` extra for Python < 3.11).
- If 3.9 support is dropped later, update `requires-python`, the classifiers,
  the CI matrices and the docs together, and note it in `CHANGELOG.md`.

## Release versions

CI builds the wheel from `git describe --tags --always`. This repository has
no tags yet, so that returns a bare commit SHA, which is not PEP 440 and makes
setuptools fail with `project.version must be pep440` (this broke the container
workflow). `scripts/build-release-wheel.sh` now normalises every shape:

| `git describe` output | wheel version |
| --- | --- |
| `v1.2.3` | `1.2.3` |
| `v1.2.3-4-g8be2ed7` | `1.2.3.post4+g8be2ed7` |
| `8be2ed7` | `0.1.0.dev0+8be2ed7` |
| `8be2ed7-dirty` | `0.1.0.dev0+8be2ed7.dirty` |

The script prints `RELEASE_VERSION=<version>` as its last line; the container
workflows capture it and pass it as the Dockerfile `VERSION` build-arg, which
asserts `domogotchi version` equals it. Both container workflows check out with
`fetch-depth: 0` so `git describe --tags` can see tags.

Cut a real release with an annotated tag (`git tag -a vX.Y.Z`), otherwise
images get development versions.

## Mosquitto integration tests

GitHub's `ubuntu-latest` (Ubuntu 26.04) ships an **AppArmor profile** at
`/etc/apparmor.d/mosquitto` that confines `/usr/sbin/mosquitto`:

```text
profile mosquitto /usr/sbin/mosquitto {
  file @{etc_ro}/mosquitto/* r,          # flat: no subdirectories
  file @{etc_ro}/mosquitto/conf.d/ r,
  file @{etc_ro}/mosquitto/conf.d/** r,
  file @{etc_ro}/mosquitto/ca_certificates/** r,
  file @{etc_ro}/mosquitto/certs/** r,
  file /var/lib/mosquitto/mosquitto.db rwk,
  file /var/log/mosquitto/mosquitto.log w,
}
```

A config anywhere else — pytest's `tmp_path`, `/tmp`, `$HOME`, `/var/tmp`, or
even `/etc/mosquitto/diag/` (a subdirectory, which `*` does not match) — is
denied. The broker exits with `Error: Unable to open config file …`, which
every test then reported as "did not listen". This was proven from the run
logs: identical 0777 files failed in all those locations, `strace` showed
`openat(..., O_RDONLY) = -1 EACCES` for files owned by the same user, and a
config in `/etc/mosquitto/conf.d/` started mosquitto 2.0.22 normally.

The integration tests therefore stage every broker file (config, password
file, TLS cert/key) into `/etc/mosquitto/conf.d/` with a unique
`domogotchi-test-*` name via `sudo`, when the profile is present, and remove
it in `stop_broker()`. Without the profile (a local desktop, the Forgejo test
container) the files stay in pytest's tmp dir, so local runs are unchanged.

The broker helpers also fail fast with mosquitto's own stderr and exit status
when it exits early, and refuse a listener that belongs to another process (a
stale broker from a previous test would otherwise "start" while it actually
died with "Address already in use"). Brokers log to stdout, because
`/var/log/mosquitto` is the only writable log destination the profile allows.

## Known gaps (runner capabilities are unknown here)

- Docker socket access inside jobs and binfmt registration are assumed; the
  first step fails loudly if they are missing.
- The artifact size limit for a ~600 MB `.img.xz` must allow the file.
- `mmdebstrap` in the base job needs root (the `sudo` in that step) and network
  access to `raspbian.raspberrypi.com`.
