# Upstream

This skill is copied from the `create-verification-skill` skill of the `pstack`
plugin by Lauren Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/create-verification-skill/SKILL.md`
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
- `SKILL.md`: replaced the directory `.cursor/skills/` with `<skills dir>/` in
  three places, and added a sentence that says what `<skills dir>` is in each
  harness. The upstream directory is for Cursor, which this repository does not
  support, and no harness that it supports loads a skill from it.
- `SKILL.md`, step 5: changed `/maintain-verification-skill` to "the
  `maintain-verification-skill` skill". In this plugin, the command that the
  user types is different in each harness, for example
  `/yz:maintain-verification-skill` in Claude Code.
- `SKILL.md`: wrapped at 80 columns each paragraph that the entries above
  change.
- The rest of `SKILL.md`, and the files in `references/`, are unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. `SKILL.md` refers to the `pstack` skill
  `maintain-verification-skill`, which is in
  `skills/coding/maintain-verification-skill/`.
