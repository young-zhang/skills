# Development targets for the Python scripts of the skills.
#
# The targets need uv (https://docs.astral.sh/uv/). uvx runs ruff and mypy in
# cached tool environments, so the targets create no .venv and no lock file in
# this repository. The settings are in ruff.toml and mypy.ini.

# The Python files that the targets cover: our own scripts and their tests.
# List each script directory here. Do not list all of skills/: a skill that is
# a copy from another project keeps its files as they are.
PY_PATHS := skills/reflow/scripts tests

RUFF := uvx --from "ruff>=0.8.0" ruff
# The tests import markdown-it-py, so mypy needs it to check them.
MYPY := uvx --from "mypy>=1.13.0" --with markdown-it-py mypy

.PHONY: help
help:
	@echo "Available commands:"
	@echo "  help      Show this help message"
	@echo "  format    Format the Python files with ruff"
	@echo "  lint      Run the ruff linter and the mypy type checker"
	@echo "  test      Run the tests in tests/"

.PHONY: format
format:
	$(RUFF) format $(PY_PATHS)

.PHONY: lint
lint:
	$(RUFF) check $(PY_PATHS)
	$(MYPY) $(PY_PATHS)

.PHONY: test
test:
	uv run tests/reflow/test_reflow.py
