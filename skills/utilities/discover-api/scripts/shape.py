"""Print the structure of a JSON document: field paths, types, lengths, and
how many items carry each field. Never a value.

Field names are printed as they are. A site can use a name, a date, or an
ID as a field name, so read the output before it goes into a tracked file.
A string becomes its length, a list its item count, and a field that
only some items have shows as ``present n/m``.

Usage:
    python scripts/shape.py FILE [--root PATH] [--depth N]
    <command> | python scripts/shape.py

``--root`` is a dotted path to a part of the document, for example
``data.items`` or ``results.0``. ``--depth`` is the number of levels of
field names to print, counted from the root or from the ``--root`` part.
The default is 3. A list adds no level: ``items[].id`` has 2 levels. One
last line gives the number of deeper fields that are not printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DEPTH = 3  # the default number of levels of field names to print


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


def note(table: dict[str, dict[str, Any]], path: str, value: object, level: int) -> None:
    """Add one value to the entry of ``path``: its type, its length, and the
    number of field names that lead to it."""
    entry = table.setdefault(path, {"kinds": set(), "count": 0, "min": None, "max": None, "level": level})
    entry["level"] = min(entry["level"], level)
    entry["kinds"].add(kind_of(value))
    entry["count"] += 1
    if isinstance(value, (str, list, dict)):
        size = len(value)
        entry["min"] = size if entry["min"] is None else min(entry["min"], size)
        entry["max"] = size if entry["max"] is None else max(entry["max"], size)


def walk(node: object, path: str, table: dict[str, dict[str, Any]], level: int) -> None:
    """Note every value under ``node``. List items share the path ``a[]``.
    ``level`` is the number of field names in ``path``: a key of an object
    adds one level, and an item of a list adds none. The function does not
    call itself, so a document can have any number of nested levels."""
    todo = [(node, path, level)]
    while todo:
        node, path, level = todo.pop()
        if isinstance(node, list):
            children = [(path + "[]", item, level) for item in node]
        elif isinstance(node, dict):
            children = [(f"{path}.{k}" if path else k, v, level + 1) for k, v in node.items()]
        else:
            continue
        for child, value, child_level in children:
            note(table, child, value, child_level)
            todo.append((value, child, child_level))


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


def render(document: object, depth: int = DEPTH) -> list[str]:
    """One line per path: types, length span, and coverage when a field is
    missing from some items. The first line is the document itself. A path
    with more than ``depth`` field names is not listed; one last line gives
    the number of such paths.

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
    >>> render({"a": {"b": [{"c": 1, "d": 2}]}}, depth=2)[-2:]
    ['a.b[] | object len 2', 'not shown: 2 fields deeper than 2 levels (--depth N shows more levels)']
    >>> render({"a": {"b": 1}}, depth=1)[-1]
    'not shown: 1 field deeper than 1 level (--depth N shows more levels)'
    """
    table: dict[str, dict[str, Any]] = {}
    walk(document, "", table, 0)
    counts = {path: entry["count"] for path, entry in table.items()}
    counts[""] = 1
    size = f" len {len(document)}" if isinstance(document, (str, list, dict)) else ""
    lines = [f"(root) | {kind_of(document)}{size}"]
    hidden = 0
    for path in sorted(table):
        entry = table[path]
        if entry["level"] > depth:
            hidden += not path.endswith("[]")  # the items of a list are not a field of their own
            continue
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
    if hidden:
        fields = "field" if hidden == 1 else "fields"
        levels = "level" if depth == 1 else "levels"
        lines.append(f"not shown: {hidden} {fields} deeper than {depth} {levels} (--depth N shows more levels)")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file", nargs="?", help="JSON file; default stdin")
    parser.add_argument("--root", default="", help="dotted path to print")
    parser.add_argument("--depth", type=int, default=DEPTH, metavar="N", help="levels of field names to print")
    args = parser.parse_args(argv)
    text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
    document = json.loads(text)
    if args.root:
        document = descend(document, args.root)
    print("\n".join(render(document, args.depth)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
