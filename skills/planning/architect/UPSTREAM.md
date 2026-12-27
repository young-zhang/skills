# Upstream

This skill is copied from the `architect` skill of the `pstack` plugin by Lauren
Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/architect/SKILL.md`
- Commit: `3f7f415a493a0d5d42c8a178469f0146e8e7f6a1` (2026-12-24)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`: removed the slash command from the description, because the
  command is different in each harness.
- `SKILL.md`, last paragraph: added a sentence that gives the path of the
  `arena` skill. The agent cannot start that skill with the skill tool of Claude
  Code, because it sets `disable-model-invocation`, or of Codex CLI, because its
  `agents/openai.yaml` sets `allow_implicit_invocation` to `false`. The agent
  must read the file.
- `SKILL.md`: wrapped at 80 columns each paragraph and list item that the
  entries above add or change.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. `SKILL.md` refers to the `pstack` skill `arena`, which is in
  `skills/coding/arena/`. The upstream `arena` skill refers to the `pstack`
  skill `poteto-mode`, which this repository does not have. The copy in
  `skills/coding/arena/` does not refer to it.
