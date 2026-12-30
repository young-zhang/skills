# /// script
# requires-python = ">=3.9"
# dependencies = ["jsonschema>=4.0"]
# ///
"""Tests for skills/writing/hire-your-mck/scripts/check.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/hire-your-mck/test_check.py

uv reads the inline metadata above and installs the package that the script needs.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sample_deck import SCRIPTS, Rows, chart_deck, check, derived, point, ref


class CheckTest(unittest.TestCase):
    def assert_reports(self, spec: dict[str, Any], *texts: str) -> None:
        """check.py must report one line for each text, and no other line."""
        found = check(spec)
        self.assertEqual(len(found), len(texts), found)
        for line, text in zip(found, texts):
            self.assertIn(text, line)


class ExampleTests(unittest.TestCase):
    def test_examples_have_no_failure(self) -> None:
        examples = sorted((SCRIPTS.parent / "examples").glob("*.json"))
        self.assertTrue(examples)
        for path in examples:
            with self.subTest(path.name):
                found = check(json.loads(path.read_text(encoding="utf-8")))
                self.assertEqual([line for line in found if line.startswith("[FAIL]")], [])


class ChartTests(CheckTest):
    """A chart type that cannot show a value or a benchmark is refused."""

    def test_unknown_value(self) -> None:
        refused = ["a height that is not in the data"]
        cases: list[tuple[str, Rows, float | None, list[str]]] = [
            ("line", [[5, None, 7]], None, refused),
            ("line", [[5, 6, None]], None, refused),
            ("line", [[5, 6, 7], [None, None, None]], None, refused),
            ("line", [[None, None, None]], 10, refused),
            ("stacked_area", [[5, 6, 7], [2, None, 3]], None, refused),
            ("line", [[None, None, None]], None, []),
            ("column", [[5, None, 7]], 10, []),
        ]
        for kind, rows, limit, texts in cases:
            with self.subTest(f"{kind} {rows} {limit}"):
                self.assert_reports(chart_deck(kind, rows, limit), *texts)

    def test_range(self) -> None:
        for limit, name in ((None, "p01"), (4, "limit")):
            with self.subTest(name):
                spec = chart_deck("column", [[5, 6]], limit)
                next(d for d in spec["data_points"] if d["id"] == name)["value_high"] = 8
                self.assert_reports(spec, f"only the low end of a range ({name})")

    def test_value_below_zero(self) -> None:
        self.assert_reports(chart_deck("stacked_area", [[5, 6, 7], [2, -1, 3]]), "a stacked area cannot show")
        self.assert_reports(chart_deck("stacked_column", [[5, 6, 7], [2, -1, 3]]))

    def test_value_below_zero_with_growth(self) -> None:
        rate = {"from": "Area 1", "to": "Area 3", "basis": "total", "point": ref("rate")}
        total = "(p02 + p12) / (p00 + p10) - 1"
        cases: list[tuple[str, Rows, str, list[str]]] = [
            ("column", [[4, 6, 5]], "p02 / p00 - 1", []),
            ("column", [[4, -6, 5]], "p02 / p00 - 1", ["columns with growth"]),
            ("stacked_column", [[5, 6, 7], [3, 1, 3]], total, []),
            ("stacked_column", [[5, 6, 7], [3, -1, 3]], total, ["columns with growth"]),
        ]
        for kind, rows, calc, texts in cases:
            with self.subTest(f"{kind} {rows}"):
                spec = chart_deck(kind, rows, growth=[rate])
                spec["data_points"].append(derived("rate", 0.25, "%", calc))
                self.assert_reports(spec, *texts)

    def test_benchmark(self) -> None:
        one: Rows = [[5, 6, 7]]
        two: Rows = [[5, 6, 7], [2, 3, 4]]
        cases: list[tuple[str, Rows, list[str]]] = [
            ("bar", one, []),
            ("column", two, []),
            ("stacked_column", two, []),
            ("line", one, []),
            ("line", two, ["a line chart with several series cannot show a benchmark; give it as its own series"]),
            ("bar", two, ["a bar chart with several series cannot show a benchmark"]),
            ("stacked_100", two, ["a stacked_100 chart with several series cannot"]),
            ("stacked_area", two, ["a stacked_area chart with several series cannot"]),
            ("waterfall", [[5, 2, 7]], ["a waterfall chart cannot show a benchmark"]),
        ]
        for kind, rows, texts in cases:
            with self.subTest(f"{kind} {rows}"):
                self.assert_reports(chart_deck(kind, rows, 4), *texts)

    def test_benchmark_beside_a_gap(self) -> None:
        spec = chart_deck("column", [[5, 7]], 4, gap=ref("gap"))
        spec["data_points"].append(derived("gap", 2, "$M", "p01 - p00"))
        self.assert_reports(spec, "gap and benchmark")

    def test_unknown_benchmark(self) -> None:
        unknown = {"label": "Limit", "point": ref(None)}
        self.assert_reports(chart_deck("column", [[5, 7]], benchmark=unknown), "the benchmark is not known")
        self.assert_reports(chart_deck("bar", [[5, 7]], benchmark=unknown))

    def test_chart_in_a_panel_and_on_a_backup_slide(self) -> None:
        body = chart_deck("line", [[5, None, 7]])["slides"][0]["body"]
        panels = {"kind": "panels", "panels": [{"header": "Sales", "body": body}]}
        for changes in ({"body": panels}, {"role": "backup"}):
            with self.subTest(next(iter(changes))):
                spec = chart_deck("line", [[5, None, 7]])
                spec["slides"][0].update(changes)
                self.assertIn("a height that is not in the data", "\n".join(check(spec)))


class CalculationTests(CheckTest):
    """The value of a calculated data point follows from the data points in its formula."""

    def test_inputs_are_listed(self) -> None:
        for listed, texts in (
            (["p00", "p01"], []),
            (["p00"], ["total: calc reads p01, which derived_from does not list"]),
        ):
            with self.subTest(listed):
                spec = chart_deck("column", [[5, 6]])
                spec["data_points"].append(derived("total", 11, "$M", "p00 + p01", derived_from=listed))
                self.assert_reports(spec, *texts)

    def test_rounding_of_the_result(self) -> None:
        cases: list[tuple[float, str, float, bool]] = [
            (0.02, "%", 0.01, False),
            (0.9, "%", 0.909, False),
            (0.047, "%", 0.0512, False),
            (0.64, "%", 0.646, False),
            (9.4, "%", 9.414, False),
            (0.42, "%", 0.425, True),
            (0.16, "$", 0.15, False),
            (0.15, "$", 0.1538, True),
            (194.3, "$K", 195.1, True),
            (120, "$M", 123, False),
        ]
        for value, unit, result, right in cases:
            with self.subTest(f"{result} stored as {value} {unit}"):
                spec = chart_deck("column", [[1, 6]])
                spec["data_points"].append(derived("total", value, unit, f"p00 * {result}"))
                self.assert_reports(spec, *([] if right else [f"calc 'p00 * {result}' gives"]))

    def test_ids_are_read_as_in_the_workbook(self) -> None:
        """An id can have a hyphen and a point, so a minus sign needs spaces around it."""
        for calc, texts in (("1 - 2.50 + 1-2", []), ("1-2.50 + 1-2", ["total: calc cannot be evaluated"])):
            with self.subTest(calc):
                spec = chart_deck("column", [[5, 6]])
                spec["data_points"] += [point("1-2", 3), point("2.50", 4)]
                spec["data_points"].append(derived("total", 0, "$M", calc, derived_from=["1-2", "2.50"]))
                self.assert_reports(spec, *texts)


if __name__ == "__main__":
    unittest.main()
