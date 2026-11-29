"""Tests for skills/discover-api/scripts/pick.py on made-up requests.

Run from the repository root:

    make test

or, without Make:

    uv run tests/discover-api/test_pick.py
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
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "discover-api" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import har
import pick
import sample_har


def row(number: int, url: str, **changes: Any) -> dict[str, Any]:
    """A row of the page hook with made-up data."""
    base: dict[str, Any] = {
        "id": number,
        "label": "",
        "method": "GET",
        "url": url,
        "query": [],
        "queryMarks": [],
        "headers": [],
        "body": [],
        "bodyMarks": [],
        "bodyState": "none",
        "operation": "",
        "mutation": False,
        "status": 200,
        "type": "application/json",
        "size": 500,
        "response": "present",
        "shape": "items[2]",
        "cookies": "unknown",
    }
    base.update(changes)
    return base


class PickTest(unittest.TestCase):
    def run_pick(self, document: object, *args: str, text: str | None = None) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture.json"
            path.write_text(json.dumps(document) if text is None else text, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = pick.main([str(path), *args])
        return status, out.getvalue()

    def test_doctests(self) -> None:
        self.assertEqual(doctest.testmod(pick).failed, 0)

    def test_har_candidates(self) -> None:
        status, out = self.run_pick(sample_har.document())
        self.assertEqual(status, 0, out)
        for secret in sample_har.SECRETS:
            self.assertNotIn(secret, out)
        lines = out.splitlines()
        self.assertEqual(lines[0], "source: har, 10 requests")
        self.assertEqual(
            lines[1],
            "static files and analytics, left out; add --all to list them: portal.example 1, www.google-analytics.com 1",
        )
        self.assertNotIn("app.js", out)
        status, out = self.run_pick(sample_har.document(), "--all")
        self.assertIn("static files and analytics, listed last: portal.example 1", out)
        self.assertGreater(out.index("GET https://www.google-analytics.com/collect"), out.index("/api/events"))
        status, out = self.run_pick(sample_har.document())
        self.assertEqual(lines[2], "1. GET https://portal.example/api/patients/<id>/results")
        self.assertEqual(
            lines[3],
            "   query: year, key | headers: accept, authorization, cookie, accept-encoding, if-none-match | body: -",
        )
        self.assertEqual(
            lines[4],
            "   #2 input -: status 200, application/json, 61 characters, answer present, cookies sent, items[1],total",
        )
        self.assertTrue(lines[5].startswith("   #3 input -: status 200"), lines[5])
        self.assertIn("MUTATION (changes data)", out)
        self.assertIn("body: - (the body was cut or converted; it cannot be sent again)", out)
        # The answer of /api/report is not text, so the request is counted and not listed.
        self.assertNotIn("answer unreadable", out)
        self.assertIn(
            "   1 request with no usable answer (1 unreadable for input -); add --all to list them", out.splitlines()
        )
        status, out = self.run_pick(sample_har.document(), "--all")
        self.assertIn("answer unreadable", out)
        self.assertNotIn("no usable answer", out)

    def test_a_tracking_path_stays_with_a_lower_rank(self) -> None:
        rows = [
            row(0, "https://a.example/api/events", size=90000),
            row(1, "https://a.example/api/results", size=900),
        ]
        groups, dropped = pick.rank(rows)
        self.assertEqual([group[0]["id"] for group in groups], [1, 0])
        self.assertEqual(dropped, {})

    def test_a_failed_request_ranks_lower(self) -> None:
        rows = [
            row(0, "https://a.example/api/denied", status=403, size=5000),
            row(1, "https://a.example/api/results", size=900),
        ]
        groups, _ = pick.rank(rows)
        self.assertEqual([group[0]["id"] for group in groups], [1, 0])

    def test_a_request_for_both_inputs_ranks_first(self) -> None:
        rows = [
            row(0, "https://a.example/api/profile", size=60000),
            row(1, "https://a.example/api/results", label="A"),
            row(2, "https://a.example/api/results", label="B", query=["year", "page"]),
            row(3, "https://b.example/api/results", label="A"),
            row(4, "https://a.example/graphql", method="POST", operation="Results", label="A"),
            row(5, "https://a.example/graphql", method="POST", operation="Send", mutation=True),
        ]
        groups, _ = pick.rank(rows)
        self.assertEqual([[item["id"] for item in group] for group in groups][0], [1, 2])
        self.assertEqual(len(groups), 5)
        out = "\n".join(pick.render({"source": "hook", "rows": rows}))
        self.assertIn("   #1 input A: status 200", out)
        self.assertIn("   #2 input B: status 200", out)
        self.assertIn("      query: year, page | headers: - | body: -", out)
        self.assertIn("POST https://a.example/graphql operation Results", out)

    def test_a_request_with_no_usable_answer_is_counted_and_not_listed(self) -> None:
        url = "https://a.example/api/results"
        rows = [
            row(0, url, label="A", status=None, type="", size=0, response="missing", shape="", query=["old"]),
            row(1, url, label="A", query=["year"]),
            row(2, url, label="B", size=0, response="unreadable", shape="", query=["year"]),
            row(3, url, label="B", query=["year"]),
            row(4, url, label="B", size=0, response="empty", shape="", query=["year"]),
            row(5, url, label="B", size=0, response="cut", shape="", query=["year"]),
        ]
        lines = pick.render({"source": "hook", "rows": rows})
        self.assertEqual(lines[1], "1. GET https://a.example/api/results")
        # The names in the heading are those of the first listed request, #1.
        self.assertEqual(lines[2], "   query: year | headers: - | body: -")
        self.assertEqual([line.split()[0] for line in lines[3:6]], ["#1", "#3", "#5"])
        self.assertIn("answer cut", lines[5])
        self.assertEqual(
            lines[6],
            "   3 requests with no usable answer (1 missing for input A, 1 unreadable for input B, "
            "1 empty for input B); add --all to list them",
        )
        self.assertEqual(len(lines), 7)
        everything = pick.render({"source": "hook", "rows": rows}, show_all=True)
        self.assertEqual(
            [line.split()[0] for line in everything if line.startswith("   #")], [f"#{n}" for n in range(6)]
        )
        self.assertNotIn("no usable answer", "\n".join(everything))

    def test_a_failed_request_with_no_answer_stays_in_the_list(self) -> None:
        url = "https://a.example/api/results"
        empty = {"size": 0, "response": "empty", "shape": ""}
        rows = [
            row(0, url, label="A"),
            row(1, url, label="B", status=429, **empty),  # the site asks the browser to slow down
            row(2, url, label="B", status=304, **empty),
        ]
        lines = pick.render({"source": "hook", "rows": rows})
        self.assertIn("   #1 input B: status 429, application/json, 0 characters, answer empty, cookies unknown", lines)
        self.assertEqual(lines[-1], "   1 request with no usable answer (1 empty for input B); add --all to list them")

    def test_a_request_with_no_usable_answer_gives_no_rank(self) -> None:
        cancelled = {"size": 0, "response": "unreadable", "shape": ""}
        rows = [
            # The page sent this request for both inputs, but it has an answer only for input A.
            row(0, "https://a.example/api/profile", label="A", size=60000),
            row(1, "https://a.example/api/profile", label="B", **cancelled),
            row(2, "https://a.example/api/results", label="A"),
            row(3, "https://a.example/api/results", label="B"),
            # No request of this group has an answer, so the group comes last.
            row(4, "https://a.example/api/suggest", label="A", **cancelled),
            row(5, "https://a.example/api/suggest", label="B", **cancelled),
            row(6, "https://a.example/page", method="POST", type="text/plain", size=10),
        ]
        groups, _ = pick.rank(rows)
        self.assertEqual([group[0]["id"] for group in groups], [2, 0, 6, 4])
        # A static file is not a candidate. It comes last, also when it has an answer.
        groups, _ = pick.rank([*rows, row(7, "https://a.example/static/app.js")], keep_noise=True)
        self.assertEqual([group[0]["id"] for group in groups], [2, 0, 6, 4, 7])
        lines = pick.render({"source": "hook", "rows": rows})
        self.assertEqual(
            lines[-3:],
            [
                "4. GET https://a.example/api/suggest",
                "   query: - | headers: - | body: -",
                "   2 requests with no usable answer (1 unreadable for input A, 1 unreadable for input B); "
                "add --all to list them",
            ],
        )

    def test_all_lists_every_candidate(self) -> None:
        rows = [row(number, f"https://a.example/api/item{number}") for number in range(10)]
        status, out = self.run_pick({"source": "hook", "capture": "c1", "rows": rows})
        self.assertEqual(status, 0, out)
        self.assertIn("2 more candidates; add --all to list them", out)
        status, out = self.run_pick({"source": "hook", "capture": "c1", "rows": rows}, "--all")
        self.assertIn("10. GET https://a.example/api/item", out)
        self.assertNotIn("more candidates", out)

    def test_a_saved_result_with_other_text_around_it(self) -> None:
        rows = {"source": "hook", "capture": "c1", "rows": [row(0, "https://a.example/api/results")]}
        status, out = self.run_pick(None, text="### Result\n" + json.dumps(rows) + "\n")
        self.assertEqual(status, 0, out)
        self.assertIn("1. GET https://a.example/api/results", out)

    def test_a_path_of_the_site_with_an_analytics_word_stays(self) -> None:
        rows = [row(0, "https://a.example/api/amplitude"), row(1, "https://a.example/api/sentry/issues")]
        groups, noise = pick.rank(rows)
        self.assertEqual((len(groups), noise), (2, {}))

    def test_a_mutation_is_not_in_a_group_with_a_query(self) -> None:
        rows = [
            row(0, "https://a.example/graphql", method="POST"),
            row(1, "https://a.example/graphql", method="POST", mutation=True),
        ]
        out = "\n".join(pick.render({"source": "hook", "capture": "c1", "rows": rows}))
        self.assertEqual(out.count("POST https://a.example/graphql"), 2)
        self.assertEqual(out.count("MUTATION (changes data)"), 1)
        self.assertIn("source: hook, capture c1, 2 requests", out)

    def test_a_wrong_type_in_the_rows_prints_no_value(self) -> None:
        status, out = self.run_pick({"source": "hook", "rows": [row(0, "https://a.example/x", size=sample_har.TOKEN)]})
        self.assertEqual(status, 2)
        self.assertIn("pick: failed with", out)
        self.assertNotIn(sample_har.TOKEN, out)

    def test_bad_files(self) -> None:
        status, out = self.run_pick(None, text="{not json " + sample_har.TOKEN)
        self.assertEqual(status, 2)
        self.assertNotIn(sample_har.TOKEN, out)
        status, out = self.run_pick({"other": 1})
        self.assertEqual(status, 2)
        self.assertIn("no rows in the file", out)
        status, out = self.run_pick({"source": "hook", "rows": []})
        self.assertEqual(status, 0)
        self.assertIn("no candidates", out)

    def test_har_rows_and_hook_rows_have_the_same_keys(self) -> None:
        rows = har.rows(sample_har.document())["rows"]
        self.assertEqual(set(rows[0]), set(row(0, "https://a.example/")))


if __name__ == "__main__":
    unittest.main()
