# Upstream

This skill is copied from the `ding` skill of the PUA plugin by
探微安全实验室 (TanWei Security Lab).

- Repository: <https://github.com/tanweai/pua>
- Source path: `skills/ding/SKILL.md`
- Commit: `e6e6cd237ad17750d179674bff52f8184abea8fd` (2026-09-09)
- License: MIT. The license text is in `LICENSE` in this directory.
  The upstream repository has no license file; see "Changes".
- Checkout key: `UPSTREAM_TANWEAI_PUA`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `ding` to `pua-ding`: the directory name and the `name`
  field in the `SKILL.md` frontmatter. The upstream name is generic and can
  collide with another command in Antigravity, which shows skills as `/<name>`
  with no plugin prefix. The `pua-` prefix matches the names in the upstream
  `codex/` directory.
- Added `LICENSE`: the standard MIT License text with the copyright line
  "Copyright (c) 2026 探微安全实验室 (TanWei Security Lab)". The upstream repository
  has no license file at this commit or in its history. It declares MIT in the
  "License" section of `README.md`, in the `license` field of
  `.claude-plugin/plugin.json`, and in the `license` field of each `SKILL.md`.
  The author name and the year come from the `author` field of
  `.claude-plugin/plugin.json` and the date of the first upstream commit
  (2026-03-09).
- `SKILL.md`: the paths of the three files that the skill reads first are now
  `../pua/references/methodology-ding.md`,
  `../pua/references/ding-reminders.md`, and
  `../pua/references/display-protocol.md`. The upstream paths start with
  `skills/ding/` and `skills/pua/references/`, and these directories do not
  exist here. Two later mentions of `methodology-ding.md` and
  `display-protocol.md` had no directory, and now have the same paths.
- `SKILL.md`, the list of files: added a note that the `../pua/` paths are
  relative to the directory of this skill, and that they lead to
  `skills/pua/pua/`. The group folder and the skill are both named `pua`, so
  without the note an agent can look for the file one directory too high.
- Not copied: `references/methodology-ding.md` and
  `references/ding-reminders.md`. The upstream `pua` skill has identical files,
  and the copy of that skill in this repository has them.
- `SKILL.md`, the section on the default flavor: added a note that this plugin
  has no `SessionStart` hook, so a new session does not load the saved flavor on
  its own.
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

- `SessionStart` in `SKILL.md` (1): a note in the file says that this plugin has
  no hooks.
