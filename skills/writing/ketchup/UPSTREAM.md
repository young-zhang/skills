# Upstream

This skill is copied from the `ketchup` skill of the `pstack` plugin by Lauren
Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/ketchup/SKILL.md`
- Commit: `3f7f415a493a0d5d42c8a178469f0146e8e7f6a1` (2026-12-24)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, the description: replaced the last sentence, "Use for /ketchup.",
  with "Runs only when you invoke it.", because the slash command is different
  in each harness.
- `SKILL.md`, "Visuals": removed the two mentions of the command `/visualize`:
  "a chart or diagram from `/visualize`" is now "a chart or diagram", and "a
  `/visualize` chart" is now "a chart". This repository does not have this
  command, and the upstream repository has no file for it.
- `SKILL.md`: wrapped at 80 columns the two paragraphs that the entry above
  changes.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. `SKILL.md` reads the `pstack` skill `bro`, which is in
  `skills/writing/bro/`. The link `../bro/SKILL.md` needs both skills in the
  same group folder.

## Known limits

`SKILL.md` tells the agent to put pictures, videos, and Mermaid diagrams inline
in the reply. A harness that runs in a terminal shows only their Markdown text.
