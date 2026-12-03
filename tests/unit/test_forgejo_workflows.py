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
    inputs = data.get("on", data.get(True))["workflow_dispatch"]["inputs"]
    assert inputs["build_base"]["type"] == "boolean"
    assert "inputs.build_base == true" in text


def test_image_workflow_builds_generic_attaches_release_and_checks_secrets():
    text = (WF / "image.yml").read_text(encoding="utf-8")
    assert "--container-image domogotchi-image.tar.gz" in text
    assert "--generic" in text or "build-image.sh" in text  # generic is the default
    assert "--xz" in text
    assert "sha256sum domogotchi-generic.img.xz" in text
    # Credential and payload checks live in one tested script shared by both
    # forges (see test_generic_image_checker_*).
    assert "scripts/check-generic-image.py" in text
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


# ---------------------------------------------------------------------------
# GitHub mirrors of the container and SD image workflows
# ---------------------------------------------------------------------------


GH = ROOT / ".github" / "workflows"


def gh_load(name: str) -> dict:
    return yaml.safe_load((GH / name).read_text(encoding="utf-8"))


def gh_steps(data: dict) -> list[dict]:
    return [step for job in data["jobs"].values() for step in job.get("steps", [])]


def test_github_container_workflow_mirrors_forgejo():
    data = gh_load("container.yml")
    text = (GH / "container.yml").read_text(encoding="utf-8")
    uses = " ".join(step.get("uses", "") for step in gh_steps(data))
    for action in (
        "docker/setup-qemu-action",
        "docker/setup-buildx-action",
        "docker/login-action",
        "docker/metadata-action",
        "docker/build-push-action",
    ):
        assert action in uses, action
    assert "platforms: arm/v6" in text
    assert "platforms: linux/arm/v6" in text
    assert "ghcr.io" in text
    assert "permissions:" in text and "packages: write" in text
    # Builds the stamped release wheel like the Forgejo workflow.
    assert "build-release-wheel.sh" in text
    # The Dockerfile compares this against `domogotchi version`, so CI passes
    # the normalised version printed by the wheel script, not the raw tag/SHA.
    assert "VERSION=${{ env.RELEASE_VERSION }}" in text
    assert "RELEASE_VERSION=" in text
    # Smoke test under qemu.
    for command in ("version", "validate-config", "render"):
        assert command in text, command
    # Monthly base rebuild, plus a manual build_base=true dispatch.
    assert triggers(data) == ["push", "workflow_dispatch", "schedule"]
    assert "base" in data["jobs"]
    inputs = data.get("on", data.get(True))["workflow_dispatch"]["inputs"]
    assert inputs["build_base"]["type"] == "boolean"
    assert "inputs.build_base == true" in text


def test_github_sd_image_workflow_mirrors_forgejo():
    data = gh_load("image.yml")
    text = (GH / "image.yml").read_text(encoding="utf-8")
    assert triggers(data) == ["push", "workflow_dispatch"]
    assert "--container-image domogotchi-image.tar.gz" in text
    assert "--xz" in text
    assert "sha256sum domogotchi-generic.img.xz" in text
    assert "actions/upload-artifact@v4" in text
    assert "softprops/action-gh-release" in text
    # Both forges use the shared, tested credential checker.
    assert "scripts/check-generic-image.py" in text
    assert "scripts/check-generic-image.py" in (WF / "image.yml").read_text(encoding="utf-8")


def test_container_workflows_fetch_tags_for_git_describe():
    """`git describe --tags` needs full history; a shallow clone has no tags."""
    for path in (WF / "container.yml", GH / "container.yml"):
        text = path.read_text(encoding="utf-8")
        assert "fetch-depth: 0" in text, path
        assert "git describe --tags" in text, path


def test_pushed_images_are_pulled_back_before_smoke_tests():
    """buildx with --push leaves the image in the builder cache, not docker."""
    for path in (WF / "container.yml", GH / "container.yml"):
        text = path.read_text(encoding="utf-8")
        push = text.index("--push")
        assert text.find("docker pull --platform linux/arm/v6", push) > push, path


def test_github_image_names_are_lowercased():
    for name in ("container.yml", "image.yml"):
        text = (GH / name).read_text(encoding="utf-8")
        assert "tr '[:upper:]' '[:lower:]'" in text

    # No hard-coded repository or registry path.
    for name in ("container.yml", "image.yml"):
        text = (GH / name).read_text(encoding="utf-8")
        assert "cyrinux" not in text.lower()


class _DuplicateKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys.

    PyYAML silently keeps the last duplicate, so a repeated `run:` in a step
    parses fine locally and is rejected by Forgejo/GitHub ("'run' is already
    defined"). This check catches it before pushing.
    """


def _no_duplicate_keys(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate key {key!r} (line {key_node.start_mark.line + 1})")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_DuplicateKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicate_keys
)


def test_workflows_have_no_duplicate_keys():
    for directory in (WF, GH):
        for path in sorted(directory.glob("*.yml")):
            yaml.load(path.read_text(encoding="utf-8"), Loader=_DuplicateKeyLoader)
