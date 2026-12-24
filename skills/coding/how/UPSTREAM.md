# Upstream

This skill is copied from the `how` skill of the `pstack` plugin by Lauren Tan,
in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/how/SKILL.md`
- Commit: `317409ed175db476b48faf419dd5625b6c140201` (2026-12-09)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, "1. Explain": changed "Spawn one Task subagent with
  `subagent_type: generalPurpose` and `readonly: true`" to "Spawn one read-only
  subagent". The two parameters are for Cursor, which this repository does not
  support.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead.

## Known limits

`SKILL.md` does not say which subagent type to use. The upstream file
`pstack/docs/harness/claude-code.md` maps a read-only subagent to
`subagent_type: "Explore"` in Claude Code. In another harness, the agent must
use the nearest read-only subagent that the harness has, or explore the code
itself.
