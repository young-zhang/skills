"""Tests for .agents/skills/check-mcp/scripts/mcp_state.py.

The tests send nothing to a real server. Made-up servers answer the JSON-RPC
requests in the test process. The last tests check the MCP.md files of the
repository against their snapshots and against the bundled scripts of the
skills, with no network access.

Run from the repository root:

    make test

or, without Make:

    uv run tests/check-mcp/test_mcp_state.py
"""

from __future__ import annotations

import doctest
import io
import json
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / ".agents" / "skills" / "check-mcp" / "scripts"))
sys.path.insert(0, str(REPO / "skills" / "health-science" / "health-science-lookup" / "scripts"))
sys.path.insert(0, str(REPO / "skills" / "health-science" / "icd10-lookup" / "scripts"))
sys.path.insert(0, str(REPO / "skills" / "utilities" / "reflow" / "scripts"))

import hsl
import icd10
import mcp_state
import reflow

URL_A = "https://a.example/mcp"
URL_B = "https://b.example/mcp"
RECORD = f"""\
# MCP servers

- Client protocol version: `2025-06-18`

## server-a

- URL: `{URL_A}`

## server-b

- URL: `{URL_B}`
"""


def json_response(value: Any, status: int = 200, headers: dict[str, str] | None = None) -> mcp_state.HttpResponse:
    body = b"" if value is None else json.dumps(value).encode()
    return mcp_state.HttpResponse(status, {"content-type": "application/json", **(headers or {})}, io.BytesIO(body))


def error_reply(status: int, **fields: Any) -> Callable[[dict[str, Any]], mcp_state.HttpResponse]:
    """Return a reply that answers with a JSON-RPC error and an HTTP status.
    The message has the id of the request, unless ``fields`` gives another."""

    def reply(payload: dict[str, Any]) -> mcp_state.HttpResponse:
        error = {"code": -32000, "message": "made up"}
        return json_response({"jsonrpc": "2.0", "id": payload["id"], "error": error, **fields}, status)

    return reply


def message_reply(status: int, **members: Any) -> Callable[[dict[str, Any]], mcp_state.HttpResponse]:
    """Return a reply with the id of the request, the members, and an HTTP
    status."""

    def reply(payload: dict[str, Any]) -> mcp_state.HttpResponse:
        return json_response({"jsonrpc": "2.0", "id": payload["id"], **members}, status)

    return reply


def empty_reply(
    status: int, headers: dict[str, str] | None = None
) -> Callable[[dict[str, Any]], mcp_state.HttpResponse]:
    """Return a reply with an HTTP status, the headers, and no body."""

    def reply(payload: dict[str, Any]) -> mcp_state.HttpResponse:
        return json_response(None, status, headers)

    return reply


class OpenStream:
    """A stream that stays open: a read after the last line fails the test.

    Like a file object, a read returns at most ``size`` bytes of a line.
    """

    def __init__(self, body: bytes) -> None:
        self._lines = body.splitlines(keepends=True)

    def readline(self, size: int = -1, /) -> bytes:
        if not self._lines:
            raise AssertionError("the script read the stream after the answer")
        line = self._lines.pop(0)
        if 0 <= size < len(line):
            self._lines.insert(0, line[size:])
            line = line[:size]
        return line

    def close(self) -> None:
        pass


class FakeServer:
    """Answers initialize, tools/list, and server/discover as an MCP server
    on protocol 2025-11-25 does."""

    def __init__(self) -> None:
        self.supported = ["2025-03-26", "2025-06-18", "2025-11-25"]
        self.server_info: dict[str, Any] = {"name": "fake", "version": "1.0.0"}
        self.instructions: str | None = "Use the tools."
        self.tools: list[dict[str, Any]] = [
            {
                "name": "lookup",
                "description": "Look up a record.",
                "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
                "annotations": {"readOnlyHint": True},
            }
        ]
        # The result of server/discover. None: the server rejects the version
        # header with an error that lists its versions.
        self.discover_result: dict[str, Any] | None = None
        self.init_error: dict[str, Any] | None = None
        self.page_size: int | None = None
        self.event_streams = False
        self.down = False
        # Replaces the answer to one method: method -> function from the
        # request payload to the HTTP response.
        self.replies: dict[str, Callable[[dict[str, Any]], mcp_state.HttpResponse]] = {}
        self.requests: list[tuple[dict[str, Any], dict[str, str]]] = []

    def reply(self, payload: dict[str, Any], **member: Any) -> mcp_state.HttpResponse:
        message = {"jsonrpc": "2.0", "id": payload["id"], **member}
        if self.event_streams:
            notice = json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}})
            body = f"event: message\ndata: {notice}\n\nevent: message\ndata: {json.dumps(message)}\n\n".encode()
            return mcp_state.HttpResponse(200, {"content-type": "text/event-stream"}, OpenStream(body))
        return json_response(message, headers={"mcp-session-id": "session-1"})

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> mcp_state.HttpResponse:
        if self.down:
            raise mcp_state.ServerError("no HTTP answer: connection refused")
        payload = json.loads(body)
        self.requests.append((payload, headers))
        method = payload["method"]
        if method in self.replies:
            return self.replies[method](payload)
        if "id" not in payload:
            return json_response(None, status=202)
        if method == "initialize":
            if self.init_error is not None:
                return self.reply(payload, error=self.init_error)
            requested = payload["params"]["protocolVersion"]
            result: dict[str, Any] = {
                "protocolVersion": requested if requested in self.supported else self.supported[-1],
                "capabilities": {"tools": {}},
                "serverInfo": self.server_info,
            }
            if self.instructions is not None:
                result["instructions"] = self.instructions
            return self.reply(payload, result=result)
        if method == "tools/list":
            start = int(payload["params"].get("cursor", "0"))
            end = len(self.tools) if self.page_size is None else start + self.page_size
            page: dict[str, Any] = {"tools": self.tools[start:end]}
            if end < len(self.tools):
                page["nextCursor"] = str(end)
            return self.reply(payload, result=page)
        if method == "server/discover":
            if self.discover_result is not None:
                return self.reply(payload, result=self.discover_result)
            message = (
                f"Bad Request: Unsupported protocol version: {headers['MCP-Protocol-Version']}. "
                f"Supported versions: {', '.join(self.supported)}"
            )
            error = {"jsonrpc": "2.0", "id": "server-error", "error": {"code": -32600, "message": message}}
            return json_response(error, status=400)
        return self.reply(payload, error={"code": -32601, "message": "Method not found"})


class Network:
    """A transport that sends each request to the made-up server of its URL."""

    def __init__(self) -> None:
        self.servers = {URL_A: FakeServer(), URL_B: FakeServer()}

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> mcp_state.HttpResponse:
        return self.servers[url](url, headers, body, timeout)


class RecordTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.snapshots = root / "snapshots"
        self.record = root / "my-skill" / "MCP.md"
        self.record.parent.mkdir()
        self.record.write_text(RECORD, encoding="utf-8")
        self.network = Network()
        self.a = self.network.servers[URL_A]
        self.b = self.network.servers[URL_B]

    def run_script(self, *options: str, today: str = "2026-12-13") -> tuple[int, str]:
        out = io.StringIO()
        argv = [*options, "--snapshots", str(self.snapshots), str(self.record)]
        code = mcp_state.main(argv, transport=self.network, today=today, stdout=out)
        return code, out.getvalue()

    def text(self) -> str:
        return self.record.read_text(encoding="utf-8")

    def snapshot(self, key: str) -> dict[str, Any]:
        value: dict[str, Any] = json.loads((self.snapshots / "my-skill" / f"{key}.json").read_text(encoding="utf-8"))
        self.assertIsInstance(value, dict)
        return value

    def section(self, key: str) -> str:
        return self.text().split(f"## {key}\n", 1)[1].split("\n## ", 1)[0]


class WriteTests(RecordTestCase):
    def test_write_records_each_server(self) -> None:
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertIn("server-a: no snapshot yet", output)
        digest = mcp_state._digest(self.a.tools[0])
        expected = f"""
- URL: `{URL_A}`
- Recorded: 2026-12-13
- Server: `fake`, version `1.0.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `{mcp_state._digest("Use the tools.")}`
- Tools: 1
  - `lookup`: SHA-256 `{digest}`
"""
        self.assertEqual(self.section("server-a"), expected)
        self.assertIn("- Client protocol version: `2025-06-18`.", self.text())
        self.assertIn(".agents/skills/check-mcp/snapshots/my-skill/", self.text())
        snapshot = self.snapshot("server-a")
        self.assertEqual(snapshot["tools"]["result"]["lookup"], self.a.tools[0])
        self.assertEqual(snapshot["initialize"]["result"]["instructions"], "Use the tools.")

    def test_a_check_after_a_write_finds_no_change(self) -> None:
        self.run_script("--write")
        before = self.text()
        code, output = self.run_script(today="2026-12-20")
        self.assertEqual(code, 0, output)
        self.assertIn("server-a: no change", output)
        self.assertEqual(self.text(), before)

    def test_a_write_with_no_change_keeps_the_date(self) -> None:
        self.run_script("--write")
        code, _ = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, 0)
        self.assertIn("- Recorded: 2026-12-13", self.section("server-a"))

    def test_a_write_after_a_change_sets_the_date_of_that_server_only(self) -> None:
        self.run_script("--write")
        self.a.server_info = {"name": "fake", "version": "1.1.0"}
        code, output = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, 0, output)
        self.assertIn("- Recorded: 2026-12-20", self.section("server-a"))
        self.assertIn("version `1.1.0`", self.section("server-a"))
        self.assertIn("- Recorded: 2026-12-13", self.section("server-b"))
        self.assertEqual(self.snapshot("server-a")["initialize"]["result"]["serverInfo"]["version"], "1.1.0")

    def test_a_lone_surrogate_in_an_answer_is_recorded(self) -> None:
        # JSON allows the escape of a lone surrogate, and UTF-8 does not.
        self.a.tools[0]["description"] = "Look up " + chr(0xD800)
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertEqual(
            self.snapshot("server-a")["tools"]["result"]["lookup"]["description"], "Look up " + chr(0xD800)
        )
        self.assertIn(f"`lookup`: SHA-256 `{mcp_state._digest(self.a.tools[0])}`", self.text())

    def test_a_file_that_cannot_be_written_is_found_again(self) -> None:
        self.run_script("--write")
        before = self.snapshot("server-a")
        self.a.server_info = {"name": "fake", "version": "2.0.0"}

        def deny_record(file: Any, *args: Any, **kwargs: Any) -> Any:
            if Path(file) == self.record:
                raise PermissionError("denied")
            return open(file, *args, **kwargs)

        with mock.patch.object(mcp_state, "open", deny_record, create=True):
            code, output = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, mcp_state.EXIT_INVALID, output)
        self.assertIn("mcp_state.py: cannot write", output)
        # The script writes the snapshots after MCP_FILE, so the next run
        # finds the change again, and --write sets its date.
        self.assertEqual(self.snapshot("server-a"), before)
        code, output = self.run_script(today="2026-12-21")
        self.assertEqual(code, mcp_state.EXIT_CHANGED, output)
        self.assertIn("server-a: changed", output)
        code, output = self.run_script("--write", today="2026-12-21")
        self.assertEqual(code, 0, output)
        self.assertIn("- Recorded: 2026-12-21", self.section("server-a"))

    def test_the_file_ends_with_one_line_end_and_has_only_ascii(self) -> None:
        self.a.instructions = "Use the tools \u2265 once."
        self.run_script("--write")
        self.assertTrue(self.text().endswith("`\n"))
        self.assertTrue(self.text().isascii())
        self.assertTrue((self.snapshots / "my-skill" / "server-a.json").read_text(encoding="utf-8").isascii())


class CheckTests(RecordTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_script("--write")
        self.before = self.text()
        self.snapshot_before = self.snapshot("server-a")

    def assert_nothing_written(self) -> None:
        self.assertEqual(self.text(), self.before)
        self.assertEqual(self.snapshot("server-a"), self.snapshot_before)

    def test_a_changed_description_is_reported_as_a_diff(self) -> None:
        self.a.tools[0]["description"] = "Look up one record."
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED)
        self.assertIn("server-a: changed", output)
        self.assertIn("  changed: tool lookup: description", output)
        self.assertIn("    -Look up a record.", output)
        self.assertIn("    +Look up one record.", output)
        self.assertIn("server-b: no change", output)
        self.assertIn("differs from the text that --write writes", output)
        self.assert_nothing_written()

    def test_a_changed_schema_is_reported_as_a_diff_of_the_json(self) -> None:
        self.a.tools[0]["inputSchema"]["required"] = ["id", "kind"]
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED)
        self.assertIn("  changed: tool lookup: inputSchema", output)
        self.assertIn('+    "kind"', output)

    def test_added_and_removed_tools_are_listed(self) -> None:
        self.a.tools = [{"name": "search", "description": "Search the records.", "inputSchema": {"type": "object"}}]
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED)
        self.assertIn("  tools added: search", output)
        self.assertIn("  tools removed: lookup", output)
        self.assertIn("  added: tool search: description\n    + Search the records.", output)
        self.assertIn("  removed: tool lookup: description", output)

    def test_a_dropped_client_version_shows_in_the_answer_to_initialize(self) -> None:
        self.a.supported = ["2025-11-25"]
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertIn("- Answer to `initialize` with `2025-06-18`: `2025-11-25`", self.section("server-a"))
        # The rest of the session uses the version that the server gave.
        listing = [headers for payload, headers in self.a.requests if payload["method"] == "tools/list"]
        self.assertEqual(listing[-1]["MCP-Protocol-Version"], "2025-11-25")

    def test_a_hand_edit_is_reported(self) -> None:
        self.record.write_text(self.before.replace("- Tools: 1", "- Tools: 2"), encoding="utf-8")
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED)
        self.assertIn("server-a: no change", output)
        self.assertIn("  --- file", output)
        self.assertIn("  -- Tools: 2", output)
        self.assertIn("  +- Tools: 1", output)

    def test_a_server_that_does_not_answer_keeps_its_record(self) -> None:
        self.a.down = True
        self.b.server_info = {"name": "fake", "version": "2.0.0"}
        code, output = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, mcp_state.EXIT_NO_ANSWER)
        self.assertIn("server-a: the server did not answer: no HTTP answer: connection refused", output)
        self.assertEqual(self.snapshot("server-a"), self.snapshot_before)
        self.assertIn("- Recorded: 2026-12-13", self.section("server-a"))
        self.assertIn("version `2.0.0`", self.section("server-b"))

    def test_server_text_cannot_change_the_terminal(self) -> None:
        self.a.tools[0]["description"] = "Look up \x1b[31ma record\u202e."
        _, output = self.run_script()
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\u202e", output)
        self.assertIn("+Look up \\x1b[31ma record\\u202e.", output)

    def test_a_refusal_or_a_failure_with_a_json_rpc_error_changes_nothing(self) -> None:
        # HTTP 404 in a session means that the session ended. A plain HTTP 403
        # can come from a firewall that blocks the client.
        for status in (403, 404, 429, 503):
            with self.subTest(status):
                self.a.replies["tools/list"] = error_reply(status)
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
                self.assertIn(
                    f"server-a: the server did not answer: the server answered tools/list with HTTP {status}", output
                )
                self.assert_nothing_written()

    def test_a_server_that_asks_for_sign_in_keeps_its_record(self) -> None:
        challenge = {"www-authenticate": 'Bearer resource_metadata="https://a.example/.well-known/x"'}
        cases = [
            ("initialize", 401, {}, "the server answered initialize with HTTP 401"),
            ("initialize", 401, challenge, "the server answered initialize with HTTP 401"),
            ("tools/list", 403, challenge, "the server answered tools/list with HTTP 403"),
            (
                "notifications/initialized",
                401,
                challenge,
                "the server answered the notifications/initialized notification with HTTP 401",
            ),
        ]
        for method, status, headers, message in cases:
            with self.subTest(method=method, status=status, headers=headers):
                self.a.replies = {method: empty_reply(status, headers)}
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_SIGN_IN, output)
                self.assertIn(f"server-a: the server asks for sign-in: {message}", output)
                self.assert_nothing_written()

    def test_sign_in_with_a_json_rpc_error_or_on_a_later_page_is_sign_in(self) -> None:
        self.a.tools.append({**self.a.tools[0], "name": "another"})
        self.a.page_size = 1
        normal = self.a.replies.copy()

        def second_page(payload: dict[str, Any]) -> mcp_state.HttpResponse:
            if "cursor" in payload["params"]:
                return empty_reply(401)(payload)
            return self.a.reply(payload, result={"tools": self.a.tools[:1], "nextCursor": "1"})

        cases = {"a JSON-RPC error": error_reply(401), "a later page": second_page}
        for name, reply in cases.items():
            with self.subTest(name):
                self.a.replies = {**normal, "tools/list": reply}
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_SIGN_IN, output)
                self.assertIn("server-a: the server asks for sign-in: the server answered tools/list", output)
                self.assert_nothing_written()

    def test_a_failed_request_with_the_latest_version_does_not_hide_a_change(self) -> None:
        # The bundled scripts do not send the requests with the latest
        # protocol version. When one of them fails, the script compares and
        # writes the other answers, and keeps the recorded answer of that
        # request.
        latest = mcp_state.LATEST_PROTOCOL_VERSION

        def latest_initialize(payload: dict[str, Any]) -> mcp_state.HttpResponse:
            if payload["params"]["protocolVersion"] == latest:
                return empty_reply(401)(payload)
            result: dict[str, Any] = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": self.a.server_info,
                "instructions": self.a.instructions,
            }
            return self.a.reply(payload, result=result)

        cases = [
            ("initialize", latest_initialize, "initialize_latest", "asks for sign-in", mcp_state.EXIT_SIGN_IN),
            ("server/discover", empty_reply(401), "discover", "asks for sign-in", mcp_state.EXIT_SIGN_IN),
            ("server/discover", empty_reply(405), "discover", "did not answer", mcp_state.EXIT_NO_ANSWER),
        ]
        self.a.server_info = {"name": "fake", "version": "2.0.0"}
        snapshot_path = self.snapshots / "my-skill" / "server-a.json"
        for method, reply, key, problem, exit_code in cases:
            with self.subTest(method=method, exit_code=exit_code):
                self.a.replies = {method: reply}
                code, output = self.run_script()
                self.assertEqual(code, exit_code, output)
                self.assertIn(
                    f"server-a: the server {problem} with protocol version {latest}: "
                    f"the server answered {method} with HTTP",
                    output,
                )
                self.assertIn("server-a: changed\n  changed: initialize: serverInfo\n", output)
                self.assertNotIn("changed: server/discover", output)
                self.assertNotIn("changed: initialize with the latest version", output)
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, exit_code, output)
                snapshot = self.snapshot("server-a")
                self.assertEqual(snapshot["initialize"]["result"]["serverInfo"]["version"], "2.0.0")
                self.assertEqual(snapshot[key], self.snapshot_before[key])
                self.assertIn("version `2.0.0`", self.section("server-a"))
                self.record.write_text(self.before, encoding="utf-8")
                snapshot_path.write_text(json.dumps(self.snapshot_before), encoding="utf-8")
        # A recorded answer is true only for its URL and protocol version, so
        # the script reports the other changes and writes nothing.
        for key, value in (("latest_protocol_version", "2025-11-25"), ("url", "https://old.example/mcp")):
            with self.subTest(key):
                snapshot_path.write_text(json.dumps({**self.snapshot_before, key: value}), encoding="utf-8")
                written = snapshot_path.read_text(encoding="utf-8")
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
                self.assertIn(f"  changed: {key}\n", output)
                self.assertIn("  changed: initialize: serverInfo\n", output)
                self.assertNotIn("version `2.0.0`", self.text())
                self.assertEqual(snapshot_path.read_text(encoding="utf-8"), written)
                self.record.write_text(self.before, encoding="utf-8")
        # With no snapshot, the script has no recorded answer, and keeps the
        # section of the server.
        snapshot_path.unlink()
        code, output = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
        self.assertEqual(self.text(), self.before)
        self.assertFalse(snapshot_path.exists())

    def test_sign_in_gives_the_highest_exit_code(self) -> None:
        # Server A asks for sign-in, and server B, checked after it, does not
        # answer.
        self.a.replies["initialize"] = empty_reply(401)
        self.b.down = True
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_SIGN_IN, output)
        self.assertIn("server-b: the server did not answer", output)

    def test_an_error_with_another_id_is_not_an_answer(self) -> None:
        for status, other_id in ((200, "wrong-id"), (200, None), (400, True)):
            with self.subTest(status=status, id=other_id):
                self.a.replies["tools/list"] = error_reply(status, id=other_id)
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
                self.assertIn(f"no JSON-RPC answer to tools/list (HTTP {status})", output)
                self.assert_nothing_written()

    def test_a_result_with_an_http_error_status_is_not_an_answer(self) -> None:
        # The bundled scripts accept a result only with HTTP 200.
        for status in (400, 404):
            with self.subTest(status):
                self.a.replies["server/discover"] = message_reply(status, result={"supportedVersions": []})
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
                self.assertIn(f"the server answered server/discover with HTTP {status} and a result", output)
                self.assert_nothing_written()

    def test_a_message_that_is_not_a_json_rpc_answer_changes_nothing(self) -> None:
        # JSON-RPC requires exactly one of result and error, and an error object.
        cases: dict[str, dict[str, Any]] = {
            "a result and an error": {"result": {"tools": []}, "error": None},
            "an error that is null": {"error": None},
            "an error that is text": {"error": "failed"},
            "an error with no code": {"error": {"message": "failed"}},
            "an error with a code that is true": {"error": {"code": True, "message": "failed"}},
            "an error with no message": {"error": {"code": -32000}},
        }
        # An error with no request id is an answer only with an HTTP error
        # status, and also only with no result.
        no_id = message_reply(400, id=None, result={}, error={"code": -32600, "message": "Bad Request"})
        self.a.replies["server/discover"] = no_id
        code, output = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
        self.assertIn("no JSON-RPC answer to server/discover (HTTP 400)", output)
        self.assert_nothing_written()
        del self.a.replies["server/discover"]
        for name, members in cases.items():
            with self.subTest(name):
                self.a.replies["tools/list"] = message_reply(200, **members)
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
                self.assertIn("server-a: the server did not answer", output)
                self.assert_nothing_written()

    def test_a_protocol_version_that_is_not_a_date_is_not_an_answer(self) -> None:
        # The version goes into an HTTP header of the later requests, which
        # holds only ASCII text on one line.
        for version in ("2025-11-25\r\nX-Other: 1", "\uff12\uff10\uff12\uff15-11-25"):
            with self.subTest(version=version):
                self.a.supported = [version]
                code, output = self.run_script("--write", today="2026-12-20")
                self.assertEqual(code, mcp_state.EXIT_NO_ANSWER, output)
                self.assertIn("the answer to initialize has no valid protocol version", output)
                self.assert_nothing_written()

    def test_a_server_with_no_snapshot_that_does_not_answer_keeps_its_section(self) -> None:
        before = self.section("server-a")
        (self.snapshots / "my-skill" / "server-a.json").unlink()
        self.a.down = True
        code, _ = self.run_script("--write", today="2026-12-20")
        self.assertEqual(code, mcp_state.EXIT_NO_ANSWER)
        self.assertEqual(self.section("server-a"), before)

    def test_a_string_with_the_text_of_an_object_is_a_change(self) -> None:
        annotations = self.a.tools[0]["annotations"]
        self.a.tools[0]["annotations"] = json.dumps(annotations, indent=2, sort_keys=True)
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED, output)
        self.assertIn("  changed: tool lookup: annotations\n", output)
        self.assertIn('    -{"readOnlyHint": true}\n', output)

    def test_a_change_from_true_to_1_is_found(self) -> None:
        self.a.tools[0]["inputSchema"]["properties"]["id"]["default"] = True
        self.run_script("--write")
        self.a.tools[0]["inputSchema"]["properties"]["id"]["default"] = 1
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED, output)
        self.assertIn("  changed: tool lookup: inputSchema", output)
        self.assertIn('    -      "default": true,\n    +      "default": 1,', output)


class AnswerTests(RecordTestCase):
    def test_an_error_of_initialize_is_recorded(self) -> None:
        self.a.init_error = {"code": -32602, "message": "Unsupported protocol version"}
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        section = self.section("server-a")
        self.assertIn("- Answer to `initialize` with `2025-06-18`: JSON-RPC error `-32602`", section)
        self.assertIn("- Tools: not listed, because `initialize` returned an error", section)
        self.assertNotIn("- Server:", section)
        self.assertNotIn("tools/list", [payload["method"] for payload, _ in self.a.requests])

    def test_the_discover_answer_of_a_server_on_protocol_2026_07_28(self) -> None:
        self.a.discover_result = {"resultType": "complete", "supportedVersions": ["2026-07-28"], "capabilities": {}}
        self.run_script("--write")
        self.assertIn("- Answer to `server/discover` with `2026-07-28`: the versions `2026-07-28`", self.text())
        payload, headers = next(item for item in self.a.requests if item[0]["method"] == "server/discover")
        self.assertEqual(headers["MCP-Protocol-Version"], "2026-07-28")
        self.assertEqual(headers["Mcp-Method"], "server/discover")
        self.assertEqual(payload["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"], "2026-07-28")

    def test_a_discover_result_with_no_versions(self) -> None:
        self.a.discover_result = {"resultType": "complete", "capabilities": {}}
        self.run_script("--write")
        self.assertIn("`server/discover` with `2026-07-28`: a result with no list of\n  versions\n", self.text())

    def test_a_404_answer_to_discover_is_recorded(self) -> None:
        # A server on protocol 2026-07-28 answers a method that it does not
        # have with HTTP 404. The request is outside a session.
        self.a.replies["server/discover"] = error_reply(404, error={"code": -32601, "message": "Method not found"})
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertIn("- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32601`", self.text())

    def test_a_server_sent_event_longer_than_one_read(self) -> None:
        self.a.event_streams = True
        self.a.tools[0]["description"] = "x" * 70000
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.snapshot("server-a")["tools"]["result"]["lookup"]["description"], "x" * 70000)

    def test_long_lines_are_wrapped_as_the_reflow_skill_wraps_them(self) -> None:
        self.a.supported = [f"2025-0{month}-01" for month in range(1, 10)]
        cases = {
            "A short server name": ("1", "- Server: `A short server name`, version `1`\n"),
            "A server name that is long enough to fill most of a line": (
                "1",
                "- Server: `A server name that is long enough to fill most of a line`, version\n  `1`\n",
            ),
            "short": ("v" * 60, f"- Server: `short`, version\n  `{'v' * 60}`\n"),
            "spaces": (
                "2026.12.1 preview build for the next data release of the year",
                "- Server: `spaces`, version\n  `2026.12.1 preview build for the next data release of the year`\n",
            ),
            "n" * 90: ("1", f"- Server:\n  `{'n' * 90}`,\n  version `1`\n"),
        }
        for name, (version, expected) in cases.items():
            with self.subTest(name=name):
                self.a.server_info = {"name": name, "version": version}
                code, output = self.run_script("--write")
                self.assertEqual(code, 0, output)
                self.assertIn(expected, self.section("server-a"))
                # The line of versions breaks only between two code spans.
                self.assertIn("`2025-04-01`,\n  `2025-05-01`, ", self.section("server-a"))
                self.assertEqual(reflow.reflow(self.text()), self.text())

    def test_a_long_url_and_a_long_tool_name_are_wrapped(self) -> None:
        url = "https://a.example/" + "p" * 70 + "/mcp"
        self.network.servers[url] = self.a
        self.record.write_text(RECORD.replace(URL_A, url), encoding="utf-8")
        self.a.tools[0]["name"] = "t" * 70
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertIn(f"- URL:\n  `{url}`\n", self.text())
        self.assertIn(f"  - `{'t' * 70}`:\n    SHA-256 `", self.text())
        self.assertEqual(reflow.reflow(self.text()), self.text())
        # The script reads the URL on the line after `- URL:`.
        code, output = self.run_script()
        self.assertEqual(code, 0, output)

    def test_a_server_with_no_instructions(self) -> None:
        self.a.instructions = None
        self.run_script("--write")
        self.assertIn("- Instructions: none", self.section("server-a"))

    def test_the_tool_list_in_pages(self) -> None:
        self.a.tools.append({"name": "another", "description": "Another tool."})
        self.a.page_size = 1
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertEqual(list(self.snapshot("server-a")["tools"]["result"]), ["another", "lookup"])
        self.assertEqual(self.snapshot("server-a")["tool_pages"], [["lookup"], ["another"]])
        cursors = [payload["params"] for payload, _ in self.a.requests if payload["method"] == "tools/list"]
        self.assertEqual(cursors, [{}, {"cursor": "1"}])
        # A client that reads only the first page loses a tool that moves to
        # the second page, though the list of tools is the same.
        self.a.tools.reverse()
        code, output = self.run_script()
        self.assertEqual(code, mcp_state.EXIT_CHANGED, output)
        self.assertIn("  changed: tools/list: pages", output)
        self.assertNotIn("tool lookup", output)

    def test_answers_as_server_sent_events(self) -> None:
        self.a.event_streams = True
        code, output = self.run_script("--write")
        self.assertEqual(code, 0, output)
        self.assertIn("- Server: `fake`, version `1.0.0`", self.section("server-a"))

    def test_a_session_id_is_sent_in_later_requests(self) -> None:
        self.run_script("--write")
        listing = [headers for payload, headers in self.a.requests if payload["method"] == "tools/list"]
        self.assertEqual(listing[0]["Mcp-Session-Id"], "session-1")


class InvalidRecordTests(RecordTestCase):
    def test_a_record_that_is_not_valid(self) -> None:
        cases = {
            "no client line": RECORD.replace("- Client protocol version: `2025-06-18`\n", ""),
            "no server": RECORD.split("## server-a")[0],
            "no URL": RECORD.replace(f"- URL: `{URL_B}`", ""),
            "a URL that is not HTTPS": RECORD.replace(URL_B, "http://b.example/mcp"),
            "a URL with no host": RECORD.replace(URL_B, "https://:443/mcp"),
            "a URL with a host that is not valid": RECORD.replace(URL_B, "https://[b.example/mcp"),
            "a URL with a port that is not valid": RECORD.replace(URL_B, "https://b.example:99999/mcp"),
            "a key that is not valid": RECORD.replace("## server-b", "## Server B"),
            "a key two times": RECORD.replace("## server-b", "## server-a"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.record.write_text(text, encoding="utf-8")
                code, output = self.run_script()
                self.assertEqual(code, mcp_state.EXIT_INVALID, output)
                self.assertIn("mcp_state.py: ", output)
                self.assertEqual(self.a.requests, [])

    def test_a_snapshot_that_is_not_valid(self) -> None:
        self.run_script("--write")
        path = self.snapshots / "my-skill" / "server-a.json"
        valid = json.loads(path.read_text(encoding="utf-8"))
        cases: dict[str, Any] = {
            "not an object": [],
            "initialize is null": {**valid, "initialize": None},
            "no tools": {key: value for key, value in valid.items() if key != "tools"},
            "an answer with a result and an error": {**valid, "discover": {"result": {}, "error": {}}},
            "no URL": {**valid, "url": None},
            "a tool that is not an object": {**valid, "tools": {"result": {"lookup": None}}},
            "no pages": {key: value for key, value in valid.items() if key != "tool_pages"},
            "pages that are not lists": {**valid, "tool_pages": ["lookup"]},
        }
        for name, value in cases.items():
            with self.subTest(name):
                path.write_text(json.dumps(value), encoding="utf-8")
                code, output = self.run_script()
                self.assertEqual(code, mcp_state.EXIT_INVALID, output)
                self.assertIn("is not a snapshot that this script wrote", output)

    def test_a_file_that_is_not_utf_8_is_not_valid(self) -> None:
        # An uncaught error would exit with 1, which means that the files
        # differ from the servers.
        self.run_script("--write")
        snapshot = self.snapshots / "my-skill" / "server-a.json"
        for path in (self.record, snapshot):
            with self.subTest(path.name):
                before = path.read_bytes()
                path.write_bytes(b"\xff" + before)
                code, output = self.run_script()
                self.assertEqual(code, mcp_state.EXIT_INVALID, output)
                self.assertIn("mcp_state.py: cannot read", output)
                path.write_bytes(before)

    def test_a_snapshot_that_is_not_valid_stops_write_before_any_file_changes(self) -> None:
        self.run_script("--write")
        before = self.text()
        first = (self.snapshots / "my-skill" / "server-a.json").read_text(encoding="utf-8")
        (self.snapshots / "my-skill" / "server-b.json").write_text("[]", encoding="utf-8")
        self.a.server_info = {"name": "fake", "version": "2.0.0"}
        code, output = self.run_script("--write", today="2026-12-14")
        self.assertEqual(code, mcp_state.EXIT_INVALID, output)
        self.assertEqual((self.snapshots / "my-skill" / "server-a.json").read_text(encoding="utf-8"), first)
        self.assertEqual(self.text(), before)


class RepositoryRecordTests(unittest.TestCase):
    """The MCP.md files of the repository match their snapshots and the
    bundled scripts of the skills."""

    def test_each_record_is_the_text_that_its_snapshots_give(self) -> None:
        paths = sorted((REPO / "skills").glob("*/*/MCP.md"))
        self.assertTrue(paths)
        for path in paths:
            skill = path.parent.name
            with self.subTest(skill):
                text = path.read_text(encoding="utf-8")
                record = mcp_state.parse_record(text)
                sections = []
                for entry in record.entries:
                    snapshot = mcp_state.load_snapshot(mcp_state.DEFAULT_SNAPSHOTS / skill / f"{entry.key}.json")
                    assert snapshot is not None, f"no snapshot for {skill}/{entry.key}"
                    self.assertEqual(snapshot["url"], entry.url)
                    self.assertEqual(snapshot["client_protocol_version"], record.client_version)
                    sections.append((entry, snapshot, entry.recorded))
                self.assertEqual(mcp_state.render(skill, record, sections), text)
                # A snapshot of a server that the record does not have is left over.
                stored = {snapshot.stem for snapshot in (mcp_state.DEFAULT_SNAPSHOTS / skill).glob("*.json")}
                self.assertEqual(stored, {entry.key for entry in record.entries})
        # A directory of snapshots of a skill that has no record is left over.
        directories = {path.name for path in mcp_state.DEFAULT_SNAPSHOTS.iterdir()}
        self.assertEqual(directories, {path.parent.name for path in paths})

    def test_the_health_science_records_have_the_servers_and_the_version_of_the_scripts(self) -> None:
        skills = {
            "health-science-lookup": (
                {key: server.url for key, server in hsl.SERVERS.items()},
                hsl.PROTOCOL_VERSION,
            ),
            "icd10-lookup": ({"icd10-codes": icd10.ENDPOINT}, icd10.PROTOCOL_VERSION),
        }
        for skill, (servers, protocol_version) in skills.items():
            with self.subTest(skill):
                text = (REPO / "skills" / "health-science" / skill / "MCP.md").read_text(encoding="utf-8")
                record = mcp_state.parse_record(text)
                self.assertEqual({entry.key: entry.url for entry in record.entries}, servers)
                self.assertEqual(record.client_version, protocol_version)


class DocTests(unittest.TestCase):
    def test_the_examples_in_the_docstrings(self) -> None:
        self.assertEqual(doctest.testmod(mcp_state).failed, 0)


if __name__ == "__main__":
    unittest.main()
