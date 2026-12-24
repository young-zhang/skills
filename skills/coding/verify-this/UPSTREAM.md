# Upstream

This skill is copied from the `verify-this` skill of the `cursor-team-kit`
plugin by Eric Zakariasson, in the Cursor plugins repository.

- Repository: <https://github.com/cursor/plugins>
- Source path: `cursor-team-kit/skills/verify-this/SKILL.md`
- Commit: `ac52f05bf9c7b9f52c27d0955ce3b79f4ca5cd97` (2026-12-24)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `cursor-team-kit/LICENSE`, the license file of the
  `cursor-team-kit` plugin. The upstream skill directory and the repository root
  have no license file.
- Checkout key: `UPSTREAM_CURSOR_PLUGINS`. Set it in `.env` to the path of a
  local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`, "Local Surfaces": removed the references to two
  `cursor-team-kit` skills that this repository does not have: `control-cli`
  from the "CLI/TUI behavior" item, and `control-ui` from the "UI behavior"
  item. The other methods in the two items are unchanged.
- `SKILL.md`, "Verdict Rules": rewrote the `VERIFIED` and `NOT VERIFIED` items
  so that a claim of no change can be `VERIFIED`. An example is "this refactor
  keeps the output the same". The upstream text requires that baseline and
  treatment differ, and gives `NOT VERIFIED` when the behavior is unchanged.
- The rest of `SKILL.md` is unchanged.
- Not copied: the `cursor-team-kit` plugin manifest
  (`cursor-team-kit/.cursor-plugin/plugin.json`), `cursor-team-kit/README.md`,
  and the other files of the plugin. The `yz` plugin manifests in this
  repository package the skill instead. `SKILL.md` refers to no other skill.

## Known limits

`SKILL.md` puts its evidence files in `/tmp/verify-this/<claim-slug>/`. Windows
has no `/tmp` directory by default outside a POSIX shell such as Git Bash.
There, the agent must use another temporary directory.
