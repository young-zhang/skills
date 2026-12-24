# Upstream

This skill is copied from the `benchmark-checklist` skill of the `pstack` plugin
by Lauren Tan, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `pstack/skills/benchmark-checklist/SKILL.md`
- Commit: `3f7f415a493a0d5d42c8a178469f0146e8e7f6a1` (2026-12-24)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `pstack/LICENSE`, the license file of the `pstack` plugin. The
  upstream skill directory and the repository root have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, "Before you run anything": added the sentence "On a system without
  them, such as Windows, use its own tools to find the CPU load and the core
  count." after the sentence about `uptime` and `nproc`. Windows has neither one
  by default.
- `SKILL.md`, "Other perf material": the two items gave their advice for the
  "Perf issue" and "Hillclimb" playbooks, which are files of the `pstack` skill
  `poteto-mode`. This repository does not have that skill. The items now give
  the same advice for the baseline of a performance fix and for the harness of
  an optimization loop. The upstream text says that the frozen harness prints
  error and work counts, because the "Hillclimb" playbook tells the agent to add
  them. The second item now tells the agent to do this.
- `SKILL.md`: wrapped at 80 columns each paragraph and list item that the
  entries above add or change.
- The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the `pstack` plugin manifests (`pstack/plugin.json` and
  `pstack/.cursor-plugin/plugin.json`), `pstack/README.md`, and the other
  `pstack` skills. The `yz` plugin manifests in this repository package the
  skill instead. The upstream `SKILL.md` refers to two files of the `pstack`
  skill `poteto-mode`, `playbooks/perf-issue.md` and `playbooks/hillclimb.md`.
  This repository does not have that skill, and the change above removes both
  references.
