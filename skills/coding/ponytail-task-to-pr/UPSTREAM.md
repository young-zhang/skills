# Upstream

This skill is copied from the `ponytail-task-to-pr` skill of the Ponytail
plugin by DietrichGebert.

- Repository: <https://github.com/DietrichGebert/ponytail>
- Source path: `skills/ponytail-task-to-pr/SKILL.md`
- Commit: `5cc61361772831d090f2f4c37129580d3be692ff` (2026-12-13)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `LICENSE` at the root of the upstream repository. The upstream
  skill directory has no license file.
- Checkout key: `UPSTREAM_DIETRICHGEBERT_PONYTAIL`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`. The rest
  of the file is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the upstream plugin manifests and marketplace files, the
  Gemini CLI command `commands/ponytail-task-to-pr.toml` and the OpenCode
  command `.opencode/command/ponytail-task-to-pr.md` (each one a prompt that
  tells the agent to follow `SKILL.md`), the copy of the skill in
  `.openclaw/skills/`, `skills/plugin.json`, the Node.js hooks in `hooks/`, the
  benchmarks, and the tests. The `yz` plugin manifests in this repository
  package the skill instead. `SKILL.md` refers to the `ponytail-review` skill,
  which is in `skills/coding/ponytail-review/`. That is the same group folder,
  so the path that the review prompt gives ("in the same skills folder as this
  skill") is correct.
