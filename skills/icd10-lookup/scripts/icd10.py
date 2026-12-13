"""Look up, validate, and search U.S. ICD-10 codes on the Anthropic ICD-10 Codes
server.

Usage:
    python scripts/icd10.py code CODE [--type diagnosis|procedure]
                                 [--as-of YYYY-MM-DD]
    python scripts/icd10.py search QUERY --type diagnosis|procedure
                                 [--by description|code] [--exact] [--limit N]
                                 [--include-non-billable] [--as-of YYYY-MM-DD]

The server is a public MCP (Model Context Protocol) server that needs no
sign-in. It serves ICD-10-CM diagnosis codes and ICD-10-PCS inpatient
procedure codes. This script is a small MCP client: it sends JSON-RPC
messages over HTTPS and uses only the Python standard library.

The script sends the code or the search words, the code type, and the date
of ``--as-of`` when it is given. It sends nothing else about the user. Do
not put a patient name, a record number, or a chart note in ``CODE`` or
``QUERY``.

``code`` looks up one code and validates it. The server finds a diagnosis
code only in its dotted form, so for a code with no dot, such as ``E119``,
the script also tries ``E11.9``. With no ``--type``, the script looks in the
diagnosis codes when the code starts with a letter, as every diagnosis code
does. It looks in the procedure codes when the code has no dot, because no
procedure code has one. A code with no dot that starts with a letter can be
in both code sets: ``B02`` is a diagnosis code and the header of a group of
procedure codes. The script prints every match. With ``--type``, it looks in
that code set only.

``search`` finds codes by the words of their description, or with
``--by code`` by the start of the code. ``--type`` is required, because the
server searches the diagnosis codes when no type is given. ``--exact`` finds
only the code that equals ``QUERY``. The server returns at most ``--limit``
results (default 20, maximum 200). A description search returns only codes
that are valid for HIPAA transactions unless ``--include-non-billable`` is
given. A code search returns every code that fits, and ``billable_only`` is
false in its output.

``--as-of`` is the date of service. With it, the server also reports whether
each code was in effect on that date.

The script prints one JSON object. ``code_set_release`` is the release that
the server serves, for example ``FY2027``, read from the description of the
server tool. It is ``null`` when the description does not give the release.
For ``code``, ``matches`` has one entry for each code set that has the code,
with the answers of the server tools ``lookup_code`` and ``validate_code``.
``tried`` lists each code set and code form that the script looked up. For
``search``, ``results`` has the answer of the server tool ``search_codes``,
and ``limit_reached`` is true when the server can have more results than it
returned.

A code that the server does not have is an answer, not an error: ``found``
is false and the exit code is 0. When any request fails, the script prints
no result, so that a failure is never read as "not found".

Exit codes:
    0  The server answered.
    1  The server answered with an error, or with a message that this
       script cannot read.
    2  The arguments are not valid.
    3  The server did not answer: the network is blocked, or the server or
       Cloudflare in front of it refused or limited the request.

The script identifies itself to the server with the User-Agent
``icd10-lookup/VERSION``. After a refusal it stops: it sends no second
request with a different identity, and it does not try to pass a Cloudflare
challenge.
"""

from __future__ import annotations

import argparse
import datetime
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from email.message import Message
from typing import IO, Any, NamedTuple, Protocol, TextIO

ENDPOINT = "https://hcls.mcp.claude.com/icd10_codes/mcp"

# The name and version of this client. The version is the version of this
# script, not of the plugin that packages it.
CLIENT_NAME = "icd10-lookup"
CLIENT_VERSION = "1.0"
# The default User-Agent of urllib, "Python-urllib/3.x", gets HTTP 403 with
# Cloudflare error 1010 from this server.
USER_AGENT = f"{CLIENT_NAME}/{CLIENT_VERSION}"

# The MCP protocol version that this client asks for.
PROTOCOL_VERSION = "2025-06-18"

# Seconds that one read from the network can take.
SOCKET_TIMEOUT = 20.0
# Seconds that the whole answer to one request can take. A server can keep a
# stream of events open, so the socket timeout alone is not a limit.
REQUEST_DEADLINE = 30.0
# The largest answer that the script reads. 200 search results are about
# 80 kB.
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

EXIT_ERROR = 1
EXIT_UNAVAILABLE = 3

CODE_SETS = {"diagnosis": "ICD-10-CM", "procedure": "ICD-10-PCS"}

# The release in a tool description, as in "FY2027 code set". The pattern
# needs the words "code set", so that it does not match the first year of the
# code history, which the same description gives as "from FY2020".
RELEASE = re.compile(r"\bFY(\d{4}) code set\b")

# A full or partial code: letters, digits, and the dot of a diagnosis code.
# The longest code is a diagnosis code of 7 characters plus the dot.
CODE = re.compile(r"[A-Za-z0-9.]{1,8}")
MAX_QUERY_CHARS = 100


class Icd10Error(Exception):
    """The server answered with an error, or with a message that the script
    cannot read."""

    exit_code = EXIT_ERROR


class UnavailableError(Icd10Error):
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
        reason = getattr(err, "reason", err)
        raise UnavailableError(
            f"cannot reach the server: {reason}. A sandbox or a firewall can block network access."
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
            raise Icd10Error(f"the answer of the server is larger than {MAX_RESPONSE_BYTES} bytes.")
        pending += chunk
        if pending.endswith(b"\n"):
            yield pending
            pending = b""


def _parse_json(text: str) -> Any:
    """Return the parsed JSON, or None when the text is not JSON."""
    try:
        return json.loads(text)
    except ValueError:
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
    if 300 <= status < 400:
        return UnavailableError(
            f"the server redirected the request (HTTP {status}). The script follows no redirect, "
            "so that the request goes to the endpoint only."
        )
    return UnavailableError(f"the server returned HTTP {status}.")


class McpClient:
    """A client for the tools of one MCP server over Streamable HTTP.

    Call ``initialize`` once before any other method.
    """

    def __init__(
        self,
        transport: Transport = urllib_transport,
        endpoint: str = ENDPOINT,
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

    def _refuse(self, response: HttpResponse, deadline: float) -> UnavailableError:
        try:
            body = b"".join(self._body(response, deadline)).decode("utf-8", "replace")
        except Icd10Error:
            body = ""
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
                raise Icd10Error(f"the server accepted the {method} request (HTTP 202) and sent no answer.")
            if response.status != 200:
                raise self._refuse(response, deadline)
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
            raise Icd10Error(f"the server sent no JSON-RPC answer to the {method} request.")
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session["Mcp-Session-Id"] = session_id
        if "error" in message:
            error = message["error"] if isinstance(message["error"], dict) else {}
            text = str(error.get("message", ""))[:300]
            raise Icd10Error(f"the server returned JSON-RPC error {error.get('code')} for {method}: {text}")
        result = message["result"]
        if not isinstance(result, dict):
            raise Icd10Error(f"the result of the {method} request is not a JSON object.")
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
            raise Icd10Error("the server does not offer tools.")
        # The server answers with the protocol version that it uses. Later
        # requests give that version in a header.
        version = result.get("protocolVersion")
        if not isinstance(version, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", version):
            raise Icd10Error("the server gave no valid protocol version.")
        self._session["MCP-Protocol-Version"] = version
        self._notify("notifications/initialized")

    def tool_description(self, name: str) -> str | None:
        """Return the description that the server gives for a tool."""
        tools = self._request("tools/list").get("tools")
        for tool in tools if isinstance(tools, list) else []:
            if isinstance(tool, dict) and tool.get("name") == name:
                description = tool.get("description")
                return description if isinstance(description, str) else None
        return None

    def call_tool(self, name: str, arguments: dict[str, Any], required: str) -> dict[str, Any]:
        """Call a tool and return its result object.

        ``required`` is a field that a valid result of the tool has. Raise
        when the tool reports an error or the result does not have the field.
        """
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        content = result.get("content")
        text = "\n".join(
            item["text"]
            for item in (content if isinstance(content, list) else [])
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str)
        )
        if result.get("isError"):
            raise Icd10Error(f"the {name} tool reported an error: {text[:300]}")
        # A server on an older protocol version gives the result only as
        # JSON text.
        data = result.get("structuredContent")
        if not isinstance(data, dict):
            data = _parse_json(text)
        if not isinstance(data, dict) or required not in data:
            raise Icd10Error(f"the {name} tool returned a result with no `{required}` field.")
        return data


def release_of(description: str | None) -> str | None:
    """Return the release in a tool description, such as "FY2027".

    >>> release_of("Returns details (FY2027 code set; history tracked from FY2020).")
    'FY2027'
    >>> release_of("History from FY2020.") is None
    True
    """
    match = RELEASE.search(description or "")
    return f"FY{match.group(1)}" if match else None


def with_dot(code: str) -> str | None:
    """Return a diagnosis code with its dot, or None when no dot is missing.

    The dot of an ICD-10-CM code follows the third character.

    >>> with_dot("E119")
    'E11.9'
    >>> with_dot("E11.9") is None
    True
    >>> with_dot("E11") is None
    True
    """
    if "." in code or len(code) <= 3:
        return None
    return f"{code[:3]}.{code[3:]}"


def code_candidates(code: str, code_type: str | None) -> list[tuple[str, str]]:
    """Return the (code type, code) pairs to look up, in order.

    With no code type, a code is looked up as a diagnosis code when it starts
    with a letter, as every ICD-10-CM code does, and as a procedure code when
    it has no dot, because no ICD-10-PCS code has one.

    >>> code_candidates("E11.9", None)
    [('diagnosis', 'E11.9')]
    >>> code_candidates("E119", None)
    [('diagnosis', 'E119'), ('diagnosis', 'E11.9'), ('procedure', 'E119')]
    >>> code_candidates("B02", None)
    [('diagnosis', 'B02'), ('procedure', 'B02')]
    >>> code_candidates("0DTJ4ZZ", None)
    [('procedure', '0DTJ4ZZ')]
    >>> code_candidates("001", None)
    [('procedure', '001')]
    >>> code_candidates("0DTJ4ZZ", "diagnosis")
    [('diagnosis', '0DTJ4ZZ'), ('diagnosis', '0DT.J4ZZ')]
    """
    starts_with_digit = code[0].isdigit()
    pairs: list[tuple[str, str]] = []
    if code_type == "diagnosis" or (code_type is None and not starts_with_digit):
        pairs.append(("diagnosis", code))
        dotted = with_dot(code)
        if dotted:
            pairs.append(("diagnosis", dotted))
    if code_type == "procedure" or (code_type is None and (starts_with_digit or "." not in code)):
        pairs.append(("procedure", code))
    return pairs


def _flag(data: dict[str, Any], field: str, tool: str) -> bool:
    """Return a true-or-false field of a tool result.

    Raise when the value is not a JSON boolean. A value such as null or
    "false" must not be read as an answer.
    """
    value = data[field]
    if not isinstance(value, bool):
        raise Icd10Error(f"the {tool} tool returned a `{field}` field that is not true or false.")
    return value


def _arguments(**values: Any) -> dict[str, Any]:
    """Leave out the arguments that have no value, such as a date that the
    user did not give."""
    return {name: value for name, value in values.items() if value is not None}


def run_code(client: McpClient, code: str, code_type: str | None, as_of: str | None) -> dict[str, Any]:
    """Look up and validate one code. Return the object to print."""
    release = release_of(client.tool_description("lookup_code"))
    tried: list[dict[str, str]] = []
    matches: list[dict[str, Any]] = []
    found_types: set[str] = set()
    for kind, candidate in code_candidates(code.upper(), code_type):
        if kind in found_types:
            # The form with a dot is for a code that the server does not
            # find as it was given.
            continue
        tried.append({"code_set": CODE_SETS[kind], "code": candidate})
        arguments = _arguments(code=candidate, code_type=kind, as_of=as_of)
        lookup = client.call_tool("lookup_code", arguments, "found")
        if not _flag(lookup, "found", "lookup_code"):
            continue
        found_types.add(kind)
        validation = client.call_tool("validate_code", arguments, "exists")
        details = lookup.get("code")
        answered = [details.get("code") if isinstance(details, dict) else None, validation.get("code")]
        # Both answers must be about the code that the script asked for.
        if (
            not _flag(validation, "exists", "validate_code")
            or [str(code).upper() for code in answered] != [candidate] * 2
        ):
            raise Icd10Error(f"the answers of lookup_code and validate_code for {candidate} do not agree.")
        matches.append(
            {"code_set": CODE_SETS[kind], "code_used": candidate, "lookup": lookup, "validation": validation}
        )
    return {
        "command": "code",
        "requested_code": code,
        "as_of": as_of,
        "code_set_release": release,
        "found": bool(matches),
        "tried": tried,
        "matches": matches,
    }


def run_search(
    client: McpClient,
    query: str,
    code_type: str,
    search_by: str,
    exact: bool,
    limit: int,
    billable_only: bool,
    as_of: str | None,
) -> dict[str, Any]:
    """Search one code set. Return the object to print."""
    release = release_of(client.tool_description("search_codes"))
    # The server filters only a description search. A code search also
    # returns the category headers.
    billable_only = billable_only and search_by == "description"
    queries = [query]
    dotted = with_dot(query) if search_by == "code" and code_type == "diagnosis" else None
    if dotted:
        queries.append(dotted)
    for query_used in queries:
        result = client.call_tool(
            "search_codes",
            _arguments(
                query=query_used,
                code_type=code_type,
                search_by=search_by,
                exact=exact if search_by == "code" else None,
                valid_for_hipaa_only=billable_only if search_by == "description" else None,
                limit=limit,
                as_of=as_of,
            ),
            "results",
        )
        results = result["results"]
        if not isinstance(results, list):
            raise Icd10Error("the search_codes tool returned results that are not a list.")
        if results:
            break
    return {
        "command": "search",
        "query": query,
        "query_used": query_used,
        "code_set": CODE_SETS[code_type],
        "search_by": search_by,
        "exact": exact,
        "billable_only": billable_only,
        "as_of": as_of,
        "code_set_release": release,
        "limit": limit,
        "count": len(results),
        "limit_reached": len(results) >= limit,
        "results": results,
        "description_note": result.get("description_note"),
    }


def _date(value: str) -> str:
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        datetime.date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a date of the form YYYY-MM-DD") from None
    return value


def _limit(value: str) -> int:
    if not value.isdigit() or not 1 <= int(value) <= 200:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number from 1 to 200")
    return int(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="icd10.py",
        description="Look up, validate, and search ICD-10-CM and ICD-10-PCS codes on the Anthropic ICD-10 Codes server.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    code = commands.add_parser("code", help="look up and validate one code")
    code.add_argument("code", metavar="CODE", help="the code, for example E11.9 or 0DTJ4ZZ")
    code.add_argument(
        "--type", choices=sorted(CODE_SETS), help="look only in this code set (default: every set that fits the code)"
    )
    code.add_argument("--as-of", type=_date, metavar="YYYY-MM-DD", help="the date of service")

    search = commands.add_parser("search", help="search the codes of one code set")
    search.add_argument("query", metavar="QUERY", help="words of a description, or the start of a code with --by code")
    search.add_argument("--type", choices=sorted(CODE_SETS), required=True, help="the code set to search")
    search.add_argument("--by", choices=["description", "code"], default="description", help="what QUERY is")
    search.add_argument("--exact", action="store_true", help="with --by code: find only the code that equals QUERY")
    search.add_argument("--limit", type=_limit, default=20, metavar="N", help="the most results, 1 to 200 (default 20)")
    search.add_argument(
        "--include-non-billable",
        action="store_true",
        help="with --by description: also return codes that are not valid for HIPAA transactions",
    )
    search.add_argument("--as-of", type=_date, metavar="YYYY-MM-DD", help="the date of service")
    return parser


def main(
    argv: Sequence[str] | None = None,
    transport: Transport = urllib_transport,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "code":
        args.code = args.code.strip()
        if not CODE.fullmatch(args.code):
            parser.error("CODE must be 1 to 8 letters, digits, and dots, for example E11.9 or 0DTJ4ZZ")
    else:
        args.query = " ".join(args.query.split())
        if not args.query:
            parser.error("QUERY is empty")
        if len(args.query) > MAX_QUERY_CHARS:
            parser.error(f"QUERY is longer than {MAX_QUERY_CHARS} characters; give a short clinical term, not a note")
        if args.by == "code" and not CODE.fullmatch(args.query):
            parser.error("with --by code, QUERY must be 1 to 8 letters, digits, and dots")
        if args.exact and args.by != "code":
            parser.error("--exact needs --by code")

    client = McpClient(transport)
    try:
        client.initialize()
        if args.command == "code":
            result = run_code(client, args.code, args.type, args.as_of)
        else:
            result = run_search(
                client,
                args.query,
                args.type,
                args.by,
                args.exact,
                args.limit,
                not args.include_non_billable,
                args.as_of,
            )
    except Icd10Error as err:
        # A message can have text of the server or of the system. Print it
        # as one line of ASCII: the console of the user may not have the
        # characters, and control characters could change the terminal.
        message = "".join(ch if " " <= ch <= "~" else ch.encode("unicode_escape").decode("ascii") for ch in str(err))
        print(f"icd10.py: {message}", file=stderr or sys.stderr)
        return err.exit_code
    print(json.dumps(result, indent=2), file=stdout or sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
