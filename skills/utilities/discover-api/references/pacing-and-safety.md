# Pacing and account safety

Adapted from webapp-re `plugin/references/pacing-and-safety.md` (commit
`83ebcaa`, MIT License; see `LICENSE` and `UPSTREAM.md` in the directory of the
skill).

A site can lock an account that sends too many requests. Keep these rules during
a run, and tell the user to keep them in a script that uses the request record:

- One request at a time. Never run two browser tool calls in parallel.
- The agent sends requests to the site only through `replay.py`. One run of
  `replay.py` sends at most 3 requests, and one more with `--set`, with a pause
  of 1 second between them. One run of the skill has at most 3 runs of
  `replay.py`. More runs need a new answer from the user.
- The removal test, `replay.py --remove N`, sends more: one request for each
  query parameter and each header that it removes, and two last requests. The
  user approves the number N before the run, and the script refuses when the
  test can need more. Some of these requests fail on purpose, for example a
  request without the login header. A site can count such failures, so run the
  test at most one time for a request.
- The agent never calls `fetch` in the page to send a request of its own, and
  never loads a page in a loop.
- Retry only a connection error, one time, after a pause of 5 seconds.
- HTTP 429, a challenge page, or an account warning stops the whole run, not
  only the call. Tell the user. Do not try again.
- A script that downloads data with the request waits at least 1 second between
  requests, unless the user measured a rate that the site accepts.

## Login and tokens

- The user logs in. The agent never types a user name, a password, or a
  verification code, and never solves a captcha.
- The login values of a capture are in the page, in the request file, and for a
  HAR capture in the HAR file. The request file is in `.discover-api/`;
  `replay.py` deletes it before it sends anything, and `workdir.py clean`
  deletes the directory. The user deletes the HAR file.
- Git must never track a login value. `.discover-api/` has a `.gitignore` that
  makes Git ignore each file in it.
- Ask the user before a script keeps a token or a cookie in any file.

## What the replay tells the site

A request from `replay.py` is not a copy of the traffic of the browser. It comes
from the same computer and has the captured headers, but it is an HTTP/1.1
request from Python. For a hook capture, it also has no cookies and no `sec-`
headers. A site that looks for automatic clients can see the difference. This is
one more reason for the limit of 3 requests.
