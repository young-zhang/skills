# Development targets for the Python scripts of the skills.
#
# The targets need uv (https://docs.astral.sh/uv/). uvx runs ruff and mypy in
# cached tool environments, so the targets create no .venv and no lock file in
# this repository. The settings are in ruff.toml and mypy.ini.

# The Python files that the targets cover: our own scripts and their tests.
# List each script directory here. Do not list all of skills/: a skill that is
# a copy from another project keeps its files as they are.
PY_PATHS := skills/coding/duel-consult/scripts skills/utilities/reflow/scripts skills/utilities/discover-api/scripts skills/health-science/icd10-lookup/scripts skills/health-science/health-science-lookup/scripts .agents/skills/check-mcp/scripts .agents/skills/import-skill/scripts tests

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

# The test files: each tests/<skill-name>/test_*.py. make finds them, so a new
# test file needs no change here.
TESTS := $(sort $(wildcard tests/*/test_*.py))

# A line break, to put each command of run_tests on its own recipe line.
define NEWLINE


endef

# Run each test file on the Python version in $(1). Each file is its own uv
# script, so a file can give its packages in inline metadata. make stops at
# the first file that fails. uv keeps one environment for a script, with the
# Python version that ran the script last, so each command gives the version.
# uv downloads a version that is not installed. With no test file, the target
# fails: without the check, it would pass and run nothing.
run_tests = $(if $(TESTS),,$(error no test file matches tests/*/test_*.py))$(foreach test,$(TESTS),uv run --python $(1) $(test)$(NEWLINE))

.PHONY: test
test:
	$(call run_tests,3.13)

# Python 3.9 is the oldest version that the scripts of the skills support.
.PHONY: test-py39
test-py39:
	$(call run_tests,3.9)
