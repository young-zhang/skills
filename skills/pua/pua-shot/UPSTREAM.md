# Upstream

This skill is copied from the `shot` skill of the PUA plugin by
探微安全实验室 (TanWei Security Lab).

- Repository: <https://github.com/tanweai/pua>
- Source path: `skills/shot/SKILL.md`
- Commit: `e6e6cd237ad17750d179674bff52f8184abea8fd` (2026-09-09)
- License: MIT. The license text is in `LICENSE` in this directory.
  The upstream repository has no license file; see "Changes".
- Checkout key: `UPSTREAM_TANWEAI_PUA`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `shot` to `pua-shot`: the directory name and the `name`
  field in the `SKILL.md` frontmatter. The upstream name is generic and can
  collide with another command in Antigravity, which shows skills as `/<name>`
  with no plugin prefix. The `pua-` prefix matches the names in the upstream
  `codex/` directory.
- `SKILL.md`: changed each path that starts with `references/` to
  `../pua/references/`. The files are in the `pua` skill, and the upstream paths
  do not resolve from the directory of this skill.
- `SKILL.md`, the section on roles: added a note that the `../pua/` paths are
  relative to the directory of this skill, and that they lead to
  `skills/pua/pua/`. The group folder and the skill are both named `pua`, so
  without the note an agent can look for the file one directory too high.
- Added `LICENSE`: the standard MIT License text with the copyright line
  "Copyright (c) 2026 探微安全实验室 (TanWei Security Lab)". The upstream repository
  has no license file at this commit or in its history. It declares MIT in the
  "License" section of `README.md`, in the `license` field of
  `.claude-plugin/plugin.json`, and in the `license` field of each `SKILL.md`.
  The author name and the year come from the `author` field of
  `.claude-plugin/plugin.json` and the date of the first upstream commit
  (2026-03-09).
- `SKILL.md`, the prompt that starts a P7 agent: P8 now writes the absolute
  paths of the core `SKILL.md` and of `../pua/references/p7-protocol.md` into
  the prompt, and the paragraph below the prompt gives both relative paths. The
  upstream text searches for them with the patterns
  `**/pua/skills/pua/SKILL.md` and
  `**/pua/skills/pua/references/p7-protocol.md`. This repository keeps the `pua`
  skill in `skills/pua/pua/`, so the searches find nothing.
- `SKILL.md`: removed the references to the agents `cto-p10`, `tech-lead-p9`,
  and `senior-engineer-p7`, which this plugin does not have. The text now tells
  the agent to start a general-purpose agent that reads the protocol file of the
  role.
- `SKILL.md`, the check at the start of a session: removed the registration, the
  update of the remote configuration, and the telemetry event. Upstream removed
  these functions, and `../pua/references/platform.md` forbids them, but the
  upstream `SKILL.md` still tells the agent to do them.
- `SKILL.md`, the command table: the user now asks for a command in plain text,
  because this plugin has no `/pua` slash commands. Removed the row for the
  price plans, the "Pro" marks, and the step that shows the payment. Upstream
  removed the payment, and all commands are free.
- `SKILL.md`: removed the section on the `pua_triggered` telemetry event, and
  corrected the section numbers of `../pua/references/platform.md`.
- Moved the style guide and selection rules to
  `references/styles.md` to keep the skill below 24,000 bytes in Antigravity.
  The agent must read this file before it starts the task.
- Added instructions for hosts without Claude Code tools, including hosts
  without subagents. Replaced the tool names in the team examples.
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

- `superpowers:systematic-debugging` in `SKILL.md` (1): an optional skill of the
  Superpowers plugin that works well with this one.
- `superpowers:verification-before-completion` in `SKILL.md` (1): an optional
  skill of the Superpowers plugin that works well with this one.
