"""Rank the captured requests, so that the request that loaded the wanted
data is near the top.

Usage:
    python scripts/pick.py FILE [--all]

``FILE`` is the rows file that the page hook saved, or a HAR file. The
output lists the candidates with the best first: the address without the
query values, the names of the query parameters, the headers, and the body
fields, and one line for each time the page sent the request. A request
has a number (``#12``) to give to the export step. Static files and requests
to analytics services are left out; ``--all`` lists them last. A request
with no usable answer, for example one that the page cancelled, is counted
on one line for its address; ``--all`` lists each one. A request with a
failure status, 400 or higher, is listed in each case.

A page can send one address several times with other values, for example
one request for each kind of result. For a query parameter or a body field
that does not have the same value in each request of an address, each line
ends with a mark, for example ``q~1 type~3``. The number stands for the
value: the same number is the same value. It is not a part of the value.

The output has names only, never a value. A part of a path that looks like
an ID shows as ``<id>``. Field names and the other parts of a path are
printed as they are, and a site can put a name or an ID there.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import har
import workdir

# Requests that are left out: hosts of analytics and session recording
# services, other browser extensions, and static files.
ANALYTICS_HOST = re.compile(
    r"google-analytics|googletagmanager|doubleclick|bat\.bing|hotjar|fullstory|clarity\.ms|sentry|datadoghq"
    r"|browser-intake|segment\.(io|com)|mixpanel|amplitude|posthog|newrelic|nr-data|dynatrace|quantummetric"
    r"|glassbox|telemetry\.",
    re.IGNORECASE,
)
STATIC_FILE = re.compile(r"\.(js|css|woff2?|ttf|png|jpe?g|gif|svg|ico|map)$", re.IGNORECASE)
# Path words of first-party tracking. A site can also use them for real
# data, so such a request gets a lower rank and stays in the list.
TRACKING = re.compile(
    r"/(rum|beacon|collect|telemetry|track|metrics|stats|log|logs|events?|ping|pixel)(/|$)", re.IGNORECASE
)
READ = re.compile(
    r"search|query|graphql|list|get|find|lookup|load|fetch|summary|history|results?|documents?|messages?", re.IGNORECASE
)
ID_PART = re.compile(
    r"\d{5,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,}|(?=.*\d)[\w.~%=-]{24,}|.*(@|%40).*",
    re.IGNORECASE,
)
MAX_GROUPS = 8
# The answer states of a request that is listed. ``cut`` is an answer that was
# too long for the hook to keep; it stays in the list because it shows that a
# HAR file can help. A request with another state has no usable answer, for
# example a request that the page cancelled.
LISTED = ("present", "cut")
# The two kinds of names that have marks: a row has the names in "query" and
# "body", and the marks in "queryMarks" and "bodyMarks".
SCOPES = ("query", "body")


def load_rows(path: Path) -> dict[str, Any]:
    """The rows in ``path``: a rows file of the page hook, or a HAR file."""
    document = workdir.load_object(path.read_text(encoding="utf-8-sig"))
    if "log" in document:
        return har.rows(har.checked(document))
    if not isinstance(document.get("rows"), list):
        raise workdir.RefusalError("no rows in the file: give a rows file of the page hook or a HAR file")
    result: dict[str, Any] = document
    return result


def masked(url: str) -> str:
    """The address with each path part that looks like an ID as ``<id>``.

    >>> masked("https://portal.example/api/patients/1234567/results/2024")
    'https://portal.example/api/patients/<id>/results/2024'
    >>> masked("https://a.example/u/pat%40mail.example/3f2a9c1e-0b7d-4c55-9a10-1f2e3d4c5b6a")
    'https://a.example/u/<id>/<id>'
    """
    split = urlsplit(url)
    parts = ["<id>" if ID_PART.fullmatch(part) else part for part in split.path.split("/")]
    return f"{split.scheme}://{split.netloc}{'/'.join(parts)}"


def is_noise(url: str) -> bool:
    """Whether a request is a static file, or goes to an analytics service or
    to another browser extension. Only the host is checked for a service, so
    a path of the site itself with such a word in it stays.

    >>> is_noise("https://www.google-analytics.com/collect"), is_noise("https://a.example/static/app.js")
    (True, True)
    >>> is_noise("https://a.example/api/amplitude"), is_noise("https://a.example/api/data.json")
    (False, False)
    """
    split = urlsplit(url)
    pixel = split.netloc.lower().endswith("facebook.com") and split.path.startswith("/tr")
    extension = split.scheme in ("chrome-extension", "moz-extension")
    return bool(extension or pixel or ANALYTICS_HOST.search(split.netloc) or STATIC_FILE.search(split.path))


def score(row: dict[str, Any]) -> float:
    """A higher number for a request that is more likely to carry data."""
    path = urlsplit(row["url"]).path
    reads = row["method"] == "GET" or bool(READ.search(path) and not row.get("mutation"))
    points = (4.0 if "json" in str(row.get("type", "")).lower() else 0.0) + (1.0 if reads else 0.0)
    points += min(float(row.get("size") or 0) / 20000, 3.0)
    # A request that failed did not load the data, also when its error answer is JSON.
    status = row.get("status")
    failed = isinstance(status, int) and not 200 <= status < 300
    return points - (3.0 if TRACKING.search(path) else 0.0) - (4.0 if failed else 0.0)


def rank(rows: list[dict[str, Any]], keep_noise: bool = False) -> tuple[list[list[dict[str, Any]]], dict[str, int]]:
    """The groups of requests, best first, and the number of static files and
    analytics requests for each host. Those requests are left out, or with
    ``keep_noise`` they come last. A group holds the requests with the same
    method, address, and GraphQL operation; a mutation is never in a group
    with a request that reads. A group with an answer for both inputs, A and
    B, gets a higher rank. A group in which no request has a usable answer
    comes after each other candidate. Static files and analytics requests
    are not candidates: with ``keep_noise`` they come after every candidate,
    also when they have an answer."""
    groups: dict[tuple[str, str, str, bool], list[dict[str, Any]]] = {}
    noise: dict[str, int] = {}
    for row in rows:
        if is_noise(row["url"]):
            host = urlsplit(row["url"]).netloc or row["url"].split(":")[0]
            noise[host] = noise.get(host, 0) + 1
            if not keep_noise:
                continue
        key = (row["method"], row["url"], row.get("operation", ""), bool(row.get("mutation")))
        groups.setdefault(key, []).append(row)

    def group_score(group: list[dict[str, Any]]) -> float:
        answered = {row.get("label") for row in group if row.get("response") in LISTED}
        both = {"A", "B"} <= answered
        last = (100.0 if is_noise(group[0]["url"]) else 0.0) + (0.0 if answered else 50.0)
        return max(score(row) for row in group) + (4.0 if both else 0.0) - last

    return sorted(groups.values(), key=group_score, reverse=True), noise


def names_line(row: dict[str, Any]) -> str:
    def join(names: list[str]) -> str:
        return ", ".join(names) or "-"

    body = join(row.get("body") or [])
    if row.get("bodyState") == "changed":
        body += " (the body was cut or converted; it cannot be sent again)"
    elif row.get("bodyState") == "exact" and body == "-":
        body = "text"
    return f"query: {join(row.get('query') or [])} | headers: {join(row.get('headers') or [])} | body: {body}"


def is_listed(row: dict[str, Any]) -> bool:
    """Whether a request gets a line of its own: it has a usable answer, or
    it failed. A failure status must stay in view also with an empty answer:
    status 429 tells the agent to stop.

    >>> is_listed({"status": 200, "response": "present"}), is_listed({"status": 429, "response": "empty"})
    (True, True)
    >>> is_listed({"status": 200, "response": "unreadable"}), is_listed({"status": None, "response": "missing"})
    (False, False)
    """
    status = row.get("status")
    return row.get("response") in LISTED or (isinstance(status, int) and status >= 400)


def no_answer_line(rows: list[dict[str, Any]]) -> str:
    """One line for the requests of a group that have no usable answer: their
    number for each answer state and each input.

    >>> no_answer_line([{"label": "A", "response": "missing"}, {"label": "", "response": "unreadable"}])
    '2 requests with no usable answer (1 missing for input A, 1 unreadable for input -); add --all to list them'
    """
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        key = (str(row.get("response")), row.get("label") or "-")
        counts[key] = counts.get(key, 0) + 1
    detail = ", ".join(f"{count} {state} for input {label}" for (state, label), count in counts.items())
    requests = "request" if len(rows) == 1 else "requests"
    return f"{len(rows)} {requests} with no usable answer ({detail}); add --all to list them"


def marks_of(row: dict[str, Any]) -> dict[tuple[str, str], int]:
    """The mark of each query parameter and of each body field of a request.
    A mark is a whole number that stands for a value: two requests of one
    address have the same mark for a name only when they have the same
    value. A list of the file that does not have one whole number greater
    than 0 for each name gives no mark. The value is then not known, which
    is not "the same". So text in such a list is never printed.

    >>> marks_of({"query": ["q", "type"], "queryMarks": [2, 1], "body": ["year"], "bodyMarks": [3]})
    {('query', 'q'): 2, ('query', 'type'): 1, ('body', 'year'): 3}
    >>> marks_of({"query": ["q"], "queryMarks": ["a value"], "body": ["year", "page"], "bodyMarks": [1]})
    {}
    >>> marks_of({"query": ["q"], "queryMarks": [True], "body": ["year"]}), marks_of({"query": ["q"], "queryMarks": [0]})
    ({}, {})
    """
    found: dict[tuple[str, str], int] = {}
    for scope in SCOPES:
        names, marks = row.get(scope) or [], row.get(scope + "Marks")
        if not isinstance(marks, list) or len(marks) != len(names):
            continue
        if all(type(mark) is int and mark > 0 for mark in marks):
            for name, mark in zip(names, marks):
                # A name that a request has two times has the same mark each time.
                found.setdefault((scope, str(name)), mark)
    return found


def marks_text(found: dict[tuple[str, str], int], differ: list[tuple[str, str]]) -> str:
    """The marks of one request for the names in ``differ``, for the end of
    its line.

    >>> differ = [("query", "q"), ("query", "type"), ("body", "year")]
    >>> marks_text({("query", "q"): 2, ("query", "type"): 1, ("body", "year"): 3, ("body", "page"): 1}, differ)
    ' | query q~2 type~1 | body year~3'
    >>> marks_text({("body", "year"): 3}, differ), marks_text({}, differ)
    (' | body year~3', '')
    """
    text = ""
    for scope in SCOPES:
        shown = [f"{name}~{found[(kind, name)]}" for kind, name in differ if kind == scope and (kind, name) in found]
        text += f" | {scope} {' '.join(shown)}" if shown else ""
    return text


def render(document: dict[str, Any], show_all: bool = False) -> list[str]:
    """The lines to print for the rows of one capture. A request with no
    usable answer is counted and not listed, except with ``show_all``. When
    the requests of an address do not all have the same value for a name,
    each line ends with the marks of that request for such names."""
    groups, noise = rank(document["rows"], keep_noise=show_all)
    capture = f", capture {document['capture']}" if document.get("capture") else ""
    lines = [f"source: {document.get('source', 'unknown')}{capture}, {len(document['rows'])} requests"]
    if noise:
        hosts = ", ".join(f"{host} {count}" for host, count in sorted(noise.items()))
        action = "listed last" if show_all else "left out; add --all to list them"
        lines.append(f"static files and analytics, {action}: {hosts}")
    shown = groups if show_all else groups[:MAX_GROUPS]
    explained = False
    for number, group in enumerate(shown, 1):
        listed = [row for row in group if show_all or is_listed(row)]
        hidden = [row for row in group if not show_all and not is_listed(row)]
        # The names in the heading are those of the first listed request.
        first = (listed or group)[0]
        operation = f" operation {first['operation']}" if first.get("operation") else ""
        mutation = " MUTATION (changes data)" if first.get("mutation") else ""
        # A method, a status, and a type are printed only in a known form.
        method = first["method"] if re.fullmatch(r"[A-Z]{1,10}", str(first["method"])) else "OTHER"
        lines.append(f"{number}. {method} {masked(first['url'])}{operation}{mutation}")
        lines.append(f"   {names_line(first)}")
        # The names with more than one value in this address. The count has
        # each request of the address, so it is the same with and without
        # show_all.
        values: dict[tuple[str, str], set[int]] = {}
        for row in group:
            for key, mark in marks_of(row).items():
                values.setdefault(key, set()).add(mark)
        differ = [key for key, seen in values.items() if len(seen) > 1]
        if differ:
            counts = [
                f"{scope} "
                + ", ".join(f"{name} ({len(values[(kind, name)])})" for kind, name in differ if kind == scope)
                for scope in SCOPES
                if any(kind == scope for kind, _ in differ)
            ]
            # Only the first of these lines says what a mark is.
            meaning = "" if explained else " A number after ~ stands for one value: the same number is the same value."
            explained = True
            lines.append(f"   values that differ: {'; '.join(counts)}.{meaning}")
        for row in listed:
            label = row.get("label") or "-"
            status = row["status"] if isinstance(row.get("status"), int) else "none"
            lines.append(
                f"   #{row['id']} input {label}: status {status}, {har.media_type(row.get('type')) or 'no type'}, "
                f"{row.get('size') or 0} characters, answer {row.get('response')}, cookies {row.get('cookies')}"
                + (f", {row['shape']}" if row.get("shape") else "")
                + marks_text(marks_of(row), differ)
            )
            if names_line(row) != names_line(first):
                lines.append(f"      {names_line(row)}")
        if hidden:
            lines.append(f"   {no_answer_line(hidden)}")
    if len(groups) > len(shown):
        lines.append(f"{len(groups) - len(shown)} more candidates; add --all to list them")
    if not groups:
        lines.append("no candidates")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file", type=Path, help="rows file of the page hook, or a HAR file")
    parser.add_argument("--all", action="store_true", help="list every request, also static files and analytics")
    args = parser.parse_args(argv)
    # An error message can quote a value from the file, so only a RefusalError,
    # which has a fixed message, is printed. Any other error prints its type.
    try:
        lines = render(load_rows(args.file), args.all)
    except workdir.RefusalError as error:
        print(f"pick: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - print only the type
        print(f"pick: failed with {type(error).__name__}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
