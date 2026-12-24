# Upstream

This skill is copied from the `interrogate` skill of the `pstack` plugin by
Lauren Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/interrogate/SKILL.md`
- Commit: `3f7f415a493a0d5d42c8a178469f0146e8e7f6a1` (2026-12-24)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, "Fan out": removed the sentence "Read the `interrogate reviewers`
  line in place of `arena runners`", and changed "four changes" to "three
  changes". The two names are lines of `~/.cursor/rules/pstack-models.mdc`, a
  settings file for Cursor that the `pstack` skill `setup-pstack` writes. This
  repository does not support Cursor, and its copy of `arena` does not read that
  file. The adversaries are now the default runners in
  `skills/coding/arena/SKILL.md`. The upstream defaults of the two lines are the
  same three models. The copy of `arena` has Claude Opus 5.6 in place of Opus
  5.5.
- `SKILL.md`, "Fan out": changed "as `generalPurpose`" to "as a general-purpose
  subagent". `generalPurpose` is the name of a subagent type in Cursor.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. `SKILL.md` refers to the `pstack` skills `arena` and
  `in-your-own-words`, which are in `skills/coding/arena/` and
  `skills/planning/in-your-own-words/`. The upstream `SKILL.md` also reads the
  file that `setup-pstack` writes. This repository does not have `setup-pstack`,
  and the change above removes the reference. The upstream `arena` skill refers
  to the `pstack` skill `poteto-mode`, which this repository does not have. The
  copy in `skills/coding/arena/` does not refer to it.

## Known limits

`SKILL.md` tells the agent to use the `arena` and `in-your-own-words` skills.
This repository packages them in `skills/coding/arena/` and
`skills/planning/in-your-own-words/`. Both set `disable-model-invocation: true`,
as upstream does. Claude Code and Codex CLI do not let the agent invoke such a
skill with the skill tool of the harness. The agent can still read the
`SKILL.md` files in these directories of the plugin and follow them. `SKILL.md`
does not give the paths, so the agent must find them.
