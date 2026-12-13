"""Tests for skills/utilities/discover-api/assets/capture-hook.js.

hook_harness.js runs the hook in Node with a made-up page. The tests check
that the hook gives the same row format as har.py, that pick.py ranks its
rows, and that replay.py can send its request file to a local test server.
The tests are skipped when ``node`` is not on the PATH.

Run from the repository root:

    make test

or, without Make:

    uv run tests/discover-api/test_hook.py
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "skills" / "utilities" / "discover-api" / "scripts"))
sys.path.insert(0, str(HERE))

import har
import pick
import replay
import sample_har
import workdir
from test_replay import TOKEN, Handler

NODE = shutil.which("node") or ""  # empty when Node.js is not installed
SECRETS = [TOKEN, "made-up-query-secret", "Pat Example", "final-status"]


@unittest.skipUnless(NODE, "node is not on the PATH")
class HookTest(unittest.TestCase):
    server: HTTPServer
    base: str
    result: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        done = subprocess.run(
            [NODE, str(HERE / "hook_harness.js"), cls.base],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        if done.returncode != 0:
            raise AssertionError(done.stderr)
        cls.result = json.loads(done.stdout)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_the_hook_continues_over_a_page_load(self) -> None:
        self.assertTrue(self.result["installed"])
        # In a frame the hook does nothing, so the saved capture stays for the top page.
        self.assertFalse(self.result["inFrame"])
        # The hook of the new page takes over the request of the page before
        # with its label. A second run of the file in one document, which
        # happens when the loader ran two times, does not start a new capture.
        self.assertEqual(self.result["storedRecords"], 1)
        self.assertEqual(self.result["rows"]["rows"][0]["label"], "A")

    def test_nothing_is_recorded_without_a_label(self) -> None:
        # The requests of the login form came before the first label.
        self.assertFalse(self.result["storedLogin"])
        self.assertNotIn(self.base + "/login", [row["url"] for row in self.result["rows"]["rows"]])
        # clear() starts a new capture with no label.
        self.assertEqual(self.result["afterNewCapture"]["rows"], [])
        self.assertNotEqual(self.result["afterNewCapture"]["capture"], self.result["rows"]["capture"])

    def test_a_request_after_the_capture_stopped_changes_no_record(self) -> None:
        # The page used the object of request 6 again after rows().
        self.assertEqual(json.loads(self.result["typedAfter"])["total"], 1)

    def test_the_loader_registers_the_copy_of_the_hook(self) -> None:
        # Run the loader as Playwright MCP does: as one function expression
        # that gets the page. The made-up page gives back what it was asked.
        script = (
            "const code = require('fs').readFileSync(process.argv[1], 'utf8');"
            "const page = {"
            " addInitScript: async (script) => { page.script = script; },"
            " evaluate: async () => false };"
            "require('vm').runInThisContext('(' + code + ')')(page).then((result) =>"
            " console.log(JSON.stringify({ result: result, script: page.script, lines: code.trim().split('\\n').length })));"
        )
        with tempfile.TemporaryDirectory() as tmp:
            assets = workdir.start(Path(tmp).resolve()) / "assets"
            done = subprocess.run(
                [NODE, "-e", script, str(assets / "install-hook.js")],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            result = json.loads(done.stdout)
            hook = Path(result["script"]["path"])
            self.assertTrue(hook.is_absolute())
            self.assertEqual(hook, assets / "capture-hook.js")
            self.assertEqual(
                hook.read_bytes(),
                (REPO / "skills" / "utilities" / "discover-api" / "assets" / "capture-hook.js").read_bytes(),
            )
        self.assertEqual(result["result"]["inThisPage"], False)
        # The reply of the browser tool repeats the loader, so it must stay short.
        self.assertLessEqual(result["lines"], 6)

    def test_rows_have_the_format_of_har_rows(self) -> None:
        rows = self.result["rows"]
        self.assertEqual(rows["source"], "hook")
        har_keys = set(har.rows(sample_har.document())["rows"][0])
        for row in rows["rows"]:
            self.assertEqual(set(row), har_keys)
        text = json.dumps(rows)
        for secret in SECRETS:
            self.assertNotIn(secret, text)

    def test_rows(self) -> None:
        rows = self.result["rows"]["rows"]
        self.assertEqual(len(rows), 7)  # the request after rows() has no row
        first, second, mutation, search, upload, _, typed = rows
        self.assertEqual((first["label"], second["label"]), ("A", "B"))
        self.assertEqual(first["url"], self.base + "/api/results")
        self.assertEqual((first["query"], first["headers"]), (["year", "key"], ["accept", "x-auth"]))
        self.assertEqual((first["status"], first["type"], first["cookies"]), (200, "application/json", "unknown"))
        self.assertEqual((first["response"], first["shape"]), ("present", "items[1],total,requestId"))
        self.assertEqual(second["shape"], "items[2],total,requestId")
        self.assertEqual((mutation["method"], mutation["operation"], mutation["mutation"]), ("POST", "Send", True))
        self.assertEqual(mutation["body"], ["query"])
        self.assertEqual((search["body"], search["bodyState"]), (["status"], "exact"))
        self.assertEqual(search["headers"], ["content-type"])
        self.assertEqual((upload["body"], upload["bodyState"]), ([], "changed"))
        self.assertEqual((typed["operation"], typed["mutation"], typed["response"]), ("Results", False, "present"))

    def test_rows_have_a_mark_in_place_of_each_value(self) -> None:
        # The requests for input A and input B have another year and the same key.
        first, second = self.result["rows"]["rows"][:2]
        self.assertEqual((first["queryMarks"], second["queryMarks"]), ([1, 1], [2, 1]))
        # The text "1" and the bool true are not the number 1, and a list with
        # the same first item and another second item is another list.
        rows = self.result["valueRows"]
        self.assertEqual(rows[0]["body"], ["n", "flag", "tags[]", "items[].id"])
        self.assertEqual([row["bodyMarks"] for row in rows[:3]], [[1, 1, 1, 1], [2, 2, 2, 2], [1, 1, 1, 1]])
        # A name that a request has two times has one value: both of its values.
        self.assertEqual((rows[0]["query"], [row["queryMarks"] for row in rows]), (["k", "k", "n"], [[1, 1, 1]] * 6))
        # A form value is text: "1" is the text of the second request, and "true" is a third value of flag.
        self.assertEqual((rows[3]["body"], rows[3]["bodyMarks"]), (["n", "flag"], [2, 3]))
        # The same object with its keys in another order is the same value.
        self.assertEqual((rows[4]["body"], rows[5]["body"]), (["items[].a", "items[].b"], ["items[].b", "items[].a"]))
        self.assertEqual((rows[4]["bodyMarks"], rows[5]["bodyMarks"]), ([1, 1], [1, 1]))
        # Each row has one whole number for each name, and nothing else.
        for row in [*self.result["rows"]["rows"], *self.result["edge"]["rows"], *rows]:
            for names, marks in ((row["query"], row["queryMarks"]), (row["body"], row["bodyMarks"])):
                self.assertEqual(len(marks), len(names))
                self.assertTrue(all(type(mark) is int and mark > 0 for mark in marks), marks)

    def test_requests_that_need_care(self) -> None:
        rows = self.result["edge"]["rows"]
        self.assertNotIn(TOKEN, json.dumps(rows))
        (
            relative,
            with_body,
            reused,
            chained_a,
            chained_b,
            early_a,
            early_b,
            marked,
            binary,
            text,
            typed,
            big,
            latin,
            signs,
        ) = rows
        # A relative address follows the base address of the document, and
        # headers in a Map are captured.
        self.assertEqual((relative["url"], relative["headers"]), (self.base + "/v2/items", ["x-auth"]))
        # The browser sends no body with a GET.
        self.assertEqual((with_body["bodyState"], with_body["shape"]), ("none", "items[1],total,requestId"))
        # The request that never ended has no row, and it did not change the
        # answer of the request before it.
        self.assertEqual((reused["url"], reused["shape"]), (self.base + "/api/results", "items[2],total,requestId"))
        # A request that the page starts in the load handler of another one.
        self.assertEqual((chained_a["shape"], chained_a["status"]), ("items[1],total,requestId", 200))
        self.assertEqual((chained_b["shape"], chained_b["status"]), ("items[2],total,requestId", 200))
        # The same from a readystatechange handler that the page set first.
        self.assertEqual((early_a["shape"], early_a["status"]), ("items[1],total,requestId", 200))
        self.assertEqual((early_b["shape"], early_b["status"]), ("items[2],total,requestId", 200))
        # An answer over the limit of the hook is not kept.
        self.assertEqual((big["response"], big["size"], big["shape"]), ("cut", 0, ""))
        # A fetch answer is decoded with its charset, as replay.py does.
        self.assertEqual((latin["response"], latin["shape"]), ("present", "name"))
        self.assertEqual(json.loads(self.result["latin"]), {"name": "Andr" + chr(233)})
        self.assertEqual((signs["bodyState"], signs["mutation"]), ("exact", False))
        # The byte order mark at the start of a text body stays.
        self.assertEqual(marked["bodyState"], "exact")
        self.assertEqual(self.result["marked"], chr(0xFEFF) + "year=2024")
        self.assertEqual((binary["bodyState"], binary["body"]), ("changed", []))
        self.assertEqual((text["bodyState"], text["body"]), ("exact", ["year"]))
        self.assertEqual(typed["type"], "application/json")

    def test_a_request_of_a_cleared_capture_is_not_in_the_next_one(self) -> None:
        self.assertEqual(self.result["afterClear"]["rows"], [])
        # The page opened this request before clear() and sent it after.
        self.assertIsNone(self.result["staleRecord"])

    def test_pick_ranks_the_rows(self) -> None:
        lines = pick.render(self.result["rows"])
        self.assertEqual(lines[0], f"source: hook, capture {self.result['rows']['capture']}, 7 requests")
        self.assertIn("www.google-analytics.com 1", lines[1])
        self.assertEqual(lines[2], f"1. GET {self.base}/api/results")
        self.assertTrue(lines[4].startswith("   values that differ: query year (2)."), lines[4])
        self.assertTrue(lines[5].startswith("   #0 input A: status 200"), lines[5])
        self.assertTrue(lines[5].endswith(" | query year~1"), lines[5])
        self.assertTrue(lines[6].startswith("   #1 input B: status 200"), lines[6])
        self.assertTrue(lines[6].endswith(" | query year~2"), lines[6])

    def test_export_refuses(self) -> None:
        self.assertEqual(
            self.result["errors"],
            [
                "the capture changed since pick.py listed it; save the rows and run pick.py again",
                "request 4: the body was cut or converted, so the same request cannot be sent again",
                "no request 99 in the capture",
            ],
        )

    def test_replay_sends_the_exported_requests(self) -> None:
        exported = self.result["exported"]
        self.assertEqual(exported["source"], "hook")
        first = exported["requests"][0]
        self.assertEqual(first["url"], self.base + "/api/results?year=2024&key=made-up-query-secret")
        self.assertEqual([name for name, _ in first["headers"]], ["accept", "x-auth", "user-agent", "origin"])
        self.assertEqual(first["headers"][-1], ["origin", self.base])
        with tempfile.TemporaryDirectory() as tmp:
            file = workdir.start(Path(tmp).resolve()) / "request.json"
            # A browser tool can put other text around the saved result.
            file.write_text("### Result\n" + json.dumps(exported) + "\n", encoding="utf-8")
            out = io.StringIO()
            replay.PAUSE = 0
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = replay.main([str(file)])
        self.assertEqual(status, 0, out.getvalue())
        self.assertIn("works outside the browser: proved", out.getvalue())
        self.assertIn("the input selects the data: proved", out.getvalue())
        self.assertIn("change between two equal requests: 1 field: requestId", out.getvalue())


if __name__ == "__main__":
    unittest.main()
