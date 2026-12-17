# MCP servers

The skill calls the MCP servers below. Each section records the answers of one
server on the date in `Recorded`. The date changes only when the snapshot of the
server changes. The skill does not read this file.

The repository-only skill `check-mcp` compares this file with the servers, and
reports each change that can need a change in the skill. The snapshots of the
answers are in this directory of the repository:
`.agents/skills/check-mcp/snapshots/health-science-lookup/`.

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

## npi

- URL: `https://hcls.mcp.claude.com/npi_registry/mcp`
- Recorded: 2026-12-13
- Server: `npi_registry`, version `3.2.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `1e9809643498`
- Tools: 3
  - `npi_lookup`: SHA-256 `467d231393f5`
  - `npi_search`: SHA-256 `60665553f0a9`
  - `npi_validate`: SHA-256 `482ef66ff4e3`

## cms-coverage

- URL: `https://hcls.mcp.claude.com/cms_coverage/mcp`
- Recorded: 2026-12-13
- Server: `cms_coverage`, version `3.2.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `6ba390f155b7`
- Tools: 7
  - `batch_get_ncds`: SHA-256 `152088da5745`
  - `get_contractors`: SHA-256 `ec948bc600b3`
  - `get_coverage_document`: SHA-256 `d24dd7994b3f`
  - `get_whats_new_report`: SHA-256 `7b02e81865b5`
  - `sad_exclusion_list`: SHA-256 `170da83c6385`
  - `search_local_coverage`: SHA-256 `dba3e84214f0`
  - `search_national_coverage`: SHA-256 `1c63dd95b264`

## clinical-trials

- URL: `https://hcls.mcp.claude.com/clinical_trials/mcp`
- Recorded: 2026-12-16
- Server: `clinical_trials`, version `3.2.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `5586fe03870b`
- Tools: 6
  - `analyze_endpoints`: SHA-256 `f1bbd57c1c18`
  - `get_trial_details`: SHA-256 `a5b20f72bf71`
  - `search_by_eligibility`: SHA-256 `b8d7966fbc88`
  - `search_by_sponsor`: SHA-256 `7f98306410d2`
  - `search_investigators`: SHA-256 `5197f6b46174`
  - `search_trials`: SHA-256 `72223d31b141`

## pubmed

- URL: `https://pubmed.mcp.claude.com/mcp`
- Recorded: 2026-12-13
- Server: `pubmed-mcp-server`, version `1.0.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32000`, which
  lists the versions `2025-11-25`, `2025-06-18`, `2025-03-26`, `2024-11-05`,
  `2024-10-07`
- Instructions: none
- Tools: 7
  - `convert_article_ids`: SHA-256 `ca6e5f8109ee`
  - `find_related_articles`: SHA-256 `5d79cac17a68`
  - `get_article_metadata`: SHA-256 `2a913c403810`
  - `get_copyright_status`: SHA-256 `493def35d010`
  - `get_full_text_article`: SHA-256 `b1f015945ae6`
  - `lookup_article_by_citation`: SHA-256 `83ca6a43ab6e`
  - `search_articles`: SHA-256 `42e7cf8439d0`

## biorxiv

- URL: `https://hcls.mcp.claude.com/biorxiv/mcp`
- Recorded: 2026-12-13
- Server: `biorxiv`, version `3.2.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `4c2cf7872b92`
- Tools: 7
  - `get_categories`: SHA-256 `64893951eee0`
  - `get_content_statistics`: SHA-256 `e9fc03d3a5bb`
  - `get_preprint`: SHA-256 `7e0164b54c38`
  - `get_usage_statistics`: SHA-256 `d7e4ae3cd588`
  - `search_by_funder`: SHA-256 `c7eb05b15be6`
  - `search_preprints`: SHA-256 `ac74a15b36fa`
  - `search_published_preprints`: SHA-256 `cf4902b43149`

## chembl

- URL: `https://hcls.mcp.claude.com/chembl/mcp`
- Recorded: 2026-12-13
- Server: `chembl`, version `3.2.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`
- Instructions: SHA-256 `a597d8023740`
- Tools: 6
  - `compound_search`: SHA-256 `48d61f79d38a`
  - `drug_search`: SHA-256 `7f8543197396`
  - `get_admet`: SHA-256 `63c3cfbba402`
  - `get_bioactivity`: SHA-256 `9979c22757fb`
  - `get_mechanism`: SHA-256 `cf733aefa86c`
  - `target_search`: SHA-256 `2e8aab405753`

## open-targets

- URL: `https://mcp.platform.opentargets.org/mcp`
- Recorded: 2026-12-13
- Server:
  `Model Context Protocol server (version 2026.12.1) for Open Targets Platform (version 26.12)`,
  version `2026.12.1`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-06-18`
- Answer to `server/discover` with `2026-07-28`: JSON-RPC error `-32600`, which
  lists the versions `2024-11-05`, `2025-03-26`, `2025-06-18`
- Instructions: none
- Tools: 5
  - `batch_query_open_targets_graphql`: SHA-256 `b7400a6b4400`
  - `get_open_targets_graphql_schema`: SHA-256 `51020aa1bce5`
  - `get_type_dependencies`: SHA-256 `5377a9bb3f5d`
  - `query_open_targets_graphql`: SHA-256 `fdc0fbdf67be`
  - `search_entities`: SHA-256 `5dc3226359c7`

## arca

- URL: `https://app.arca.inc/api/public/mcp`
- Recorded: 2026-12-16
- Server: `arca-life-sciences`, version `0.1.0`
- Answer to `initialize` with `2025-06-18`: `2025-06-18`
- Answer to `initialize` with `2026-07-28`: `2025-11-25`
- Answer to `server/discover` with `2026-07-28`: the versions `2026-07-28`
- Instructions: SHA-256 `5ec23bf9c1df`
- Tools: 5
  - `fetch_source_record`: SHA-256 `ca435c2c836e`
  - `list_datasets`: SHA-256 `6dd8e4d936b7`
  - `search_medical`: SHA-256 `ed58773fc37c`
  - `search_papers`: SHA-256 `ad586a8bcb4a`
  - `send_feedback`: SHA-256 `1d3ffdde8e24`
