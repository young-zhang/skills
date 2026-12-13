"""Send the requests of a request file from Python, outside the browser, and
compare each answer with the answer that the browser got.

Usage:
    python scripts/replay.py [FILE] [--read-post] [--root PATH] [--depth N]
                             [--set NAME=VALUE]... [--remove N]

``FILE`` is the request file that the page hook or ``har.py`` wrote. The
default is ``.discover-api/request.json``. The file holds the login values
of a browser session, so it must be in a run directory that ``workdir.py
start`` created, and this script deletes it in every case, before it sends
anything.

The file has the request that the page sent for input A, and optionally the
request for input B. The script sends at most three requests, one at a
time, with a pause between them: A, A again, and B. It sends each request
as it was captured and follows no redirect. It asks for an answer with no
compression, and it reads an answer that the server compressed with gzip or
deflate in each case, as a browser does. It sends ``GET`` only; ``POST``
only with ``--read-post``, which is for a request that only reads, for
example a search. It never sends a GraphQL mutation.

A value that both answers for A have, and that differs between them, changes
on its own, for example a request ID or a time. Such values are left out of
each comparison, and the script prints their field names. The script then
reports two claims:

- "works outside the browser": the answer for A from Python equals the
  answer for A that the browser got. The claim is not proved when the two
  answers for A have different fields.
- "the input selects the data": the browser got different data for A and
  B, and the answer for B from Python equals the answer for B that the
  browser got. The script sends request B, and tests this claim, only when
  the first claim is proved.

Each claim is ``proved``, ``not proved``, or ``not tested``, with the
reason. ``--root`` is a dotted path, for example ``data.items``, that
limits the comparison to one part of the answer.

``--set NAME=VALUE`` sends one more request, for an input that the capture
does not have: request A with ``VALUE`` in place of the value that the page
sent. ``NAME`` is a query parameter of the request, or the dotted path of a
field in a JSON body. The option can repeat; each one changes the same
request. The script sends that request only when both claims are proved.
The browser has no answer for this input, so the script compares no value.
It prints the status, the type, and how the field names differ from the
answer for input A. ``--set`` changes only a single value that the request
has, and keeps the type of a JSON value. It refuses a field that selects a
GraphQL operation, and a change that makes the request a mutation. The
``VALUE`` is on the command line, so it is not a secret to this script: use
``--set`` for an input such as a date or a page size.

``--remove N`` runs the removal test, for a ``GET`` with both claims proved.
The test finds the query parameters and the headers that the request needs.
It sends request A one time without each of them. A name is needed when the
request then fails, or when its answer is not the answer that the browser
got for input A. Then it sends request A and request B without each name
that is not needed; both answers must be the answers of the browser. A name
whose value differs between input A and input B stays and is not tested,
and so does a name that can prevent a change, such as ``dryRun``. The test
sends one request for each name that it removes, and two last requests.
``N`` is the number of requests that the user approved for it. The script
refuses, before it sends anything, when the test can need more than ``N``.
A run without ``--remove`` prints the number. The test stops at once at
status 429, at a challenge page, and when a request gets no answer.

The output has field names, counts, and the structure of the answer from
``shape.py``. The structure has 3 levels of field names; ``--depth`` gives
another number of levels and does not change what is compared. The output
never has a header value, a body value, or the address, which can hold an
ID. Exit status 0 means that the first claim is proved
and the second claim is proved or not tested. Exit status 1 is any other
result of a request that was sent, also status 429 or a challenge page for
a request of ``--set`` or ``--remove``. Exit status 2 means that nothing
useful was sent: a refused file, method, ``--set``, or ``--remove``, or an
error.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any, Callable, Union
from urllib.parse import quote, unquote_plus, urlsplit

import har
import shape
import workdir

PAUSE = 1.0  # seconds between two requests
TIMEOUT = 30
MAX_NAMES = 10
STATES = ("present", "empty", "missing", "cut", "unreadable")
# The path of a value in a JSON document: the object keys and list indexes
# that lead to it. Two different documents never give the same paths.
JsonPath = tuple[Union[str, int], ...]
# What ``fields`` returns for an answer that does not have the --root path.
NO_ROOT: dict[JsonPath, str] = {("(the --root path is not in this answer)",): ""}
# Field names that select the operation of a GraphQL request: its name, and
# the ID of a persisted query in the forms that common clients use. --set
# never changes a field with such a name.
GRAPHQL_FIXED = ("operationName", "extensions", "doc_id", "documentId", "queryId")
# A name of a query parameter or of a header that can prevent a change, for
# example a "dry run" switch. The removal test never removes one.
GUARD_NAME = re.compile(r"dry.?run|read.?only|simulat|preview|validate.?only|no.?op|test.?mode|confirm", re.IGNORECASE)
# Text in the challenge of a bot protection service: the word "captcha", as
# in g-recaptcha, hcaptcha, and px-captcha, and the names of other services.
CHALLENGE = re.compile(r"captcha|cf-chl|_abck|datadome", re.IGNORECASE)
# The start of the reason when a request of --set or --remove got no answer
# that the script can read. Such a request stops the run, but the site did
# not block it.
NO_ANSWER = "no answer"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Report a redirect as its status. To follow it could send the login
    headers to another host."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def headers_of(request: dict[str, Any]) -> dict[str, str]:
    """The headers to send. The Python client sets its own connection
    headers. A name that the capture has twice becomes one header, as HTTP
    allows: cookies joined with ``; ``, other values with ``, ``.

    >>> headers_of({"headers": [["cookie", "a=1"], ["Cookie", "b=2"], ["host", "x"], ["accept", "*/*"]]})
    {'cookie': 'a=1; b=2', 'accept': '*/*'}
    """
    headers: dict[str, str] = {}
    for name, value in request.get("headers") or []:
        name = str(name).lower()
        if name in har.DROPPED_HEADERS:
            continue
        separator = "; " if name == "cookie" else ", "
        headers[name] = headers[name] + separator + str(value) if name in headers else str(value)
    return headers


def uncompressed(raw: bytes, encoding: str) -> bytes:
    """The bytes of an answer without its content encoding. The request asks
    for no compression, but a server can compress the answer in each case,
    and a browser then reads it without a note to the page.

    >>> uncompressed(gzip.compress(b"data"), "GZIP"), uncompressed(zlib.compress(b"data"), "deflate")
    (b'data', b'data')
    >>> uncompressed(b"data", ""), uncompressed(b"data", "identity")
    (b'data', b'data')
    """
    for name in reversed([part.strip().lower() for part in encoding.split(",") if part.strip()]):
        if name in ("gzip", "x-gzip"):
            raw = gzip.decompress(raw)
        elif name == "deflate":
            try:
                raw = zlib.decompress(raw)
            except zlib.error:  # some servers send the data without the zlib header
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        elif name != "identity":
            raise workdir.RefusalError(
                "the answer has a content encoding that this script cannot read; it reads gzip and deflate"
            )
    return raw


def send(request: dict[str, Any]) -> tuple[int, str, str]:
    """Send the request once, without following a redirect. Returns the
    status, the content type, and the body text."""
    sent = headers_of(request)
    body = request.get("body")
    data = body.encode("utf-8") if isinstance(body, str) else None
    if data is not None and "content-type" not in sent:
        # The type that a browser sends for a string body. Without it,
        # urllib would send application/x-www-form-urlencoded.
        sent["content-type"] = "text/plain;charset=UTF-8"
    outgoing = urllib.request.Request(request["url"], data=data, method=request["method"], headers=sent)
    opener = urllib.request.build_opener(NoRedirect)

    def body_of(answer: Any) -> bytes:
        # An answer can have the header more than one time, one for each encoding.
        return uncompressed(answer.read(), ", ".join(answer.headers.get_all("content-encoding") or []))

    try:
        with opener.open(outgoing, timeout=TIMEOUT) as response:
            status, headers, raw = response.status, response.headers, body_of(response)
    except urllib.error.HTTPError as error:
        status, headers = error.code, error.headers
        try:
            raw = body_of(error)
        except Exception:  # noqa: BLE001
            # A failure status, for example 429, must not get lost when its
            # body is cut or cannot be read. The status says enough.
            raw = b""
    # The browser decodes an answer with the charset that the answer gives,
    # and it drops a byte order mark at the start of UTF-8 text.
    charset = headers.get_content_charset() or "utf-8"
    try:
        text = raw.decode("utf-8-sig" if charset.lower() in ("utf-8", "utf8") else charset, "replace")
    except LookupError:  # a charset that Python does not have
        text = raw.decode("utf-8-sig", "replace")
    return status, headers.get("content-type", ""), text


def refusal(requests: object, read_post: bool) -> str | None:
    """Why the requests of a file must not be sent, or None."""
    if not isinstance(requests, list) or not 1 <= len(requests) <= 2:
        return "the file must hold one or two requests"
    origins = set()
    for request in requests:
        if not isinstance(request, dict) or not isinstance(request.get("url"), str):
            return "a request in the file has no address"
        split = urlsplit(request["url"])
        if split.scheme not in ("http", "https") or not split.netloc:
            return "only http and https addresses are sent"
        origins.add((split.scheme, split.netloc))
        method = str(request.get("method", "")).upper()
        if method != "GET" and not (method == "POST" and read_post):
            # A method of the file is printed only when it is a known word.
            known = method if method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS") else "This method is"
            return f"{known} not sent. Only GET is sent, and POST only with --read-post."
        body = request.get("body")
        if har.operation_of(body if isinstance(body, str) else None, split.query)[1]:
            return "a GraphQL mutation changes data; not sent"
        request["method"] = method
    if len(origins) > 1:
        return "the two requests go to different hosts; replay them one at a time"
    return None


def selects_operation(parts: list[str], old: object) -> bool:
    """Whether a field selects the operation of a GraphQL request: the
    operation name, the ID of a persisted query, or the document itself.
    Another operation could change data, and the script cannot see that for
    a persisted query.

    >>> selects_operation(["extensions", "persistedQuery", "sha256Hash"], "abc"), selects_operation(["query"], "{ a }")
    (True, True)
    >>> selects_operation(["doc_id"], "123")
    True
    >>> selects_operation(["query"], "asthma"), selects_operation(["variables", "year"], 2024)
    (False, False)
    """
    document = parts[-1] == "query" and isinstance(old, str) and har.is_graphql_document(old)
    return document or any(part in GRAPHQL_FIXED for part in parts)


def split_query(url: str) -> tuple[str, list[str], str]:
    """An address in three parts: the text before the ``?``, the
    ``name=value`` pairs of the query string as the page sent them, and the
    text after the query string. A changed address is put together from
    these parts, so each pair that stays keeps its characters.

    >>> split_query("https://a.example/x?q=a%20b&&year=2024#top")
    ('https://a.example/x', ['q=a%20b', '', 'year=2024'], '#top')
    >>> split_query("https://a.example/x#top?year=2024"), split_query("https://a.example/x?")
    (('https://a.example/x#top?year=2024', [], ''), ('https://a.example/x?', [], ''))
    """
    query = urlsplit(url).query
    start = url.find("?") + 1
    if not query or not start or url[start : start + len(query)] != query:
        return url, [], ""
    return url[: start - 1], query.split("&"), url[start + len(query) :]


def pair_name(pair: str) -> str:
    """The name in one ``name=value`` pair of a query string, decoded.

    >>> pair_name("date%5Bfrom%5D=2024-01-01"), pair_name("flag")
    ('date[from]', 'flag')
    """
    return unquote_plus(pair.partition("=")[0])


def value_span(text: str, parts: list[str]) -> tuple[int, int]:
    """Where the value at a path starts and ends in JSON text. With it, a
    new value can take the place of the old one, and each other character
    of the text stays as it is. A part of the path for a list is an index.
    Raises ValueError or LookupError when the text has no such path.

    >>> text = '{"a": [1, {"b c": "x,}" , "d": 0.10}], "d": 5}'
    >>> [text[slice(*value_span(text, parts))] for parts in (["a", "1", "d"], ["a", "1", "b c"], ["d"], ["a", "0"])]
    ['0.10', '"x,}"', '5', '1']
    """
    decoder = json.JSONDecoder()

    def skip(index: int) -> int:
        """The index of the next character that is not white space."""
        while text[index : index + 1] in (" ", "\t", "\n", "\r"):
            index += 1
        return index

    index = skip(0)
    for part in parts:
        opener = text[index : index + 1]
        if opener not in ("{", "["):
            raise LookupError(part)
        index = skip(index + 1)
        position = 0
        while True:
            if text[index : index + 1] in ("}", "]", ""):
                raise LookupError(part)
            if opener == "{":
                key, index = decoder.raw_decode(text, index)
                index = skip(skip(index) + 1)  # after the ":"
                found = key == part
            else:
                found = position == int(part)
            if found:
                break
            index = skip(decoder.raw_decode(text, index)[1])
            if text[index : index + 1] == ",":
                index = skip(index + 1)
            position += 1
    return index, decoder.raw_decode(text, index)[1]


def override(request: dict[str, Any], settings: list[str]) -> tuple[dict[str, Any], list[str]]:
    """A copy of ``request`` with the value of each ``NAME=VALUE`` in place
    of the value that the page sent, and the names. ``NAME`` is a query
    parameter that the request has one time, or the dotted path of a text, a
    number, or a bool in a JSON body. A value of a JSON body keeps its type.
    Raises RefusalError for any other name, and for a field that selects a
    GraphQL operation. A message has the name and never the value.

    >>> changed, names = override({"url": "https://a.example/x?q=a%20b&year=2024&k=1", "body": None}, ["year=2023/4"])
    >>> changed["url"], names
    ('https://a.example/x?q=a%20b&year=2023%2F4&k=1', ['year'])
    >>> body = '{"variables": {"year": 2024,  "tags": ["a"]}, "query": "{ a }"}'
    >>> override({"url": "https://a.example/graphql", "body": body}, ["variables.year=2023", "variables.tags.0=b"])[0]["body"]
    '{"variables": {"year": 2023,  "tags": ["b"]}, "query": "{ a }"}'
    """
    changed = dict(request)
    names: list[str] = []
    for setting in settings:
        name, equals, value = setting.partition("=")
        if not name or not equals:
            raise workdir.RefusalError("--set needs NAME=VALUE")
        names.append(name)
        head, pairs, tail = split_query(changed["url"])
        hits = [index for index, pair in enumerate(pairs) if pair_name(pair) == name]
        body: Any = changed.get("body")
        document: Any = None
        old: Any = None
        in_body = False
        if isinstance(body, str):
            try:
                document = json.loads(body)
                old = shape.descend(document, name)
                in_body = isinstance(document, (dict, list))
            except (LookupError, TypeError, ValueError):
                pass
        if hits and in_body:
            raise workdir.RefusalError(f"--set {name}: the name is a query parameter and a field of the body")
        if len(hits) > 1:
            raise workdir.RefusalError(f"--set {name}: the request has this query parameter {len(hits)} times")
        if not hits and not in_body:
            raise workdir.RefusalError(
                f"--set {name}: the request has no query parameter and no field of a JSON body with this name"
            )
        if hits:
            raw_name, _, raw_value = pairs[hits[0]].partition("=")
            old = unquote_plus(raw_value)
        kind = shape.kind_of(old)
        if selects_operation(name.split(".") if in_body else [name], old):
            raise workdir.RefusalError(f"--set {name}: the field selects a GraphQL operation; it must stay as it is")
        # The new value takes the place of the old one in the text of the
        # address or of the body. Each other character stays as the page
        # sent it.
        if hits:
            pairs[hits[0]] = f"{raw_name}={quote(value, safe='')}"
            changed["url"] = head + "?" + "&".join(pairs) + tail
            continue
        new: object = value
        if kind in ("number", "bool"):
            try:
                new = json.loads(value)
            except ValueError:
                new = None
            # NaN and Infinity are not JSON, and a number such as 1e999 is read as Infinity.
            if shape.kind_of(new) != kind or (isinstance(new, float) and not math.isfinite(new)):
                raise workdir.RefusalError(f"--set {name}: the value must be a {kind}, as the value that the page sent")
        elif kind != "str":
            raise workdir.RefusalError(f"--set {name}: the field is not a text, a number, or a bool")
        try:
            start, end = value_span(body, name.split("."))
            # A number or a bool goes into the body as the user wrote it. The
            # float that Python reads can differ: 1e-999 becomes 0.0.
            written = json.dumps(new, ensure_ascii=False) if kind == "str" else value.strip()
            text = body[:start] + written + body[end:]
            placed = shape.descend(json.loads(text), name) == new
        except (LookupError, TypeError, ValueError):
            placed = False
        if not placed:  # for example, an object has the name two times
            raise workdir.RefusalError(f"--set {name}: the field cannot be changed in the text of the body")
        changed["body"] = text
    return changed, names


def without(request: dict[str, Any], query: set[str], headers: set[str]) -> dict[str, Any]:
    """A copy of ``request`` without the query parameters and the headers
    with these names. A header name is in lowercase. Each pair and each
    header that stays keeps its characters.

    >>> request = {"url": "https://a.example/x?a=1&b=2&a=3#top", "headers": [["Accept", "*/*"], ["x-auth", "t"]]}
    >>> without(request, {"a"}, {"accept"})
    {'url': 'https://a.example/x?b=2#top', 'headers': [['x-auth', 't']]}
    >>> without(request, {"a", "b"}, set())["url"], without(request, {"c"}, set())["url"]
    ('https://a.example/x#top', 'https://a.example/x?a=1&b=2&a=3#top')
    """
    head, pairs, tail = split_query(request["url"])
    kept = [pair for pair in pairs if pair_name(pair) not in query]
    changed = dict(request)
    if len(kept) < len(pairs):
        changed["url"] = head + ("?" + "&".join(kept) if kept else "") + tail
    changed["headers"] = [pair for pair in request.get("headers") or [] if str(pair[0]).lower() not in headers]
    return changed


def removal_plan(first: dict[str, Any], second: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """What the removal test does with each query parameter and with each
    header of request A. The two results, for the query parameters and for
    the headers, give each name with an empty text when the test removes it,
    or with the reason why it stays and is not tested:

    - Its value differs between input A and input B. It is an input, or it
      changes with each request. A test with input A alone could find an
      input "not needed", when the value for A is also the default of the
      site.
    - Its name shows that it can prevent a change, for example ``dryRun``.
    - Without it, the request is one that this script does not send, for
      example a GraphQL document with a mutation and no operation name.

    >>> first = {"method": "GET", "url": "https://a.example/x?year=2024&size=10&dryRun=1", "headers": [["accept", "*/*"]]}
    >>> second = {"method": "GET", "url": "https://a.example/x?year=2023&size=10&dryRun=1", "headers": [["accept", "*/*"]]}
    >>> removal_plan(first, second)[0]
    {'year': 'its value differs between input A and input B', 'size': '', 'dryRun': 'its name can prevent a change'}
    >>> removal_plan(first, second)[1], removal_size(first, second)
    ({'accept': ''}, 4)
    """

    def reason(name: str, differs: bool, query: set[str], headers: set[str]) -> str:
        if differs:
            return "its value differs between input A and input B"
        if GUARD_NAME.search(name):
            return "its name can prevent a change"
        # The last step of the test also sends request B without the name.
        sent = all(refusal([without(request, query, headers)], False) is None for request in (first, second))
        return "" if sent else "the request without it is not sent"

    def values(request: dict[str, Any], name: str) -> list[str]:
        return [pair.partition("=")[2] for pair in split_query(request["url"])[1] if pair_name(pair) == name]

    query: dict[str, str] = {}
    for name in map(pair_name, split_query(first["url"])[1]):
        if name and name not in query:
            query[name] = reason(name, values(first, name) != values(second, name), {name}, set())
    other = headers_of(second)
    headers = {name: reason(name, other.get(name) != value, set(), {name}) for name, value in headers_of(first).items()}
    return query, headers


def removal_size(first: dict[str, Any], second: dict[str, Any]) -> int:
    """The largest number of requests that the removal test sends: one for
    each name that it removes, and two last requests, for input A and for
    input B, without the names that are not needed. 0 when it removes no
    name."""
    tests = sum(not reason for plan in removal_plan(first, second) for reason in plan.values())
    return tests + 2 if tests else 0


def removal_refusal(requests: list[dict[str, Any]], approved: int) -> str | None:
    """Why the removal test must not run for the requests of a file, or
    None. ``approved`` is the number of requests that the user approved."""
    if len(requests) < 2:
        return "--remove needs the request for input B in the file"
    if any(request["method"] != "GET" for request in requests):
        return "--remove is for a GET only"
    size = removal_size(requests[0], requests[1])
    if not size:
        return "--remove: the request has no query parameter and no header that the test can remove"
    if approved < size:
        return (
            f"--remove {approved} is too small: the removal test sends up to {size} requests. "
            f"Ask the user to approve that number, then give --remove {size}."
        )
    return None


def removal(
    first: dict[str, Any],
    second: dict[str, Any],
    seen: tuple[str, str],
    tried: Callable[[dict[str, Any], str, str], tuple[str, str, str]],
) -> tuple[list[str], bool]:
    """Run the removal test. ``seen`` has the answers that the browser got
    for input A and for input B. ``tried`` sends one changed request and
    returns three texts, each one empty when it does not apply: why the
    request failed, why its answer is not the answer of the browser, and why
    the test must stop. Returns the lines to print, and whether the site
    blocked a request.

    The test sends request A one time without each query parameter and
    without each header that ``removal_plan`` gives. A name is needed when
    the request then fails, or when its answer is not the answer that the
    browser got for input A. Then the test sends request A and request B
    without each name that is not needed. Both answers must be the answers
    of the browser. That check finds names that are needed only together,
    and names that are needed for input B only."""
    kinds = ("query parameter", "header")
    plans = dict(zip(kinds, removal_plan(first, second)))
    results: dict[str, dict[str, str]] = {kind: {} for kind in kinds}
    stop = ""
    for kind in kinds:
        for name, kept in plans[kind].items():
            if kept or stop:
                continue
            changed = without(first, {name} if kind == kinds[0] else set(), {name} if kind == kinds[1] else set())
            failed, differs, stop = tried(changed, f"without the {kind} {name}", seen[0])
            if not stop:
                # The first words of a failure, for example "status 401".
                results[kind][name] = failed.split(",")[0].split(":")[0] or ("the answer differs" if differs else "")

    lines = ["removal test: request A without one query parameter or one header at a time"]
    for kind in kinds:
        parts = {
            "needed": [f"{name} ({reason})" for name, reason in results[kind].items() if reason],
            "not needed": [name for name, reason in results[kind].items() if not reason],
            "kept and not tested": [f"{name} ({reason})" for name, reason in plans[kind].items() if reason],
        }
        lines += [f"{kind}s, {title}: {', '.join(names)}" for title, names in parts.items() if names]
    if "user-agent" in results[kinds[1]]:
        lines.append("note: when the header user-agent is removed, Python sends its own user agent")
    spare = [{name for name, reason in results[kind].items() if not reason} for kind in kinds]
    if not stop and not any(spare):
        return [*lines, "each name that the test removed is needed, so there is no shorter request to check"], False
    shorter = [without(request, spare[0], spare[1]) for request in (first, second)]
    if not stop and refusal(shorter, False):
        # Each name alone can go, but not all of them together.
        lines.append(
            "not confirmed: without the names that are not needed, the request is one that this script does not "
            "send. Do not use the lists."
        )
        return lines, False
    for label, request, answer in (("A", shorter[0], seen[0]), ("B", shorter[1], seen[1])):
        if stop:
            break
        failed, differs, stop = tried(request, f"input {label} with only the other names", answer)
        if (failed or differs) and not stop:
            lines.append(
                f"not confirmed: request {label} without the names that are not needed: {failed or differs}. "
                "Some of them are needed together or for input B, or the site refuses requests now. "
                "Do not use the lists."
            )
            return lines, False
    if stop:
        blocked = not stop.startswith(NO_ANSWER)
        lines.append(
            f"the removal test stopped: {stop}. The lists are not complete and not confirmed."
            + (" Send nothing more to this site now." if blocked else "")
        )
        return lines, blocked
    lines.append(
        "confirmed: request A and request B without the names that are not needed gave the answers of the browser"
    )
    return lines, False


def fields(text: str, root: str) -> dict[JsonPath, str] | None:
    """The values of a JSON answer by path, each value as JSON text, or None
    when the answer is not JSON.

    >>> fields('{"items": [{"id": 1}, {"id": true}], "next": null, "tags": []}', "")
    {('items', 0, 'id'): '1', ('items', 1, 'id'): 'true', ('next',): 'null', ('tags',): '[]'}
    >>> fields('{"data": {"items": [7]}}', "data.items")
    {(0,): '7'}
    >>> fields('{"a.b": 1}', "") == fields('{"a": {"b": 1}}', "")
    False
    >>> fields("<html>", "") is None, fields('{"data": 1}', "other") == NO_ROOT
    (True, True)
    """
    try:
        document = json.loads(text)
    except ValueError:
        return None
    if root:
        try:
            document = shape.descend(document, root)
        except (LookupError, TypeError, ValueError):
            return dict(NO_ROOT)
    found: dict[JsonPath, str] = {}

    def walk(node: object, path: JsonPath) -> None:
        if isinstance(node, dict) and node:
            for key, value in node.items():
                walk(value, (*path, str(key)))
        elif isinstance(node, list) and node:
            for index, value in enumerate(node):
                walk(value, (*path, index))
        else:
            found[path] = json.dumps(node, sort_keys=True)

    walk(document, ())
    return found


def differing(first: dict[JsonPath, str], second: dict[JsonPath, str]) -> set[JsonPath]:
    """The paths whose value is not the same in both documents, or that only
    one document has."""
    return {path for path in first.keys() | second.keys() if first.get(path) != second.get(path)}


def field_names(paths: set[JsonPath]) -> list[str]:
    """The names to print for a set of paths, without the list indexes, so
    that the same field of many list items shows once.

    >>> field_names({("items", 0, "value"), ("items", 12, "value"), ("total",), ()})
    ['(root)', 'items[].value', 'total']
    """
    names = set()
    for path in paths:
        name = ""
        for part in path:
            name += "[]" if isinstance(part, int) else ("." if name else "") + part
        names.add(name or "(root)")
    return sorted(names)


def listed(names: list[str]) -> str:
    """The count of some field names, and at most MAX_NAMES of them."""
    more = f", and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else ""
    return f"{len(names)} field{'' if len(names) == 1 else 's'}: " + ", ".join(names[:MAX_NAMES]) + more


def name_list(paths: set[JsonPath]) -> str:
    """The count and the names of a set of fields, at most MAX_NAMES names."""
    return listed(field_names(paths))


def state_of(observed: dict[str, Any]) -> str:
    """The state of the answer of the browser in a request file. A state of
    the file is printed only when it is a known word."""
    state = observed.get("state")
    return state if state in STATES and state != "present" else "missing"


def compare(sent: str, seen: str, volatile: set[JsonPath], root: str) -> str | None:
    """Why the answer from Python does not equal the answer of the browser,
    or None when it does. The values at the paths in ``volatile`` are not
    compared."""
    ours, theirs = fields(sent, root), fields(seen, root)
    if root and (ours is None or theirs is None):
        return "an answer is not JSON, so it has no --root path"
    if ours is None and theirs is None:
        return (
            None if sent == seen else "the answer is not JSON, and its text differs from the text that the browser got"
        )
    if ours is None or theirs is None:
        return "one answer is JSON and the other is not"
    if NO_ROOT in (ours, theirs):
        return "the --root path is not in one of the two answers"
    stable = set(ours) - volatile
    if len(stable) < len(volatile):
        return (
            f"{len(volatile)} values change between two equal requests and only {len(stable)} stay the same; "
            "too few to compare. Use --root to compare only the part with the data."
        )
    different = differing(ours, theirs) - volatile
    if different:
        return f"the answer differs from the answer of the browser in {name_list(different)}"
    return None


def other_input(text: str, baseline: str, root: str) -> list[str]:
    """The lines for the answer to the request of ``--set``, next to
    ``baseline``, the answer for input A from Python. The browser has no
    answer for this input, so no value is compared: the lines give how the
    field names differ, and the top-level structure of both answers. They
    are also printed for an answer with a failure status, because its field
    names can show the cause."""
    lines = [
        "the answer with --set is not compared: the browser has no answer for this input. "
        "Checked: the status, the type, and the field names."
    ]
    ours, theirs = fields(text, root), fields(baseline, root)
    if ours is None or theirs is None:
        lines.append("field names: not compared, because an answer is not JSON")
    elif NO_ROOT in (ours, theirs):
        lines.append("field names: not compared, because the --root path is not in the answer with --set")
    else:
        new, old = set(field_names(set(ours))), set(field_names(set(theirs)))
        if new == old:
            lines.append("field names: the same as in the answer for input A")
        if new - old:
            lines.append(f"field names only in the answer with --set: {listed(sorted(new - old))}")
        if old - new:
            lines.append(f"field names only in the answer for input A: {listed(sorted(old - new))}")
    lines.append(f"top level of the answer with --set: {har.top_shape(text)}")
    lines.append(f"top level of the answer for input A: {har.top_shape(baseline)}")
    return lines


def challenged(text: str, seen: str, failed: bool) -> bool:
    """Whether an answer is the challenge of a bot protection service, and
    not data. It has the text of such a service, and ``seen``, the answer
    that the browser got, does not. And it is not data of the same kind: the
    request failed, or the answer has none of the top-level fields of
    ``seen``. A challenge can come with status 200 and as JSON.

    >>> data = '{"items": [], "total": 0}'
    >>> challenged('{"url": "https://c.example/captcha/"}', data, False), challenged("<html>captcha</html>", data, True)
    (True, True)
    >>> challenged('{"items": [{"title": "a captcha"}], "total": 1}', data, False), challenged(data, data, True)
    (False, False)
    """
    if not CHALLENGE.search(text) or CHALLENGE.search(seen):
        return False

    def top_names(document: str) -> set[str]:
        try:
            parsed = json.loads(document)
        except (ValueError, RecursionError):  # not JSON, or too many nested levels
            return set()
        return set(parsed) if isinstance(parsed, dict) else {type(parsed).__name__}

    return failed or not top_names(text) & top_names(seen)


def failure(status: int, kind: str, text: str, observed: dict[str, Any]) -> str | None:
    """Why an answer is a failed request, or None."""
    if status == 429:
        return "status 429, too many requests. Stop; send nothing more to this site now."
    if 300 <= status < 400:
        return f"status {status}, a redirect, often to the login page"
    if not 200 <= status < 300:
        return f"status {status}"

    def is_html(content_type: object, body: object) -> bool:
        return "html" in str(content_type).lower() or str(body or "").lstrip()[:1] == "<"

    if is_html(kind, text) and not is_html(observed.get("type"), observed.get("body")):
        return "HTML where the browser got data: a login page or a challenge page"
    return None


def run(
    requests: list[dict[str, Any]],
    root: str,
    depth: int = shape.DEPTH,
    other: tuple[dict[str, Any], list[str]] | None = None,
    remove: bool = False,
) -> tuple[list[str], bool]:
    """Send the requests and return the lines to print, and whether the
    first claim is proved and the second claim is proved or not tested.
    ``depth`` is the number of levels of the structure to print. ``other``
    is the request of ``--set`` with the names that it changes. ``remove``
    asks for the removal test. Both come after the request for input B, and
    only when both claims are proved. The result is also False when the site
    blocks one of their requests: status 429, or a challenge page."""
    lines: list[str] = []
    answers: list[str] = []
    sent = 0  # the requests that were sent, also one that got no answer
    # The lines about --set and --remove, which come after the two claims.
    notes = ["the request with --set was not sent: both claims must be proved first"] if other else []
    if remove:
        notes.append("the removal test did not run: both claims must be proved first")

    def ask(request: dict[str, Any], title: str) -> str | None:
        """Send one request. Returns why it failed, or None."""
        nonlocal sent
        if sent:
            time.sleep(PAUSE)
        sent += 1
        status, kind, text = send(request)
        answers.append(text)
        media = har.media_type(kind) or "no content type"
        lines.append(f"{title}: {request['method']} -> {status}, {len(text)} characters, {media}")
        return failure(status, kind, text, request.get("observed") or {})

    def finish(works: str, selects: str, blocked: bool = False) -> tuple[list[str], bool]:
        lines.append(f"headers sent: {', '.join(sorted(headers_of(first))) or 'none'}")
        lines.append(f"requests sent: {sent}")
        lines.append(f"works outside the browser: {works}")
        lines.append(f"the input selects the data: {selects}")
        lines.extend(notes)
        try:
            document = json.loads(answers[0])
            lines.append("structure of the answer for input A:")
            lines.extend(shape.render(shape.descend(document, root) if root else document, depth))
        except (LookupError, TypeError, ValueError):
            lines.append("structure of the answer for input A: not JSON, or no --root path in it")
        return lines, works == "proved" and not selects.startswith("not proved") and not blocked

    first = requests[0]
    seen_a = first.get("observed") or {}
    problem = ask(first, "input A")
    if problem:
        return finish(f"not proved: {problem}", "not tested: the request for input A failed")
    if seen_a.get("state") != "present" or not isinstance(seen_a.get("body"), str):
        reason = f"not tested: the capture has no answer of the browser for input A ({state_of(seen_a)})"
        return finish(reason, reason)

    problem = ask(first, "input A again")
    if problem:
        return finish(f"not proved: the second equal request failed: {problem}", "not tested")
    twice = [fields(answer, root) for answer in answers]
    if twice[0] is None or twice[1] is None:
        volatile: set[JsonPath] = set()
        problem = None if answers[0] == answers[1] else "the answer is not JSON and changes between two equal requests"
    else:
        # Only a value that both answers have, and that differs, changes on
        # its own. A field that only one answer has is a different structure.
        changed = differing(twice[0], twice[1])
        volatile = {path for path in changed if path in twice[0] and path in twice[1]}
        problem = None
        if changed - volatile:
            problem = f"two equal requests gave answers with different fields: {name_list(changed - volatile)}"
    problem = problem or compare(answers[0], seen_a["body"], volatile, root)
    works = f"not proved: {problem}" if problem else "proved"
    if volatile:
        lines.append(f"not compared, because they change between two equal requests: {name_list(volatile)}")

    if problem:
        # A request for B that passes proves nothing when A did not pass: the
        # server could give the data of B for each input.
        return finish(works, "not tested: the first claim is not proved")
    if len(requests) < 2:
        return finish(works, "not tested: the file has no request for input B")
    second = requests[1]
    seen_b = second.get("observed") or {}
    if seen_b.get("state") != "present" or not isinstance(seen_b.get("body"), str):
        reason = f"not tested: the capture has no answer of the browser for input B ({state_of(seen_b)})"
        return finish(works, reason)
    if compare(seen_a["body"], seen_b["body"], volatile, root) is None:
        return finish(works, "not proved: the browser got the same data for input A and input B")
    problem = ask(second, "input B") or compare(answers[-1], seen_b["body"], volatile, root)
    if problem:
        return finish(works, f"not proved: {problem}")

    def tried(request: dict[str, Any], title: str, seen: str, compared: bool = True) -> tuple[str, str, str]:
        """Send one changed request, after both claims are proved. Returns
        three texts, each one empty when it does not apply: why the request
        failed, why its answer is not ``seen``, the answer of the browser,
        and why no more request must follow. Without ``compared``, the
        answer is not compared with ``seen``. Each error stops here, so that
        the two proved claims are still printed: no connection, or an answer
        that the script cannot read. The message of an error can quote a
        value, so only its type is in the text."""
        try:
            failed = ask(request, title)
        except Exception as error:  # noqa: BLE001 - print only the type
            reason = f"{NO_ANSWER} ({type(error).__name__})"
            return reason, "", reason
        if failed and failed.startswith("status 429"):
            return failed, "", "status 429"
        if challenged(answers[-1], seen, bool(failed)):
            challenge = "a challenge page of a bot protection service"
            return failed or challenge, "", challenge
        if failed or not compared:
            return failed or "", "", ""
        return "", compare(answers[-1], seen, volatile, root) or "", ""

    notes.clear()
    blocked, stop = False, ""
    if other:
        failed, _, stop = tried(other[0], f"--set {', '.join(other[1])}", seen_a["body"], compared=False)
        blocked = bool(stop) and not stop.startswith(NO_ANSWER)
        if failed:
            notes.append(f"the request with --set failed: {failed}")
        if not failed.startswith(NO_ANSWER):
            try:
                notes.extend(other_input(answers[-1], answers[0], root))
            except Exception as error:  # noqa: BLE001 - the two claims must still be printed
                notes.append(f"the answer with --set could not be read ({type(error).__name__})")
    size = removal_size(first, second) if first["method"] == "GET" else 0
    if remove and stop:
        notes.append(f"the removal test did not run, because the request with --set stopped the run: {stop}")
    elif remove:
        tested, blocked = removal(first, second, (seen_a["body"], seen_b["body"]), tried)
        notes.extend(tested)
    elif size and not stop:
        notes.append(
            f"a removal test can find the query parameters and headers that are needed: it sends up to {size} more "
            f"requests. After the user approved that number, export again and add --remove {size}."
        )
    return finish(works, "proved", blocked)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file", type=Path, nargs="?", default=Path(workdir.NAME) / "request.json")
    parser.add_argument("--read-post", action="store_true", help="also send a POST that only reads")
    parser.add_argument("--root", default="", metavar="PATH", help="dotted path of the part to compare")
    parser.add_argument("--depth", type=int, default=shape.DEPTH, metavar="N", help="levels of the structure to print")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        dest="settings",
        metavar="NAME=VALUE",
        help="send one more request, with this value for a query parameter or a JSON body field",
    )
    parser.add_argument(
        "--remove",
        type=int,
        metavar="N",
        help="run the removal test; N is the number of its requests that the user approved",
    )
    args = parser.parse_args(argv)
    try:
        path = workdir.run_file(args.file)
    except ValueError as error:
        print(f"replay: {error}", file=sys.stderr)
        return 2
    # An error message can quote a header or body value, so only the type
    # of an error is printed. A RefusalError has a fixed message.
    try:
        try:
            text = path.read_text(encoding="utf-8")
        finally:
            path.unlink(missing_ok=True)
        requests = workdir.load_object(text).get("requests")
        problem = refusal(requests, args.read_post)
        if not problem and args.root:
            seen = (requests[0].get("observed") or {}).get("body")
            if isinstance(seen, str) and fields(seen, args.root) == NO_ROOT:
                problem = "the --root path is not in the answer that the browser got for input A"
        other = None
        if not problem and args.settings:
            other = override(requests[0], args.settings)
            # The changed request must pass the same checks, so that --set
            # cannot make a request that changes data.
            problem = refusal([other[0]], args.read_post)
        if not problem and args.remove is not None:
            problem = removal_refusal(requests, args.remove)
        if problem:
            print(f"replay: {problem}", file=sys.stderr)
            return 2
        lines, ok = run(requests, args.root, args.depth, other, args.remove is not None)
    except workdir.RefusalError as error:
        print(f"replay: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - print only the type
        print(f"replay: failed with {type(error).__name__}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
