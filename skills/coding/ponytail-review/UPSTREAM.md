# Upstream

This skill is copied from the `ponytail-review` skill of the Ponytail plugin by
DietrichGebert.

- Repository: <https://github.com/DietrichGebert/ponytail>
- Source path: `skills/ponytail-review/SKILL.md`
- Commit: `5cc61361772831d090f2f4c37129580d3be692ff` (2026-12-13)
- License: MIT. The upstream license text is in `LICENSE` in this directory.
- Checkout key: `UPSTREAM_DIETRICHGEBERT_PONYTAIL`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`. The rest
  of the file is unchanged.
- Not copied: the upstream plugin manifests and marketplace files, the
  Gemini CLI command `commands/ponytail-review.toml` (a shorter prompt with the
  same rules as `SKILL.md`), the copies of the skill in `.openclaw/skills/` and
  `.opencode/command/`, `skills/plugin.json`, the Node.js hooks in `hooks/`,
  the benchmarks, and the tests. The `yz` plugin manifests in this repository
  package the skill instead.
