"""Tests for skills/health-science/icd10-lookup/scripts/icd10.py.

The tests send nothing to the real server. A made-up server answers the
JSON-RPC requests in the test process, and two tests use an HTTP server on
127.0.0.1 to check the urllib transport.

Run from the repository root:

    make test

or, without Make:

    uv run tests/icd10-lookup/test_icd10.py
"""

from __future__ import annotations

import doctest
import io
import json
import sys
import threading
import unittest
import unittest.mock
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "health-science" / "icd10-lookup" / "scripts"))

import icd10

LOOKUP_DESCRIPTION = "Look up a code (FY2027 code set; history tracked from FY2020 for diagnosis)."
SEARCH_DESCRIPTION = "Search codes. History from FY2020. Serves the FY2027 code set (in effect Oct 1)."

# The codes that the made-up server has: (code type, code) -> short description.
CODES = {
    ("diagnosis", "E11.9"): "Type 2 diabetes mellitus without complications",
    ("diagnosis", "S72.001A"): "Fracture of unsp part of neck of right femur, init",
    ("procedure", "0DTJ4ZZ"): "Resection of Appendix, Percutaneous Endoscopic Approach",
    # The same 3 characters are a diagnosis code and a procedure header.
    ("diagnosis", "B02"): "Zoster [herpes zoster]",
    ("procedure", "B02"): "Imaging, Central Nervous Sys, CT Scan",
    # A made-up pair: the same 7 characters are a code in both code sets.
    ("diagnosis", "X00.0XXA"): "Exposure to uncontrolled fire in building, init",
    ("procedure", "X000XXA"): "A made-up procedure",
}


def json_response(value: Any, status: int = 200, headers: dict[str, str] | None = None) -> icd10.HttpResponse:
    body = b"" if value is None else json.dumps(value).encode()
    return icd10.HttpResponse(status, {"content-type": "application/json", **(headers or {})}, io.BytesIO(body))


def replying(**member: Any) -> Callable[[dict[str, Any]], icd10.HttpResponse]:
    """Return a reply that answers a request with the given result or error."""
    return lambda payload: json_response({"jsonrpc": "2.0", "id": payload["id"], **member})


def text_response(body: str, status: int, headers: dict[str, str]) -> icd10.HttpResponse:
    return icd10.HttpResponse(status, headers, io.BytesIO(body.encode()))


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
    """Answers the JSON-RPC requests of the script as the ICD-10 server does.

    ``replies`` replaces the answer to one JSON-RPC method or one tool: the
    key is the method name, or the tool name for a tools/call request, and
    the value is a function from the request payload to an HTTP response.
    """

    def __init__(self, event_streams: bool = False) -> None:
        self.event_streams = event_streams
        self.requests: list[tuple[dict[str, Any], dict[str, str]]] = []
        self.replies: dict[str, Callable[[dict[str, Any]], icd10.HttpResponse]] = {}
        self.descriptions = {"lookup_code": LOOKUP_DESCRIPTION, "search_codes": SEARCH_DESCRIPTION}
        self.search_results: dict[str, list[dict[str, Any]]] = {}
        self.init_headers: dict[str, str] = {}

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> icd10.HttpResponse:
        payload = json.loads(body)
        self.requests.append((payload, headers))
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
            return icd10.HttpResponse(200, {"content-type": "text/event-stream", **extra}, OpenStream(body))
        return json_response(message, headers=extra)

    def result(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}
        if method == "tools/list":
            return {"tools": [{"name": name, "description": text} for name, text in self.descriptions.items()]}
        data = self.tool(params["name"], params["arguments"])
        return {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data, "isError": False}

    def tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "search_codes":
            results = self.search_results.get(arguments["query"], [])
            return {"count": len(results), "results": results[: arguments["limit"]], "description_note": None}
        description = CODES.get((arguments["code_type"], arguments["code"]))
        if name == "lookup_code":
            code = {"code": arguments["code"], "short_description": description}
            return {"found": description is not None, "code": code if description else None}
        # is_valid is false here, as for a code that is only a category header.
        exists = description is not None
        return {"code": arguments["code"], "exists": exists, "is_valid": False, "message": "made up"}

    def calls(self, tool: str | None = None) -> list[dict[str, Any]]:
        """Return the arguments of each tools/call request, in order."""
        params = [payload["params"] for payload, _ in self.requests if payload["method"] == "tools/call"]
        return [call["arguments"] for call in params if tool is None or call["name"] == tool]


def run(server: icd10.Transport, *argv: str) -> tuple[int, str, str]:
    """Run the script with a made-up server. Return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = icd10.main(list(argv), transport=server, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


class CodeCommandTests(unittest.TestCase):
    def test_a_code_with_no_dot_is_found_with_the_dot(self) -> None:
        server = FakeServer()
        code, out, err = run(server, "code", "e119")
        self.assertEqual((code, err), (0, ""))
        result = json.loads(out)
        self.assertTrue(result["found"])
        self.assertEqual(result["requested_code"], "e119")
        self.assertEqual(
            result["tried"],
            [
                {"code_set": "ICD-10-CM", "code": "E119"},
                {"code_set": "ICD-10-CM", "code": "E11.9"},
                {"code_set": "ICD-10-PCS", "code": "E119"},
            ],
        )
        (match,) = result["matches"]
        self.assertEqual((match["code_set"], match["code_used"]), ("ICD-10-CM", "E11.9"))
        self.assertEqual(
            match["lookup"],
            {"found": True, "code": {"code": "E11.9", "short_description": CODES["diagnosis", "E11.9"]}},
        )
        # The answer of validate_code is printed as the server gave it.
        self.assertEqual(
            match["validation"], {"code": "E11.9", "exists": True, "is_valid": False, "message": "made up"}
        )

    def test_a_dotted_code_is_looked_up_once(self) -> None:
        server = FakeServer()
        run(server, "code", "E11.9")
        self.assertEqual([call["code"] for call in server.calls("lookup_code")], ["E11.9"])

    def test_seven_characters_with_no_dot_can_be_a_diagnosis_code(self) -> None:
        server = FakeServer()
        result = json.loads(run(server, "code", "S72001A")[1])
        self.assertEqual([m["code_used"] for m in result["matches"]], ["S72.001A"])
        self.assertEqual([m["code_set"] for m in result["matches"]], ["ICD-10-CM"])
        self.assertEqual(result["tried"][-1], {"code_set": "ICD-10-PCS", "code": "S72001A"})

    def test_a_procedure_code_keeps_its_leading_zero(self) -> None:
        server = FakeServer()
        result = json.loads(run(server, "code", "0DTJ4ZZ")[1])
        (match,) = result["matches"]
        self.assertEqual((match["code_set"], match["code_used"]), ("ICD-10-PCS", "0DTJ4ZZ"))
        # No diagnosis code starts with a digit, so only one code set is tried.
        self.assertEqual(result["tried"], [{"code_set": "ICD-10-PCS", "code": "0DTJ4ZZ"}])
        self.assertEqual(server.calls("validate_code"), [{"code": "0DTJ4ZZ", "code_type": "procedure"}])

    def test_every_code_is_looked_up_in_a_code_set(self) -> None:
        for code in ("12", "1.2", "E", "E11", "0DTJ4ZZ", "S72001A", "A.1"):
            server = FakeServer()
            result = json.loads(run(server, "code", code)[1])
            self.assertTrue(result["tried"], code)
            self.assertEqual(len(server.calls("lookup_code")), len(result["tried"]), code)

    def test_a_short_code_in_both_code_sets_gives_two_matches(self) -> None:
        server = FakeServer()
        result = json.loads(run(server, "code", "B02")[1])
        self.assertEqual(
            [(m["code_set"], m["code_used"]) for m in result["matches"]], [("ICD-10-CM", "B02"), ("ICD-10-PCS", "B02")]
        )

    def test_a_code_in_both_code_sets_gives_two_matches(self) -> None:
        server = FakeServer()
        result = json.loads(run(server, "code", "X000XXA")[1])
        self.assertEqual(
            [(m["code_set"], m["code_used"]) for m in result["matches"]],
            [("ICD-10-CM", "X00.0XXA"), ("ICD-10-PCS", "X000XXA")],
        )

    def test_type_limits_the_lookup_to_one_code_set(self) -> None:
        server = FakeServer()
        code, out, _ = run(server, "code", "E11.9", "--type", "procedure")
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertFalse(result["found"])
        self.assertEqual(result["tried"], [{"code_set": "ICD-10-PCS", "code": "E11.9"}])

    def test_a_code_that_the_server_does_not_have_is_an_answer(self) -> None:
        server = FakeServer()
        code, out, err = run(server, "code", "ZZZ.99")
        self.assertEqual((code, err), (0, ""))
        result = json.loads(out)
        self.assertFalse(result["found"])
        self.assertEqual(result["matches"], [])
        self.assertEqual(server.calls("validate_code"), [])

    def test_the_date_is_sent_only_when_given(self) -> None:
        server = FakeServer()
        run(server, "code", "E11.9")
        run(server, "code", "E11.9", "--as-of", "2024-10-01")
        first, second = server.calls("lookup_code")
        self.assertNotIn("as_of", first)
        self.assertEqual(second["as_of"], "2024-10-01")
        self.assertEqual(server.calls("validate_code")[1]["as_of"], "2024-10-01")

    def test_a_failed_validation_after_a_lookup_prints_no_result(self) -> None:
        server = FakeServer()
        server.replies["validate_code"] = lambda payload: json_response(None, status=500)
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual(code, icd10.EXIT_UNAVAILABLE)
        self.assertEqual(out, "")
        self.assertIn("HTTP 500", err)


class ReleaseTests(unittest.TestCase):
    def test_the_release_comes_from_the_tool_description(self) -> None:
        server = FakeServer()
        self.assertEqual(json.loads(run(server, "code", "E11.9")[1])["code_set_release"], "FY2027")

    def test_the_release_is_not_the_first_year_of_the_history(self) -> None:
        self.assertEqual(icd10.release_of(SEARCH_DESCRIPTION), "FY2027")
        self.assertIsNone(icd10.release_of("History tracked from FY2020 for diagnosis, FY2021 for procedure."))

    def test_the_release_is_null_when_the_description_does_not_give_it(self) -> None:
        server = FakeServer()
        server.descriptions = {"lookup_code": "Look up a code."}
        code, out, _ = run(server, "code", "E11.9")
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)["code_set_release"])


class SearchCommandTests(unittest.TestCase):
    def test_search_sends_the_type_and_the_filters(self) -> None:
        server = FakeServer()
        server.search_results["resection appendix"] = [{"code": "0DTJ0ZZ"}, {"code": "0DTJ4ZZ"}, {"code": "0DTJ7ZZ"}]
        code, out, _ = run(server, "search", " resection  appendix ", "--type", "procedure", "--limit", "2")
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(
            server.calls("search_codes"),
            [
                {
                    "query": "resection appendix",
                    "code_type": "procedure",
                    "search_by": "description",
                    "valid_for_hipaa_only": True,
                    "limit": 2,
                }
            ],
        )
        self.assertEqual(result["code_set"], "ICD-10-PCS")
        self.assertEqual(result["code_set_release"], "FY2027")
        self.assertEqual((result["count"], result["limit_reached"]), (2, True))
        self.assertEqual([r["code"] for r in result["results"]], ["0DTJ0ZZ", "0DTJ4ZZ"])

    def test_no_result_is_an_answer(self) -> None:
        server = FakeServer()
        code, out, _ = run(server, "search", "appendectomy", "--type", "procedure")
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((result["count"], result["limit_reached"], result["results"]), (0, False, []))

    def test_a_code_prefix_keeps_its_leading_zeros(self) -> None:
        server = FakeServer()
        server.search_results["00"] = [{"code": "001"}]
        result = json.loads(run(server, "search", "00", "--type", "procedure", "--by", "code", "--exact")[1])
        (call,) = server.calls("search_codes")
        self.assertEqual((call["query"], call["search_by"], call["exact"]), ("00", "code", True))
        self.assertEqual(result["query_used"], "00")
        # The server does not filter a code search, so the output must not
        # say that the results are billable codes only.
        self.assertNotIn("valid_for_hipaa_only", call)
        self.assertFalse(result["billable_only"])

    def test_a_diagnosis_prefix_with_no_dot_is_searched_with_the_dot(self) -> None:
        server = FakeServer()
        server.search_results["E11.6"] = [{"code": "E11.61"}]
        result = json.loads(run(server, "search", "E116", "--type", "diagnosis", "--by", "code")[1])
        self.assertEqual([call["query"] for call in server.calls("search_codes")], ["E116", "E11.6"])
        self.assertEqual((result["query"], result["query_used"], result["count"]), ("E116", "E11.6", 1))

    def test_include_non_billable_turns_off_the_filter(self) -> None:
        server = FakeServer()
        result = json.loads(run(server, "search", "diabetes", "--type", "diagnosis", "--include-non-billable")[1])
        self.assertFalse(server.calls("search_codes")[0]["valid_for_hipaa_only"])
        self.assertFalse(result["billable_only"])


class UsageTests(unittest.TestCase):
    def assert_usage_error(self, *argv: str) -> None:
        server = FakeServer()
        stderr = io.StringIO()
        with self.assertRaises(SystemExit) as raised, unittest.mock.patch("sys.stderr", stderr):
            run(server, *argv)
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(server.requests, [], "a usage error must send no request")

    def test_search_needs_a_type(self) -> None:
        self.assert_usage_error("search", "diabetes")

    def test_a_date_must_be_a_real_date_in_iso_form(self) -> None:
        self.assert_usage_error("code", "E11.9", "--as-of", "10/01/2024")
        self.assert_usage_error("code", "E11.9", "--as-of", "2024-02-30")
        self.assert_usage_error("code", "E11.9", "--as-of", "20241001")

    def test_a_code_has_only_letters_digits_and_dots(self) -> None:
        self.assert_usage_error("code", "E11.9 John Smith")
        self.assert_usage_error("code", "E11.9123456")
        self.assert_usage_error("search", "E11 9", "--type", "diagnosis", "--by", "code")

    def test_a_query_is_short(self) -> None:
        self.assert_usage_error("search", "x" * 101, "--type", "diagnosis")
        self.assert_usage_error("search", "  ", "--type", "diagnosis")

    def test_exact_needs_a_code_search(self) -> None:
        self.assert_usage_error("search", "diabetes", "--type", "diagnosis", "--exact")

    def test_the_limit_is_from_1_to_200(self) -> None:
        self.assert_usage_error("search", "diabetes", "--type", "diagnosis", "--limit", "0")
        self.assert_usage_error("search", "diabetes", "--type", "diagnosis", "--limit", "201")


class ProtocolTests(unittest.TestCase):
    def test_the_handshake_comes_first_and_each_request_names_the_client(self) -> None:
        server = FakeServer()
        server.init_headers = {"mcp-session-id": "session-1"}
        run(server, "code", "E11.9")
        methods = [payload["method"] for payload, _ in server.requests]
        self.assertEqual(methods[:2], ["initialize", "notifications/initialized"])
        client = server.requests[0][0]["params"]["clientInfo"]
        self.assertEqual(client, {"name": "icd10-lookup", "version": icd10.CLIENT_VERSION})
        for _, headers in server.requests:
            self.assertEqual(headers["User-Agent"], f"icd10-lookup/{icd10.CLIENT_VERSION}")
            self.assertEqual(headers["Accept"], "application/json, text/event-stream")
        self.assertNotIn("MCP-Protocol-Version", server.requests[0][1])
        for _, headers in server.requests[1:]:
            self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")
            self.assertEqual(headers["Mcp-Session-Id"], "session-1")

    def test_an_event_stream_is_read_up_to_the_answer(self) -> None:
        server = FakeServer(event_streams=True)
        code, out, err = run(server, "code", "E119")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["matches"][0]["code_used"], "E11.9")

    def test_event_data_on_several_lines_is_one_message(self) -> None:
        body = b': a comment\ndata: {"jsonrpc": "2.0",\r\ndata: "id": 7, "result": {"ok": true}}\r\n\r\n'
        answer = icd10._event_stream_answer(iter(body.splitlines(keepends=True)), 7)
        self.assertEqual(answer, {"jsonrpc": "2.0", "id": 7, "result": {"ok": True}})

    def test_an_answer_to_another_request_is_not_the_answer(self) -> None:
        server = FakeServer()
        server.replies["tools/list"] = lambda payload: json_response({"jsonrpc": "2.0", "id": 999, "result": {}})
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
        self.assertIn("no JSON-RPC answer to the tools/list request", err)

    def test_http_202_is_no_answer_to_a_tool_call(self) -> None:
        server = FakeServer()
        server.replies["lookup_code"] = lambda payload: json_response(None, status=202)
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
        self.assertIn("HTTP 202", err)

    def test_a_json_rpc_error_is_an_error(self) -> None:
        server = FakeServer()
        error = {"code": -32602, "message": "Unknown tool"}
        server.replies["lookup_code"] = replying(error=error)
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
        self.assertIn("JSON-RPC error -32602 for tools/call: Unknown tool", err)

    def test_a_tool_error_is_an_error_with_the_text_of_the_server(self) -> None:
        server = FakeServer()
        result = {"content": [{"type": "text", "text": "Invalid as_of date"}], "isError": True}
        server.replies["lookup_code"] = replying(result=result)
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
        self.assertIn("the lookup_code tool reported an error: Invalid as_of date", err)

    def test_a_result_as_text_only_is_read(self) -> None:
        server = FakeServer()
        result = {"content": [{"type": "text", "text": json.dumps({"found": False, "code": None})}]}
        server.replies["lookup_code"] = replying(result=result)
        code, out, _ = run(server, "code", "E11.9")
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out)["found"])

    def test_a_result_with_no_expected_field_is_an_error(self) -> None:
        for result in ({"structuredContent": {"other": 1}}, {"content": [{"type": "text", "text": "not JSON"}]}):
            server = FakeServer()
            server.replies["lookup_code"] = replying(result=result)
            code, out, err = run(server, "code", "E11.9")
            self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
            self.assertIn("no `found` field", err)

    def test_a_flag_that_is_not_true_or_false_is_an_error(self) -> None:
        for found in (None, "false", 1):
            server = FakeServer()
            server.replies["lookup_code"] = replying(result={"structuredContent": {"found": found, "code": None}})
            code, out, err = run(server, "code", "E11.9")
            self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
            self.assertIn("`found` field that is not true or false", err)

    def test_answers_that_do_not_agree_are_an_error(self) -> None:
        missing = {"structuredContent": {"code": "E11.9", "exists": False, "message": "not found"}}
        other = {"structuredContent": {"found": True, "code": {"code": "E11.8"}}}
        other_validated = {"structuredContent": {"code": "E11.8", "exists": True, "message": "valid"}}
        cases = (("validate_code", missing), ("lookup_code", other), ("validate_code", other_validated))
        for tool, result in cases:
            server = FakeServer()
            server.replies[tool] = replying(result=result)
            code, out, err = run(server, "code", "E11.9")
            self.assertEqual((code, out), (icd10.EXIT_ERROR, ""), tool)
            self.assertIn("lookup_code and validate_code for E11.9 do not agree", err)

    def test_an_error_is_printed_as_one_line_of_ascii(self) -> None:
        server = FakeServer()
        result = {"content": [{"type": "text", "text": "bad\nicd10.py: fake line \x1b[2J"}], "isError": True}
        server.replies["lookup_code"] = replying(result=result)
        err = run(server, "code", "E11.9")[2]
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("bad\\nicd10.py: fake line \\x1b[2J", err)

    def test_an_answer_that_ends_after_the_deadline_is_not_used(self) -> None:
        now = [0.0]

        class Slow(io.BytesIO):
            def readline(self, size: int | None = -1, /) -> bytes:
                now[0] += icd10.REQUEST_DEADLINE + 1
                return super().readline(size)

        # The line is complete, and the script must still not pass it on.
        with self.assertRaises(icd10.UnavailableError):
            next(icd10._lines(Slow(b"{}\n"), icd10.REQUEST_DEADLINE, lambda: now[0]))

    def test_a_response_must_be_json_rpc_2_with_the_number_of_the_request(self) -> None:
        answer = {"jsonrpc": "2.0", "id": 1, "result": {}}
        self.assertEqual(icd10._matching(answer, 1), answer)
        self.assertEqual(icd10._matching([{"jsonrpc": "2.0", "method": "ping", "id": 1}, answer], 1), answer)
        self.assertIsNone(icd10._matching({"id": 1, "result": {}}, 1))
        self.assertIsNone(icd10._matching({"jsonrpc": "2.0", "id": True, "result": {}}, 1))
        self.assertIsNone(icd10._matching({"jsonrpc": "2.0", "id": "1", "result": {}}, 1))

    def test_an_event_with_no_empty_line_after_it_is_not_an_answer(self) -> None:
        body = b'data: {"jsonrpc": "2.0", "id": 7, "result": {}}\n'
        self.assertIsNone(icd10._event_stream_answer(iter(body.splitlines(keepends=True)), 7))

    def test_the_deadline_starts_before_the_request_is_sent(self) -> None:
        now = [0.0]

        def slow(url: str, headers: dict[str, str], body: bytes, timeout: float) -> icd10.HttpResponse:
            now[0] += icd10.REQUEST_DEADLINE + 1
            return json_response({"jsonrpc": "2.0", "id": 1, "result": {}})

        client = icd10.McpClient(slow, clock=lambda: now[0])
        with self.assertRaises(icd10.UnavailableError) as raised:
            client._request("ping")
        self.assertIn("no complete answer", str(raised.exception))

    def test_a_server_with_no_tools_is_an_error(self) -> None:
        server = FakeServer()
        result = {"protocolVersion": "2025-06-18", "capabilities": {}}
        server.replies["initialize"] = replying(result=result)
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
        self.assertIn("does not offer tools", err)

    def test_an_answer_over_the_size_limit_is_an_error(self) -> None:
        server = FakeServer()
        big = b'{"padding": "' + b"x" * icd10.MAX_RESPONSE_BYTES + b'"}'
        server.replies["tools/list"] = lambda payload: icd10.HttpResponse(
            200, {"content-type": "application/json"}, io.BytesIO(big)
        )
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_ERROR, ""))
        self.assertIn("larger than", err)

    def test_a_stream_that_never_answers_stops_at_the_deadline(self) -> None:
        class Endless:
            def readline(self, size: int = -1, /) -> bytes:
                return b": keep-alive\n"

            def close(self) -> None:
                pass

        ticks = iter(range(0, 10**6, 10))
        with self.assertRaises(icd10.UnavailableError) as raised:
            list(icd10._lines(Endless(), 25.0, lambda: float(next(ticks))))
        self.assertIn("no complete answer", str(raised.exception))


class RefusalTests(unittest.TestCase):
    """Each kind of refusal has its own message and the exit code 3."""

    def refused(self, response: icd10.HttpResponse) -> str:
        server = FakeServer()
        server.replies["initialize"] = lambda payload: response
        code, out, err = run(server, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_UNAVAILABLE, ""))
        self.assertEqual(len(server.requests), 1, "the script must stop at the first refusal")
        return err

    def test_cloudflare_error_1010(self) -> None:
        body = json.dumps({"title": "Error 1010: Access denied", "status": 403, "secret": "do-not-print"})
        err = self.refused(text_response(body, 403, {"server": "cloudflare", "cf-ray": "abc"}))
        self.assertIn("refused this client (HTTP 403, error 1010)", err)
        self.assertNotIn("do-not-print", err)

    def test_cloudflare_challenge(self) -> None:
        headers = {"server": "cloudflare", "cf-mitigated": "challenge"}
        err = self.refused(text_response("<html>Just a moment...</html>", 403, headers))
        self.assertIn("challenge (HTTP 403)", err)

    def test_rate_limit(self) -> None:
        err = self.refused(text_response("slow down", 429, {"retry-after": "120"}))
        self.assertIn("limits the rate of requests (HTTP 429)", err)
        self.assertIn("Retry-After header says: 120", err)

    def test_cloudflare_error_1015_is_a_rate_limit(self) -> None:
        err = self.refused(text_response("error code: 1015", 403, {"server": "cloudflare"}))
        self.assertIn("limits the rate of requests (HTTP 403)", err)

    def test_a_403_that_is_not_from_cloudflare(self) -> None:
        err = self.refused(text_response("error 1010", 403, {"server": "nginx"}))
        self.assertIn("the server returned HTTP 403", err)

    def test_a_server_error(self) -> None:
        self.assertIn("the server returned HTTP 503", self.refused(text_response("", 503, {})))

    def test_a_redirect(self) -> None:
        err = self.refused(text_response("", 307, {"location": "https://example.com/"}))
        self.assertIn("redirected the request (HTTP 307)", err)
        self.assertNotIn("example.com", err)

    def test_a_blocked_network(self) -> None:
        def blocked(url: str, headers: dict[str, str], body: bytes, timeout: float) -> icd10.HttpResponse:
            raise icd10.UnavailableError("cannot reach the server: [WinError 10061] refus" + chr(233) + ".")

        code, out, err = run(blocked, "code", "E11.9")
        self.assertEqual((code, out), (icd10.EXIT_UNAVAILABLE, ""))
        self.assertIn("cannot reach the server", err)
        self.assertTrue(err.isascii())


class _Handler(BaseHTTPRequestHandler):
    """Answers a ping at /mcp, and redirects every other path to /mcp."""

    seen: list[dict[str, str]] = []

    def do_POST(self) -> None:  # noqa: N802 (the name that http.server calls)
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        type(self).seen.append({name.lower(): value for name, value in self.headers.items()})
        if self.path != "/mcp":
            self.send_response(307)
            self.send_header("Location", "/mcp")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": {"path": self.path}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


class UrllibTransportTests(unittest.TestCase):
    """The real transport, with an HTTP server on 127.0.0.1."""

    server: ThreadingHTTPServer
    environment: Any

    @classmethod
    def setUpClass(cls) -> None:
        # Without this, urllib sends the request to a proxy that the
        # environment sets, and the proxy cannot reach 127.0.0.1 here.
        cls.environment = unittest.mock.patch.dict("os.environ", {"no_proxy": "127.0.0.1"})
        cls.environment.start()
        cls.addClassCleanup(cls.environment.stop)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        _Handler.seen.clear()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}{path}"

    def test_the_request_has_the_user_agent_of_the_script(self) -> None:
        client = icd10.McpClient(endpoint=self.url("/mcp"))
        self.assertEqual(client._request("ping"), {"path": "/mcp"})
        (headers,) = _Handler.seen
        self.assertEqual(headers["user-agent"], icd10.USER_AGENT)
        self.assertEqual(headers["content-type"], "application/json")

    def test_a_redirect_is_not_followed(self) -> None:
        client = icd10.McpClient(endpoint=self.url("/moved"))
        with self.assertRaises(icd10.UnavailableError) as raised:
            client._request("ping")
        self.assertIn("redirected the request (HTTP 307)", str(raised.exception))
        self.assertEqual(len(_Handler.seen), 1, "the script must not send the request to the new address")

    def test_no_server_at_the_address(self) -> None:
        closed = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = closed.server_address[1]
        closed.server_close()
        client = icd10.McpClient(endpoint=f"http://127.0.0.1:{port}/mcp")
        with self.assertRaises(icd10.UnavailableError) as raised:
            client._request("ping")
        self.assertIn("cannot reach the server", str(raised.exception))


class DocTests(unittest.TestCase):
    def test_the_examples_in_the_docstrings(self) -> None:
        self.assertEqual(doctest.testmod(icd10).failed, 0)


if __name__ == "__main__":
    unittest.main()
