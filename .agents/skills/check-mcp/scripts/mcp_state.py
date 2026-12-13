"""Record the answers of the MCP servers that a skill calls, and report changes.

Usage:
    python .agents/skills/check-mcp/scripts/mcp_state.py [--write] [--snapshots DIR] MCP_FILE ...

MCP_FILE is the ``MCP.md`` file of a skill, for example
``skills/health-science/icd10-lookup/MCP.md``. The script reads these lines of
the file and writes the rest:

    - Client protocol version: `2025-06-18`
    ## <key>
    - URL: `https://...`
    - Recorded: YYYY-MM-DD

The first line gives the MCP (Model Context Protocol) version that the bundled
script of the skill asks for. Each ``## <key>`` heading starts the section of
one server, and its ``- URL:`` line gives the endpoint of the server.

The script sends these requests to each server and calls no tool:

1. ``initialize`` with the client protocol version, then ``tools/list``. The
   answers give the server name and version, the protocol version that the
   server uses with the bundled script, the server instructions, each tool
   with its description, schemas, and annotations, and the names of the
   tools on each page of ``tools/list``.
2. ``initialize`` with LATEST_PROTOCOL_VERSION. The specification says that
   a server that does not support the version should answer with the newest
   version that it supports in ``initialize``.
3. ``server/discover`` with LATEST_PROTOCOL_VERSION. Protocol version
   2026-07-28 has no ``initialize``. A server that supports it answers with
   its protocol versions.

The snapshot of a server is the file ``<snapshots>/<skill>/<key>.json``.
``<skill>`` is the name of the directory of MCP_FILE. The script compares the
answers with the snapshot and prints each difference. It also prints a diff of
MCP_FILE when the file is not the text that the snapshots give.

With ``--write``, the script writes the new snapshots and writes MCP_FILE again
from them. The date in ``Recorded`` changes only for a server whose snapshot
changed.

A JSON-RPC error is an answer: the snapshot records it. A server that sends no
JSON-RPC answer, for example because of a network error or an HTTP error page,
did not answer. The script then keeps the snapshot and the section of that
server.

A server that answers with HTTP 401, or with HTTP 403 and a
``WWW-Authenticate`` header, asks for sign-in. The MCP specification says that
a server that needs authorization answers a request with no access token with
HTTP 401 and a ``WWW-Authenticate`` header. HTTP 403 with that header is the
answer of RFC 6750 to a token that does not give enough access. The bundled
scripts do not sign in. The script keeps the snapshot and the section of that
server, as for a server that did not answer.

The bundled scripts do not send the requests of steps 2 and 3. When one of
them gets no answer or a request for sign-in, the message says "with protocol
version" and LATEST_PROTOCOL_VERSION. The script then keeps the recorded answer
of that request, and compares and writes the other answers. It writes nothing
for the server when it has no snapshot, or when the URL or
LATEST_PROTOCOL_VERSION changed since the snapshot.

Exit codes. When more than one applies, the script exits with the highest:
    0  The files match the servers. With --write: every server answered.
    1  The files differ from the servers. Not with --write.
    2  The arguments, an MCP_FILE, or a snapshot are not valid, or a file
       cannot be read or written.
    3  A server did not answer.
    4  A server asks for sign-in.
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from email.message import Message
from pathlib import Path
from typing import IO, Any, NamedTuple, Protocol, TextIO

CLIENT_INFO = {"name": "check-mcp", "version": "1.0"}
# The default User-Agent of urllib, "Python-urllib/3.x", gets HTTP 403 from
# Cloudflare in front of some servers.
USER_AGENT = "check-mcp/1.0"
# The newest MCP protocol version that the script knows. Change it when a new
# version of the specification is released.
LATEST_PROTOCOL_VERSION = "2026-07-28"
DEFAULT_SNAPSHOTS = Path(__file__).resolve().parent.parent / "snapshots"

# Seconds that one read from the network can take.
SOCKET_TIMEOUT = 30.0
# Seconds that the whole answer to one request can take.
REQUEST_DEADLINE = 90.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_TOOL_PAGES = 20
# Hex characters of a SHA-256 hash in MCP.md.
HASH_CHARS = 12

EXIT_CHANGED = 1
EXIT_INVALID = 2
EXIT_NO_ANSWER = 3
EXIT_SIGN_IN = 4

KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
HEADING = re.compile(r"^## (.*?)[ \t]*$", re.MULTILINE)
CLIENT_LINE = re.compile(r"^- Client protocol version: `([^`\n]+)`", re.MULTILINE)
URL_LINE = re.compile(r"^- URL:[ \t]*\n?[ \t]*`(https://[^`\s]+)`[ \t]*$", re.MULTILINE)
PROTOCOL_VERSION = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
RECORDED_LINE = re.compile(r"^- Recorded: (\d{4}-\d{2}-\d{2})[ \t]*$", re.MULTILINE)

INTRO = """\
# MCP servers

The skill calls the MCP servers below. Each section records the answers of one
server on the date in `Recorded`. The date changes only when the snapshot of the
server changes. The skill does not read this file.

The repository-only skill `check-mcp` compares this file with the servers, and
reports each change that can need a change in the skill. The snapshots of the
answers are in this directory of the repository:
`.agents/skills/check-mcp/snapshots/{skill}/`.

A snapshot has the answer to `initialize`, the tools of all pages of
`tools/list` in one list, the names of the tools on each page, the answer to
`server/discover`, and only the protocol version of the second `initialize`. A
hash in this file is the first 12 hexadecimal characters of the SHA-256 hash of
the value: the value is JSON text in UTF-8, with sorted keys and no spaces
between the items.

The script `.agents/skills/check-mcp/scripts/mcp_state.py` writes this file.
Edit only these lines: the client protocol version, and the heading and the
`URL` line of each server. To add a server, add a heading `## <key>` and a line
`` - URL: `<url>` ``, then run the script with `--write`.

- Client protocol version: `{client}`. The bundled script of the skill asks
  for this version in `initialize`.
"""


class ServerError(Exception):
    """The server sent no JSON-RPC answer that the script can read."""


class SignInError(ServerError):
    """The server asks for sign-in: it answered with HTTP 401, or with HTTP
    403 and a ``WWW-Authenticate`` header."""


class RecordError(Exception):
    """An MCP_FILE or a snapshot is not valid."""


class Stream(Protocol):
    """The part of a binary file object that the script uses."""

    def readline(self, size: int = -1, /) -> bytes: ...

    def close(self) -> None: ...


class HttpResponse(NamedTuple):
    status: int
    # Header names in lowercase.
    headers: dict[str, str]
    # The body. The receiver closes it.
    stream: Stream


# Sends one POST request: (url, headers, body, socket timeout in seconds).
# Raises ServerError when no HTTP response arrives.
Transport = Callable[[str, dict[str, str], bytes, float], HttpResponse]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follow no redirect, so that each request goes to the endpoint only."""

    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: Message, newurl: str
    ) -> urllib.request.Request | None:
        return None


def _lowercase_names(headers: Message | None) -> dict[str, str]:
    return {name.lower(): value for name, value in headers.items()} if headers else {}


def _asks_for_sign_in(response: HttpResponse) -> bool:
    """Return True for HTTP 401, and for HTTP 403 with a WWW-Authenticate
    header. A plain HTTP 403 can come from a firewall in front of the server
    that blocks the client, so it is not a request for sign-in."""
    return response.status == 401 or (response.status == 403 and "www-authenticate" in response.headers)


def urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpResponse:
    """Send one POST request with urllib."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        response = urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        return HttpResponse(err.code, _lowercase_names(err.headers), err)
    except (OSError, http.client.HTTPException) as err:
        raise ServerError(f"no HTTP answer: {err}") from err
    return HttpResponse(response.status, _lowercase_names(response.headers), response)


def _lines(stream: Stream, deadline: float, clock: Callable[[], float]) -> Iterator[bytes]:
    """Yield the lines of a response body, each with its line end. Raise when
    the body is too large or does not end before the deadline.

    One read returns at most 64 KiB, which can be a part of a long line. The
    parts are joined, so that each item is one whole line.
    """
    total = 0
    pending = b""
    while True:
        try:
            chunk = stream.readline(65536)
        except (OSError, http.client.HTTPException) as err:
            raise ServerError(f"the connection failed while the script read the answer: {err}") from err
        if clock() > deadline:
            raise ServerError(f"no complete answer in {REQUEST_DEADLINE:.0f} seconds")
        if not chunk:
            if pending:
                yield pending
            return
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            raise ServerError(f"the answer is larger than {MAX_RESPONSE_BYTES} bytes")
        pending += chunk
        if pending.endswith(b"\n"):
            yield pending
            pending = b""


def _parse_json(text: str) -> Any:
    """Return the parsed JSON, or None when the text is not JSON."""
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _matching(value: Any, request_id: int) -> dict[str, Any] | None:
    """Return the JSON-RPC answer to the request from one message or a list
    of messages, or None."""
    for message in value if isinstance(value, list) else [value]:
        if (
            isinstance(message, dict)
            and message.get("jsonrpc") == "2.0"
            and type(message.get("id")) is int
            and message["id"] == request_id
            and ("result" in message) != ("error" in message)
        ):
            return message
    return None


def _unmatched_error(value: Any) -> dict[str, Any] | None:
    """Return a JSON-RPC error that has no request id, or None.

    A server that rejects a request before it reads the id answers with an
    error whose id is null. Some servers give a text id, such as
    "server-error", for example in the HTTP 400 answer to a protocol version
    that they do not support. The caller accepts such an error only with an
    HTTP error status.
    """
    if (
        isinstance(value, dict)
        and value.get("jsonrpc") == "2.0"
        and isinstance(value.get("error"), dict)
        and "result" not in value
        and (value.get("id") is None or isinstance(value.get("id"), str))
    ):
        return value
    return None


def _event_stream_answer(lines: Iterator[bytes], request_id: int) -> dict[str, Any] | None:
    """Read server-sent events until the answer to the request arrives. Stop
    there, because a server can keep the stream open."""
    data: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line:
            if line.startswith("data:"):
                value = line[5:]
                data.append(value[1:] if value.startswith(" ") else value)
            continue
        # An empty line ends one event.
        message = _matching(_parse_json("\n".join(data)), request_id)
        data = []
        if message is not None:
            return message
    return None


class McpClient:
    """Sends JSON-RPC messages to one MCP server over Streamable HTTP."""

    def __init__(self, url: str, transport: Transport, clock: Callable[[], float] = time.monotonic) -> None:
        self._url = url
        self._transport = transport
        self._clock = clock
        self._last_id = 0
        # Headers for each later request of the session.
        self.headers: dict[str, str] = {}

    def _post(self, payload: dict[str, Any], headers: dict[str, str] | None) -> HttpResponse:
        all_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT,
            **self.headers,
            **(headers or {}),
        }
        return self._transport(self._url, all_headers, json.dumps(payload).encode("utf-8"), SOCKET_TIMEOUT)

    def send(self, method: str, params: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        """Send one request. Return the JSON-RPC answer: a dict with
        ``result`` or ``error``. Raise ServerError when there is none.

        A JSON-RPC error is an answer only with one of these HTTP statuses:
        200; 400, for a request that the server rejects, such as a protocol
        version that it does not support; and 404, for a method that the
        server does not have. HTTP 404 in a session means that the session
        ended. HTTP 401, or HTTP 403 with a ``WWW-Authenticate`` header, means
        that the server asks for sign-in: raise SignInError. Another status,
        such as 429 or 503, is a refusal or a failure that can pass, and it
        must not change a snapshot.
        """
        self._last_id += 1
        payload = {"jsonrpc": "2.0", "id": self._last_id, "method": method, "params": params}
        deadline = self._clock() + REQUEST_DEADLINE
        response = self._post(payload, headers)
        status = response.status
        try:
            if _asks_for_sign_in(response):
                raise SignInError(f"the server answered {method} with HTTP {status}")
            if status not in (200, 400, 404) or (status == 404 and "Mcp-Session-Id" in self.headers):
                raise ServerError(f"the server answered {method} with HTTP {status}")
            lines = _lines(response.stream, deadline, self._clock)
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type == "text/event-stream":
                message = _event_stream_answer(lines, self._last_id)
            else:
                value = _parse_json(b"".join(lines).decode("utf-8", "replace"))
                message = _matching(value, self._last_id)
                if message is None and status != 200:
                    message = _unmatched_error(value)
        finally:
            response.stream.close()
        if message is None:
            raise ServerError(f"no JSON-RPC answer to {method} (HTTP {response.status})")
        if status != 200 and "error" not in message:
            raise ServerError(f"the server answered {method} with HTTP {status} and a result")
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self.headers["Mcp-Session-Id"] = session_id
        if "error" in message:
            error = message["error"]
            # JSON-RPC requires an integer code and a text message.
            if not (
                isinstance(error, dict) and type(error.get("code")) is int and isinstance(error.get("message"), str)
            ):
                raise ServerError(f"the error in the answer to {method} has no integer code and text message")
            return {"error": error}
        return {"result": message["result"]}

    def notify(self, method: str) -> None:
        response = self._post({"jsonrpc": "2.0", "method": method}, None)
        response.stream.close()
        if _asks_for_sign_in(response):
            raise SignInError(f"the server answered the {method} notification with HTTP {response.status}")
        if response.status not in (200, 202, 204):
            raise ServerError(f"the server refused the {method} notification (HTTP {response.status})")


def _result(answer: dict[str, Any], method: str) -> dict[str, Any] | None:
    """Return the result object of an answer, or None for a JSON-RPC error."""
    if "error" in answer:
        return None
    result = answer["result"]
    if not isinstance(result, dict):
        raise ServerError(f"the result of {method} is not a JSON object")
    return result


def _list_tools(client: McpClient) -> tuple[dict[str, Any], list[list[str]] | None]:
    """Return the answer to tools/list, with every page in one result:
    ``{"result": {name: tool}}``, or the JSON-RPC error. Also return the
    names of the tools on each page, or None after an error. A client that
    reads only the first page does not see a tool on a later page."""
    tools: dict[str, Any] = {}
    pages: list[list[str]] = []
    cursors: set[str] = set()
    params: dict[str, Any] = {}
    for _ in range(MAX_TOOL_PAGES):
        answer = client.send("tools/list", params)
        result = _result(answer, "tools/list")
        if result is None:
            return answer, None
        page = result.get("tools")
        if not isinstance(page, list):
            raise ServerError("the answer to tools/list has no list of tools")
        for tool in page:
            if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or tool["name"] in tools:
                raise ServerError("the tool list has an entry with no name, or a name two times")
            tools[tool["name"]] = tool
        pages.append([tool["name"] for tool in page])
        cursor = result.get("nextCursor")
        if cursor is None or cursor == "":
            return {"result": dict(sorted(tools.items()))}, pages
        if not isinstance(cursor, str) or cursor in cursors:
            raise ServerError("the tool list has a page that does not lead to a new page")
        cursors.add(cursor)
        params = {"cursor": cursor}
    raise ServerError(f"the tool list has more than {MAX_TOOL_PAGES} pages")


def server_state(url: str, client_version: str, transport: Transport) -> tuple[dict[str, Any], list[ServerError]]:
    """Ask one server for its state. Return the snapshot of the server, and
    the errors of the requests with LATEST_PROTOCOL_VERSION. The answer to a
    request that failed is None in the snapshot. Raise ServerError when a
    request with the client protocol version fails."""
    state: dict[str, Any] = {
        "url": url,
        "client_protocol_version": client_version,
        "latest_protocol_version": LATEST_PROTOCOL_VERSION,
    }
    client = McpClient(url, transport)
    init_params = {"protocolVersion": client_version, "capabilities": {}, "clientInfo": CLIENT_INFO}
    state["initialize"] = client.send("initialize", init_params)
    result = _result(state["initialize"], "initialize")
    state["tools"] = None
    state["tool_pages"] = None
    if result is not None:
        version = result.get("protocolVersion")
        # The version goes into an HTTP header, which cannot hold a line end.
        if not isinstance(version, str) or not PROTOCOL_VERSION.fullmatch(version):
            raise ServerError("the answer to initialize has no valid protocol version")
        # Later requests of the session give the version in a header.
        client.headers["MCP-Protocol-Version"] = version
        client.notify("notifications/initialized")
        state["tools"], state["tool_pages"] = _list_tools(client)

    # The bundled scripts do not send these requests, so a failure of one of
    # them must not hide a change of the answers above.
    failures: list[ServerError] = []
    try:
        latest = McpClient(url, transport).send(
            "initialize", {**init_params, "protocolVersion": LATEST_PROTOCOL_VERSION}
        )
        latest_result = _result(latest, "initialize")
        state["initialize_latest"] = (
            latest if latest_result is None else {"result": {"protocolVersion": latest_result.get("protocolVersion")}}
        )
    except ServerError as err:
        state["initialize_latest"] = None
        failures.append(err)

    meta = {
        "io.modelcontextprotocol/protocolVersion": LATEST_PROTOCOL_VERSION,
        "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    headers = {"MCP-Protocol-Version": LATEST_PROTOCOL_VERSION, "Mcp-Method": "server/discover"}
    try:
        state["discover"] = McpClient(url, transport).send("server/discover", {"_meta": meta}, headers)
        _result(state["discover"], "server/discover")
    except ServerError as err:
        state["discover"] = None
        failures.append(err)
    return state, failures


class Entry(NamedTuple):
    """The section of one server in MCP_FILE."""

    key: str
    url: str
    recorded: str | None
    # The lines of the section, from its heading to the next heading, with no
    # empty line at the end.
    lines: list[str]


class Record(NamedTuple):
    client_version: str
    entries: list[Entry]


def _valid_url(url: str) -> bool:
    """Return True when the URL has a host, and a valid port or none."""
    try:
        parts = urllib.parse.urlsplit(url)
        # Reading the port raises ValueError for a port that is not valid.
        return bool(parts.hostname) and parts.port != 0
    except ValueError:
        return False


def parse_record(text: str) -> Record:
    """Read the lines of MCP_FILE that the script uses."""
    headings = list(HEADING.finditer(text))
    intro = text[: headings[0].start()] if headings else text
    client = CLIENT_LINE.search(intro)
    if client is None:
        raise RecordError("the file has no line `- Client protocol version: `<version>`` before the first server")
    if not headings:
        raise RecordError("the file has no server section (a heading `## <key>`)")
    entries: list[Entry] = []
    for index, heading in enumerate(headings):
        key = heading.group(1)
        if not KEY.fullmatch(key):
            raise RecordError(f"the heading `## {key}` is not a key of lowercase letters, digits, and hyphens")
        if any(entry.key == key for entry in entries):
            raise RecordError(f"the file has the server {key} two times")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end() : end]
        url = URL_LINE.search(body)
        if url is None:
            raise RecordError(f"the section {key} has no line `- URL: `https://...``")
        if not _valid_url(url.group(1)):
            raise RecordError(f"the URL of the section {key} is not valid")
        recorded = RECORDED_LINE.search(body)
        lines = text[heading.start() : end].rstrip("\n").splitlines()
        entries.append(Entry(key, url.group(1), recorded.group(1) if recorded else None, lines))
    return Record(client.group(1), entries)


def _printable(text: str) -> str:
    """Return the text with each character that is not printable ASCII as an
    escape, so that server text cannot change the terminal."""
    return "".join(ch if " " <= ch <= "~" else ch.encode("unicode_escape").decode("ascii") for ch in text)


def _code(value: Any) -> str:
    """Return a value as a Markdown code span on one line."""
    if value is None:
        return "unknown"
    return "`" + _printable(" ".join(str(value).split())).replace("`", "'") + "`"


def _item(text: str, indent: str = "") -> list[str]:
    """Return the lines of a list item with the text, wrapped at 80 columns as
    the reflow skill wraps it: a line breaks only at a space outside a code
    span, each line takes as many words as fit, and the later lines have an
    indent of two spaces more than the marker. A word longer than a line gets
    a line of its own.

    >>> _item("Answer: `a b` and `c`")
    ['- Answer: `a b` and `c`']
    """
    words = re.findall(r"(?:`[^`]*`|[^\s`])+", text)
    lines = [indent + "- " + words[0]]
    for word in words[1:]:
        if len(lines[-1]) + 1 + len(word) <= 80:
            lines[-1] += " " + word
        else:
            lines.append(indent + "  " + word)
    return lines


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    # A lone surrogate, which JSON allows and UTF-8 does not, becomes its JSON
    # escape.
    return hashlib.sha256(text.encode("utf-8", "backslashreplace")).hexdigest()[:HASH_CHARS]


def _error_text(answer: dict[str, Any]) -> str:
    error = answer.get("error") or {}
    return f"JSON-RPC error {_code(error.get('code'))}"


def discover_versions(answer: dict[str, Any]) -> list[str] | None:
    """Return the protocol versions in the answer to server/discover, or None.

    A server that supports protocol 2026-07-28 lists its versions in the
    result, or in the data of the error for a version that it does not
    support. A server on an older protocol rejects the version header, and
    some of these servers list their versions in the error message:

    >>> discover_versions({"result": {"supportedVersions": ["2026-07-28"]}})
    ['2026-07-28']
    >>> discover_versions({"error": {"code": -32600, "message": "Bad Request: Unsupported protocol version: "
    ...     "2026-07-28. Supported versions: 2025-06-18, 2025-11-25"}})
    ['2025-06-18', '2025-11-25']
    >>> discover_versions({"error": {"code": -32601, "message": "Method not found"}}) is None
    True
    """
    result = answer.get("result")
    error = answer.get("error")
    if isinstance(result, dict):
        listed = result.get("supportedVersions")
    elif isinstance(error, dict):
        data = error.get("data")
        listed = data.get("supported") if isinstance(data, dict) else None
        message = error.get("message")
        if listed is None and isinstance(message, str):
            # "Unsupported protocol version: X" must not match, so the word
            # "supported" must start a word.
            match = re.search(r"\bsupported versions?\b(.*)", message, re.IGNORECASE | re.DOTALL)
            listed = re.findall(r"\d{4}-\d{2}-\d{2}", match.group(1)) if match else None
            listed = listed or None
    else:
        listed = None
    return [str(version) for version in listed] if isinstance(listed, list) else None


def render_section(entry: Entry, snapshot: dict[str, Any] | None, recorded: str | None) -> list[str]:
    """Return the lines of the section of one server. With no snapshot, keep
    the section as it is: the server has no record yet, or it did not answer
    and its snapshot is missing."""
    if snapshot is None:
        return entry.lines
    lines = [f"## {entry.key}", "", *_item(f"URL: `{entry.url}`")]
    client = snapshot["client_protocol_version"]
    latest = snapshot["latest_protocol_version"]
    lines.append(f"- Recorded: {recorded or 'unknown'}")
    init = snapshot["initialize"]
    result = init.get("result")
    if isinstance(result, dict):
        info = result.get("serverInfo")
        if not isinstance(info, dict):
            info = {}
        name, version = _code(info.get("name")), _code(info.get("version"))
        lines.extend(_item(f"Server: {name}, version {version}"))
        lines.append(f"- Answer to `initialize` with `{client}`: {_code(result.get('protocolVersion'))}")
    else:
        lines.append(f"- Answer to `initialize` with `{client}`: {_error_text(init)}")
    latest_init = snapshot["initialize_latest"]
    if "result" in latest_init:
        lines.append(f"- Answer to `initialize` with `{latest}`: {_code(latest_init['result'].get('protocolVersion'))}")
    else:
        lines.append(f"- Answer to `initialize` with `{latest}`: {_error_text(latest_init)}")
    discover = snapshot["discover"]
    versions = discover_versions(discover)
    listed = ", ".join(_code(version) for version in versions or []) or "none"
    if "result" in discover and versions is None:
        answer = "a result with no list of versions"
    elif "result" in discover:
        answer = f"the versions {listed}"
    elif versions is None:
        answer = _error_text(discover)
    else:
        answer = f"{_error_text(discover)}, which lists the versions {listed}"
    lines.extend(_item(f"Answer to `server/discover` with `{latest}`: {answer}"))
    if isinstance(result, dict):
        instructions = result.get("instructions")
        has_text = isinstance(instructions, str) and instructions.strip()
        lines.append(f"- Instructions: SHA-256 {_code(_digest(instructions))}" if has_text else "- Instructions: none")
    tools = snapshot["tools"]
    if tools is None:
        lines.append("- Tools: not listed, because `initialize` returned an error")
    elif "error" in tools:
        lines.append(f"- Tools: {_error_text(tools)}")
    else:
        lines.append(f"- Tools: {len(tools['result'])}")
        for name, tool in tools["result"].items():
            lines.extend(_item(f"{_code(name)}: SHA-256 {_code(_digest(tool))}", indent="  "))
    return lines


def render(skill: str, record: Record, sections: Sequence[tuple[Entry, dict[str, Any] | None, str | None]]) -> str:
    """Return the text of MCP_FILE."""
    lines = [INTRO.format(skill=skill, client=record.client_version)]
    for entry, snapshot, recorded in sections:
        lines.extend(render_section(entry, snapshot, recorded))
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _field_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False)


def fields(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Return the parts of a snapshot that the report compares: label -> value."""
    found: dict[str, Any] = {}
    for key in ("url", "client_protocol_version", "latest_protocol_version"):
        found[key] = snapshot.get(key)
    init = snapshot["initialize"]
    if isinstance(init.get("result"), dict):
        for key, value in sorted(init["result"].items()):
            found[f"initialize: {key}"] = value
    else:
        found["initialize: error"] = init.get("error")
    found["initialize with the latest version"] = snapshot["initialize_latest"]
    found["server/discover"] = snapshot["discover"]
    if snapshot["tool_pages"] is not None:
        found["tools/list: pages"] = snapshot["tool_pages"]
    tools = snapshot["tools"]
    if tools is not None and "error" in tools:
        found["tools/list: error"] = tools["error"]
    elif tools is not None:
        for name, tool in tools["result"].items():
            for key, value in sorted(tool.items()):
                found[f"tool {name}: {key}"] = value
    return found


def _tool_names(snapshot: dict[str, Any]) -> set[str]:
    tools = snapshot.get("tools")
    return set(tools["result"]) if isinstance(tools, dict) and isinstance(tools.get("result"), dict) else set()


def report_changes(old: dict[str, Any], new: dict[str, Any], out: TextIO) -> None:
    """Print each difference between two snapshots of one server."""
    added = sorted(_tool_names(new) - _tool_names(old))
    removed = sorted(_tool_names(old) - _tool_names(new))
    if added:
        print(f"  tools added: {_printable(', '.join(added))}", file=out)
    if removed:
        print(f"  tools removed: {_printable(', '.join(removed))}", file=out)
    old_fields = fields(old)
    new_fields = fields(new)
    for label, value in new_fields.items():
        text = _field_text(value)
        if label not in old_fields:
            print(f"  added: {_printable(label)}", file=out)
            for line in text.splitlines():
                print(f"    + {_printable(line)}", file=out)
        elif _canonical(old_fields[label]) != _canonical(value):
            print(f"  changed: {_printable(label)}", file=out)
            old_text = _field_text(old_fields[label])
            if old_text == text:
                # A string can have the text of a JSON value of another type.
                old_text, text = _canonical(old_fields[label]), _canonical(value)
            diff = difflib.unified_diff(
                old_text.splitlines(), text.splitlines(), "recorded", "server", n=2, lineterm=""
            )
            for line in diff:
                print(f"    {_printable(line)}", file=out)
    for label in old_fields:
        if label not in new_fields:
            print(f"  removed: {_printable(label)}", file=out)


def _is_answer(value: Any) -> bool:
    """Return True for a JSON-RPC answer as a snapshot stores it."""
    return (
        isinstance(value, dict)
        and len(value) == 1
        and (isinstance(value.get("result"), dict) or isinstance(value.get("error"), dict))
    )


def _is_pages(value: Any) -> bool:
    """Return True for the names of the tools on each page, as a snapshot
    stores them."""
    return isinstance(value, list) and all(
        isinstance(page, list) and all(isinstance(name, str) for name in page) for page in value
    )


def _read_text(path: Path) -> str:
    """Return the text of a file in UTF-8. Raise RecordError when the file
    cannot be read: an uncaught error would exit with 1, which means that the
    files differ from the servers."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        raise RecordError(f"cannot read {path}: {err}") from err


def load_snapshot(path: Path) -> dict[str, Any] | None:
    """Return the snapshot in the file, or None when there is no file."""
    if not path.is_file():
        return None
    value = _parse_json(_read_text(path))
    valid = (
        isinstance(value, dict)
        and all(
            isinstance(value.get(key), str) for key in ("url", "client_protocol_version", "latest_protocol_version")
        )
        and all(_is_answer(value.get(key)) for key in ("initialize", "initialize_latest", "discover"))
        and "tools" in value
        and (value["tools"] is None or _is_answer(value["tools"]))
        and all(isinstance(tool, dict) for tool in ((value["tools"] or {}).get("result") or {}).values())
        and "tool_pages" in value
        and (value["tool_pages"] is None or _is_pages(value["tool_pages"]))
    )
    if not valid:
        raise RecordError(f"the snapshot {path} is not a snapshot that this script wrote")
    snapshot: dict[str, Any] = value
    return snapshot


def _canonical(value: Any) -> str:
    """Return the value as JSON text that differs for any change. Python
    compares true equal to 1, and 1 equal to 1.0, but JSON does not."""
    return json.dumps(value, sort_keys=True)


def _write_text(path: Path, text: str) -> None:
    """Write a file in UTF-8. Raise RecordError when the file cannot be
    written."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except OSError as err:
        raise RecordError(f"cannot write {path}: {err}") from err


def check_file(path: Path, snapshots: Path, write: bool, transport: Transport, today: str, out: TextIO) -> int:
    """Compare one MCP_FILE and its snapshots with the servers. Return the
    exit code for this file."""
    print(f"== {path.as_posix()}", file=out)
    text = _read_text(path)
    record = parse_record(text)
    skill = path.resolve().parent.name
    code = 0
    sections: list[tuple[Entry, dict[str, Any] | None, str | None]] = []
    # The snapshots to write after MCP_FILE. When a write fails, the next run
    # finds the change again, and --write sets its date.
    pending: list[tuple[Path, str]] = []
    # Read every snapshot first, so that a snapshot that is not valid stops
    # the script before it writes a file.
    olds = [load_snapshot(snapshots / skill / f"{entry.key}.json") for entry in record.entries]
    for entry, old in zip(record.entries, olds):
        snapshot_path = snapshots / skill / f"{entry.key}.json"
        try:
            new, failures = server_state(entry.url, record.client_version, transport)
        except SignInError as err:
            print(f"{entry.key}: the server asks for sign-in: {_printable(str(err))}", file=out)
            code = max(code, EXIT_SIGN_IN)
            sections.append((entry, old, entry.recorded))
            continue
        except ServerError as err:
            print(f"{entry.key}: the server did not answer: {_printable(str(err))}", file=out)
            code = max(code, EXIT_NO_ANSWER)
            sections.append((entry, old, entry.recorded))
            continue
        for failure in failures:
            sign_in = isinstance(failure, SignInError)
            problem = "asks for sign-in" if sign_in else "did not answer"
            print(
                f"{entry.key}: the server {problem} with protocol version {LATEST_PROTOCOL_VERSION}: "
                f"{_printable(str(failure))}",
                file=out,
            )
            code = max(code, EXIT_SIGN_IN if sign_in else EXIT_NO_ANSWER)
        if failures:
            if old is None:
                sections.append((entry, old, entry.recorded))
                continue
            # Compare the other answers with the recorded answer of each
            # request that failed in its place.
            new = {**new, **{key: old[key] for key in ("initialize_latest", "discover") if new[key] is None}}
        if _canonical(new) == _canonical(old):
            print(f"{entry.key}: no change", file=out)
            sections.append((entry, new, entry.recorded or today))
            continue
        if old is None:
            print(f"{entry.key}: no snapshot yet", file=out)
        else:
            print(f"{entry.key}: changed", file=out)
            report_changes(old, new, out)
            # A recorded answer is true only for its URL and protocol version.
            if failures and any(new[key] != old[key] for key in ("url", "latest_protocol_version")):
                sections.append((entry, old, entry.recorded))
                continue
        if write:
            pending.append((snapshot_path, json.dumps(new, indent=2, sort_keys=True) + "\n"))
        else:
            code = max(code, EXIT_CHANGED)
        sections.append((entry, new, today))
    rendered = render(skill, record, sections)
    if rendered != text:
        if write:
            _write_text(path, rendered)
            print(f"wrote {path.as_posix()}", file=out)
        else:
            print(f"{path.as_posix()} differs from the text that --write writes:", file=out)
            diff = difflib.unified_diff(text.splitlines(), rendered.splitlines(), "file", "--write", lineterm="")
            for line in diff:
                print(f"  {_printable(line)}", file=out)
            code = max(code, EXIT_CHANGED)
    for snapshot_path, snapshot_text in pending:
        _write_text(snapshot_path, snapshot_text)
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp_state.py",
        description="Compare the MCP.md file of a skill and the snapshots of its servers with the servers.",
    )
    parser.add_argument("files", nargs="+", type=Path, metavar="MCP_FILE", help="the MCP.md file of a skill")
    parser.add_argument("--write", action="store_true", help="write the snapshots and the MCP.md files")
    parser.add_argument(
        "--snapshots",
        type=Path,
        default=DEFAULT_SNAPSHOTS,
        metavar="DIR",
        help="the directory of the snapshots (default: the snapshots directory of the check-mcp skill)",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    transport: Transport = urllib_transport,
    today: str | None = None,
    stdout: TextIO | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    out = stdout or sys.stdout
    date = today or datetime.date.today().isoformat()
    code = 0
    for path in args.files:
        try:
            code = max(code, check_file(path, args.snapshots, args.write, transport, date, out))
        except RecordError as err:
            print(f"mcp_state.py: {_printable(str(err))}", file=out)
            code = max(code, EXIT_INVALID)
    return code


if __name__ == "__main__":
    sys.exit(main())
