# Contributor Instructions

This repository is Young's Skills. It packages one plugin, `yz`, for Claude
Code, Codex CLI, Google Antigravity, GitHub Copilot CLI, and OpenCode. All five
harnesses load the same `skills/` directory at the repository root. These
instructions apply to every agent and person that changes the repository.

## Repository layout

| Path                               | Purpose                                                       |
| ---------------------------------- | ------------------------------------------------------------- |
| `skills/<group>/<name>/SKILL.md`   | One packaged skill in a group folder.                         |
| `tests/<skill-name>/`              | Tests for the scripts of one skill. Not needed at run time.   |
| `Makefile`                         | Development targets for the scripts. `make help` lists them.  |
| `ruff.toml`, `mypy.ini`            | Settings for ruff and mypy, which check the Python scripts.   |
| `.claude-plugin/plugin.json`       | Claude Code and Copilot CLI plugin manifest.                  |
| `.claude-plugin/marketplace.json`  | Claude Code and Copilot CLI marketplace `young-zhang-skills`. |
| `.codex-plugin/plugin.json`        | Codex CLI plugin manifest.                                    |
| `.agents/plugins/marketplace.json` | Codex CLI marketplace `young-zhang-skills`.                   |
| `.antigravity-plugin/plugin.json`  | Antigravity plugin manifest.                                  |
| `package.json`                     | OpenCode plugin package. It points to the entry file.         |
| `.opencode-plugin/index.mjs`       | OpenCode plugin entry file. It adds each skill to OpenCode.   |
| `AGENTS.md`                        | These shared instructions.                                    |
| `.agents/skills/<name>/SKILL.md`   | Repository-only skill. Not packaged.                          |
| `.claude/skills/<name>/SKILL.md`   | Claude Code pointer to a repository-only skill.               |
| `.env.example`                     | Template for `.env`: local upstream checkouts.                |
| `docs/development.md`              | How to test a working copy, and links to harness docs.        |

The repository root is the plugin root for all five harnesses. Each manifest
refers to `skills/` with a relative path or with the harness default:

- Claude Code and Copilot CLI: the `skills` field of
  `.claude-plugin/plugin.json` lists each group folder.
- Codex CLI: `"skills": "./skills/"`.
- Antigravity: the `skills` field lists each group folder. Antigravity always
  loads `skills/` at the plugin root, and its `skills` field only adds extra
  directories.
- OpenCode: `package.json` points to `.opencode-plugin/index.mjs`, which reads
  each `skills/*/*/SKILL.md` and adds the skill. The plugin API of OpenCode v2
  has no call that adds a folder of skills.

"Group folders" below explains why two manifests list the group folders.

Copilot CLI has no manifest of its own here. It looks for a plugin manifest at
`.plugin/plugin.json`, `plugin.json`, `.github/plugin/plugin.json`, and
`.claude-plugin/plugin.json`, in this order, and uses the first one it finds.
It looks for a marketplace at `marketplace.json`, `.plugin/marketplace.json`,
`.github/plugin/marketplace.json`, and `.claude-plugin/marketplace.json`, in
the same way. Do not add a file at any of the earlier paths. Copilot CLI would
read it in place of the `.claude-plugin/` file.

Do not set `"type": "module"` in `package.json`. That setting applies to every
`.js` file in the repository, and it breaks each one that uses `require`.

Do not add a directory of packaged skills outside `skills/`, a copy of a skill,
or a symbolic link to a skill. A new skill directory is packaged for every
harness with no manifest change when it is in a group folder that the manifests
already list.

## Repository-only skills

Some skills help maintain this repository and are not for plugin users. They
are not packaged in the `yz` plugin:

| Skill            | What it does                                                                |
| ---------------- | --------------------------------------------------------------------------- |
| `check-mcp`      | Compares the MCP servers that skills call with the `MCP.md` of each skill.  |
| `check-upstream` | Compares copied skills with upstream, and finds broken references.          |
| `import-skill`   | Imports a third-party skill with the steps in "Adapted third-party skills". |

Each one lives at `.agents/skills/<name>/SKILL.md`. Codex CLI, Antigravity,
Copilot CLI, and OpenCode load skills from `.agents/skills/` in the workspace.
Claude Code does not, so each skill also has a short pointer at
`.claude/skills/<name>/SKILL.md`. The pointer has the same frontmatter and one
instruction: read and follow the file in `.agents/skills/`. Keep the full
instructions only in `.agents/skills/`.

Copilot CLI also reads `.claude/skills/`. It reads `.agents/skills/` first and
keeps the first skill it finds for each name, so it uses the full instructions
and skips the pointer. Keep the `name` field of the pointer equal to the `name`
field of the full skill, or Copilot CLI loads both. OpenCode reads both folders
too, and also uses the full skill.

Invoke them as `/<name>` in Claude Code, Antigravity, and Copilot CLI, as
`$<name>` in Codex CLI, and as `@<name>` in OpenCode. In Copilot CLI, slash
commands run only in an interactive session, not with `copilot -p`. In OpenCode,
use `@<name>` in the terminal UI or in the prompt to `opencode run`.

A skill that must run only when invoked sets `disable-model-invocation: true`
in its frontmatter (Claude Code, Antigravity, Copilot CLI, and OpenCode) and has
`agents/openai.yaml` with `policy: allow_implicit_invocation: false` (Codex
CLI). OpenCode only hides such a skill: it is not in the list that the agent
gets, but the agent can load it if it knows the name.

## Skills

### Where a skill lives

Put each skill in its own directory in a group folder:
`skills/<group>/<skill-name>/SKILL.md`. Do not put a skill directly in
`skills/`. Do not nest skills inside other skills. Do not put a `SKILL.md` at
the repository root.

### Group folders

A group folder holds related skills. Every packaged skill is in one group
folder, at `skills/<group>/<skill-name>/SKILL.md`. The `skills` lists in
`.claude-plugin/plugin.json` and `.antigravity-plugin/plugin.json` have one
entry for each group folder. There are two kinds of group folder:

- A category folder holds the skills for one purpose, from any source, for
  example `skills/coding/` and `skills/writing/`. Choose the category folder of
  a skill by what the skill does, not by its source. Add a category folder only
  when no category folder fits the skill.
- An upstream folder holds the skills copied from one upstream project whose
  skills work together, for example `skills/pua/`. Its name is the name of the
  upstream project.

These rules apply to both kinds:

- A group folder holds only skill directories. Do not put a `SKILL.md`, any
  other file, or another group folder directly in it. A skill with the same
  name as its group has its own directory, for example
  `skills/pua/pua/SKILL.md`.
- The group is not part of the skill name. `skills/pua/pua-en/` is the skill
  `pua-en`, and each skill name must be different from every other skill name
  in `skills/`, in any group.
- When you add a group folder, add `./skills/<group>/` to the `skills` list in
  `.claude-plugin/plugin.json` and in `.antigravity-plugin/plugin.json`, in the
  same commit. Claude Code and Antigravity look for skills only one level below
  each directory that they scan. Without the entry, they do not load the skills
  in the group, and they report no error. Codex CLI and Copilot CLI also search
  the subdirectories of `skills/`, and the OpenCode entry file reads
  `skills/*/*/SKILL.md`, so these three need no entry.
- After you add or change a group folder, confirm that no skill is missing.
  `claude plugin validate .` prints one `skills: yz:<skill-name>` line for each
  skill that Claude Code loads. If Antigravity is installed,
  `agy plugin validate .` prints the number of skills that it loads. Each
  number must equal the number of `SKILL.md` files under `skills/`.

### README

The "Skills" section of `README.md` lists every packaged skill, in one bulleted
list for each group folder. When you add, rename, move, or remove a skill in
`skills/`, or change what it does, update its item in the same commit.

- Each group folder has a level-3 heading that is the folder name in code
  format, for example `` ### `coding` ``. Keep the headings in alphabetical
  order. A line above the first heading has one link to each heading. When you
  add or remove a group folder, update that line.
- An item has the skill name, one line on what it does, and the source:

  ```markdown
  - **[`example-skill`]**: Converts X to Y.\
    *Young Zhang, [young-zhang/skills]*

  [`example-skill`]: skills/utilities/example-skill/SKILL.md
  ```

  The skill name is bold, in code format, and a reference link to the `SKILL.md`
  of the skill. The backslash at the end of the description puts the source on
  its own line. The source is in italics.
- Put the link definition of each skill below the list of its group, in the
  order of the list. Put the link definition of each source repository at the
  end of the section, one time, in alphabetical order.
- For an original skill, the source is `*Young Zhang, [young-zhang/skills]*`.
  For an adapted skill, it is the upstream author with a link to the upstream
  repository.
- In a category folder, each item has its source. In an upstream folder, give
  the source one time, in a line in italics below the heading, and give no
  source and no backslash in the items. See the `pua` group for an example.
- Keep the items of a group in alphabetical order by skill name. Sort a number
  in a name by its value, so `pua-p9` comes before `pua-p10`.
- If a skill sets `disable-model-invocation: true`, end its description with
  "Runs only when you invoke it."
- A sentence above the first group heading gives the license of the skills. It
  says that the license is MIT, and it lists each skill that has another
  license, or no license, with that license. When you add such a skill, or the
  license of a skill changes, update the sentence.

### Portable skill names

Follow the Agent Skills specification
(<https://agentskills.io/specification>), so that one name works in every
harness:

- Use 1 to 64 characters: lowercase letters `a-z`, digits `0-9`, and hyphens.
- Do not start or end the name with a hyphen. Do not use two hyphens in a row.
- Make the `name` field in the frontmatter equal to the directory name.
- Pick a distinct name. Claude Code and Copilot CLI show the skill as
  `/yz:<skill-name>` and Codex CLI shows it as `yz:<skill-name>`, but
  Antigravity shows it as `/<skill-name>` and OpenCode shows it as
  `@<skill-name>`, with no plugin prefix. A generic name such as `review`,
  `help`, `init`, `plugin`, or `skills` can collide with a built-in command or
  another plugin in Antigravity. OpenCode has the built-in skills `opencode`,
  `report`, and `browser`. The entry file does not add a packaged skill that has
  one of these names.

### Frontmatter

Every `SKILL.md` starts with YAML frontmatter that has `name` and
`description`:

```markdown
---
name: example-skill
description: Converts X to Y. Use when the user asks to convert X files or mentions Y.
---

Instructions for the agent go here.
```

- `description` must be 1 to 1024 characters. Say what the skill does and when
  to use it. The harnesses decide when to load a skill from this text.
- Use only fields from the Agent Skills specification (`name`, `description`,
  `license`, `compatibility`, `metadata`, `allowed-tools`) unless a field is
  needed for one harness. A harness-specific field must not break the others.
- Keep `SKILL.md` under 500 lines. Move long material into supporting files.

### Supporting files

Keep every file that a skill needs inside the skill directory:

```text
skills/<group>/<skill-name>/
  SKILL.md
  scripts/      code the agent runs
  references/   documents the agent reads on demand
  assets/       templates, images, and other static files
```

- Refer to supporting files from `SKILL.md` with relative paths, for example
  `scripts/convert.py` or `references/format.md`. Keep references one level
  deep from `SKILL.md`.
- Never use absolute paths or paths outside the skill directory. Each harness
  installs a copy of the plugin in its own cache directory. The one exception is
  a relative path to a file of another packaged skill, for example
  `../pua/SKILL.md`, because every harness installs the complete plugin.
- Scripts must run on Windows, macOS, and Linux. Prefer Python or Node.js. If
  you add a shell script, also give a PowerShell or Python alternative, or
  state in `SKILL.md` that the script needs a POSIX shell.
- Give shell scripts LF line endings (`.gitattributes` enforces this) and a
  shebang line. Mark them executable in Git with
  `git update-index --chmod=+x <path>`, because Windows checkouts do not keep
  the file mode.
- Do not commit generated files, caches, secrets, or credentials.

## Adapted third-party skills

The MIT license in `LICENSE` covers only original work in this repository. A
skill copied or adapted from another project stays under its upstream license.
`/import-skill <description>` does the steps below and asks you to confirm the
plan before it writes any file. Describe the skill in plain text and give the
path of your local checkout if you have one, for example
`/import-skill the reprompt skill from G:/github/pronskiy-skills`. To add one
by hand:

1. Confirm that the upstream license allows redistribution and modification. Do
   not add a skill whose license forbids this. You can add a skill that has no
   license: no license file, and no license stated in the README of the upstream
   project. This repository then treats the skill as if its license were MIT.
   That is an assumption of this repository: the upstream author did not grant a
   license. For a skill with no license, skip step 2. Write
   `none stated upstream, treated as MIT` as the license in steps 5 and 8, and
   in `README.md`.
2. Copy the upstream license text, unchanged, into the skill directory as
   `LICENSE` (or the file name the upstream project uses). If the upstream
   project has no license file, and its README states the license but does
   not hold its text, there is no license text to copy. Do not write a
   license file yourself. Say in the `License:` line of `UPSTREAM.md`
   (step 5) where the license is stated, and write `(see UPSTREAM.md)` in
   place of `(see LICENSE)` in step 8.
3. If the upstream project has a `NOTICE` file or other required notices,
   copy them unchanged into the skill directory. The Apache License 2.0, for
   example, requires that you keep the `NOTICE` text.
4. Keep every copyright, author, and attribution line from the upstream
   files. Do not remove or change them.
5. Add `UPSTREAM.md` to the skill directory. `/check-upstream` reads it, so use
   these labels as list items: `Repository:` (the Git URL), `Source path:` (the
   upstream path of the skill's `SKILL.md`), `Commit:` (the full commit SHA you
   copied from), `License:` (the SPDX license identifier), and `Checkout key:`
   (the `.env` key for the repository, in the form `UPSTREAM_<OWNER>_<REPO>`
   that `.env.example` explains). Under a `## Changes` heading, list every
   change you made. See `skills/planning/reprompt/UPSTREAM.md` for an example.
   A skill whose text is written here and whose upstream repository has no
   `SKILL.md` is reference-only: its `UPSTREAM.md` has
   `- Source kind: \`reference-only\`` in place of `Source path:`, and a
   `## References` section with one line per copied file:
   `- \`references/<local path>\` from \`<upstream path>\``. `/import-skill`
   and `/check-upstream` handle this form. Reference files must not be
   edited to fix a reference in them; record such a reference in
   `## Missing references` instead.
   Under a `## Missing references` heading, list each reference that stays in
   the text although its target is not here (step 10).
6. If `.env.example` has no line for the checkout key, add one: a comment
   with the repository URL and the skills that use it, then the key with no
   value. Each person copies `.env.example` to `.env` (not committed) and sets
   the paths of their local checkouts, so `/check-upstream` can use them
   instead of a temporary clone.
7. Follow any rule in the upstream license about changed files. The Apache
   License 2.0, section 4(b), requires a prominent notice in each modified
   file that states that you changed it. A list in `UPSTREAM.md` alone does
   not meet that rule.
8. Set the `license` frontmatter field in `SKILL.md`, for example
   `license: Apache-2.0 (see LICENSE)`.
9. Find the other skills that the skill depends on: each skill that its files
   refer to by name, and each skill that those skills refer to. For each one
   that this repository does not have, decide whether to import it with these
   steps. Under "Not copied" in `UPSTREAM.md`, list each skill that is still
   missing after the import and that the skill refers to, directly or through
   a chain of skills that this repository has after the import. Give the file
   that refers to the missing skill. If the `UPSTREAM.md` of a skill in this
   repository says that the new skill is missing, update that text.
   `/import-skill` finds these dependencies and asks which ones to import.
10. Fix each reference that does not work here: a skill, an agent file, a slash
    command, a hook, a file, or another plugin that this repository does not
    have, a path that does not resolve, and text for a harness that this
    repository does not support. Change the text of the skill so that no
    instruction needs the missing thing. "References that do not work here" in
    `.agents/skills/import-skill/SKILL.md` has the rule for each case. When the
    text only mentions the thing, it can stay, with a record under
    `## Missing references` in `UPSTREAM.md`. This command finds the references,
    and it must exit with 0:

    ```sh
    uv run --no-project .agents/skills/import-skill/scripts/check_refs.py skills/<group>/<skill-name>
    ```

    It reads the upstream checkout from `.env`. Without a checkout there, add
    `--checkout <KEY>=<path>`.

## Skills that call MCP servers

A skill whose bundled script calls MCP (Model Context Protocol) servers has an
`MCP.md` file in its directory, for example
`skills/health-science/icd10-lookup/MCP.md`. The file records what each server
answered: the server name and version, the protocol versions that the server
supports, a hash of the server instructions, and a hash of each tool. The skill
does not read the file.

A server can change at any time, and every installed copy of the skill calls the
live server. A change of a server can break every copy of the skill at once.
`/check-mcp` compares the records with the servers, reports each change, and
offers to update the skill and the record.

- The snapshots of the answers of the servers are in
  `.agents/skills/check-mcp/snapshots/<skill-name>/<server>.json`. They are not
  packaged. The diff of a snapshot shows the exact change of a tool description
  or schema. `MCP.md` and the snapshots are generated files that are committed
  on purpose, because they are the record. The rule against generated files in
  "Supporting files" does not apply to them.
- `.agents/skills/check-mcp/scripts/mcp_state.py --write <path of MCP.md>`
  writes the snapshots and the `MCP.md` file. Do not edit `MCP.md` by hand,
  except for the `Client protocol version` line, and the heading `## <key>` and
  the `- URL:` line of each server.
- When you add a server to a skill, add its heading and its `URL` line to
  `MCP.md`, and run the script with `--write`. When you change the protocol
  version that a bundled script asks for, also change the
  `Client protocol version` line.
- `tests/check-mcp/test_mcp_state.py` checks that each `MCP.md` is the text that
  its snapshots give, and that no snapshot is left over. For the health science
  skills, it also checks that `MCP.md` has the servers and the protocol version
  of the bundled script.
- `.agents/skills/check-mcp/scripts/check_calls.py` runs the bundled scripts
  with fixed public examples, and checks each result field that a script reads.
  A server can return a result that does not match the `outputSchema` of its
  tool, and `tools/list` does not show that. When you change which fields of a
  result a bundled script reads, change the checks of `check_calls.py` and
  `tests/check-mcp/test_check_calls.py`.

## Versions and releases

The three plugin manifests carry the same `version`. Change all three in the
same commit:

- `.claude-plugin/plugin.json` (also read by Copilot CLI)
- `.codex-plugin/plugin.json`
- `.antigravity-plugin/plugin.json`

`package.json` has no `version`. OpenCode follows the `master` branch. Its users
get the newest commit, also when that commit sets no new version.

In this section, `master` means the `master` branch of the shared
repository: the branch that pull requests and merge requests target. Its
remote is usually `origin`, so after `git fetch origin master`, Git shows it
as `origin/master`. A local `master` branch is a copy, and it can be out of
date.

A version has the form `yy.ddd.n`:

- `yy` is the last two digits of the year, for example `26` for 2026.
- `ddd` is the day of the year, counted from `0` for January 1. November 22,
  2026 is `325`.
- `n` counts the versions that reach `master` on that day, starting from `0`.
  The first version of the day is `0`, the next is `1`, and so on.

When to set a new version:

- A commit that you make directly on `master` sets a new version, except for
  the kind of change that the last item in this list describes.
- On any other branch, do not change the version while you work. The
  manifests keep the version that `master` has. Set the new version once, in
  the last commit before you open the pull request or merge request into
  `master`. The branch commits and the merge commit do not each need a new
  version: the branch brings one new version to `master`.
- If you add commits after the pull request or merge request is open, check
  the version again before the merge.
- A change that does not affect how a packaged skill works, and that touches no
  plugin manifest or marketplace file, keeps the version that `master` has, on
  `master` and on any other branch. The users of the harnesses that read the
  version get nothing new from such a change, and a new version would offer them
  an update that changes nothing for them. Examples are changes to only these
  files:
  - Files in a skill directory that the skill does not use when it runs:
    `UPSTREAM.md`, `MCP.md`, and license and notice files.
  - Files outside `skills/`: `README.md`, `AGENTS.md`, `.agents/skills/`,
    `.claude/skills/`, `tests/`, `package.json`, or `.opencode-plugin/`.

How to work out the new version: run `git fetch origin master`, then compare
the version on `origin/master` with the local date of the commit. Do not
compare with the version on a local `master` branch or on your branch. These
commands print the version on `origin/master`, in a POSIX shell and in
PowerShell:

```sh
git fetch origin master
git grep -h version origin/master -- .claude-plugin/plugin.json
```

- If the version on `origin/master` starts with today's `yy.ddd`, keep that
  `yy.ddd` and set `n` to the `n` of `origin/master` plus one.
- If not, use today's `yy.ddd` and set `n` to `0`.

A second check on the same day, with no change on `origin/master`, gives the
same version, so the version on the branch stays as it is. Do not add leading
zeros: write `26.4.0` for January 5, 2026, not `26.004.0`. Leading zeros are
not valid in Semantic Versioning, which Antigravity recommends for `version`.

To print today's `yy.ddd`:

```sh
echo "$(date +%y).$(( 10#$(date +%j) - 1 ))"
```

```powershell
"{0:yy}.{1}" -f (Get-Date), ((Get-Date).DayOfYear - 1)
```

Claude Code does not offer an update to users until this string changes. Do
not set `version` in `.claude-plugin/marketplace.json`. A version in the
marketplace entry conflicts with the manifest version.

## Checks before a commit

Run these from the repository root:

```sh
claude plugin validate .
node -e "for (const f of ['.claude-plugin/plugin.json','.claude-plugin/marketplace.json','.codex-plugin/plugin.json','.agents/plugins/marketplace.json','.antigravity-plugin/plugin.json','package.json']) JSON.parse(require('fs').readFileSync(f,'utf8'))"
```

If Antigravity is installed, also run `agy plugin validate .`.

If Copilot CLI is installed, also run `copilot --plugin-dir . plugin list`.
Copilot CLI has no validate command. The output must list `yz` with the
version in the manifests under "External Plugins (via --plugin-dir)".

If OpenCode v2 is installed, also check that it loads every skill. Make the test
folder that `docs/development.md` describes under "Test a working copy". Then
run this command from the repository root, with the absolute path of the test
folder. Repeat it until the numbers stay the same, because the first answers can
come before OpenCode has loaded the plugin.

In PowerShell 7, use `| Out-String | node -e` in place of `| node -e` in both
commands below. This lets OpenCode finish writing the JSON before Node reads
it. A direct pipe can close before OpenCode finishes on Windows.

```sh
opencode api skill.list --param "location[directory]=<test folder>" | node -e "const s=JSON.parse(require('fs').readFileSync(0,'utf8')).data.filter(s=>s.path?.startsWith(require('path').resolve('skills')+require('path').sep));console.log(s.length,'skills,',s.filter(s=>s.autoinvoke===false).length,'only when invoked')"
```

The command above counts only skills from the working copy. To check the
installed plugin, confirm that `opencode plugin list` shows
`github:young-zhang/skills#master`. Use an empty test folder outside the
repository and count the files in the plugin cache. Repeat until the counts
stay the same.

```sh
opencode api skill.list --param "location[directory]=<test folder>" | node -e "const s=JSON.parse(require('fs').readFileSync(0,'utf8')).data.filter(s=>s.path?.split(require('path').sep).join('/').includes('/node_modules/yz/skills/'));console.log(s.length,'skills,',s.filter(s=>s.autoinvoke===false).length,'only when invoked')"
```

Compare the counts with the files in the commit you tested. The first number
must equal the number of `SKILL.md` files under `skills/`. The second number
must equal the number of those files that set `disable-model-invocation: true`.
Exclude any skill that a skill of your own with the same ID replaces. One
`SKILL.md` with invalid frontmatter stops the entry file and gives a count of 0.

The working copy also gives a count of 0 when the `yz` plugin is installed from
GitHub. OpenCode loads one plugin per ID, and it uses the installed plugin.
Remove the installed plugin before this check, as "Test a working copy" in
`docs/development.md` describes, and add it again after the check.

`agy plugin validate .` reports a warning that `AGENTS.md` is never loaded,
because Antigravity plugins load rules only from `rules/`. The warning is
expected. `AGENTS.md` is for people and agents that work in this repository,
not for plugin users.

If you changed a Python script of a skill, or a test, also run these targets.
They need GNU Make and uv:

```sh
make format
make lint
make test
make test-py39
```

`make format` formats the Python files with ruff. `make lint` runs the ruff
linter and the mypy type checker, and it must report no error. `make test` runs
the tests in `tests/` on Python 3.13. `make test-py39` runs them on Python 3.9,
the oldest version that the scripts support. Every test must pass in both. uv
downloads a Python version that is not installed. `make help` lists the targets.
The settings are in `ruff.toml` and `mypy.ini`.

`tests/discover-api/test_hook.py` runs the JavaScript page hook of the
`discover-api` skill in Node.js. Its tests are skipped when `node` is not on the
`PATH`, so run the targets on a system that has Node.js when you change
`skills/utilities/discover-api/assets/capture-hook.js`.

The targets cover only the directories in `PY_PATHS` in the `Makefile`. When you
add a script directory to a skill of your own, add it to `PY_PATHS`. Do not add
a skill that is a copy from another project: its files stay as they are. The
test targets find each file `tests/<skill-name>/test_*.py`, so a new test file
with such a name needs no change in the `Makefile`.
