"""A made-up HAR document for the tests of the discover-api scripts.

The names, tokens, and values are invented. A test checks that none of the
strings in ``SECRETS`` is in the output of a script.
"""

from __future__ import annotations

import base64
import json
from typing import Any

TOKEN = "made-up-bearer-token-1234567890"
COOKIE = "sid=made-up-session-cookie"
SECRETS = [TOKEN, COOKIE, "Pat Example", "made-up-query-secret", "1234567", "final-status"]

RESULTS_2024 = {"items": [{"name": "Pat Example", "value": 91}], "total": 1}
RESULTS_2023 = {"items": [{"name": "Pat Example", "value": 77}, {"name": "Pat Example", "value": 78}], "total": 2}


def entry(
    method: str,
    url: str,
    answer: object = None,
    headers: list[tuple[str, str]] | None = None,
    post: dict[str, Any] | None = None,
    mime: str = "application/json",
    status: int = 200,
) -> dict[str, Any]:
    """One HAR entry in the layout that Chrome writes."""
    content: dict[str, Any] = {"mimeType": mime, "size": 0}
    if answer is not None:
        text = answer if isinstance(answer, str) else json.dumps(answer)
        content.update(text=text, size=len(text))
    request: dict[str, Any] = {
        "method": method,
        "url": url,
        "headers": [{"name": name, "value": value} for name, value in headers or []],
    }
    if post is not None:
        request["postData"] = post
    return {"request": request, "response": {"status": status, "content": content}}


def document(base: str = "https://portal.example") -> dict[str, Any]:
    """The HAR document. ``base`` is the origin of the made-up site."""
    login = [
        (":authority", "portal.example"),
        ("Accept", "application/json"),
        ("Authorization", "Bearer " + TOKEN),
        ("Cookie", COOKIE),
        ("Accept-Encoding", "gzip, br"),
        ("If-None-Match", '"abc"'),
    ]
    results = base + "/api/patients/1234567/results"
    # A request with a body that the HAR gives only the size of.
    no_body_text = entry("POST", base + "/api/upload", {"ok": True}, login)
    no_body_text["request"]["bodySize"] = 25
    binary = entry("GET", base + "/api/report", mime="application/pdf")
    binary["response"]["content"].update(text=base64.b64encode(b"\xff\xfe\x00").decode(), encoding="base64", size=3)
    return {
        "log": {
            "entries": [
                entry("GET", base + "/static/app.js", "var a = 1;", mime="text/javascript"),
                entry("GET", "https://www.google-analytics.com/collect?v=1&cid=made-up-query-secret", ""),
                entry("GET", results + "?year=2024&key=made-up-query-secret", RESULTS_2024, login),
                entry("GET", results + "?year=2023&key=made-up-query-secret", RESULTS_2023, login),
                entry(
                    "POST",
                    base + "/graphql",
                    {"data": {"send": True}},
                    login,
                    {
                        "mimeType": "application/json",
                        "text": json.dumps({"operationName": "Send", "query": "mutation Send { send }"}),
                    },
                ),
                entry("GET", base + "/api/events?since=1", {"events": [{"kind": "visit"}]}, login),
                entry(
                    "POST",
                    base + "/api/search",
                    {"items": []},
                    login,
                    {
                        "mimeType": "application/x-www-form-urlencoded",
                        "params": [{"name": "status", "value": "final-status"}],
                    },
                ),
                binary,
                entry(
                    "POST",
                    base + "/api/search",
                    {"items": [{"name": "Pat Example"}]},
                    login,
                    {"mimeType": "application/json", "text": json.dumps({"filter": {"status": "final-status"}})},
                ),
                no_body_text,
            ]
        }
    }
