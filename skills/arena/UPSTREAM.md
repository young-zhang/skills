# Upstream

This skill is copied from the `arena` skill of the `pstack` plugin by Lauren
Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/arena/SKILL.md`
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
  - `principle-separate-before-serializing-shared-state`,
    `principle-laziness-protocol` (as "the Laziness Protocol"),
    `principle-redesign-from-first-principles`, and `principle-prove-it-works`.
    These are in the directories of the same names in `skills/`.
  - `poteto-mode`, in Phase A, step 3: "Pick each subagent's reasoning level per
    the Subagents section of the **poteto-mode** skill." This repository does
    not have it. It has 41 files and 4,681 lines, and it refers to more than 30
    other `pstack` skills that this repository does not have.

## Known limits

- `SKILL.md` reads the model names for its runners and its cross-judge from
  `~/.cursor/rules/pstack-models.mdc`. The upstream `setup-pstack` skill writes
  that file, and only Cursor loads it. Without the file, the skill uses its
  default model names, which are Cursor model names, for example
  `gemini-4-neon-xhigh`. In another harness, the agent must pick the nearest
  models that it can start.
- `SKILL.md` starts its subagents with the Cursor `Task` tool and the subagent
  type `generalPurpose`. Other harnesses have other subagent tools. The
  upstream file `pstack/docs/harness/claude-code.md` maps `generalPurpose` to
  `subagent_type: "general-purpose"` in Claude Code.
- All the skills that `SKILL.md` refers to set `disable-model-invocation: true`.
  Claude Code and Codex CLI do not let the agent invoke such a skill with the
  skill tool of the harness. The agent can still read the `SKILL.md` file of
  each principle skill, in the directories next to the `arena` directory, and
  follow it. The upstream file `pstack/docs/harness/claude-code.md` uses this
  method in Claude Code. `SKILL.md` does not give these paths, so the agent
  must find them.
