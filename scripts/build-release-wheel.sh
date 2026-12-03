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

if [ -z "$VERSION" ] && ! git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  die "no --version and not a git checkout"
fi

# Normalise ANY input to a PEP 440 version. `--version` is often fed from
# `git describe --tags --always`, which returns a bare commit SHA when the
# repository has no tags yet (as this one did): "8be2ed7" is not PEP 440 and
# setuptools rejects it. Tags ("v1.2.3" -> "1.2.3") and tag-derived versions
# ("v1.2.3-4-g8be2ed7" -> "1.2.3.post4+g8be2ed7") are kept readable; anything
# else becomes a 0.x development version carrying the SHA.
raw="${VERSION:-$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || true)}"
[ -n "$raw" ] || die "could not determine a version (no tags and no --version)"
case "$raw" in
  v*) raw="${raw#v}" ;;
esac
if [[ "$raw" =~ ^[0-9]+(\.[0-9]+)*$ ]]; then
  VERSION="$raw"
elif [[ "$raw" =~ ^([0-9]+(\.[0-9]+)*)-([0-9]+)-g([0-9a-f]+)$ ]]; then
  VERSION="${BASH_REMATCH[1]}.post${BASH_REMATCH[3]}+g${BASH_REMATCH[4]}"
else
  # Bare SHA (optionally "-dirty" or other decorations): keep the hex commit
  # as the local label and flag a dirty tree, which git describe encodes.
  sha="$(printf '%s' "$raw" | tr '[:upper:]' '[:lower:]' | sed -n 's/^\([0-9a-f]\{4,\}\).*/\1/p')"
  sha="${sha:-$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo 0000000)}"
  VERSION="0.1.0.dev0+${sha}"
  case "$raw" in
    *dirty*) VERSION="${VERSION}.dirty" ;;
  esac
fi
# Validate with Python's own PEP 440 parser when it is importable (`packaging`
# is not guaranteed on minimal CI images); bash nested-group regexes are easy
# to get subtly wrong, and setuptools would only reject it later.
if "$PYTHON" -c 'import packaging.version' >/dev/null 2>&1; then
  if ! "$PYTHON" -c 'import sys; from packaging.version import Version; Version(sys.argv[1])' \
      "$VERSION" >/dev/null 2>&1; then
    die "could not derive a PEP 440 version from '${raw}' (got '${VERSION}'); pass --version vX.Y.Z"
  fi
fi
[[ "$VERSION" =~ ^[0-9][0-9A-Za-z.+-]*$ ]] \
  || die "invalid version characters in '${VERSION}' (derived from '${raw}')"
log "version ${raw} -> ${VERSION}"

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
# Machine-readable line, printed last so CI can capture it with `tail -1`:
# it is what the Dockerfile compares against `domogotchi version`.
printf 'RELEASE_VERSION=%s\n' "${VERSION}"
