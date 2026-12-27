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

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, the introduction: added a paragraph and a list that give the paths
  of the four principle skills. The agent cannot start these skills with the
  skill tool of Claude Code, because they set `disable-model-invocation`, or of
  Codex CLI, because their `agents/openai.yaml` files set
  `allow_implicit_invocation` to `false`. The agent must read the files.
- `SKILL.md`, Phase A, step 3, and Phase C: removed the text that only applies
  to Cursor, because this repository does not support Cursor. That text read the
  models from `~/.cursor/rules/pstack-models.mdc`, a file that the upstream
  `setup-pstack` skill writes, and it gave Cursor model names and rules for
  them. The skill now gives its default models by product name and effort level.
- `SKILL.md`, Phase A, step 3, and Phase C: changed the default Claude Opus
  model from `claude-opus-5-5-high-fast` (Opus 5.5, high effort, fast mode) to
  Claude Opus 5.6 at high effort, without fast mode. The other default models
  are the same as upstream.
- `SKILL.md`, Phase A, step 3, and Phase C: added the Codex CLI as a fallback
  when no Gemini model can start. The subagent tool of Claude Code starts only
  Claude models, so without the fallback the skill has no judge from another
  vendor there. A parent that is an OpenAI model does not use Codex as the
  judge, because the judge must be from another vendor. The prompt goes to Codex
  as a file on standard input. In shell quotes, the shell could run a part of
  the prompt outside the Codex sandbox. The commands work in a POSIX shell and
  in PowerShell 7. Windows PowerShell 5.1 replaces each non-ASCII character of
  the prompt with a question mark.
- `SKILL.md`, Phase A, step 3: added that one model runs twice when no other
  model starts, so that the skill keeps its minimum of two runners.
- `SKILL.md`, Phase A, step 3: removed the last sentence, "Pick each subagent's
  reasoning level per the Subagents section of the **poteto-mode** skill." This
  repository does not have `poteto-mode`. It has 41 files and 4,681 lines, and
  it refers to about 30 other `pstack` skills that this repository does not
  have. Each default model already has an effort level.
- `SKILL.md`, Phase A, step 3: added a paragraph for OpenCode. The default
  runners are different models, but the `subagent` tool of OpenCode tells the
  agent not to set a model unless the user asks for one. An agent that follows
  this rule runs every candidate on the same model. So the agent must ask the
  user to confirm the models first. The `interrogate` skill also runs this step,
  and it has no judge.
- `SKILL.md`, Phase B: the agent sets `run_in_background: true` only when the
  tool supports it. This parameter is for the subagent tool of Claude Code, and
  another harness can reject a tool call that has an unknown parameter. The
  paragraph is wrapped at 80 columns.
- Removed the slash command from the description. In Phase A, step 4, use a
  unique temporary directory on Windows and POSIX systems when worktrees
  are unavailable. Remove it after verification.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. `SKILL.md` refers to these `pstack` skills:
  `principle-separate-before-serializing-shared-state`,
  `principle-laziness-protocol` (as "the Laziness Protocol"),
  `principle-redesign-from-first-principles`, and `principle-prove-it-works`.
  These are in the directories of the same names in `skills/principles/`. The
  upstream `SKILL.md` also refers to `poteto-mode`, and it reads the file that
  `setup-pstack` writes. This repository has neither skill. The changes above
  remove both references.

## Known limits

- The Codex fallback needs the `codex` CLI, installed and logged in. Without it,
  in a harness that cannot start Gemini models, the skill drops that runner and
  can skip the cross-judge, and says so.
