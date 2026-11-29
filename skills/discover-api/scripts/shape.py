"""Print the structure of a JSON document: field paths, types, lengths, and
how many items carry each field. Never a value.

Field names are printed as they are. A site can use a name, a date, or an
ID as a field name, so read the output before it goes into a tracked file.
A string becomes its length, a list its item count, and a field that
only some items have shows as ``present n/m``.

Usage:
    python scripts/shape.py FILE [--root PATH]
    <command> | python scripts/shape.py

``--root`` is a dotted path to a part of the document, for example
``data.items`` or ``results.0``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def kind_of(value: object) -> str:
    """The JSON type name of a value.

    >>> [kind_of(v) for v in (None, True, 1, 1.5, "a", [], {})]
    ['null', 'bool', 'number', 'number', 'str', 'array', 'object']
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, str):
        return "str"
    return "number"


def note(table: dict[str, dict[str, Any]], path: str, value: object) -> None:
    """Add one value to the entry of ``path``: its type and its length."""
    entry = table.setdefault(path, {"kinds": set(), "count": 0, "min": None, "max": None})
    entry["kinds"].add(kind_of(value))
    entry["count"] += 1
    if isinstance(value, (str, list, dict)):
        size = len(value)
        entry["min"] = size if entry["min"] is None else min(entry["min"], size)
        entry["max"] = size if entry["max"] is None else max(entry["max"], size)


def walk(node: object, path: str, table: dict[str, dict[str, Any]], depth: int, max_depth: int) -> None:
    """Note every value under ``node``. List items share the path ``a[]``."""
    if depth > max_depth:
        return
    if isinstance(node, list):
        children = [(path + "[]", item) for item in node]
    elif isinstance(node, dict):
        children = [(f"{path}.{k}" if path else k, v) for k, v in node.items()]
    else:
        return
    for child, value in children:
        note(table, child, value)
        walk(value, child, table, depth + 1, max_depth)


def descend(document: Any, root: str) -> Any:
    """The part of ``document`` at a dotted path; a number is a list index.

    >>> descend({"a": [{"b": 1}, {"b": 2}]}, "a.1.b")
    2
    >>> descend({"2026": {"id": 7}}, "2026.id")
    7
    """
    for step in root.split("."):
        document = document[int(step)] if isinstance(document, list) else document[step]
    return document


def render(document: object, max_depth: int = 8) -> list[str]:
    """One line per path: types, length span, and coverage when a field is
    missing from some items. The first line is the document itself.

    >>> doc = {"items": [{"id": 1, "name": "ab"}, {"id": 2}], "next": None}
    >>> print("\\n".join(render(doc)))
    (root) | object len 2
    items | array len 2
    items[] | object len 1-2
    items[].id | number
    items[].name | str len 2 present 1/2
    next | null
    >>> render([{"a.b": 1}, {"a.b": 2}])[2]
    '[].a.b | number'
    >>> render([1, "abc"])
    ['(root) | array len 2', '[] | number/str len 3']
    >>> render(None)
    ['(root) | null']
    """
    table: dict[str, dict[str, Any]] = {}
    walk(document, "", table, 0, max_depth)
    counts = {path: entry["count"] for path, entry in table.items()}
    counts[""] = 1
    size = f" len {len(document)}" if isinstance(document, (str, list, dict)) else ""
    lines = [f"(root) | {kind_of(document)}{size}"]
    for path in sorted(table):
        entry = table[path]
        parent = path.rsplit(".", 1)[0] if "." in path else ""
        total = counts.get(parent, entry["count"])
        span = ""
        if entry["min"] is not None:
            low, high = entry["min"], entry["max"]
            span = f" len {low}" if low == high else f" len {low}-{high}"
        coverage = ""
        if not path.endswith("[]") and entry["count"] != total:
            coverage = f" present {entry['count']}/{total}"
        kinds = "/".join(sorted(entry["kinds"]))
        lines.append(f"{path} | {kinds}{span}{coverage}")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file", nargs="?", help="JSON file; default stdin")
    parser.add_argument("--root", default="", help="dotted path to print")
    args = parser.parse_args(argv)
    text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
    document = json.loads(text)
    if args.root:
        document = descend(document, args.root)
    print("\n".join(render(document)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
