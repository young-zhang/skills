# Upstream

This skill is copied from the `p9` skill of the PUA plugin by
探微安全实验室 (TanWei Security Lab).

- Repository: <https://github.com/tanweai/pua>
- Source path: `skills/p9/SKILL.md`
- Commit: `e6e6cd237ad17750d179674bff52f8184abea8fd` (2026-09-09)
- License: MIT. The license text is in `LICENSE` in this directory.
  The upstream repository has no license file; see "Changes".
- Checkout key: `UPSTREAM_TANWEAI_PUA`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `p9` to `pua-p9`: the directory name and the `name`
  field in the `SKILL.md` frontmatter. The upstream name is generic and can
  collide with another command in Antigravity, which shows skills as `/<name>`
  with no plugin prefix. The `pua-` prefix matches the names in the upstream
  `codex/` directory.
- `SKILL.md`: changed `../pua/references/p9-protocol.md` and
  `../pua/references/agent-team.md` to `references/p9-protocol.md` and
  `references/agent-team.md`. The upstream path points outside the skill
  directory, and each harness installs skills in its own cache directory.
- Added `references/p9-protocol.md`, `references/agent-team.md`,
  `references/p7-protocol.md`, `references/p10-protocol.md`,
  `references/teardown-protocol.md`, copied from the upstream
  `skills/pua/references/` directory. The skill or one of these files names
  them, but the upstream skill directory does not contain them.
- Added `LICENSE`: the standard MIT License text with the copyright line
  "Copyright (c) 2026 探微安全实验室 (TanWei Security Lab)". The upstream repository
  has no license file at this commit or in its history. It declares MIT in the
  "License" section of `README.md`, in the `license` field of
  `.claude-plugin/plugin.json`, and in the `license` field of each `SKILL.md`.
  The author name and the year come from the `author` field of
  `.claude-plugin/plugin.json` and the date of the first upstream commit
  (2026-03-09).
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
  their steps itself, and which acceptance criteria do not apply. It also says
  to confirm that the changes in a worktree are accepted and merged before the
  worktree is removed, because rule R3 forces the removal.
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

## Missing references

These references have no target in this repository. None is needed, for the
reason that each item gives.

- `/pua:cancel-pua-loop` in `references/teardown-protocol.md` (1): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `/pua:off` in `references/teardown-protocol.md` (1): a part of the upstream
  plugin. A note in the file says that this plugin does not have it.
- `/pua:on` in `references/teardown-protocol.md` (1): a part of the upstream
  plugin. A note in the file says that this plugin does not have it.
- `/pua:reap-orphans` in `references/teardown-protocol.md` (5): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `/pua:team-status` in `references/teardown-protocol.md` (4): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `/pua:teardown-all` in `references/teardown-protocol.md` (3): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `PostToolUse` in `references/teardown-protocol.md` (1): a note in the file
  says that this plugin has no hooks.
- `PreCompact` in `references/teardown-protocol.md` (1): a note in the file says
  that this plugin has no hooks.
- `SessionStart` in `references/teardown-protocol.md` (2): a note in the file
  says that this plugin has no hooks.
- `Stop hook` in `references/teardown-protocol.md` (1): a note in the file says
  that this plugin has no hooks.
- `SubagentStop` in `references/teardown-protocol.md` (4): a note in the file
  says that this plugin has no hooks.
- `pua-loop-hook.sh` in `references/teardown-protocol.md` (4): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `session-restore.sh` in `references/teardown-protocol.md` (1): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `subagent-teardown.sh` in `references/teardown-protocol.md` (1): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
- `teardown-all` in `references/teardown-protocol.md` (1): a part of the
  upstream plugin. A note in the file says that this plugin does not have it.
