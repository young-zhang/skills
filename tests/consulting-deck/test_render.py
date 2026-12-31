# /// script
# requires-python = ">=3.9"
# dependencies = ["python-pptx>=1.0.0", "openpyxl>=3.1", "pillow>=9.0"]
# ///
"""Tests for skills/writing/consulting-deck/scripts/render.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/consulting-deck/test_render.py

uv reads the inline metadata above and installs the packages that the script needs.
"""

from __future__ import annotations

import importlib
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sample_deck
from sample_deck import CHART, DRAWING, SLIDE, Rendered, Rows, chart, chart_deck, deck, derived, point, ref, render

sys.path.insert(0, str(sample_deck.SCRIPTS))
grade = importlib.import_module("renderer.grade").grade
pptx_render = importlib.import_module("renderer.pptx_render")
tokens = importlib.import_module("renderer.tokens")
xlsx_render = importlib.import_module("renderer.xlsx_render")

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
        """The last text of each case is the number format of the cells in the chart."""
        cases: list[tuple[list[float], str, str | None, list[str], str]] = [
            ([2.3, 12], "$M", None, ["$2.3M", "$12.0M"], '"$"#,##0.0"M"'),
            ([47, 12], "$M", None, ["$47M", "$12M"], '"$"#,##0"M"'),
            ([383, 47], "$K", None, ["$383K", "$47K"], "#,##0"),
            ([0.1402, 0.5], "%", None, ["14.0%", "50.0%"], "0.0%"),
            ([7.55, 12], "$", None, ["$7.55", "$12.00"], "#,##0.00"),
            ([0.864, 0.5], "index", None, ["0.864", "0.500"], "#,##0.000"),
            ([0.864, 12], "index", None, ["0.9", "12.0"], "#,##0.0"),
            ([2.3, 12], "$M", '"$"#,##0"M"', ["$2M", "$12M"], '"$"#,##0"M"'),
            ([2.3, 12], "$M", "$0.0B", ["$2.3M", "$12.0M"], '"$"0.0"M"'),
            ([1.92, 3], "x", '0.00"x"', ["1.92x", "3.00x"], '0.00"x"'),
            ([1.92, 3], "x", None, ["1.9x", "3.0x"], '0.0"x"'),
            ([0.864, 3], "x", "0.0", ["0.864x", "3.0x"], '0.0"x"'),
            ([0.05, 3], "x", None, ["0.05x", "3.00x"], '0.00"x"'),
            ([1.04, 3], "x", None, ["1.04x", "3.00x"], '0.00"x"'),
            ([0.864, 3], "x", None, ["0.86x", "3.00x"], '0.00"x"'),
            ([0.004, 3], "x", None, ["0.004x", "3.00x"], '0.00"x"'),
            ([0.995, 3], "x", None, ["0.995x", "3.00x"], '0.00"x"'),
            ([0.994, 3], "x", None, ["0.99x", "3.00x"], '0.00"x"'),
            ([2, 3], "x", None, ["2x", "3x"], '0"x"'),
            ([1.92, 3], "x", "0", ["2x", "3x"], '0"x"'),
            ([0.42, 1.75], "x", "0.##", ["0.42x", "1.75x"], '0.00"x"'),
            ([0.42, 1.5], "$M", "#,##0.0#", ["$0.42M", "$1.50M"], '"$"#,##0.00"M"'),
            ([47, 12], "$M", "#,##0.##", ["$47M", "$12M"], '"$"#,##0"M"'),
            ([0.42, 0.5], "%", "0.0##", ["42.0%", "50.0%"], "0.0%"),
            ([0.42, 1.75], "", "0.0#", ["0.42", "1.75"], "0.00"),
            ([0.0042, 0.5], "", "0.##%", ["0.42%", "50.00%"], "0.00%"),
            ([0.0000001, 2], "", "0.#######", ["0.0000001", "2.0000000"], "0.0000000"),
            ([0.42, 0.5], "%", "0.0", ["42.0%", "50.0%"], "0.0%"),
            ([0.42, 0.5], "%", '0.0"x";-0.0"x"', ["42.0%", "50.0%"], "0.0%"),
            ([0.42, 0.5], "%", "General", ["42%", "50%"], "0%"),
            ([8, 12], "pp", "0%", ["8", "12"], "0"),
            ([2.3, 12], "M", "0.0", ["2.3", "12.0"], '0.0"M"'),
            ([4200, 50], "accounts", '"$"#,##0,"K"', ["4,200", "50"], "#,##0"),
        ]
        for values, unit, value_format, labels, code in cases:
            with self.subTest(f"{unit} {value_format}"):
                points = [point(name, value, unit) for name, value in zip("ab", values)]
                body = chart("column", {"Sales": ["a", "b"]}, value_format=value_format)
                page = render(deck(body, points))
                self.assertEqual(page.labels(), [labels])
                self.assertEqual(page.charts[0].findtext(f".//{CHART}val//{CHART}formatCode"), code)

    def test_decimals_of_a_chart(self) -> None:
        """All bars have the decimals of the format, or else of the value that asks for the most, or needs the most."""
        cases: list[tuple[dict[str, float], float, str | None, list[str], str]] = [
            ({"decimals": 3}, 300, None, ["299.000", "317.000", "300.000"], "#,##0.000"),
            ({"decimals": 3}, 300, "0.0", ["299.0", "317.0", "300.0"], "0.0"),
            ({}, 12.5, None, ["299.0", "317.0", "12.5"], "#,##0.0"),
        ]
        for fields, limit, number_format, labels, code in cases:
            with self.subTest(labels):
                points = [point("a", 299, "index", **fields), point("b", 317, "index"), point("limit", limit, "index")]
                body = chart("bar", {"Index": ["a", "b"]}, benchmark={"label": "Limit", "point": ref("limit")})
                body.update({"value_format": number_format} if number_format else {})
                page = render(deck(body, points))
                self.assertEqual(page.labels(), [labels])
                self.assertEqual(page.charts[0].findtext(f".//{CHART}val//{CHART}formatCode"), code)

    def test_decimals_of_a_benchmark_line(self) -> None:
        """The label of the line has the decimals that its data point asks for, unless the chart has a format."""
        cases: list[tuple[dict[str, float], str | None, str]] = [
            ({}, None, "8.2"),
            ({"decimals": 2}, None, "8.24"),
            ({"decimals": 2}, "0.0", "8.2"),
        ]
        for fields, number_format, shown in cases:
            with self.subTest(shown, number_format=number_format):
                points = [point("a", 10, "index"), point("b", 12, "index"), point("limit", 8.24, "index", **fields)]
                body = chart("column", {"Index": ["a", "b"]}, benchmark={"label": "Limit", "point": ref("limit")})
                body.update({"value_format": number_format} if number_format else {})
                self.assertIn(f"Limit  {shown}", render(deck(body, points)).texts())

    def test_whole_numbers_of_other_charts(self) -> None:
        for kind in ("waterfall", "stacked_area"):
            with self.subTest(kind):
                page = render(chart_deck(kind, [[47, 9, 56]]))
                self.assertEqual(page.charts[0].findtext(f".//{CHART}val//{CHART}formatCode"), '"$"#,##0"M"')
                self.assertTrue([t for t in [*page.texts(), *sum(page.labels(), [])] if t.endswith("$56M")])

    def test_line_ends(self) -> None:
        """The value at the end of a line has its unit and the decimals of the other labels."""
        cases: list[tuple[str, list[float], list[str]]] = [
            ("$K", [47, 65, 94, 130], ["$130K", "$65K"]),
            ("$K", [47.2, 65, 94, 130], ["$130.0K", "$65.0K"]),
            ("M", [4, 5, 8, 10], ["10M", "5M"]),
            ("pp", [4, 5, 8, 10], ["10 pp", "5 pp"]),
        ]
        for unit, values, ends in cases:
            with self.subTest(ends):
                points = [point(name, value, unit) for name, value in zip("abcd", values)]
                texts = render(deck(chart("line", {"Low": ["a", "b"], "High": ["c", "d"]}), points)).texts()
                self.assertEqual(
                    [t for t in texts if t.startswith(("Low", "High"))], [f"High  {ends[0]}", f"Low  {ends[1]}"]
                )

    def test_scatter_axes_without_a_format(self) -> None:
        """The numbers of an axis have the decimals of its step: with one decimal, 0.25 shows as 0.3. The cells keep a
        decimal when the steps are whole numbers."""
        cases: list[tuple[str, list[float], list[float], list[str]]] = [
            ("index", [10, 20, 35], [0.3, 0.7, 1.2], ["#,##0", "#,##0.00"]),
            ("index", [1, 5, 11], [10, 20, 35], ["#,##0.0", "#,##0"]),
            ("%", [0.011, 0.014, 0.02], [0.1, 0.2, 0.35], ["0.00%", "0%"]),
        ]
        for unit, across, up, codes in cases:
            with self.subTest(codes):
                points = [point(f"x{i}", value, unit) for i, value in enumerate(across)]
                points += [point(f"y{i}", value, unit) for i, value in enumerate(up)]
                body = chart("scatter", {"X": ["x0", "x1", "x2"], "Y": ["y0", "y1", "y2"]})
                page = render(deck(body, points)).charts[0]
                axes = page.iterfind(f".//{CHART}valAx/{CHART}numFmt")
                self.assertEqual([number_format.get("formatCode") for number_format in axes], codes)
                self.assertIn(".0", page.findtext(f".//{CHART}xVal//{CHART}formatCode") or "")

    def test_scatter_format(self) -> None:
        points = [point("a", 0.42, "%"), point("b", 0.5, "%"), point("c", 8, "pp"), point("d", 12, "pp")]
        body = chart("scatter", {"Share": ["a", "b"], "Change": ["c", "d"]}, x_format="0.0", value_format="0%")
        axes = render(deck(body, points)).charts[0].iterfind(f".//{CHART}valAx/{CHART}numFmt")
        self.assertEqual([number_format.get("formatCode") for number_format in axes], ["0.0%", "0"])

    def test_cells_of_a_scatter(self) -> None:
        """Each column of the data has its own unit. In a cell with a percent format, Excel reads a typed 12 as 12%."""
        points = [point(f"{name}{i}", 0.2 + i, unit) for name, unit in zip("xyz", ("$M", "%", "k")) for i in range(3)]
        names: dict[str, list[str | None]] = {letter: [f"{letter.lower()}{i}" for i in range(3)] for letter in "XYZ"}
        for columns, formats, codes in (
            ("XY", {}, ['"$"#,##0.0"M"', "0.0%"]),
            ("XY", {"x_format": "0.00", "value_format": "0"}, ['"$"0.00"M"', "0%"]),
            ("XYZ", {}, ["General", "0.0%", "General"]),
        ):
            with self.subTest(codes):
                body = chart("scatter", {letter: names[letter] for letter in columns}, **formats)
                cells = render(deck(body, points)).chart_cells()
                self.assertEqual([cell.number_format for cell in cells if cell.row == 3], codes)

    def test_unknown_point_of_a_scatter(self) -> None:
        """A point with an unknown position or an unknown bubble size has a "?", and a dashed outline in place of a fill."""
        unknown_x: Rows = [[1, None, 3], [4, 6, 9]]
        unknown_y: Rows = [[1, 2, 3], [4, None, 9], [5, 3, 2]]
        unknown_size: Rows = [[1, 2, 3], [4, 6, 9], [5, None, 2]]
        for rows in (unknown_x, unknown_y, unknown_size):
            with self.subTest(rows):
                page = render(chart_deck("scatter", rows, x_label="Sales", y_label="Cost"))
                self.assertEqual(page.labels(), [["Area 1", "Area 2 ?", "Area 3"]])
                for path in (f".//{CHART}spPr/{DRAWING}noFill", f".//{DRAWING}prstDash"):
                    marks = [mark.find(path) is not None for mark in page.charts[0].iter(CHART + "dPt")]
                    self.assertEqual(marks, [False, True, False], path)

    def test_trend_line_of_a_scatter(self) -> None:
        """PowerPoint calculates it from every place in the chart, and an unknown position has a place that is not data."""
        cases: list[tuple[Rows, bool]] = [
            ([[1, 2, 3], [4, 6, 9]], True),
            ([[1, 2, 3], [4, 6, 9], [5, None, 2]], True),
            ([[1, None, 3], [4, 6, 9]], False),
            ([[1, 2, 3], [4, None, 9]], False),
            ([[1, None, 3], [4, 6, None]], False),
        ]
        for rows, drawn in cases:
            with self.subTest(rows):
                page = render(chart_deck("scatter", rows, x_label="Sales", y_label="Cost", trendline=True))
                self.assertEqual(page.charts[0].find(f".//{CHART}trendline") is not None, drawn)

    def test_bar_table_and_dumbbell(self) -> None:
        points = [point("a", 1.5, "pp"), point("b", 3, "pp"), point("c", 1.25, "M", decimals=2)]
        points.append(point("d", 3, "M", decimals=2))
        rows = [
            {"label": n, "cells": [{"point": ref(p)}, {"point": ref(q)}]}
            for n, p, q in (("X", "a", "c"), ("Y", "b", "d"))
        ]
        table = {"kind": "bartable", "columns": [{"header": "Change"}, {"header": "Users"}], "rows": rows}
        texts = render(deck(table, points, unit_line="**Users**, change")).texts()
        self.assertEqual([t for t in texts if t.endswith(("pp", "M"))], ["1.5 pp", "1.25M", "3.0 pp", "3.00M"])
        dots = {
            "kind": "dumbbell",
            "names": ["2025", "2026"],
            "rows": [{"label": "X", "from": ref("a"), "to": ref("b")}],
        }
        texts = render(deck(dots, points)).texts()
        self.assertEqual([t for t in texts if t.endswith("pp")], ["1.5 pp", "3.0 pp"])

    def test_order_of_a_dumbbell_chart(self) -> None:
        """The widest gap comes first. The rows with a gap that is not known come last, in the order of the spec."""
        points = [point("a", 0.9, "%"), point("b", 0.4, "%"), point("c", 0.6, "%"), point("d", 0.5, "%")]
        pairs = {"North": ("d", None), "East": (None, "a"), "Bay": ("c", "c"), "South": ("d", "c"), "West": ("b", "c")}
        rows = [{"label": name, "from": ref(first), "to": ref(last)} for name, (first, last) in pairs.items()]
        texts = render(deck({"kind": "dumbbell", "names": ["2025", "2026"], "rows": rows}, points)).texts()
        self.assertEqual([t for t in texts if t in pairs], ["West", "South", "Bay", "North", "East"])

    def test_shared_decimals(self) -> None:
        """The values of one column have the same decimals: as many as one of them asks for, or needs."""
        cases: list[tuple[str, list[tuple[float, dict[str, float]]], list[str]]] = [
            (
                "%",
                [(0.0004, {"decimals": 2}), (0.012, {"decimals": 1}), (0.025, {"decimals": 1})],
                ["0.04%", "1.20%", "2.50%"],
            ),
            ("x", [(1.92, {"decimals": 2}), (3, {})], ["1.92x", "3.00x"]),
            ("x", [(1.2, {"decimals": 1}), (0.864, {})], ["1.200x", "0.864x"]),
            ("%", [(0.1, {"decimals": 0}), (0.3, {"decimals": 1}), (0.0004, {})], ["10.00%", "30.00%", "0.04%"]),
            ("%", [(0.42, {}), (0.425, {})], ["42.0%", "42.5%"]),
            ("x", [(3, {}), (4, {"value_high": 5.5})], ["3.0x", "4.0\u20135.5x"]),
        ]
        for unit, values, labels in cases:
            with self.subTest(labels):
                points = [point(f"p{i}", value, unit, **fields) for i, (value, fields) in enumerate(values)]
                rows = [{"label": f"Area {i}", "cells": [{"point": ref(f"p{i}")}]} for i in range(len(values))]
                table = {"kind": "bartable", "columns": [{"header": "Share"}], "rows": rows}
                self.assertEqual([t for t in render(deck(table, points)).texts() if t in labels], labels)

    def test_legend_of_a_map(self) -> None:
        """The legend has the unit of the data, also when the value of the first region is not known."""
        regions = [{"code": "USA", "point": ref(None)}, {"code": "CAN", "point": ref("share")}]
        body = {"kind": "map", "geo": "world", "regions": regions, "breaks": [0.2, 0.3, 0.4]}
        cases = [
            ("choropleth", ["40% or more", "30%\u201340%", "20%\u201330%", "Under 20%"]),
            ("bubble", ["42%", "20% \u00b7 4%; area = value"]),
        ]
        for style, labels in cases:
            with self.subTest(style):
                texts = render(deck({**body, "style": style}, [point("share", 0.42, "%")])).texts()
                self.assertEqual([t for t in texts if "%" in t], labels)

    def test_near_limits_in_the_legend_of_a_map(self) -> None:
        """Two limits of the classes do not read the same."""
        regions = [{"code": code, "point": ref(code)} for code in ("CA", "TX", "NY")]
        points = [point(code, value) for code, value in (("CA", 1.2), ("TX", 1.25), ("NY", 1.3))]
        body = {"kind": "map", "geo": "us_states", "style": "choropleth", "regions": regions}
        for breaks, labels in (
            ({"breaks": [1.21, 1.24]}, ["$1.24M or more", "$1.21M\u2013$1.24M", "Under $1.21M"]),
            ({"breaks": [1.2411, 1.2412]}, ["$1.2412M or more", "$1.2411M\u2013$1.2412M", "Under $1.2411M"]),
            ({"breaks": [1.2, 1.3]}, ["$1.3M or more", "$1.2M\u2013$1.3M", "Under $1.2M"]),
        ):
            with self.subTest(breaks):
                texts = render(deck({**body, **breaks}, points)).texts()
                self.assertEqual([t for t in texts if "$1" in t], labels)

    def test_shades_of_a_map(self) -> None:
        """In each theme, the lowest class of a map is clearly darker than a region with no data."""
        no_data = pptx_render._luma(pptx_render.MAP_LAND)
        for theme in tokens.load_themes()["themes"]:
            for classes in (2, 5, 7):
                with self.subTest(f"{theme} {classes}"):
                    shades = pptx_render._class_colors(tokens.resolve(theme), classes)
                    self.assertEqual(len(set(shades)), classes)
                    self.assertLess(pptx_render._luma(shades[0]), no_data - 0.1)

    def test_unknown_step_of_a_waterfall(self) -> None:
        points = [point("a", 2.5, "$B"), point("b", 1, "$B"), point("d", 4.5, "$B")]
        steps = render(deck(chart("waterfall", {"Sales": ["a", "b", None, "d"]}), points, status="drafted"))
        self.assertEqual([t for t in sum(steps.labels(), []) if t], ["$2.5B", "+$1.0B", "$?B", "$4.5B"])
        ghost = render(deck(chart("waterfall", {"Sales": [None, None, None]}), [], status="ghost"))
        self.assertEqual([t for t in sum(ghost.labels(), []) if t], ["?", "?", "?"])


def draw(kind: str, rows: Rows, limit: float | None = None, **fields: Any) -> Rendered:
    return render(chart_deck(kind, rows, limit, **fields))


def number(node: ET.Element, path: str, name: str = "val") -> float:
    """A number in an attribute of the first node at the path."""
    found = node.find(path)
    return float("nan") if found is None else float(found.get(name, "nan"))


def axis(page: Rendered) -> tuple[float, float]:
    """The lowest and the highest value of the value axis."""
    scale = f".//{CHART}valAx/{CHART}scaling/{CHART}"
    return number(page.charts[0], scale + "min"), number(page.charts[0], scale + "max")


def height(page: Rendered, node: ET.Element) -> float:
    """The value on the axis at the top edge of a shape. The chart must have a fixed plot area."""
    frame, layout = f".//{SLIDE}graphicFrame/{SLIDE}xfrm/{DRAWING}", f".//{CHART}manualLayout/{CHART}"
    top, tall = number(page.slide, frame + "off", "y"), number(page.slide, frame + "ext", "cy")
    top, tall = top + tall * number(page.charts[0], layout + "y"), tall * number(page.charts[0], layout + "h")
    low, high = axis(page)
    return high - (number(node, f".//{DRAWING}off", "y") - top) / tall * (high - low)


def ends(page: Rendered, kind: str) -> list[float]:
    """The ends of the columns as drawn. A stack has one end below zero and one above it."""
    series = [
        [float(v.text or "nan") for v in s.iterfind(f"{CHART}val//{CHART}v")]
        for s in page.charts[0].iter(CHART + "ser")
    ]
    if kind != "stacked_column":
        return sum(series, [])
    return [sum(side(v, 0) for v in column) for column in zip(*series) for side in (min, max)]


class AxisTests(unittest.TestCase):
    """The axis holds all that a chart draws, and a benchmark line has the height of its value."""

    def assert_axis_holds_all(self, page: Rendered, kind: str) -> None:
        low, high = axis(page)
        self.assertLessEqual(low, min(ends(page, kind)))
        self.assertGreaterEqual(high, max(ends(page, kind)))

    def test_benchmark(self) -> None:
        """Each case has the chart type, the values, the benchmark, and the side of the line where its label stands."""
        cases: list[tuple[str, Rows, float, str]] = [
            ("stacked_column", [[10, 9, 2], [10, 9, 3]], 12, "right"),
            ("stacked_column", [[10, 9], [-3, -6]], -4, "left"),
            ("column", [[10, -5, 7]], 8, "right"),
            ("column", [[10, 6]], -3, "left"),
            ("column", [[-10, -1]], -5, "right"),
            ("column", [[0, 0]], 0, "left"),
            ("column", [[None, None]], 0.2, "left"),
            ("line", [[5, -3, 7]], 4, "left"),
        ]
        for kind, rows, limit, side in cases:
            with self.subTest(f"{kind} {rows} {limit}"):
                page = draw(kind, rows, limit)
                self.assert_axis_holds_all(page, kind)
                dashes = [n for n in page.slide.iter(SLIDE + "cxnSp") if n.find(f".//{DRAWING}prstDash") is not None]
                self.assertEqual([round(height(page, line), 3) for line in dashes], [limit])
                label = next(n for n in page.slide.iter(SLIDE + "sp") if "Limit" in "".join(n.itertext()))
                self.assertEqual("right" if label.find(f".//{DRAWING}pPr[@algn='r']") is not None else "left", side)
                self.assertEqual(height(page, label) > limit, limit >= 0)  # on the side of the line away from zero
                names = page.charts[0].find(f".//{CHART}catAx/{CHART}tickLblPos")
                assert names is not None
                self.assertEqual(names.get("val") == "low", axis(page)[0] < 0)

    def test_no_room_for_the_label_of_a_benchmark(self) -> None:
        """When each column passes the line, its label has no free place. A bar chart has a bar for the benchmark."""
        advice = (
            "use chart_type 'bar' with one series, where the benchmark is a bar of its own, or state it in the text"
        )
        for kind, warned in (("column", True), ("bar", False)):
            with self.subTest(kind):
                page = draw(kind, [[10, 9, 8]], 4)
                self.assertEqual(advice in page.printed, warned)
                self.assertTrue(any("Limit" in text for text in [*page.texts(), *page.charts[0].itertext()]))

    def test_parts_of_a_stack(self) -> None:
        cases: list[Rows] = [[[10, 9], [-4, 2]], [[10, 9], [-12, 2]], [[10, 9], [None, None]]]
        for rows in cases:
            with self.subTest(str(rows)):
                self.assert_axis_holds_all(draw("stacked_column", rows), "stacked_column")

    def test_unknown_values_end_under_the_benchmark(self) -> None:
        for kind in ("column", "stacked_column"):
            with self.subTest(kind):
                self.assertLess(max(ends(draw(kind, [[None, None], [None, None]], 12), kind)), 12)

    def test_unknown_benchmark(self) -> None:
        page = draw("column", [[95, 100]], benchmark={"label": "Limit", "point": ref(None)})
        self.assertEqual(axis(page)[0], 0)

    def test_forecast_with_no_known_value(self) -> None:
        for kind in ("column", "stacked_column", "stacked_100", "line"):
            for count in (1, 2):
                with self.subTest(f"{kind} {count}"):
                    self.assertIn("Forecast", draw(kind, [[None] * 3] * count, forecast_from="Area 3").texts())

    def test_names_of_the_layers(self) -> None:
        for rows, limit in (([[10, 9], [4, 2]], 12), ([[10, 9], [-4, 2]], None)):
            with self.subTest(f"{rows} {limit}"):
                page = draw("stacked_column", rows, limit, forecast_from="Area 2")
                self.assertIsNotNone(page.charts[0].find(f".//{CHART}legend"))

    def test_value_beside_the_line(self) -> None:
        for sign in (1, -1):
            with self.subTest(sign):
                page = draw("column", [[5 * sign, 2 * sign]], 5.4 * sign)
                places = [n.get("val") for n in page.charts[0].iterfind(f".//{CHART}dLbl/{CHART}dLblPos")]
                self.assertEqual(places, ["inEnd", "outEnd"])

    def test_unknown_part(self) -> None:
        page = draw("stacked_column", [[None, None], [10, 9]])
        colors = [n.get("val") for n in page.charts[0].iterfind(f".//{CHART}dLbl//{DRAWING}srgbClr")]
        self.assertNotIn("FFFFFF", colors[:2])

    def test_ticks_of_a_cost_curve(self) -> None:
        """A percentage is stored as a fraction, but the axis shows it as a percentage."""
        cases: list[tuple[str, list[float], str, list[float], list[str]]] = [
            ("users", [1e6, 2e6, 2e6], "%", [0.05, 0.1, 0.2], ["0%", "5%", "10%", "15%", "20%", "0", "1,000,000"]),
            ("%", [0.2, 0.3, 0.5], "$", [5, 10, 20], ["0", "5", "10", "15", "20", "0%", "20%", "40%"]),
            ("$M", [1, 2, 2], "%", [-0.15, -0.05, 0.05], ["-15%", "-10%", "-5%", "0%", "5%", "0", "1", "2"]),
        ]
        for width, widths, height, heights, ticks in cases:
            with self.subTest(width):
                points = [point(f"w{i}", value, width) for i, value in enumerate(widths)]
                points += [point(f"h{i}", value, height) for i, value in enumerate(heights)]
                items = [{"label": "North", "width": ref(f"w{i}"), "height": ref(f"h{i}")} for i in range(3)]
                curve = {"kind": "cost_curve", "x_label": "Volume", "y_label": "Cost", "items": items}
                texts = [t for t in render(deck(curve, points)).texts() if t and not t.strip("0123456789,.e+-%")]
                self.assertEqual(texts[: len(ticks)], ticks)

    def test_bars_of_a_table(self) -> None:
        """The bars of a column have one scale, also when their labels have different widths."""
        points = [point("a", 3, "x"), point("b", 4, "x", value_high=5.5), point("c", 1.92, "x")]
        for columns, sizes, warned in ((1, [3, 4, 1.92], False), (9, [4, 4, 4], True)):
            with self.subTest(columns):
                rows = [{"label": name, "cells": [{"point": ref(name)}] * columns} for name in "abc"]
                table = {"kind": "bartable", "columns": [{"header": "Ratio"}] * columns, "rows": rows}
                page = render(deck(table, points))
                shapes = page.slide.iterfind(f".//{SLIDE}spPr[{DRAWING}solidFill]")
                bars = [number(shape, f".//{DRAWING}ext", "cx") for shape in shapes]
                self.assertEqual([round(4 * bar / bars[columns], 3) for bar in bars[::columns]], sizes)
                self.assertEqual("too little room" in page.printed, warned)

    def test_total_of_a_table(self) -> None:
        """A total is on the scale of its column, so its bar is longer than the bars of the parts."""
        for total, warned in ((180, False), (9000, True)):
            with self.subTest(total):
                points = [point("total", total), point("north", 100), point("south", 80)]
                rows = [{"label": p["id"], "cells": [{"point": ref(p["id"])}, {"text": "Growth"}]} for p in points]
                rows[0]["benchmark"] = True
                columns = [{"header": "Sales, $M"}, {"header": "Why", "kind": "text"}]
                page = render(deck({"kind": "bartable", "columns": columns, "rows": rows}, points))
                bars = [
                    number(s, f".//{DRAWING}ext", "cx")
                    for s in page.slide.iterfind(f".//{SLIDE}spPr[{DRAWING}solidFill]")
                ]
                self.assertEqual([round(total * bar / bars[0]) for bar in bars], [total, 100, 80])
                self.assertEqual("too little room" in page.printed, warned)

    def test_bars_below_zero(self) -> None:
        """The bar of a value below zero goes from a zero line to the left, on one scale with the others."""
        cases: list[list[float | None]] = [[3, -2, 1], [-3, 0, -0.5], [3, 2, 1], [1, -4, None]]
        for kind, height, share in (("bartable", 0.24, 0.45), ("levers", 0.28, 0.5), ("sidebar", 0.08, 0.4)):
            for values in cases:
                with self.subTest(f"{kind} {values}"):
                    page = render(self.bars_of(kind, values))
                    bars = [frame(shape) for shape in page.slide.iter(SLIDE + "sp")]
                    bars = [f for f in bars if round(f[3] - f[1], 3) == height]
                    ends = [-4 * share if value is None else value for value in values]  # a share of the longest bar
                    low, high = min(0, *ends), max(0, *ends)
                    left, right = min(f[0] for f in bars), max(f[2] for f in bars)
                    unit = (right - left) / (high - low)
                    found = [[round((edge - left) / unit + low, 2) for edge in (f[0], f[2])] for f in bars]
                    self.assertEqual(found, [sorted([0, value]) for value in ends if value])  # 0 has only the line
                    lines = [frame(line) for line in page.slide.iter(SLIDE + "cxnSp")]
                    zero = [f for f in lines if f[0] == f[2] and abs(f[0] - left + low * unit) < 0.001]
                    self.assertEqual(len(zero), 3 if low < 0 else 0)

    def test_bars_of_two_units(self) -> None:
        """Known values in two units have no bars in a list of levers and in a sidebar. An unknown value has no unit."""
        cases: list[tuple[list[float | None], str, int]] = [
            ([3, None, 0.5], "$M", 3),
            ([3, None, 0.5], "%", 0),
            ([None, None, None], "", 3),
        ]
        for kind, height in (("levers", 0.28), ("sidebar", 0.08)):
            for values, unit, count in cases:
                with self.subTest(f"{kind} {values} {unit}"):
                    spec = self.bars_of(kind, values)
                    for data in spec["data_points"][1:]:
                        data["unit"] = unit
                    shapes = [frame(shape) for shape in render(spec).slide.iter(SLIDE + "sp")]
                    self.assertEqual(len([f for f in shapes if round(f[3] - f[1], 3) == height]), count)

    def test_bars_of_two_metrics(self) -> None:
        """Levers whose known numbers measure two things have no bars. The metric of an unknown number does not count,
        and its bar is dashed."""
        for metrics, dashed in (
            (("Sales", None, "Sales"), [False, True, False]),
            (("Sales", "Cost", "Sales"), [False, True, False]),
            (("Sales", None, "Cost"), []),
        ):
            with self.subTest(metrics):
                spec = self.bars_of("levers", [3, None, 0.5])
                for item, metric in zip(spec["slides"][0]["body"]["items"], metrics):
                    if metric:
                        item["metric"] = metric
                shapes = [(frame(shape), shape) for shape in render(spec).slide.iter(SLIDE + "sp")]
                bars = [shape for f, shape in shapes if round(f[3] - f[1], 3) == 0.28]
                self.assertEqual([bar.find(f".//{DRAWING}prstDash") is not None for bar in bars], dashed)

    def test_bar_beside_a_metric(self) -> None:
        """The bar of a lever is above the text that says what its number measures."""
        spec = self.bars_of("levers", [-3, -2, -0.5])
        for item in spec["slides"][0]["body"]["items"]:
            item["metric"] = "Change in operating profit by 2027"
        shapes = [(frame(shape), "".join(shape.itertext())) for shape in render(spec).slide.iter(SLIDE + "sp")]
        bars = [f for f, _ in shapes if round(f[3] - f[1], 3) == 0.28]
        texts = [f for f, text in shapes if "operating profit" in text]
        self.assertEqual([bar[3] < text[1] for bar, text in zip(bars, texts)], [True] * 3)

    def bars_of(self, kind: str, values: list[float | None]) -> dict[str, Any]:
        """A spec whose only values are the bars of a table, of a list of levers, or of the rows of a sidebar."""
        points = [point(f"p{i}", value) for i, value in enumerate(values) if value is not None]
        rows = [(f"Area {i}", ref(None if value is None else f"p{i}")) for i, value in enumerate(values)]
        if kind == "bartable":
            cells = [{"label": label, "cells": [{"point": value}]} for label, value in rows]
            return deck({"kind": kind, "columns": [{"header": "Change"}], "rows": cells}, points)
        if kind == "levers":
            items = [{"code": label[-1], "text": label, "point": value} for label, value in rows]
            return deck({"kind": kind, "items": items, "headers": ["Area", "Change"]}, points)
        sidebar = {"header": "Change", "rows": [{"label": label, "point": value} for label, value in rows]}
        return deck({}, points, layout={"variant": "takeaway_sidebar", "sidebar": sidebar})


SIDES = (("off", "x"), ("off", "y"), ("ext", "cx"), ("ext", "cy"))


def frame(shape: ET.Element) -> tuple[float, float, float, float]:
    """The left, top, right, and bottom edges of a shape or a line in inches."""
    place = f"./{SLIDE}spPr/{DRAWING}xfrm/{DRAWING}"
    x, y, w, h = (number(shape, place + k, n) / 914400 for k, n in SIDES)
    return x, y, x + w, y + h


def overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """Whether two frames have a part in common. Frames that only touch have none."""
    least = 0.001
    return a[0] + least < b[2] and b[0] + least < a[2] and a[1] + least < b[3] and b[1] + least < a[3]


def column(sheet: Any, letter: str, first: int) -> list[Any]:
    """The values of a column of a sheet, from the row ``first`` to the first empty cell."""
    values = [cell.value for cell in sheet[letter]][first - 1 :]
    return values[: values.index(None)] if None in values else values


class TitleBreakTests(unittest.TestCase):
    """PowerPoint can break a line after each hyphen. A title keeps a number and the word beside its hyphen in one line."""

    def test_break_at_a_number(self) -> None:
        """The first line has room for the first half of the word, so the box is made too narrow for it."""
        numbers = [("6-", "year"), ("2026\u2013", "32"), ("mid-", "2027"), ("6%-", "8%"), ("$5M-", "$7M")]
        for head, tail in (*numbers, ("co-", "op"), ("", "yearly")):
            with self.subTest(head + tail):
                start = "Our site pays back"
                while self.width(f"{start} {head}{tail}") <= tokens.GRID["title_w"]:
                    start += " it"
                box = self.box(f"{start} {head}{tail} limit")
                if (head, tail) in numbers:
                    self.assertGreater(box, self.width(start) + 0.05)
                    self.assertLess(box, self.width(f"{start} {head}") - 0.05)
                else:
                    self.assertAlmostEqual(box, tokens.GRID["title_w"], 4)

    def test_title_that_needs_the_full_width(self) -> None:
        """A word can stay in the first line, or the second line can be as long as the box."""
        start, rest = "Our site pays back", "6-year limit"
        while self.width(f"{start} 6-year") <= tokens.GRID["title_w"]:
            start += " it"
        while self.width(f"{rest} it") <= tokens.GRID["title_w"]:
            rest += " it"
        for title in ("The 6-year limit holds", f"{start} {rest}"):
            with self.subTest(title):
                self.assertAlmostEqual(self.box(title), tokens.GRID["title_w"], 4)

    def width(self, text: str) -> float:
        """The width of the text in the title font, in inches."""
        return float(pptx_render.measure.width_pt(text, pptx_render.FONTS["title"], tokens.SIZES["title"], True) / 72)

    def box(self, title: str) -> float:
        """The width of the box of the title."""
        spec = chart_deck("column", [[5, 6]])
        spec["slides"][0]["lead_message"]["text"] = title
        shapes = render(spec).slide.iter(SLIDE + "sp")
        place = next(frame(shape) for shape in shapes if "".join(shape.itertext()) == title)
        return place[2] - place[0]


class SourceLineTests(unittest.TestCase):
    """The source line of a slide has the source of each number on the slide."""

    def test_number_outside_the_body(self) -> None:
        spec = chart_deck("column", [[5, 6]])
        page = spec["slides"][0]
        page["layout"] = {"variant": "takeaway_sidebar", "sidebar": {"kind": "bullets", "bullets": ["**Rent:** $96K"]}}
        page["basis"] = {"terms": [{"point": ref(name), "caption": "sales"} for name in ("p00", "p01", "rate")]}
        spec["slides"].append({"id": "es", "role": "exec_summary", "status": "filled"})
        spec["sources"] += [{"id": i, "kind": "user_provided", "name": i} for i in ("contract", "rates", "survey")]
        spec["data_points"] += [
            point("rent", 96, "$K", source_id="contract"),
            point("rate", 2, source_id="rates", slide_id="es"),
            point("firms", 12, "firms", source_id="survey", slide_id="es"),  # not on this slide
        ]
        self.assertIn("Sources: Export; rates; contract", render(spec).texts())

    def test_inputs_of_a_calculation(self) -> None:
        """A number that is calculated from other calculated numbers has the sources of all of them, also in a circle."""
        for calc in ("rent * rate", "rent * rate + total * 0"):
            with self.subTest(calc):
                spec = chart_deck("column", [[5, 6]])
                spec["slides"].append({"id": "es", "role": "exec_summary", "status": "filled"})
                spec["sources"] += [{"id": i, "kind": "user_provided", "name": i} for i in ("contract", "rates")]
                spec["data_points"] += [
                    point("rent", 96, source_id="contract", slide_id="es"),
                    point("rate", 2, source_id="rates", slide_id="es"),
                    derived("cost", 192, "$M", calc, slide_id="es"),
                    derived("total", 384, "$M", "cost * 2"),
                ]
                self.assertIn("Sources: Export; rates; contract; team analysis", render(spec).texts())

    def test_many_sources(self) -> None:
        """A long source line starts higher, so that it ends on the slide, and all other parts end above it."""
        tops = []
        for count in (1, 5, 9, 14):
            with self.subTest(count):
                spec = chart_deck("column", [[5, 6]], limit=4)
                texts = {"so_what": "Area 2 is ahead", "footnotes": ["The year ends in June"]}
                bullets = {
                    "variant": "takeaway_sidebar",
                    "sidebar": {"kind": "bullets", "bullets": ["**Area 2** leads"]},
                }
                spec["slides"][0].update(layout=bullets, basis_line="$6M - $5M = $1M", **texts)
                for i in range(count):
                    name = f"Report {i} on the sales of all areas in the year 2026"
                    spec["sources"].append({"id": f"r{i}", "kind": "user_provided", "name": name})
                    spec["data_points"].append(point(f"n{i}", i, source_id=f"r{i}"))
                page = render(spec).slide
                shapes = [(frame(shape), "".join(shape.itertext())) for shape in page.iter(SLIDE + "sp")]
                source, line = next(shape for shape in shapes if shape[1].startswith("Source"))
                rows = pptx_render.measure.lines(
                    line, source[2] - source[0], pptx_render.FONTS["body"], tokens.SIZES["source"]
                )
                self.assertGreater(source[3] - source[1] + 0.001, rows * tokens.GRID["line_h"])
                self.assertLess(source[3], tokens.GRID["slide_h"])
                tops.append(round(source[1], 3))
                for shape in page.iter(SLIDE + "graphicFrame"):
                    x, y, w, h = (number(shape, f".//{DRAWING}{k}", n) / 914400 for k, n in SIDES)
                    shapes.append(((x, y, x + w, y + h), "the chart"))
                below = [text for place, text in shapes if place[3] > source[1] + 0.001 and text not in ("1", "2")]
                self.assertEqual([text[:9] for text in below], ["Sources: "])
        self.assertEqual(tops[0], tops[1])  # two lines have their own room
        self.assertEqual(sorted(set(tops[1:]), reverse=True), tops[1:])


class TimelineTests(unittest.TestCase):
    """The label of a milestone stays free of the line, of the other marks, and of the other labels."""

    def test_label_of_a_milestone(self) -> None:
        cases = {
            "far apart": [(1, "Board decides"), (7, "First site opens")],
            "in a row": [(1, "Board decides on the budget"), (2, "Offer signed by both sides"), (3, "Permits")],
            "at the right end": [
                (9, "Permits"),
                (10, "Permits are ready"),
                (12, "All ten sites are open for customers"),
            ],
            "the same month": [(3, "Board decides on the budget"), (4, "Offer ends"), (4, "Permits are ready")],
            "the same last month": [(12, "Permits are ready"), (12, "Offer ends")],
            "wide letters": [(1, "WWWWWWWWWWWWWWWWWWWWWWWW"), (5, "MMMMMMMM")],
            "labels that face each other": [(10, "Permits are ready"), (11, "Board decides now")],
            "every month": [(i, f"Site {i} is open now") for i in range(1, 13)],
            "over two marks": [(8, "All ten sites are open for customers"), (10, "Go"), (11, "Permits are ready")],
            "every one of 18 months": [(i, f"Site {i} opens") for i in range(1, 19)],
            "on both sides of one mark": [(11, "Go"), (11, "All permits are ready")],
            "over each other's mark, with a sidebar": [
                (1, "Board approves the construction budget"),
                (6, "City issues the final construction permit"),
            ],
        }
        sidebar = {"variant": "takeaway_sidebar", "sidebar": {"kind": "bullets", "bullets": ["**First** the budget"]}}
        for name, marks in cases.items():
            with self.subTest(name):
                months = [f"M{i}" for i in range(1, max(12, marks[-1][0]) + 1)]
                bar = {"start": "M1", "end": "M12", "label": "Work"}
                points = [{"at": f"M{i}", "label": label} for i, label in marks]
                names = [label for _, label in marks]
                body = {"kind": "timeline", "periods": months, "rows": [{"label": "Sites", "bars": [bar]}] * 2}
                slide = {"layout": sidebar} if "sidebar" in name else {}
                page = render(deck({**body, "milestones": points}, [point("a", 5)], **slide)).slide
                shapes = [(frame(shape), "".join(shape.itertext())) for shape in page.iter(SLIDE + "sp")]
                self.assertGreater(min(f[3] - f[1] for f, text in shapes if text == "Sites"), 1)  # height for the work
                labels = [place for place, text in shapes if text in names]
                self.assertEqual(len(labels), len(marks))
                if name == "on both sides of one mark":
                    self.assertEqual(labels[0][1], labels[1][1])  # they share a row
                for place, text in shapes:
                    if text in names:
                        self.assertGreaterEqual(place[2] - place[0], self.width(text))
                signs = [frame(s) for s in page.iter(SLIDE + "sp") if 'prst="diamond"' in ET.tostring(s, "unicode")]
                self.assertEqual(len(signs), len(marks))
                lines = [frame(line) for line in page.iter(SLIDE + "cxnSp")]
                for i, label in enumerate(labels):
                    found = [other for other in signs + lines + labels[:i] if overlap(label, other)]
                    self.assertEqual(found, [], f"label {i} at {label}")
                height = (signs[0][1] + signs[0][3]) / 2
                pieces = [line for line in lines if abs(line[1] - height) < 0.01 and line[1] == line[3]]
                self.assertGreater(sum(line[2] - line[0] for line in pieces), 3)  # the line is still there

    def width(self, label: str) -> float:
        """The width of the label of a milestone in inches."""
        return float(pptx_render.measure.width_pt(label, pptx_render.FONTS["body"], tokens.SIZES["small"], True) / 72)


class RowHeightTests(unittest.TestCase):
    """A text that needs two lines gets the room for them."""

    def test_header_of_the_first_column(self) -> None:
        for head in ("Store", "Colorado store with 600 kW of spare power or more"):
            with self.subTest(head):
                body = {
                    "kind": "bartable",
                    "label_header": head,
                    "columns": [{"header": "Visits"}, {"header": "Rival", "kind": "text"}],
                    "rows": [{"label": name, "cells": [{"point": ref("a")}, {"text": "No"}]} for name in ("A", "B")],
                }
                page = render(deck(body, [point("a", 5)])).slide
                shapes = [(frame(shape), "".join(shape.itertext())) for shape in page.iter(SLIDE + "sp")]
                place = next(place for place, text in shapes if text == head)
                self.assertGreaterEqual(place[3] - place[1], self.height(head, place, "label"))
                self.assertEqual([text for f, text in shapes if text in ("Visits", "Rival") and f[3] != place[3]], [])

    def test_contents_of_the_appendix(self) -> None:
        long = (
            "Owning earns more cash than the offer at higher use, but the gap repays the cost only above about 271 kWh"
        )
        for titles in ([long] * 5, ["Sales rise"] * 5, [long] + ["Sales rise"] * 29):
            with self.subTest(len(titles), first=titles[0]):
                spec = chart_deck("column", [[5, 6]])
                page = spec["slides"].pop()
                spec["slides"].append({"id": "app", "role": "appendix_divider", "status": "filled"})
                for i, title in enumerate(titles):
                    message = {**page["lead_message"], "text": title}
                    spec["slides"].append({**page, "id": f"b{i}", "role": "backup", "lead_message": message})
                found = render(spec).slide.iter(SLIDE + "sp")
                rows = [frame(shape) for shape in found if "".join(shape.itertext()) in titles]
                self.assertEqual(len(rows), len(titles))
                self.assertLessEqual(rows[-1][3], tokens.GRID["content_bottom"] + 0.001)
                if len(titles) == 5:
                    self.assertGreater(rows[0][3] - rows[0][1], self.height(titles[0], rows[0], "body") + 0.15)

    def height(self, text: str, place: tuple[float, float, float, float], size: str) -> float:
        """The height of the text in a box of this width, in inches."""
        points, bold = tokens.SIZES[size], size == "label"
        lines = pptx_render.measure.lines(text, place[2] - place[0], pptx_render.FONTS["body"], points, bold)
        return float(lines * points * 1.2 / 72)


class RowBadgeTests(unittest.TestCase):
    """A row id stands before the label of a table row. A word stands above it, so it does not read as a part of it."""

    def test_badge(self) -> None:
        for badge, first in (
            ("1", ["1  Offer A"]),
            ("B", ["B  Offer A"]),
            ("R2.1", ["R2.1  Offer A"]),
            ("WS-1", ["WS-1  Offer A"]),
            ("2a", ["2a  Offer A"]),
            ("50%", ["50%", "Offer A"]),
            ("$5M", ["$5M", "Offer A"]),
            ("Recommended", ["Recommended", "Offer A"]),
            ("New", ["New", "Offer A"]),
            (None, ["Offer A"]),
        ):
            with self.subTest(badge):
                parts = self.paragraphs(
                    self.first_cells({"label": "Offer A", **({"badge": badge} if badge else {})})[0]
                )
                self.assertEqual([text for text, _, _ in parts], first)
                self.assertEqual(len({(size, color) for _, size, color in parts}), len(first))

    def test_height_of_a_row(self) -> None:
        """The row has room for the badge, all lines of the label, and the basis."""
        row = {"badge": "Recommended", "label": "Offer without the ban on other chargers", "basis": "$70K / 50 = 1,400"}
        rows = self.first_cells(*[row] * 7)
        for found in rows:
            size = self.paragraphs(found)[1][1]
            lines = [pptx_render.measure.lines(row["label"], 2.0, pptx_render.FONTS["body"], size, True), 1, 1]
            needed = sum(n * points for n, points in zip(lines, (size, size - 3, size - 3))) * 1.2 / 72 + 0.1
            self.assertGreaterEqual(float(found.get("h", "nan")) / 914400, needed)

    def first_cells(self, *rows: dict[str, Any]) -> list[ET.Element]:
        """The table rows below the header row."""
        cells = {"cells": [{"text": "10 sites"}, {"text": "None"}]}
        body = {"kind": "table", "table_type": "comparison", "columns": ["Sites", "Cost"]}
        page = render(deck({**body, "rows": [{**row, **cells} for row in rows]}, [point("a", 5)])).slide
        return list(page.iter(DRAWING + "tr"))[1:]

    def paragraphs(self, row: ET.Element) -> list[tuple[str, float, str]]:
        """The text, the size, and the color of each paragraph of the first cell."""
        cell = next(row.iter(DRAWING + "tc"))
        found = []
        for part in cell.iter(DRAWING + "p"):
            color = next(part.iter(DRAWING + "srgbClr")).get("val", "")
            text = "".join(t.text or "" for t in part.iter(DRAWING + "t"))
            found.append((text, number(part, f".//{DRAWING}rPr", "sz") / 100, color))
        return found


class CalculationLabelTests(unittest.TestCase):
    """The label of a calculation on a slide says "estimated" only when the slide has an estimate."""

    def test_label(self) -> None:
        line = "$30M / $6M = 5 times the sales"
        terms = [{"point": ref(name), "caption": "sales"} for name in ("p00", "ratio", "p00")]
        plain, estimated = "How we calculated it", "How we estimated it"
        for estimate, line_label, strip_label in (
            ("other", plain, plain),  # on another slide
            ("p02", estimated, plain),  # in the chart, not in the strip
            ("ratio", estimated, estimated),
            ("p01", estimated, estimated),  # the ratio is built on it
        ):
            strip = ({"basis": {"terms": terms}}, strip_label)
            for fields, text in (({"basis_line": line}, f"{line_label}: {line}"), strip):
                with self.subTest(estimate=estimate, field=min(fields)):
                    spec = chart_deck("column", [[30, 6, 4]])
                    spec["slides"][0].update(fields)
                    spec["slides"].append({"id": "es", "role": "exec_summary", "status": "filled"})
                    spec["data_points"] += [
                        derived("ratio", 5, "x", "p00 / p01"),
                        point("other", 5, "x", slide_id="es"),
                    ]
                    next(data for data in spec["data_points"] if data["id"] == estimate)["estimate"] = True
                    self.assertIn(text, render(spec).texts())


class FootnoteTests(unittest.TestCase):
    """The footnotes have numbers only when a text of the slide has the mark of the first one."""

    def test_number_of_a_footnote(self) -> None:
        notes = ["Without one-time sales", "2026 is a forecast"]
        cases: list[tuple[dict[str, Any], list[str]]] = [
            ({}, ["Note: Without one-time sales", "Note: 2026 is a forecast"]),
            ({"so_what": "Area 2 has the most sales\u00b9"}, ["1  Without one-time sales", "2  2026 is a forecast"]),
            ({"speaker_notes": "See the plan\u00b9"}, ["Note: Without one-time sales", "Note: 2026 is a forecast"]),
            (
                {"unit_line": "**Sales**, $M per km\u00b2 of the area"},
                ["Note: Without one-time sales", "Note: 2026 is a forecast"],
            ),
        ]
        for texts, lines in cases:
            with self.subTest(texts):
                spec = chart_deck("column", [[5, 6]])
                spec["slides"][0].update(footnotes=notes, **texts)
                self.assertEqual(self.notes(spec), lines)

    def test_lead_word_of_a_footnote(self) -> None:
        """A note that starts with its own lead word, such as "Source:", gets no second one."""
        own = ["Source: Export, page 4", "Source for 41%: the survey", "Note: 2026 is a forecast", "Estimate: 5 x 2"]
        other = ["2026: a forecast", "In June, July: a forecast", "At 5:30 in the morning"]
        spec = chart_deck("column", [[5, 6]])
        spec["slides"][0]["footnotes"] = ["Without one-time sales", *own, *other]
        lines = ["Note: Without one-time sales", *own, *(f"Note: {note}" for note in other)]
        self.assertEqual(self.notes(spec), lines)
        spec["slides"][0]["so_what"] = "Area 2 has the most sales\u00b9"
        self.assertEqual(self.notes(spec)[:2], ["1  Without one-time sales", "2  Source: Export, page 4"])

    def test_note_on_low_confidence(self) -> None:
        """No text has a mark for this note, so it has no number. The script adds it after the footnotes."""
        spec = chart_deck("column", [[5, 6]])
        spec["sources"].append({"id": "news", "kind": "web", "tier": "T3", "name": "News"})
        spec["data_points"][0]["source_id"] = "news"
        spec["slides"][0].update(footnotes=["Without one-time sales"], so_what="Area 2 has the most sales\u00b9")
        low = "Lower confidence (secondary source, not re-checked, or sources differ): Sales p00"
        self.assertEqual(self.notes(spec), ["1  Without one-time sales", low])

    def notes(self, spec: dict[str, Any]) -> list[str]:
        """The paragraphs of the text box above the source line."""
        for shape in render(spec).slide.iter(SLIDE + "sp"):
            lines = ["".join(part.itertext()) for part in shape.iter(DRAWING + "p")]
            if lines[0].endswith("Without one-time sales"):
                return lines
        return []


class ConfidenceNoteTests(unittest.TestCase):
    """A note at the foot of a slide has each number of low confidence that the slide shows."""

    def test_number_in_a_text(self) -> None:
        bullets = [
            "**Rent:** $96,500, 125% more than in 2024, for 60,000 visits",
            "**Lease:** up to 6 years, a 0% fee, .6x the deposit, 4 shops in 2.0 miles",
        ]
        spec = self.weak_deck(
            point("d1-57", 287),
            point("rent", -96.48, "$K"),
            point("change", 1.2507, "%"),
            point("visits", 60_441, "visits"),
            point("lease", 2.5, "years", value_high=6),
            point("fee", 0.004, "%"),
            point("deposit", 0.6, "x"),
            point("survey", 212, "customers"),
            point("staff", 57, "people"),  # in no text of the slide
            point("walk", 1.6, "miles"),  # in no text: 2.0 is not 1.6 rounded
            point("firms", 212, "firms", slide_id="2"),
            layout={"variant": "takeaway_sidebar", "sidebar": {"kind": "bullets", "bullets": bullets}},
            footnotes=["A survey of 212 customers"],
        )
        spec["data_points"].append(point("shops", 4, "shops"))  # from a good source
        shapes = [(frame(shape), "".join(shape.itertext())) for shape in render(spec).slide.iter(SLIDE + "sp")]
        place, notes = next(shape for shape in shapes if "Lower confidence" in shape[1])
        names = ["d1-57", "rent", "change", "visits", "lease", "fee", "deposit", "survey"]
        self.assertEqual(notes.partition("differ): ")[2], "; ".join(f"Sales {name}" for name in names))
        self.assertEqual([text for f, text in shapes if f[1] < place[1] < f[3]], [])  # the sidebar ends above the notes

    def test_each_text_of_a_slide(self) -> None:
        for field in ("unit_line", "basis_line", "so_what"):
            with self.subTest(field):
                page = render(self.weak_deck(point("a", 5), point("b", 96, "$K"), **{field: "Sales of $0.1M"}))
                self.assertIn("differ): Sales a; Sales b", "".join(page.texts()))

    def weak_deck(self, *points: dict[str, Any], **slide: Any) -> dict[str, Any]:
        """A spec with one slide, which shows the first data point as a large number. All points have a weak source."""
        body = {"kind": "kpi", "items": [{"point": ref(points[0]["id"]), "caption": "sales"}]}
        spec = deck(body, [{**data, "source_id": "news"} for data in points], **slide)
        spec["sources"].append({"id": "news", "kind": "web", "tier": "T3", "name": "News"})
        return spec


class GradeTests(unittest.TestCase):
    """The grade of a calculated number is the grade of its weakest input."""

    def test_input_of_many_calculations(self) -> None:
        """Each data point is read a few times, not once for each way that leads to it: here, 46,368 ways."""
        reads = []

        class Points(dict[str, Any]):
            def get(self, name: str, default: Any = None) -> Any:
                reads.append(name)
                return super().get(name, default)

        points = [point("p0", 1), point("p1", 1, source_id="news")]
        points += [derived(f"p{i}", 1, "$M", f"p{i - 1} + p{i - 2}") for i in range(2, 25)]
        spec = pptx_render.Spec(deck({"kind": "kpi", "items": [{"point": ref("p24"), "caption": "sales"}]}, points))
        spec.src["news"] = {"id": "news", "kind": "web", "tier": "T3"}
        spec.dp = Points(spec.dp)
        letter, reason = grade(spec, "p24")
        self.assertEqual((letter, reason[-9:]), ("C", "T3 source"))
        self.assertLess(len(reads), 60)

    def test_estimate_and_assumption(self) -> None:
        reason: dict[str, Any] = {"estimate": True, "assumptions": ["As much as Area 1"]}
        points = [
            point("guess", 1, source_id="s2", **reason),
            derived("plan", 2, "$M", "guess * 2", **reason),
            derived("total", 3, "$M", "guess + plan"),
        ]
        spec = pptx_render.Spec(deck({"kind": "kpi", "items": []}, points))
        grades = [("E", "assumption"), ("E", "estimate"), ("E", "built on an estimate")]
        self.assertEqual([grade(spec, name) for name in ("guess", "plan", "total")], grades)

    def test_calculations_from_each_other(self) -> None:
        """check.py refuses them, but the renderer can run without this check."""
        points = [
            derived("a", 2, "$M", "b + guess"),
            derived("b", 1, "$M", "a * 0.5"),
            point("guess", 1, estimate=True),
        ]
        spec = pptx_render.Spec(deck({"kind": "kpi", "items": []}, points))
        self.assertEqual([grade(spec, name)[0] for name in ("a", "b")], ["E", "E"])

    def test_second_source_with_another_value(self) -> None:
        """A note explains the other value. It does not make the source a confirmation."""
        cases: list[tuple[list[tuple[float, str]], str, str]] = [
            ([(1234600, "")], "A", "re-checked, corroborated"),
            ([(1900000, "")], "C", "second source w2 says 1900000"),
            ([(1900000, "It has more areas")], "B", "key number; the second source has another value"),
            ([(1900000, "It has more areas"), (1234600, "")], "A", "re-checked, corroborated"),
            ([], "B", "key number with one source"),
        ]
        for others, letter, reason in cases:
            with self.subTest(others):
                second = [{"source_id": "w2", "value": value, "note": note} for value, note in others]
                number = point(
                    "a", 1234567, "users", source_id="w1", verified={"result": "match"}, corroboration=second
                )
                spec = pptx_render.Spec(deck({"kind": "kpi", "items": []}, [number]))
                spec.src["w1"] = {"id": "w1", "kind": "web", "tier": "T1"}
                self.assertEqual(grade(spec, "a", {"a"}), (letter, reason))
                # a number that is in no title needs no second source
                self.assertEqual(grade(spec, "a"), ("A", "re-checked") if letter == "B" else (letter, reason))
        self.assertEqual(
            xlsx_render._checks(spec, {**number, "corroboration": [{"source_id": "w2", "value": 1234568}]}, "")[-9:],
            "= 1234568",
        )


class WorkbookTests(unittest.TestCase):
    """The workbook gives the source of each data point, and counts the values that are not known."""

    def test_each_data_point_has_a_row(self) -> None:
        spec = chart_deck("column", [[5, 6]])
        terms = [{"point": ref(name), "caption": "sales"} for name in ("p00", "p01", "total")]
        spec["slides"][0]["basis"] = {"terms": terms}
        spec["slides"].append({"id": "es", "role": "exec_summary", "status": "filled"})
        spec["data_points"] += [point("sample", 1200, "firms"), point("total", 11, slide_id="es")]
        book = render(spec).book
        self.assertEqual(
            column(book["p1 (slide 1)"], "A", 5), ["Sales p00", "Sales p01", "Sales total", "Sales sample"]
        )
        self.assertEqual(column(book["p2 (slide es)"], "A", 5), ["Sales total"])
        self.assertEqual(column(book["Index"], "B", 2), ["Sales rise in every area", "Exec summary"])
        self.assertEqual(column(book["Index"], "D", 2), [4, 1])

    def test_only_calculations_are_formulas(self) -> None:
        spec = chart_deck("column", [[5, 6]])
        spec["slides"][0]["lead_message"]["text"] = "=Sales rise"
        spec["sources"][0]["name"] = "=Export"
        texts = {"label": "=11 total", "excerpt": "=A1", "formula": "=both areas"}
        spec["data_points"].append(derived("total", 11, "$M", "p00 + p01", **texts))
        book = render(spec).book
        cells = [(sheet.title, cell) for sheet in book for row in sheet.iter_rows() for cell in row]
        formulas = [(title, cell.coordinate, cell.value) for title, cell in cells if cell.data_type == "f"]
        self.assertEqual(formulas, [("Calculations", "C7", "=C5+C6")])
        self.assertEqual(
            [book["p1 (slide 1)"][cell].value for cell in ("A1", "A7", "J7")], ["=Sales rise", "=11 total", "=A1"]
        )

    def test_assumed_value(self) -> None:
        """The reader can change an assumed value, and sees why the team chose it, also when no formula reads it."""
        spec = chart_deck("column", [[5, 6]])
        why = ["As much as Area 1", "No growth"]
        reason: dict[str, Any] = {"source_id": "s2", "estimate": True, "assumptions": why}
        spec["data_points"] += [point("days", 30, "days", **reason), point("guess", 3, **reason)]
        spec["data_points"].append(derived("total", 8, "$M", "p00 + guess"))
        book = render(spec).book
        rows = [[cell.value for cell in row] for row in book["Calculations"]["A5:H8"]]
        listed = "\u2022 As much as Area 1\n\u2022 No growth"
        self.assertEqual(
            [[row[0], row[2], row[5], row[7]] for row in rows],
            [["days", 30, "assumption", listed], ["guess", 3, "assumption", listed], ["p00", 5, "input", None]]
            + [["total", "=C7+C6", "calculated", None]],
        )
        blue = [book["Calculations"][f"C{i}"].font.color.rgb == "001F4FD1" for i in range(5, 8)]
        self.assertEqual(blue, [True] * 3)
        built = [" ".join(book["p1 (slide 1)"][f"N{i}"].value.split()) for i in (5, 7, 8, 9)]
        assumed, place = "Assumed: As much as Area 1; No growth ", "\u2192 Calculations!C"
        total = "p00 + guess (from guess, p00) \u2192 live formula: Calculations!C8"
        self.assertEqual(built, [place + "7", assumed + place + "5", assumed + place + "6", total])

    def test_names_in_the_data_of_a_chart(self) -> None:
        """A name that starts with "=" is a text there too. As a formula, it changes when someone edits the data."""
        for kind in ("column", "waterfall"):
            with self.subTest(kind):
                spec = chart_deck("column", [[5, 6]])
                spec["slides"][0]["body"] = {
                    **chart(kind, {"=Plan": ["p00", "p01"]}),
                    "categories": ["=1+1", "= Profit"],
                }
                cells = render(spec).chart_cells()
                self.assertEqual([cell.coordinate for cell in cells if cell.data_type == "f"], [])
                names = {"=1+1", "= Profit", *(["=Plan"] if kind == "column" else [])}  # a waterfall has its own series
                self.assertLessEqual(names, {cell.value for cell in cells})

    def test_both_ends_of_a_range(self) -> None:
        spec = chart_deck("column", [[5, 6]])
        spec["data_points"][0].update(value_high=5.5, range={"low": 4, "high": 7, "basis": "Two forecasts"})
        spec["data_points"] += [point("span", 2, value_high=3.5), derived("total", 13, "$M", "p00 + p01 + span")]
        spec["data_points"].append(point("share", 0.0512, "%", value_high=0.07))
        book = render(spec).book
        self.assertEqual(column(book["p1 (slide 1)"], "B", 5), ["5\u20135.5", 6, "2\u20133.5", 13, "5.12\u20137%"])
        rows = [[cell.value for cell in row] for row in book["Calculations"]["J5:L8"]]
        self.assertEqual(rows, [[4, 7, "Two forecasts"], [None] * 3, [2, 3.5, None], [None] * 3])

    def test_formula_of_a_calculation(self) -> None:
        cells = {"cost": "C5", "C5": "C6", "cost-2": "C7"}
        cases = [("cost ** 2 - C5", "=C5^2-C6"), ("(cost-2 \u2212 cost) \u00f7 C5 ^ 2", "=(C7-C5)/C6^2")]
        for calc, formula in cases:
            with self.subTest(calc):
                self.assertEqual(xlsx_render.excel_formula(calc, cells), formula)

    def test_unknown_values_are_counted_once(self) -> None:
        need = {"id": "r1", "description": "Sales of each area", "status": "needed"}
        cases: list[tuple[Rows, dict[str, Any], int]] = [
            ([[5, None]], {"data_requirements": [need]}, 1),
            ([[None, None]], {"data_requirements": [need]}, 2),
            ([[5, None]], {"data_requirements": [need, {**need, "id": "r2"}]}, 2),
            ([[5, None]], {"basis": {"terms": [{"point": ref(None), "caption": "sales"}]}}, 2),
            ([[5, 6]], {}, 0),
        ]
        for rows, fields, count in cases:
            with self.subTest(f"{rows} {fields}"):
                spec = chart_deck("column", rows)
                spec["slides"][0].update(fields)
                self.assertEqual(render(spec).book["Index"]["E2"].value, count)


if __name__ == "__main__":
    unittest.main()
