"""Small made-up specs for the tests of the hire-your-mck scripts, and functions that run the scripts on them.

The company, the numbers, and the sources are invented.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import runpy
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "writing" / "hire-your-mck" / "scripts"
CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SLIDE = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def point(name: str, value: float | None, unit: str = "$M", **fields: Any) -> dict[str, Any]:
    """A data point that comes from the export of the user."""
    source = {"source_id": "s1", "locator": "Table 1"}
    return {"id": name, "slide_id": "1", "label": f"Sales {name}", "value": value, "unit": unit, **source, **fields}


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


def run(script: str, spec: dict[str, Any], folder: str, *options: str) -> str:
    """Run a script on the spec and give what it prints. The spec is ``deck.json`` in the folder."""
    path = Path(folder, "deck.json")
    path.write_text(json.dumps(spec), encoding="ascii")
    printed = io.StringIO()
    arguments = mock.patch("sys.argv", [script, str(path), *options])
    with arguments, contextlib.redirect_stdout(printed), contextlib.suppress(SystemExit):
        runpy.run_path(str(SCRIPTS / script), run_name="__main__")
    return printed.getvalue()


class Rendered(NamedTuple):
    """What the tests read from the files of render.py: the first slide, and the charts of the deck."""

    printed: str
    slide: ET.Element
    charts: list[ET.Element]

    def texts(self) -> list[str]:
        """The text of each shape on the slide."""
        return [_text(body) for body in self.slide.iter(SLIDE + "txBody")]

    def labels(self) -> list[list[str]]:
        """The value labels of each series of the first chart."""
        return [
            [_text(label) for label in series.iter(CHART + "dLbl")] for series in self.charts[0].iter(CHART + "ser")
        ]


def render(spec: dict[str, Any]) -> Rendered:
    with tempfile.TemporaryDirectory() as folder:
        printed = run("render.py", spec, folder, "--out", folder)
        with zipfile.ZipFile(Path(folder, "deck.pptx")) as pptx:
            names = sorted(n for n in pptx.namelist() if re.fullmatch(r"ppt/charts/chart\w*\.xml", n))
            charts = [ET.fromstring(pptx.read(name)) for name in names]
            return Rendered(printed, ET.fromstring(pptx.read("ppt/slides/slide1.xml")), charts)


def _text(node: ET.Element) -> str:
    return "".join(t.text or "" for t in node.iter(DRAWING + "t"))
