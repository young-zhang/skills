"""Tests for skills/utilities/discover-api/scripts/replay.py against a local test
server with made-up data.

Run from the repository root:

    make test

or, without Make:

    uv run tests/discover-api/test_replay.py
"""

from __future__ import annotations

import contextlib
import doctest
import gzip
import io
import itertools
import json
import sys
import tempfile
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "utilities" / "discover-api" / "scripts"))

import replay
import workdir

TOKEN = "made-up-token-value-1234567890"
SECRETS = [TOKEN, "Pat Example", "PAT-77", "91", "77"]
SEEN: list[dict[str, Any]] = []
COUNTER = itertools.count(1)
YEARS = {
    "2024": [{"name": "Pat Example", "value": 91}],
    "2023": [{"name": "Pat Example", "value": 77}, {"name": "Pat Example", "value": 78}],
}


def results(year: str) -> dict[str, Any]:
    """The answer of the made-up site for one year. ``requestId`` changes
    with each request."""
    return {"items": YEARS[year], "total": len(YEARS[year]), "requestId": f"r{next(COUNTER)}"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - the name that http.server calls
        self.answer()

    def do_POST(self) -> None:  # noqa: N802
        self.answer()

    def answer(self) -> None:
        size = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(size).decode()
        SEEN.append(
            {
                "method": self.command,
                "path": self.path,
                "cookie": self.headers.get("cookie"),
                "type": self.headers.get("content-type"),
                "encoding": self.headers.get("accept-encoding"),
                "accept": self.headers.get("accept"),
                "agent": self.headers.get("user-agent"),
                "body": body,
            }
        )
        year = "2023" if "2023" in self.path + body else "2024"
        status, kind = 200, "application/json"
        if self.path.startswith("/moved"):
            self.send_response(302)
            self.send_header("location", "/api/results?year=2024")
            self.end_headers()
            return
        if "year=drop" in self.path:
            # Close the connection with no answer.
            self.close_connection = True
            return
        if self.path.startswith("/busy") or "year=busy" in self.path:
            status, data = 429, json.dumps({"message": "slow down"})
        elif "year=bad" in self.path:
            status, data = 400, json.dumps({"error": {"code": "bad-year"}})
        elif self.headers.get("x-auth") != TOKEN:
            data, kind = "<html><form>login</form></html>", "text/html"
        elif "year=1999" in self.path:
            # A year with no data: an error field and an empty list.
            data = json.dumps({"error": {"code": "no-data"}, "items": []})
        elif "year=nested" in self.path:
            # More nested levels than Python reads, around the word of a bot protection service.
            data = "[" * 5000 + '"captcha"' + "]" * 5000
        elif "year=word" in self.path:
            # Data that holds the word of a bot protection service.
            data = json.dumps({"items": [{"name": "a captcha story", "value": 1}], "total": 1, "requestId": "r0"})
        elif self.path.startswith("/api/needs"):
            # For the removal test. "key" is required, and "limit" cuts the
            # list. The address /api/needs-calm blocks a request that has no
            # "calm", /api/needs-human shows it a challenge page when it has
            # no "human", and /api/needs-alive gives no answer when it has
            # no "alive". Each other parameter does nothing.
            route = urlsplit(self.path)
            names = dict(parse_qsl(route.query))
            if route.path.endswith("-alive") and "alive" not in names:
                self.close_connection = True
                return
            if route.path.endswith("-calm") and "calm" not in names:
                status, data = 429, json.dumps({"message": "slow down"})
            elif route.path.endswith("-human") and "human" not in names:
                status, data, kind = 403, "<html><div id='cf-chl-widget'>check</div></html>", "text/html"
            elif route.path.endswith("-soft") and "human" not in names:
                # A challenge with status 200 and a JSON body.
                data = json.dumps({"url": "https://geo.captcha-delivery.example/captcha/?c=datadome"})
            elif route.path.endswith("-widget") and "human" not in names:
                # A challenge page with status 200 and the widget of another service.
                data, kind = "<html><div class='g-recaptcha'>check</div></html>", "text/html"
            elif "key" not in names:
                status, data = 400, json.dumps({"error": {"code": "no-key"}})
            else:
                items = YEARS[year][: int(names.get("limit", 99))]
                data = json.dumps({"items": items, "total": len(items), "requestId": f"r{next(COUNTER)}"})
        elif self.path.startswith("/api/ignores-input"):
            data = json.dumps(results("2024"))
        elif self.path.startswith("/api/text"):
            data, kind = "plain answer", "text/plain"
        elif self.path.startswith("/api/drift"):
            # One item is always wrong, and another item changes with each request.
            data = json.dumps({"items": [{"value": 999}, {"value": next(COUNTER)}], "a": 1, "b": 2, "c": 3})
        elif self.path.startswith("/api/partial"):
            part = {"data": {"items": YEARS["2024"]}} if year == "2024" else {"error": f"e{next(COUNTER)}"}
            data = json.dumps(part)
        elif self.path.startswith("/api/typed"):
            data, kind = json.dumps(results(year)), "application/json; note=" + TOKEN
        elif self.path.startswith("/api/grows"):
            # Each second answer has one more item.
            data = json.dumps({"items": [1] if next(COUNTER) % 2 else [1, 999]})
        elif self.path.startswith("/api/b-is-text"):
            if year == "2024":
                data = json.dumps({"data": {"items": YEARS["2024"]}})
            else:
                data, kind = "temporarily unavailable", "text/plain"
        elif self.path.startswith("/api/latin"):
            self.send_response(200)
            self.send_header("content-type", "application/json; charset=iso-8859-1")
            self.end_headers()
            self.wfile.write(json.dumps({"name": "Andr" + chr(233)}, ensure_ascii=False).encode("latin-1"))
            return
        elif self.path.startswith("/api/marked"):
            # UTF-8 text with a byte order mark; the browser drops the mark.
            self.send_response(200)
            self.send_header("content-type", "text/csv")
            self.end_headers()
            self.wfile.write(b"\xef\xbb\xbfname,value")
            return
        elif self.path.startswith("/api/constant"):
            data = json.dumps({"items": YEARS["2023"], "total": 2})
        elif self.path.startswith("/api/noisy"):
            noise = {f"n{index}": next(COUNTER) for index in range(8)}
            data = json.dumps({"meta": noise, "data": {"items": YEARS[year]}})
        else:
            data = json.dumps(results(year))
        raw = data.encode()
        # A server that compresses the answer although the request asked for
        # no compression.
        coding = self.path.split("/")[2].split("?")[0] if self.path.startswith("/coded/") else ""
        if "year=br" in self.path or "year=busy-br" in self.path:
            coding = "br"  # an encoding that the script cannot read, for one input only
        if coding == "gzip":
            raw = gzip.compress(raw)
        elif coding == "deflate":
            raw = zlib.compress(raw)
        elif coding == "raw-deflate":
            packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
            raw, coding = packer.compress(raw) + packer.flush(), "deflate"
        elif coding == "both":
            # Two encodings, each one in a header of its own.
            raw, coding = gzip.compress(zlib.compress(raw)), "deflate gzip"
        # A body that ends before the length that the header gives.
        cut = "year=busy-cut" in self.path
        self.close_connection = cut
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(raw) + (50 if cut else 0)))
        for name in coding.split():
            self.send_header("content-encoding", name)
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args: Any) -> None:
        pass


class ReplayTest(unittest.TestCase):
    server: HTTPServer
    base: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        replay.PAUSE = 0

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        SEEN.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.file = workdir.start(self.root) / "request.json"

    def request(self, path: str, label: str = "A", seen: object = None, **changes: Any) -> dict[str, Any]:
        """A request of the file. ``seen`` is the answer that the browser got;
        the default is the answer of the site for the year in ``path``."""
        if seen is None:
            seen = results("2023" if "2023" in path else "2024")
        text = seen if isinstance(seen, str) else json.dumps(seen)
        request: dict[str, Any] = {
            "label": label,
            "method": "GET",
            "url": self.base + path,
            "headers": [["x-auth", TOKEN], ["accept", "application/json"]],
            "body": None,
            "observed": {"status": 200, "type": "application/json", "state": "present", "body": text},
        }
        request.update(changes)
        return request

    def run_replay(self, requests: list[dict[str, Any]], *args: str, file: Path | None = None) -> tuple[int, str]:
        target = file or self.file
        target.write_text(json.dumps({"source": "har", "requests": requests}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = replay.main([str(target), *args])
        return status, out.getvalue()

    def test_doctests(self) -> None:
        self.assertEqual(doctest.testmod(replay).failed, 0)

    def test_both_claims_are_proved(self) -> None:
        first = "/api/results/PAT-77?year=2024&k=a%20b&k=c"
        second = "/api/results/PAT-77?year=2023&k=a%20b&k=c"
        status, out = self.run_replay([self.request(first), self.request(second, "B")])
        self.assertEqual(status, 0, out)
        self.assertFalse(self.file.exists())
        self.assertEqual([seen["path"] for seen in SEEN], [first, first, second])
        self.assertEqual({seen["encoding"] for seen in SEEN}, {"identity"})
        for secret in SECRETS:
            self.assertNotIn(secret, out)
        self.assertIn("input A: GET -> 200", out)
        self.assertIn("not compared, because they change between two equal requests: 1 field: requestId", out)
        self.assertIn("headers sent: accept, x-auth", out)
        self.assertIn("requests sent: 3", out)
        self.assertIn("works outside the browser: proved", out)
        self.assertIn("the input selects the data: proved", out)
        self.assertIn("items[].name | str len 11", out)

    def test_a_site_that_ignores_the_input_is_not_proved(self) -> None:
        requests = [
            self.request("/api/ignores-input?year=2024"),
            self.request("/api/ignores-input?year=2023", "B", seen=results("2023")),
        ]
        status, out = self.run_replay(requests)
        self.assertEqual(status, 1, out)
        self.assertIn("works outside the browser: proved", out)
        self.assertIn(
            "the input selects the data: not proved: the answer differs from the answer of the browser in 3 fields: "
            "items[].name, items[].value, total",
            out,
        )
        for secret in SECRETS:
            self.assertNotIn(secret, out)

    def test_changed_data_is_not_proved(self) -> None:
        stale = {"items": [{"name": "Pat Example", "value": 5}], "total": 1, "requestId": "r0"}
        status, out = self.run_replay([self.request("/api/results?year=2024", seen=stale)])
        self.assertEqual(status, 1, out)
        self.assertIn(
            "works outside the browser: not proved: the answer differs from the answer of the browser in 1 field: items[].value",
            out,
        )

    def test_one_request_leaves_the_second_claim_untested(self) -> None:
        status, out = self.run_replay([self.request("/api/results?year=2024")])
        self.assertEqual(status, 0, out)
        self.assertEqual(len(SEEN), 2)
        self.assertIn("the input selects the data: not tested: the file has no request for input B", out)

    def test_the_same_data_for_both_inputs_is_not_proved(self) -> None:
        requests = [self.request("/api/results?year=2024"), self.request("/api/results?year=2024&page=1", "B")]
        status, out = self.run_replay(requests)
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 2)
        self.assertIn("not proved: the browser got the same data for input A and input B", out)

    def test_a_login_page_stops_after_one_request(self) -> None:
        requests = [self.request("/api/results?year=2024", headers=[]), self.request("/api/results?year=2023", "B")]
        status, out = self.run_replay(requests)
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 1)
        self.assertIn("not proved: HTML where the browser got data: a login page or a challenge page", out)
        self.assertIn("the input selects the data: not tested: the request for input A failed", out)
        self.assertNotIn("login</form>", out)

    def test_a_redirect_is_not_followed(self) -> None:
        status, out = self.run_replay([self.request("/moved")])
        self.assertEqual(status, 1, out)
        self.assertEqual([seen["path"] for seen in SEEN], ["/moved"])
        self.assertIn("status 302, a redirect", out)

    def test_too_many_requests(self) -> None:
        status, out = self.run_replay([self.request("/busy")])
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 1)
        self.assertIn("status 429, too many requests. Stop", out)

    def test_no_answer_of_the_browser(self) -> None:
        observed = {"status": 200, "type": "application/json", "state": "missing", "body": None}
        status, out = self.run_replay([self.request("/api/results?year=2024", observed=observed)])
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 1)
        self.assertIn("not tested: the capture has no answer of the browser for input A (missing)", out)
        self.assertIn("structure of the answer for input A:", out)

    def test_post_only_with_the_flag_and_with_the_same_body(self) -> None:
        body = '{"year":2024,  "name": "Zo\u00eb"}'
        post = self.request("/api/search", method="POST", body=body)
        status, out = self.run_replay([post])
        self.assertEqual((status, SEEN), (2, []), out)
        self.assertIn("POST not sent", out)
        self.assertFalse(self.file.exists())
        status, out = self.run_replay([post], "--read-post")
        self.assertEqual(status, 0, out)
        self.assertEqual(SEEN[0]["body"], body)
        self.assertEqual(SEEN[0]["type"], "text/plain;charset=UTF-8")

    def test_requests_that_are_never_sent(self) -> None:
        mutation = json.dumps({"query": "mutation Send { send }"})
        minified = json.dumps({"operationName": "Send", "query": "query Read{items}mutation Send{send}"})
        upload = (
            '--x\r\nContent-Disposition: form-data; name="operations"\r\n\r\n'
            + mutation
            + '\r\n--x\r\nContent-Disposition: form-data; name="0"; filename="a.txt"\r\n\r\ntext\r\n--x--'
        )
        cases = [
            ([self.request("/api/x", method="PUT")], "PUT not sent"),
            ([self.request("/graphql", method="POST", body=mutation)], "a GraphQL mutation changes data"),
            ([self.request("/graphql", method="POST", body="[" + mutation + "]")], "a GraphQL mutation changes data"),
            ([self.request("/graphql", method="POST", body="mutation Delete { deleteAll }")], "a GraphQL mutation"),
            ([self.request("/graphql", method="POST", body="query=mutation+Send+%7B+send+%7D")], "a GraphQL mutation"),
            ([self.request("/api/x", method=TOKEN)], "This method is not sent"),
            ([self.request("/graphql", method="POST", body=minified)], "a GraphQL mutation changes data"),
            ([self.request("/graphql", method="POST", body=upload)], "a GraphQL mutation changes data"),
            ([self.request("/a"), self.request("/b", "B", url="http://other.example/b")], "different hosts"),
            ([self.request("/a", url="file:///etc/passwd")], "only http and https"),
            ([], "one or two requests"),
        ]
        for requests, message in cases:
            status, out = self.run_replay(requests, "--read-post")
            self.assertEqual((status, SEEN), (2, []), out)
            self.assertIn(message, out)
            self.assertNotIn(TOKEN.upper(), out.upper())
            self.assertFalse(self.file.exists())

    def test_root_limits_the_comparison(self) -> None:
        seen = {"meta": {f"n{index}": 0 for index in range(8)}, "data": {"items": YEARS["2024"]}}
        status, out = self.run_replay([self.request("/api/noisy?year=2024", seen=seen)])
        self.assertEqual(status, 1, out)
        self.assertIn("8 values change between two equal requests and only 2 stay the same", out)
        status, out = self.run_replay([self.request("/api/noisy?year=2024", seen=seen)], "--root", "data")
        self.assertEqual(status, 0, out)
        self.assertIn("items[].value | number", out)
        self.assertNotIn("meta", out)
        SEEN.clear()
        status, out = self.run_replay([self.request("/api/noisy?year=2024", seen=seen)], "--root", "other")
        self.assertEqual((status, SEEN), (2, []), out)
        self.assertIn("the --root path is not in the answer", out)

    def test_depth_limits_the_printed_structure_and_not_the_comparison(self) -> None:
        status, out = self.run_replay([self.request("/api/results?year=2024")], "--depth", "1")
        self.assertEqual(status, 0, out)
        self.assertIn("items[] | object len 2", out)
        self.assertNotIn("items[].name", out)
        self.assertIn("not shown: 2 fields deeper than 1 level (--depth N shows more levels)", out)
        stale = {"items": [{"name": "Pat Example", "value": 5}], "total": 1, "requestId": "r0"}
        status, out = self.run_replay([self.request("/api/results?year=2024", seen=stale)], "--depth", "1")
        self.assertEqual(status, 1, out)
        self.assertIn("differs from the answer of the browser in 1 field: items[].value", out)

    def both(self, path: str = "/api/results?year={}&k=a%20b", **changes: Any) -> list[dict[str, Any]]:
        """The requests for input A, the year 2024, and input B, the year 2023."""
        return [
            self.request(path.format("2024"), **changes),
            self.request(path.format("2023"), "B", seen=results("2023"), **changes),
        ]

    def test_set_sends_one_more_request_for_another_input(self) -> None:
        status, out = self.run_replay(self.both(), "--set", "year=2023")
        self.assertEqual(status, 0, out)
        # The other pairs of the query string stay as the page sent them.
        self.assertEqual(SEEN[3]["path"], "/api/results?year=2023&k=a%20b")
        self.assertEqual(len(SEEN), 4)
        self.assertIn("--set year: GET -> 200", out)
        self.assertIn("requests sent: 4", out)
        self.assertIn("the answer with --set is not compared: the browser has no answer for this input.", out)
        self.assertIn("field names: the same as in the answer for input A", out)
        self.assertIn("top level of the answer with --set: items[2],total,requestId", out)
        self.assertIn("top level of the answer for input A: items[1],total,requestId", out)
        for secret in SECRETS:
            self.assertNotIn(secret, out)

    def test_set_shows_the_field_names_that_differ(self) -> None:
        status, out = self.run_replay(self.both(), "--set", "year=1999")
        self.assertEqual(status, 0, out)
        self.assertIn("field names only in the answer with --set: 2 fields: error.code, items", out)
        self.assertIn(
            "field names only in the answer for input A: 4 fields: items[].name, items[].value, requestId, total", out
        )
        self.assertNotIn("no-data", out)

    def test_set_changes_a_field_of_a_json_body_and_keeps_its_type(self) -> None:
        # The text of the body has two spaces after a comma, a number with
        # more digits than a float keeps, and a letter that is not ASCII.
        # Each character that --set does not change must stay.
        body = (
            '{"year": %s,  "ratio": 0.1234567890123456789, "paging": {"size": %s, "all": %s}, "tags": ["%s"], "%s": 1}'
        )
        key = "Zo" + chr(235)
        requests = [
            self.request("/api/search", method="POST", body=body % ("2024", "10", "false", "a", key)),
            self.request(
                "/api/search", "B", seen=results("2023"), method="POST", body=body % ("2023", "10", "false", "a", key)
            ),
        ]
        # A number goes into the body as it is written here. Python reads 1e-999 as 0.0.
        args = ["--read-post", "--set", "year=2023", "--set", "paging.size=1e-999", "--set", "paging.all=true"]
        status, out = self.run_replay(requests, *args, "--set", "tags.0=" + TOKEN)
        self.assertEqual(status, 0, out)
        self.assertEqual(len(SEEN), 4)
        self.assertEqual(SEEN[3]["body"], body % ("2023", "1e-999", "true", TOKEN, key))
        self.assertIn("--set year, paging.size, paging.all, tags.0: POST -> 200", out)
        self.assertNotIn(TOKEN, out)

    def test_set_is_not_sent_before_both_claims_are_proved(self) -> None:
        status, out = self.run_replay([self.request("/api/results?year=2024")], "--set", "year=2023")
        self.assertEqual(status, 0, out)
        self.assertEqual(len(SEEN), 2)
        self.assertIn("the request with --set was not sent: both claims must be proved first", out)
        SEEN.clear()
        stale = {"items": [{"name": "Pat Example", "value": 5}], "total": 1, "requestId": "r0"}
        requests = [self.request("/api/results?year=2024", seen=stale), self.request("/api/results?year=2023", "B")]
        status, out = self.run_replay(requests, "--set", "year=2023")
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 2)
        self.assertIn("the request with --set was not sent", out)

    def test_set_that_gets_status_429_fails_and_keeps_the_claims(self) -> None:
        # The other values give status 429 with a body that the script cannot
        # read, and with a body that ends too early.
        for value in ("busy", "busy-br", "busy-cut"):
            status, out = self.run_replay(self.both(), "--set", "year=" + value)
            self.assertEqual(status, 1, out)
            self.assertIn("works outside the browser: proved", out)
            self.assertIn("the input selects the data: proved", out)
            self.assertIn("the request with --set failed: status 429, too many requests. Stop", out)

    def test_set_that_gets_no_answer_keeps_the_claims(self) -> None:
        # No answer at all, and an answer in an encoding that the script cannot read.
        for value in ("drop", "br"):
            SEEN.clear()
            status, out = self.run_replay(self.both(), "--set", "year=" + value)
            self.assertEqual(status, 0, out)
            self.assertIn("requests sent: 4", out)
            self.assertIn("works outside the browser: proved", out)
            self.assertIn("the input selects the data: proved", out)
            self.assertIn("the request with --set failed: no answer (", out)
            # A run that stopped does not propose more requests.
            self.assertNotIn("a removal test can find", out)

    def test_set_with_data_that_has_the_word_of_a_challenge_is_not_blocked(self) -> None:
        status, out = self.run_replay(self.both(), "--set", "year=word")
        self.assertEqual(status, 0, out)
        self.assertNotIn("challenge", out)
        self.assertIn("field names: the same as in the answer for input A", out)

    def test_set_with_an_answer_that_cannot_be_analyzed_keeps_the_claims(self) -> None:
        with mock.patch.object(replay, "other_input", side_effect=RecursionError):
            status, out = self.run_replay(self.both(), "--set", "year=2023")
        self.assertEqual(status, 0, out)
        self.assertIn("the input selects the data: proved", out)
        self.assertIn("the answer with --set could not be read (RecursionError)", out)
        # A real answer with too many nested levels. Its structure is unknown,
        # and it has the word of a bot protection service, so it stops the run.
        status, out = self.run_replay(self.both(), "--set", "year=nested")
        self.assertEqual(status, 1, out)
        self.assertIn("works outside the browser: proved", out)
        self.assertIn("the input selects the data: proved", out)
        self.assertIn("the request with --set failed: a challenge page of a bot protection service", out)

    def test_set_that_gets_a_failure_status_shows_its_field_names(self) -> None:
        status, out = self.run_replay(self.both(), "--set", "year=bad")
        self.assertEqual(status, 0, out)
        self.assertIn("the request with --set failed: status 400", out)
        self.assertIn("field names only in the answer with --set: 1 field: error.code", out)
        self.assertIn("top level of the answer with --set: error", out)
        self.assertNotIn("bad-year", out)

    def test_set_refuses_what_it_must_not_change(self) -> None:
        graphql = json.dumps(
            {
                "operationName": "Results",
                "query": "query Results { a }",
                "variables": {"year": 2024, "filter": {"status": "final"}, "none": None},
                "extensions": {"persistedQuery": {"sha256Hash": "abc"}},
            }
        )
        post = {"method": "POST", "body": graphql}
        search = {"method": "POST", "body": '{"query": "asthma", "year": 2024, "all": false}'}
        cases: list[tuple[str, dict[str, Any], str, str]] = [
            ("/api/results?year=2024", {}, "year", "--set needs NAME=VALUE"),
            ("/api/results?year=2024", {}, "=" + TOKEN, "--set needs NAME=VALUE"),
            (
                "/api/results?year=2024",
                {},
                "page=" + TOKEN,
                "--set page: the request has no query parameter and no field",
            ),
            ("/api/results?k=1&k=2", {}, "k=" + TOKEN, "--set k: the request has this query parameter 2 times"),
            ("/graphql?operationName=Results", {}, "operationName=Send", "selects a GraphQL operation"),
            ("/graphql?query=%7B+a+%7D", {}, "query={ b }", "--set query: the field selects a GraphQL operation"),
            ("/graphql", post, "operationName=Send", "selects a GraphQL operation"),
            ("/graphql", post, "query=query Other { b }", "selects a GraphQL operation"),
            ("/graphql", post, "extensions.persistedQuery.sha256Hash=def", "selects a GraphQL operation"),
            ("/graphql", post, "variables.filter=" + TOKEN, "the field is not a text, a number, or a bool"),
            ("/graphql", post, "variables.none=1", "the field is not a text, a number, or a bool"),
            ("/graphql", post, "variables.year=" + TOKEN, "the value must be a number"),
            ("/graphql", post, "variables.year=true", "the value must be a number"),
            (
                "/api/search",
                {"method": "POST", "body": '{"doc_id": "123", "variables": {"year": 2024}}'},
                "doc_id=456",
                "--set doc_id: the field selects a GraphQL operation",
            ),
            ("/api/search", search, "all=1", "--set all: the value must be a bool"),
            ("/api/search", search, "year=NaN", "--set year: the value must be a number"),
            ("/api/search", search, "year=-Infinity", "--set year: the value must be a number"),
            ("/api/search", search, "year=1e999", "--set year: the value must be a number"),
            (
                "/api/search",
                {"method": "POST", "body": '{"year": 2024, "year": 2024}'},
                "year=2023",
                "--set year: the field cannot be changed in the text of the body",
            ),
            ("/api/search", search, "query=mutation { deleteAll }", "a GraphQL mutation changes data"),
            ("/api/search?year=2024", search, "year=2023", "the name is a query parameter and a field of the body"),
        ]
        for path, changes, setting, message in cases:
            status, out = self.run_replay([self.request(path, **changes)], "--read-post", "--set", setting)
            self.assertEqual((status, SEEN), (2, []), out)
            self.assertIn(message, out)
            self.assertNotIn(TOKEN, out)
            self.assertFalse(self.file.exists())

    NEEDS = "/api/needs?year={}&key=k1&fmt=json&dryRun=0"
    AGENT = ["user-agent", "made-up browser"]

    def needs(self, path: str = NEEDS) -> list[dict[str, Any]]:
        """The two requests for the removal test, with a user agent header."""
        return self.both(path, headers=[["x-auth", TOKEN], ["accept", "application/json"], self.AGENT])

    def test_remove_finds_the_needed_names(self) -> None:
        status, out = self.run_replay(self.needs(), "--remove", "7")
        self.assertEqual(status, 0, out)
        for secret in [*SECRETS, "k1"]:
            self.assertNotIn(secret, out)
        # The test removes key, fmt, x-auth, accept, and user-agent: 5 requests, and 2 last requests.
        self.assertEqual(len(SEEN), 10)
        self.assertIn("requests sent: 10", out)
        self.assertEqual(SEEN[3]["path"], "/api/needs?year=2024&fmt=json&dryRun=0")
        self.assertEqual(SEEN[4]["path"], "/api/needs?year=2024&key=k1&dryRun=0")
        self.assertIn("without the query parameter key: GET -> 400", out)
        self.assertIn("without the header accept: GET -> 200", out)
        expected = [
            "removal test: request A without one query parameter or one header at a time",
            "query parameters, needed: key (status 400)",
            "query parameters, not needed: fmt",
            "query parameters, kept and not tested: year (its value differs between input A and input B), "
            "dryRun (its name can prevent a change)",
            "headers, needed: x-auth (HTML where the browser got data)",
            "headers, not needed: accept, user-agent",
            "note: when the header user-agent is removed, Python sends its own user agent",
            "confirmed: request A and request B without the names that are not needed gave the answers of the browser",
        ]
        lines = out.splitlines()
        start = lines.index(expected[0])
        self.assertEqual(lines[start : start + len(expected)], expected)
        # The two last requests have only the names that are needed or kept.
        for seen, year in ((SEEN[8], "2024"), (SEEN[9], "2023")):
            self.assertEqual(seen["path"], f"/api/needs?year={year}&key=k1&dryRun=0")
            self.assertIsNone(seen["accept"])
            self.assertTrue(seen["agent"].startswith("Python-urllib"), seen["agent"])
        # A header that the test removed for one request is in the next one again.
        self.assertEqual((SEEN[5]["accept"], SEEN[6]["accept"]), ("application/json", None))
        self.assertEqual(SEEN[6]["agent"], "made-up browser")

    def test_a_run_without_remove_gives_the_number_of_requests(self) -> None:
        status, out = self.run_replay(self.needs())
        self.assertEqual(status, 0, out)
        self.assertEqual(len(SEEN), 3)
        self.assertIn("it sends up to 7 more requests", out)
        self.assertIn("export again and add --remove 7", out)
        # Not after a claim that is not proved, and not for a POST.
        SEEN.clear()
        status, out = self.run_replay([self.request("/api/needs?year=2024&key=k1")])
        self.assertNotIn("removal test", out)
        post = {"method": "POST", "body": '{"a": 1}'}
        status, out = self.run_replay(self.both("/api/results?year={}&k=1", **post), "--read-post")
        self.assertEqual(status, 0, out)
        self.assertNotIn("removal test", out)

    def test_remove_refuses_before_any_request(self) -> None:
        post = {"method": "POST", "body": '{"a": 1}'}
        cases = [
            (self.needs(), "6", "--remove 6 is too small: the removal test sends up to 7 requests."),
            (self.needs()[:1], "7", "--remove needs the request for input B in the file"),
            (self.both("/api/needs?year={}&key=k1", **post), "7", "--remove is for a GET only"),
            (self.both("/api/results?year={}", headers=[]), "7", "no query parameter and no header that the test can"),
        ]
        for requests, approved, message in cases:
            status, out = self.run_replay(requests, "--read-post", "--remove", approved)
            self.assertEqual((status, SEEN), (2, []), out)
            self.assertIn(message, out)
            self.assertFalse(self.file.exists())

    def test_remove_does_not_run_before_both_claims_are_proved(self) -> None:
        requests = [
            self.request("/api/ignores-input?year=2024&key=k1"),
            self.request("/api/ignores-input?year=2023&key=k1", "B", seen=results("2023")),
        ]
        status, out = self.run_replay(requests, "--remove", "9")
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 3)
        self.assertIn("the removal test did not run: both claims must be proved first", out)

    def test_remove_finds_a_name_that_only_input_b_needs(self) -> None:
        # With limit=1 the browser got one item for each year. The year 2024
        # has one item, so the answer for input A is the same without the
        # limit. The year 2023 has two.
        requests = self.both("/api/needs?year={}&key=k1&limit=1")
        requests[1]["observed"]["body"] = json.dumps({"items": YEARS["2023"][:1], "total": 1, "requestId": "r0"})
        status, out = self.run_replay(requests, "--remove", "6")
        self.assertEqual(status, 0, out)
        self.assertIn("query parameters, not needed: limit", out)
        self.assertIn("input A with only the other names: GET -> 200", out)
        self.assertIn(
            "not confirmed: request B without the names that are not needed: "
            "the answer differs from the answer of the browser in",
            out,
        )
        self.assertIn("Do not use the lists.", out)
        self.assertNotIn("confirmed: request A and request B", out)
        self.assertEqual(SEEN[-1]["path"], "/api/needs?year=2023&key=k1")

    def test_remove_stops_when_the_site_blocks_a_request(self) -> None:
        challenge = "the removal test stopped: a challenge page of a bot protection service."
        cases = [
            ("calm", "calm", "the removal test stopped: status 429.", 1),
            ("human", "human", challenge, 1),
            # A challenge with status 200: as JSON, and as a page with the widget of another service.
            ("soft", "human", challenge, 1),
            ("widget", "human", challenge, 1),
        ]
        for route, name, message, expected in cases:
            SEEN.clear()
            requests = self.both(f"/api/needs-{route}?year={{}}&key=k1&{name}=1&fmt=json")
            status, out = self.run_replay(requests, "--remove", "7")
            self.assertEqual(status, expected, out)
            # After key and the blocked name, no request follows: not for fmt, and no last request.
            self.assertEqual(len(SEEN), 5, out)
            self.assertIn("query parameters, needed: key (status 400)", out)
            self.assertNotIn(f"needed: {name}", out)
            self.assertIn(message + " The lists are not complete and not confirmed. Send nothing more", out)
            self.assertIn("the input selects the data: proved", out)

    def test_remove_stops_when_a_request_gets_no_answer(self) -> None:
        requests = self.both("/api/needs-alive?year={}&key=k1&alive=1&fmt=json")
        status, out = self.run_replay(requests, "--remove", "7")
        self.assertEqual(status, 0, out)
        # After key and the name that gets no answer, no request follows.
        self.assertEqual(len(SEEN), 5, out)
        self.assertIn("requests sent: 5", out)
        self.assertIn("the removal test stopped: no answer (", out)
        self.assertNotIn("Send nothing more", out)

    def test_remove_when_each_name_is_needed(self) -> None:
        requests = self.both("/api/needs?year={}&key=k1", headers=[["x-auth", TOKEN]])
        status, out = self.run_replay(requests, "--remove", "4")
        self.assertEqual(status, 0, out)
        self.assertEqual(len(SEEN), 5)  # no last request
        self.assertIn("each name that the test removed is needed, so there is no shorter request to check", out)

    def test_set_and_remove_in_one_run(self) -> None:
        status, out = self.run_replay(self.needs(), "--set", "fmt=xml", "--remove", "7")
        self.assertEqual(status, 0, out)
        self.assertEqual(len(SEEN), 11)
        self.assertEqual(SEEN[3]["path"], "/api/needs?year=2024&key=k1&fmt=xml&dryRun=0")
        self.assertIn("field names: the same as in the answer for input A", out)
        self.assertIn("confirmed: request A and request B", out)
        # A request with --set that the site blocks, or that gets no answer,
        # stops the run before the removal test.
        for value, status_expected, reason in (("busy", 1, "status 429"), ("drop", 0, "no answer (")):
            SEEN.clear()
            requests = self.both("/api/results?year={}&k=1")
            status, out = self.run_replay(requests, "--set", "year=" + value, "--remove", "5")
            self.assertEqual(status, status_expected, out)
            self.assertEqual(len(SEEN), 4)
            self.assertIn(
                "the removal test did not run, because the request with --set stopped the run: " + reason, out
            )

    def test_the_removal_plan_keeps_a_name_that_selects_a_graphql_operation(self) -> None:
        document = "query+Read%7Ba%7Dmutation+Send%7Bb%7D"
        url = self.base + "/graphql?operationName=Read&query=" + document + "&year={}"
        first, second = ({"method": "GET", "url": url.format(year), "headers": []} for year in ("2024", "2023"))
        query, headers = replay.removal_plan(first, second)
        self.assertEqual(
            query,
            {
                # Without the operation name, the mutation in the document counts.
                "operationName": "the request without it is not sent",
                "query": "",
                "year": "its value differs between input A and input B",
            },
        )
        self.assertEqual(headers, {})
        # Only the document of request B has a mutation. The last step of the
        # test sends request B without each name that is not needed, so the
        # operation name stays also then.
        first["url"] = self.base + "/graphql?operationName=Read&query=query+Read%7Ba%7D&year=2024"
        self.assertEqual(replay.removal_plan(first, second)[0]["operationName"], "the request without it is not sent")

    def test_the_last_requests_of_the_removal_test_pass_the_same_checks(self) -> None:
        first, second = self.needs()
        calls: list[str] = []

        def tried(request: dict[str, Any], title: str, seen: str) -> tuple[str, str, str]:
            calls.append(title)
            return "", "", ""  # each name can go

        # The requests with one name removed are sent, and the request with
        # each name removed is not.
        refused = [None] * 10 + ["not sent"]
        with mock.patch.object(replay, "refusal", side_effect=refused):
            lines, blocked = replay.removal(first, second, ("{}", "{}"), tried)
        self.assertEqual(len(calls), 5)  # no last request
        self.assertFalse(blocked)
        self.assertIn("not confirmed: without the names that are not needed, the request is one that", lines[-1])

    def test_set_may_change_a_search_text_with_the_name_query(self) -> None:
        requests = self.both("/api/results?year={}&query=asthma")
        status, out = self.run_replay(requests, "--set", "query=a b&c")
        self.assertEqual(status, 0, out)
        self.assertEqual(SEEN[3]["path"], "/api/results?year=2024&query=a%20b%26c")

    def test_a_missing_root_in_the_answers_for_b_is_not_proved(self) -> None:
        requests = [
            self.request("/api/partial?year=2024", seen={"data": {"items": YEARS["2024"]}}),
            self.request("/api/partial?year=2023", "B", seen={"error": "e0"}),
        ]
        status, out = self.run_replay(requests, "--root", "data")
        self.assertEqual(status, 1, out)
        self.assertIn("works outside the browser: proved", out)
        self.assertIn("the input selects the data: not proved: the --root path is not in one of the two answers", out)

    def test_a_value_that_changes_does_not_hide_a_wrong_value_in_another_item(self) -> None:
        seen = {"items": [{"value": 10}, {"value": 20}], "a": 1, "b": 2, "c": 3}
        status, out = self.run_replay([self.request("/api/drift", seen=seen)])
        self.assertEqual(status, 1, out)
        self.assertIn("not compared, because they change between two equal requests: 1 field: items[].value", out)
        self.assertIn("not proved: the answer differs from the answer of the browser in 1 field: items[].value", out)

    def test_a_form_with_the_word_mutation_is_sent(self) -> None:
        post = self.request("/api/search", method="POST", body="q=BRCA+mutation&year=2024")
        status, out = self.run_replay([post], "--read-post")
        self.assertEqual(status, 0, out)
        self.assertEqual(SEEN[0]["body"], "q=BRCA+mutation&year=2024")

    def test_an_item_that_only_one_of_two_equal_requests_has_is_not_hidden(self) -> None:
        status, out = self.run_replay([self.request("/api/grows", seen={"items": [1, 2]})])
        self.assertEqual(status, 1, out)
        self.assertIn(
            "not proved: two equal requests gave answers with different fields: 1 field: items[]",
            out,
        )

    def test_a_text_answer_has_no_root(self) -> None:
        requests = [
            self.request("/api/b-is-text?year=2024", seen={"data": {"items": YEARS["2024"]}}),
            self.request("/api/b-is-text?year=2023", "B", seen="temporarily unavailable"),
        ]
        status, out = self.run_replay(requests, "--root", "data")
        self.assertEqual(status, 1, out)
        self.assertIn("works outside the browser: proved", out)
        self.assertIn("the input selects the data: not proved: an answer is not JSON, so it has no --root path", out)

    def test_the_same_answer_for_each_input_proves_nothing(self) -> None:
        requests = [
            self.request("/api/constant?year=2024", seen={"items": YEARS["2024"], "total": 1}),
            self.request("/api/constant?year=2023", "B", seen={"items": YEARS["2023"], "total": 2}),
        ]
        status, out = self.run_replay(requests)
        self.assertEqual(status, 1, out)
        self.assertEqual(len(SEEN), 2)  # the request for B is not sent
        self.assertIn("works outside the browser: not proved: the answer differs", out)
        self.assertIn("the input selects the data: not tested: the first claim is not proved", out)

    def test_the_charset_of_the_answer_is_used(self) -> None:
        status, out = self.run_replay([self.request("/api/latin", seen={"name": "Andr" + chr(233)})])
        self.assertEqual(status, 0, out)
        self.assertIn("works outside the browser: proved", out)

    def test_a_compressed_answer_is_read(self) -> None:
        # The server compresses the answer, although the request asks for none.
        for coding in ("gzip", "deflate", "raw-deflate", "both"):
            SEEN.clear()
            status, out = self.run_replay(self.both(f"/coded/{coding}?year={{}}"))
            self.assertEqual(status, 0, out)
            self.assertEqual({seen["encoding"] for seen in SEEN}, {"identity"})
            self.assertIn("works outside the browser: proved", out)
            self.assertIn("the input selects the data: proved", out)
        SEEN.clear()
        status, out = self.run_replay(self.both("/coded/br?year={}"))
        self.assertEqual((status, len(SEEN)), (2, 1), out)
        self.assertIn("replay: the answer has a content encoding that this script cannot read", out)

    def test_a_byte_order_mark_in_the_answer_is_dropped(self) -> None:
        observed = {"status": 200, "type": "text/csv", "state": "present", "body": "name,value"}
        status, out = self.run_replay([self.request("/api/marked", observed=observed)])
        self.assertEqual(status, 0, out)

    def test_documents_with_different_structures_are_not_equal(self) -> None:
        self.assertIsNotNone(replay.compare('{"a.b": 1}', '{"a": {"b": 1}}', set(), ""))
        self.assertIsNotNone(replay.compare('{"a": [1]}', '{"a": {"0": 1}}', set(), ""))
        self.assertIsNone(replay.compare('{"a": 1, "b": [2]}', '{"b": [2], "a": 1}', set(), ""))

    def test_a_parameter_of_the_content_type_is_not_printed(self) -> None:
        status, out = self.run_replay([self.request("/api/typed?year=2024")])
        self.assertEqual(status, 0, out)
        self.assertIn("input A: GET -> 200, ", out)
        self.assertIn(" characters, application/json\n", out)
        self.assertNotIn(TOKEN, out)
        observed = {"status": 200, "type": "application/json", "state": TOKEN, "body": None}
        status, out = self.run_replay([self.request("/api/results?year=2024", observed=observed)])
        self.assertIn("for input A (missing)", out)
        self.assertNotIn(TOKEN, out)

    def test_an_answer_that_is_not_json(self) -> None:
        observed = {"status": 200, "type": "text/plain", "state": "present", "body": "plain answer"}
        status, out = self.run_replay([self.request("/api/text", observed=observed)])
        self.assertEqual(status, 0, out)
        self.assertIn("structure of the answer for input A: not JSON", out)
        observed["body"] = "other answer"
        status, out = self.run_replay([self.request("/api/text", observed=observed)])
        self.assertEqual(status, 1, out)
        self.assertIn("its text differs from the text that the browser got", out)

    def test_two_cookie_headers_become_one(self) -> None:
        headers = [["x-auth", TOKEN], ["cookie", "a=1"], ["cookie", "b=2"], ["accept-encoding", "gzip"]]
        status, out = self.run_replay([self.request("/api/results?year=2024", headers=headers)])
        self.assertEqual(status, 0, out)
        self.assertEqual(SEEN[0]["cookie"], "a=1; b=2")
        self.assertEqual(SEEN[0]["encoding"], "identity")

    def test_errors_print_no_value_and_delete_the_file(self) -> None:
        bad_header = self.request("/api/results?year=2024", headers=[["x-auth", TOKEN + "\nx"]])
        status, out = self.run_replay([bad_header])
        self.assertEqual(status, 2, out)
        self.assertIn("failed with", out)
        self.assertNotIn(TOKEN, out)
        self.assertFalse(self.file.exists())
        self.file.write_text("{not json " + TOKEN, encoding="utf-8")
        out_file = io.StringIO()
        with contextlib.redirect_stderr(out_file):
            self.assertEqual(replay.main([str(self.file)]), 2)
        self.assertNotIn(TOKEN, out_file.getvalue())
        self.assertFalse(self.file.exists())

    def test_a_file_outside_a_run_directory_is_refused_and_kept(self) -> None:
        outside = self.root / "request.json"
        status, out = self.run_replay([self.request("/api/results?year=2024")], file=outside)
        self.assertEqual((status, SEEN), (2, []), out)
        self.assertIn("not in a .discover-api/ directory", out)
        self.assertTrue(outside.exists())


if __name__ == "__main__":
    unittest.main()
