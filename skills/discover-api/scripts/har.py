"""Read a HAR file that the user exported from the browser developer tools,
and write the request file for ``replay.py``.

Usage:
    python scripts/har.py HAR --a ID [--b ID] [--out FILE]

``ID`` is the number of a request in the output of ``pick.py HAR``. ``--a``
is the request that the page sent for the first input, and ``--b`` the
request for the second input. The request file gets each request with its
header values and its body, and the answer that the browser got. It holds
the login values of the browser session, so it must be in a run directory
that ``workdir.py start`` created. The default is
``.discover-api/request.json``.

The output of this script has names only, never a value.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import workdir

# Headers of the browser that the Python client must set itself, and the
# headers that ask for "not changed" in place of the data.
DROPPED_HEADERS = {
    "accept-encoding",
    "connection",
    "content-length",
    "host",
    "if-modified-since",
    "if-none-match",
}
FORM_NAME = re.compile(r"[\w.\[\]-]{1,64}")
MAX_NAMES = 40
# A string or a comment of a GraphQL document, and the start of an operation.
GRAPHQL_SKIPPED = re.compile(r'"""(?:\\"""|[\s\S])*?"""|"(?:\\.|[^"\\\n])*"|#[^\n\r]*')
GRAPHQL_OPERATION = re.compile(r"(?<![$@\w])(query|mutation|subscription)\b\s*([A-Za-z_]\w*)?")


def checked(document: Any) -> dict[str, Any]:
    """``document``, if it has the structure of a HAR file."""
    log = document.get("log") if isinstance(document, dict) else None
    if not isinstance(log, dict) or not isinstance(log.get("entries"), list):
        raise workdir.RefusalError("not a HAR file: no log.entries")
    result: dict[str, Any] = document
    return result


def load(path: Path) -> dict[str, Any]:
    """The HAR document in ``path``."""
    return checked(json.loads(path.read_text(encoding="utf-8-sig")))


def leaf_names(node: object, prefix: str = "", depth: int = 0) -> list[str]:
    """The dotted paths of the values in a JSON document, three levels deep.
    A list shows as ``[]`` and gives the paths of its first item.

    >>> leaf_names({"query": "q", "variables": {"year": 1, "tags": [{"id": 2}]}, "empty": {}})
    ['query', 'variables.year', 'variables.tags[]', 'empty']
    """
    if depth < 3 and isinstance(node, dict) and node:
        names: list[str] = []
        for key, value in node.items():
            names += leaf_names(value, f"{prefix}.{key}" if prefix else str(key), depth + 1)
        return names
    if depth < 3 and isinstance(node, list) and node:
        return leaf_names(node[0], prefix + "[]", depth + 1)
    return [prefix] if prefix else []


def body_names(text: str | None) -> list[str]:
    """The field names of a request body: the paths of a JSON body, or the
    names of a form body. Empty for any other text.

    >>> body_names('{"year": 2024, "filter": {"status": "final"}}')
    ['year', 'filter.status']
    >>> body_names("year=2024&page=2")
    ['year', 'page']
    >>> body_names("some text with a name in it")
    []
    """
    if not text:
        return []
    try:
        return leaf_names(json.loads(text))[:MAX_NAMES]
    except ValueError:
        names = [name for name, _ in parse_qsl(text, keep_blank_values=True)]
        is_form = "=" in text and all(FORM_NAME.fullmatch(name) for name in names)
        return names[:MAX_NAMES] if is_form else []


def graphql(fields: object) -> tuple[str, bool]:
    """The operation name of a GraphQL request, and whether the request is a
    mutation, which changes data. ``fields`` has the ``query`` document and
    optionally the ``operationName``. A document can hold several operations;
    without a name that selects one, a mutation anywhere in it counts.

    >>> graphql({"operationName": "Results", "query": "query Results { a }"})
    ('Results', False)
    >>> graphql({"query": "# list\\nmutation Send($query: String) { send }"})
    ('Send', True)
    >>> both = "query Read { items } mutation Send { send }"
    >>> graphql({"query": both, "operationName": "Read"}), graphql({"query": both})
    (('Read', False), ('', True))
    >>> graphql({"query": '{ item(note: "mutation") { id } }'}), graphql({"year": 2024})
    (('', False), ('', False))
    """
    if not isinstance(fields, dict) or not isinstance(fields.get("query"), str):
        return "", False
    top, depth = [], 0
    for char in GRAPHQL_SKIPPED.sub(" ", fields["query"]):
        # A brace becomes a space, so that the words before and after a
        # selection set stay two words.
        if char == "{":
            depth += 1
            top.append(" ")
        elif char == "}":
            depth = max(depth - 1, 0)
            top.append(" ")
        elif depth == 0:
            top.append(char)
    operations = GRAPHQL_OPERATION.findall("".join(top))
    name = fields.get("operationName")
    name = name if isinstance(name, str) else ""
    selected = [kind for kind, own_name in operations if name and own_name == name]
    if not name and len(operations) == 1:
        name = operations[0][1]
    return name, "mutation" in (selected or [kind for kind, _ in operations])


def is_graphql_document(text: str) -> bool:
    """Whether a text body is a GraphQL document itself: after spaces,
    commas, a byte order mark, and comments, it starts with an operation, a
    fragment, or a selection set.

    >>> is_graphql_document("# list\\r, mutation Send { send }"), is_graphql_document("{ items }")
    (True, True)
    >>> is_graphql_document("q=BRCA+mutation"), is_graphql_document("#" * 5000)
    (False, False)
    """
    rest = text
    while True:
        rest = rest.lstrip(" \t\r\n,\ufeff")
        if not rest.startswith("#"):
            return bool(re.match(r"(?:query|mutation|subscription|fragment)\b|\{", rest))
        rest = re.sub(r"\A#[^\n\r]*", "", rest)


def multipart_operations(text: str) -> str | None:
    """The content of the field ``operations`` of a multipart body, or None
    when the body has no such field. A request with a file upload has the
    GraphQL request there, as JSON.

    >>> multipart_operations('--x\\r\\nContent-Disposition: form-data; name="operations"\\r\\n\\r\\n{"a": 1}\\r\\n--x--')
    '{"a": 1}'
    >>> multipart_operations("year=2024") is None, multipart_operations('name="operations"' + "\\r\\nx" * 5000)
    (True, '')
    """
    start = text.find('name="operations"')
    if start < 0:
        return None
    blank = re.search(r"\r?\n\r?\n", text[start:])
    if not blank:
        return ""
    content = text[start + blank.end() :]
    end = content.find("\n--")
    return (content if end < 0 else content[:end]).rstrip("\r")


def operation_of(text: str | None, query: str = "") -> tuple[str, bool]:
    """``graphql`` for a request, in each form that a GraphQL request can
    have: a JSON body, a JSON list of several requests, a form body with a
    ``query`` field, a body that is the document itself, and the query string
    of the address. The result is the first operation name that one of them
    gives, and whether one of them is a mutation. A request for a file upload
    has the GraphQL request in a field ``operations``; when that field cannot
    be read as JSON, it counts as a mutation. A wrong "yes" only stops a
    replay, and a wrong "no" could change data.

    >>> operation_of('{"query": "mutation { send }"}')
    ('', True)
    >>> operation_of('[{"query": "{ a }"}, {"query": "mutation Send { send }"}]')
    ('Send', True)
    >>> operation_of("mutation Delete { deleteAll }"), operation_of("query=mutation+Send+%7B+send+%7D")
    (('Delete', True), ('Send', True))
    >>> operation_of('{"operationName": "Send", "query": "query Read{items}mutation Send{send}"}')
    ('Send', True)
    >>> carriage_return = json.dumps({"query": "# note\\rmutation Delete { all }"})
    >>> operation_of(carriage_return), operation_of("\\ufeff,mutation Delete { all }")
    (('Delete', True), ('Delete', True))
    >>> upload = '--x\\r\\nContent-Disposition: form-data; name="operations"\\r\\n\\r\\n{"query": "mutation Up { up }"}\\r\\n--x--'
    >>> operation_of(upload), operation_of("q=BRCA+mutation&page=2")
    (('Up', True), ('', False))
    >>> operation_of(None, "operationName=Results&query=query+Results+%7B+a+%7D")
    ('Results', False)
    >>> operation_of("year=2024", "year=2024")
    ('', False)
    """
    candidates: list[object] = []

    def add_json(source: str) -> None:
        parsed = json.loads(source)
        candidates.extend(parsed if isinstance(parsed, list) else [parsed])

    if text:
        try:
            add_json(text)
        except ValueError:
            form = dict(parse_qsl(text))
            candidates.append(form)
            if is_graphql_document(text):
                candidates.append({"query": text})
            # A request with a file upload has the GraphQL request as JSON in
            # the field "operations" of a form or of a multipart body.
            for operations in (form.get("operations"), multipart_operations(text)):
                if operations is None:
                    continue
                try:
                    add_json(operations)
                except ValueError:
                    candidates.append({"query": "mutation"})  # cannot be checked, so it counts as one
    candidates.append(dict(parse_qsl(query)))
    found = [graphql(candidate) for candidate in candidates]
    return next((name for name, _ in found if name), ""), any(mutation for _, mutation in found)


def media_type(value: object) -> str:
    """The media type of a Content-Type value, without its parameters, or an
    empty string when the value does not have the form of a media type. A
    script prints only this part, because a parameter can hold any text.

    >>> media_type("Application/JSON; charset=utf-8"), media_type("made-up value"), media_type(None)
    ('application/json', '', '')
    """
    head = str(value or "").split(";")[0].strip().lower()
    return head if re.fullmatch(r"[\w.+-]+/[\w.+-]+", head) else ""


def top_shape(text: str) -> str:
    """The top-level structure of an answer: field names, and the length of
    each list. Never a value.

    >>> top_shape('{"items": [1, 2], "total": 2}')
    'items[2],total'
    >>> top_shape("[1, 2, 3]"), top_shape("<html>"), top_shape('"word"')
    ('array 3', 'text 6', 'value')
    """
    try:
        parsed = json.loads(text)
    except ValueError:
        return f"text {len(text)}"
    if isinstance(parsed, list):
        return f"array {len(parsed)}"
    if not isinstance(parsed, dict):
        return "value"
    return ",".join(
        f"{name}[{len(value)}]" if isinstance(value, list) else name for name, value in list(parsed.items())[:20]
    )


def answer(entry: dict[str, Any]) -> tuple[str, str | None]:
    """The state and the text of the answer that the browser got. The state
    is ``present``, ``empty``, ``missing`` (the HAR has no text for it), or
    ``unreadable`` (not text)."""
    content = (entry.get("response") or {}).get("content") or {}
    text = content.get("text")
    if not isinstance(text, str):
        return ("missing" if content.get("size") else "empty"), None
    if content.get("encoding") == "base64":
        try:
            text = base64.b64decode(text).decode("utf-8")
        except ValueError:
            return "unreadable", None
    return ("present" if text else "empty"), text


def post_text(request: dict[str, Any]) -> tuple[str, str | None]:
    """The state and the text of a request body. The state is ``none``,
    ``exact``, or ``changed`` (the HAR has the body only as parsed fields, or
    only its size, so the same bytes cannot be sent again)."""
    post = request.get("postData")
    if not isinstance(post, dict):
        size = request.get("bodySize")
        return ("changed" if isinstance(size, int) and size > 0 else "none"), None
    text = post.get("text")
    return ("exact", text) if isinstance(text, str) else ("changed", None)


def header_pairs(request: dict[str, Any]) -> list[list[str]]:
    """The request headers as name and value pairs, names in lowercase,
    without the HTTP/2 pseudo-headers such as ``:path``."""
    pairs = []
    for header in request.get("headers") or []:
        name = str(header.get("name", "")).lower()
        if name and not name.startswith(":"):
            pairs.append([name, str(header.get("value", ""))])
    return pairs


def rows(document: dict[str, Any]) -> dict[str, Any]:
    """One row with names only for each request in the HAR, in the format
    that ``pick.py`` reads."""
    out = []
    for index, entry in enumerate(document["log"]["entries"]):
        request = entry.get("request") or {}
        response = entry.get("response") or {}
        split = urlsplit(str(request.get("url", "")))
        names = [name for name, _ in header_pairs(request)]
        body_state, body = post_text(request)
        operation, mutation = operation_of(body, split.query)
        state, text = answer(entry)
        content = response.get("content") or {}
        size = content.get("size")
        status = response.get("status")
        out.append(
            {
                "id": index,
                "label": "",
                "method": str(request.get("method", "")).upper(),
                "url": f"{split.scheme}://{split.netloc.rpartition('@')[2]}{split.path}",
                "query": [name for name, _ in parse_qsl(split.query, keep_blank_values=True)],
                "headers": names,
                "body": body_names(body),
                "bodyState": body_state,
                "operation": operation,
                "mutation": mutation,
                "status": status if isinstance(status, int) else None,
                "type": media_type(content.get("mimeType")),
                "size": len(text) if text is not None else max(size if isinstance(size, int) else 0, 0),
                "response": state,
                "shape": top_shape(text) if text else "",
                "cookies": "sent" if "cookie" in names else "unknown",
            }
        )
    return {"source": "har", "capture": "", "rows": out}


def request_of(document: dict[str, Any], index: int, label: str) -> dict[str, Any]:
    """Request ``index`` of the HAR with its values, for the request file."""
    entries = document["log"]["entries"]
    if not 0 <= index < len(entries):
        raise workdir.RefusalError(f"no request {index} in the HAR")
    entry = entries[index]
    request = entry.get("request") or {}
    body_state, body = post_text(request)
    if body_state == "changed":
        raise workdir.RefusalError(f"request {index}: the HAR does not hold the request body as text")
    state, text = answer(entry)
    content = (entry.get("response") or {}).get("content") or {}
    return {
        "label": label,
        "method": str(request.get("method", "")).upper(),
        "url": str(request.get("url", "")),
        "headers": [pair for pair in header_pairs(request) if pair[0] not in DROPPED_HEADERS],
        "body": body,
        "observed": {
            "status": (entry.get("response") or {}).get("status"),
            "type": media_type(content.get("mimeType")),
            "state": state,
            "body": text,
        },
    }


def write_private(path: Path, text: str) -> None:
    """Write a new file that only the user can read. Fails when the file
    exists, so a file of another run is never replaced."""
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(text)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("har", type=Path, help="HAR file")
    parser.add_argument("--a", type=int, required=True, metavar="ID", help="request for the first input")
    parser.add_argument("--b", type=int, metavar="ID", help="request for the second input")
    parser.add_argument("--out", type=Path, default=Path(workdir.NAME) / "request.json", metavar="FILE")
    args = parser.parse_args(argv)
    # An error message can quote a value from the HAR, so only a RefusalError,
    # which has a fixed message, is printed. Any other error prints its type.
    try:
        out = workdir.run_file(args.out)
        document = load(args.har)
        requests = [request_of(document, args.a, "A")]
        if args.b is not None:
            requests.append(request_of(document, args.b, "B"))
        write_private(out, json.dumps({"source": "har", "requests": requests}))
    except FileExistsError:
        print(f"har: {args.out} exists; replay.py deletes it, or delete it first", file=sys.stderr)
        return 2
    except workdir.RefusalError as error:
        print(f"har: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - print only the type
        print(f"har: failed with {type(error).__name__}", file=sys.stderr)
        return 2
    print(f"wrote {args.out.as_posix()}")
    for request in requests:
        names = [name for name, _ in request["headers"]]
        cookies = "sent" if "cookie" in names else "not in the HAR"
        print(f"{request['label']}: {request['method']}, cookies {cookies}, answer {request['observed']['state']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
