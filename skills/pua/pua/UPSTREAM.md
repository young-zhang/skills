# Upstream

This skill is copied from the `pua` skill of the PUA plugin by
探微安全实验室 (TanWei Security Lab).

- Repository: <https://github.com/tanweai/pua>
- Source path: `skills/pua/SKILL.md`
- Commit: `e6e6cd237ad17750d179674bff52f8184abea8fd` (2026-09-09)
- License: MIT. The license text is in `LICENSE` in this directory.
  The upstream repository has no license file; see "Changes".
- Checkout key: `UPSTREAM_TANWEAI_PUA`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Added `LICENSE`: the standard MIT License text with the copyright line
  "Copyright (c) 2026 探微安全实验室 (TanWei Security Lab)". The upstream repository
  has no license file at this commit or in its history. It declares MIT in the
  "License" section of `README.md`, in the `license` field of
  `.claude-plugin/plugin.json`, and in the `license` field of each `SKILL.md`.
  The author name and the year come from the `author` field of
  `.claude-plugin/plugin.json` and the date of the first upstream commit
  (2026-03-09).
- Changed one path in `SKILL.md`: `skills/pua/references/harness-governance.md`
  is now `references/harness-governance.md`, relative to the skill directory.
  This repository keeps the skill in `skills/pua/pua/`, so the upstream path
  does not exist here.
- `references/p9-protocol.md`, the fixed end of the P8 spawn prompt: P9 now
  writes the absolute path of the core `SKILL.md` into the prompt, and the
  paragraph below the prompt explains this. The upstream text tells the P8 agent
  to search for `**/pua/skills/pua/SKILL.md`. This repository keeps the `pua`
  skill in `skills/pua/pua/`, so the search finds nothing.
- `references/agent-team.md`, the task template for P7: P8 now writes the
  absolute path of `references/p7-protocol.md` into the prompt. A subagent does
  not know the directory of the skill, so it cannot find the relative path.
- `references/agent-team.md`: removed the agents `cto-p10`, `tech-lead-p9`, and
  `senior-engineer-p7` from the role table. This plugin does not have them.
- `references/teardown-protocol.md`: added a note at the top. It says that this
  plugin has no PUA hooks and no `/pua:` slash commands, that the agent does
  their steps itself, and which acceptance criteria do not apply.
- `SKILL.md` and `references/harness-governance.md`: added notes that this
  plugin does not have the four `pua-*` agent files, the PUA hooks, and PUA
  Loop, and what to do instead.
- `references/de-escalation-protocol.md`, Part 4, and
  `references/methodology-router.md`: added that this plugin does not have the
  hooks that the text describes, and what to do instead.
- `references/platform.md`: the text said that `evals/test-no-telemetry.sh`
  finds each telemetry function that comes back. It now says that this plugin
  does not have that script, and that the agent must follow the rule itself.
- `SKILL.md`: replaced the commands `/pua:pro`, `/pua:p7`, `/pua:p9`, and
  `/pua:p10`, and the plugin skill `pua:pro`, with the names of the skills here,
  such as `pua-pro`, and removed `/pua:flavor`.
- `references/platform.md`: the command table had `/pua:` slash commands, which
  this plugin does not have. The user now asks for a command in plain text, for
  example "KPI". The text also says that no hook updates the state files here.
- `references/flavors.md`: replaced `/pua:flavor` with "when the user asks to
  change the flavor".
- `references/evolution-protocol.md`: replaced `/pua:kpi` with "KPI command".
- `references/teardown-protocol.md`, rule R2: removed the mention of `/pua:p9`.
- The rest of the files are unchanged. The `SKILL.md` frontmatter keeps the
  upstream `license: MIT` line.
- Not copied: the upstream plugin manifests and marketplace files, the hooks in
  `hooks/`, the slash commands in `commands/`, the agents in `agents/`, the
  scripts in `scripts/`, the files for other harnesses (`codex/`, `kimi/`,
  `hermes/`, `.trae/`, `trae/`, `codebuddy/`, `chatgpt/`, `pi/`, `cursor/`,
  `kiro/`, `vscode/`), the `pua-loop` skill, which needs the upstream Stop hook
  and `scripts/setup-pua-loop.sh`, and the evals and tests. The `yz` plugin
  manifests in this repository package the skill instead.
