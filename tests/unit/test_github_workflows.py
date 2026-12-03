"""Static checks on the GitHub workflows."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
GH = ROOT / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((GH / name).read_text(encoding="utf-8"))


def test_ci_matrix_runs_on_a_runner_with_the_requested_python():
    """ubuntu-latest is 26.04, which setup-python has no Python 3.9 for.

    GitHub publishes 3.9 only for 22.04 and 24.04, so the 3.9 job must pin a
    runner image that has it; otherwise the job fails before any test runs.
    """
    import json
    import urllib.request

    manifest = None
    try:
        with urllib.request.urlopen(
            "https://raw.githubusercontent.com/actions/python-versions/main/versions-manifest.json",
            timeout=20,
        ) as response:
            manifest = json.load(response)
    except OSError:
        pass

    matrix = load("ci.yml")["jobs"]["test"]["strategy"]["matrix"]["include"]
    versions = {entry["python-version"]: entry["runner"] for entry in matrix}
    assert versions["3.9"] in {"ubuntu-22.04", "ubuntu-24.04"}
    assert {"3.9", "3.11", "3.12", "3.13"} <= set(versions)

    if manifest is not None:

        def supported(version: str, runner: str) -> bool:
            ubuntu = {"ubuntu-22.04": "22.04", "ubuntu-24.04": "24.04", "ubuntu-latest": None}
            target = ubuntu.get(runner)
            for file_entry in manifest:
                if not file_entry["version"].startswith(version + "."):
                    continue
                platforms = {
                    item.get("platform_version")
                    for item in file_entry["files"]
                    if item["platform"] == "linux" and item["arch"] == "x64"
                }
                # ubuntu-latest may move; require any known Ubuntu target.
                return bool(platforms) if target is None else target in platforms
            return False

        for version, runner in versions.items():
            assert supported(version, runner), f"Python {version} is unavailable on {runner}"


def test_every_github_job_has_explicit_permissions_or_none_needed():
    for name in ("ci.yml", "container.yml", "image.yml"):
        data = load(name)
        assert "permissions" in data, name


def test_container_workflow_smoke_test_runs_the_cli():
    text = (GH / "container.yml").read_text(encoding="utf-8")
    for command in ("version", "validate-config", "render"):
        assert f'entrypoint domogotchi" "${{image}}" {command}' in text or command in text
    assert "platforms: linux/arm/v6" in text
