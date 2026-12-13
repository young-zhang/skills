"""Call the read-only tools of public health and life sciences MCP servers.

Usage:
    python scripts/hsl.py servers
    python scripts/hsl.py tools SERVER [TOOL]
    python scripts/hsl.py call SERVER TOOL [--arg NAME=TEXT ...]
                               [--json-arg NAME=JSON ...] [--args-file FILE]
                               [--out FILE]

Each server is a public MCP (Model Context Protocol) server that needs no
sign-in. This script is a small MCP client: it sends JSON-RPC messages over
HTTPS and uses only the Python standard library.

``servers`` prints the servers that the script can reach and the tools that
it can call. It sends nothing.

``tools SERVER`` prints the name of each tool and the first paragraph of the
description that the server gives. ``tools SERVER TOOL`` prints the full
description of one tool and its input schema: the names and types of its
arguments.

``call SERVER TOOL`` calls one tool and prints its result as one JSON object.
Give each argument of the tool in one of these forms:

    --arg NAME=TEXT       The value is the text, as a JSON string. Use it for
                          every string, also one that has only digits.
    --json-arg NAME=JSON  The value is JSON: a number, true, false, null, a
                          list, or an object.
    --args-file FILE      FILE has one JSON object with all the arguments.
                          Not together with the two options above.

``--out FILE`` writes the result to FILE and prints only the size of the
result and the path of the file.

The script sends the arguments of the tool and nothing else about the user.
Do not put a patient name, a record number, a chart note, or unpublished
research in an argument.

The script calls a tool only when three conditions are true: the server is
in the list in this file, the tool is in the list of reviewed tools of that
server, and the server marks the tool as read-only. A tool that a server
adds later is not available until it is in the list here. For the Open
Targets tool that runs a GraphQL document, the script refuses a document that
has a mutation or a subscription, and it reports a document that the server
cannot run as an error.

A tool that finds nothing gives an answer, not an error: the exit code is 0.
When a request fails, the script prints no result, so that a failure is
never read as "nothing found".

Exit codes:
    0  The server answered.
    1  The server or the tool answered with an error, or with a message that
       this script cannot read.
    2  The arguments are not valid.
    3  The server did not answer: the network is blocked, or the server or a
       service in front of it refused or limited the request.

The script identifies itself to the server with the User-Agent
``health-science-lookup/VERSION``. After a refusal it stops: it sends no
second request with a different identity, and it does not try to pass a
challenge.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from email.message import Message
from pathlib import Path
from typing import IO, Any, NamedTuple, Protocol, TextIO


class Server(NamedTuple):
    url: str
    # What the server has, in a few words.
    title: str
    # The tools that this script can call. Each one was read and called
    # before it was put here.
    tools: tuple[str, ...]


SERVERS: dict[str, Server] = {
    "npi": Server(
        "https://hcls.mcp.claude.com/npi_registry/mcp",
        "U.S. National Provider Identifier (NPI) records of the CMS NPPES registry",
        ("npi_validate", "npi_lookup", "npi_search"),
    ),
    "cms-coverage": Server(
        "https://hcls.mcp.claude.com/cms_coverage/mcp",
        "U.S. Medicare coverage documents of the CMS Medicare Coverage Database",
        (
            "search_national_coverage",
            "search_local_coverage",
            "get_coverage_document",
            "get_contractors",
            "get_whats_new_report",
            "batch_get_ncds",
            "sad_exclusion_list",
        ),
    ),
    "clinical-trials": Server(
        "https://hcls.mcp.claude.com/clinical_trials/mcp",
        "Clinical study records of ClinicalTrials.gov",
        (
            "search_trials",
            "get_trial_details",
            "search_by_sponsor",
            "search_investigators",
            "analyze_endpoints",
            "search_by_eligibility",
        ),
    ),
    "pubmed": Server(
        "https://pubmed.mcp.claude.com/mcp",
        "Biomedical article records of PubMed and full texts of PubMed Central",
        (
            "search_articles",
            "get_article_metadata",
            "find_related_articles",
            "lookup_article_by_citation",
            "convert_article_ids",
            "get_full_text_article",
            "get_copyright_status",
        ),
    ),
    "biorxiv": Server(
        "https://hcls.mcp.claude.com/biorxiv/mcp",
        "Preprint records of bioRxiv and medRxiv",
        (
            "search_preprints",
            "get_preprint",
            "get_categories",
            "search_published_preprints",
            "search_by_funder",
            "get_content_statistics",
            "get_usage_statistics",
        ),
    ),
    "chembl": Server(
        "https://hcls.mcp.claude.com/chembl/mcp",
        "Compounds, targets, bioactivity, and drug mechanisms of the ChEMBL database",
        ("compound_search", "get_bioactivity", "target_search", "get_mechanism", "drug_search", "get_admet"),
    ),
    "open-targets": Server(
        "https://mcp.platform.opentargets.org/mcp",
        "Targets, diseases, drugs, and their associations of the Open Targets Platform",
        (
            "search_entities",
            "get_open_targets_graphql_schema",
            "get_type_dependencies",
            "query_open_targets_graphql",
        ),
    ),
    "arca": Server(
        "https://app.arca.inc/api/public/mcp",
        "U.S. FDA drug and device records, regulatory guidance, and literature in the public index of Arca",
        ("list_datasets", "search_medical", "search_papers", "fetch_source_record"),
    ),
}

# Tools that take a GraphQL document: (server, tool) -> the argument that has
# the document.
GRAPHQL_ARGUMENTS = {("open-targets", "query_open_targets_graphql"): "query_string"}

# The name and version of this client. The version is the version of this
# script, not of the plugin that packages it.
CLIENT_NAME = "health-science-lookup"
CLIENT_VERSION = "1.0"
# The default User-Agent of urllib, "Python-urllib/3.x", gets HTTP 403 with
# Cloudflare error 1010 from some of the servers.
USER_AGENT = f"{CLIENT_NAME}/{CLIENT_VERSION}"

# The MCP protocol version that this client asks for, and the versions that
# it accepts in the answer of the server. Both use Streamable HTTP.
PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26")

# Seconds that one read from the network can take.
SOCKET_TIMEOUT = 30.0
# Seconds that the whole answer to one request can take. A server can keep a
# stream of events open, so the socket timeout alone is not a limit.
REQUEST_DEADLINE = 90.0
# The largest answer that the script reads. The full text of a long article
# is under 1 MB.
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
# The largest set of arguments that the script sends, as JSON text. A search
# term, a list of identifiers, or a GraphQL document is much smaller. The
# limit stops a document that is given as an argument by mistake.
MAX_ARGUMENT_BYTES = 16 * 1024
# The most pages of a tool list that the script reads.
MAX_TOOL_PAGES = 20
# The most characters of an error text of a server or a tool that the script
# prints.
MAX_ERROR_CHARS = 1500

EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_UNAVAILABLE = 3

ARGUMENT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
# A name in a GraphQL document, and the end of a line.
GRAPHQL_NAME = re.compile(r"[_A-Za-z][_0-9A-Za-z]*")
GRAPHQL_LINE_END = re.compile(r"[\n\r]")


class HslError(Exception):
    """The server or the tool answered with an error, or with a message that
    the script cannot read."""

    exit_code = EXIT_ERROR


class ArgumentsError(HslError):
    """The arguments of the tool are not valid."""

    exit_code = EXIT_USAGE


class UnavailableError(HslError):
    """The server did not answer the request."""

    exit_code = EXIT_UNAVAILABLE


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
# Raises UnavailableError when no HTTP response arrives.
Transport = Callable[[str, dict[str, str], bytes, float], HttpResponse]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follow no redirect. A redirect would send the request to an address
    other than the endpoint. urllib then raises HTTPError for the response."""

    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: Message, newurl: str
    ) -> urllib.request.Request | None:
        return None


def _lowercase_names(headers: Message | None) -> dict[str, str]:
    return {name.lower(): value for name, value in headers.items()} if headers else {}


def urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpResponse:
    """Send one POST request with urllib."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        return HttpResponse(err.code, _lowercase_names(err.headers), err)
    except (OSError, http.client.HTTPException) as err:
        # urllib wraps a failure to connect or to send the request in URLError.
        # An error that it does not wrap came after the request was sent,
        # while the script waited for the answer. socket.timeout is
        # TimeoutError from Python 3.10, and a class of its own before.
        if isinstance(err, (socket.timeout, TimeoutError)):
            raise UnavailableError(
                f"the server sent no answer in {timeout:g} seconds. A request for fewer results can be faster."
            ) from err
        if not isinstance(err, urllib.error.URLError):
            raise UnavailableError(f"the connection failed before the answer came: {err}.") from err
        raise UnavailableError(
            f"cannot reach the server: {err.reason}. A sandbox or a firewall can block network access."
        ) from err
    return HttpResponse(response.status, _lowercase_names(response.headers), response)


def _lines(stream: Stream, deadline: float, clock: Callable[[], float]) -> Iterator[bytes]:
    """Yield the lines of a response body, each with its line end.

    Raise when the body is larger than MAX_RESPONSE_BYTES, or when the clock
    passes the deadline before the body ends. The clock is read after each
    read, so a read that blocks can end after the deadline. The socket
    timeout limits the wait for each part of the answer.
    """
    total = 0
    pending = b""
    while True:
        try:
            chunk = stream.readline(65536)
        except (OSError, http.client.HTTPException) as err:
            raise UnavailableError(f"the connection failed while the script read the answer: {err}.") from err
        if clock() > deadline:
            raise UnavailableError(f"the server sent no complete answer in {REQUEST_DEADLINE:.0f} seconds.")
        if not chunk:
            if pending:
                yield pending
            return
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            raise HslError(
                f"the answer of the server is larger than {MAX_RESPONSE_BYTES} bytes. "
                "Ask for fewer results or for a smaller record."
            )
        pending += chunk
        if pending.endswith(b"\n"):
            yield pending
            pending = b""


def _parse_json(text: str) -> Any:
    """Return the parsed JSON, or None when the text is not JSON."""
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        # RecursionError: the nesting is deeper than Python can read.
        return None


def _matching(value: Any, request_id: int) -> dict[str, Any] | None:
    """Return the JSON-RPC response to the request, or None.

    ``value`` is one JSON-RPC message or a list of them. A server can also
    send notifications and requests of its own, which are not the answer.
    """
    for message in value if isinstance(value, list) else [value]:
        if (
            isinstance(message, dict)
            and message.get("jsonrpc") == "2.0"
            # JSON true equals 1 in Python, so the type is part of the test.
            and type(message.get("id")) is int
            and message["id"] == request_id
            and ("result" in message or "error" in message)
        ):
            return message
    return None


def _event_stream_answer(lines: Iterator[bytes], request_id: int) -> dict[str, Any] | None:
    """Read server-sent events until the response to the request arrives.

    The function stops at that response and does not wait for the end of the
    stream, because a server can keep the stream open. An event is complete
    only when an empty line follows it, so data with no empty line after it
    at the end of the stream is not an answer.
    """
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


def _refusal(status: int, headers: Mapping[str, str], body: str) -> UnavailableError:
    """Describe an HTTP response that is not an answer to the request.

    The message tells which component refused the request. It does not
    repeat the body of the response.
    """
    cloudflare = headers.get("server", "").lower() == "cloudflare" or "cf-ray" in headers
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return UnavailableError(
            f"Cloudflare, in front of the server, answered with a challenge (HTTP {status}). "
            "Only a browser can pass a challenge, and this script does not try."
        )
    if status == 429 or (cloudflare and re.search(r"\b1015\b", body)):
        retry_after = re.sub(r"[^\w ,:+-]", "", headers.get("retry-after", ""))[:40]
        wait = f" The Retry-After header says: {retry_after}." if retry_after else ""
        return UnavailableError(f"the server limits the rate of requests (HTTP {status}).{wait} Do not retry now.")
    if status == 403 and cloudflare and re.search(r"\b1010\b", body):
        return UnavailableError(
            "Cloudflare, in front of the server, refused this client (HTTP 403, error 1010). "
            f"It does not accept the User-Agent {USER_AGENT}."
        )
    if status in (401, 407) or "www-authenticate" in headers:
        return UnavailableError(
            f"the server asks for a sign-in (HTTP {status}). This script has no sign-in, and it does not try one."
        )
    if 300 <= status < 400:
        return UnavailableError(
            f"the server redirected the request (HTTP {status}). The script follows no redirect, "
            "so that the request goes to the endpoint only."
        )
    return UnavailableError(f"the server returned HTTP {status}.")


def _one_line(text: str, limit: int = MAX_ERROR_CHARS) -> str:
    """Return the text as one line of at most ``limit`` characters."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[:limit] + " [cut]"


class McpClient:
    """A client for the tools of one MCP server over Streamable HTTP.

    Call ``initialize`` once before any other method.
    """

    def __init__(
        self,
        endpoint: str,
        transport: Transport = urllib_transport,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._transport = transport
        self._endpoint = endpoint
        self._clock = clock
        self._last_id = 0
        # Headers that the server asks for after the first request.
        self._session: dict[str, str] = {}

    def _post(self, payload: dict[str, Any]) -> HttpResponse:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT,
            **self._session,
        }
        return self._transport(self._endpoint, headers, json.dumps(payload).encode("utf-8"), SOCKET_TIMEOUT)

    def _body(self, response: HttpResponse, deadline: float) -> Iterator[bytes]:
        return _lines(response.stream, deadline, self._clock)

    def _refuse(self, response: HttpResponse, deadline: float, method: str = "") -> HslError:
        """Return the error for an HTTP response that is not HTTP 200.

        A server can give a JSON-RPC error with an HTTP error status, for
        example HTTP 400 for arguments that are not valid. That is an answer
        of the server, not a refusal.
        """
        try:
            body = b"".join(self._body(response, deadline)).decode("utf-8", "replace")
        except HslError:
            body = ""
        message = _parse_json(body) if 400 <= response.status < 600 and method else None
        error = message.get("error") if isinstance(message, dict) and message.get("jsonrpc") == "2.0" else None
        if isinstance(error, dict) and response.status not in (401, 403, 407, 429):
            text = _one_line(str(error.get("message", "")))
            return HslError(
                f"the server returned JSON-RPC error {error.get('code')} for {method} (HTTP {response.status}): {text}"
            )
        return _refusal(response.status, response.headers, body)

    def _request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send one JSON-RPC request and return its result."""
        self._last_id += 1
        request_id = self._last_id
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        # The deadline covers the request and the whole answer.
        deadline = self._clock() + REQUEST_DEADLINE
        response = self._post(payload)
        try:
            if response.status == 202:
                # 202 is the answer to a notification. It has no result.
                raise HslError(f"the server accepted the {method} request (HTTP 202) and sent no answer.")
            if response.status != 200:
                raise self._refuse(response, deadline, method)
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type == "text/event-stream":
                message = _event_stream_answer(self._body(response, deadline), request_id)
            else:
                message = _matching(
                    _parse_json(b"".join(self._body(response, deadline)).decode("utf-8", "replace")), request_id
                )
        finally:
            response.stream.close()
        if message is None:
            raise HslError(f"the server sent no JSON-RPC answer to the {method} request.")
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session["Mcp-Session-Id"] = session_id
        if "error" in message:
            error = message["error"] if isinstance(message["error"], dict) else {}
            text = _one_line(str(error.get("message", "")))
            raise HslError(f"the server returned JSON-RPC error {error.get('code')} for {method}: {text}")
        result = message["result"]
        if not isinstance(result, dict):
            raise HslError(f"the result of the {method} request is not a JSON object.")
        return result

    def _notify(self, method: str) -> None:
        deadline = self._clock() + REQUEST_DEADLINE
        response = self._post({"jsonrpc": "2.0", "method": method})
        try:
            if response.status not in (200, 202, 204):
                raise self._refuse(response, deadline)
        finally:
            response.stream.close()

    def initialize(self) -> None:
        """Do the MCP handshake. Raise when the server offers no tools."""
        result = self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
            },
        )
        capabilities = result.get("capabilities")
        if not isinstance(capabilities, dict) or "tools" not in capabilities:
            raise HslError("the server does not offer tools.")
        # The server answers with the protocol version that it uses. Later
        # requests give that version in a header.
        version = result.get("protocolVersion")
        if version not in SUPPORTED_PROTOCOL_VERSIONS:
            shown = _one_line(str(version), 40)
            raise HslError(
                f"the server uses MCP protocol version {shown}, and this script supports only "
                f"{' and '.join(SUPPORTED_PROTOCOL_VERSIONS)}."
            )
        self._session["MCP-Protocol-Version"] = version
        self._notify("notifications/initialized")

    def list_tools(self) -> dict[str, dict[str, Any]]:
        """Return the tools that the server offers: name -> tool object.

        A server can give the list in pages. Raise when the list does not
        end in MAX_TOOL_PAGES pages or a page points to itself.
        """
        tools: dict[str, dict[str, Any]] = {}
        cursors: set[str] = set()
        params: dict[str, Any] | None = None
        for _ in range(MAX_TOOL_PAGES):
            result = self._request("tools/list", params)
            page = result.get("tools")
            if not isinstance(page, list):
                raise HslError("the answer to the tools/list request has no list of tools.")
            for tool in page:
                if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
                    raise HslError("the tool list of the server has an entry with no name.")
                if tool["name"] in tools:
                    # Two entries could differ in the read-only mark.
                    raise HslError(f"the tool list of the server has the tool {_one_line(tool['name'], 80)} two times.")
                tools[tool["name"]] = tool
            cursor = result.get("nextCursor")
            if cursor is None or cursor == "":
                return tools
            if not isinstance(cursor, str) or cursor in cursors:
                raise HslError("the tool list of the server has a page that does not lead to a new page.")
            cursors.add(cursor)
            params = {"cursor": cursor}
        raise HslError(f"the tool list of the server has more than {MAX_TOOL_PAGES} pages.")

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call a tool and return its result in the form of ``read_result``.

        Raise when the tool reports an error.
        """
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        return read_result(name, result)


def read_result(name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Return the data in the result of a tools/call request.

    ``result`` in the return value is the structured content of the tool. A
    server on an older protocol version gives the data only as JSON text,
    which is parsed here. ``text`` is the text of the tool when it is not
    JSON, and ``other_content`` lists the types of content that is not text,
    which the script does not print.
    """
    content = result.get("content")
    if not isinstance(content, list) and not isinstance(result.get("structuredContent"), dict):
        raise HslError(f"the answer of the {name} tool has no content.")
    blocks = [item for item in (content if isinstance(content, list) else []) if isinstance(item, dict)]
    text = "\n".join(
        item["text"] for item in blocks if item.get("type") == "text" and isinstance(item.get("text"), str)
    )
    if result.get("isError"):
        raise HslError(f"the {name} tool reported an error: {_one_line(text) or 'no message'}")
    other = sorted({item["type"] for item in blocks if isinstance(item.get("type"), str) and item["type"] != "text"})
    output: dict[str, Any] = {}
    data = result.get("structuredContent")
    if isinstance(data, dict):
        output["result"] = data
    else:
        parsed = _parse_json(text) if text else None
        if isinstance(parsed, (dict, list)):
            output["result"] = parsed
        elif text.strip() or other:
            output["result"] = None
            output["text"] = text
        else:
            # Not an empty answer: a tool that finds nothing says so in its data.
            raise HslError(f"the answer of the {name} tool has no content that the script can read.")
    if other:
        output["other_content"] = other
    return output


def graphql_operations(document: str) -> set[str]:
    """Return the first word of each definition in a GraphQL document.

    A document is a list of definitions. The first word of a definition is
    its kind: ``query``, ``mutation``, ``subscription``, or ``fragment``. A
    query can also start with ``{`` and have no first word. A word in a
    string, in a comment, after the first word, or in braces is not a kind.

    >>> sorted(graphql_operations('query Q($id: String = "mutation") { target(id: $id) { mutation } }'))
    ['query']
    >>> sorted(graphql_operations("query mutation { id } fragment F on Mutation { id }"))
    ['fragment', 'query']
    >>> sorted(graphql_operations("# a comment\\rmutation { run }"))
    ['mutation']
    >>> sorted(graphql_operations("{ target { id } } subscription { events }"))
    ['subscription']
    """
    kinds: set[str] = set()
    depth = 0
    # True at the start of the document and after the end of a definition.
    at_start = True
    index = 0
    length = len(document)
    while index < length:
        char = document[index]
        if char == "#":
            # A comment ends at a line feed or at a carriage return.
            match = GRAPHQL_LINE_END.search(document, index)
            index = match.start() if match else length
        elif document.startswith('"""', index):
            end = index + 3
            while end < length and not document.startswith('"""', end):
                end += 4 if document.startswith('\\"""', end) else 1
            index = end + 3
        elif char == '"':
            end = index + 1
            while end < length and document[end] not in '"\n\r':
                end += 2 if document[end] == "\\" else 1
            index = end + 1
        elif char in "{([":
            depth += 1
            at_start = False
            index += 1
        elif char in "})]":
            depth -= 1
            # The closing brace of a selection set at the top level ends a
            # definition.
            at_start = depth <= 0 and char == "}"
            index += 1
        else:
            match = GRAPHQL_NAME.match(document, index)
            if match and at_start:
                kinds.add(match.group())
                at_start = False
            index = match.end() if match else index + 1
    return kinds


def check_graphql(document: Any) -> None:
    """Raise when a GraphQL document is not a read-only query."""
    if not isinstance(document, str):
        raise ArgumentsError("the GraphQL document must be a string.")
    refused = sorted(graphql_operations(document) - {"query", "fragment"})
    if refused:
        raise ArgumentsError(
            f"the GraphQL document has a definition that starts with {_one_line(refused[0], 40)}. "
            "This script sends only queries."
        )


def check_graphql_answer(answer: dict[str, Any]) -> None:
    """Raise when the result of a GraphQL tool says that the document failed.

    The Open Targets server reports a document that it cannot run in a normal
    tool result: ``status`` is ``error``, ``data`` is null, and ``message``
    has the cause. ``answer`` is a return value of ``read_result``.
    """
    result = answer.get("result")
    if not isinstance(result, dict):
        raise HslError(
            "the answer of the GraphQL tool is not a JSON object, so the script cannot tell if the document ran."
        )
    if result.get("status") == "error":
        kind = _one_line(str(result.get("error_type") or "error"), 80)
        raise HslError(f"the server did not run the GraphQL document ({kind}): {_one_line(str(result.get('message')))}")


def _pair(value: str, option: str) -> tuple[str, str]:
    name, separator, text = value.partition("=")
    if not separator or not ARGUMENT_NAME.fullmatch(name):
        raise ArgumentsError(f"{option} needs NAME=VALUE, and got {_one_line(value, 80)!r}.")
    return name, text


def _strict_json(text: str, where: str) -> Any:
    def refuse(constant: str) -> Any:
        raise ValueError(constant)

    try:
        return json.loads(text, parse_constant=refuse)
    except (ValueError, RecursionError):
        raise ArgumentsError(f"{where} is not valid JSON.") from None


def build_arguments(
    text_arguments: Sequence[str], json_arguments: Sequence[str], arguments_file: str | None
) -> dict[str, Any]:
    """Return the arguments of the tool from the command-line options."""
    arguments: dict[str, Any] = {}
    if arguments_file is not None:
        if text_arguments or json_arguments:
            raise ArgumentsError("give --args-file alone, not together with --arg or --json-arg.")
        try:
            with Path(arguments_file).open("rb") as file:
                # One byte more than the limit shows that the file is too large.
                raw = file.read(4 * MAX_ARGUMENT_BYTES + 1)
        except OSError as err:
            raise ArgumentsError(f"cannot read the file of --args-file: {err}.") from err
        if len(raw) > 4 * MAX_ARGUMENT_BYTES:
            raise ArgumentsError("the file of --args-file is too large to be the arguments of a tool.")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ArgumentsError("the file of --args-file is not UTF-8 text.") from None
        value = _strict_json(content, "the file of --args-file")
        if not isinstance(value, dict):
            raise ArgumentsError("the file of --args-file must have one JSON object.")
        arguments = value
    for option, values in (("--arg", text_arguments), ("--json-arg", json_arguments)):
        for item in values:
            name, text = _pair(item, option)
            if name in arguments:
                raise ArgumentsError(f"the argument {name} is given two times.")
            arguments[name] = text if option == "--arg" else _strict_json(text, f"the value of --json-arg {name}")
    try:
        # A number such as 1e400 is infinity in Python, which JSON does not have.
        size = len(json.dumps(arguments, allow_nan=False).encode("utf-8"))
    except (ValueError, RecursionError):
        raise ArgumentsError("the arguments have a number or a structure that JSON cannot hold.") from None
    if size > MAX_ARGUMENT_BYTES:
        raise ArgumentsError(
            f"the arguments are larger than {MAX_ARGUMENT_BYTES} bytes. Give a search term, an identifier, "
            "or a query, not a document."
        )
    return arguments


def check_arguments(tool: Mapping[str, Any], arguments: Mapping[str, Any]) -> None:
    """Raise when the arguments do not fit the input schema of the tool.

    The check covers the names only: a name that the schema does not have,
    and a required name that is missing. The server checks the values.
    """
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict):
        return
    properties = schema.get("properties")
    known = sorted(properties) if isinstance(properties, dict) else []
    extra = schema.get("additionalProperties")
    if isinstance(properties, dict) and extra is not True and not isinstance(extra, dict):
        unknown = sorted(set(arguments) - set(known))
        if unknown:
            raise ArgumentsError(
                f"the tool has no argument {', '.join(unknown)}. Its arguments are: {', '.join(known) or 'none'}."
            )
    required = schema.get("required")
    names = [name for name in (required if isinstance(required, list) else []) if isinstance(name, str)]
    missing = [name for name in names if name not in arguments]
    if missing:
        raise ArgumentsError(f"the tool needs the argument {', '.join(missing)}.")


def is_read_only(tool: Mapping[str, Any]) -> bool:
    annotations = tool.get("annotations")
    return isinstance(annotations, dict) and annotations.get("readOnlyHint") is True


def offered(client: McpClient, server: Server, name: str) -> dict[str, Any]:
    """Return the tool object of a reviewed tool. Raise when the server does
    not offer the tool or does not mark it as read-only."""
    if name not in server.tools:
        raise ArgumentsError(f"{_one_line(name, 80)} is not a tool that this script can call.")
    tool = client.list_tools().get(name)
    if tool is None:
        raise HslError(f"the server does not offer the tool {name} now.")
    if not is_read_only(tool):
        raise HslError(f"the server does not mark the tool {name} as read-only, so the script does not call it.")
    return tool


def _summary(description: Any) -> str | None:
    """Return the first paragraph of a tool description, as one line."""
    if not isinstance(description, str):
        return None
    return _one_line(description.strip().split("\n\n")[0], 300)


def run_servers() -> dict[str, Any]:
    return {
        "servers": [
            {"server": key, "has": server.title, "url": server.url, "tools": list(server.tools)}
            for key, server in SERVERS.items()
        ]
    }


def run_tools(client: McpClient, key: str, name: str | None) -> dict[str, Any]:
    server = SERVERS[key]
    if name is not None:
        tool = offered(client, server, name)
        return {
            "server": key,
            "tool": name,
            "description": tool.get("description"),
            "input_schema": tool.get("inputSchema"),
        }
    listed = client.list_tools()
    return {
        "server": key,
        "tools": [
            {"tool": tool, "summary": _summary(listed[tool].get("description"))}
            for tool in server.tools
            if tool in listed and is_read_only(listed[tool])
        ],
        # Reviewed tools that the script cannot call now.
        "not_offered_now": [tool for tool in server.tools if tool not in listed or not is_read_only(listed[tool])],
        # Tools of the server that are not in the list of this script.
        "not_reviewed": sorted(set(listed) - set(server.tools)),
    }


def run_call(client: McpClient, key: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    tool = offered(client, SERVERS[key], name)
    check_arguments(tool, arguments)
    answer = client.call_tool(name, arguments)
    if (key, name) in GRAPHQL_ARGUMENTS:
        check_graphql_answer(answer)
    return {"server": key, "tool": name, **answer}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hsl.py",
        description="Call the read-only tools of public health and life sciences MCP servers.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("servers", help="print the servers and the tools that the script can call")

    tools = commands.add_parser("tools", help="print the tools of one server, or the arguments of one tool")
    tools.add_argument("server", metavar="SERVER", choices=sorted(SERVERS), help=", ".join(sorted(SERVERS)))
    tools.add_argument("tool", metavar="TOOL", nargs="?", help="print the input schema of this tool")

    call = commands.add_parser("call", help="call one tool and print its result")
    call.add_argument("server", metavar="SERVER", choices=sorted(SERVERS), help=", ".join(sorted(SERVERS)))
    call.add_argument("tool", metavar="TOOL", help="a tool of the server; the servers command lists them")
    call.add_argument("--arg", action="append", default=[], metavar="NAME=TEXT", help="an argument that is a string")
    call.add_argument(
        "--json-arg",
        action="append",
        default=[],
        metavar="NAME=JSON",
        help="an argument that is a number, true, false, null, a list, or an object",
    )
    call.add_argument("--args-file", metavar="FILE", help="a file with one JSON object that has all the arguments")
    call.add_argument("--out", metavar="FILE", help="write the result to this file and print only its size")
    return parser


def _ascii_line(text: str) -> str:
    """Return the text with each character that is not printable ASCII as an
    escape. The console of the user may not have the characters, and control
    characters could change the terminal."""
    return "".join(ch if " " <= ch <= "~" else ch.encode("unicode_escape").decode("ascii") for ch in text)


def main(
    argv: Sequence[str] | None = None,
    transport: Transport = urllib_transport,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    out = stdout or sys.stdout
    try:
        if args.command == "servers":
            result = run_servers()
        else:
            server = SERVERS[args.server]
            if args.tool is not None and args.tool not in server.tools:
                raise ArgumentsError(
                    f"{_one_line(args.tool, 80)} is not a tool of {args.server} that this script can call. "
                    f"Its tools are: {', '.join(server.tools)}."
                )
            arguments: dict[str, Any] = {}
            if args.command == "call":
                arguments = build_arguments(args.arg, args.json_arg, args.args_file)
                graphql_argument = GRAPHQL_ARGUMENTS.get((args.server, args.tool))
                if graphql_argument is not None:
                    check_graphql(arguments.get(graphql_argument))
            client = McpClient(server.url, transport)
            client.initialize()
            if args.command == "tools":
                result = run_tools(client, args.server, args.tool)
            else:
                result = run_call(client, args.server, args.tool, arguments)
        text = json.dumps(result, indent=2)
        if args.command == "call" and args.out:
            try:
                Path(args.out).write_text(text + "\n", encoding="utf-8")
            except OSError as err:
                raise HslError(f"cannot write the file of --out: {err}.") from err
            text = json.dumps(
                {"server": args.server, "tool": args.tool, "written_to": args.out, "characters": len(text)}, indent=2
            )
    except HslError as err:
        print(f"hsl.py: {_ascii_line(str(err))}", file=stderr or sys.stderr)
        return err.exit_code
    print(text, file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
