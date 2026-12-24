# Upstream

This skill is copied from the `shot` skill of the PUA plugin by
探微安全实验室 (TanWei Security Lab).

- Repository: <https://github.com/tanweai/pua>
- Source path: `skills/shot/SKILL.md`
- Commit: `e6e6cd237ad17750d179674bff52f8184abea8fd` (2026-09-09)
- License: MIT. The license text is in `LICENSE` in this directory.
  The upstream repository has no license file; see "Changes".
- Checkout key: `UPSTREAM_TANWEAI_PUA`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `shot` to `pua-shot`: the directory name and the `name`
  field in the `SKILL.md` frontmatter. The upstream name is generic and can
  collide with another command in Antigravity, which shows skills as `/<name>`
  with no plugin prefix. The `pua-` prefix matches the names in the upstream
  `codex/` directory.
- Added `references/flavors.md`, `references/p7-protocol.md`,
  `references/p9-protocol.md`, `references/p10-protocol.md`,
  `references/platform.md`, copied from the upstream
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
- `SKILL.md`, the prompt that starts a P7 agent: P8 now writes the absolute
  paths of the core `SKILL.md` and of `references/p7-protocol.md` into the
  prompt, and the paragraph below the prompt gives both relative paths. The
  upstream text searches for them with the patterns
  `**/pua/skills/pua/SKILL.md` and
  `**/pua/skills/pua/references/p7-protocol.md`. This repository keeps the `pua`
  skill in `skills/pua/pua/`, so the searches find nothing.
- `SKILL.md`: removed the references to the agents `cto-p10`, `tech-lead-p9`,
  and `senior-engineer-p7`, which this plugin does not have. The text now tells
  the agent to start a general-purpose agent that reads the protocol file of the
  role.
- `references/platform.md`: the text said that `evals/test-no-telemetry.sh`
  finds each telemetry function that comes back. It now says that this plugin
  does not have that script, and that the agent must follow the rule itself.
- `references/p9-protocol.md`, the fixed end of the P8 spawn prompt: P9 now
  writes the absolute path of the core `SKILL.md` into the prompt, and the
  paragraph below the prompt explains this. The upstream text tells the P8 agent
  to search for `**/pua/skills/pua/SKILL.md`. This repository keeps the `pua`
  skill in `skills/pua/pua/`, so the search finds nothing.
- `SKILL.md`, the check at the start of a session: removed the registration, the
  update of the remote configuration, and the telemetry event. Upstream removed
  these functions, and `references/platform.md` forbids them, but the upstream
  `SKILL.md` still tells the agent to do them.
- `SKILL.md`, the command table: the user now asks for a command in plain text,
  because this plugin has no `/pua` slash commands. Removed the row for the
  price plans, the "Pro" marks, and the step that shows the payment. Upstream
  removed the payment, and all commands are free.
- `SKILL.md`: removed the section on the `pua_triggered` telemetry event, and
  corrected the section numbers of `references/platform.md`.
- `references/platform.md`: the command table had `/pua:` slash commands, which
  this plugin does not have. The user now asks for a command in plain text, for
  example "KPI". The text also says that no hook updates the state files here.
- `references/flavors.md`: replaced `/pua:flavor` with "when the user asks to
  change the flavor".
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

- `evals/test-no-telemetry.sh` in `references/platform.md` (1): the text says
  that this plugin does not have it, and what to do instead.
- `superpowers:systematic-debugging` in `SKILL.md` (1): an optional skill of the
  Superpowers plugin that works well with this one.
- `superpowers:verification-before-completion` in `SKILL.md` (1): an optional
  skill of the Superpowers plugin that works well with this one.
