---
name: update-global
description: Installs the yz preferences file (assets/YZ_PREF.md) into the global instructions of Claude Code, Codex CLI, Antigravity, Copilot CLI, or OpenCode. Copies the file to a fixed path in the harness home folder and adds a marked block to the global instructions file that imports the copy, or holds the full text where the harness cannot import a file. Skips a harness that is not installed. For Codex CLI, also offers to enable the feature that makes the question tool available in Default mode. Runs again safely to refresh the preferences. Runs only when invoked explicitly, with an optional harness name.
argument-hint: "[claude|codex|antigravity|copilot|opencode|all]"
disable-model-invocation: true
compatibility: Claude Code, Codex CLI, Antigravity, Copilot CLI, and OpenCode. Writes files in the home folder of each selected harness.
---

# Update Global

Install `assets/YZ_PREF.md` from this skill directory into the global
instructions of one or more harnesses. The global instructions file is the
file that a harness loads in every session, in every project.

## Why the skill copies the file

Do not make a global instructions file refer to `assets/YZ_PREF.md` in the
plugin install folder. That path is not stable:

- Claude Code and Codex CLI install the plugin in a folder named after the
  plugin version, for example `plugins/cache/young-zhang-skills/yz/26.326.3/`.
  Each update makes a new folder, so a path to the old one goes stale.
- Codex CLI and OpenCode cannot import a file. Copilot CLI does not load an
  import with an absolute path or a path that starts with `~/`.

So copy the file to a fixed path in the harness home folder, and refer to
that copy. Run this skill again after `YZ_PREF.md` changes.

## 1. Select the harnesses

- An argument of `claude`, `codex`, `antigravity`, `copilot`, or `opencode`
  selects that harness. `all` selects all five.
- With no argument, select the harness that runs this skill. If you cannot
  tell which harness that is, ask the user.

## 2. Find the files for each harness

`~` is the home folder of the user. On Windows it is `%USERPROFILE%`.

| Harness     | Home folder                                                                         | Global instructions file         | Block content |
| ----------- | ----------------------------------------------------------------------------------- | -------------------------------- | ------------- |
| Claude Code | `$CLAUDE_CONFIG_DIR`, else `~/.claude`                                              | `<home>/CLAUDE.md`               | Import        |
| Codex CLI   | `$CODEX_HOME`, else `~/.codex`                                                      | See below                        | Full text     |
| Antigravity | `~/.gemini`                                                                         | See below                        | Import        |
| Copilot CLI | `$COPILOT_HOME`, else `~/.copilot`                                                  | `<home>/copilot-instructions.md` | Full text     |
| OpenCode    | `$OPENCODE_CONFIG_DIR`, else `$XDG_CONFIG_HOME/opencode`, else `~/.config/opencode` | `<home>/AGENTS.md`               | Full text     |

Claude Code, Codex CLI, Antigravity, or OpenCode is installed when its home
folder exists and holds a file or folder that this skill does not write. This
skill writes only `YZ_PREF.md` and the global instructions files that this step
gives. A home folder that is empty or holds only those files is not proof that
the harness is installed. Older versions of this skill created the home folder
of each selected harness, and another program can create an empty folder. Treat
such a harness as not installed, unless it is the harness that runs this skill.

For Copilot CLI, look for the program and ignore the home folder. VS Code has
its own Copilot runtime, which writes folders such as `logs` and `session-state`
to the same home folder. So the content of that folder is not proof that Copilot
CLI is installed.

A `copilot` command is not proof either. VS Code puts its own `copilot` command,
a shim, in a folder named `copilot-shim` in its `bin` folder. The Debian and RPM
packages of VS Code also link `/usr/bin/copilot` to the shim, the Windows setup
adds the shim folder to `PATH`, and the Copilot extension adds it to the `PATH`
of integrated terminals. The shim runs the first real Copilot CLI that it finds.
If it finds none, it asks to install Copilot CLI. Do not run a `copilot` command
to test it, because the shim can show that prompt.

Find the real Copilot CLI this way, without running any candidate:

1. List the candidates:
   - every `copilot` command on `PATH`: `type -a copilot` in bash or zsh, or
     `Get-Command copilot -All -CommandType Application` in PowerShell;
   - on macOS and Linux, `$HOME/.local/bin/copilot` and
     `/usr/local/bin/copilot`, where the official install script puts it;
   - on Windows, `%LOCALAPPDATA%\GitHubCopilotCLI\copilot.exe`, where the GitHub
     installer puts it;
   - the copy that `gh copilot` downloads: `$XDG_DATA_HOME/gh/copilot/copilot`
     if that variable is set, else `~/.local/share/gh/copilot/copilot`, or on
     Windows `%LOCALAPPDATA%\GitHub CLI\copilot\copilot.exe`. On Windows, the
     file name is `copilot.exe` in both cases.
2. Resolve each symbolic link to its final target, for example with
   `readlink -f <path>`.
3. Reject a candidate that is part of VS Code:
   - its target is in a folder named `copilot-shim`; or
   - its target is at most 16 MiB and contains one of these strings:
     `VSCODE_COPILOT_RUST_SHIM_V1` (the native shim, about 1 MB),
     `vscode-copilot-launcher` (the shim launcher for WSL and Git Bash),
     `copilotCLIShim`, `Windows GitHub Copilot CLI bootstrapper`, `copilot.ps1`,
     or `copilot.bat` (older script shims of the Copilot extension, and the
     wrapper scripts that start them). The native Copilot CLI program is about
     200 MB, so do not search a file over 16 MiB.

Copilot CLI is installed only when a candidate is left after step 3, or when it
is the harness that runs this skill. In that case, create the home folder if it
does not exist.

Remove from the selection each harness that is not installed, and do not
create its home folder. Do not delete a home folder or a file in it. The later
steps run only for the harnesses that stay selected.

Codex CLI reads `<home>/AGENTS.override.md` if it exists and is not empty,
and ignores `<home>/AGENTS.md` in that case. Use `AGENTS.override.md` if it
is not empty. Otherwise use `AGENTS.md`. If you use `AGENTS.override.md`
and `AGENTS.md` also has the block, replace that block too. Codex CLI reads
`AGENTS.md` again when the override is removed, and the block must not be
out of date then.

Antigravity reads global rules from `~/.gemini/GEMINI.md`,
`~/.gemini/AGENTS.md`, `~/.gemini/config/GEMINI.md`, and
`~/.gemini/config/AGENTS.md`. Use the first of these that exists, in this
order. If none exists, use `~/.gemini/GEMINI.md`. Gemini CLI reads that file
too.

OpenCode reads `~/.claude/CLAUDE.md` only while `<home>/AGENTS.md` does not
exist. It never reads that file if the environment variable
`OPENCODE_DISABLE_CLAUDE_CODE` or `OPENCODE_DISABLE_CLAUDE_CODE_PROMPT` is `1`
or `true`. So a new `<home>/AGENTS.md` can hide that file from OpenCode. If
OpenCode reads `~/.claude/CLAUDE.md` now, and the file has text outside the
block that step 4 describes, show that text to the user before you create
`<home>/AGENTS.md`. Say that OpenCode stops reading it, and ask what to do:

- Copy the text to `<home>/AGENTS.md`, below the block. OpenCode does not put in
  the text of a file that a line such as `@FILE.md` imports.
- Continue without the text.
- Skip OpenCode. Remove it from the selection, and say so in the report.

Do not change `~/.claude/CLAUDE.md` for this.

## 3. Copy the preferences file

For the harnesses with "Import" in the table, copy `assets/YZ_PREF.md` to
`YZ_PREF.md` in the folder that holds the global instructions file. Replace
the old copy if there is one.

Do not copy the file for Codex CLI, Copilot CLI, or OpenCode. Their block holds
the full text.

## 4. Write the block

The block starts and ends with these marker lines:

```markdown
<!-- BEGIN yz:update-global. The update-global skill replaces this block. Do not edit it. -->
<!-- END yz:update-global -->
```

A line that starts with `<!-- BEGIN yz:update-global` is a BEGIN marker,
whatever text follows it.

Between the markers, put one of these:

- Claude Code: `@YZ_PREF.md`. Claude Code resolves the path from the folder
  of `CLAUDE.md`.
- Antigravity: `@[YZ_PREF](YZ_PREF.md)`. Antigravity puts the text of the
  file in place of this line.
- Codex CLI, Copilot CLI, and OpenCode: the full text of `assets/YZ_PREF.md`.

Then change the global instructions file:

- If the file does not exist, create it with only the block. For OpenCode, if
  the user chose in step 2 to copy text from `~/.claude/CLAUDE.md`, put a blank
  line and that text after the block.
- If the file has the block, replace everything from the BEGIN marker to the
  END marker, both included, with the new block.
- If the file has no block, put the block at the start of the file, then a
  blank line, then the old text. Text that comes later in the file can then
  refine the preferences.

Never change text outside the block. Keep the line endings of an existing
file.

## 5. Check for an old copy of the preferences

Read the text outside the block. If it repeats rules from `YZ_PREF.md`, for
example an older pasted copy of the preferences, show those lines to the user
and ask whether to delete them. Delete them only if the user agrees. Two
copies of the rules make the global instructions longer, and an old copy can
contradict the new one.

## 6. Check the size

Antigravity cuts each rule file at 24,000 bytes, after it puts in the text of
imported files. If the Antigravity global file plus `YZ_PREF.md` is larger
than that, tell the user.

## 7. Check the question tool of Codex CLI

Do this step only if Codex CLI is selected. The preferences tell the agent to
ask the user with the `request_user_input` tool in Codex. Codex CLI has that
tool in Plan mode. In Default mode, it has the tool only when the feature
`default_mode_request_user_input` is enabled.

1. Find the global state of the feature: search `<home>/config.toml` for
   `default_mode_request_user_input`. The feature is enabled when the
   `[features]` section has `default_mode_request_user_input = true`. Do not
   take the state from `codex features list`. That command shows the
   effective state, which the configuration of the current project can
   change.
2. If the feature is enabled, do nothing.
3. If it is not enabled and the `codex` command is not found, do not ask,
   and do not edit `config.toml` yourself. Tell the user which line to add,
   and go on.
4. If it is not enabled and the command is found, ask the user whether to
   enable it. Say that Codex CLI marks the feature as under development. If
   the user agrees, run
   `codex features enable default_mode_request_user_input`. The command
   writes the line to the `[features]` section of `<home>/config.toml`.

## 8. Report

For each harness, list the files that you created or changed.

For each harness that step 2 removed because it is not installed, say so, and
give the path of its home folder and the state of the folder:

- The folder does not exist: say so.
- The folder is empty, or holds only the files of this skill with no text
  outside the block: list its files, and say that the user can delete the folder
  if the harness is not installed.
- The folder of Copilot CLI holds anything else: say that VS Code uses the same
  folder.

If Copilot CLI is not installed and its `copilot-instructions.md` has the block,
say that an earlier run wrote the block, that this run did not update it, and
that Copilot in VS Code reads the file.

If step 2 rejected `copilot` commands as part of VS Code, give their paths, and
say that they are not Copilot CLI.

Claude Code, Codex CLI, and Copilot CLI read their global instructions when a
session starts, so tell the user to start a new session for them. Antigravity
reads its rules again before each turn, and OpenCode reads its changed file
before the next model request. They need no new session.
