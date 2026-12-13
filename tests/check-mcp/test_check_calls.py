"""Tests for .agents/skills/check-mcp/scripts/check_calls.py.

The tests run no bundled script and send nothing to a server. A made-up runner
returns the output that each bundled script gives.

Run from the repository root:

    make test

or, without Make:

    uv run tests/check-mcp/test_check_calls.py
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import subprocess
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / ".agents" / "skills" / "check-mcp" / "scripts"))

import check_calls

CODE_OUTPUT: dict[str, Any] = {
    "command": "code",
    "code_set_release": "FY2027",
    "found": True,
    "matches": [
        {
            "lookup": {"found": True, "code": {"code": "E11.9"}},
            "validation": {"exists": True, "code": "E11.9"},
        }
    ],
}
SEARCH_OUTPUT: dict[str, Any] = {"command": "search", "code_set_release": "FY2027", "results": [{"code": "E11.9"}]}
GRAPHQL_OUTPUT: dict[str, Any] = {"result": {"status": "success", "data": {"target": {"approvedSymbol": "BRCA1"}}}}
GRAPHQL_ERROR = (
    "hsl.py: the server did not run the GraphQL document (TransportQueryError): "
    "{'message': 'Unknown field \"genomicLocations\" on type \"Target\".'}\n"
)


class FakeRunner:
    """Returns the output of each bundled script, from the fields of the
    runner. A test changes a field to change one output."""

    def __init__(self) -> None:
        self.code = check_calls.Completed(0, json.dumps(CODE_OUTPUT), "")
        self.search = check_calls.Completed(0, json.dumps(SEARCH_OUTPUT), "")
        self.graphql = check_calls.Completed(0, json.dumps(GRAPHQL_OUTPUT), "")
        self.graphql_error = check_calls.Completed(1, "", GRAPHQL_ERROR)
        self.commands: list[tuple[list[str], str | None]] = []

    def __call__(self, command: Sequence[str], directory: Path) -> check_calls.Completed:
        args_file = directory / "args.json"
        text = args_file.read_text(encoding="utf-8") if args_file.exists() else None
        self.commands.append((list(command), text))
        script = Path(command[0]).name
        if script == "icd10.py":
            return self.code if command[1] == "code" else self.search
        if text == check_calls.GRAPHQL_EXAMPLE:
            return self.graphql
        return self.graphql_error


def changed(output: dict[str, Any], change: Any) -> check_calls.Completed:
    """Return a successful run whose JSON output is ``output`` after
    ``change``, a function that changes a copy of it."""
    value = copy.deepcopy(output)
    change(value)
    return check_calls.Completed(0, json.dumps(value), "")


class CheckCallsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = FakeRunner()

    def run_script(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        code = check_calls.main(list(argv), runner=self.runner, stdout=out)
        return code, out.getvalue()

    def test_every_check_passes(self) -> None:
        code, output = self.run_script()
        self.assertEqual(code, 0, output)
        self.assertEqual(output.count(": ok\n"), len(check_calls.CHECKS), output)

    def test_the_commands_run_the_bundled_scripts(self) -> None:
        self.run_script()
        icd10 = str(check_calls.ICD10)
        hsl = [str(check_calls.HSL), "call", "open-targets", "query_open_targets_graphql", "--args-file", "args.json"]
        expected = [
            ([icd10, "code", "E11.9"], None),
            ([icd10, "search", "type 2 diabetes", "--type", "diagnosis"], None),
            (hsl, check_calls.GRAPHQL_EXAMPLE),
            (hsl, check_calls.GRAPHQL_WRONG_FIELD),
        ]
        self.assertEqual(self.runner.commands, expected)
        for script in (check_calls.ICD10, check_calls.HSL):
            self.assertTrue(script.is_file(), script)

    def test_only_the_checks_of_the_skills_in_the_arguments_run(self) -> None:
        code, output = self.run_script("icd10-lookup")
        self.assertEqual(code, 0, output)
        self.assertEqual(output.count(": ok\n"), 2, output)
        self.assertEqual({Path(command[0]) for command, _ in self.runner.commands}, {check_calls.ICD10})
        self.runner.commands.clear()
        code, output = self.run_script("health-science-lookup")
        self.assertEqual(code, 0, output)
        self.assertEqual({Path(command[0]) for command, _ in self.runner.commands}, {check_calls.HSL})

    def test_a_skill_with_no_checks_is_an_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit) as raised:
            self.run_script("icd10-lookup", "no-such-skill")
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("no check for the skill no-such-skill", error.getvalue())
        self.assertEqual(self.runner.commands, [])

    def test_the_graphql_example_is_example_1_of_the_reference(self) -> None:
        reference = REPO / "skills" / "health-science" / "health-science-lookup" / "references" / "open-targets.md"
        after = reference.read_text(encoding="utf-8").split("### Example 1", 1)[1]
        example = next(line for line in after.splitlines() if line.startswith("{"))
        self.assertEqual(example, check_calls.GRAPHQL_EXAMPLE)
        json.loads(check_calls.GRAPHQL_WRONG_FIELD)
        self.assertIn("genomicLocations {", check_calls.GRAPHQL_WRONG_FIELD)

    def test_a_result_that_the_script_cannot_read_fails(self) -> None:
        def match(value: dict[str, Any]) -> dict[str, Any]:
            result: dict[str, Any] = value["matches"][0]
            return result

        cases: dict[str, tuple[str, check_calls.Completed, str]] = {
            "no release": (
                "code",
                changed(CODE_OUTPUT, lambda v: v.update(code_set_release=None)),
                "code_set_release is None",
            ),
            "a release in another form": (
                "search",
                changed(SEARCH_OUTPUT, lambda v: v.update(code_set_release="2027")),
                "code_set_release is '2027'",
            ),
            "not found": ("code", changed(CODE_OUTPUT, lambda v: v.update(found=False)), "found is not true"),
            "no match": ("code", changed(CODE_OUTPUT, lambda v: v.update(matches=[])), "matches is not a list"),
            "no found field": (
                "code",
                changed(CODE_OUTPUT, lambda v: match(v)["lookup"].pop("found")),
                "the output has no field lookup.found",
            ),
            "exists that is not true": (
                "code",
                changed(CODE_OUTPUT, lambda v: match(v)["validation"].update(exists="true")),
                "validation.exists is not true",
            ),
            "another code": (
                "code",
                changed(CODE_OUTPUT, lambda v: match(v)["validation"].update(code="E11.8")),
                "validation.code is not E11.9",
            ),
            "another code in lookup": (
                "code",
                changed(CODE_OUTPUT, lambda v: match(v)["lookup"]["code"].update(code="E11.8")),
                "lookup.code.code is not E11.9",
            ),
            "no results": ("search", changed(SEARCH_OUTPUT, lambda v: v.update(results=[])), "results is not a list"),
            "another target": (
                "graphql",
                changed(GRAPHQL_OUTPUT, lambda v: v["result"]["data"].update(target=None)),
                "the output has no field result.data.target.approvedSymbol",
            ),
            "no error type": (
                "graphql_error",
                check_calls.Completed(1, "", GRAPHQL_ERROR.replace("TransportQueryError", "error")),
                f"the error message has no {check_calls.GRAPHQL_ERROR_START}",
            ),
            # The server reports the wrong field as a tool error of MCP, so
            # check_graphql_answer does not run.
            "a tool error": (
                "graphql_error",
                check_calls.Completed(
                    1,
                    "",
                    "hsl.py: the query_open_targets_graphql tool reported an error: "
                    '(TransportQueryError) Unknown field "genomicLocations"\n',
                ),
                f"the error message has no {check_calls.GRAPHQL_ERROR_START}",
            ),
            "no error message": (
                "graphql_error",
                check_calls.Completed(1, "", GRAPHQL_ERROR.replace("Unknown field", "None")),
                'the error message has no Unknown field "genomicLocations"',
            ),
            "a wrong field that runs": (
                "graphql_error",
                check_calls.Completed(0, json.dumps(GRAPHQL_OUTPUT), ""),
                "failed: exit code 0, not 1: no error message",
            ),
            "output that is not JSON": (
                "code",
                check_calls.Completed(0, "Traceback", ""),
                "the output is not JSON",
            ),
        }
        for name, (field, completed, message) in cases.items():
            with self.subTest(name):
                self.runner = FakeRunner()
                setattr(self.runner, field, completed)
                code, output = self.run_script()
                self.assertEqual(code, check_calls.EXIT_FAILED, output)
                self.assertIn(message, output)
                self.assertEqual(output.count(": ok\n"), len(check_calls.CHECKS) - 1, output)

    def test_a_server_that_does_not_answer_is_not_a_failed_check(self) -> None:
        self.runner.code = check_calls.Completed(3, "", "icd10.py: the server did not answer: timed out\n")
        code, output = self.run_script()
        self.assertEqual(code, check_calls.EXIT_NO_ANSWER, output)
        self.assertIn(
            "icd10-lookup: code E11.9: the server did not answer: icd10.py: the server did not answer", output
        )

    def test_a_script_that_cannot_run_is_reported(self) -> None:
        errors: list[Exception] = [OSError("no python"), subprocess.TimeoutExpired(["python"], 300.0)]
        for error in errors:
            with self.subTest(type(error).__name__):

                def broken(command: Sequence[str], directory: Path, error: Exception = error) -> check_calls.Completed:
                    raise error

                out = io.StringIO()
                code = check_calls.main([], runner=broken, stdout=out)
                self.assertEqual(code, check_calls.EXIT_NO_ANSWER, out.getvalue())
                self.assertIn("icd10-lookup: code E11.9: the script could not run", out.getvalue())

    def test_a_file_that_cannot_be_written_is_reported_and_the_next_check_runs(self) -> None:
        with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")):
            code, output = self.run_script()
        self.assertEqual(code, check_calls.EXIT_NO_ANSWER, output)
        self.assertIn("open-targets GraphQL example 1: the script could not run: disk full", output)
        self.assertIn("open-targets GraphQL query with a wrong field: the script could not run", output)
        self.assertEqual(output.count(": ok\n"), 2, output)

    def test_a_missing_bundled_script_is_reported(self) -> None:
        missing = check_calls.CHECKS[0]._replace(script=REPO / "no-such-script.py")
        with mock.patch.object(check_calls, "CHECKS", [missing, *check_calls.CHECKS[1:]]):
            code, output = self.run_script()
        self.assertEqual(code, check_calls.EXIT_NO_ANSWER, output)
        self.assertIn("icd10-lookup: code E11.9: the script could not run: there is no file", output)
        self.assertNotIn(missing.script, [Path(command[0]) for command, _ in self.runner.commands])

    def test_the_highest_exit_code_wins(self) -> None:
        self.runner.code = check_calls.Completed(1, "", "icd10.py: failed\n")
        self.runner.graphql = check_calls.Completed(3, "", "hsl.py: the server did not answer\n")
        code, output = self.run_script()
        self.assertEqual(code, check_calls.EXIT_NO_ANSWER, output)
        self.assertIn("icd10-lookup: code E11.9: failed: exit code 1, not 0: icd10.py: failed", output)

    def test_text_from_a_script_cannot_change_the_terminal(self) -> None:
        self.runner.code = check_calls.Completed(1, "", "\n  icd10.py: bad \x1b[31mred\u202e\n")
        _, output = self.run_script()
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\u202e", output)
        self.assertIn("icd10.py: bad \\x1b[31mred\\u202e", output)

    def test_text_that_is_not_ascii_is_escaped_for_any_console(self) -> None:
        # A console with a code page such as cp1252 cannot print every
        # character.
        self.runner.code = changed(CODE_OUTPUT, lambda v: v.update(code_set_release="FY" + chr(0x4E2D)))
        _, output = self.run_script()
        output.encode("ascii")
        self.assertIn("code_set_release is 'FY\\u4e2d'", output)


if __name__ == "__main__":
    unittest.main()
