"""The version is static and every build/release path stamps it explicitly."""

from __future__ import annotations

import importlib.metadata
import re
import subprocess
from pathlib import Path

import pytest

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # Python 3.9/3.10 (the project supports >=3.9)
    import tomli as tomllib

from domogotchi import __version__
from domogotchi.cli import main

ROOT = Path(__file__).resolve().parents[2]
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[a-z0-9.+-]*)?$", re.IGNORECASE)


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_version_is_static():
    """git archives drop .git, so the build version is in pyproject.toml."""
    metadata = _pyproject()["project"]
    assert metadata["version"] == __version__
    assert "dynamic" not in metadata
    assert "setuptools-scm" not in " ".join(_pyproject()["build-system"]["requires"])


def test_version_is_pep440_shaped():
    assert VERSION_RE.match(__version__), __version__


def test_cli_version_matches_module(capsys):
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_installed_metadata_matches():
    try:
        metadata_version = importlib.metadata.version("domogotchi")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("domogotchi is not installed in this interpreter")
    assert metadata_version == __version__


def test_container_build_stamps_the_version():
    """CI stamps the git tag into a copy of the tree before building the wheel."""
    script = (ROOT / "scripts" / "build-release-wheel.sh").read_text(encoding="utf-8")
    assert "pyproject.toml" in script and "__init__.py" in script
    assert "--version" in script
    assert "WORKDIR" in script  # builds in a copy, never in the repository
    dockerfile = (ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG VERSION" in dockerfile


def test_release_wheel_carries_the_tagged_version(tmp_path):
    """The built wheel reports the requested version, not the static default."""
    if not (ROOT / ".venv" / "bin" / "python").is_file():
        pytest.skip("no .venv to provide build tools")
    result = subprocess.run(
        [
            str(ROOT / "scripts" / "build-release-wheel.sh"),
            "--version",
            "v9.8.7",
            "--out",
            str(tmp_path),
            "--python",
            str(ROOT / ".venv" / "bin" / "python"),
        ],
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    wheel = tmp_path / "domogotchi-py3-none-any.whl"
    assert wheel.is_file()
    import zipfile

    with zipfile.ZipFile(wheel) as archive:
        init = archive.read("domogotchi/__init__.py").decode()
    assert '__version__ = "9.8.7"' in init
    # The repository itself is never rewritten.
    assert __version__ == "0.1.0"
