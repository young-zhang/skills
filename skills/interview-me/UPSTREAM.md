# Upstream

This skill is copied from the `requirements-interview` skill by SuperCorks.

- Repository: <https://github.com/SuperCorks/agent-skills>
- Source path: `requirements-interview/SKILL.md`
- Commit: `cabd3e8648e3230eedb0a4a1f1f6d0a93d6f3e44` (2026-12-08)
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
- `references/context-sweep.md`: removed the references to five skills of the
  upstream repository that this repository does not have. Each step keeps
  the sources that it tells the agent to read. Item 2 refers to the tracker
  of the user in place of Kernel.
  - "Sources, in order", item 1: removed "(`slack-reader` returns it)".
  - "Sources, in order", item 2: replaced "For a Kernel task: description,
    decisions, notes, attachments, the organization's and project's
    Resources, and people's contact preferences (`kernel`). The same for
    Linear or Asana." with "Read the task in the tracker that the user works
    with, such as Linear or Asana: description, decisions, notes,
    attachments, the resources of its organization and project, and people's
    contact preferences." Kernel is a task tracker. The upstream `kernel`
    skill reads and manages its tasks.
  - "Sources, in order", item 4: removed "(`agent-thread-reader`)".
  - "Sources, in order", item 6: removed "(`frontend-design`)".
  - "Confirm before building", last paragraph: removed
    "(for example `full-send`)".
  - The rest of the file is unchanged.
