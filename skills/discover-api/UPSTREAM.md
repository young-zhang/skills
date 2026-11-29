# Upstream

Parts of this skill are adapted from the `webapp-re` plugin by stafawashere.
The method of the skill comes from the `reverse` skill of that plugin.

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

Files with upstream material:

- `assets/capture-hook.js` is adapted from three upstream files:
  `plugin/assets/capture-hook.js` (the hook for `fetch` and `XMLHttpRequest`),
  `plugin/assets/reverse-capture.js` (the names of a request), and
  `plugin/assets/reverse-export.js` (the export of one request). The local file
  differs as follows:
  - The page gets one object, `window.__apiHook`, with the functions `label`,
    `rows`, `export`, and `clear`. The records are not on `window`.
  - Each record has the label of an input, A or B, and the state of its answer
    (`present`, `empty`, `cut`, `unreadable`, or `missing`).
  - The records and the label stay when the tab loads another page of the same
    site. The hook keeps them in `sessionStorage` during the load.
  - `rows` gives names only, and no rank. The ranking is in `scripts/pick.py`,
    which reads the rows of the hook and the rows of a HAR file.
  - `export` gives one or two requests with their values and with the answers
    that the page got. `scripts/replay.py` compares its own answers with them.
  - The address of a request is made absolute when the request starts.

Not used from upstream:

- `plugin/assets/reverse-ablate.js`. This skill has no removal test: it does
  not send a request again without one of its parameters or headers.
- The other skills, assets, and references of the plugin (`scope`, `plan`,
  `engineer`, `optimize`, the knowledge base, and the OpenAPI output).

Local additions, with no upstream material:

- `scripts/shape.py`, `scripts/workdir.py`, `scripts/har.py`,
  `scripts/pick.py`, and `scripts/replay.py`.
- The HAR file as a second capture source.
- The comparison of each answer from Python with the answer that the browser
  got, in place of a replay with a changed input.
