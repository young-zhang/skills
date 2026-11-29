# Upstream

This skill is copied from the `requirements-interview` skill by SuperCorks.

- Repository: <https://github.com/SuperCorks/agent-skills>
- Source path: `requirements-interview/SKILL.md`
- Commit: `e02a06c07c4725bc570c187ac0de35bba373d903` (2026-11-28)
- License: MIT. The upstream README states the license. The upstream
  repository has no license file.
- Checkout key: `UPSTREAM_SUPERCORKS_AGENT_SKILLS`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `requirements-interview` to `interview-me`: the
  directory name, the `name` field in `SKILL.md`, and `display_name` in
  `agents/openai.yaml` (now "Interview Me").
- `SKILL.md`: added the frontmatter line `license: MIT (see UPSTREAM.md)`.
  The rest of the file is unchanged.
