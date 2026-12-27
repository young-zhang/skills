# Upstream

Parts of this skill are adapted from the `webapp-re` plugin by stafawashere. The
method of the skill comes from the `reverse` skill of that plugin.

- Repository: <https://github.com/stafawashere/webapp-re>
- Source path: `plugin/skills/reverse/SKILL.md`
- Commit: `83ebcaab95906ab40053a7f8b7aa97a516169dcc` (2026-10-27)
- License: MIT. The upstream license text is in `LICENSE` in this directory.
- Checkout key: `UPSTREAM_STAFAWASHERE_WEBAPP_RE`. Set it in `.env` to the path
  of a local checkout of the repository. See `.env.example`.

## Changes

This skill is not a copy of the upstream skill. It is a new skill that uses the
method of upstream, and parts of its code and text. `/check-upstream` compares
only the upstream directory `plugin/skills/reverse/`. It does not see a change
to the upstream assets and references in the list below, so compare those by
hand. An update must keep each behavior in this list.

The agent reads `references/replay.md` for the replay results and optional
tests. This keeps the skill below the 24,000-byte limit in Antigravity.

Files with upstream material:

- `assets/capture-hook.js` is adapted from three upstream files:
  `plugin/assets/capture-hook.js` (the hook for `fetch` and `XMLHttpRequest`),
  `plugin/assets/reverse-capture.js` (the names of a request), and
  `plugin/assets/reverse-export.js` (the export of one request). The local file
  differs as follows:
  - The file is a page script, not a function for `browser_run_code_unsafe`. A
    loader of 4 lines, which `scripts/workdir.py` writes into the run directory,
    registers it as an init script with `page.addInitScript({ path })`. The
    reply of the browser tool then repeats the loader and not the hook.
  - The hook records only while a label is set, so it does not keep the request
    of a login form that comes before the first label.
  - The page gets one object, `window.__apiHook`, with the functions `label`,
    `rows`, `export`, and `clear`. The records are not on `window`.
  - Each record has the label of an input, A or B, and the state of its answer
    (`present`, `empty`, `cut`, `unreadable`, or `missing`).
  - The records and the label stay when the tab loads another page of the same
    site. The hook keeps them in `sessionStorage` during the load.
  - `rows` gives names and no value, and no rank. In place of each value of a
    query parameter or of a body field, a row has a number: the same number for
    the same value. The ranking is in `scripts/pick.py`, which reads the rows of
    the hook and the rows of a HAR file.
  - `export` gives one or two requests with their values and with the answers
    that the page got. `scripts/replay.py` compares its own answers with them.
  - The address of a request is made absolute when the request starts.
- `SKILL.md` follows the method of `plugin/skills/reverse/SKILL.md`: capture the
  traffic of one action, pick the request, and replay it outside the browser.
  The text is new. It has no site workspace and no knowledge base, and it adds
  the HAR file, the two inputs, and the rule to ask before the login values
  leave the browser. Its removal test is optional and has other rules than the
  one of upstream; see "Local additions" below.
- `references/capture.md` uses the table of requests to ignore and the list of
  places to look from `plugin/references/capture.md` and
  `plugin/references/identify-and-ablate.md`. The limits of the hook and the
  list of what reaches the chat are new.
- `references/failure-classification.md` is adapted from
  `plugin/references/failure-classification.md`: read the body before the
  status, and the table of symptoms. The rows for `replay.py` are new.
- `references/pacing-and-safety.md` is adapted from
  `plugin/references/pacing-and-safety.md`. The limits are those of `replay.py`:
  at most 3 requests for each run, one more with `--set`, and at most 3 runs.

Not used from upstream:

- `plugin/assets/reverse-ablate.js`, the removal test of upstream, which runs in
  the page. The removal test of this skill is `replay.py --remove`. It has no
  code of that file.
- The other skills, assets, and references of the plugin (`scope`, `plan`,
  `engineer`, `optimize`, the knowledge base, and the OpenAPI output).

Local additions, with no upstream material:

- `scripts/shape.py`, `scripts/workdir.py`, `scripts/har.py`, `scripts/pick.py`,
  and `scripts/replay.py`.
- `references/har.md`, and the HAR file as a second capture source.
- The removal test `replay.py --remove`. It runs from Python, after both claims
  are proved, for a `GET` only. It needs a number of requests that the user
  approved. It keeps each name whose value differs between the two inputs, and
  it checks the request without the names that are not needed against the
  answers of the browser for both inputs.
- The comparison of each answer from Python with the answer that the browser
  got. The replay with a changed input is `replay.py --set`: one more request
  after that comparison, with no proof, because the browser has no answer for
  the changed input.

## Other sources

Two rules of `SKILL.md` follow the `reverse-api-engineer` project by kalil0321
(<https://github.com/kalil0321/reverse-api-engineer>, MIT License, commit
`276e37667de5e290487c97c351c09ea53b11b468`): state the data that is wanted and
not the clicks, and let the user complete a login or a challenge. This skill has
no text and no code of that project, so `/check-upstream` does not compare it.

## Missing references

These references have no target in this repository. None is needed, for the
reason that each item gives.

- `assets/install-hook.js` in `scripts/workdir.py` (1): a file that the script
  writes at run time, before the skill uses it.
- `plugin/assets/capture-hook.js` in `assets/capture-hook.js` (1): the upstream
  path that the file comes from.
- `plugin/references/capture.md` in `references/capture.md` (1): the upstream
  path that the file comes from.
- `plugin/references/failure-classification.md` in
  `references/failure-classification.md` (1): the upstream path that the file
  comes from.
- `plugin/references/pacing-and-safety.md` in
  `references/pacing-and-safety.md` (1): the upstream path that the file comes
  from.
- `webapp-re` in `assets/capture-hook.js` (1), `references/capture.md` (1),
  `references/failure-classification.md` (1),
  `references/pacing-and-safety.md` (1): the upstream plugin that the file comes
  from.
