# Upstream

This skill is copied from the `unslop` skill of the `pstack` plugin by Lauren
Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/unslop/SKILL.md`
- Commit: `848dd7c4ce57b59a2a505ff9e2a972218e5d4389` (2026-12-08)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`. The rest
  of the file is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. Some of those skills cite the rule numbers in `SKILL.md`. The
  `yz` plugin manifests in this repository package the skill instead.
