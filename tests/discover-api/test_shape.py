"""Tests for skills/utilities/discover-api/scripts/shape.py on made-up JSON.

Run from the repository root:

    make test

or, without Make:

    uv run tests/discover-api/test_shape.py
"""

from __future__ import annotations

import contextlib
import doctest
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "utilities" / "discover-api" / "scripts"))

import shape

DOC = {
    "patient": {"name": "Pat Example", "id": "X-123"},
    "results": [
        {"code": "GLU", "value": 91, "flag": None},
        {"code": "HDL", "value": 55.5, "flag": "H", "note": "made up"},
    ],
}


def run(argv: list[str], stdin: str = "") -> str:
    out = io.StringIO()
    old = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out):
            assert shape.main(argv) == 0
    finally:
        sys.stdin = old
    return out.getvalue()


class ShapeTest(unittest.TestCase):
    def test_doctests(self) -> None:
        self.assertEqual(doctest.testmod(shape).failed, 0)

    def test_no_values_in_output(self) -> None:
        text = "\n".join(shape.render(DOC))
        for value in ("Pat Example", "X-123", "GLU", "91", "55.5", "made up"):
            self.assertNotIn(value, text)
        self.assertIn("results[].note | str len 7 present 1/2", text)
        self.assertIn("results[].flag | null/str len 1", text)
        self.assertIn("patient.name | str len 11", text)

    def test_file_stdin_and_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "doc.json"
            path.write_text(json.dumps(DOC), encoding="utf-8")
            from_file = run([str(path)])
        self.assertEqual(from_file, run([], stdin=json.dumps(DOC)))
        self.assertEqual(
            run(["--root", "results.1"], stdin=json.dumps(DOC)).split("\n"),
            ["(root) | object len 4", "code | str len 3", "flag | str len 1", "note | str len 7", "value | number", ""],
        )

    def test_depth_counts_field_names_and_not_list_items(self) -> None:
        deep = {"a": {"b": {"c": {"d": 1}}}}
        self.assertEqual(
            shape.render(deep, depth=2),
            [
                "(root) | object len 1",
                "a | object len 1",
                "a.b | object len 1",
                "not shown: 2 fields deeper than 2 levels (--depth N shows more levels)",
            ],
        )
        # A hidden list counts as one field: its items are not a field of their own.
        self.assertEqual(
            shape.render({"a": {"b": [1, 2]}}, depth=1)[-1],
            "not shown: 1 field deeper than 1 level (--depth N shows more levels)",
        )
        self.assertEqual(len(shape.render(deep)), 5)  # 3 levels and the last line
        self.assertEqual(len(shape.render(deep, depth=4)), 5)  # each field, and no last line
        lists = {"items": [[{"id": 1, "tags": [{"name": "x"}]}]]}
        self.assertEqual(
            shape.render(lists, depth=2)[1:],
            [
                "items | array len 1",
                "items[] | array len 1",
                "items[][] | object len 2",
                "items[][].id | number",
                "items[][].tags | array len 1",
                "items[][].tags[] | object len 1",
                "not shown: 1 field deeper than 2 levels (--depth N shows more levels)",
            ],
        )

    def test_a_document_with_many_nested_levels(self) -> None:
        deep: dict[str, object] = {}
        for _ in range(1200):  # more levels than Python allows for a function that calls itself
            deep = {"a": deep}
        lines = shape.render(deep)
        self.assertEqual(lines[1:4], ["a | object len 1", "a.a | object len 1", "a.a.a | object len 1"])
        self.assertEqual(lines[4], "not shown: 1197 fields deeper than 3 levels (--depth N shows more levels)")

    def test_the_depth_option_counts_from_the_root_part(self) -> None:
        out = run(["--root", "results.1", "--depth", "1"], stdin=json.dumps({"results": [0, {"a": {"b": {"c": 1}}}]}))
        self.assertEqual(
            out.split("\n"),
            [
                "(root) | object len 1",
                "a | object len 1",
                "not shown: 2 fields deeper than 1 level (--depth N shows more levels)",
                "",
            ],
        )

    def test_the_first_line_is_the_document_itself(self) -> None:
        self.assertEqual(shape.render([1])[0], "(root) | array len 1")
        self.assertEqual(shape.render([1, 2])[0], "(root) | array len 2")
        self.assertEqual(shape.render({}), ["(root) | object len 0"])
        self.assertEqual(shape.render(7), ["(root) | number"])


if __name__ == "__main__":
    unittest.main()
