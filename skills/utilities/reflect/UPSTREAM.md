# Upstream

This skill is copied from the `reflect` skill of the `pstack` plugin by Lauren
Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/reflect/SKILL.md`
- Commit: `3f7f415a493a0d5d42c8a178469f0146e8e7f6a1` (2026-12-24)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, last paragraph: replaced the directories `.cursor/skills/` and
  `~/.cursor/skills/` with the project and user skill directories of Claude
  Code, Codex CLI, Copilot CLI, Antigravity, and OpenCode. The upstream
  directories are for Cursor, which this repository does not support.
- `SKILL.md`, last paragraph: the rule not to edit a skill under
  `plugins/cache/` now applies to the directory where the harness installs
  plugins. Copilot CLI and Antigravity use directories with other names.
- `SKILL.md`, last paragraph: added two rules for the copy. The agent does not
  copy over a skill that is already at the destination, because that would
  delete earlier edits. It rewrites each instruction or link with a relative
  path to another skill, because the other skill is not next to the copy.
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
  skill instead. `SKILL.md` refers to no other skill.

## Known limits

The skill edits a copy of a plugin skill, not the plugin. The copy no longer
gets the updates of the plugin.
