"""CLI smoke tests using the production code paths."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from domogotchi.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_version_and_validate(capsys):
    assert main(["version"]) == 0
    assert "0.1.0" in capsys.readouterr().out
    assert main(["validate-config", "--config", str(ROOT / "examples/config.simulator.yaml")]) == 0
    out = capsys.readouterr().out
    assert "Configuration is valid" in out
    assert (
        main(
            ["validate-config", "--json", "--config", str(ROOT / "examples/config.simulator.yaml")]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["device"]["id"] == "simulator"
    assert "password" in payload["mqtt"]  # redacted value may be None


def test_render_and_preview(tmp_path, capsys):
    output = tmp_path / "frame.png"
    assert (
        main(["render", "--emotion", "sick", "--character", "robot", "--output", str(output)]) == 0
    )
    assert output.is_file()
    image = Image.open(output)
    assert image.size == (250, 122)
    assert image.mode == "1"

    preview_dir = tmp_path / "preview"
    assert (
        main(
            [
                "preview",
                "--out",
                str(preview_dir),
                "--character",
                "ascii",
                "--mode",
                "pet",
                "--emotion",
                "happy",
                "--width",
                "212",
                "--height",
                "104",
            ]
        )
        == 0
    )
    assert (preview_dir / "ascii" / "pet-happy.png").is_file()
    assert (preview_dir / "characters-montage.png").is_file()


def test_characters_discovery_and_display_test(tmp_path, capsys):
    assert main(["characters", "--json"]) == 0
    packs = json.loads(capsys.readouterr().out)
    assert {pack["id"] for pack in packs} >= {"ascii", "cat", "ghost", "hamster", "robot"}

    assert main(["discovery", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)
    assert any(entry["topic"].endswith("/emotion/config") for entry in entries)

    out_dir = tmp_path / "patterns"
    assert (
        main(
            [
                "display-test",
                "--config",
                str(ROOT / "examples/config.simulator.yaml"),
                "--pattern",
                "all",
                "--output-dir",
                str(out_dir),
            ]
        )
        == 0
    )
    for pattern in ("border", "stripes", "checker", "text", "white", "black"):
        assert (out_dir / f"display-test-{pattern}.png").is_file()


def test_test_message_prints_topic_and_payload(capsys):
    assert (
        main(
            [
                "test-message",
                "--config",
                str(ROOT / "examples/config.yaml"),
                "--message",
                "Hello HA",
                "--severity",
                "warning",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "domogotchi/living-room/message/set" in out
    assert '"message": "Hello HA"' in out
    assert '"severity": "warning"' in out
    assert "action: mqtt.publish" in out
    assert "action: notify.send_message" in out


def test_blank_display_simulator_is_noop(capsys):
    assert main(["blank-display", "--config", str(ROOT / "examples/config.simulator.yaml")]) == 0
    assert "nothing to blank" in capsys.readouterr().out


def test_invalid_config_exits_nonzero(capsys):
    assert main(["validate-config", "--config", "/does/not/exist.yaml"]) == 2
    assert "not found" in capsys.readouterr().err


def test_display_test_model_override_selects_the_right_driver(tmp_path, capsys, monkeypatch):
    """--model lets each panel revision be tried without editing the config."""
    from domogotchi import cli

    seen = {}

    class RecordingDisplay:
        def __init__(self, config):
            seen["model"] = config.display.model

        def initialize(self):
            seen["initialized"] = True

        def display(self, image, partial=True):
            seen.setdefault("frames", []).append(image.size)

        def close(self):
            seen["closed"] = True

    monkeypatch.setattr(cli, "WaveshareDisplay", RecordingDisplay)
    result = main(
        [
            "display-test",
            "--config",
            str(ROOT / "examples/config.yaml"),
            "--model",
            "v2",
            "--pattern",
            "border",
        ]
    )
    assert result == 0
    assert seen["model"] == "waveshare_2in13_v2"
    assert seen["initialized"] and seen["closed"]
    assert seen["frames"] == [(250, 122)]


def test_display_test_rejects_unknown_model(capsys):
    assert (
        main(["display-test", "--model", "nope", "--config", str(ROOT / "examples/config.yaml")])
        == 2
    )
    assert "display.model" in capsys.readouterr().err


def test_display_test_model_with_simulator_writes_patterns(tmp_path, capsys):
    out_dir = tmp_path / "patterns-v3"
    assert (
        main(
            [
                "display-test",
                "--config",
                str(ROOT / "examples/config.yaml"),
                "--model",
                "simulator",
                "--pattern",
                "text",
                "--output-dir",
                str(out_dir),
            ]
        )
        == 0
    )
    assert (out_dir / "display-test-text.png").is_file()
