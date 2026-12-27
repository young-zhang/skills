# Development

This file is for people who change this repository. [AGENTS.md](../AGENTS.md)
has the rules for skills, versions, releases, and the checks before a commit.

## Test a working copy

The plugin needs no links. Every manifest uses the real `skills/` directory
through a relative path, so a plain clone works on Windows, macOS, and Linux. To
test a working copy before you push, run these commands in the shell from the
repository root:

- Claude Code: `claude --plugin-dir .` loads the working copy for that session
  only. After you edit a skill, run `/reload-plugins` in the session.
- Codex CLI: `codex plugin marketplace add .`, then
  `codex plugin add yz@young-zhang-skills`. Codex copies the plugin into its
  cache. After you edit a skill, run `codex plugin add yz@young-zhang-skills`
  again.
- Antigravity: `agy plugin install .` copies the plugin into the Antigravity
  profile. After you edit a skill, run the command again. Antigravity replaces
  the installed copy.
- Copilot CLI: `copilot --plugin-dir .` loads the working copy for that session
  only. `copilot --plugin-dir . plugin list` shows it under "External Plugins
  (via --plugin-dir)". To keep it installed instead, run
  `copilot plugin marketplace add .`, then
  `copilot plugin install yz@young-zhang-skills`. Copilot CLI does not copy a
  plugin from a local marketplace. It loads the skills from the working copy, so
  an edit takes effect in the next session.
- OpenCode: make an empty test folder outside the repository. In it, create
  `opencode.json` with `{"plugins": ["<absolute path of the working copy>"]}`.
  On Windows, write the path with `/`. Start `opencode` in the test folder.
  After you edit a skill, run `opencode service restart`.

Codex keeps one marketplace per name. If the GitHub marketplace is already
configured, run `codex plugin marketplace remove young-zhang-skills` before you
add the local path, and add the GitHub source again when you are done. Copilot
CLI also registers a marketplace by its name, so do the same with
`copilot plugin marketplace remove young-zhang-skills --force`. OpenCode loads
one plugin per ID, and uses the installed `yz` plugin in place of the working
copy. If it is installed, run
`opencode plugin remove "github:young-zhang/skills#master"` first, and add it
again when you are done.

## Use one skill outside the plugin

To use one skill outside the plugin, without the `yz` prefix, link its directory
into a harness skills directory. The examples use the Claude Code personal
skills directory. Codex CLI reads `~/.agents/skills/`. The Antigravity CLI reads
`~/.gemini/config/skills/`. Copilot CLI reads `~/.copilot/skills/` and
`~/.agents/skills/`. OpenCode reads `~/.config/opencode/skills/`. In a project,
it also reads `.opencode/skills/`, `.agents/skills/`, and `.claude/skills/`.

The source path includes the group folder, for example `skills/pua/pua-en`.
In the commands, replace `group` and `skill-name`. If a skill moves to another
group folder, remove the link and make it again with the new path.

macOS and Linux:

```sh
mkdir -p ~/.claude/skills
ln -s "$PWD/skills/group/skill-name" ~/.claude/skills/skill-name
```

Windows, in PowerShell. A directory junction needs no administrator rights and
no Developer Mode:

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.claude\skills" | Out-Null
New-Item -ItemType Junction -Path "$HOME\.claude\skills\skill-name" -Target "$PWD\skills\group\skill-name"
```

If links are not available, copy the directory instead, and copy it again after
each change. Remove the link or copy when you are done, so that the skill does
not load twice.

## Documentation

- Agent Skills specification: <https://agentskills.io/specification>
- Claude Code plugins: <https://code.claude.com/docs/en/plugins>
- Claude Code plugin install and updates:
  <https://code.claude.com/docs/en/discover-plugins>
- Claude Code plugin marketplaces:
  <https://code.claude.com/docs/en/plugin-marketplaces>
- Claude Code skills: <https://code.claude.com/docs/en/skills>
- Codex CLI plugins: <https://developers.openai.com/codex/plugins/build>
- Codex CLI skills: <https://developers.openai.com/codex/skills>
- Antigravity plugins: <https://antigravity.google/docs/plugins/>
- Antigravity plugin manifest: <https://antigravity.google/docs/build-plugins/>
- Antigravity skills: <https://antigravity.google/docs/skills/>
- Copilot CLI plugin reference:
  <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference>
- Copilot CLI plugin creation:
  <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/plugins-creating>
- Copilot CLI plugin marketplaces:
  <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/plugins-marketplace>
- Copilot CLI skills:
  <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills>
- OpenCode plugins: <https://opencode.ai/docs/plugins>
- OpenCode plugin API: <https://opencode.ai/docs/build/plugins>
- OpenCode skills: <https://opencode.ai/docs/skills>
- OpenCode global instructions: <https://opencode.ai/docs/instructions>
- OpenCode configuration: <https://opencode.ai/docs/config>
