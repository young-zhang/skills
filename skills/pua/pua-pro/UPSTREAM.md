# Upstream

This skill is copied from the `pro` skill of the PUA plugin by
探微安全实验室 (TanWei Security Lab).

- Repository: <https://github.com/tanweai/pua>
- Source path: `skills/pro/SKILL.md`
- Commit: `e6e6cd237ad17750d179674bff52f8184abea8fd` (2026-09-09)
- License: MIT. The license text is in `LICENSE` in this directory.
  The upstream repository has no license file; see "Changes".
- Checkout key: `UPSTREAM_TANWEAI_PUA`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `pro` to `pua-pro`: the directory name and the `name`
  field in the `SKILL.md` frontmatter. The upstream name is generic and can
  collide with another command in Antigravity, which shows skills as `/<name>`
  with no plugin prefix. The `pua-` prefix matches the names in the upstream
  `codex/` directory. Text in the skill body that names upstream commands, such
  as `/pua:pro`, is unchanged.
- Added `references/evolution-protocol.md`, `references/platform.md`,
  `references/flavors.md`, copied from the upstream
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
- `SKILL.md`, the section on compaction: the agent now saves and restores the
  state itself. The upstream text says that `PreCompact` and `SessionStart`
  hooks do this. This plugin has no hooks. The agent restores the state only
  when the journal is about the current task.
- `SKILL.md`, the section on the `/pua` commands: added a note that this plugin
  does not have the `/pua:kpi` and `/pua:flavor` slash commands, and that the
  agent follows `references/platform.md` instead.
- `SKILL.md` and `references/platform.md`: the text said that
  `evals/test-no-telemetry.sh` finds each telemetry function that comes back. It
  now says that this plugin does not have that script, and that the agent must
  follow the rule itself.
- The rest of the files are unchanged. The `SKILL.md` frontmatter keeps the
  upstream `license: MIT` line.
- Not copied: the upstream plugin manifests and marketplace files, the hooks in
  `hooks/`, the slash commands in `commands/`, the agents in `agents/`, the
  scripts in `scripts/`, the files for other harnesses (`codex/`, `kimi/`,
  `hermes/`, `.trae/`, `trae/`, `codebuddy/`, `chatgpt/`, `pi/`, `cursor/`,
  `kiro/`, `vscode/`), the `pua-loop` skill, which needs the upstream Stop hook
  and `scripts/setup-pua-loop.sh`, and the evals and tests. The `yz` plugin
  manifests in this repository package the skill instead.
