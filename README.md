# Young's Skills

- [Install](#install)
  - [Claude Code](#claude-code)
  - [Codex CLI](#codex-cli)
  - [Google Antigravity](#google-antigravity)
  - [GitHub Copilot CLI](#github-copilot-cli)
- [Update](#update)
  - [Claude Code](#update-in-claude-code)
  - [Codex CLI](#update-in-codex-cli)
  - [Antigravity](#update-in-antigravity)
  - [Copilot CLI](#update-in-copilot-cli)
- [Skills](#skills)
  - [Planning and prompts](#planning-and-prompts)
  - [Coding workflow and review](#coding-workflow-and-review)
  - [Engineering principles](#engineering-principles)
  - [Utilities and setup](#utilities-and-setup)
  - [Learning](#learning)
  - [Writing](#writing)
  - [Networking](#networking)
  - [Health and life sciences](#health-and-life-sciences)
  - [pua skills](#pua-skills)
- [Release changes](#release-changes)
- [Uninstall](#uninstall)
  - [Codex CLI](#uninstall-from-codex-cli)
  - [Antigravity](#uninstall-from-antigravity)
  - [Copilot CLI](#uninstall-from-copilot-cli)
- [Local development](#local-development)
- [Contributing](#contributing)
- [Documentation](#documentation)
- [License](#license)

A portable collection of agent skills and utilities for Claude Code, Codex CLI,
Google Antigravity, and GitHub Copilot CLI. The repository packages one plugin,
`yz`, for all four harnesses. Each skill follows the [Agent Skills
specification](https://agentskills.io/specification) and lives at
`skills/<group>/<skill-name>/SKILL.md`. A group is a folder of related skills.
The group is not part of the skill name.

The GitHub install commands below work after the repository is published at
<https://github.com/young-zhang/skills>. The invocation examples are patterns:
replace `skill-name` with the name of a skill from the list below.

## Install

| Harness     | Plugin | Marketplace          |
| ----------- | ------ | -------------------- |
| Claude Code | `yz`   | `young-zhang-skills` |
| Codex CLI   | `yz`   | `young-zhang-skills` |
| Antigravity | `yz`   | none (GitHub URL)    |
| Copilot CLI | `yz`   | `young-zhang-skills` |

Versions use the form `yy.ddd.n`. See
[AGENTS.md](AGENTS.md#versions-and-releases) for the rule.

### Claude Code

Type these commands in a Claude Code session, not in the shell:

```text
/plugin marketplace add young-zhang/skills
```

```text
/plugin install yz@young-zhang-skills
```

Run `/reload-plugins` or start a new session. Then invoke a skill with its
plugin prefix:

```text
/yz:skill-name
```

Claude Code also loads a skill on its own when a request matches the skill
description.

### Codex CLI

Run these commands in the shell:

```sh
codex plugin marketplace add young-zhang/skills
```

```sh
codex plugin add yz@young-zhang-skills
```

Start a new Codex session. To find a bundled skill, type `/skills` to list the
available skills, or type `$` to open the skill picker. Plugin skills show
with the plugin prefix, as `yz:skill-name`.

### Google Antigravity

Run this command in the shell:

```sh
agy plugin install https://github.com/young-zhang/skills
```

Start a new conversation. Then invoke a skill by its name, with no plugin
prefix:

```text
/skill-name
```

Antigravity also loads a skill on its own when a request matches the skill
description. Run `agy plugin list` to see the installed plugins.

### GitHub Copilot CLI

Copilot CLI has no manifest of its own in this repository. It reads the Claude
Code files `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`.
Run these commands in the shell:

```sh
copilot plugin marketplace add young-zhang/skills
```

```sh
copilot plugin install yz@young-zhang-skills
```

Inside a session, `/plugin marketplace add young-zhang/skills` and
`/plugin install yz@young-zhang-skills` do the same. Start a new session. Then
invoke a skill with its plugin prefix:

```text
/yz:skill-name
```

Slash commands run only in an interactive session. `copilot -p` passes
`/yz:skill-name` to the model as plain text and does not load the skill. Type
`/skills list` in a session, or run `copilot skill list` in the shell, to see
the loaded skills. Run `copilot plugin list` to see the installed plugins.

`copilot plugin install young-zhang/skills` also installs the plugin, without
a marketplace. Copilot CLI marks this direct install as deprecated, so use the
marketplace commands above.

## Update

Run these steps on each machine that has the plugin installed, after you push
a new version.

### Update in Claude Code

Claude Code does not update third-party marketplaces automatically by
default. Run these commands in the shell:

```sh
claude plugin marketplace update young-zhang-skills
```

```sh
claude plugin update yz@young-zhang-skills
```

```sh
claude --model sonnet "/yz:update-global all"
```

The first command refreshes the marketplace listing. The second command
installs the new version. The third command starts a new session that runs
`/yz:update-global all`, which copies the new preferences file into the
global instructions of each of the four harnesses that is installed: Claude
Code, Codex CLI, Antigravity, and Copilot CLI. The skill skips every harness
whose home folder does not exist. The default home folders are `~/.claude`,
`~/.codex`, `~/.gemini`, and `~/.copilot`. To change only Claude Code, leave
out `all`. Exit that session when the skill finishes, and start a new one,
because Claude Code reads the global instructions only when a session
starts. An open Codex CLI or Copilot CLI session also needs a restart. In a
session that was open before the update, run `/reload-plugins` to load the
new version of the skills. To enable automatic updates for this marketplace,
open `/plugin` in a session, go to the Marketplaces tab, and enable
auto-update.

### Update in Codex CLI

Run these commands in the shell:

```sh
codex plugin marketplace upgrade young-zhang-skills
```

```sh
codex '$yz:update-global'
```

The first command fetches the latest marketplace snapshot from GitHub and
refreshes the installed plugin from it. The second command starts a new
session that runs `$yz:update-global`, which copies the new preferences into
the global instructions. The single quotes stop the shell from expanding
`$yz`. Exit that session when the skill finishes, and start a new one. If a
skill still shows its old text, copy the plugin again, then run the second
command again:

```sh
codex plugin add yz@young-zhang-skills
```

`upgrade` works only for a marketplace added from GitHub. For a marketplace
added from a local path, run `codex plugin add yz@young-zhang-skills` instead.
Run `codex plugin list` to confirm the new version.

### Update in Antigravity

Antigravity has no update command for a plugin installed from a GitHub URL.
Run the install command again in the shell. Antigravity replaces the
installed copy. Then run the skill in a new conversation:

```sh
agy plugin install https://github.com/young-zhang/skills
```

```sh
agy -i "/update-global"
```

The second command starts a new conversation that runs `/update-global`,
which copies the new preferences file into the global instructions.
Antigravity reads its rules again before each turn, so the conversation needs
no restart.

Run `agy plugin list` to confirm the new version.

### Update in Copilot CLI

Run these commands in the shell:

```sh
copilot plugin marketplace update young-zhang-skills
```

```sh
copilot plugin update yz@young-zhang-skills
```

```sh
copilot -i "/yz:update-global"
```

The first command refreshes the marketplace listing. The second command
installs the new version. The third command starts a new interactive session
that runs `/yz:update-global`, which copies the new preferences into the
global instructions. Exit that session when the skill finishes, and start a
new one. `copilot plugin update --all` updates every
installed plugin. In a session, the `/plugin` dashboard marks a plugin that has
a newer version and offers an **Update** action. Run `copilot plugin list` to
confirm the new version.

Copilot CLI updates only its built-in `awesome-copilot` marketplace
automatically. To update this marketplace at the start of each session, set
`autoUpdate: true` on its entry in `extraKnownMarketplaces` in your Copilot
CLI user settings (`~/.copilot/settings.json`).

## Skills

The tables group the skills by purpose. Each table is one group folder in
`skills/`, and the line below the heading gives the folder. Each table lists its
skills in alphabetical order. A skill whose line ends with "Runs only when you
invoke it." does not start on its own. You must invoke it by name.

### Planning and prompts

These skills are in `skills/planning/`.

| Skill             | What it does                                                             | Source                                                                            | License |
| ----------------- | ------------------------------------------------------------------------ | --------------------------------------------------------------------------------- | ------- |
| `duel-plan`       | Claude and the Codex CLI each plan a change, debate, and merge plans.    | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)             | MIT     |
| `interview-me`    | Asks focused questions to clarify an unclear goal, scope, or constraint. | SuperCorks, [SuperCorks/agent-skills](https://github.com/SuperCorks/agent-skills) | MIT     |
| `problem-solving` | Runs 2 to 4 thinking frameworks in parallel and gives a decision brief.  | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)          | MIT     |
| `reprompt`        | Rewrites a prompt to be more ambitious. Runs only when you invoke it.    | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)             | MIT     |

### Coding workflow and review

These skills are in `skills/coding/`.

| Skill             | What it does                                                                  | Source                                                                                | License |
| ----------------- | ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ------- |
| `arena`           | Runs several agents on one task, then merges. Runs only when you invoke it.   | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       | MIT     |
| `blast-radius`    | Finds what a change can break outside its diff. Runs only when you invoke it. | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       | MIT     |
| `codex-consult`   | Asks the Codex CLI for a read-only second opinion on one question.            | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)                 | MIT     |
| `commit-often`    | Does a task as small commits that Codex checks. Runs only when you invoke it. | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              | MIT     |
| `duel-review`     | Claude and the Codex CLI each review a PR or GitLab MR, then debate.          | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)                 | MIT     |
| `how`             | Explains how a part of the codebase works. Runs only when you invoke it.      | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       | MIT     |
| `pony-review`     | Reviews a change with `ponytail-review`, then `duel-review`, and fixes.       | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              | MIT     |
| `ponytail`        | Makes the agent write the smallest change that fully solves the task.         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT     |
| `ponytail-audit`  | Reviews a whole repository for the same problems as `ponytail-review`.        | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT     |
| `ponytail-debt`   | Lists every `shortcut:` comment as a ledger of deferred work.                 | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT     |
| `ponytail-gain`   | Shows the savings that the upstream ponytail benchmark measured.              | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT     |
| `ponytail-help`   | Shows a quick reference for the ponytail skills and levels.                   | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT     |
| `ponytail-review` | Reviews a change for bugs, security, load, tests, speed, and extra code.      | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT     |
| `rebase`          | Rebases the branch on the default branch of origin and resolves conflicts.    | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              | MIT     |
| `why`             | Explains design choices from commits and PRs. Runs only when you invoke it.   | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       | MIT     |

### Engineering principles

These skills are in `skills/principles/`.

| Skill                                                | What it does                                                                             | Source                                                          | License |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------- | --------------------------------------------------------------- | ------- |
| `principle-laziness-protocol`                        | Prefers the smallest change and deletion over new layers. Runs only when you invoke it.  | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins) | MIT     |
| `principle-prove-it-works`                           | Verifies the real result before saying a task is done. Runs only when you invoke it.     | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins) | MIT     |
| `principle-redesign-from-first-principles`           | Redesigns for a new requirement instead of adding it on. Runs only when you invoke it.   | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins) | MIT     |
| `principle-separate-before-serializing-shared-state` | Gives each concurrent writer its own state before locking. Runs only when you invoke it. | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins) | MIT     |

### Utilities and setup

These skills are in `skills/utilities/`.

| Skill              | What it does                                                                  | Source                                                                            | License |
| ------------------ | ----------------------------------------------------------------------------- | --------------------------------------------------------------------------------- | ------- |
| `discover-api`     | Finds the request behind a web page and checks it outside the browser.        | stafawashere, [stafawashere/webapp-re](https://github.com/stafawashere/webapp-re) | MIT     |
| `find-python`      | Finds uv or Python on the system to run a Python script.                      | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)          | MIT     |
| `reflow`           | Reflows Markdown prose to 80 columns and aligns Markdown tables.              | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)          | MIT     |
| `setup-playwright` | Sets up Playwright MCP in Claude Code or Codex CLI to use your normal Chrome. | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)          | MIT     |
| `update-global`    | Adds the yz preferences to installed harnesses. Runs only when you invoke it. | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)          | MIT     |

### Learning

These skills are in `skills/learning/`.

| Skill            | What it does                                                            | Source                                                                             | License |
| ---------------- | ----------------------------------------------------------------------- | ---------------------------------------------------------------------------------- | ------- |
| `socratic-tutor` | Teaches a topic by asking questions, with a skill map and a final test. | Jane Street, [janestreet/agent_skills](https://github.com/janestreet/agent_skills) | MIT     |
| `teach`          | Explains a change or subsystem plainly. Runs only when you invoke it.   | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                    | MIT     |

### Writing

These skills are in `skills/writing/`.

| Skill               | What it does                                                                          | Source                                                          | License |
| ------------------- | ------------------------------------------------------------------------------------- | --------------------------------------------------------------- | ------- |
| `technical-writing` | Gives writing rules for docs, PRs, and commit messages. Runs only when you invoke it. | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins) | MIT     |
| `unslop`            | Removes AI writing patterns from text. Runs only when you invoke it.                  | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins) | MIT     |

### Networking

These skills are in `skills/networking/`.

| Skill       | What it does                                                                   | Source                                                                               | License      |
| ----------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------ | ------------ |
| `tailscale` | Helps install, configure, and troubleshoot Tailscale and its related products. | Tailscale, [tailscale/tailscale-skill](https://github.com/tailscale/tailscale-skill) | BSD-3-Clause |

### Health and life sciences

These skills are in `skills/health-science/`.

| Skill                   | What it does                                                                                                                                           | Source                                                                   | License |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------ | ------- |
| `health-science-lookup` | Looks up records on eight public servers: NPI Registry, CMS Coverage, ClinicalTrials.gov, PubMed, bioRxiv and medRxiv, ChEMBL, Open Targets, and Arca. | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills) | MIT     |
| `icd10-lookup`          | Looks up, validates, and searches U.S. ICD-10-CM and ICD-10-PCS codes.                                                                                 | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills) | MIT     |

### pua skills

These skills are in `skills/pua/`. Source: TanWei Security Lab,
[tanweai/pua](https://github.com/tanweai/pua). License: MIT.

| Skill      | What it does                                                            |
| ---------- | ----------------------------------------------------------------------- |
| `pua`      | Pushes the agent to retry, change approach, and prove work with output. |
| `pua-ding` | Gives Ding-style workplace and delivery-process reminders.              |
| `pua-en`   | English version of `pua`.                                               |
| `pua-ja`   | Japanese version of `pua`.                                              |
| `pua-mama` | Same rules as `pua`, in the voice of a nagging Chinese mother.          |
| `pua-p7`   | Senior-engineer mode: plan, code, then a three-question self-review.    |
| `pua-p9`   | Tech-lead mode: writes task prompts for parallel agents, not code.      |
| `pua-p10`  | CTO mode: sets strategic direction and designs the agent team.          |
| `pua-pro`  | Adds local progress notes, state recovery, and flavors to `pua`.        |
| `pua-shot` | A compact all-in-one `pua` reference to give to subagents.              |
| `pua-yes`  | Same rules as `pua`, in an encouraging voice instead of pressure.       |

A skill copied from another project records its source and changes in
`UPSTREAM.md` in its own directory.

## Release changes

1. Change or add skills under `skills/`.
2. Set the next `yy.ddd.n` version in all three manifests in the same commit:
   `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, and
   `.antigravity-plugin/plugin.json`. Claude Code keeps every user on the
   cached copy until this string changes, even after new commits. Copilot CLI
   reads the version in `.claude-plugin/plugin.json`.
3. Run the checks in [AGENTS.md](AGENTS.md#checks-before-a-commit).
4. Commit and push to the default branch on GitHub.

## Uninstall

### Uninstall from Codex CLI

Run these commands in the shell, in this order:

```sh
codex plugin remove yz@young-zhang-skills
codex plugin marketplace remove young-zhang-skills
```

The first command uninstalls the plugin and deletes its cached copy. The
second command removes the marketplace. Removing only the marketplace leaves
the `yz` plugin entry in `~/.codex/config.toml` and its copy in
`~/.codex/plugins/cache/`. Run `codex plugin marketplace list` to check what
is still configured.

### Uninstall from Antigravity

Run this command in the shell:

```sh
agy plugin uninstall yz
```

The command removes the plugin and its copy in `~/.gemini/config/plugins/yz/`.
Antigravity has no marketplace entry to remove for a plugin installed from a
GitHub URL. Run `agy plugin list` to confirm that `yz` is gone.

### Uninstall from Copilot CLI

Run these commands in the shell, in this order:

```sh
copilot plugin uninstall yz@young-zhang-skills
copilot plugin marketplace remove young-zhang-skills
```

The first command uninstalls the plugin and its skills. The second command
removes the marketplace. Copilot CLI refuses to remove a marketplace while a
plugin from it is still installed. `copilot plugin marketplace remove
young-zhang-skills --force` removes the marketplace and uninstalls its plugins
in one step. To turn the plugin off without removing it, run
`copilot plugin disable yz@young-zhang-skills`.

## Local development

The plugin needs no links. Every manifest uses the real `skills/` directory
through a relative path, so a plain clone works on Windows, macOS, and Linux.
To test a working copy before you push, run these commands in the shell from
the repository root:

- Claude Code: `claude --plugin-dir .` loads the working copy for that session
  only. After you edit a skill, run `/reload-plugins` in the session.
- Codex CLI: `codex plugin marketplace add .`, then
  `codex plugin add yz@young-zhang-skills`. Codex copies the plugin into its
  cache. After you edit a skill, run `codex plugin add yz@young-zhang-skills`
  again.
- Antigravity: `agy plugin install .` copies the plugin into the Antigravity
  profile. After you edit a skill, run the command again. Antigravity replaces
  the installed copy.
- Copilot CLI: `copilot --plugin-dir .` loads the working copy for that
  session only. `copilot --plugin-dir . plugin list` shows it under "External
  Plugins (via --plugin-dir)". To keep it installed instead, run
  `copilot plugin marketplace add .`, then
  `copilot plugin install yz@young-zhang-skills`. Copilot CLI does not copy a
  plugin from a local marketplace. It loads the skills from the working copy,
  so an edit takes effect in the next session.

Codex keeps one marketplace per name. If the GitHub marketplace is already
configured, run `codex plugin marketplace remove young-zhang-skills` before
you add the local path, and add the GitHub source again when you are done.
Copilot CLI also registers a marketplace by its name, so do the same with
`copilot plugin marketplace remove young-zhang-skills --force`.

To use one skill outside the plugin, without the `yz` prefix, link its directory
into a harness skills directory. The examples use the Claude Code personal
skills directory. Codex CLI reads `~/.agents/skills/`. The Antigravity CLI reads
`~/.gemini/config/skills/`. Copilot CLI reads `~/.copilot/skills/` and
`~/.agents/skills/`. The source path has the group folder of the skill in it,
for example `skills/pua/pua-en`. In the commands, replace `group` and
`skill-name`. If a link stops working because the skill is in another group
folder now, remove the link and make it again with the new path.

macOS and Linux:

```sh
mkdir -p ~/.claude/skills
ln -s "$PWD/skills/group/skill-name" ~/.claude/skills/skill-name
```

Windows, in PowerShell. A directory junction needs no administrator rights
and no Developer Mode:

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.claude\skills" | Out-Null
New-Item -ItemType Junction -Path "$HOME\.claude\skills\skill-name" -Target "$PWD\skills\group\skill-name"
```

If links are not available, copy the directory instead, and copy it again
after each change. Remove the link or copy when you are done, so that the
skill does not load twice.

## Contributing

Read [AGENTS.md](AGENTS.md) before you add a skill. It covers where skills
live, portable skill names, supporting files, and attribution for adapted
third-party skills.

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

## License

The [MIT License](LICENSE) covers the original work in this repository. A
third-party skill is governed by its upstream license, not by the MIT
License. The `UPSTREAM.md` file in the directory of the skill under `skills/`
records that license, and the directory holds the upstream license text when
the upstream project has a license file. If the upstream project has no
license, this repository treats the skill as if its license were MIT. That is
an assumption of this repository, not a grant from the upstream author.
