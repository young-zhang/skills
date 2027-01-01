# Upstream

This skill is copied from the `duel-review` skill of the Fusion Harness plugin
by Roman Pronskiy (<https://pronskiy.com>).

- Repository: <https://github.com/pronskiy/skills>
- Source path: `plugins/fusion-harness/skills/duel-review/SKILL.md`
- Commit: `4c3ee60d486e83bd14d4b12699f3c4cbe14b15bf` (2026-10-15)
- License: MIT. The upstream license text is in `LICENSE` in this directory.
- Checkout key: `UPSTREAM_PRONSKIY_SKILLS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- Added the license to the frontmatter. Changed the description to cover each
  secondary agent.
- `SKILL.md`, the frontmatter: added `argument-hint`, which shows the optional
  `--secondary <harness>` and the link, number, or branch, and `compatibility`,
  which says that the skill requires Python 3.9 or later, the selected CLI, and
  `gh` or `glab`.
- `SKILL.md`, "Review", step 2: added a paragraph that tells the primary agent
  to pass the local checkout with `--repo`, and the head commit of the change
  with `--rev`, to the script of `duel-consult`. The secondary can then read the
  code around the diff. Without a local checkout, the prompt has the callers of
  each changed function.
- The host agent chairs the review. It passes the selected secondary and a
  self-contained prompt to the read-only procedure in `duel-consult`.
- Added GitLab merge requests through `glab`. Kept GitHub support through
  `gh`. A calling skill can supply a local diff and skip remote collection.
- Replaced the Codex shell examples and summary table with instructions for
  independent reviews, up to two challenges, and a combined verdict. Removed
  the references to the upstream Watchdog.
- Not copied: the upstream plugin manifest
  (`plugins/fusion-harness/.claude-plugin/plugin.json`) and the Watchdog
  feature (`commands/watchdog.md`, `hooks/hooks.json`, and `scripts/`). The
  Watchdog is a Claude Code `Stop` hook, not a skill, and the `yz` plugin
  packages only skills. The `yz` plugin manifests in this repository package
  the skill instead.
