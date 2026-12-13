"""Tests for skills/utilities/discover-api/scripts/har.py on a made-up HAR document.

Run from the repository root:

    make test

or, without Make:

    uv run tests/discover-api/test_har.py
"""

from __future__ import annotations

import contextlib
import doctest
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "utilities" / "discover-api" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import har
import sample_har
import workdir

ROW_KEYS = {
    "id",
    "label",
    "method",
    "url",
    "query",
    "queryMarks",
    "headers",
    "body",
    "bodyMarks",
    "bodyState",
    "operation",
    "mutation",
    "status",
    "type",
    "size",
    "response",
    "shape",
    "cookies",
}


class HarTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run_dir = workdir.start(self.root)
        self.har = self.root / "portal.har"
        # Chrome writes a byte order mark in some versions; the script must read both.
        self.har.write_text(json.dumps(sample_har.document()), encoding="utf-8-sig")

    def export(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = har.main([str(self.har), *args])
        return status, out.getvalue()

    def test_doctests(self) -> None:
        self.assertEqual(doctest.testmod(har).failed, 0)

    def test_rows_have_names_only(self) -> None:
        rows = har.rows(har.load(self.har))
        self.assertEqual((rows["source"], rows["capture"]), ("har", ""))
        text = json.dumps(rows)
        for secret in sample_har.SECRETS:
            if secret != "1234567":  # a path keeps its parts in the rows file; pick.py masks them
                self.assertNotIn(secret, text)
        for row in rows["rows"]:
            self.assertEqual(set(row), ROW_KEYS)
        row = rows["rows"][2]
        self.assertEqual(row["url"], "https://portal.example/api/patients/1234567/results")
        self.assertEqual(row["query"], ["year", "key"])
        self.assertEqual(row["headers"], ["accept", "authorization", "cookie", "accept-encoding", "if-none-match"])
        self.assertEqual((row["bodyState"], row["response"], row["shape"]), ("none", "present", "items[1],total"))
        self.assertEqual((row["cookies"], row["status"], row["type"]), ("sent", 200, "application/json"))

    def test_rows_have_a_mark_in_place_of_each_value(self) -> None:
        rows = har.rows(har.load(self.har))["rows"]
        for row in rows:
            # One whole number for each name, and nothing else.
            for names, marks in ((row["query"], row["queryMarks"]), (row["body"], row["bodyMarks"])):
                self.assertEqual(len(marks), len(names))
                self.assertTrue(all(type(mark) is int and mark > 0 for mark in marks), marks)
        # The two requests for the results have another year and the same key.
        self.assertEqual((rows[2]["query"], rows[2]["queryMarks"]), (["year", "key"], [1, 1]))
        self.assertEqual((rows[3]["query"], rows[3]["queryMarks"]), (["year", "key"], [2, 1]))
        self.assertEqual((rows[8]["body"], rows[8]["bodyMarks"]), (["filter.status"], [1]))
        # A body that the HAR does not hold as text has no names, and so no marks.
        self.assertEqual((rows[6]["body"], rows[6]["bodyMarks"]), ([], []))

    def test_marks_tell_values_apart_by_type_by_list_and_by_scope(self) -> None:
        def post(url: str, body: object) -> dict[str, object]:
            return sample_har.entry("POST", url, {}, post={"mimeType": "application/json", "text": json.dumps(body)})

        search = "https://portal.example/api/search?k=1&k=2&n=1"
        entries = [
            post(search, {"n": 1, "flag": True, "tags": ["a", "b"], "items": [{"id": 1}, {"id": 2}]}),
            # The text "1" and the bool true are not the number 1, and a list
            # with the same first item and another second item is another list.
            post(search, {"n": "1", "flag": 1, "tags": ["a", "c"], "items": [{"id": 1}, {"id": 3}]}),
            post(search, {"n": 1, "flag": True, "tags": ["a", "b"], "items": [{"id": 1}, {"id": 2}]}),
            # Another address and another method each count their values from 1.
            post("https://portal.example/api/other?n=7", {"n": "1"}),
            sample_har.entry("GET", search.replace("k=2", "k=3"), {}),
            # A form value is text. "1" is the text of the second request, and
            # "true" is a third value of flag.
            sample_har.entry(
                "POST", search, {}, post={"mimeType": "application/x-www-form-urlencoded", "text": "n=1&flag=true"}
            ),
            # The same object with its keys in another order is the same value.
            post(search, {"items": [{"a": 1, "b": 2}]}),
            post(search, {"items": [{"b": 2, "a": 1}]}),
        ]
        rows = har.rows({"log": {"entries": entries}})["rows"]
        self.assertEqual(rows[0]["query"], ["k", "k", "n"])
        self.assertEqual(rows[0]["body"], ["n", "flag", "tags[]", "items[].id"])
        self.assertEqual([row["bodyMarks"] for row in rows[:5]], [[1, 1, 1, 1], [2, 2, 2, 2], [1, 1, 1, 1], [1], []])
        # A name that a request has two times has one value: both of its values, in their order.
        self.assertEqual([row["queryMarks"] for row in rows[:5]], [[1, 1, 1], [1, 1, 1], [1, 1, 1], [1], [1, 1, 1]])
        # The name "n" is a query parameter and a body field: two scopes.
        self.assertEqual((rows[1]["queryMarks"][2], rows[1]["bodyMarks"][0]), (1, 2))
        self.assertEqual((rows[5]["body"], rows[5]["bodyMarks"]), (["n", "flag"], [2, 3]))
        self.assertEqual((rows[6]["body"], rows[7]["body"]), (["items[].a", "items[].b"], ["items[].b", "items[].a"]))
        self.assertEqual((rows[6]["bodyMarks"], rows[7]["bodyMarks"]), ([1, 1], [1, 1]))

    def test_a_name_that_a_request_has_many_times_gets_its_marks_fast(self) -> None:
        # 10,000 fields with one name. Each of them has the one mark of the name.
        text = "&".join(f"k={number}" for number in range(10000))
        entry = sample_har.entry(
            "POST", "https://portal.example/api/x?" + text, {}, post={"mimeType": "text/plain", "text": text}
        )
        row = har.rows({"log": {"entries": [entry, entry]}})["rows"][1]
        self.assertEqual((len(row["queryMarks"]), set(row["queryMarks"])), (10000, {1}))
        self.assertEqual(set(row["bodyMarks"]), {1})

    def test_marks_stay_with_their_names_at_the_limit_of_names(self) -> None:
        body = {f"f{number}": number for number in range(har.MAX_NAMES + 5)}
        entry = sample_har.entry(
            "POST", "https://portal.example/api/x", {}, post={"mimeType": "application/json", "text": json.dumps(body)}
        )
        row = har.rows({"log": {"entries": [entry]}})["rows"][0]
        self.assertEqual((len(row["body"]), len(row["bodyMarks"])), (har.MAX_NAMES, har.MAX_NAMES))

    def test_rows_report_what_the_har_does_not_hold(self) -> None:
        rows = har.rows(har.load(self.har))["rows"]
        self.assertEqual((rows[0]["cookies"], rows[1]["response"]), ("unknown", "empty"))
        self.assertEqual((rows[4]["operation"], rows[4]["mutation"]), ("Send", True))
        self.assertEqual((rows[6]["bodyState"], rows[6]["body"]), ("changed", []))
        self.assertEqual(rows[7]["response"], "unreadable")
        self.assertEqual((rows[8]["bodyState"], rows[8]["body"]), ("exact", ["filter.status"]))
        self.assertEqual(rows[9]["bodyState"], "changed")

    def test_graphql_requests(self) -> None:
        get = "https://portal.example/graphql?operationName=Results&query=query+Results+%7B+a+%7D"
        mixed = json.dumps({"query": "query Read { items }\n# then\nmutation Send { send }"})
        document = {
            "log": {
                "entries": [
                    sample_har.entry("GET", get, {"data": {}}),
                    sample_har.entry("POST", "https://portal.example/graphql", {}, post={"text": mixed}),
                ]
            }
        }
        rows = har.rows(document)["rows"]
        self.assertEqual((rows[0]["operation"], rows[0]["mutation"]), ("Results", False))
        self.assertEqual((rows[1]["operation"], rows[1]["mutation"]), ("", True))
        # An escaped triple quote does not end a block string.
        text = 'query Read { value(arg: """escaped ' + chr(92) + '""" {""") } mutation Delete { deleteAll }'
        self.assertEqual(har.graphql({"operationName": "Delete", "query": text}), ("Delete", True))

    def test_a_wrong_type_in_the_har_prints_no_value(self) -> None:
        document = sample_har.document()
        document["log"]["entries"][2]["response"]["content"] = {"size": sample_har.TOKEN}
        self.har.write_text(json.dumps(document), encoding="utf-8")
        self.assertEqual(har.rows(har.load(self.har))["rows"][2]["size"], 0)
        document["log"]["entries"][2]["request"]["headers"] = sample_har.TOKEN
        self.har.write_text(json.dumps(document), encoding="utf-8")
        status, out = self.export("--a", "2", "--out", str(self.run_dir / "request.json"))
        self.assertEqual(status, 2)
        self.assertIn("har: failed with", out)
        self.assertNotIn(sample_har.TOKEN, out)

    def test_export_writes_the_request_file(self) -> None:
        status, out = self.export("--a", "2", "--b", "3", "--out", str(self.run_dir / "request.json"))
        self.assertEqual(status, 0, out)
        for secret in sample_har.SECRETS:
            self.assertNotIn(secret, out)
        self.assertIn("A: GET, cookies sent, answer present", out)
        saved = json.loads((self.run_dir / "request.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["source"], "har")
        first, second = saved["requests"]
        self.assertEqual((first["label"], second["label"]), ("A", "B"))
        self.assertEqual(
            first["url"], "https://portal.example/api/patients/1234567/results?year=2024&key=made-up-query-secret"
        )
        self.assertEqual(
            first["headers"],
            [
                ["accept", "application/json"],
                ["authorization", "Bearer " + sample_har.TOKEN],
                ["cookie", sample_har.COOKIE],
            ],
        )
        self.assertIsNone(first["body"])
        self.assertEqual(first["observed"]["state"], "present")
        self.assertEqual(json.loads(second["observed"]["body"]), sample_har.RESULTS_2023)

    def test_export_keeps_the_body_text(self) -> None:
        status, out = self.export("--a", "8", "--out", str(self.run_dir / "request.json"))
        self.assertEqual(status, 0, out)
        saved = json.loads((self.run_dir / "request.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["requests"]), 1)
        self.assertEqual(saved["requests"][0]["body"], '{"filter": {"status": "final-status"}}')

    def test_export_refuses(self) -> None:
        target = self.run_dir / "request.json"
        cases = [
            (["--a", "6", "--out", str(target)], "does not hold the request body as text"),
            (["--a", "9", "--out", str(target)], "does not hold the request body as text"),
            (["--a", "99", "--out", str(target)], "no request 99"),
            (["--a", "2", "--out", str(self.root / "request.json")], "not in a .discover-api/ directory"),
        ]
        for args, message in cases:
            status, out = self.export(*args)
            self.assertEqual(status, 2, out)
            self.assertIn(message, out)
            self.assertFalse(target.exists())
        target.write_text("other run", encoding="utf-8")
        status, out = self.export("--a", "2", "--out", str(target))
        self.assertEqual(status, 2, out)
        self.assertEqual(target.read_text(encoding="utf-8"), "other run")

    def test_a_bad_file_prints_no_value(self) -> None:
        self.har.write_text("{not json " + sample_har.TOKEN, encoding="utf-8")
        status, out = self.export("--a", "2", "--out", str(self.run_dir / "request.json"))
        self.assertEqual(status, 2)
        self.assertNotIn(sample_har.TOKEN, out)
        self.har.write_text('{"log": {}}', encoding="utf-8")
        status, out = self.export("--a", "2", "--out", str(self.run_dir / "request.json"))
        self.assertEqual(status, 2)
        self.assertIn("not a HAR file", out)


if __name__ == "__main__":
    unittest.main()
