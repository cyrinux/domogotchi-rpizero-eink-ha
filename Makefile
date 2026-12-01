.PHONY: help install-dev test lint format snapshots simulate render preview integration check clean build image

help:
	@printf "Domogotchi development targets:\n"
	@printf "  make install-dev   create .venv and install test dependencies\n"
	@printf "  make test          run unit tests and snapshot comparisons\n"
	@printf "  make lint          ruff lint + format check\n"
	@printf "  make format        ruff format and safe auto-fixes\n"
	@printf "  make snapshots     regenerate committed rendering snapshots\n"
	@printf "  make simulate      run the local simulator with example config\n"
	@printf "  make render        render a sample pet frame\n"
	@printf "  make preview       render every character/emotion preview\n"
	@printf "  make integration   run Mosquitto integration tests (needs mosquitto)\n"
	@printf "  make check         lint + tests\n"
	@printf "  make build         build sdist and wheel\n"

install-dev:
	python3 -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e ".[dev]"

test:
	.venv/bin/python -m pytest tests/unit -q

lint:
	.venv/bin/ruff check src tests
	.venv/bin/ruff format --check src tests

format:
	.venv/bin/ruff format src tests
	.venv/bin/ruff check src tests --fix

snapshots:
	.venv/bin/python -m pytest tests/unit/test_render.py --update-snapshots -q

simulate:
	.venv/bin/python -m domogotchi simulate --config examples/config.simulator.yaml

render:
	.venv/bin/python -m domogotchi render --emotion happy --character cat --output .preview/pet.png

preview:
	.venv/bin/python -m domogotchi preview --out .preview --character all --mode pet --emotion all

integration:
	.venv/bin/python -m pytest tests/integration -q

check: lint test

build:
	.venv/bin/python -m build

image:
	./scripts/build-image.sh --output domogotchi-raspios-lite.img

clean:
	rm -rf .pytest_cache .ruff_cache .preview simulator-frames build dist *.egg-info
