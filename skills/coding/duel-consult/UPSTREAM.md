# Upstream

This skill is copied from the `consult` skill of the Fusion Harness plugin by
Roman Pronskiy (<https://pronskiy.com>).

- Repository: <https://github.com/pronskiy/skills>
- Source path: `plugins/fusion-harness/skills/consult/SKILL.md`
- Commit: `4c3ee60d486e83bd14d4b12699f3c4cbe14b15bf` (2026-10-15)
- License: MIT. The upstream license text is in `LICENSE` in this directory.
- Checkout key: `UPSTREAM_PRONSKIY_SKILLS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- Added the license to the frontmatter. Changed the description to cover each
  secondary agent.
- `SKILL.md`, the frontmatter: added `argument-hint`, which shows the optional
  `--secondary <harness>` and the question, and `compatibility`, which says that
  the skill requires Python 3.9 or later and the selected CLI.
- Renamed `consult` to `duel-consult` to avoid collisions with other plugins.
- Replaced the Codex shell command with `scripts/consult.py`. It runs the
  selected CLI with read-only restrictions in a fresh temporary directory,
  checks the exit status and answer, and removes the directory. It stops the
  CLI and its child processes after 30 minutes.
- Documented the tested CLI versions and the prompt file procedure. The
  secondary runs outside the repository and can read a copy of it. The primary
  agent evaluates the answer.
- Not copied: the upstream plugin manifest
  (`plugins/fusion-harness/.claude-plugin/plugin.json`) and the Watchdog
  feature (`commands/watchdog.md`, `hooks/hooks.json`, and `scripts/`). The
  Watchdog is a Claude Code `Stop` hook, not a skill, and the `yz` plugin
  packages only skills. The `yz` plugin manifests in this repository package
  the skill instead.
