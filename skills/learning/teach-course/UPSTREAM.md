# Upstream

This skill is copied from the `teach` skill by Matt Pocock.

- Repository: <https://github.com/mattpocock/skills>
- Source path: `skills/productivity/teach/SKILL.md`
- Commit: `0cf239c83ccd814b53e8d526dd7bef0e9a49aca3` (2026-12-16)
- License: MIT. The upstream license text is in `LICENSE` in this directory.
  It is copied from `LICENSE` at the root of the upstream repository. The
  upstream skill directory has no license file.
- Checkout key: `UPSTREAM_MATTPOCOCK_SKILLS`. Set it in `.env` to the path of
  a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `teach` to `teach-course`: the directory name, the
  `name` field in `SKILL.md`, and `display_name` in `agents/openai.yaml` (now
  "Teach Course"). The name `teach` belongs to the skill in
  `skills/learning/teach/`, copied from the `pstack` plugin of
  cursor/plugins, and skill names must be unique in `skills/`.
- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`: changed "the directory `/teach` was run in" to "the directory
  `/teach-course` was run in", in the "Teaching Workspace" section, to match
  the new name. Apart from this change, the `name` field, and the `license`
  line, the file is unchanged.
