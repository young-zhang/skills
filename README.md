# Young's Skills

[Install](#install) | [Update](#update) | [Skills](#skills) |
[Uninstall](#uninstall) | [Contributing](#contributing) | [License](#license)

A portable collection of agent skills and utilities for Claude Code, Codex CLI,
Google Antigravity, and GitHub Copilot CLI. The repository packages one plugin,
`yz`, for all four harnesses. Each skill follows the [Agent Skills
specification](https://agentskills.io/specification) and lives at
`skills/<group>/<skill-name>/SKILL.md`. A group is a folder of related skills.
The group is not part of the skill name.

The invocation examples below are patterns: replace `skill-name` with the name
of a skill from the [Skills](#skills) table.

## Install

The plugin is `yz` in every harness. The marketplace is `young-zhang-skills` in
Claude Code, Codex CLI, and Copilot CLI. Antigravity has no marketplace. It
installs the plugin from the GitHub URL.

### Claude Code

Run these commands in the shell:

```sh
claude plugin marketplace add young-zhang/skills
claude plugin install yz@young-zhang-skills
```

Inside a session, `/plugin marketplace add young-zhang/skills` and
`/plugin install yz@young-zhang-skills` do the same. Start a new session, or
run `/reload-plugins` in a session that was open before the install. Then
invoke a skill with its plugin prefix:

```text
/yz:skill-name
```

Claude Code also loads a skill on its own when a request matches the skill
description.

### Codex CLI

Run these commands in the shell:

```sh
codex plugin marketplace add young-zhang/skills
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

Run these commands in the shell:

```sh
copilot plugin marketplace add young-zhang/skills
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

The table lists every skill in alphabetical order. The `Group` column gives the
folder of the skill in `skills/`. A skill whose line ends with "Runs only when
you invoke it." does not start on its own. You must invoke it by name.

Every skill has the MIT license, except `tailscale`, which has the BSD-3-Clause
license. A skill copied from another project records its source, its license,
and its changes in `UPSTREAM.md` in its own directory.

| Skill                                                | What it does                                                                             | Group            | Source                                                                                |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------- | ---------------- | ------------------------------------------------------------------------------------- |
| `arena`                                              | Runs several agents on one task, then merges. Runs only when you invoke it.              | `coding`         | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `blast-radius`                                       | Finds what a change can break outside its diff. Runs only when you invoke it.            | `coding`         | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `codex-consult`                                      | Asks the Codex CLI for a read-only second opinion on one question.                       | `coding`         | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)                 |
| `commit-often`                                       | Does a task as small commits that Codex checks. Runs only when you invoke it.            | `coding`         | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `discover-api`                                       | Finds the request behind a web page and checks it outside the browser.                   | `utilities`      | stafawashere, [stafawashere/webapp-re](https://github.com/stafawashere/webapp-re)     |
| `duel-plan`                                          | Claude and the Codex CLI each plan a change, debate, and merge plans.                    | `planning`       | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)                 |
| `duel-review`                                        | Claude and the Codex CLI each review a PR or GitLab MR, then debate.                     | `coding`         | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)                 |
| `find-python`                                        | Finds uv or Python on the system to run a Python script.                                 | `utilities`      | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `health-science-lookup`                              | Looks up health and life science records on eight public servers, such as PubMed.        | `health-science` | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `how`                                                | Explains how a part of the codebase works. Runs only when you invoke it.                 | `coding`         | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `icd10-lookup`                                       | Looks up, validates, and searches U.S. ICD-10-CM and ICD-10-PCS codes.                   | `health-science` | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `interview-me`                                       | Asks focused questions to clarify an unclear goal, scope, or constraint.                 | `planning`       | SuperCorks, [SuperCorks/agent-skills](https://github.com/SuperCorks/agent-skills)     |
| `pony-review`                                        | Reviews a change with `ponytail-review`, then `duel-review`, and fixes.                  | `coding`         | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `ponytail`                                           | Makes the agent write the smallest change that fully solves the task.                    | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `ponytail-audit`                                     | Reviews a whole repository for the same problems as `ponytail-review`.                   | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `ponytail-debt`                                      | Lists every `shortcut:` comment as a ledger of deferred work.                            | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `ponytail-gain`                                      | Shows the savings that the upstream ponytail benchmark measured.                         | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `ponytail-help`                                      | Shows a quick reference for the ponytail skills and levels.                              | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `ponytail-review`                                    | Reviews a change for bugs, security, load, tests, speed, and extra code.                 | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `ponytail-task-to-pr`                                | Takes a task to a reviewed GitHub PR or GitLab MR. Runs only when you invoke it.         | `coding`         | DietrichGebert, [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) |
| `principle-laziness-protocol`                        | Prefers the smallest change and deletion over new layers. Runs only when you invoke it.  | `principles`     | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `principle-prove-it-works`                           | Verifies the real result before saying a task is done. Runs only when you invoke it.     | `principles`     | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `principle-redesign-from-first-principles`           | Redesigns for a new requirement instead of adding it on. Runs only when you invoke it.   | `principles`     | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `principle-separate-before-serializing-shared-state` | Gives each concurrent writer its own state before locking. Runs only when you invoke it. | `principles`     | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `problem-solving`                                    | Runs 2 to 4 thinking frameworks in parallel and gives a decision brief.                  | `planning`       | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `pua`                                                | Pushes the agent to retry, change approach, and prove work with output.                  | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-ding`                                           | Gives Ding-style workplace and delivery-process reminders.                               | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-en`                                             | English version of `pua`.                                                                | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-ja`                                             | Japanese version of `pua`.                                                               | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-mama`                                           | Same rules as `pua`, in the voice of a nagging Chinese mother.                           | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-p7`                                             | Senior-engineer mode: plan, code, then a three-question self-review.                     | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-p9`                                             | Tech-lead mode: writes task prompts for parallel agents, not code.                       | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-p10`                                            | CTO mode: sets strategic direction and designs the agent team.                           | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-pro`                                            | Adds local progress notes, state recovery, and flavors to `pua`.                         | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-shot`                                           | A compact all-in-one `pua` reference to give to subagents.                               | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `pua-yes`                                            | Same rules as `pua`, in an encouraging voice instead of pressure.                        | `pua`            | TanWei Security Lab, [tanweai/pua](https://github.com/tanweai/pua)                    |
| `rebase`                                             | Rebases the branch on the default branch of origin and resolves conflicts.               | `coding`         | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `reflow`                                             | Reflows Markdown prose to 80 columns and aligns Markdown tables.                         | `utilities`      | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `reprompt`                                           | Rewrites a prompt to be more ambitious. Runs only when you invoke it.                    | `planning`       | Roman Pronskiy, [pronskiy/skills](https://github.com/pronskiy/skills)                 |
| `setup-playwright`                                   | Sets up Playwright MCP in Claude Code or Codex CLI to use your normal Chrome.            | `utilities`      | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `socratic-tutor`                                     | Teaches a topic by asking questions, with a skill map and a final test.                  | `learning`       | Jane Street, [janestreet/agent_skills](https://github.com/janestreet/agent_skills)    |
| `tailscale`                                          | Helps install, configure, and troubleshoot Tailscale and its related products.           | `networking`     | Tailscale, [tailscale/tailscale-skill](https://github.com/tailscale/tailscale-skill)  |
| `teach`                                              | Explains a change or subsystem plainly. Runs only when you invoke it.                    | `learning`       | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `teach-course`                                       | Builds a course of lessons in the current directory. Runs only when you invoke it.       | `learning`       | Matt Pocock, [mattpocock/skills](https://github.com/mattpocock/skills)                |
| `technical-writing`                                  | Gives writing rules for docs, PRs, and commit messages. Runs only when you invoke it.    | `writing`        | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `unslop`                                             | Removes AI writing patterns from text. Runs only when you invoke it.                     | `writing`        | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |
| `update-global`                                      | Adds the yz preferences to installed harnesses. Runs only when you invoke it.            | `utilities`      | Young Zhang, [young-zhang/skills](https://github.com/young-zhang/skills)              |
| `why`                                                | Explains design choices from commits and PRs. Runs only when you invoke it.              | `coding`         | Lauren Tan, [cursor/plugins](https://github.com/cursor/plugins)                       |

## Uninstall

Run the commands for your harness in the shell, in the order shown. The first
command removes the plugin. The second command removes the marketplace.
Antigravity has no marketplace, so it has one command.

Claude Code:

```sh
claude plugin uninstall yz@young-zhang-skills
claude plugin marketplace remove young-zhang-skills
```

Codex CLI:

```sh
codex plugin remove yz@young-zhang-skills
codex plugin marketplace remove young-zhang-skills
```

Antigravity:

```sh
agy plugin uninstall yz
```

Copilot CLI:

```sh
copilot plugin uninstall yz@young-zhang-skills
copilot plugin marketplace remove young-zhang-skills
```

## Contributing

Read [AGENTS.md](AGENTS.md) before you add or change a skill. It covers where
skills live, portable skill names, supporting files, versions, and attribution
for adapted third-party skills. [docs/development.md](docs/development.md) tells
how to test a working copy before you push, and links to the documentation of
each harness.

## License

The [MIT License](LICENSE) covers the original work in this repository. A
third-party skill is governed by its upstream license, not by the MIT
License. The `UPSTREAM.md` file in the directory of the skill under `skills/`
records that license, and the directory holds the upstream license text when
the upstream project has a license file. If the upstream project has no
license, this repository treats the skill as if its license were MIT. That is
an assumption of this repository, not a grant from the upstream author.
