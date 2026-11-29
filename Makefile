# Development targets for the Python scripts of the skills.
#
# The targets need uv (https://docs.astral.sh/uv/). uvx runs ruff and mypy in
# cached tool environments, so the targets create no .venv and no lock file in
# this repository. The settings are in ruff.toml and mypy.ini.

# The Python files that the targets cover: our own scripts and their tests.
# List each script directory here. Do not list all of skills/: a skill that is
# a copy from another project keeps its files as they are.
PY_PATHS := skills/reflow/scripts skills/discover-api/scripts tests

RUFF := uvx --from "ruff>=0.8.0" ruff
# The tests import markdown-it-py, so mypy needs it to check them.
MYPY := uvx --from "mypy>=1.13.0" --with markdown-it-py mypy

# ANSI color codes for the help. ESC holds the escape character (0x1B). The
# colors need a terminal that reads ANSI escape codes, such as Windows Terminal
# or a terminal on Linux or macOS. Another terminal prints the codes as text.
ESC := 
GREEN := $(ESC)[0;32m
RESET := $(ESC)[0m

# The first target is the default, so `make` alone prints the help. The help
# uses $(info) instead of echo: make prints the text itself, so the output is
# the same in cmd.exe on Windows and in sh on Linux and macOS.
.PHONY: help
help:
	$(info )
	$(info Young's Skills - checks for the Python scripts of the skills)
	$(info )
	$(info Available commands:)
	$(info )
	$(info $(GREEN)  help$(RESET)      Show this help message)
	$(info $(GREEN)  format$(RESET)    Format the Python files with ruff)
	$(info $(GREEN)  lint$(RESET)      Run the ruff linter and the mypy type checker)
	$(info $(GREEN)  test$(RESET)      Run the tests in tests/ on Python 3.13)
	$(info $(GREEN)  test-py39$(RESET) Run the tests on Python 3.9, the oldest supported version)
	$(info )
	@:

.PHONY: format
format:
	$(RUFF) format $(PY_PATHS)

.PHONY: lint
lint:
	$(RUFF) check $(PY_PATHS)
	$(MYPY) $(PY_PATHS)

# uv keeps one environment for a script, with the Python version that ran
# the script last. So each test target gives its Python version. uv downloads
# a version that is not installed.
.PHONY: test
test:
	uv run --python 3.13 tests/reflow/test_reflow.py
	uv run --python 3.13 tests/discover-api/test_shape.py
	uv run --python 3.13 tests/discover-api/test_workdir.py
	uv run --python 3.13 tests/discover-api/test_har.py
	uv run --python 3.13 tests/discover-api/test_pick.py
	uv run --python 3.13 tests/discover-api/test_replay.py
	uv run --python 3.13 tests/discover-api/test_hook.py

# Python 3.9 is the oldest version that the scripts of the skills support.
.PHONY: test-py39
test-py39:
	uv run --python 3.9 tests/reflow/test_reflow.py
	uv run --python 3.9 tests/discover-api/test_shape.py
	uv run --python 3.9 tests/discover-api/test_workdir.py
	uv run --python 3.9 tests/discover-api/test_har.py
	uv run --python 3.9 tests/discover-api/test_pick.py
	uv run --python 3.9 tests/discover-api/test_replay.py
	uv run --python 3.9 tests/discover-api/test_hook.py
