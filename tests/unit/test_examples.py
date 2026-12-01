"""Validate example configuration, HA package and blueprint YAML files."""

from __future__ import annotations

from pathlib import Path

import jinja2
import yaml

from domogotchi.characters.custom import load_character_pack
from domogotchi.config.loader import load_config

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"


class _InputLoader(yaml.SafeLoader):
    pass


def _construct_input(loader, node):
    if isinstance(node, yaml.ScalarNode):
        return f"!input {loader.construct_scalar(node)}"
    if isinstance(node, yaml.SequenceNode):
        return [f"!input {value}" for value in loader.construct_sequence(node)]
    return "!input"


_InputLoader.add_constructor("!input", _construct_input)


def load_yaml(path: Path):
    with path.open("r", encoding="utf-8") as handle:
        return yaml.load(handle, Loader=_InputLoader)


def test_example_configs_validate():
    for name in ("config.yaml", "config.simulator.yaml"):
        config = load_config(EXAMPLES / name)
        assert config.source_path == (EXAMPLES / name).resolve()
        assert config.device.id
        assert config.display.effective_width >= 32
        assert config.home.mode in {"direct", "automatic"}


def test_home_assistant_package_is_well_formed():
    data = load_yaml(EXAMPLES / "homeassistant/packages/domogotchi_home_state.yaml")
    assert isinstance(data, dict)
    automations = data["automation"]
    assert isinstance(automations, list) and automations
    automation = automations[0]
    assert automation["id"] == "domogotchi_publish_home_state"
    assert automation["trigger"]
    assert automation["action"]
    payload = automation["action"][0]["data"]["payload"]
    assert "tojson" in payload
    assert automation["action"][0]["data"]["topic"] == "domogotchi/home/state"


def test_all_blueprints_are_well_formed():
    directory = EXAMPLES / "homeassistant/blueprints/automation/domogotchi"
    files = sorted(directory.glob("*.yaml"))
    assert len(files) == 14
    for path in files:
        data = load_yaml(path)
        assert isinstance(data, dict), path
        blueprint = data["blueprint"]
        assert blueprint["domain"] == "automation", path
        assert blueprint["name"], path
        assert isinstance(blueprint.get("input"), dict) and blueprint["input"], path
        assert data.get("trigger"), path
        assert data.get("action"), path
        assert data.get("mode"), path
        assert "mqtt.publish" in yaml.safe_dump(data), path
        assert blueprint.get("source_url", "").endswith(path.name), path


def test_custom_example_pack_is_consistent():
    pack = load_character_pack(ROOT / "characters" / "pixel-blob")
    assert pack.id == "pixel-blob"
    assert len(pack.available_emotions()) == 19
    for asset in pack.expression_assets.values():
        assert asset.path.is_file()
        assert asset.path.suffix == ".png"


def _collect_input_references(value):
    refs = set()
    if isinstance(value, str) and value.startswith("!input "):
        refs.add(value.split(" ", 1)[1])
    elif isinstance(value, list):
        for item in value:
            refs |= _collect_input_references(item)
    elif isinstance(value, dict):
        for item in value.values():
            refs |= _collect_input_references(item)
    return refs


def test_blueprint_input_references_are_declared():
    directory = EXAMPLES / "homeassistant/blueprints/automation/domogotchi"
    for path in sorted(directory.glob("*.yaml")):
        data = load_yaml(path)
        declared = set(data["blueprint"]["input"])
        references = _collect_input_references(data)
        assert references <= declared, (
            f"{path.name}: undeclared inputs {sorted(references - declared)}"
        )


def _template_strings(value):
    if isinstance(value, str) and ("{{" in value or "{%" in value):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _template_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _template_strings(item)


def test_home_assistant_jinja_templates_compile():
    environment = jinja2.Environment()
    paths = [EXAMPLES / "homeassistant/packages/domogotchi_home_state.yaml"]
    paths.extend(
        sorted((EXAMPLES / "homeassistant/blueprints/automation/domogotchi").glob("*.yaml"))
    )
    templates = 0
    for path in paths:
        data = load_yaml(path)
        for template in _template_strings(data):
            environment.parse(template)
            templates += 1
    assert templates >= 10
