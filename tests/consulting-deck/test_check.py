# /// script
# requires-python = ">=3.9"
# dependencies = ["jsonschema>=4.0"]
# ///
"""Tests for skills/writing/consulting-deck/scripts/check.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/consulting-deck/test_check.py

uv reads the inline metadata above and installs the package that the script needs.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sample_deck import SCRIPTS, Rows, chart, chart_deck, check, deck, derived, point, ref


class CheckTest(unittest.TestCase):
    def assert_reports(self, spec: dict[str, Any], *texts: str, rule: str = "") -> None:
        """check.py must report one line for each text, and no other line that has the rule."""
        found = [line for line in check(spec) if rule in line]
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


class SchemaTests(unittest.TestCase):
    def test_spec_that_does_not_fit(self) -> None:
        """The other checks read the fields of a valid spec, so only the failures of the schema are reported."""
        unknown, untitled, steps, backup = (chart_deck("column", [[5, 6]]) for _ in range(4))
        unknown["data_points"][1]["value"] = None
        untitled["slides"][0]["lead_message"]["numbers"] = [{"data_ref": "p00"}]
        steps["storyline"]["next_steps"] = ["Raise the prices"]
        backup["slides"][0]["role"] = "backup"
        for spec, text in (
            (unknown, "data_points/1/value: None is not of type 'number'"),
            (untitled, "slides/0/lead_message/numbers/0: 'text' is a required property"),
            (steps, "storyline/next_steps/0: 'Raise the prices' is not of type 'object'"),
            (backup, "slides/0: 'backup_of' is a required property or 'tree_node' is a required property"),
        ):
            with self.subTest(text):
                self.assertEqual(check(spec, valid=False), ["[FAIL] schema " + text])

    def test_mistake_in_a_body(self) -> None:
        """A body has one of several forms. The failures are those of the form that has its `kind`."""
        good = chart("column", {"Sales": ["a", "b"]})
        kinds = "['chart', 'kpi', 'table', 'text']"
        no_kind = {name: value for name, value in good.items() if name != "kind"}
        limit = {"label": "Limit", "point": {"value": 5}}
        cases: list[tuple[str, Any, list[str]]] = [
            ("body", {**good, "title": "A"}, [": Additional properties are not allowed ('title' was unexpected)"]),
            (
                "body",
                {**good, "sort": "up", "x_label": 5},
                ["/sort: 'up' is not one of ['desc', 'asc', 'none']", "/x_label: 5 is not of type 'string'"],
            ),
            (
                "body",
                {**good, "benchmark": limit},
                [
                    "/benchmark/point: Additional properties are not allowed ('value' was unexpected)",
                    "/benchmark/point: {'value': 5} is not valid under any of the given schemas",
                ],
            ),
            ("panel", {**good, "sort": "up"}, ["/sort: 'up' is not one of ['desc', 'asc', 'none']"]),
            ("panel", {**good, "kind": "donut"}, [f"/kind: 'donut' is not one of {kinds}"]),
            ("panel", no_kind, [f"/kind: None is not one of {kinds}"]),
            ("panel", "Sales rise", [": 'Sales rise' is not valid under any of the given schemas"]),
        ]
        for place, body, failures in cases:
            with self.subTest(f"{place} {body}"):
                panels = {"kind": "panels", "panels": [{"header": "A", "body": good}, {"header": "B", "body": body}]}
                at = "slides/0/body" if place == "body" else "slides/0/body/panels/1/body"
                found = check(deck(body if place == "body" else panels, []), valid=False)
                self.assertEqual(found, [f"[FAIL] schema {at}{failure}" for failure in failures])

    def test_long_value(self) -> None:
        """The reason comes after the value, so the middle of a long failure is left out."""
        (line,) = check(chart_deck("column", [[5, 6]], highlight="Area 1, " * 40), valid=False)
        self.assertRegex(line, r"^\[FAIL\] schema slides/0/body/highlight: 'Area 1, .+ is not of type 'array'$")
        self.assertLess(len(line), 220)


class ChartTests(CheckTest):
    """A chart type that cannot show a value or a benchmark is refused."""

    def test_unknown_value(self) -> None:
        refused = ["a value that is not in the data"]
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

    def test_cost_curve_and_shaded_map(self) -> None:
        """These two give no number for a block or a region, so a size that is not one known value must be refused."""
        names = ["w0", "h0", "w1", "h1", "w2", "h2", "tail", "price"]
        refused = ["a cost_curve chart has no mark for a value that is not known"]
        cases: list[tuple[str, str | None, str | None, list[str]]] = [
            ("curve", None, None, []),
            ("curve", "w1", None, refused),
            ("curve", "h1", None, refused),
            ("curve", "tail", None, refused),
            ("curve", "price", None, ["[WARN] D5 slide 1 the benchmark is not known"]),
            ("curve", None, "w1", ["only the low end of a range (w1)"]),
            ("map", None, None, []),
            ("map", "w0", None, []),
            ("map", None, "w0", ["only the low end of a range (w0)"]),
        ]
        for kind, unknown, high, texts in cases:
            with self.subTest(f"{kind} {unknown} {high}"):
                at = {name: ref(None if name == unknown else name) for name in names}
                body = self.curve(at)
                if kind == "map":
                    regions = [{"code": "USA", "point": at["w0"]}, {"code": "CAN", "point": at["w1"]}]
                    body = {"kind": "map", "geo": "world", "style": "choropleth", "regions": regions}
                points = [point(name, i + 1) for i, name in enumerate(names)]
                if high:
                    points[names.index(high)]["value_high"] = 9
                drafted = {"status": "drafted", "sticker": "ILLUSTRATIVE \u2014 DATA NEEDED"} if unknown else {}
                self.assert_reports(deck(body, points, **drafted), *texts)

    def test_width_in_a_cost_curve(self) -> None:
        """A bar and the last block need a width above zero."""
        names = ["w0", "h0", "w1", "h1", "w2", "h2", "tail", "price"]
        for name, label in (("w1", "Area 1"), ("tail", "Others")):
            for width, refused in ((-4, 1), (0, 1), (0.1, 0)):
                for role in ({}, {"role": "backup", "backup_of": "1"}):
                    with self.subTest(f"{name} {width} {role}"):
                        points = [point(n, width if n == name else i + 1) for i, n in enumerate(names)]
                        found = check(deck(self.curve({n: ref(n) for n in names}), points, **role))
                        text = f"[FAIL] CC-01 slide 1 bar '{label}' has width {width}"
                        self.assertEqual(sum(text in line for line in found), refused, found)

    def curve(self, at: dict[str, Any]) -> dict[str, Any]:
        """A cost curve with three bars, a last block, and a price line."""
        items = [{"label": f"Area {i}", "width": at[f"w{i}"], "height": at[f"h{i}"]} for i in range(3)]
        tail, price = {"label": "Others", "width": at["tail"]}, {"label": "Price", "point": at["price"]}
        axes = {"x_label": "Sales", "y_label": "Cost"}
        return {"kind": "cost_curve", **axes, "items": items, "tail": tail, "price_line": price}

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

    def test_size_of_a_bubble(self) -> None:
        """PowerPoint leaves out a bubble whose size is not above zero, and the name of its point."""
        refused = ["[FAIL] schema+ slide 1 the size of a bubble must be above zero"]
        for size, texts in ((-3, refused), (0, refused), (0.1, []), (None, [])):
            with self.subTest(size):
                rows: Rows = [[-1, 2, 3], [4, -6, 9], [5, size, 2]]
                self.assert_reports(chart_deck("scatter", rows, x_label="Sales", y_label="Cost"), *texts)

    def test_unknown_value_on_a_bubble_map(self) -> None:
        """The map has no circle for such a value. It has no unit, so it is not a second unit."""
        unknown = (
            "[FAIL] MP-04 slide 1 a bubble map has no mark for a value that is not known; use a choropleth or bars"
        )
        mixed = "[FAIL] MP-04 slide 1 bubble values in different units"
        scale = "[FAIL] D5 slide 1 one scale shows values in different units"
        for units, texts in (
            (["$M", "$M"], []),
            (["$M", None], [unknown]),
            ([None, None], [unknown]),
            (["$M", "%"], [mixed, scale]),
            (["$M", "%", None], [unknown, mixed, scale]),
        ):
            with self.subTest(units):
                codes = dict(zip(("USA", "CAN", "MEX"), units))
                regions = [{"code": code, "point": ref(code if unit else None)} for code, unit in codes.items()]
                body = {"kind": "map", "geo": "world", "style": "bubble", "regions": regions}
                points = [point(code, 5, unit) for code, unit in codes.items() if unit]
                drafted = {"status": "drafted", "sticker": "ILLUSTRATIVE \u2014 DATA NEEDED"} if None in units else {}
                self.assert_reports(deck(body, points, **drafted), *texts)

    def test_values_of_a_mosaic(self) -> None:
        """Each width and each share is known, and not less than zero. Only a ghost slide has unknown values."""
        unknown = "[FAIL] MK-01 slide 1 a mosaic chart has no mark for a value that is not known"
        below = "[FAIL] MK-01 slide 1 a mosaic chart cannot show a value below zero"
        needed = [{"id": "r1", "description": "Sales in each area", "status": "needed"}]
        ghost, backup = {"status": "ghost", "data_requirements": needed}, {"role": "backup", "backup_of": "1"}
        cases: list[tuple[list[float | None], dict[str, Any], list[str]]] = [
            ([5, 3, 0.6, 0.4], {}, []),
            ([5, 0, 1, 0], {}, []),
            ([5, -3, 0.6, 0.4], {}, [below]),
            ([5, 3, 1.4, -0.4], backup, [below]),
            ([5, None, 0.6, 0.4], {}, [unknown]),
            ([5, 3, 0.6, None], backup, [unknown]),
            ([5, -3, 0.6, None], {}, [unknown, below]),
            ([None, None, None, None], {}, [unknown]),
            ([None, None, None, None], ghost, []),
        ]
        for values, slide, texts in cases:
            with self.subTest(f"{values} {slide}"):
                known = [(n, v, unit) for n, v, unit in zip("abcd", values, ("$M", "$M", "%", "%")) if v is not None]
                a, b, c, d = (ref(None if value is None else name) for name, value in zip("abcd", values))
                columns = [{"label": f"Area {i}", "width": width, "cells": [c, d]} for i, width in enumerate((a, b))]
                body = {"kind": "marimekko", "rows": ["North", "South"], "columns": columns}
                self.assert_reports(deck(body, [point(*p) for p in known], **slide), *texts, rule=" MK-01 ")

    def test_total(self) -> None:
        """A chart does not draw `total`, so a number of the title must not be only there."""
        text = "[FAIL] schema+ slide 1 a chart does not draw 'total'"
        spec = chart_deck("column", [[5, 6]], total={"label": "Total", "point": ref("sum")})
        spec["data_points"].append(point("sum", 11))
        spec["slides"][0]["lead_message"].update(text="Sales of $11M", numbers=[{"text": "$11M", "data_ref": "sum"}])
        self.assert_reports(spec, text)
        self.assert_reports(chart_deck("column", [[5, 6]], total={}), text)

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

    def test_trend_line_with_an_unknown_position(self) -> None:
        """The positions decide the trend line, not the sizes. A ghost slide has only unknown values and no warning."""
        warning = "[WARN] D5 slide 1 the position of a point is not known, so the chart has no trend line"
        needed = [{"id": "r1", "description": "Sales in each area", "status": "needed"}]
        ghost = {"status": "ghost", "data_requirements": needed}
        cases: list[tuple[Rows, bool, dict[str, Any], list[str]]] = [
            ([[1, 2, 3], [4, 6, 9], [5, None, 2]], True, {}, []),
            ([[1, None, 3], [4, 6, 9]], True, {}, [warning]),
            ([[1, 2, 3], [4, None, 9]], True, {}, [warning]),
            ([[1, 2, 3], [4, None, 9]], False, {}, []),
            ([[None, None, None], [None, None, None]], True, ghost, []),
        ]
        for rows, trendline, slide, texts in cases:
            with self.subTest(f"{rows} {trendline} {slide}"):
                spec = chart_deck("scatter", rows, x_label="Sales", y_label="Cost", trendline=trendline)
                spec["slides"][0].update(slide)
                self.assert_reports(spec, *texts)

    def test_chart_in_a_panel_and_on_a_backup_slide(self) -> None:
        body = chart_deck("line", [[5, None, 7]])["slides"][0]["body"]
        panels = {"kind": "panels", "panels": [{"header": "Sales", "body": body}] * 2}
        for changes in ({"body": panels}, {"role": "backup", "backup_of": "1"}):
            with self.subTest(next(iter(changes))):
                spec = chart_deck("line", [[5, None, 7]])
                spec["slides"][0].update(changes)
                self.assertIn("a value that is not in the data", "\n".join(check(spec)))


class UnitTests(CheckTest):
    """The values on one axis, in one column of bars, or in one range of shades have one unit."""

    def test_bodies(self) -> None:
        """Each body has a and b on one scale, and c, which has another unit, on another scale or in a text."""
        bodies: dict[str, dict[str, Any]] = {
            "column": chart(
                "column", {"Sales": ["a", "b"]}, growth=[{"from": "Area 1", "to": "Area 2", "point": ref("c")}]
            ),
            "benchmark": chart("column", {"Sales": ["a", "a"]}, benchmark={"label": "Limit", "point": ref("b")}),
            "stack": chart("stacked_column", {"North": ["a", "a"], "South": ["a", "b"]}),
            "scatter": chart("scatter", {"Sales": ["a", "b"], "Margin": ["c", "c"]}),
            "bar-table": self.table("bartable", "ab", "b", columns=[{"header": "Sales"}, {"header": "Margin"}]),
            "heat-map": self.table("table", "abc", "c", table_type="heatmap", columns=["Sales", "Margin"]),
            "dumbbell": {
                "kind": "dumbbell",
                "names": ["2024", "2025"],
                "rows": [{"label": "North", "from": ref("a"), "to": ref("b"), "change": ref("c")}] * 3,
            },
            "map": {
                "kind": "map",
                "geo": "world",
                "style": "bubble",
                "regions": [{"code": "US", "point": ref("a")}, {"code": "CA", "point": ref("b")}],
                "callouts": [{"code": "US", "header": "Margin", "point": ref("c")}],
            },
            "cost-curve": {
                "kind": "cost_curve",
                "x_label": "Sales",
                "y_label": "Margin",
                "items": [{"label": "North", "width": ref("a"), "height": ref("c")}] * 3,
                "tail": {"label": "Others", "width": ref("b")},
            },
            "price-line": {
                "kind": "cost_curve",
                "x_label": "Margin",
                "y_label": "Sales",
                "items": [{"label": "North", "width": ref("c"), "height": ref("a")}] * 3,
                "price_line": {"label": "Price", "point": ref("b")},
            },
            "widths": self.mosaic([["a", "c", "c"], ["b", "c", "c"]]),
            "cells": self.mosaic([["c", "a", "b"], ["c", "a", "a"]]),
        }
        panels = [("Sales", bodies["column"]), ("Margin", chart("column", {"Margin": ["c", "c"]}))]
        bodies["panel"] = {"kind": "panels", "panels": [{"header": header, "body": body} for header, body in panels]}
        for unit, wrong in (("$bn", []), ("$M", list(bodies))):
            with self.subTest(unit):
                spec = deck({}, [point("a", 2.3, "$B"), point("b", 0.9, unit), point("c", 0.4, "%")])
                spec["slides"] = [{**spec["slides"][0], "id": name, "body": body} for name, body in bodies.items()]
                found = [line.split(";")[0] for line in check(spec) if "one scale" in line]
                text = "one scale shows values in different units (a in $B, b in $M)"
                self.assertEqual(found, [f"[FAIL] D5 slide {name} {text}" for name in wrong])

    def test_words(self) -> None:
        """Two words can be two texts for one unit, so this is only a warning."""
        for units in (("visits", "store visits"), ("kWh", "KWh")):
            spec = deck(chart("bar", {"Visits": ["a", "b"]}), [point("a", 2, units[0]), point("b", 3, units[1])])
            text = f"[WARN] D5 slide 1 one scale shows values in different units (a in {units[0]}, b in {units[1]})"
            self.assertIn(text, "\n".join(check(spec)))

    def test_levers_with_an_unknown_value(self) -> None:
        """Lever numbers in two units need a text that says what they measure. An unknown value has no unit."""
        for unit, texts in (("$M", []), ("%", ["[FAIL] B-10 slide 1 lever numbers in different units"])):
            with self.subTest(unit):
                names = {"A": "a", "B": None, "C": "b"}
                items = [{"code": code, "text": f"Area {code}", "point": ref(name)} for code, name in names.items()]
                body = {"kind": "levers", "items": items, "headers": ["Area", "Sales"]}
                drafted = {"status": "drafted", "sticker": "ILLUSTRATIVE \u2014 DATA NEEDED"}
                self.assert_reports(deck(body, [point("a", 5), point("b", 0.4, unit)], **drafted), *texts)

    def table(self, kind: str, names: str, benchmark: str, **fields: Any) -> dict[str, Any]:
        """A table with a row for each name. A heat map gives no shade to the benchmark row, but a bar table draws its bar."""
        rows = [
            {"label": name, "benchmark": name == benchmark, "cells": [{"point": ref(name)}, {"point": ref("c")}]}
            for name in names
        ]
        return {"kind": kind, "rows": rows, **fields}

    def mosaic(self, columns: list[list[str]]) -> dict[str, Any]:
        """A mosaic chart. Each column has the ids of its width and of its cells."""
        parts = [
            {"label": f"Area {width}", "width": ref(width), "cells": [ref(c) for c in cells]}
            for width, *cells in columns
        ]
        return {"kind": "marimekko", "rows": ["North", "South"], "columns": parts}


class TitleTests(CheckTest):
    """A number in a title is the number of its data point."""

    def test_declared_number(self) -> None:
        other = "is not in the title as a complete number"
        cases: list[tuple[str, str, float, str, list[str]]] = [
            ("Sales rise 24% a year", "24%", 0.2449, "%", []),
            (
                "Sales rise 24% a year",
                "24%",
                0.42,
                "%",
                ["[FAIL] A-01 slide 1 the title says '24%', but p00 is 42%; correct"],
            ),
            ("Sales rise 124% a year", "24%", 0.24, "%", ["number '124%' in text has no data point", other]),
            ("Sales rise 24.5% a year", "24", 0.24, "%", ["number '24.5%' in text has no data point", other]),
            ("Sales rise in each area", "24%", 0.24, "%", [other]),
            ("Sales reach US$1.2B", "$1.2B", 1234, "$M", []),
            ("Sales reach $40 million", "$40", 40, "$M", []),
            ("Sales reach $40", "$40", 40, "$M", ["[FAIL] A-01 slide 1 the title says '$40', but p00 is 40 $M"]),
            ("Sales reach US$ 40", "40", 40, "$M", ["the title says '40', but p00 is 40 $M"]),
            ("Sales fall from $40 to $6 million", "$40", 40, "$M", []),
            ("Sales are $40\u2013$6 million", "$40", 40, "$M", []),
            ("Sales fall from $40 to 6 million", "$40", 40, "$M", []),
            ("Sales are between $40 and 6 million", "$40", 40, "$M", []),
            ("Sales are $40-6M in each area", "$40", 40, "$M", []),
            ("Profit goes from -$40 to -$6 million", "-$40", -40, "$M", []),
            ("Sales of $40 miss the plan of 6 million", "$40", 40, "$M", ["the title says '$40', but p00 is 40 $M"]),
            (
                "Sales fall from $40 to $6 billion",
                "$40",
                40,
                "$M",
                ["number '$6 billion'", "says '$40', but p00 is 40 $M"],
            ),
            (
                "Sales fall from $40 to $6",
                "$40",
                40,
                "$M",
                ["number '$6' in text has no data point", "the title says '$40', but p00 is 40 $M"],
            ),
            ("The price is $40 and $6 more in winter", "$40", 40, "$", []),
            ("Sales reach $40", "$40", 0.4, "%", ["the title says '$40', but p00 is 40%"]),
            ("Sales reach $40 in each month", "$40", 40, "$/month", []),
            ("Sales reach $40 Million", "$40", 40, "$B", ["but p00 is 40 $B"]),
            ("Sales rise 0.42% a year", "0.42%", 0.42, "%", ["but p00 is 42%"]),
            ("Sales rise in 42 million homes", "42 million", 0.42, "%", ["but p00 is 42%"]),
            ("Sales rise 42% a year", "42%", 42, "$M", ["but p00 is 42 $M"]),
            ("Sales rise 42% a year", "42%", 0.42, "$", ["but p00 is 0.42 $"]),
            ("Sales rise 0% a year", "0%", 0.42, "%", ["but p00 is 42%"]),
            ("Sales rise by a share of 0.42", "0.42", 0.42, "%", ["but p00 is 42%"]),
            ("Sales reach 1.2M accounts", "1.2M", 1200000, "accounts", []),
            ("Margin falls by 8 percentage points", "8 percentage points", -8, "pp", []),
            ("Margin falls by 8 percentage points", "8 percentage points", -0.08, "%", ["but p00 is -8%"]),
            ("Margin falls by 8%", "8%", -8, "pp", ["the title says '8%', but p00 is -8 pp"]),
            ("Margin falls by 8 ppts", "8 ppts", -8, "pp", []),
            ("Margin falls by 8 ppts", "8 ppts", -8, "$M", ["the title says '8 ppts', but p00 is -8 $M"]),
            ("Margin falls by 8 Percent", "8 Percent", -8, "pp", ["but p00 is -8 pp"]),
            ("Sales rise to $3 per dollar spent", "$3", 3, "x", ["the title says '$3', but p00 is 3 x"]),
            ("SALES FALL FROM $40 TO $6 MILLION", "$40", 40, "$M", []),
            ("It costs $40 and $6 million", "$40", 40, "$M", []),
            ("It costs $40 and 6 million users pay", "$40", 40, "$M", ["the title says '$40', but p00 is 40 $M"]),
            ("The profit is $-40 in all areas", "$-40", -40, "$M", ["the title says '$-40', but p00 is -40 $M"]),
            ("The profit is $\u221240M in all areas", "$\u221240M", -40, "$M", []),
            ("The profit rises from $-40 to $-6 million", "$-40", -40, "$M", []),
            ("Sales are 3 times the costs", "3 times", 3, "$/month", ["but p00 is 3 $/month"]),
            ("Sales are 3 times the costs", "3 times", 3, "$M", ["the title says '3 times', but p00 is 3 $M"]),
            ("SALES ARE 3 TIMES THE COSTS", "3 TIMES", 3, "$M", ["the title says '3 TIMES', but p00 is 3 $M"]),
            ("Sales are 3x the costs", "3x", 3, "$M", ["write 'N times'", "the title says '3x', but p00 is 3 $M"]),
            ("Sales are 3 times the costs", "3 times", 3, "x", []),
            ("Sales are 3 times the costs", "3", 3, "times the costs", []),
            ("Users open it 1,200 times a day", "1,200 times", 1.2, "k", []),
            ("Users open it 3 million times a day", "3 million times", 3, "M", []),
            ("Sales reach $42M", "$42M", 42, "M", ["but p00 is 42 M"]),
            ("Sales reach $42M", "$42M", 42, "million dollars", []),
            ("Prices rise by about $2.50", "$2.50", 2.48, "$", []),
            ("Prices rise by about $100", "$100", 95, "$", ["says 'about $100', but p00 is 95 $: more than 5% apart"]),
            (
                "Sales rise more than 20% a year",
                "20%",
                0.42,
                "%",
                ["[WARN] A-01 slide 1 the title says 'more than 20%', but p00 is 42%: more than 5% apart"],
            ),
            (
                "Sales rise more than 40% a year",
                "40%",
                0.396,
                "%",
                ["says 'more than 40%', but p00 is 39.6%; change the word"],
            ),
            (
                "Sales rise no more than 40% a year",
                "40%",
                0.404,
                "%",
                ["says 'no more than 40%', but p00 is 40.4%; change the word"],
            ),
            ("Sales rise nearly 40% a year", "40%", 0.396, "%", []),
            ("Sales rise at least 40% a year", "40%", 0.4, "%", []),
            ("Sales rise >$40M a year", "$40M", 39.6, "$M", ["says '>$40M', but p00 is 39.6 $M; change the word"]),
            (
                "Margin is -3% in each area",
                "3%",
                0.03,
                "%",
                ["[FAIL] A-01 slide 1 the title says '-3%', but p00 is 3%"],
            ),
            (
                "Margin is <-3% in each area",
                "3%",
                0.03,
                "%",
                ["[WARN] A-01 slide 1 the title says '<-3%', but p00 is 3%"],
            ),
            ("Margin is right to +/-3%", "3%", 0.03, "%", []),
            ("Margin (\u2212$3.3M) falls in each area", "$3.3M", -3.3, "$M", []),
            (
                "Margin is +8 percentage points higher",
                "+8 percentage points",
                -8,
                "pp",
                ["says '+8 percentage points', but p00 is -8 pp"],
            ),
            ("Margin is below -3% in each area", "-3%", -0.031, "%", []),
            ("Twice the sales of last year", "twice", 3, "x", []),
            ("Sales rise in 1 in 5 areas", "1 in 5", 0.2, "%", []),
        ]
        for title, said, value, unit, texts in cases:
            with self.subTest(f"{title}: {said} for {value} {unit}"):
                spec = chart_deck("column", [[value, 6]])
                for data in spec["data_points"]:
                    data["unit"] = unit
                spec["slides"][0]["lead_message"] = {
                    "text": title,
                    "numbers": [{"text": said, "data_ref": "p00"}],
                    "highlights": [],
                }
                self.assert_reports(spec, *texts)

    def test_amount_in_full(self) -> None:
        """A title can write 29.457 $K as "$29,000", because "$29K" is right too."""
        cases: list[tuple[str, float, str, list[str]]] = [
            ("$29,000", 29.457, "$K", []),
            ("$29,500", 29.457, "$K", []),
            ("$29,457", 29.457, "$K", []),
            ("$30,000", 29.457, "$K", ["the title says '$30,000', but p00 is 29.457 $K"]),
            ("$29,400", 29.457, "$K", ["the title says '$29,400', but p00 is 29.457 $K"]),
            ("$3,500,000", 3.47, "$M", []),
            ("$3,000,000", 3.47, "$M", ["the title says '$3,000,000', but p00 is 3.47 $M"]),
            ("$4,000,000", 3.47, "$M", ["the title says '$4,000,000', but p00 is 3.47 $M"]),
            ("$3,500K", 3.47, "$M", []),
            ("52,000 trips", 51.5, "k", []),
            ("about $1,000", 1.49, "$K", ["says 'about $1,000', but p00 is 1.49 $K: more than 5% apart"]),
            ("$29,000", 29457, "$", ["the title says '$29,000', but p00 is 29457 $"]),
            ("$29,000", 29.457, "k", ["the title says '$29,000', but p00 is 29.457 k"]),
            ("29,000 trips", 29457, "k", ["the title says '29,000 trips', but p00 is 29457 k"]),
            ("29,000 trips", 29.457, "$K", ["the title says '29,000 trips', but p00 is 29.457 $K"]),
            ("-$29,000", -29.457, "$K", []),
            ("-$29,000", 29.457, "$K", ["the title says '-$29,000', but p00 is 29.457 $K"]),
            ("under $29,000", 29.457, "$K", ["says 'under $29,000', but p00 is 29.457 $K; change the word"]),
            ("over $29,000", 29.457, "$K", []),
            ("from $29,000 to $40,000", 29.457, "$K", []),
            ("42%", 0.42, "x", ["the title says '42%', but p00 is 0.42 x"]),
            ("42%", 0.42, "hours", ["the title says '42%', but p00 is 0.42 hours"]),
            ("42 pp", 0.042, "k", ["the title says '42 pp', but p00 is 0.042 k"]),
        ]
        for said, value, unit, texts in cases:
            with self.subTest(f"{said} for {value} {unit}"):
                spec = chart_deck("column", [[value, 40]])
                for data in spec["data_points"]:
                    data["unit"] = unit
                number = re.sub("^(about|under|over|from) | to .*", "", said)
                spec["slides"][0]["lead_message"].update(
                    text=f"The gap is {said} for each site", numbers=[{"text": number, "data_ref": "p00"}]
                )
                self.assert_reports(spec, *texts, rule="A-01")

    def test_amount_in_full_with_a_sign(self) -> None:
        """The digits of the low end of a range do not confirm a number with the sign of the high end."""
        for said, texts in (("-$29,000", []), ("+$29,000", ["says '+$29,000', but range is -29.457 $K to 10 $K"])):
            with self.subTest(said):
                body = {"kind": "kpi", "items": [{"point": ref("range"), "caption": "change of the sales"}]}
                title = {"text": f"Sales change by {said}", "numbers": [{"text": said, "data_ref": "range"}]}
                spec = deck(body, [point("range", -29.457, "$K", value_high=10)], lead_message=title)
                self.assert_reports(spec, *texts)

    def test_number_two_times_in_a_title(self) -> None:
        """Each declaration takes the next place that has its text, so each one has its own sign."""
        spec = chart_deck("column", [[12, -12]])
        change = "Sales change by +$12M in Area 1 and -$12M in Area 2"
        wrong = change.replace("-", "+")
        for title, first, second, texts in (
            (change, "$12M", "$12M", []),
            (change, "$12M", "$12m", []),
            (change, "+$12M", "$12M", []),
            (wrong, "$12M", "$12M", ["the title says '+$12M', but p01 is -12 $M"]),
            ("Sales change by $12M in both areas", "$12M", "$12M", []),
        ):
            with self.subTest(title, first=first, second=second):
                numbers = [{"text": first, "data_ref": "p00"}, {"text": second, "data_ref": "p01"}]
                spec["slides"][0]["lead_message"].update(text=title, numbers=numbers)
                self.assert_reports(spec, *texts)

    def test_count_in_a_title(self) -> None:
        """A title must declare its numbers, but not a small count of things."""
        cases: list[tuple[str, list[str]]] = [
            ("3 strong brands", []),
            ("3 billion-dollar brands", []),
            ("a 3-step plan", []),
            ("a 3-point plan", []),
            ("3 in Ohio and 5 in Texas", []),
            ("3 to 5 new stores", []),
            ("in phase 1: 3 stores", []),
            ("3 billion-dollar  brands", []),
            ("3 Midwest stores", []),
            ("a 3 x 3 grid", []),
            ("for firms with 1-20 people", []),
            ("phase 2 in 2027", []),
            ("3 x 40 stores", ["40 "]),
            ("a 3 billion-dollar sale", ["3 "]),
            ("a price of $3", ["$3"]),
            ("a price of \u20ac3", ["3"]),
            ("a price of US$ 3", ["3"]),
            ("3 million boxes", ["3 "]),
            ("3 percent more", ["3 "]),
            ("3 p.p. more", ["3 p.p."]),
            ("3 Times the sales", ["3 "]),
            ("1 in 5 areas", ["1 "]),
            ("1/3 of the sales", ["1"]),
            ("a 1-in-5 share", ["1"]),
            ("tests in 1 out of every 5 areas", ["1 "]),
            ("cuts in 4 of our 6 plants", ["4 "]),
            ("cuts in 3 of the top 5 plants", ["3 "]),
            ("tests in Q1 for 1 in 5 areas", ["1 "]),
            ("a ratio of 3:1", ["3"]),
            ("a ratio of 3 : 1", ["3 "]),
            ("a ratio of 3 to 1", ["3 "]),
            ("a 9-month test", ["9"]),
            ("9  months of tests", ["9 "]),
            ("3 basis points more", ["3 "]),
            ("3 points more", ["3 "]),
            ("1 pt more", ["1 "]),
            ("3x the sales", ["3x"]),
            ("3.5 shifts", ["3.5 "]),
            ("12 brands", ["12 "]),
        ]
        for said, numbers in cases:
            with self.subTest(said):
                spec = chart_deck("column", [[5, 6]])
                spec["slides"][0]["lead_message"]["text"] = f"We plan {said}"
                self.assert_reports(spec, *[f"title numbers {numbers} not declared"] * bool(numbers), rule="A-01")

    def test_date_in_a_title(self) -> None:
        """The day of a date is not a number that the slide must prove."""
        dates = ["March 31", "Mar. 31, 2027", "May 10-15", "June 10 to 15", "the 31st of March", "10\u201315 Sept 2027"]
        dates += [
            "1/20/2027",
            "20.01.2027",
            "2027-01-20",
            "2027/01/20",
            "March 31\u00b9",
            "31 May\u00b2",
            "1/20/2027\u00b9",
        ]
        for date in dates:
            with self.subTest(date):
                self.assertEqual(self.undeclared(f"Open the first store by {date}"), [])
                self.assertEqual(self.undeclared(f"By {date}, 12 stores open"), ["12 "])
        for said, number in (
            ("In March 31 stores opened", "31 "),
            ("Sales in March 31% above April", "31%"),
            ("Expect for March 31 % more", "31 %"),
            ("Expect for March 12.5 thousand visits", "12.5 "),
            ("Expect for March 10,000 visits", "10,000 "),
            ("Expect for March 12 million visits", "12 "),
            ("Expect for March 12K visits", "12K"),
            ("Expect for March 12 pp more", "12 pp"),
            ("Buses march 31 miles", "31 "),
            ("Split the budget 10/20/30", "10"),
            ("Split the budget 40/60/2027", "40"),
        ):
            with self.subTest(said):
                self.assertEqual(self.undeclared(said)[:1], [number])

    def test_calendar_number_in_a_title(self) -> None:
        """The number of days in a year is not a number that the slide must prove."""
        self.assertEqual(self.undeclared("Offer 24/7 support, 365 days a year"), [])
        self.assertEqual(self.undeclared("Offer 24/7\u00b9 support, 365 days\u00b2 a year\u00b3"), [])
        self.assertEqual(self.undeclared("Pay back in 24 months, not in 365 days"), ["24 ", "365 "])

    def undeclared(self, title: str) -> list[str]:
        spec = chart_deck("column", [[5, 6]])
        spec["slides"][0]["lead_message"]["text"] = title
        return re.findall(r"'([^']*)'", " ".join(re.findall(r"title numbers \[(.*?)\] not", "\n".join(check(spec)))))

    def test_mark_of_a_footnote(self) -> None:
        """The mark after a number points to a footnote. It is not a part of the number."""
        for title, texts in (
            ("Sales rise to $6M\u00b9 in Area 2", []),
            ("Sales rise to $6M\u00b2", []),
            ("Sales rise to $6M\u2074, a record", []),
            ("Sales rise to $6M\u207f in Area 2", ["is not in the title as a complete number"]),
        ):
            with self.subTest(title):
                spec = chart_deck("column", [[5, 6]])
                spec["slides"][0]["lead_message"].update(text=title, numbers=[{"text": "$6M", "data_ref": "p01"}])
                self.assert_reports(spec, *texts)

    def test_limit_in_a_title(self) -> None:
        """In "only above 271 kWh", the number is the limit itself, so it can be rounded up or down."""
        side, far = "change the word or the number", "more than 5% apart"
        cases: list[tuple[float, str, str, list[str]]] = [
            (270.762, "only above 271 kWh", "271 kWh", []),
            (270.762, "Only at more than 271 kWh", "271 kWh", []),
            (270.762, "only above 270 kWh", "270 kWh", []),
            (270.762, "only above 280 kWh", "280 kWh", [side]),
            (270.762, "only above 240 kWh", "240 kWh", [far]),
            (270.762, "above 271 kWh", "271 kWh", [side]),
            (271.4, "only below 271 kWh", "271 kWh", []),
            (271.4, "only below 270 kWh", "270 kWh", [side]),
            (271.4, "below 271 kWh", "271 kWh", [side]),
            (270.762, "only about 271 kWh", "271 kWh", []),
            (29.8, "only above $30K", "$30K", []),
            (29.8, "only above $30,000", "$30,000", []),
            (29.8, "only above $31,000", "$31,000", [side]),
            (29.8, "above $30,000", "$30,000", [side]),
            (30.2, "only below $30,000", "$30,000", []),
        ]
        for value, said, number, texts in cases:
            with self.subTest(f"{said} for {value}"):
                body = {"kind": "kpi", "items": [{"point": ref("limit"), "caption": "break-even use"}]}
                title = {"text": f"A port pays back {said} a day", "numbers": [{"text": number, "data_ref": "limit"}]}
                spec = deck(body, [point("limit", value, "$K" if "$" in number else "kWh")], lead_message=title)
                self.assert_reports(spec, *texts)

    def test_declared_end_of_a_range(self) -> None:
        for said, texts in (("8%", []), ("0%", []), ("4%", ["but range is -8% to 0%"])):
            with self.subTest(said):
                body = {"kind": "kpi", "items": [{"point": ref("range"), "caption": "change of the sales"}]}
                title = {"text": f"Sales change by {said}", "numbers": [{"text": said, "data_ref": "range"}]}
                spec = deck(body, [point("range", -0.08, "%", value_high=0)], lead_message=title)
                self.assert_reports(spec, *texts)

    def test_declared_number_in_a_text(self) -> None:
        """A title number that no value on the slide has can stand in a bullet of the sidebar or in the basis line."""
        missing = "[FAIL] A-01 slide 1 title number '3.4x' (ratio) is not shown in the body"
        cases: list[tuple[dict[str, Any], list[str]]] = [
            ({"layout": self.sidebar("Area 1 leads", "**A large gap:** 3.4x the sales of Area 2")}, []),
            ({"layout": self.sidebar("Area 1 leads", "**A large gap:** 13.4x the sales of Area 2")}, [missing]),
            ({"basis_line": "$383M / $113M = 3.4x"}, []),
            ({"so_what": "Area 1 has 3.4x the sales of Area 2"}, [missing]),
        ]
        for fields, texts in cases:
            with self.subTest(fields):
                spec = chart_deck("column", [[383, 113]])
                spec["data_points"].append(derived("ratio", 3.389, "x", "p00 / p01"))
                title = {"text": "Area 1 has 3.4x the sales", "numbers": [{"text": "3.4x", "data_ref": "ratio"}]}
                spec["slides"][0].update(lead_message=title, **fields)
                self.assert_reports(spec, *texts, rule="A-01")

    def test_declared_number_in_a_label(self) -> None:
        """A title number that is a limit can stand in the name of a bar or of a row. A number format is not a text."""
        bars = chart("column", {"Cost": ["a", "600"]}, value_format="0%")
        rows = {"kind": "bartable", "columns": [{"header": f"Cost {i}, $K"} for i in (1, 2)]}
        for names, number, right in (
            (["600 kW or more", "Less than 600 kW"], "600 kW", True),
            (["Enough", "Less than 600\nkW"], "600 kW", True),
            (["Enough", "Not enough"], "600", False),
            (["1,600 kW or more", "Less than 600 stores"], "600 kW", False),
            (["Growth of more than 0%", "No growth"], "0%", True),
            (["Growth", "No growth"], "0%", False),
        ):
            for body in (
                {**bars, "categories": names},
                {
                    **rows,
                    "rows": [{"label": name, "cells": [{"point": ref(p)} for p in ("a", "600")]} for name in names],
                },
            ):
                with self.subTest(number, names=names, kind=body["kind"]):
                    points = [point("a", 465, "$K"), point("600", 605, "$K")]
                    points.append(point("limit", *((0, "%") if number == "0%" else (600, "kW"))))
                    title = {
                        "text": f"Under {number}, a site costs more",
                        "numbers": [{"text": number, "data_ref": "limit"}],
                    }
                    missing = f"title number '{number}' (limit) is not shown in the body"
                    self.assert_reports(
                        deck(body, points, lead_message=title), *([] if right else [missing]), rule="A-01"
                    )

    def test_declared_number_in_an_id(self) -> None:
        """The slide does not show the ids of the boxes of an organization chart and of a source, but it shows the labels and the quotes."""
        links = {
            "side": [{"label": "Board", "attach": "600"}],
            "roles": [{"node": "600", "bullets": ["Plans the sites"]}],
        }
        for said, texts in (("Operations", ["title number '600' (limit) is not shown"]), ("600 people", [])):
            nodes = [{"id": "600", "label": said}, {"id": "b", "label": "Sales", "parent": "600"}]
            quotes = [{"header": "Size", "text": said, "speaker": "A manager", "source_id": "600"}] * 2
            for body in (
                {"kind": "org", "nodes": nodes, **links},
                {"kind": "text", "style": "quotes", "quotes": quotes},
            ):
                with self.subTest(said, body=body["kind"]):
                    title = {"text": "A unit has 600 people", "numbers": [{"text": "600", "data_ref": "limit"}]}
                    spec = deck(body, [point("limit", 600, "people")], lead_message=title)
                    spec["sources"].append({**spec["sources"][0], "id": "600"})
                    self.assert_reports(spec, *texts, rule="A-01")

    def test_unknown_data_point_of_a_title(self) -> None:
        """The same number in a bullet does not make up for a data point that does not exist."""
        spec = chart_deck("column", [[383, 113]])
        title = {"text": "Area 1 has $383M", "numbers": [{"text": "$383M", "data_ref": "typo"}]}
        spec["slides"][0].update(lead_message=title, layout=self.sidebar("Area 1 has $383M"))
        self.assert_reports(spec, "[FAIL] A-07 slide 1 data_ref typo not in data_points")

    def test_declared_amount_in_another_scale(self) -> None:
        """The text beside the chart can write the number of the title in another scale, but not less exactly."""
        cases: list[tuple[float, str, str, str, bool]] = [
            (96, "$K", "$96K", "$96,000", True),
            (96, "$K", "$96K", "$ 96k", True),
            (96, "$K", "$96,000", "$96K", True),
            (96, "$K", "$0.1M", "$96K", True),
            (96, "$K", "$96K", "$0.096 million", True),
            (96, "$K", "$96K", "$95,000", False),
            (29.457, "$K", "$29,000", "$29,457", True),
            (29.457, "$K", "$29,000", "$29K", True),
            (29.457, "$K", "$29,500", "$29,457", True),
            (29.457, "$K", "$29000", "$29457", True),
            (1.052, "$K", "$1,000", "$1,052", True),
            (29.457, "$K", "$29,000", "$29,600", False),
            (29.457, "$K", "$29,457", "$29,000", False),
            (30, "$K", "$30,000", "$29,457", False),
            (30, "$K", "$30,000", "$30.4K", True),
            (300, "$K", "$300,000", "$298,000", False),
            (3, "$M", "$3,000,000", "$2.99M", True),
            (3.47, "$M", "$3,500,000", "$3.47M", True),
            (1, "$M", "$1,000K", "$1.4M", False),
            (1, "$K", "$1,000", "$1,400", False),
            (40, "stores", "40 stores", "42 stores", False),
            (96, "$K", "$96K", "$0.1M", False),
            (96, "$K", "$96K", "96,000 trips", False),
            (96, "$K", "$96 thousand", "$96 million", False),
            (1.2, "$bn", "$1.2bn", "$1.2B", True),
            (1.2, "$bn", "$1.2bn", "$1.3bn", False),
            (0.42, "%", "42%", "42 percent", True),
            (0.42, "%", "42%", "42 pp", False),
            (3, "pp", "3 pp", "3 percentage points", True),
            (42, "stores", "42", "4,200 percent", False),
            (42, "stores", "42", "42bps", False),
            (3.4, "x", "3.4x", "3.4 years", False),
        ]
        for value, unit, number, said, right in cases:
            with self.subTest(f"{said} for {number}"):
                spec = chart_deck("column", [[383, 287]])
                spec["data_points"].append(point("gap", value, unit))
                title = {"text": f"Area 1 has {number} more", "numbers": [{"text": number, "data_ref": "gap"}]}
                spec["slides"][0].update(lead_message=title, layout=self.sidebar(f"**The gap:** {said} a year"))
                missing = f"[FAIL] A-01 slide 1 title number '{number}' (gap) is not shown in the body"
                self.assert_reports(spec, *([] if right else [missing]), rule="A-01")

    def sidebar(self, *bullets: str) -> dict[str, Any]:
        return {"variant": "takeaway_sidebar", "sidebar": {"kind": "bullets", "bullets": list(bullets)}}


class TextTests(unittest.TestCase):
    """A number in a text needs a data point."""

    def test_number_without_a_data_point(self) -> None:
        spec = chart_deck("column", [[5, 6]])
        page = spec["slides"][0]
        page["lead_message"]["text"] = "Sales rise in 71% of the areas"
        backup = {**page, "id": "b1", "role": "backup", "backup_of": "1", "so_what": "72% of the areas"}
        backup["lead_message"] = {"text": "Sales rise to $6M", "numbers": []}
        spec["slides"].append(backup)
        spec["storyline"] = {
            "governing_thought": "Sales rise in 73% of the areas",
            "exec_summary": [
                {
                    "id": "e1",
                    "text": "74% of it",
                    "supports": ["1"],
                    "sub_points": [{"text": "75% of it", "slide_id": "1"}],
                }
            ],
            "key_takeaways": ["76% of it"],
            "next_steps": [{"action": "Raise 77% of the prices", "owner": "Sales", "timing": "in 78 days"}],
        }
        self.assertEqual(self.reported(spec), ["71%", "72%", "73%", "76%", "77%", "74%", "75%"])
        needed = [{"id": "r1", "description": "Sales by area", "status": "needed"}]
        for slide in spec["slides"]:
            slide.update(status="ghost", data_requirements=needed)
        self.assertEqual(self.reported({**spec, "mode": "deck_flow"}), [])

    def test_undeclared_number_in_a_title(self) -> None:
        spec = chart_deck("column", [[24, 6]])
        numbers = [{"text": "$24M", "data_ref": "p00"}]
        spec["slides"][0]["lead_message"].update(text="Sales rise by $24M and costs by $124M", numbers=numbers)
        self.assertEqual(self.reported(spec), ["$124M"])

    def test_count_before_a_declared_number(self) -> None:
        """The 3 in "3 x 40 stores" is a count, also when the title declares the 40. Only rule A-01 compares the 40."""
        cases: list[tuple[str, str, list[str]]] = [
            ("3 x 40 Stores", "40 stores", []),
            ("3 x 2000 units", "2000", []),
            ("8 x $40M", "$40M", ["8 x"]),
            ("12 x 40 stores", "40", ["12 x"]),
            ("1.5 x 40 stores", "40", ["1.5 x"]),
        ]
        for said, number, found in cases:
            with self.subTest(said):
                body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": "Now"}]}
                spec = deck(body, [point("a", 41, "stores")])
                title = {"text": f"We plan {said}", "numbers": [{"text": number, "data_ref": "a"}]}
                spec["slides"][0]["lead_message"].update(title)
                self.assertEqual(self.reported(spec), found)

    def test_number_in_another_scale(self) -> None:
        """A text can write the value of a data point in another scale than its unit."""
        cases: list[tuple[float, str, str, bool]] = [
            (96, "$K", "$96,000", True),
            (96, "$K", "US$ 96,000", True),
            (96, "$K", "$0.1M", True),
            (96, "$K", "$0.2M", False),
            (96, "$K", "$95,000", False),
            (96, "$K", "96,000 trips", False),
            (96, "k", "$ 96,000", False),
            (383.314, "$K", "$383,000", True),
            (383.314, "$K", "$383,314", True),
            (383.314, "$K", "$387,000", False),
            (2.5, "$K", "$3,000", True),
            (4.5, "$K", "$5,000", True),
            (4.5, "$K", "$4,000", False),
            (150, "$K", "$0.1M", False),
            (0.8644, "$M", "$864,000", True),
            (-3.3, "$M", "$3,300,000", True),
            (0.3, "$B", "$100", False),
            (1200, "$K", "$1.2 million", True),
            (1200, "$M", "$1.2bn", True),
            (3000, "$K", "$3 million", True),
            (0.034, "%", "3 percent", True),
            (96000, "$", "$96K", True),
            (96000, "$", "$97K", False),
            (51500, "trips", "51.5K trips", True),
            (51.5, "k", "51,500 trips", True),
            (51.5, "k", "51.5-62 thousand trips", True),
            (51.5, "k", "51.5+ thousand trips", True),
            (0.135, "%", "13.5\u201315.2% of the areas", True),
            (12, "pp", "0.12", False),
            (96, "$K", "$96B", False),
            (96, "$K", "$96 million", False),
            (96, "$K", "$96k", True),
            (96, "$M", "96% of the areas", False),
            (0.96, "%", "$96M", False),
            (96, "$M", "sales of 96", True),
            (96, "$M", "sales of $96", False),
            (96, "$M", "from $96 to $96.0 million", True),
            (96, "$M", "from $96 to 96.0 million", True),
            (96, "$M", "sales of $96 in 96.0 million homes", False),
            (96, "$M", "sales of $96 and 96.0 million homes", False),
            (960, "$M", "from $0.96 to $0.96 billion", True),
            (96, "$/month", "$96 for each user", True),
            (96, "M", "sales of $96M", False),
            (0.42, "%", "0.42% of the areas", False),
            (0.42, "%", "a share of 0.42", True),
            (18, "pp", "18% more", False),
            (18, "pp", "18 percentage points more", True),
            (18, "pp", "18 ppts more", True),
            (0.18, "%", "18 ppts more", False),
            (18, "pp", "3 ppts more", False),
            (0.18, "%", "18 pp more", False),
            (3, "$M", "3x the costs", False),
            (3, "x", "3 x the costs", True),
            (3, "times the costs", "3x the costs", True),
            (0.003, "k", "3x the costs", False),
            (-40, "$M", "a profit of $-40", False),
            (-40, "$M", "a profit of $-40M", True),
            (96, "million trips", "96 million trips", True),
        ]
        for value, unit, said, right in cases:
            with self.subTest(f"{said} for {value} {unit}"):
                spec = deck({"kind": "kpi", "items": [{"point": ref("a"), "caption": said}]}, [point("a", value, unit)])
                self.assertEqual(self.reported(spec) == [], right)

    def test_decimals_of_a_number(self) -> None:
        """A number with a unit has all its digits from a value. A number with no unit can be a version of a program."""
        cases: list[tuple[float, str, str, bool]] = [
            (11.6, "$M", "$11.6M", True),
            (11.6, "$M", "$12M", True),
            (11.6, "$M", "$12.4M", False),
            (11.64, "$M", "$11.6M", True),
            (11.65, "$M", "$11.7M", True),
            (11.6, "$M", "$11.60M", True),
            (11.6, "$M", "$12.0M", False),
            (11.6, "$M", "$12,000,000", True),
            (11.6, "EUR", "\u20ac12.4", False),
            (11.6, "EUR", "\u20ac11.6", True),
            (0.116, "%", "12.4% of the areas", False),
            (0.116, "%", "11.6 percent of the areas", True),
            (0.004, "%", "0.004% of the areas", False),
            (0.004, "%", "0.4% of the areas", True),
            (1.6, "x", "2.4x", False),
            (0.864, "x", "0.864x", True),
            (3.9, "$M", "version 3.6", True),
        ]
        for value, unit, said, right in cases:
            with self.subTest(f"{said} for {value} {unit}"):
                spec = deck({"kind": "kpi", "items": [{"point": ref("a"), "caption": said}]}, [point("a", value, unit)])
                self.assertEqual(self.reported(spec) == [], right)

    def test_number_after_about(self) -> None:
        """After a word such as "about" or "over", a number can be 5% from its data point, on the side that the word says."""
        cases: list[tuple[float, str, str, bool]] = [
            (29.457, "$K", "about $30,000 of grants", True),
            (29.457, "$K", "about $30K of grants", True),
            (29.457, "$K", "About US$ 30,000 of grants", True),
            (29.457, "$K", "~$30,000 of grants", True),
            (29.457, "$K", "$30,000 of grants", False),
            (29.457, "$K", "about $32,000 of grants", False),
            (29.457, "$K", "about $30M of grants", False),
            (29.457, "$K", "about 30% of the grants", False),
            (29.457, "$K", "about 30,000 cars", False),
            (29.457, "$K", "under $30,000 of grants", True),
            (29.457, "$K", "over $30,000 of grants", False),
            (30.8, "$K", "over $30,000 of grants", True),
            (0.446, "%", "about 46% of the cars", True),
            (0.446, "%", "about 46 percentage points", False),
            (-3.1, "pp", "a change below -3.0 pp", True),
            (-2.9, "pp", "a change below -3.0 pp", False),
            (3.1, "x", "about 3.2x the sales", True),
            (162800, "cars", "about 160,000 cars a week", True),
            (162800, "cars a year", "about 160 thousand more cars", True),
            (162800, "visits", "about 160,000 cars a week", False),
            (162.8, "k", "about 160,000 cars a week", True),
            (157, "cars", "about 160 cars", True),
            (157, "cars", "about 160 of the cars", True),
            (157, "cars", "about 160 million cars", False),
            (157, "cars", "about 160% of cars", False),
            (157, "cars", "about 160 carpets", False),
            (157, "cars", "about 160 stores selling cars", False),
            (157, "M cars", "about 160 million cars", True),
            (157, "M cars", "about 160 thousand cars", False),
            (157, "M", "about 160M cars", True),
            (157, "M", "about 160 cars", False),
            (157000, "cars", "about 160 thousand cars", True),
            (157000, "cars", "about 160,000 thousand cars", False),
            (1, "store", "about 1.02 stores", True),
            (480, "$/sq ft", "about $500 a sq ft", True),
            (480, "$ per store", "about $500 per store", True),
            (480, "$ per store", "about $500 per car", False),
            (480, "$ per store", "about 500 stores", False),
        ]
        for value, unit, said, right in cases:
            with self.subTest(f"{said} for {value} {unit}"):
                spec = deck({"kind": "kpi", "items": [{"point": ref("a"), "caption": said}]}, [point("a", value, unit)])
                self.assertEqual(self.reported(spec) == [], right)

    def test_year(self) -> None:
        """A year needs no data point. An amount from 1,900 to 2,099 needs one."""
        years = "In 2021, sales; 2022 Boston; 2023 x-axis; ~2030; the 1990s; in 2025."
        amounts = "$1,900; $2050; \xa32051; \u0e3f2052; \u20b92053; US$ 2054; $-2055; $\u22122056; 2,099; "
        amounts += "20250; 2025.5; 2010%; 2011 %; 2080 pp; 1960k"
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": f"{years}; {amounts}"}]}
        found = [re.sub(r"[^\d.]", "", number) for number in self.reported(deck(body, [point("a", 96, "$K")]))]
        self.assertEqual(found, [re.sub(r"[^\d.]", "", amount) for amount in amounts.split("; ")])

    def test_date(self) -> None:
        """The day of a date needs no data point."""
        dates = (
            "By March 31, 2027; on 2027-01-20; Dec. 10-15; 31 March; 12/31/2026; on 11 to 14 October; from Aug 11 to 12"
        )
        amounts = (
            "In May 11 stores; March 12%; April 13.5 hours; June 14 thousand visits; \u20ac15 May prices; 16/17/18"
        )
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": f"{dates}; {amounts}"}]}
        found = ["11", "12%", "13.5", "14 thousand", "15", "16", "17", "18"]
        self.assertEqual(self.reported(deck(body, [point("a", 96, "$K")])), found)

    def test_calendar_number(self) -> None:
        """The number of days in a year needs no data point in a calculation, but a period of 365 days does."""
        constants = [
            "96 x 4 x 365 days = 319",
            "96 \xd7 366 days",
            "96 * 365 = 319",
            "(96 + 4) x 365) / 319",
            "365 days x 96",
            "12 months \u00d7 96",
            "96 \u00f7 12 months",
            "96 / 52 weeks",
            "24 hours a day, 365 days a year",
            "96 x 24 hours a day x 365 days",
            "96 x 365 - 319 = 319",
            "60 minutes per hour",
            "12 months in a year",
            "52 weeks/year",
            "help 24/7",
        ]
        for said in constants:
            with self.subTest(said):
                self.assertEqual(self.numbers(said), [])
        for said, found in (
            ("a test of 365 days", ["365"]),
            ("in 12 months", ["12"]),
            ("96 x 12 stores", ["12"]),
            ("96 x 365 stores", ["365"]),
            ("96 x 52 kWh", ["52"]),
            ("96 x 24 months", ["24"]),
            ("96 / 124/7", ["124"]),
            ("each store opens 60 hours a week", ["60"]),
            ("work of 24 hours a week", ["24"]),
            ("96 x 24 hours a week", ["24"]),
            ("60 minutes/day", ["60"]),
            ("96 x 365-day contracts", ["365"]),
            ("$0.96 x 12 months", ["$0.96"]),
        ):
            with self.subTest(said):
                self.assertEqual(self.numbers(said), found)

    def test_quote_in_the_message(self) -> None:
        """The warning quotes the text as it is on the slide, with the parts that need no data point."""
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": "By March 31, 12  stores open 24/7"}]}
        found = [line for line in check(deck(body, [point("a", 96, "$K")])) if "has no data point" in line]
        self.assertEqual([line.split(": ")[-1] for line in found], ['"By March 31, 12 stores open 24/7"'])

    def numbers(self, said: str) -> list[str]:
        """The numbers of a caption that need a data point. The data points are 96 and 319."""
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": said}]}
        return self.reported(deck(body, [point("a", 96, "$K"), point("b", 319, "MWh")]))

    def test_letter_after_a_number(self) -> None:
        """The letter of a unit is not a part of the next word. A number below 10 with no unit needs no data point."""
        counts = "1 Midwest store, 2 M&A deals, 3 M.D.s, 4 B2B firms, 6 K\u20138 schools, 7 x-ray rooms, a 9x9 grid"
        amounts = "$3M, 4 M, 5B, $6 B-7 B, 8K-plus, 9x, 1.5 x, 2%, 1 %, 3.5pp, 4.5 pp, 2.5 K-plus, 11 Midwest trucks"
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": f"{counts}; {amounts}"}]}
        found = ["$3M", "4 M", "5B", "$6 B", "7 B", "8K", "9x", "1.5 x", "2%", "1 %", "3.5pp", "4.5 pp", "2.5 K", "11"]
        self.assertEqual(self.reported(deck(body, [point("a", 96, "$K")])), found)

    def test_period_after_a_number(self) -> None:
        """A period or a comma after a number is not a part of it."""
        caption = "Goal of phase 2. Areas 1, 3, and 4. Up to 11. Then 12, or 5.5."
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": caption}]}
        self.assertEqual(self.reported(deck(body, [point("a", 96, "$K")])), ["11", "12", "5.5"])

    def test_small_amount(self) -> None:
        """An amount below 10 is not a count. "Each $1" gives no value."""
        caption = "$3 for each user, US$ 4 in winter, \u20ac5 in summer, \u2212$6 of profit, $1 of each $7 of sales, and 2 stores; $8 now"
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": caption}]}
        self.assertEqual(self.reported(deck(body, [point("a", 96, "$K")])), ["$3", "4", "5", "$6", "$7", "$8"])
        prices = [point("a", 3, "$"), *(point(f"p{n}", n, "$") for n in range(4, 9))]
        self.assertEqual(self.reported(deck(body, prices)), [])

    def test_unit_word_after_a_number(self) -> None:
        """A number with a scale word or a percent word is an amount, also when it is below 10."""
        counts = "$1 invested, 2 x  2 matrix, 3 x 3-week runs, 4 millionaires, 5 percentiles, 6 MN stores, 7 TN mills"
        words = "$3 million, 4-billion, 5 Thousand, 6 percent, 7 percentage points, $8bn, 9k, 2 m, 1 trillion, 1.1m"
        words += ", 1.2BN, 1.3 percentage point, 1.4 percentage-point, 1.5 per cent, 2.5mn, 2.6 Mn, 3.5tn, 3.6 Tn, 4.5T"
        others = "4.6 T-4.7 T; 5.5  MM; 6.5  k-7.5 k; 8.5 x 1999; 8.6 x 2025E; 9.5 x 1500 units; 9.6 x 20000 units"
        body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": f"{counts}; {words}; {others}"}]}
        found = ", ".join(self.reported(deck(body, [point("a", 96, "$K")])))
        self.assertEqual(found, f"{words}, 4.6 T, 4.7 T, 5.5 MM, 6.5 k, 7.5 k, 8.5 x, 8.6 x, 9.5, 1500, 9.6, 20000")

    def test_count_of_things_worth_an_amount(self) -> None:
        """The 2 in "2 billion-dollar brands" is a count of brands, but "a 5 billion-dollar sales plan" has an amount."""
        counts = "2 billion-dollar brands; the 3 Trillion-Dollar Companies; an extra 4 million-dollar deals"
        amounts = ["a 5 billion-dollar sales plan", "An 8 million-dollar news site", "the 5 billion-dollar business"]
        amounts += ["its 5 million-dollar surplus", "the 5 billion-dollar crisis", "the 5 billion-dollar visit"]
        amounts += [f"{money}5 billion-dollar deals" for money in ("$", "US$ ", "\xa3-", "$\u2212")]
        for amount in [*amounts, "5-billion-dollar jets", "12 billion-dollar jets"]:
            with self.subTest(amount):
                body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": f"{counts}; {amount}"}]}
                found = self.reported(deck(body, [point("a", 96, "$K")]))
                self.assertEqual(re.findall(r"\d+", str(found)), re.findall(r"\d+", amount))

    def test_quantity_that_looks_like_a_year(self) -> None:
        """The x in "3 x 2000 units" means times, as before a year, unless a data point has the value 2000."""
        caption = "3 x 2000 units; 4 x 2000E EBITDA; 5 x 2025 EBITDA; 12 x 2000 units"
        others = ["4 x", "5 x", "12 x"]
        for value, high, found in ((2000, 2100, others), (1500, 2000, others), (2000.4, 2100, ["3 x", *others])):
            with self.subTest(value=value):
                body = {"kind": "kpi", "items": [{"point": ref("a"), "caption": caption}]}
                self.assertEqual(self.reported(deck(body, [point("a", value, "units", value_high=high)])), found)

    def reported(self, spec: dict[str, Any]) -> list[str]:
        return re.findall(r"number '(.*?)' in text has no data point", "\n".join(check(spec)))


class ExcerptTests(CheckTest):
    """The value of a data point occurs in its excerpt, in the same scale."""

    def test_scale(self) -> None:
        cases: list[tuple[float, str, str, bool]] = [
            (1.2, "$B", "Sales reached $1.2 billion", True),
            (1200, "$M", "Sales reached $1.2 Billion", True),
            (1.2, "$M", "Sales reached $1.2 billion", False),
            (1.2, "$M", "Sales reached $1.2  billion", False),
            (1.2, "$B", "Sales reached $1.2M", False),
            (1.2, "$B", "Sales reached $1.2M&$3M", False),
            (1.2, "bn", "1.2 million accounts", False),
            (1.2, "K", "1.2 million accounts", False),
            (2.5, "$", "Prices reached $2.5 million", False),
            (1200, "$M", "Sales in millions of dollars: 1,200", True),
            (1.2, "$bn", "Sales reached $1.2M", False),
            (0.042, "%", "4.2 million accounts", False),
            (0.042, "%", "4.2% of 3 million accounts", True),
            (0.42, "%", "Share of the firms: 42", True),
            (0.42, "%", "Share of the firms: 0.42", True),
            (0.42, "%", "0.42% of the firms", False),
            (1.5, "%", "1.5% of the firms", False),
            (1.5, "%", "1.5 Per  cent of the firms", False),
            (1.5, "%", "A 1.5-percent rise", False),
            (0.42, "%", "0.42 percentage points more", False),
            (8, "pp", "8 percentage points more", True),
            (8, "pp", "0.08 percentage points more", False),
            (8, "pp", "A 0.08-percentage-point rise", False),
            (8, "pp", "Change in points: 0.08", False),
            (8, "pp", "It grew by 8 percent", True),
            (0.08, "pp", "8 percentage points more", False),
            (0.08, "pp", "It grew by 8%", False),
            (42, "$M", "42% of the firms", False),
            (0.42, "$", "42% of the firms", False),
            (42, "% of sales", "42% of the sales", True),
            (4.2, "accounts", "4.2 million accounts", True),
            (12, "x", "12 M&A deals for each one before", True),
            (1350, "stores", 'State "AL", "Active stores"; column 2025 = "1,350"', True),
            (2025, "stores", 'State "AL", "Active stores"; column 2025 = "1,350"', False),
            (500, "firms", '"Firms with 500 workers" = "1,350"', False),
            (500, "firms", '"Firms with >= 500 workers"; column 2025 = "1,350"', False),
            (1350, "firms", '"Firms with >= 500 workers"; column 2025 = "1,350"', True),
            (0.0000005, "$", "A token costs $0.0000005", True),
            (0.0000005, "$", "A token costs $0.40", False),
        ]
        for value, unit, excerpt, right in cases:
            with self.subTest(f"{value} {unit}: {excerpt}"):
                spec = chart_deck("column", [[value]])
                spec["data_points"][0].update(unit=unit, excerpt=excerpt)
                self.assert_reports(spec, *([] if right else ["is not in its excerpt"]))

    def test_row_of_a_csv_file(self) -> None:
        """A comma in a row of a CSV file separates two cells. In a sentence, the same digits are one number."""
        row = '1,"Denver, South",CO,15840,31,286,0.8,640'
        cases: list[tuple[float, str, str, bool]] = [
            (31, "visits", row, True),
            (286, "visits", row, True),
            (640, "visits", row, True),
            (31286, "visits", row, False),
            (28, "visits", row, False),
            (86, "visits", row, False),
            (31, "visits", "Row 5, Denver: 15840,31,286,0.8", True),
            (286, "visits", "Denver,31,286", True),
            (286, "visits", "Denver,31,286,", True),
            (350, "visits", "12,350,7", True),
            (123, "visits", "2025,123,456", True),
            (350, "visits", 'North,"1,350",7', False),
            (1350, "visits", 'North,"1,350",7', True),
            (31, "visits", "31,286 visits", False),
            (31286, "visits", "31,286 visits", True),
            (286, "visits", "In 2025, 31,286, or 5% more", False),
            (286, "visits", "31,286,640 visits", False),
            (31, "visits", "31,286 visits in Denver,Colorado", False),
            (200, "$", "Sales ($1,200,000,+5%)", False),
            (1200000, "$", "Sales ($1,200,000,+5%)", True),
            (1.2, "$B", "Sales,$1.2 billion", True),
            (1.2, "$M", "Sales,$1.2 billion", False),
        ]
        for value, unit, excerpt, right in cases:
            with self.subTest(f"{value} {unit}: {excerpt}"):
                spec = chart_deck("column", [[value]])
                spec["data_points"][0].update(unit=unit, excerpt=excerpt)
                self.assert_reports(spec, *([] if right else ["is not in its excerpt"]))

    def test_range_in_a_row_of_a_csv_file(self) -> None:
        """An end of a range that is called evidence can be a cell of a row, but not two cells in one number (rule B-13)."""
        for high, texts in ((286, []), (31286, ["high 31286 is called evidence but matches no sourced number"])):
            with self.subTest(high):
                ends = {"low": 31, "high": high, "kind": "evidence", "basis": "sites in the export"}
                points = [
                    point("visits", 200, "visits", range=ends),
                    point("price", 5, "$"),
                    point("days", 300, "days"),
                ]
                points += [point("row", 286, "sites", excerpt="Denver,CO,31,286")]
                points += [
                    derived("sales", 300000, "$", "visits * price * days", estimate=True, assumptions=["Each day"])
                ]
                drivers = [{"point": ref(p["id"]), "label": p["id"], "basis": "The export"} for p in points[:3]]
                body = {"kind": "model", "drivers": drivers, "result": {"point": ref("sales"), "label": "Sales"}}
                self.assert_reports(deck(body, points), *texts, rule="is called evidence")

    def test_number_word(self) -> None:
        """A number word can confirm the value. Other words can hide a larger or smaller number, so none can refute it."""
        cases: list[tuple[float, str, str, bool]] = [
            (3, "runs", "Three runs of 2,000 cases each", True),
            (4, "runs", "Three runs of 2,000 cases each", False),
            (25, "stores", "twenty-five of the 300 stores", True),
            (20, "stores", "twenty-five of the 300 stores", False),
            (5, "stores", "twenty-five of the 300 stores", False),
            (0.12, "%", "twelve percent of 300 firms", True),
            (3, "$M", "three million dollars for 40 stores", True),
            (3, "$B", "three million dollars for 40 stores", False),
            (2, "stores", "two  hundred of the 300 stores", False),
            (2000, "stores", "two thousand five hundred of the 3,000 stores", False),
            (20, "stores", "a hundred and twenty of the 300 stores", False),
            (2, "stores", "two-thirds of the 300 stores", False),
            (3, "stores", "three quarters of the 300 stores", False),
            (3, "contracts", "three five-year contracts in 2025", True),
            (5, "years", "three five-year contracts in 2025", True),
            (25, "stores", "twenty-\nfive of the 300 stores", True),
            (20, "stores", "twenty-\nfive of the 300 stores", False),
            (3, "quarters", "three quarters of 2025", True),
            (1, "quarters", "one quarter of 2025", True),
            (0.05, "%", "two point five percent in 2025", False),
            (0.05, "%", "zero point five percent in 2025", False),
            (0.05, "%", "zero point two five percent in 2025", False),
            (2, "pp", "the share rose two points to 42%", True),
            (1, "pp", "the share rose one point to 42%", True),
            (2, "pp", "the share rose twelve points to 42% in two weeks", False),
            (0.02, "%", "the share rose two points to 42%", False),
            (0, "%", "zero  point five percent in 2025", False),
            (0, "stores", "zero of the 40 stores", True),
            (2, "years", "two and a half years for 40 stores", False),
            (1, "plants", "one plant makes 2,000 units", True),
            (3, "runs", "three runs", True),
            (3, "x", "three times the sales of 2020", True),
            (0.02, "%", "42% in the last two weeks", False),
            (2, "%", "42% in the last two weeks", False),
            (3, "$M", "$42 million in the last three years", False),
        ]
        for value, unit, excerpt, right in cases:
            with self.subTest(f"{value} {unit}: {excerpt}"):
                spec = chart_deck("column", [[value]])
                spec["data_points"][0].update(unit=unit, excerpt=excerpt)
                self.assert_reports(spec, *([] if right else ["is not in its excerpt"]))
        spec["data_points"][0].update(value=2500, excerpt="Two thousand five hundred units")
        self.assert_reports(spec, "excerpt has no figure to check 2500 against")
        spec["data_points"][0].update(value=2025, excerpt='State "AL"; column 2025 = ""')
        self.assert_reports(spec, "excerpt has no figure to check 2025 against")

    def test_year_of_the_period(self) -> None:
        """An excerpt with another year than the period can be from another period. A number is not a year."""
        cases: list[tuple[str, str, bool]] = [
            ("2025", "17,Provo,UT,11930,29,383,1.8", True),
            ("2025", "Provo: 19304 kWh for 383 cars", True),
            ("2025", "Provo,0.1930,2019.5,383", True),
            ("2025", "383 cars at a share of 0.1930.", True),
            ("2025", "Sales in 2019: 383", False),
            ("2025", "Sales on 31.12.2019: 383", False),
            ("2025", "Provo,2019,383,12", False),
            ("2025", "Sales in 2019: 383 of 12025 cars", False),
            ("2025", "Sales in 2019: 383 of 20254 cars", False),
            ("2025", "Sales in 2019: 383, orders 12022-2026", False),
            ("2025", "File 20250131.csv, made in 2026: 383", True),
            ("2025", "20240131,383,12", False),
            ("2025", "Week 202424: 383 sales", False),
            ("2025", "Week 20254: 383 sales", True),
            ("2025", "2019 - 1.5, 2026 - 383", False),
            ("2025", "Denver,195000,383", True),
            ("2025", "Sales in 2019: 383, a share of 0.2025", False),
            ("2023", "Sales in 2022-2026: 383", True),
            ("2025", 'Answer "Yes"; column 202524 = "383"', True),
            ("2024", 'Answer "Yes"; column 202524 = "383"', False),
            ("2025", "Week 202524, published in 2026: 383", True),
        ]
        for period, excerpt, right in cases:
            with self.subTest(f"{period}: {excerpt}"):
                spec = chart_deck("column", [[383]])
                spec["data_points"][0].update(period=period, excerpt=excerpt)
                self.assert_reports(spec, *([] if right else [f"period {period} does not appear in its excerpt"]))

    def test_number_with_no_excerpt(self) -> None:
        """A pasted text is the excerpt of its numbers. The content of a file is only its path."""
        cases: list[tuple[str, str, dict[str, str], list[str]]] = [
            ("file", "exports/sales-2025.xlsx", {"locator": "Table 1"}, []),
            ("file", "exports/sales-2025.xlsx", {}, ["have neither excerpt nor locator"]),
            ("pasted_research", "Sales in 2025: 383", {}, []),
            ("pasted_research", 'north = "383"; south = "12"', {}, []),
            ("pasted_research", "Sales in 2025: 384", {"locator": "Table 1"}, ["is not in its excerpt"]),
            ("pasted_research", 'north: 384; status = "closed"', {}, ["is not in its excerpt"]),
        ]
        for kind, content, place, reports in cases:
            with self.subTest(f"{kind}: {content}, {place}"):
                spec = chart_deck("column", [[383]])
                spec["inputs"][0].update(kind=kind, content=content)
                del spec["data_points"][0]["locator"]
                spec["data_points"][0].update(place)
                self.assert_reports(spec, *reports)


class SourceTests(CheckTest):
    """Each data point has a source, also when no value on a slide refers to it."""

    def test_missing_source(self) -> None:
        for source, report in (("s9", "cites unknown source s9"), ("s2", "is derived but lists no inputs")):
            with self.subTest(report):
                spec = chart_deck("column", [[383]])
                spec["data_points"].append(point("rent", 96, "$K"))
                for data_point in spec["data_points"]:
                    data_point["source_id"] = source
                self.assert_reports(spec, f"p00 {report}", f"rent {report}", rule="A-07")

    def test_second_source_that_is_not_citable(self) -> None:
        """A T4 source (a blog, an aggregator) cannot confirm a number."""
        web = {"kind": "web", "published": "2026-01-01", "url": "https://example.org"}
        for tier, texts in (("T1", []), ("T4", ["[FAIL] V-03 slide 1 p00: second source w2 is T4"])):
            with self.subTest(tier):
                spec = chart_deck("column", [[383]])
                second = {"source_id": "w2", "value": 383, "excerpt": "Sales of $383 million"}
                spec["data_points"][0].update(source_id="w1", excerpt="Sales: $383 million", corroboration=[second])
                for name, level in (("w1", "T1"), ("w2", tier)):
                    spec["sources"].append({"id": name, "name": name, "publisher": name, "tier": level, **web})
                self.assert_reports(spec, *texts)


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
            (0.0000005, "$", 0.01, False),
        ]
        for value, unit, result, right in cases:
            with self.subTest(f"{result} stored as {value} {unit}"):
                spec = chart_deck("column", [[1, 6]])
                spec["data_points"].append(derived("total", value, unit, f"p00 * {result}"))
                self.assert_reports(spec, *([] if right else [f"calc 'p00 * {result}' gives"]))

    def test_message_for_a_rounded_result(self) -> None:
        """The message says how to store a rounded result. Any other value is wrong, or its formula is."""
        cases: list[tuple[float, str, float, bool]] = [
            (3.4, "x", 3.355, True),
            (3, "x", 3.355, True),
            (0.9, "%", 0.909, True),
            (3.3, "x", 3.355, False),
            (120, "$M", 123, False),
        ]
        for value, unit, result, rounded in cases:
            with self.subTest(f"{result} stored as {value} {unit}"):
                spec = chart_deck("column", [[1, 6]])
                spec["data_points"].append(derived("total", value, unit, f"p00 * {result}"))
                self.assertEqual(["store the result, not a rounded value" in line for line in check(spec)], [rounded])

    def test_order_of_powers(self) -> None:
        """Excel reads -a ^ 2 as (-a) ^ 2, and a ^ b ^ c from the left, so the workbook would show another result."""
        cases: list[tuple[str, float, bool]] = [
            ("(-p00) ^ 2", 4, True),
            ("p01 * (0 - p00 ^ 2)", -12, True),
            ("p00 ^ -1", 0.5, True),
            ("(p00 ^ p01) ^ 2", 64, True),
            ("p00 ^ (p01 ^ 2)", 512, True),
            ("p01 * -(p00 ^ 2)", -12, True),
            ("-(p00) ^ 2", -4, False),
            ("p00 ^ (p01) ^ 2", 512, False),
            ("(p01 - p00) * p00 ^ p01 ^ 2", 512, False),
            ("(p01 - p00) * -p00 ^ 2", -4, False),
            ("(\n-p00 ^ 2)", -4, False),
            ("-p00 ^ 2", -4, False),
            ("p01 * -p00 ** 2", -12, False),
            ("p00 ^ p01 ^ 2", 512, False),
        ]
        for calc, value, right in cases:
            with self.subTest(calc):
                spec = chart_deck("column", [[2, 3]])
                spec["data_points"].append(derived("total", value, "$M", calc))
                self.assert_reports(spec, *([] if right else ["total: calc cannot be evaluated: Excel reads -a ^ 2"]))

    def test_calculation_from_its_own_result(self) -> None:
        """Such a number has no source, and Excel cannot calculate its formula."""
        cases: list[tuple[dict[str, str], list[str]]] = [
            ({"a": "b + 1", "b": "a - 1"}, ["calculated from each other: a, b, a"]),
            ({"a": "a * 1"}, ["calculated from each other: a, a"]),
            ({"a": "p00 + p01", "b": "a - p00", "c": "a + b - p01"}, []),
        ]
        for calcs, texts in cases:
            with self.subTest(calcs):
                spec = chart_deck("column", [[5, 6]])
                values = {"a": 11, "b": 6 if "c" in calcs else 10, "c": 11}
                spec["data_points"] += [derived(name, values[name], "$M", calc) for name, calc in calcs.items()]
                self.assert_reports(spec, *texts)

    def test_high_end_of_a_range(self) -> None:
        """A formula gives one value, so it cannot confirm the high end."""
        spec = chart_deck("column", [[5, 6]])
        spec["data_points"].append(derived("total", 11, "$M", "p00 + p01", value_high=14))
        self.assert_reports(spec, "[WARN] B-08 total: calc gives only the low end of the range")

    def test_limit_of_a_calculation_table(self) -> None:
        """The table draws a line for the limit of its result. An unknown limit has no line, so there is a warning."""
        ends = {"low": 1, "high": 9, "basis": "Table 1", "kind": "assumption"}
        points = [point(name, value, range=ends) for name, value in (("build", 6), ("run", 4), ("gain", 2))]
        drivers = [{"point": ref(p["id"]), "label": f"Driver {p['id']}", "basis": "Table 1"} for p in points]
        points += [derived("years", 5, "years", "(build + run) / gain"), point("limit", 6, "years")]
        known, unknown = ({"threshold": {"label": "Limit", "point": ref(name)}} for name in ("limit", None))
        warning = "[WARN] B-13 slide 1 the limit in result.threshold is not known"
        for limit, texts in ((known, []), (unknown, [warning]), ({}, [])):
            with self.subTest(limit):
                result = {"point": ref("years"), "label": "Time", **limit}
                body = {"kind": "model", "drivers": drivers, "result": result}
                self.assert_reports(deck(body, points), *texts, rule=" B-13 ")

    def test_driver_that_the_formula_does_not_read(self) -> None:
        """The list of inputs does not make it a driver: another value of it gives the same result."""
        names = ("build", "run", "gain")
        failure = "[FAIL] B-13 slide 1 driver run is not an input of years's calc"
        cases: list[tuple[str, float, str, float, list[str]]] = [
            ("(build + run) / gain", 5, "build + run", 10, []),
            ("build / gain", 3, "build + run", 10, [failure]),
            ("cost / gain", 5, "build + run", 10, []),
            ("cost / gain", 3, "build * 1", 6, [failure]),
            ("all-run / gain", 2, "build + run", 10, [failure.replace("run", "build"), failure]),
            ("all\u2212run / gain", 2, "build + run", 10, [failure.replace("run", "build"), failure]),
        ]
        for calc, value, cost, total, texts in cases:
            with self.subTest(calc, cost=cost):
                points = [point(name, number) for name, number in zip((*names, "all-run"), (6, 4, 2, 4))]
                drivers = [{"point": ref(name), "label": f"Driver {name}", "basis": "Table 1"} for name in names]
                points += [derived("years", value, "years", calc, derived_from=[*names, "cost", "all-run"])]
                points += [derived("cost", total, "$M", cost, derived_from=["build", "run"])]
                body = {"kind": "model", "drivers": drivers, "result": {"point": ref("years"), "label": "Time"}}
                self.assert_reports(deck(body, points), *texts, rule="is not an input")

    def test_assumed_value(self) -> None:
        """A value that the team assumes has a reason and no formula, and the user or the team is its source."""
        calc = "guess is an estimate without calc"
        cases: list[tuple[dict[str, Any], list[str]]] = [
            ({}, []),
            ({"source_id": "s1"}, []),
            ({"source_id": "s1", "excerpt": "We assume sales of $3M"}, []),
            ({"source_id": "s1", "excerpt": "We assume sales of $2M"}, ["guess = 3 $M is not in its excerpt"]),
            ({"source_id": "s1", "locator": ""}, ["have neither excerpt nor locator (guess)"]),
            ({"assumptions": []}, ["guess is derived but lists no inputs", calc, "guess is an estimate without assum"]),
            ({"estimate": False}, ["guess is derived but lists no inputs", "guess is derived but has no calc"]),
            ({"derived_from": ["p00"]}, [calc]),
            ({"formula": "Area 1 + 1"}, ["guess is derived but lists no inputs", calc]),
            ({"source_id": "web"}, [calc]),
        ]
        for fields, texts in cases:
            with self.subTest(fields):
                spec = chart_deck("column", [[5, 6]])
                page = {"id": "web", "kind": "web", "name": "Report", "url": "https://example.com", "tier": "T1"}
                spec["sources"].append({**page, "accessed": "2026-01-05", "published": "2026"})
                guess = {"source_id": "s2", "estimate": True, "assumptions": ["As much as Area 1 in its first year"]}
                spec["data_points"].append(point("guess", 3, **{**guess, **fields}))
                self.assert_reports(spec, *texts)

    def test_reason_for_an_assumed_value(self) -> None:
        """The slide that shows an assumed value says why. A calculated estimate still needs its calculation there."""
        assumed = {"estimate": True, "assumptions": ["As much as the best new area"], "source_id": "s2"}
        missing, formula = "shown without their basis", "basis_line shows no calculation"
        for line, sum_too, texts in (
            ("We assume that Area 2 sells as much as the best new area", False, []),
            ("We assume $6M for Area 2, as much as the best new area", False, []),
            (None, False, [missing]),
            ("We assume $6M for Area 2, as much as the best new area", True, [formula, missing]),
            ("$5M + $6M that we assume for Area 2 = $11M", True, []),
        ):
            with self.subTest(line, sum_too=sum_too):
                spec = chart_deck("column", [[5, 6, 11] if sum_too else [5, 6]])
                points = spec["data_points"]
                points[1].update(assumed)
                if sum_too:
                    points[2] = derived("p02", 11, "$M", "p00 + p01", estimate=True, assumptions=["Area 1 stays flat"])
                if line:
                    spec["slides"][0]["basis_line"] = line
                self.assert_reports(spec, *texts)

    def test_assumed_value_beside_a_calculated_one(self) -> None:
        """The row of a calculated estimate shows its calculation. The basis_line then only says why the other row has an assumed value."""
        assumed: dict[str, Any] = {"estimate": True, "assumptions": ["As much as last year"], "source_id": "s2"}
        points = [point("base", 5), derived("plan", 10, "$M", "base * 2", estimate=True, assumptions=["Twice"])]
        points += [
            derived("half", 2.5, "$M", "base / 2", estimate=True, assumptions=["Half"]),
            point("guess", 9, **assumed),
        ]
        missing, formula = "shown without their basis", "basis_line shows no calculation"
        for shown, basis, line, texts in (
            (["plan", "guess"], "$5M x 2 = $10M", "Area 2: assumed, as much as last year", []),
            (["plan", "half", "guess"], "$5M x 2 = $10M", "Area 3: assumed, as much as last year", []),
            (["guess"], "Assumed", "As much as last year", []),
            (["plan", "guess"], "$5M x 2 = $10M", None, ["estimate(s) guess " + missing]),
            (
                ["plan", "guess"],
                None,
                "Area 2: assumed, as much as last year",
                [formula, "estimate(s) guess, plan " + missing],
            ),
            (["plan"], "$5M x 2 = $10M", "Twice as much as last year", [formula]),
        ):
            with self.subTest(shown=shown, basis=basis, line=line):
                rows: list[dict[str, Any]] = [
                    {"label": f"Area {n}", "cells": [{"point": ref(p)}]} for n, p in enumerate(shown, 1)
                ]
                if basis:
                    rows[0]["basis"] = basis
                spec = deck({"kind": "table", "table_type": "comparison", "columns": ["Sales"], "rows": rows}, points)
                if line:
                    spec["slides"][0]["basis_line"] = line
                self.assert_reports(spec, *texts, rule="B-08")

    def test_formula_that_only_gives_the_wanted_number(self) -> None:
        """An input changes the result, and a text says what a number such as 0.8008 is. Areas 1 and 2 have equal sales."""
        idle, unknown = "the result of its calc does not change with", "total: no text says what the"
        cases: list[tuple[str, float, dict[str, Any], list[str]]] = [
            ("p00 - p00 + 30", 30, {}, [f"{idle} p00;"]),
            ("p00 / p00 + p01 / p01", 2, {}, [f"{idle} p00, p01;"]),
            ("p02 * 2 + p00 - p00", 14, {}, [f"{idle} p00;"]),
            ("30", 30, {"derived_from": ["p00"]}, ["total: its calc reads no data point"]),
            ("(p01 - p00) * p02", 0, {}, []),
            ("p02 * 1000000000 - p00", 6999999995, {}, []),
            ("(1 - p00) ^ (p02 / 3) * 0 + p02", 7, {}, [f"{idle} p00;"]),
            ("2 ^ (p02 * 1000) / 2 ^ (p02 * 1000) * p00", 5, {}, []),
            ("p00 * 0.8008", 4.004, {"formula": "about 80% of Area 1"}, [f"{unknown} 0.8008 in its calc is"]),
            ("p00 * 0.8008", 4.004, {"formula": "Area 1 x 0.8008 km per unit"}, []),
            ("p00 * 0.8008", 4.004, {"formula": "Area 1", "assumptions": ["80.08% of the sales"]}, []),
            ("p00 * 0.8", 4, {"formula": "80% of Area 1"}, []),
            ("p00 * 1460", 7300, {"formula": "4 ports, each day of a year"}, []),
            ("p00 * (2026 - 2019)", 35, {"formula": "Area 1 x years"}, []),
        ]
        for calc, value, fields, texts in cases:
            with self.subTest(calc, **fields):
                spec = chart_deck("column", [[5, 5, 7]])
                spec["data_points"].append(derived("total", value, "$M", calc, **fields))
                self.assert_reports(spec, *texts)

    def test_label_that_reads_like_an_estimate(self) -> None:
        """What people say that they would do is an answer in a survey, not an estimate of the team."""
        warning = "reads like an estimate; set estimate: true"
        for label, texts in (
            ("Members who say they would buy more", []),
            ("Members who said that they would buy more", []),
            ("Saying our prices would matter, share of all members", []),
            ("Members who would buy more", [warning]),
            ("Members who say the forecast would hold", [warning]),
            ("Sales that members say they would add, forecast for 2027", [warning]),
            ("Members who say no, and sales that would be lost", [warning]),
            ("Potential sales", [warning]),
        ):
            with self.subTest(label):
                spec = chart_deck("column", [[5, 6]])
                spec["data_points"].append(derived("total", 30, "$M", "p00 * p01", label=label))
                self.assert_reports(spec, *texts)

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
