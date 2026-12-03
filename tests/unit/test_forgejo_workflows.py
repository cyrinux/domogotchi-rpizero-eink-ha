"""Static checks on the Forgejo Actions workflows (no runner required)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / ".forgejo" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def triggers(data: dict) -> list[str]:
    # PyYAML parses the bare `on:` key as boolean True.
    value = data.get("on", data.get(True))
    return list(value) if isinstance(value, dict) else [value]


def steps(data: dict) -> list[dict]:
    return [step for job in data["jobs"].values() for step in job.get("steps", [])]


def test_all_workflows_exist_and_parse():
    assert {path.name for path in WF.glob("*.yml")} == {"ci.yml", "container.yml", "image.yml"}
    for name in ("ci.yml", "container.yml", "image.yml"):
        assert load(name)["jobs"]


def test_every_action_is_a_fully_qualified_forgejo_url():
    # Forgejo prefixes bare refs with DEFAULT_ACTIONS_URL, which administrators
    # may change; fully qualified URLs (with a tag) are the documented practice.
    for name in ("ci.yml", "container.yml", "image.yml"):
        for step in steps(load(name)):
            if "uses" in step:
                assert step["uses"].startswith("https://data.forgejo.org/"), step["uses"]
                assert "@" in step["uses"].split("/")[-1], step["uses"]


def test_artifact_and_release_actions_are_the_forgejo_ones():
    ci = (WF / "ci.yml").read_text(encoding="utf-8")
    image = (WF / "image.yml").read_text(encoding="utf-8")
    # GitHub's v4 artifact action does not work on Forgejo.
    assert "actions/upload-artifact" not in ci + image
    assert "https://data.forgejo.org/forgejo/upload-artifact@v4" in image
    assert "https://data.forgejo.org/actions/forgejo-release@v" in image


def test_no_github_only_python_setup():
    for name in ("ci.yml", "container.yml", "image.yml"):
        data = load(name)
        for step in steps(data):
            assert "setup-python" not in step.get("uses", ""), step


def test_ci_jobs_have_an_explicit_container_image():
    data = load("ci.yml")
    for job, spec in data["jobs"].items():
        assert spec.get("container", {}).get("image"), job
    # shellcheck and mosquitto come from apt inside the container (no sudo).
    text = (WF / "ci.yml").read_text(encoding="utf-8")
    assert "apt-get install -y -qq --no-install-recommends shellcheck" in text
    assert "mosquitto" in text
    assert "sudo apt-get" not in text
    assert '-m "not e2e"' in text  # the e2e job downloads a 540 MB image


def test_container_workflow_registers_binfmt_and_pushes_to_the_registry():
    text = (WF / "container.yml").read_text(encoding="utf-8")
    assert "tonistiigi/binfmt --install arm/v6" in text
    assert "docker buildx build --platform linux/arm/v6" in text
    # The registry host is derived from the server URL, never hard-coded.
    assert "${FORGEJO_SERVER_URL}/${FORGEJO_REPOSITORY}" in text
    for hardcoded in ("github.com", "codeberg.org", "https://forgejo."):
        assert hardcoded not in text.replace("${{", ""), hardcoded
    assert "version" in text and "validate-config" in text and "render" in text
    data = load("container.yml")
    assert triggers(data) == ["push", "workflow_dispatch", "schedule"]
    assert "base" in data["jobs"]  # monthly/manual base image job


def test_image_workflow_builds_generic_attaches_release_and_checks_secrets():
    text = (WF / "image.yml").read_text(encoding="utf-8")
    assert "--container-image domogotchi-image.tar.gz" in text
    assert "--generic" in text or "build-image.sh" in text  # generic is the default
    assert "--xz" in text
    assert "sha256sum domogotchi-generic.img.xz" in text
    assert "PROVISIONED" in text.upper()
    assert "USERCONF" in text
    # The stock RPi OS network-config must not be mistaken for credentials.
    assert "access-points" in text
    data = load("image.yml")
    upload = [step for step in steps(data) if "upload-artifact" in step.get("uses", "")]
    assert upload
    release = [step for step in steps(data) if "forgejo-release" in step.get("uses", "")]
    assert release and release[0].get("if")


def test_image_workflow_runs_on_tags_and_dispatch():
    data = load("image.yml")
    assert triggers(data) == ["push", "workflow_dispatch"]
    push = data.get("on", data.get(True))["push"]
    assert push["tags"] == ["v*"]


def test_github_ci_is_kept_while_github_is_a_remote():
    assert (ROOT / ".github" / "workflows" / "ci.yml").is_file()
