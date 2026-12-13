"""Tests for skills/health-science/health-science-lookup/scripts/hsl.py.

The tests send nothing to a real server. A made-up server answers the
JSON-RPC requests in the test process, and four tests use an HTTP server on
127.0.0.1 to check the urllib transport.

Run from the repository root:

    make test

or, without Make:

    uv run tests/health-science-lookup/test_hsl.py
"""

from __future__ import annotations

import doctest
import http.client
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "health-science" / "health-science-lookup" / "scripts"))

import hsl

READ_ONLY = {"readOnlyHint": True}

# The input schema of the made-up tool npi_lookup.
LOOKUP_SCHEMA = {
    "type": "object",
    "properties": {"npi": {"type": "string"}, "limit": {"type": "integer"}, "filters": {"type": "object"}},
    "required": ["npi"],
    "additionalProperties": False,
}


def json_response(value: Any, status: int = 200, headers: dict[str, str] | None = None) -> hsl.HttpResponse:
    body = b"" if value is None else json.dumps(value).encode()
    return hsl.HttpResponse(status, {"content-type": "application/json", **(headers or {})}, io.BytesIO(body))


def replying(**member: Any) -> Callable[[dict[str, Any]], hsl.HttpResponse]:
    """Return a reply that answers a request with the given result or error."""
    return lambda payload: json_response({"jsonrpc": "2.0", "id": payload["id"], **member})


def text_response(body: str, status: int, headers: dict[str, str]) -> hsl.HttpResponse:
    return hsl.HttpResponse(status, headers, io.BytesIO(body.encode()))


def event_stream(*events: str) -> bytes:
    """Build a body of server-sent events. Each event is the text after "data:"."""
    return "".join(f"event: message\ndata: {event}\n\n" for event in events).encode()


class OpenStream:
    """A stream that stays open: a read after the last line fails the test."""

    def __init__(self, body: bytes) -> None:
        self._lines = body.splitlines(keepends=True)
        self.closed = False

    def readline(self, size: int = -1, /) -> bytes:
        if not self._lines:
            raise AssertionError("the script read the stream after the answer")
        return self._lines.pop(0)

    def close(self) -> None:
        self.closed = True


class FakeServer:
    """Answers the JSON-RPC requests of the script as an MCP server does.

    ``tools`` has the tool objects that the server offers. ``replies``
    replaces the answer to one JSON-RPC method or one tool: the key is the
    method name, or the tool name for a tools/call request, and the value is
    a function from the request payload to an HTTP response.
    """

    def __init__(self, event_streams: bool = False) -> None:
        self.event_streams = event_streams
        self.requests: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        self.replies: dict[str, Callable[[dict[str, Any]], hsl.HttpResponse]] = {}
        self.tools: list[dict[str, Any]] = [
            {"name": "npi_validate", "description": "Validate.\n\nMore text.", "annotations": READ_ONLY},
            {
                "name": "npi_lookup",
                "description": "Look up one NPI.",
                "inputSchema": LOOKUP_SCHEMA,
                "annotations": READ_ONLY,
            },
            {"name": "npi_search", "description": "Search.", "annotations": READ_ONLY},
            {"name": "query_open_targets_graphql", "description": "Run GraphQL.", "annotations": READ_ONLY},
        ]
        # The pages of the tool list, as lists of indexes into ``tools``.
        # None: one page with every tool.
        self.pages: list[list[int]] | None = None
        self.init_headers: dict[str, str] = {}
        self.protocol_version: Any = "2025-06-18"

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> hsl.HttpResponse:
        payload = json.loads(body)
        self.requests.append((url, payload, headers))
        method = payload["method"]
        name = payload["params"]["name"] if method == "tools/call" else method
        if name in self.replies:
            return self.replies[name](payload)
        if "id" not in payload:
            return json_response(None, status=202)
        result = self.result(method, payload.get("params") or {})
        message = {"jsonrpc": "2.0", "id": payload["id"], "result": result}
        extra = self.init_headers if method == "initialize" else {}
        if self.event_streams:
            notification = json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}})
            body = event_stream(notification, json.dumps(message))
            return hsl.HttpResponse(200, {"content-type": "text/event-stream", **extra}, OpenStream(body))
        return json_response(message, headers=extra)

    def result(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": self.protocol_version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake"},
            }
        if method == "tools/list":
            if self.pages is None:
                return {"tools": self.tools}
            number = int(params.get("cursor", "0"))
            page: dict[str, Any] = {"tools": [self.tools[index] for index in self.pages[number]]}
            if number + 1 < len(self.pages):
                page["nextCursor"] = str(number + 1)
            return page
        data = {"echo": params["arguments"]}
        return {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data, "isError": False}

    def methods(self) -> list[str]:
        return [payload["method"] for _, payload, _ in self.requests]

    def calls(self) -> list[dict[str, Any]]:
        """Return the params of each tools/call request, in order."""
        return [payload["params"] for _, payload, _ in self.requests if payload["method"] == "tools/call"]


def run(server: hsl.Transport, *argv: str) -> tuple[int, str, str]:
    """Run the script with a made-up server. Return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = hsl.main(list(argv), transport=server, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def refused(server: FakeServer, *argv: str) -> str:
    """Run a command that must fail with exit code 2 and send no tool call.
    Return the error text."""
    code, out, err = run(server, *argv)
    if (code, out) != (2, "") or server.calls():
        raise AssertionError(f"exit {code}, stdout {out!r}, stderr {err!r}, calls {server.calls()}")
    return err


class RegistryTests(unittest.TestCase):
    def test_servers_prints_the_registry_and_sends_nothing(self) -> None:
        server = FakeServer()
        code, out, err = run(server, "servers")
        self.assertEqual((code, err, server.requests), (0, "", []))
        servers = json.loads(out)["servers"]
        self.assertEqual([entry["server"] for entry in servers], list(hsl.SERVERS))
        self.assertEqual(servers[0]["tools"], ["npi_validate", "npi_lookup", "npi_search"])

    def test_each_server_has_an_https_address_and_tools_with_different_names(self) -> None:
        for key, server in hsl.SERVERS.items():
            with self.subTest(server=key):
                self.assertTrue(server.url.startswith("https://"))
                self.assertTrue(server.tools)
                self.assertEqual(len(set(server.tools)), len(server.tools))

    def test_the_tool_that_runs_many_graphql_documents_is_not_in_the_registry(self) -> None:
        self.assertNotIn("batch_query_open_targets_graphql", hsl.SERVERS["open-targets"].tools)

    def test_each_graphql_tool_is_in_the_registry(self) -> None:
        for key, tool in hsl.GRAPHQL_ARGUMENTS:
            self.assertIn(tool, hsl.SERVERS[key].tools)

    def test_a_request_goes_to_the_address_of_the_server(self) -> None:
        server = FakeServer()
        run(server, "call", "npi", "npi_validate")
        self.assertEqual({url for url, _, _ in server.requests}, {hsl.SERVERS["npi"].url})

    def test_an_unknown_server_is_a_usage_error(self) -> None:
        with self.assertRaises(SystemExit) as raised, unittest.mock.patch("sys.stderr", io.StringIO()):
            run(FakeServer(), "call", "https://example.com/mcp", "npi_lookup")
        self.assertEqual(raised.exception.code, 2)

    def test_a_tool_that_is_not_reviewed_is_refused_before_any_request(self) -> None:
        server = FakeServer()
        server.tools.append({"name": "delete_everything", "annotations": READ_ONLY})
        err = refused(server, "call", "npi", "delete_everything")
        self.assertIn("is not a tool of npi that this script can call", err)
        self.assertEqual(server.requests, [])


class ArgumentTests(unittest.TestCase):
    def call(self, *options: str) -> dict[str, Any]:
        server = FakeServer()
        code, out, err = run(server, "call", "npi", "npi_search", *options)
        self.assertEqual((code, err), (0, ""))
        (params,) = server.calls()
        self.assertEqual(params["name"], "npi_search")
        self.assertEqual(json.loads(out)["result"], {"echo": params["arguments"]})
        arguments: dict[str, Any] = params["arguments"]
        return arguments

    def test_arg_is_always_a_string(self) -> None:
        self.assertEqual(
            self.call("--arg", "npi=1234567893", "--arg", "flag=true", "--arg", "text=a=b c"),
            {"npi": "1234567893", "flag": "true", "text": "a=b c"},
        )

    def test_json_arg_is_json(self) -> None:
        self.assertEqual(
            self.call("--json-arg", "limit=5", "--json-arg", 'ids=["1", "2"]', "--json-arg", "all=false"),
            {"limit": 5, "ids": ["1", "2"], "all": False},
        )

    def test_no_option_sends_no_argument(self) -> None:
        self.assertEqual(self.call(), {})

    def test_the_arguments_can_come_from_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "arguments.json"
            # A file that Windows PowerShell 5 writes starts with a byte order mark.
            path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"last_name": "García", "limit": 2}).encode("utf-8"))
            self.assertEqual(self.call("--args-file", str(path)), {"last_name": "García", "limit": 2})

    def test_a_file_is_not_given_with_other_arguments(self) -> None:
        err = refused(FakeServer(), "call", "npi", "npi_search", "--args-file", "x.json", "--arg", "a=b")
        self.assertIn("--args-file alone", err)

    def test_the_file_must_have_one_json_object(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "arguments.json"
            path.write_text("[1, 2]", encoding="utf-8")
            self.assertIn(
                "one JSON object", refused(FakeServer(), "call", "npi", "npi_search", "--args-file", str(path))
            )
            path.write_bytes(b"\xff\xfe\x00")
            self.assertIn("not UTF-8", refused(FakeServer(), "call", "npi", "npi_search", "--args-file", str(path)))
            missing = str(Path(directory) / "none.json")
            self.assertIn("cannot read", refused(FakeServer(), "call", "npi", "npi_search", "--args-file", missing))

    def test_an_argument_needs_a_name_and_a_value(self) -> None:
        for value in ("npi", "=1", "a b=1"):
            with self.subTest(value=value):
                self.assertIn("NAME=VALUE", refused(FakeServer(), "call", "npi", "npi_search", "--arg", value))

    def test_an_argument_is_given_one_time(self) -> None:
        err = refused(FakeServer(), "call", "npi", "npi_search", "--arg", "a=1", "--json-arg", "a=2")
        self.assertIn("given two times", err)

    def test_a_json_value_must_be_strict_json(self) -> None:
        for value in ("a={", "a=NaN", "a=Infinity", "a=text"):
            with self.subTest(value=value):
                err = refused(FakeServer(), "call", "npi", "npi_search", "--json-arg", value)
                self.assertIn("not valid JSON", err)

    def test_a_number_that_json_cannot_hold_is_refused(self) -> None:
        err = refused(FakeServer(), "call", "npi", "npi_search", "--json-arg", "limit=1e400")
        self.assertIn("JSON cannot hold", err)

    def test_json_with_very_deep_nesting_is_refused(self) -> None:
        deep = "[" * 100000 + "]" * 100000
        err = refused(FakeServer(), "call", "npi", "npi_search", "--json-arg", f"a={deep[:8000]}{deep[-8000:]}")
        self.assertIn("not valid JSON", err)

    def test_a_document_is_too_large_for_an_argument(self) -> None:
        note = "x" * (hsl.MAX_ARGUMENT_BYTES + 1)
        err = refused(FakeServer(), "call", "npi", "npi_search", "--arg", f"query={note}")
        self.assertIn("not a document", err)

    def test_a_name_that_the_schema_does_not_have_is_refused(self) -> None:
        err = refused(FakeServer(), "call", "npi", "npi_lookup", "--arg", "npi=1", "--arg", "nip=2")
        self.assertIn("no argument nip", err)
        self.assertIn("filters, limit, npi", err)

    def test_a_required_argument_that_is_missing_is_refused(self) -> None:
        self.assertIn("needs the argument npi", refused(FakeServer(), "call", "npi", "npi_lookup"))

    def test_a_file_that_is_too_large_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "arguments.json"
            path.write_bytes(b" " * (4 * hsl.MAX_ARGUMENT_BYTES + 1))
            # The script reads no more of the file than the limit and one byte.
            whole = unittest.mock.patch.object(
                Path, "read_bytes", side_effect=AssertionError("the whole file was read")
            )
            with whole:
                err = refused(FakeServer(), "call", "npi", "npi_search", "--args-file", str(path))
            self.assertIn("too large", err)

    def test_a_required_list_with_an_entry_that_is_not_a_name(self) -> None:
        server = FakeServer()
        server.tools[1] = {**server.tools[1], "inputSchema": {**LOOKUP_SCHEMA, "required": [{}, 7, "npi"]}}
        self.assertIn("needs the argument npi", refused(server, "call", "npi", "npi_lookup"))

    def test_a_schema_that_allows_other_names_accepts_them(self) -> None:
        server = FakeServer()
        server.tools[1] = {**server.tools[1], "inputSchema": {**LOOKUP_SCHEMA, "additionalProperties": True}}
        code, _, err = run(server, "call", "npi", "npi_lookup", "--arg", "npi=1", "--arg", "other=2")
        self.assertEqual((code, err), (0, ""))


class ReadOnlyTests(unittest.TestCase):
    def test_a_tool_that_the_server_does_not_offer_is_an_error(self) -> None:
        server = FakeServer()
        del server.tools[0]
        code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out, server.calls()), (1, "", []))
        self.assertIn("does not offer the tool npi_validate", err)

    def test_a_tool_is_called_only_when_the_server_marks_it_read_only(self) -> None:
        for hint in (None, {}, {"readOnlyHint": False}, {"readOnlyHint": "true"}, {"readOnlyHint": 1}, "x"):
            with self.subTest(annotations=hint):
                server = FakeServer()
                server.tools[0] = {"name": "npi_validate", "annotations": hint}
                code, out, err = run(server, "call", "npi", "npi_validate")
                self.assertEqual((code, out, server.calls()), (1, "", []))
                self.assertIn("does not mark the tool npi_validate as read-only", err)

    def test_the_reviewed_list_is_checked_where_the_tool_is_read(self) -> None:
        server = FakeServer()
        server.tools.append({"name": "new_tool", "annotations": READ_ONLY})
        client = hsl.McpClient(hsl.SERVERS["npi"].url, server)
        client.initialize()
        with self.assertRaises(hsl.ArgumentsError):
            hsl.run_call(client, "npi", "new_tool", {})
        self.assertEqual(server.calls(), [])


class GraphqlTests(unittest.TestCase):
    def call(self, document: str) -> tuple[int, str, FakeServer]:
        server = FakeServer()
        code, _, err = run(
            server, "call", "open-targets", "query_open_targets_graphql", "--arg", f"query_string={document}"
        )
        return code, err, server

    def run_query(self, server: FakeServer) -> tuple[int, str, str]:
        return run(
            server, "call", "open-targets", "query_open_targets_graphql", "--arg", "query_string={ target { id } }"
        )

    def test_a_query_is_sent(self) -> None:
        for document in (
            '{ target(ensemblId: "ENSG00000012048") { id } }',
            "query Q($id: String!) { target(ensemblId: $id) { mutation subscription } }",
            'query { search(queryString: "mutation") { total } } # mutation',
            'query { a } """a block string with mutation"""',
            # The name of an operation or of a fragment can be any word.
            "query mutation { __typename }",
            "fragment subscription on Target { id } query { target { ...subscription } }",
            "# mutation\n{ target { id } }",
        ):
            with self.subTest(document=document):
                code, err, server = self.call(document)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(server.calls()[0]["arguments"], {"query_string": document})

    def test_a_mutation_or_a_subscription_is_refused_before_any_request(self) -> None:
        for document in (
            "mutation { run }",
            "query { a }\nmutation M { run }",
            "subscription S { events }",
            "{ a } mutation { run }",
            # A carriage return ends a comment.
            "# comment\rmutation M { run }",
            "extend type Query { run: Int }",
        ):
            with self.subTest(document=document):
                code, err, server = self.call(document)
                self.assertEqual((code, server.requests), (2, []))
                self.assertIn("sends only queries", err)

    def test_a_document_that_the_server_cannot_run_is_an_error(self) -> None:
        server = FakeServer()
        failure = {
            "status": "error",
            "data": None,
            "message": 'Unknown field "genomicLocations" on type "Target".\nDid you mean "genomicLocation"?',
            "error_type": "TransportQueryError",
        }
        text = [{"type": "text", "text": json.dumps(failure)}]
        for result in ({"content": text, "structuredContent": failure}, {"content": text}):
            with self.subTest(result=sorted(result)):
                server.replies["query_open_targets_graphql"] = replying(result=result)
                code, out, err = self.run_query(server)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(
                    err,
                    "hsl.py: the server did not run the GraphQL document (TransportQueryError): "
                    'Unknown field "genomicLocations" on type "Target". Did you mean "genomicLocation"?\n',
                )

    def test_an_answer_that_is_not_a_json_object_is_an_error(self) -> None:
        # Two text blocks: the text is not JSON, so the status cannot be read.
        server = FakeServer()
        blocks = [{"type": "text", "text": '{"status": "error"}'}, {"type": "text", "text": "The query failed."}]
        server.replies["query_open_targets_graphql"] = replying(result={"content": blocks})
        code, out, err = self.run_query(server)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("is not a JSON object", err)

    def test_a_status_other_than_error_is_an_answer(self) -> None:
        server = FakeServer()
        # "error" as a value in the data is not the status of the answer.
        for answer in (
            {"status": "warning", "data": {"target": None}, "message": "partial"},
            {"status": "success", "data": {"status": "error"}, "message": None},
        ):
            with self.subTest(answer=answer):
                server.replies["query_open_targets_graphql"] = replying(
                    result={"content": [], "structuredContent": answer}
                )
                code, out, _ = self.run_query(server)
                self.assertEqual((code, json.loads(out)["result"]), (0, answer))

    def test_a_status_field_in_the_result_of_another_tool_is_data(self) -> None:
        server = FakeServer()
        server.replies["npi_validate"] = replying(result={"content": [], "structuredContent": {"status": "error"}})
        code, out, _ = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, json.loads(out)["result"]), (0, {"status": "error"}))

    def test_the_document_must_be_a_string(self) -> None:
        server = FakeServer()
        err = refused(server, "call", "open-targets", "query_open_targets_graphql", "--json-arg", "query_string=[1]")
        self.assertIn("must be a string", err)
        self.assertIn("must be a string", refused(server, "call", "open-targets", "query_open_targets_graphql"))


class ToolsCommandTests(unittest.TestCase):
    def test_tools_lists_the_reviewed_tools_with_a_summary(self) -> None:
        server = FakeServer()
        server.tools.append({"name": "new_tool", "annotations": READ_ONLY})
        server.tools[2] = {"name": "npi_search", "annotations": {"readOnlyHint": False}}
        code, out, err = run(server, "tools", "npi")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            json.loads(out),
            {
                "server": "npi",
                "tools": [
                    {"tool": "npi_validate", "summary": "Validate."},
                    {"tool": "npi_lookup", "summary": "Look up one NPI."},
                ],
                "not_offered_now": ["npi_search"],
                "not_reviewed": ["new_tool", "query_open_targets_graphql"],
            },
        )
        self.assertEqual(server.calls(), [])

    def test_tools_with_a_tool_prints_its_description_and_schema(self) -> None:
        code, out, err = run(FakeServer(), "tools", "npi", "npi_lookup")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            json.loads(out),
            {"server": "npi", "tool": "npi_lookup", "description": "Look up one NPI.", "input_schema": LOOKUP_SCHEMA},
        )

    def test_a_tool_list_in_pages_is_read_to_the_end(self) -> None:
        server = FakeServer()
        server.pages = [[0], [1, 2], [3]]
        code, out, _ = run(server, "tools", "npi")
        self.assertEqual(code, 0)
        self.assertEqual(
            [tool["tool"] for tool in json.loads(out)["tools"]], ["npi_validate", "npi_lookup", "npi_search"]
        )
        cursors = [payload.get("params") for _, payload, _ in server.requests if payload["method"] == "tools/list"]
        self.assertEqual(cursors, [None, {"cursor": "1"}, {"cursor": "2"}])

    def test_a_page_that_points_to_itself_is_an_error(self) -> None:
        server = FakeServer()
        server.replies["tools/list"] = replying(result={"tools": [], "nextCursor": "again"})
        code, out, err = run(server, "tools", "npi")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("does not lead to a new page", err)
        self.assertEqual(server.methods().count("tools/list"), 2)

    def test_a_tool_list_with_too_many_pages_is_an_error(self) -> None:
        server = FakeServer()
        server.pages = [[0], *([[]] * hsl.MAX_TOOL_PAGES)]
        code, _, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, server.calls()), (1, []))
        self.assertIn(f"more than {hsl.MAX_TOOL_PAGES} pages", err)

    def test_a_tool_that_is_listed_two_times_is_an_error(self) -> None:
        # The second entry could change the read-only mark of the first.
        server = FakeServer()
        server.tools.append({"name": "npi_validate", "annotations": {"readOnlyHint": False}})
        server.pages = [[0, 1, 2, 3], [4]]
        code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out, server.calls()), (1, "", []))
        self.assertIn("has the tool npi_validate two times", err)

    def test_an_answer_with_no_tool_list_is_an_error(self) -> None:
        for result in ({}, {"tools": None}, {"tools": [{"description": "no name"}]}):
            with self.subTest(result=result):
                server = FakeServer()
                server.replies["tools/list"] = replying(result=result)
                code, out, _ = run(server, "tools", "npi")
                self.assertEqual((code, out), (1, ""))


class ResultTests(unittest.TestCase):
    def result(self, **result: Any) -> tuple[int, str, str]:
        server = FakeServer()
        server.replies["npi_validate"] = replying(result=result)
        return run(server, "call", "npi", "npi_validate")

    def test_the_structured_content_is_the_result(self) -> None:
        code, out, _ = self.result(content=[{"type": "text", "text": "other"}], structuredContent={"valid": True})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"server": "npi", "tool": "npi_validate", "result": {"valid": True}})

    def test_a_result_as_json_text_only_is_read(self) -> None:
        code, out, _ = self.result(content=[{"type": "text", "text": '[{"id": 1}]'}])
        self.assertEqual((code, json.loads(out)["result"]), (0, [{"id": 1}]))

    def test_text_that_is_not_json_is_printed_as_text(self) -> None:
        code, out, _ = self.result(content=[{"type": "text", "text": "Part 1"}, {"type": "text", "text": "Part 2"}])
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out), {"server": "npi", "tool": "npi_validate", "result": None, "text": "Part 1\nPart 2"}
        )

    def test_content_that_is_not_text_is_listed_by_type(self) -> None:
        code, out, _ = self.result(content=[{"type": "image", "data": "AAAA"}, {"type": "text", "text": "{}"}, 7])
        self.assertEqual((code, json.loads(out)["other_content"]), (0, ["image"]))
        self.assertNotIn("AAAA", out)

    def test_an_empty_result_is_an_answer(self) -> None:
        code, out, err = self.result(content=[], structuredContent={"results": []})
        self.assertEqual((code, err, json.loads(out)["result"]), (0, "", {"results": []}))

    def test_an_answer_with_no_content_is_an_error(self) -> None:
        code, out, err = self.result()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("the answer of the npi_validate tool has no content", err)

    def test_content_that_the_script_cannot_read_is_an_error(self) -> None:
        empty = {"type": "text", "text": ""}
        cases: tuple[list[Any], ...] = ([], [{"type": "text", "text": None}], [{}], [empty], [empty, empty])
        for content in cases:
            with self.subTest(content=content):
                code, out, err = self.result(content=content)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("has no content that the script can read", err)

    def test_an_answer_with_very_deep_nesting_is_an_error(self) -> None:
        server = FakeServer()
        deep = b"[" * 100000 + b"]" * 100000
        server.replies["npi_validate"] = lambda payload: hsl.HttpResponse(
            200, {"content-type": "application/json"}, io.BytesIO(deep)
        )
        code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("sent no JSON-RPC answer", err)

    def test_a_tool_error_is_an_error_with_the_text_of_the_tool(self) -> None:
        code, out, err = self.result(content=[{"type": "text", "text": "limit must be\n at most 50"}], isError=True)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "hsl.py: the npi_validate tool reported an error: limit must be at most 50\n")

    def test_a_long_error_text_is_cut(self) -> None:
        _, _, err = self.result(content=[{"type": "text", "text": "x" * 5000}], isError=True)
        self.assertLess(len(err), hsl.MAX_ERROR_CHARS + 100)
        self.assertIn("[cut]", err)

    def test_the_result_is_printed_as_ascii(self) -> None:
        _, out, _ = self.result(content=[], structuredContent={"name": "García"})
        self.assertTrue(out.isascii())
        self.assertEqual(json.loads(out)["result"], {"name": "García"})

    def test_out_writes_the_result_to_a_file(self) -> None:
        server = FakeServer()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            code, out, err = run(server, "call", "npi", "npi_search", "--arg", "city=Boston", "--out", str(path))
            self.assertEqual((code, err), (0, ""))
            written = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(written, {"server": "npi", "tool": "npi_search", "result": {"echo": {"city": "Boston"}}})
            summary = json.loads(out)
            self.assertEqual(summary["written_to"], str(path))
            self.assertEqual(summary["characters"], len(path.read_text(encoding="utf-8")) - 1)
            self.assertNotIn("result", summary)

    def test_a_failure_writes_no_file(self) -> None:
        server = FakeServer()
        server.replies["npi_search"] = replying(result={"content": [], "isError": True})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            code, _, err = run(server, "call", "npi", "npi_search", "--out", str(path))
            self.assertEqual((code, path.exists()), (1, False))
            self.assertIn("reported an error: no message", err)

    def test_a_file_that_cannot_be_written_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            code, out, err = run(FakeServer(), "call", "npi", "npi_search", "--out", directory)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("cannot write the file of --out", err)


class ProtocolTests(unittest.TestCase):
    def test_the_handshake_comes_first_and_each_request_names_the_client(self) -> None:
        server = FakeServer()
        server.init_headers = {"mcp-session-id": "session-1"}
        code, _, _ = run(server, "call", "npi", "npi_validate")
        self.assertEqual(code, 0)
        self.assertEqual(server.methods(), ["initialize", "notifications/initialized", "tools/list", "tools/call"])
        _, first, first_headers = server.requests[0]
        self.assertEqual(first["params"]["clientInfo"], {"name": "health-science-lookup", "version": "1.0"})
        self.assertEqual(first["params"]["protocolVersion"], "2025-06-18")
        self.assertNotIn("Mcp-Session-Id", first_headers)
        for _, _, headers in server.requests:
            self.assertEqual(headers["User-Agent"], "health-science-lookup/1.0")
        for _, _, headers in server.requests[1:]:
            self.assertEqual(headers["Mcp-Session-Id"], "session-1")
            self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")

    def test_an_older_supported_protocol_version_is_used(self) -> None:
        server = FakeServer()
        server.protocol_version = "2025-03-26"
        code, _, _ = run(server, "call", "npi", "npi_validate")
        self.assertEqual(code, 0)
        self.assertEqual(server.requests[-1][2]["MCP-Protocol-Version"], "2025-03-26")

    def test_a_protocol_version_that_the_script_does_not_support_is_an_error(self) -> None:
        for version in ("2024-11-05", "2099-01-01", None, 7):
            with self.subTest(version=version):
                server = FakeServer()
                server.protocol_version = version
                code, out, err = run(server, "call", "npi", "npi_validate")
                self.assertEqual((code, out, server.methods()), (1, "", ["initialize"]))
                self.assertIn("supports only 2025-06-18 and 2025-03-26", err)

    def test_an_event_stream_is_read_up_to_the_answer(self) -> None:
        server = FakeServer(event_streams=True)
        code, out, err = run(server, "call", "npi", "npi_search", "--arg", "city=Boston")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["result"], {"echo": {"city": "Boston"}})

    def test_an_answer_to_another_request_is_not_the_answer(self) -> None:
        server = FakeServer()
        server.replies["tools/list"] = lambda payload: json_response(
            {"jsonrpc": "2.0", "id": payload["id"] + 1, "result": {"tools": []}}
        )
        code, _, err = run(server, "tools", "npi")
        self.assertEqual(code, 1)
        self.assertIn("no JSON-RPC answer to the tools/list request", err)

    def test_http_202_is_no_answer_to_a_tool_call(self) -> None:
        server = FakeServer()
        server.replies["npi_validate"] = lambda payload: json_response(None, status=202)
        code, _, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual(code, 1)
        self.assertIn("HTTP 202", err)

    def test_a_json_rpc_error_is_an_error(self) -> None:
        server = FakeServer()
        server.replies["npi_validate"] = replying(error={"code": -32602, "message": "Invalid params"})
        code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("JSON-RPC error -32602 for tools/call: Invalid params", err)

    def test_a_json_rpc_error_with_an_http_error_status_is_an_error_of_the_server(self) -> None:
        server = FakeServer()
        server.replies["npi_validate"] = lambda payload: json_response(
            {"jsonrpc": "2.0", "id": payload["id"], "error": {"code": -32602, "message": "Invalid params"}}, status=400
        )
        code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("JSON-RPC error -32602 for tools/call (HTTP 400): Invalid params", err)

    def test_an_error_is_printed_as_one_line_of_ascii(self) -> None:
        server = FakeServer()
        server.replies["npi_validate"] = replying(error={"code": 1, "message": "bad\x1b[31m\nvalue é"})
        _, _, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual(err.count("\n"), 1)
        self.assertTrue(err.isascii())
        self.assertNotIn("\x1b", err)

    def test_a_server_with_no_tools_is_an_error(self) -> None:
        server = FakeServer()
        server.replies["initialize"] = replying(result={"protocolVersion": "2025-06-18", "capabilities": {}})
        code, _, err = run(server, "tools", "npi")
        self.assertEqual(code, 1)
        self.assertIn("does not offer tools", err)

    def test_an_answer_over_the_size_limit_is_an_error(self) -> None:
        server = FakeServer()
        server.replies["npi_validate"] = replying(result={"content": [{"type": "text", "text": "x" * 4096}]})
        with unittest.mock.patch.object(hsl, "MAX_RESPONSE_BYTES", 1024):
            code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("larger than 1024 bytes", err)

    def test_a_stream_that_never_answers_stops_at_the_deadline(self) -> None:
        class Endless:
            def readline(self, size: int = -1, /) -> bytes:
                return b": keep-alive\n"

            def close(self) -> None:
                pass

        ticks = iter(range(0, 100000, 10))
        client = hsl.McpClient(
            "https://example.invalid/mcp",
            lambda url, headers, body, timeout: hsl.HttpResponse(200, {"content-type": "text/event-stream"}, Endless()),
            clock=lambda: float(next(ticks)),
        )
        with self.assertRaises(hsl.UnavailableError) as raised:
            client.initialize()
        self.assertIn("no complete answer", str(raised.exception))


class RefusalTests(unittest.TestCase):
    def refusal(self, status: int, headers: dict[str, str], body: str = "") -> str:
        server = FakeServer()
        server.replies["initialize"] = lambda payload: text_response(body, status, headers)
        code, out, err = run(server, "call", "npi", "npi_validate")
        self.assertEqual((code, out), (3, ""))
        # The script stops after a refusal: it sends no second request.
        self.assertEqual(len(server.requests), 1)
        return err

    def test_a_server_that_asks_for_a_sign_in(self) -> None:
        self.assertIn("asks for a sign-in (HTTP 401)", self.refusal(401, {"www-authenticate": "Bearer"}))
        self.assertIn("asks for a sign-in (HTTP 403)", self.refusal(403, {"www-authenticate": "Bearer"}))

    def test_cloudflare_error_1010(self) -> None:
        err = self.refusal(403, {"server": "cloudflare"}, "error code: 1010")
        self.assertIn("refused this client", err)
        self.assertIn("health-science-lookup/1.0", err)

    def test_cloudflare_challenge(self) -> None:
        self.assertIn("challenge", self.refusal(403, {"cf-mitigated": "challenge", "server": "cloudflare"}))

    def test_rate_limit(self) -> None:
        err = self.refusal(429, {"retry-after": "30"})
        self.assertIn("limits the rate of requests (HTTP 429). The Retry-After header says: 30.", err)

    def test_a_403_that_is_not_from_cloudflare(self) -> None:
        self.assertIn("the server returned HTTP 403.", self.refusal(403, {"server": "CloudFront"}, "Request blocked"))

    def test_a_server_error_does_not_repeat_the_body(self) -> None:
        err = self.refusal(500, {}, "secret detail")
        self.assertIn("the server returned HTTP 500.", err)
        self.assertNotIn("secret detail", err)

    def test_a_redirect(self) -> None:
        self.assertIn("redirected the request (HTTP 302)", self.refusal(302, {"location": "https://example.com/"}))

    def test_a_blocked_network(self) -> None:
        def blocked(url: str, headers: dict[str, str], body: bytes, timeout: float) -> hsl.HttpResponse:
            raise hsl.UnavailableError("cannot reach the server: blocked.")

        code, out, err = run(blocked, "call", "npi", "npi_validate")
        self.assertEqual((code, out, err), (3, "", "hsl.py: cannot reach the server: blocked.\n"))


class _Handler(BaseHTTPRequestHandler):
    """Answers POST /mcp with JSON, POST /redirect with a redirect, and
    POST /slow with nothing while the client waits."""

    seen: list[dict[str, str]] = []
    # Set by the test of a slow server when the client has its timeout.
    timed_out = threading.Event()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        if self.path == "/slow":
            # No answer until the test has its timeout. The request is not
            # put in ``seen``, which a later test could read.
            type(self).timed_out.wait(10)
            return
        type(self).seen.append({"path": self.path, "user-agent": self.headers.get("User-Agent", "")})
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/mcp")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": {"ok": True}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


class UrllibTransportTests(unittest.TestCase):
    server: ThreadingHTTPServer
    thread: threading.Thread

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self) -> None:
        _Handler.seen.clear()

    def address(self, path: str) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}{path}"

    def test_the_request_has_the_user_agent_of_the_script(self) -> None:
        client = hsl.McpClient(self.address("/mcp"))
        self.assertEqual(client._request("ping"), {"ok": True})
        self.assertEqual(_Handler.seen, [{"path": "/mcp", "user-agent": "health-science-lookup/1.0"}])

    def test_a_redirect_is_not_followed(self) -> None:
        client = hsl.McpClient(self.address("/redirect"))
        with self.assertRaises(hsl.UnavailableError) as raised:
            client._request("ping")
        self.assertIn("redirected the request (HTTP 302)", str(raised.exception))
        self.assertEqual([request["path"] for request in _Handler.seen], ["/redirect"])

    def test_no_server_at_the_address(self) -> None:
        closed = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = closed.server_address[1]
        closed.server_close()
        client = hsl.McpClient(f"http://127.0.0.1:{port}/mcp")
        with self.assertRaises(hsl.UnavailableError) as raised:
            client._request("ping")
        self.assertIn("cannot reach the server", str(raised.exception))

    def test_a_server_that_does_not_answer_in_time(self) -> None:
        self.addCleanup(_Handler.timed_out.set)
        with self.assertRaises(hsl.UnavailableError) as raised:
            hsl.urllib_transport(self.address("/slow"), {"Content-Type": "application/json"}, b'{"id": 1}', 0.3)
        self.assertIn("the server sent no answer in 0.3 seconds", str(raised.exception))

    def test_a_connection_that_closes_with_no_answer_is_not_a_blocked_network(self) -> None:
        closed = http.client.RemoteDisconnected("Remote end closed connection without response")
        opening = unittest.mock.patch("urllib.request.OpenerDirector.open", side_effect=closed)
        with opening, self.assertRaises(hsl.UnavailableError) as raised:
            hsl.urllib_transport("http://127.0.0.1:9/mcp", {}, b"{}", 30.0)
        self.assertIn("the connection failed before the answer came: Remote end closed", str(raised.exception))

    def test_a_timeout_of_the_connection_is_not_a_slow_server(self) -> None:
        # urllib wraps a timeout of the connection in URLError. A network that
        # drops the packets gives this failure, so the message has the hint
        # about a sandbox or a firewall.
        for wait in (TimeoutError("timed out"), socket.timeout("timed out")):
            for failure, message in (
                (urllib.error.URLError(wait), "cannot reach the server: timed out. A sandbox or a firewall"),
                (wait, "the server sent no answer in 30 seconds"),
            ):
                with self.subTest(failure=repr(failure)):
                    opening = unittest.mock.patch("urllib.request.OpenerDirector.open", side_effect=failure)
                    with opening, self.assertRaises(hsl.UnavailableError) as raised:
                        hsl.urllib_transport("http://127.0.0.1:9/mcp", {}, b"{}", 30.0)
                    self.assertIn(message, str(raised.exception))


class DocTests(unittest.TestCase):
    def test_the_examples_in_the_docstrings(self) -> None:
        results = doctest.testmod(hsl)
        self.assertEqual(results.failed, 0)
        self.assertGreater(results.attempted, 0)


if __name__ == "__main__":
    unittest.main()
