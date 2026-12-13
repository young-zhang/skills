# Upstream

This skill is copied from the `technical-writing` skill of the `pstack` plugin
by Lauren Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/technical-writing/SKILL.md`
- Commit: `317409ed175db476b48faf419dd5625b6c140201` (2026-12-09)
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
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. `SKILL.md` refers to these `pstack` skills:
  - `unslop`, in "Voice and repo specifics": "Apply the **unslop** skill to
    every doc this skill touches." It is in `skills/writing/unslop/`.
  - `swarm`, in "Voice and repo specifics": "Do not paste swarm logs, SHA
    lists, or metric tables." The sentence only mentions the output of the
    skill. This repository does not have it.

## Known limits

`SKILL.md` tells the agent to apply the `unslop` skill. This repository
packages it in `skills/writing/unslop/`. It sets
`disable-model-invocation: true`, as upstream does. Claude Code removes such a
skill from the agent's context, and Codex CLI does the same with
`allow_implicit_invocation: false`, so the agent cannot invoke it with the
skill tool of the harness. The agent can still read `SKILL.md` in the `unslop`
directory, which is next to the `technical-writing` directory, and follow it.
The upstream file `pstack/docs/harness/claude-code.md` uses this method in
Claude Code. `SKILL.md` does not give this path, so the agent must find it.
The user can also run `unslop` directly.
