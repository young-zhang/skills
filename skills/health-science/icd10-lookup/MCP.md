# MCP servers

The skill calls the MCP servers below. Each section records the answers of one
server on the date in `Recorded`. The date changes only when the snapshot of the
server changes. The skill does not read this file.

The repository-only skill `check-mcp` compares this file with the servers, and
reports each change that can need a change in the skill. The snapshots of the
answers are in this directory of the repository:
`.agents/skills/check-mcp/snapshots/icd10-lookup/`.

A snapshot has the answer to `initialize`, the tools of all pages of
`tools/list` in one list, the names of the tools on each page, the answer to
`server/discover`, and only the protocol version of the second `initialize`. A
hash in this file is the first 12 hexadecimal characters of the SHA-256 hash of
the value: the value is JSON text in UTF-8, with sorted keys and no spaces
between the items.

The script `.agents/skills/check-mcp/scripts/mcp_state.py` writes this file.
Edit only these lines: the client protocol version, and the heading and the
`URL` line of each server. To add a server, add a heading `## <key>` and a line
`` - URL: `<url>` ``, then run the script with `--write`.

- Client protocol version: `2025-06-18`. The bundled script of the skill asks
  for this version in `initialize`.

## icd10-codes

- URL: `https://hcls.mcp.claude.com/icd10_codes/mcp`
- Recorded: 2026-12-13
- Server: `icd10_codes`, version `3.2.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `8b37c6cd29e5`
- Tools: 6
  - `get_by_body_system`: SHA-256 `889bdbff2e93`
  - `get_by_category`: SHA-256 `fac84e838f1d`
  - `get_hierarchy`: SHA-256 `8e59d0287438`
  - `lookup_code`: SHA-256 `e1d9d97bc8ff`
  - `search_codes`: SHA-256 `207e5fbf67f6`
  - `validate_code`: SHA-256 `2c03617bf5b3`
