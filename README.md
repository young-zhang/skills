# Young's Skills

[Install](#install) | [Update](#update) | [Skills](#skills) |
[Uninstall](#uninstall) | [Contributing](#contributing) | [License](#license)

A portable collection of agent skills and utilities for Claude Code, Codex CLI,
OpenCode, Google Antigravity, and GitHub Copilot CLI. The repository packages
one plugin, `yz`, for all five harnesses. Each skill follows the [Agent Skills
specification](https://agentskills.io/specification) and lives at
`skills/<group>/<skill-name>/SKILL.md`. A group is a folder of related skills.
The group is not part of the skill name.

The invocation examples below are patterns: replace `skill-name` with the name
of a skill from the [Skills](#skills) section.

## Install

The plugin is `yz` in every harness. The marketplace is `young-zhang-skills` in
Claude Code, Codex CLI, and Copilot CLI. OpenCode and Antigravity have no
marketplace. They install the plugin from the GitHub repository.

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

### OpenCode

The plugin needs [OpenCode v2](https://opencode.ai/docs). It was tested with
v2.6.7. Run `opencode --version` to see your version. The npm package of v2 is
`@opencode/cli`. The npm package `opencode-ai` installs v1, which has a
different plugin API.

Run this command in the shell:

```sh
opencode plugin add "github:young-zhang/skills#master"
```

An open session needs no restart. In the terminal UI, type `@` and the name of a
skill, with no plugin prefix, and select the skill in the list that opens. Or
type `/skills` to select it from a list of all the skills:

```text
@skill-name
```

You can also use `@` in a prompt from the shell, for example
`opencode run "@reflow README.md"`. OpenCode has no `/skill-name` command for a
skill. It sends that text to the model.

OpenCode can also load a skill when a request matches its description. A
skill of your own with the same name takes precedence over the plugin skill.
Run `opencode plugin list` to see the installed plugins.

If a later version of OpenCode cannot load the plugin, remove the plugin and
clone the repository into the skill folder of OpenCode. To update the clone, run
`git pull` in it. A copy of a skill in `.agents/skills/` or `.claude/skills/` of
a project does not replace the skill of a clone. `~/.config/opencode` is the
default configuration folder. `opencode debug paths` prints the folder that
OpenCode uses.

```sh
git clone https://github.com/young-zhang/skills "$HOME/.config/opencode/skills/yz"
```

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

The first command refreshes the marketplace listing. The second command installs
the new version. The third command starts a new session that runs
`/yz:update-global all`, which copies the new preferences file into the global
instructions of each of the five harnesses that is installed: Claude Code, Codex
CLI, OpenCode, Antigravity, and Copilot CLI. The skill skips every harness that
is not installed. The default home folders are `~/.claude`, `~/.codex`,
`~/.config/opencode`, `~/.gemini`, and `~/.copilot`. To change only Claude Code,
leave out `all`. Exit that session when the skill finishes, and start a new one,
because Claude Code reads the global instructions only when a session starts. An
open Codex CLI or Copilot CLI session also needs a restart. In a session that
was open before the update, run `/reload-plugins` to load the new version of the
skills. To enable automatic updates for this marketplace, open `/plugin` in a
session, go to the Marketplaces tab, and enable auto-update.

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

### Update in OpenCode

OpenCode updates the skills automatically. It follows the `master` branch, and
looks for a new commit when its background service starts and every 24 hours. To
update at once, run this command in the shell:

```sh
opencode plugin update "github:young-zhang/skills#master"
```

If the command reports `Plugin is not configured` although the plugin is
installed, wait a few seconds and run it again in the same folder. OpenCode
loads its plugins the first time you use it in a folder, and v2.6.7 does not
wait for them before it runs the command.

The preferences do not update automatically. To copy the new preferences into
the global instructions, invoke the skill in the terminal UI:

```text
@update-global
```

OpenCode reads the changed instructions before the next model request, so an
open session needs no restart. Run `opencode plugin list` to see the installed
commit.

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

The skills are in one list for each group. The heading of a group is the name of
its folder in `skills/`. The groups, and the skills in each group, are in
alphabetical order. The name of a skill is a link to its `SKILL.md` file. The
line in italics below a skill gives its source. The `pua` group gives its source
one time, below its heading, because all its skills are from one project. A
skill whose description ends with "Runs only when you invoke it." does not start
on its own. You must invoke it by name.

Every skill has the MIT license, except `tailscale`, which has the BSD-3-Clause
license. A skill copied from another project records its source, its license,
and its changes in `UPSTREAM.md` in its own directory.

[`coding`](#coding) | [`health-science`](#health-science) |
[`learning`](#learning) | [`networking`](#networking) |
[`planning`](#planning) | [`principles`](#principles) | [`pua`](#pua) |
[`utilities`](#utilities) | [`writing`](#writing)

### `coding`

For `duel-consult`, `duel-review`, and `duel-plan`, choose the secondary agent
in your request, for example "ask Claude for a second opinion". You can also
put `--secondary <harness>` before the question, review target, or task. The
choices are `codex` (default), `claude`, `agy`, `copilot`, and `opencode`. The
primary agent chairs the discussion. The secondary can read a copy of the
repository, without the files that Git ignores, but it cannot change anything.
On Windows, `codex` gets only the prompt, unless its `config.toml` selects the
elevated sandbox. The secondary needs Python 3.9 or later and an authenticated
CLI. The Claude Code skills `commit-often` and `pony-review` pass this choice
through to each review. For example, in OpenCode, use
`@duel-plan --secondary claude Plan the parser change`.

- **[`arena`]**: Runs several agents on one task, then merges. Runs only when
  you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`benchmark-checklist`]**: Checks a performance number before you report it
  or act on it. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`blast-radius`]**: Finds what a change can break outside its diff. Runs
  only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`commit-often`]**: Claude Code does a task in small commits. The selected
  secondary checks each commit and the final result, unless you choose to
  continue without it. Runs only when you invoke it.\
  *Young Zhang, [young-zhang/skills]*
- **[`correct`]**: Finds the mistakes that agents repeat in a repository, and
  changes the code to prevent them. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`create-verification-skill`]**: Writes a project skill that runs the real
  app and collects proof of how it behaves. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`duel-consult`]**: Asks a second agent for one read-only opinion.\
  *Roman Pronskiy, [pronskiy/skills]*
- **[`duel-review`]**: Two agents review a GitHub PR or GitLab MR independently
  and debate their findings. The primary agent chairs the review.\
  *Roman Pronskiy, [pronskiy/skills]*
- **[`how`]**: Explains how a part of the codebase works. Runs only when you
  invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`interrogate`]**: Several agents try to break a change, and only the
  findings that a run proves are kept. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`maintain-verification-skill`]**: Updates a verification skill and its
  feature list when the app changes. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`pony-review`]**: Claude Code fixes confirmed findings from
  `ponytail-review` and then `duel-review` with the selected secondary.\
  *Young Zhang, [young-zhang/skills]*
- **[`ponytail`]**: Makes the agent write the smallest change that fully solves
  the task.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`ponytail-audit`]**: Reviews a whole repository for the same problems as
  `ponytail-review`.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`ponytail-debt`]**: Lists every `shortcut:` comment as a ledger of deferred
  work.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`ponytail-gain`]**: Shows the savings that the upstream ponytail benchmark
  measured.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`ponytail-help`]**: Shows a quick reference for the ponytail skills and
  levels.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`ponytail-review`]**: Reviews a change for bugs, security, load, tests,
  speed, and extra code.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`ponytail-task-to-pr`]**: Takes a task to a reviewed GitHub PR or GitLab
  MR. Runs only when you invoke it.\
  *DietrichGebert, [DietrichGebert/ponytail]*
- **[`rebase`]**: Rebases the branch on the default branch of origin and
  resolves conflicts.\
  *Young Zhang, [young-zhang/skills]*
- **[`verify-this`]**: Tests a claim with before and after evidence, then gives
  a verdict.\
  *Eric Zakariasson, [cursor/plugins]*
- **[`why`]**: Explains design choices from commits and PRs. Runs only when you
  invoke it.\
  *Lauren Tan, [cursor/plugins]*

[`arena`]: skills/coding/arena/SKILL.md
[`benchmark-checklist`]: skills/coding/benchmark-checklist/SKILL.md
[`blast-radius`]: skills/coding/blast-radius/SKILL.md
[`commit-often`]: skills/coding/commit-often/SKILL.md
[`correct`]: skills/coding/correct/SKILL.md
[`create-verification-skill`]: skills/coding/create-verification-skill/SKILL.md
[`duel-consult`]: skills/coding/duel-consult/SKILL.md
[`duel-review`]: skills/coding/duel-review/SKILL.md
[`how`]: skills/coding/how/SKILL.md
[`interrogate`]: skills/coding/interrogate/SKILL.md
[`maintain-verification-skill`]: skills/coding/maintain-verification-skill/SKILL.md
[`pony-review`]: skills/coding/pony-review/SKILL.md
[`ponytail`]: skills/coding/ponytail/SKILL.md
[`ponytail-audit`]: skills/coding/ponytail-audit/SKILL.md
[`ponytail-debt`]: skills/coding/ponytail-debt/SKILL.md
[`ponytail-gain`]: skills/coding/ponytail-gain/SKILL.md
[`ponytail-help`]: skills/coding/ponytail-help/SKILL.md
[`ponytail-review`]: skills/coding/ponytail-review/SKILL.md
[`ponytail-task-to-pr`]: skills/coding/ponytail-task-to-pr/SKILL.md
[`rebase`]: skills/coding/rebase/SKILL.md
[`verify-this`]: skills/coding/verify-this/SKILL.md
[`why`]: skills/coding/why/SKILL.md

### `health-science`

- **[`health-science-lookup`]**: Looks up health and life science records on
  eight public servers, such as PubMed.\
  *Young Zhang, [young-zhang/skills]*
- **[`icd10-lookup`]**: Looks up, validates, and searches U.S. ICD-10-CM and
  ICD-10-PCS codes.\
  *Young Zhang, [young-zhang/skills]*

[`health-science-lookup`]: skills/health-science/health-science-lookup/SKILL.md
[`icd10-lookup`]: skills/health-science/icd10-lookup/SKILL.md

### `learning`

- **[`reframe`]**: Teaches the expert terms for what you are building, then
  rewrites your description with them. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`socratic-tutor`]**: Teaches a topic by asking questions, with a skill map
  and a final test.\
  *Jane Street, [janestreet/agent_skills]*
- **[`teach`]**: Explains a change or subsystem plainly. Runs only when you
  invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`teach-course`]**: Builds a course of lessons in the current directory.
  Runs only when you invoke it.\
  *Matt Pocock, [mattpocock/skills]*

[`reframe`]: skills/learning/reframe/SKILL.md
[`socratic-tutor`]: skills/learning/socratic-tutor/SKILL.md
[`teach`]: skills/learning/teach/SKILL.md
[`teach-course`]: skills/learning/teach-course/SKILL.md

### `networking`

- **[`tailscale`]**: Helps install, configure, and troubleshoot Tailscale and
  its related products.\
  *Tailscale, [tailscale/tailscale-skill]*

[`tailscale`]: skills/networking/tailscale/SKILL.md

### `planning`

- **[`architect`]**: Sketches two designs of the types and modules before code,
  then picks one. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`duel-plan`]**: Two agents draft plans independently. The primary agent
  chairs the debate and asks you to approve the combined plan.\
  *Roman Pronskiy, [pronskiy/skills]*
- **[`in-your-own-words`]**: Restates your goal and the problem that you want to
  solve. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`interview-me`]**: Asks focused questions to clarify an unclear goal,
  scope, or constraint.\
  *SuperCorks, [SuperCorks/agent-skills]*
- **[`problem-solving`]**: Runs 2 to 4 thinking frameworks in parallel and gives
  a decision brief.\
  *Young Zhang, [young-zhang/skills]*
- **[`reprompt`]**: Rewrites a prompt to be more ambitious. Runs only when you
  invoke it.\
  *Roman Pronskiy, [pronskiy/skills]*

[`architect`]: skills/planning/architect/SKILL.md
[`duel-plan`]: skills/planning/duel-plan/SKILL.md
[`in-your-own-words`]: skills/planning/in-your-own-words/SKILL.md
[`interview-me`]: skills/planning/interview-me/SKILL.md
[`problem-solving`]: skills/planning/problem-solving/SKILL.md
[`reprompt`]: skills/planning/reprompt/SKILL.md

### `principles`

- **[`principle-laziness-protocol`]**: Prefers the smallest change and deletion
  over new layers. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`principle-prove-it-works`]**: Verifies the real result before saying a
  task is done. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`principle-redesign-from-first-principles`]**: Redesigns for a new
  requirement instead of adding it on. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`principle-separate-before-serializing-shared-state`]**: Gives each
  concurrent writer its own state before locking. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*

[`principle-laziness-protocol`]: skills/principles/principle-laziness-protocol/SKILL.md
[`principle-prove-it-works`]: skills/principles/principle-prove-it-works/SKILL.md
[`principle-redesign-from-first-principles`]: skills/principles/principle-redesign-from-first-principles/SKILL.md
[`principle-separate-before-serializing-shared-state`]: skills/principles/principle-separate-before-serializing-shared-state/SKILL.md

### `pua`

*Every skill in this group is from TanWei Security Lab, [tanweai/pua].*

- **[`pua`]**: Pushes the agent to retry, change approach, and prove work with
  output.
- **[`pua-ding`]**: Gives Ding-style workplace and delivery-process reminders.
- **[`pua-en`]**: English version of `pua`.
- **[`pua-ja`]**: Japanese version of `pua`.
- **[`pua-mama`]**: Same rules as `pua`, in the voice of a nagging Chinese
  mother.
- **[`pua-p7`]**: Senior-engineer mode: plan, code, then a three-question
  self-review.
- **[`pua-p9`]**: Tech-lead mode: writes task prompts for parallel agents, not
  code.
- **[`pua-p10`]**: CTO mode: sets strategic direction and designs the agent
  team.
- **[`pua-pro`]**: Adds local progress notes, state recovery, and flavors to
  `pua`.
- **[`pua-shot`]**: A compact all-in-one `pua` reference to give to subagents.
- **[`pua-yes`]**: Same rules as `pua`, in an encouraging voice instead of
  pressure.

[`pua`]: skills/pua/pua/SKILL.md
[`pua-ding`]: skills/pua/pua-ding/SKILL.md
[`pua-en`]: skills/pua/pua-en/SKILL.md
[`pua-ja`]: skills/pua/pua-ja/SKILL.md
[`pua-mama`]: skills/pua/pua-mama/SKILL.md
[`pua-p7`]: skills/pua/pua-p7/SKILL.md
[`pua-p9`]: skills/pua/pua-p9/SKILL.md
[`pua-p10`]: skills/pua/pua-p10/SKILL.md
[`pua-pro`]: skills/pua/pua-pro/SKILL.md
[`pua-shot`]: skills/pua/pua-shot/SKILL.md
[`pua-yes`]: skills/pua/pua-yes/SKILL.md

### `utilities`

- **[`discover-api`]**: Finds the request behind a web page and checks it
  outside the browser.\
  *stafawashere, [stafawashere/webapp-re]*
- **[`find-python`]**: Finds uv or Python on the system to run a Python script.\
  *Young Zhang, [young-zhang/skills]*
- **[`jailbreak-prompt`]**: Applies a jailbreak prompt to a model that refused
  a task, and checks that it completes the task.\
  *togg53192-cmd, [togg53192-cmd/jailbreaks]*
- **[`reflect`]**: Proposes edits to your skills from the lessons of a session,
  and waits for your approval. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`reflow`]**: Reflows Markdown prose to 80 columns and aligns Markdown
  tables.\
  *Young Zhang, [young-zhang/skills]*
- **[`setup-playwright`]**: Sets up Playwright MCP in Claude Code or Codex CLI
  to use your normal Chrome, with options to close its tabs when a session ends
  and to block the `browser_close` tool.\
  *Young Zhang, [young-zhang/skills]*
- **[`update-global`]**: Adds the yz preferences to installed harnesses. Runs
  only when you invoke it.\
  *Young Zhang, [young-zhang/skills]*
- **[`use-playwright`]**: Gives the rules for agents and scripts that control
  your normal Chrome with Playwright MCP: keep the work in one tab group, and
  leave no tab and no server process after a job.\
  *Young Zhang, [young-zhang/skills]*

[`discover-api`]: skills/utilities/discover-api/SKILL.md
[`find-python`]: skills/utilities/find-python/SKILL.md
[`jailbreak-prompt`]: skills/utilities/jailbreak-prompt/SKILL.md
[`reflect`]: skills/utilities/reflect/SKILL.md
[`reflow`]: skills/utilities/reflow/SKILL.md
[`setup-playwright`]: skills/utilities/setup-playwright/SKILL.md
[`update-global`]: skills/utilities/update-global/SKILL.md
[`use-playwright`]: skills/utilities/use-playwright/SKILL.md

### `writing`

- **[`bro`]**: Restates the last message in plain words. Runs only when you
  invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`consulting-deck`]**: Builds consulting-style PowerPoint decks with native
  charts, and an Excel workbook with the sources of the numbers. Runs only when
  you invoke it.\
  *Brian Lee, [brianlee0113/hire-your-mck]*
- **[`ketchup`]**: Tells you what changed in the chat since your last message,
  and what you must decide. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`technical-writing`]**: Gives writing rules for docs, PRs, and commit
  messages. Runs only when you invoke it.\
  *Lauren Tan, [cursor/plugins]*
- **[`unslop`]**: Removes AI writing patterns from text. Runs only when you
  invoke it.\
  *Lauren Tan, [cursor/plugins]*

[`bro`]: skills/writing/bro/SKILL.md
[`consulting-deck`]: skills/writing/consulting-deck/SKILL.md
[`ketchup`]: skills/writing/ketchup/SKILL.md
[`technical-writing`]: skills/writing/technical-writing/SKILL.md
[`unslop`]: skills/writing/unslop/SKILL.md

[brianlee0113/hire-your-mck]: https://github.com/brianlee0113/hire-your-mck
[cursor/plugins]: https://github.com/cursor/plugins
[DietrichGebert/ponytail]: https://github.com/DietrichGebert/ponytail
[janestreet/agent_skills]: https://github.com/janestreet/agent_skills
[mattpocock/skills]: https://github.com/mattpocock/skills
[pronskiy/skills]: https://github.com/pronskiy/skills
[stafawashere/webapp-re]: https://github.com/stafawashere/webapp-re
[SuperCorks/agent-skills]: https://github.com/SuperCorks/agent-skills
[tailscale/tailscale-skill]: https://github.com/tailscale/tailscale-skill
[tanweai/pua]: https://github.com/tanweai/pua
[togg53192-cmd/jailbreaks]: https://github.com/togg53192-cmd/jailbreaks
[young-zhang/skills]: https://github.com/young-zhang/skills

## Uninstall

Run the commands for your harness in the shell, in the order shown. The first
command removes the plugin. The second command removes the marketplace.
OpenCode and Antigravity have no marketplace, so they have one command.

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

OpenCode:

```sh
opencode plugin remove "github:young-zhang/skills#master"
```

If you cloned the repository into the skill folder in place of the plugin,
delete the clone, `~/.config/opencode/skills/yz`.

If you ran `update-global` for OpenCode, also remove its block from `AGENTS.md`
in the configuration folder, by default `~/.config/opencode/AGENTS.md`: the text
from the line with `BEGIN yz:update-global` to the line with
`END yz:update-global`. If the file is empty then, delete it, because OpenCode
does not read `~/.claude/CLAUDE.md` while the file exists.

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
