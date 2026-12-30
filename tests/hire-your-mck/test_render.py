# /// script
# requires-python = ">=3.9"
# dependencies = ["python-pptx>=1.0.0", "openpyxl>=3.1", "pillow>=9.0"]
# ///
"""Tests for skills/writing/hire-your-mck/scripts/render.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/hire-your-mck/test_render.py

uv reads the inline metadata above and installs the packages that the script needs.
"""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sample_deck
from sample_deck import chart, deck, point, ref, render

sys.path.insert(0, str(sample_deck.SCRIPTS))
pptx_render = importlib.import_module("renderer.pptx_render")

MINUS, DASH = "\u2212", "\u2013"  # the signs that the renderer writes for a negative number and for a range


class LabelTests(unittest.TestCase):
    """A label shows the decimals and the unit of its data point."""

    def test_data_point_with_decimals(self) -> None:
        cases = [
            ({"value": 1.92, "unit": "x", "decimals": 2}, "1.92x"),
            ({"value": 2.5, "unit": "pp", "decimals": 2}, "2.50 pp"),
            ({"value": -8, "unit": "pp", "decimals": 1}, f"{MINUS}8.0 pp"),
            ({"value": 4.25, "unit": "M", "decimals": 2}, "4.25M"),
            ({"value": 120.4, "unit": "k", "decimals": 0}, "120k"),
            ({"value": 2.3, "unit": "$M", "decimals": 2}, "$2.30M"),
            ({"value": 0.4215, "unit": "%", "decimals": 0}, "42%"),
            ({"value": 1234.5, "unit": "accounts", "decimals": 1}, "1,234.5"),
            ({"value": 4, "value_high": 5.5, "unit": "M", "decimals": 2}, f"4.00{DASH}5.50M"),
            ({"value": 3, "value_high": 3.7, "unit": "x"}, f"3.0{DASH}3.7x"),
            ({"value": 0.0005, "value_high": 0.001, "unit": "%"}, f"0.05{DASH}0.1%"),
            ({"value": 0, "value_high": 2.5, "unit": "$M"}, f"$0{DASH}2.5M"),
        ]
        for data, label in cases:
            with self.subTest(label):
                spec = pptx_render.Spec({"data_points": [{"id": "a", **data}]})
                self.assertEqual(pptx_render.dp_fmt(spec, ref("a")), label)

    def test_chart_format(self) -> None:
        cases = [
            ([2.3, 12], "$M", None, ["$2.3M", "$12.0M"]),
            ([2.3, 12], "$M", '"$"#,##0"M"', ["$2M", "$12M"]),
            ([1.92, 3], "x", '0.00"x"', ["1.92x", "3.00x"]),
            ([1.92, 3], "x", None, ["1.9x", "3x"]),
        ]
        for values, unit, value_format, labels in cases:
            with self.subTest(labels):
                points = [point(name, value, unit) for name, value in zip("ab", values)]
                body = chart("column", {"Sales": ["a", "b"]}, value_format=value_format)
                self.assertEqual(render(deck(body, points)).charts[0]["labels"], [labels])

    def test_bar_table_and_dumbbell(self) -> None:
        points = [point("a", 1.5, "pp"), point("b", 3, "pp"), point("c", 1.25, "M", decimals=2)]
        points.append(point("d", 3, "M", decimals=2))
        rows = [
            {"label": n, "cells": [{"point": ref(p)}, {"point": ref(q)}]}
            for n, p, q in (("X", "a", "c"), ("Y", "b", "d"))
        ]
        table = {"kind": "bartable", "columns": [{"header": "Change"}, {"header": "Users"}], "rows": rows}
        texts = render(deck(table, points, unit_line="**Users**, change")).texts
        self.assertEqual([t for t in texts if t.endswith(("pp", "M"))], ["1.5 pp", "1.25M", "3.0 pp", "3.00M"])
        dots = {
            "kind": "dumbbell",
            "names": ["2025", "2026"],
            "rows": [{"label": "X", "from": ref("a"), "to": ref("b")}],
        }
        texts = render(deck(dots, points)).texts
        self.assertEqual([t for t in texts if t.endswith("pp")], ["1.5 pp", "3.0 pp"])

    def test_unknown_step_of_a_waterfall(self) -> None:
        points = [point("a", 2.5, "$B"), point("b", 1, "$B"), point("d", 4.5, "$B")]
        steps = render(deck(chart("waterfall", {"Sales": ["a", "b", None, "d"]}), points, status="drafted"))
        self.assertEqual([t for t in sum(steps.charts[0]["labels"], []) if t], ["$2.5B", "+$1.0B", "$?B", "$4.5B"])
        ghost = render(deck(chart("waterfall", {"Sales": [None, None, None]}), [], status="ghost"))
        self.assertEqual([t for t in sum(ghost.charts[0]["labels"], []) if t], ["?", "?", "?"])


if __name__ == "__main__":
    unittest.main()
