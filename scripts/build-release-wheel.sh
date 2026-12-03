#!/usr/bin/env bash
# Build the application wheel for a release with the git tag as its version.
#
# `pyproject.toml` carries a static version because a git archive has no tags
# for setuptools-scm to read; this script copies the repository (without .git
# or local artifacts), rewrites `version` and `__version__` in the copy, and
# builds the wheel there.  The repository itself is never modified.
#
# Usage:
#   ./scripts/build-release-wheel.sh                 # version from git describe
#   ./scripts/build-release-wheel.sh --version 1.2.3
#   ./scripts/build-release-wheel.sh --out dist
#
# CI passes the tag explicitly; a plain checkout gets a PEP 440 local version
# (e.g. 0.1.0.dev3+gabc1234) so a development wheel is never mistaken for a
# release.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${ROOT}/dist"
VERSION=""
PYTHON="${PYTHON:-python3}"

log() { printf '\033[1;36m[release-wheel]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[release-wheel]\033[0m %s\n' "$*" >&2; exit 1; }

while [ "$#" -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift 2 ;;
    --out) OUT_DIR="$2"; shift 2 ;;
    --python) PYTHON="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

if [ -z "$VERSION" ]; then
  if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
    VERSION="$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || true)"
    # v1.2.3 -> 1.2.3; a bare SHA or a dirty tree becomes a local version.
    case "$VERSION" in
      v*) VERSION="${VERSION#v}" ;;
      *) VERSION="0.1.0.dev0+g${VERSION//[^A-Za-z0-9.]/}" ;;
    esac
  else
    die "no --version and not a git checkout"
  fi
fi
# Normalise a leading v and reject shell-hostile values.
VERSION="${VERSION#v}"
[[ "$VERSION" =~ ^[0-9][0-9A-Za-z.+-]*$ ]] || die "invalid version: ${VERSION}"

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/domogotchi-release.XXXXXX")"
cleanup() { rm -rf "$WORKDIR"; }
trap cleanup EXIT

log "Copying the source tree (version ${VERSION})"
tar \
  --exclude='.git' --exclude='.venv*' --exclude='.uv-python' --exclude='.uv-cache' \
  --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.ruff_cache' \
  --exclude='.tmp-research' --exclude='build' --exclude='dist' --exclude='.serena' \
  --exclude='simulator-frames' --exclude='*.img' --exclude='*.img.xz' \
  -C "$ROOT" -cf - . | tar -C "$WORKDIR" -xf -

log "Stamping version ${VERSION}"
sed -i 's/^version = .*/version = "'"${VERSION}"'"/' "$WORKDIR/pyproject.toml"
sed -i 's/^__version__ = .*/__version__ = "'"${VERSION}"'"/' "$WORKDIR/src/domogotchi/__init__.py"
grep -q "^version = \"${VERSION}\"" "$WORKDIR/pyproject.toml" || die "could not stamp pyproject.toml"
grep -q "^__version__ = \"${VERSION}\"" "$WORKDIR/src/domogotchi/__init__.py" || die "could not stamp __init__.py"

mkdir -p "$OUT_DIR"
log "Building the wheel"
if ! "$PYTHON" -m build --wheel --no-isolation --outdir "$OUT_DIR" "$WORKDIR" >&2; then
  die "python -m build failed (pip install build wheel setuptools)"
fi
wheel="$(find "${OUT_DIR}" -maxdepth 1 -name "domogotchi-${VERSION}-*.whl" -print -quit)"
[ -n "$wheel" ] || die "expected wheel not found in ${OUT_DIR}"
log "wheel: ${wheel}"

# A stable, path-independent name for Dockerfile COPY.
cp "$wheel" "${OUT_DIR}/domogotchi-py3-none-any.whl"
log "copied to ${OUT_DIR}/domogotchi-py3-none-any.whl"
