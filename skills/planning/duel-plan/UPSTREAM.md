# Upstream

This skill is copied from the `duel-plan` skill of the Fusion Harness plugin
by Roman Pronskiy (<https://pronskiy.com>).

- Repository: <https://github.com/pronskiy/skills>
- Source path: `plugins/fusion-harness/skills/duel-plan/SKILL.md`
- Commit: `4c3ee60d486e83bd14d4b12699f3c4cbe14b15bf` (2026-10-15)
- License: MIT. The upstream license text is in `LICENSE` in this directory.
- Checkout key: `UPSTREAM_PRONSKIY_SKILLS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- Added the license to the frontmatter. Changed the description to cover each
  secondary agent.
- `SKILL.md`, the frontmatter: added `argument-hint`, which shows the optional
  `--secondary <harness>` and the task, and `compatibility`, which says that the
  skill requires Python 3.9 or later and the selected CLI.
- `SKILL.md`, the introduction: added "Do steps 1 to 4 before you turn on plan
  mode." The two agents then finish the drafts and the debate first, and plan
  mode only presents the finished plan.
- The host agent chairs the debate. It passes the selected secondary and a
  self-contained prompt to the read-only procedure in `duel-consult`.
- Replaced the Codex shell examples and summary table with the steps for
  independent plans, up to two debate rounds, and user approval. Updated
  the reference for a single opinion to `duel-consult`.
- Not copied: the upstream plugin manifest
  (`plugins/fusion-harness/.claude-plugin/plugin.json`) and the Watchdog
  feature (`commands/watchdog.md`, `hooks/hooks.json`, and `scripts/`). The
  Watchdog is a Claude Code `Stop` hook, not a skill, and the `yz` plugin
  packages only skills. The `yz` plugin manifests in this repository package
  the skill instead.
