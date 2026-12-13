"""Call the tools whose results the bundled scripts of the skills read, and
check the fields that the scripts read.

Usage:
    python .agents/skills/check-mcp/scripts/check_calls.py [SKILL ...]

With no SKILL, the script runs the checks of every skill. With the names of
skills, for example ``icd10-lookup``, it runs only the checks of these skills.

``mcp_state.py`` compares the answer to ``tools/list`` with the snapshots. The
``outputSchema`` of a tool describes its result, but a server can return a
result that does not match its own schema, and a schema can allow fields that
it does not describe. This script runs the bundled scripts with fixed public
examples, and checks each result that a bundled script reads:

- ``icd10.py code E11.9`` reads ``found`` and ``code`` of ``lookup_code``, and
  ``exists`` and ``code`` of ``validate_code``. It also takes the code set
  release from the description of ``lookup_code``.
- ``icd10.py search "type 2 diabetes" --type diagnosis`` reads ``results`` of
  ``search_codes``, and takes the release from its description.
- ``hsl.py`` reads ``status``, ``error_type``, and ``message`` of the GraphQL
  tool of ``open-targets`` in ``check_graphql_answer``. The script sends example
  1 of ``references/open-targets.md`` of ``health-science-lookup``, and the same
  query with a field that does not exist. The server must refuse the second
  query with a GraphQL error in the result, which ``check_graphql_answer``
  reads, not with a tool error of MCP.

Each call is read-only and sends only the public example values above. The
script changes no file of the repository.

Exit codes. When more than one applies, the script exits with the highest:
    0  Every check passed.
    1  A check failed: a bundled script did not get a result that it can read.
    2  The arguments are not valid, for example a skill with no checks.
    3  A server did not answer, or a bundled script could not run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NamedTuple, TextIO

REPO = Path(__file__).resolve().parents[4]
ICD10 = REPO / "skills" / "health-science" / "icd10-lookup" / "scripts" / "icd10.py"
HSL = REPO / "skills" / "health-science" / "health-science-lookup" / "scripts" / "hsl.py"
# Example 1 of skills/health-science/health-science-lookup/references/open-targets.md.
# tests/check-mcp/test_check_calls.py checks that the two are the same.
GRAPHQL_EXAMPLE = (
    '{"query_string": "query($id: String!) { target(ensemblId: $id) { id approvedSymbol approvedName biotype '
    'functionDescriptions genomicLocation { chromosome start end strand } proteinIds { id source } } }", '
    '"variables": {"id": "ENSG00000012048"}}'
)
GRAPHQL_WRONG_FIELD = GRAPHQL_EXAMPLE.replace("genomicLocation {", "genomicLocations {")
GRAPHQL_ERROR_START = "hsl.py: the server did not run the GraphQL document (TransportQueryError):"
RELEASE = re.compile(r"FY[0-9]{4}")
# Seconds that one run of a bundled script can take.
RUN_TIMEOUT = 300.0
# The bundled scripts exit with 3 when a server does not answer.
SCRIPT_UNAVAILABLE = 3

EXIT_FAILED = 1
EXIT_NO_ANSWER = 3


class CheckError(Exception):
    """A result is not the result that the bundled script needs."""


class Completed(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


# Runs one command in a directory and returns its result. Raises OSError or
# subprocess.SubprocessError when the command cannot run.
Runner = Callable[[Sequence[str], Path], Completed]


class Check(NamedTuple):
    # The name of the skill whose bundled script the check runs.
    skill: str
    label: str
    script: Path
    arguments: list[str]
    # Text of the file that the command reads with --args-file, or None.
    args_file: str | None
    # The exit code that the command must give.
    exit_code: int
    # Raises CheckError when the result is not right.
    verify: Callable[[Completed], None]

    @property
    def name(self) -> str:
        return f"{self.skill}: {self.label}"


def subprocess_runner(command: Sequence[str], directory: Path) -> Completed:
    """Run a command with the Python of this script, in UTF-8."""
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    done = subprocess.run(
        [sys.executable, *command],
        cwd=directory,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=RUN_TIMEOUT,
        check=False,
    )
    return Completed(done.returncode, done.stdout, done.stderr)


def _field(value: Any, *path: str) -> Any:
    """Return the value at a path of keys. Raise CheckError when a key is
    missing."""
    for depth, key in enumerate(path):
        if not isinstance(value, dict) or key not in value:
            raise CheckError(f"the output has no field {'.'.join(path[: depth + 1])}")
        value = value[key]
    return value


def _json(done: Completed) -> Any:
    try:
        return json.loads(done.stdout)
    except ValueError as err:
        raise CheckError(f"the output is not JSON: {err}") from err


def _release(output: Any) -> None:
    release = _field(output, "code_set_release")
    if not isinstance(release, str) or not RELEASE.fullmatch(release):
        raise CheckError(f"code_set_release is {release!r}, not a release such as FY2027")


def verify_code(done: Completed) -> None:
    output = _json(done)
    _release(output)
    if _field(output, "found") is not True:
        raise CheckError("found is not true")
    matches = _field(output, "matches")
    if not isinstance(matches, list) or not matches:
        raise CheckError("matches is not a list with a match")
    match = matches[0]
    for tool, flag in (("lookup", "found"), ("validation", "exists")):
        if _field(match, tool, flag) is not True:
            raise CheckError(f"{tool}.{flag} is not true")
    if _field(match, "lookup", "code", "code") != "E11.9":
        raise CheckError("lookup.code.code is not E11.9")
    if _field(match, "validation", "code") != "E11.9":
        raise CheckError("validation.code is not E11.9")


def verify_search(done: Completed) -> None:
    output = _json(done)
    _release(output)
    results = _field(output, "results")
    if not isinstance(results, list) or not results or not all(isinstance(item, dict) for item in results):
        raise CheckError("results is not a list of objects with a result")


def verify_graphql(done: Completed) -> None:
    output = _json(done)
    if _field(output, "result", "data", "target", "approvedSymbol") != "BRCA1":
        raise CheckError("result.data.target.approvedSymbol is not BRCA1")


def verify_graphql_error(done: Completed) -> None:
    # check_graphql_answer of hsl.py gives this error when the result has
    # status "error": error_type in parentheses, then message. A tool error of
    # MCP (isError) gives another error, and does not pass. The message must
    # give the wrong field, in any words.
    for text in (GRAPHQL_ERROR_START, "genomicLocations"):
        if text not in done.stderr:
            raise CheckError(f"the error message has no {text}")


CHECKS = [
    Check("icd10-lookup", "code E11.9", ICD10, ["code", "E11.9"], None, 0, verify_code),
    Check(
        "icd10-lookup",
        'search "type 2 diabetes"',
        ICD10,
        ["search", "type 2 diabetes", "--type", "diagnosis"],
        None,
        0,
        verify_search,
    ),
    Check(
        "health-science-lookup",
        "open-targets GraphQL example 1",
        HSL,
        ["call", "open-targets", "query_open_targets_graphql", "--args-file", "args.json"],
        GRAPHQL_EXAMPLE,
        0,
        verify_graphql,
    ),
    Check(
        "health-science-lookup",
        "open-targets GraphQL query with a wrong field",
        HSL,
        ["call", "open-targets", "query_open_targets_graphql", "--args-file", "args.json"],
        GRAPHQL_WRONG_FIELD,
        1,
        verify_graphql_error,
    ),
]


def _one_line(text: str, limit: int = 300) -> str:
    """Return the first line of a text that is not empty, at most ``limit``
    characters long. Each character that is not printable ASCII becomes an
    escape, so that the text cannot change the terminal, and any console can
    print it."""
    line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    printable = "".join(c if " " <= c <= "~" else c.encode("unicode_escape").decode("ascii") for c in line)
    return printable[:limit]


def run_check(check: Check, runner: Runner) -> tuple[int, str]:
    """Run one check. Return its exit code and the line to print."""
    if not check.script.is_file():
        return EXIT_NO_ANSWER, f"{check.name}: the script could not run: there is no file {check.script}"
    try:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            if check.args_file is not None:
                (directory / "args.json").write_text(check.args_file, encoding="utf-8")
            done = runner([str(check.script), *check.arguments], directory)
    except (OSError, subprocess.SubprocessError) as err:
        return EXIT_NO_ANSWER, f"{check.name}: the script could not run: {_one_line(str(err))}"
    if done.returncode == SCRIPT_UNAVAILABLE:
        return EXIT_NO_ANSWER, f"{check.name}: the server did not answer: {_one_line(done.stderr)}"
    if done.returncode != check.exit_code:
        detail = _one_line(done.stderr) or "no error message"
        return EXIT_FAILED, f"{check.name}: failed: exit code {done.returncode}, not {check.exit_code}: {detail}"
    try:
        check.verify(done)
    except CheckError as err:
        return EXIT_FAILED, f"{check.name}: failed: {_one_line(str(err))}"
    return 0, f"{check.name}: ok"


def main(argv: Sequence[str] | None = None, runner: Runner = subprocess_runner, stdout: TextIO | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_calls.py",
        description="Call the tools whose results the bundled scripts read, and check the fields that they read.",
    )
    skills = sorted({check.skill for check in CHECKS})
    parser.add_argument(
        "skills",
        nargs="*",
        metavar="SKILL",
        help=f"check only these skills: {', '.join(skills)}. With no SKILL, check every skill.",
    )
    args = parser.parse_args(argv)
    unknown = sorted(set(args.skills) - set(skills))
    if unknown:
        parser.error(f"no check for the skill {', '.join(unknown)}")
    out = stdout or sys.stdout
    code = 0
    for check in CHECKS:
        if args.skills and check.skill not in args.skills:
            continue
        result, line = run_check(check, runner)
        print(line, file=out)
        code = max(code, result)
    return code


if __name__ == "__main__":
    sys.exit(main())
