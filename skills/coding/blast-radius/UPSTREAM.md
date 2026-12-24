# Upstream

This skill is copied from the `blast-radius` skill of the `pstack` plugin by
Lauren Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/blast-radius/SKILL.md`
- Commit: `cdc384e8db8b16cd19717e2d12ed5597c10eaeeb` (2026-12-08)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, the introduction: added a paragraph that gives the paths of the
  `arena` and `unslop` skills. The agent cannot start these skills with the
  skill tool of Claude Code, because they set `disable-model-invocation`, or of
  Codex CLI, because their `agents/openai.yaml` files set
  `allow_implicit_invocation` to `false`. The agent must read the files.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. `SKILL.md` refers to the `pstack` skills `how`, `why`,
  `arena`, and `unslop`, which are in `skills/coding/how/`,
  `skills/coding/why/`, `skills/coding/arena/`, and `skills/writing/unslop/`.
  The upstream `arena` skill refers to the `pstack` skill `poteto-mode`, which
  this repository does not have. The copy in `skills/coding/arena/` does not
  refer to it. The `yz` plugin manifests in this repository package the skill
  instead.
