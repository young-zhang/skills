"""Small made-up specs for the tests of the consulting-deck scripts, and functions that run the scripts on them.

The company, the numbers, and the sources are invented.
"""

from __future__ import annotations

import contextlib
import functools
import io
import json
import re
import runpy
import tempfile
import warnings
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple, Optional
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "writing" / "consulting-deck" / "scripts"
CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SLIDE = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

Rows = Sequence[Sequence[Optional[float]]]  # for each series, the value in each category


def point(name: str, value: float | None, unit: str = "$M", **fields: Any) -> dict[str, Any]:
    """A data point that comes from the export of the user."""
    source = {"source_id": "s1", "locator": "Table 1"}
    return {"id": name, "slide_id": "1", "label": f"Sales {name}", "value": value, "unit": unit, **source, **fields}


def derived(name: str, value: float, unit: str, calc: str, **fields: Any) -> dict[str, Any]:
    """A data point that ``calc`` calculates from other data points."""
    own: dict[str, Any] = {"source_id": "s2", "derived_from": sorted(set(re.findall(r"[a-z]\w*", calc)))}
    return point(name, value, unit, **{**own, "formula": calc, "calc": calc, **fields})


def ref(name: str | None) -> dict[str, Any]:
    """A value on a slide: the id of a data point, or None for a value that is not known."""
    return {"data_ref": name} if name else {"placeholder": True, "label": "needed"}


def chart(kind: str, series: dict[str, list[str | None]], **fields: Any) -> dict[str, Any]:
    """The body of a chart slide. The categories are Area 1, Area 2, and so on."""
    count = max(map(len, series.values()))
    rows = [{"name": name, "points": [ref(p) for p in points]} for name, points in series.items()]
    names = [f"Area {i + 1}" for i in range(count)]
    return {"kind": "chart", "chart_type": kind, "categories": names, "series": rows, "sort": "none", **fields}


def deck(body: dict[str, Any], points: list[dict[str, Any]], **slide: Any) -> dict[str, Any]:
    """A spec with one slide."""
    page = {
        "id": "1",
        "role": "content",
        "status": "filled",
        "message_type": "item",
        "section_id": "e1",
        "archetype": "bar-ranking",
        "lead_message": {"text": "Sales rise in every area", "numbers": [], "highlights": []},
        "unit_line": "**Sales**, $M",
        "body": body,
        **slide,
    }
    summary = [{"id": "e1", "text": "Sales rise", "supports": ["1"]}]
    return {
        "spec_version": "0.1",
        "mode": "single_slide",
        "meta": {"title": "Sales", "language": "en-US"},
        "inputs": [{"id": "in1", "kind": "file", "label": "Export"}],
        "storyline": {"governing_thought": "Sales rise", "exec_summary": summary},
        "sections": [{"id": "e1", "title": "Sales", "exec_item_id": "e1"}],
        "slides": [page],
        "data_points": points,
        "sources": [
            {"id": "s1", "kind": "user_provided", "name": "Export", "input_id": "in1"},
            {"id": "s2", "kind": "derived", "name": "Own calculation"},
        ],
    }


def chart_deck(kind: str, rows: Rows, limit: float | None = None, **fields: Any) -> dict[str, Any]:
    """A spec with one chart. None in ``rows`` is a value that is not known. ``limit`` is the value of a benchmark.

    The data points are p00, p01, and so on: the number of the series, then the number of the category.
    """
    points, series = [], {}
    for i, row in enumerate(rows):
        series[f"Layer {i + 1}"] = [None if value is None else f"p{i}{j}" for j, value in enumerate(row)]
        points += [point(f"p{i}{j}", value) for j, value in enumerate(row) if value is not None]
    if limit is not None:
        points.append(point("limit", limit))
        fields["benchmark"] = {"label": "Limit", "point": ref("limit")}
    body = chart(kind, series, **fields)
    if '"placeholder"' in json.dumps(body):
        return deck(body, points, status="drafted", sticker="ILLUSTRATIVE \u2014 DATA NEEDED")
    return deck(body, points)


def run(script: str, spec: dict[str, Any], folder: str, *options: str) -> tuple[object, str]:
    """Run a script on the spec and give its exit code and what it prints. The spec is ``deck.json`` in the folder.

    The scripts open text files with no encoding, because the skill runs them with ``python -X utf8``. The ``open``
    that a script gets here reads and writes UTF-8 in the same way.
    """
    path = Path(folder, "deck.json")
    path.write_text(json.dumps(spec), encoding="ascii")
    printed = io.StringIO()
    arguments = mock.patch("sys.argv", [script, str(path), *options])
    utf8 = {"open": functools.partial(open, encoding="utf-8")}
    with arguments, contextlib.redirect_stdout(printed), warnings.catch_warnings():
        warnings.simplefilter("ignore", ResourceWarning)  # the scripts do not close each file that they read
        try:
            runpy.run_path(str(SCRIPTS / script), init_globals=utf8, run_name="__main__")
        except SystemExit as stop:
            return stop.code or 0, printed.getvalue()
    return 0, printed.getvalue()


def check(spec: dict[str, Any], valid: bool = True) -> list[str]:
    """What check.py reports, without the warnings that a slide has little text (A-12). It stops with 1 after a failure.

    ``valid`` says that the spec fits the schema. For any other spec, check.py reports nothing else.
    """
    with tempfile.TemporaryDirectory() as folder:
        code, printed = run("check.py", spec, folder)
    assert code == int("[FAIL]" in printed), f"check.py stopped with {code} and printed {printed}"
    assert valid != ("fits the schema" in printed), printed
    lines = printed.splitlines()
    return [" ".join(line.split()) for line in lines if line.startswith(("[FAIL]", "[WARN]")) and " A-12 " not in line]


class Rendered(NamedTuple):
    """What the tests read from the files of render.py: the first slide, the charts of the deck, and the workbook.

    ``chart_books`` has the file with the data of each chart, which PowerPoint opens when someone edits the data.
    """

    printed: str
    slide: ET.Element
    charts: list[ET.Element]
    book: Any
    chart_books: list[bytes]

    def texts(self) -> list[str]:
        """The text of each shape on the slide."""
        return [_text(body) for body in self.slide.iter(SLIDE + "txBody")]

    def labels(self) -> list[list[str]]:
        """The value labels of each series of the first chart."""
        return [
            [_text(label) for label in series.iter(CHART + "dLbl")] for series in self.charts[0].iter(CHART + "ser")
        ]

    def chart_cells(self) -> list[Any]:
        """The cells with the data of the first chart."""
        import openpyxl

        sheet = openpyxl.load_workbook(io.BytesIO(self.chart_books[0])).worksheets[0]
        return [cell for row in sheet.iter_rows() for cell in row if cell.value is not None]


def render(spec: dict[str, Any]) -> Rendered:
    import openpyxl  # here, because the tests of the other scripts run without this package

    with tempfile.TemporaryDirectory() as folder:
        code, printed = run("render.py", spec, folder, "--out", folder)
        assert code == 0, f"render.py stopped with {code} and printed {printed}"
        book = openpyxl.load_workbook(Path(folder, "deck-sources.xlsx"))
        with zipfile.ZipFile(Path(folder, "deck.pptx")) as pptx:
            names = sorted(n for n in pptx.namelist() if re.fullmatch(r"ppt/charts/chart\w*\.xml", n))
            charts = [ET.fromstring(pptx.read(name)) for name in names]
            data = [pptx.read(name) for name in sorted(pptx.namelist()) if name.startswith("ppt/embeddings/")]
            return Rendered(printed, ET.fromstring(pptx.read("ppt/slides/slide1.xml")), charts, book, data)


def _text(node: ET.Element) -> str:
    return "".join(t.text or "" for t in node.iter(DRAWING + "t"))
