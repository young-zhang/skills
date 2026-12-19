---
name: setup-playwright
description: Use when setting up, repairing, or verifying Playwright MCP Extension for Codex or Claude Code to control the user's normal Chrome profile with its existing logins and cookies, or when Playwright MCP leaves blank tabs or gray tab groups in Chrome.
---

# Set up Playwright MCP Extension

Configure a user-scoped stdio MCP server named `playwright` that runs
`npx @playwright/mcp@latest --extension --close-tabs-on-disconnect`. Use the
requested client, or the current client if unspecified. Configure both clients
only when requested. The goal is the user's normal Chrome profile, with existing
logins and cookies, without a remote debugging port or an empty browser profile.

This skill covers only Claude Code and Codex CLI. For any other client, say so
and stop.

## Required source procedure

Read [the complete source procedure](references/playwright-mcp-extension.md)
before acting.

Follow its prerequisite checks, profile selection, stop conditions, failure
table, restart boundary, and browser verification. Apply the client and secret
handling adaptations below where the reference is Claude-specific. Its tested
version claims describe the original procedure, not a live test of this skill or
its Codex branch. For `@latest`, check the current package's Node.js engine
requirement rather than assuming the reference's historical minimum is current.

### Profile selection override

The reference assumes the normal profile's directory is `Default`. Apply this
override for both clients: use the user's actual working profile, which may be
`Profile 1` or another directory. Do not require reinstalling the extension in
`Default` when it already works in the user's normal profile.

Inspect the installed extension directories and any existing working Playwright
registration. If only one profile has the extension and the user confirms that
their existing connection works, use that profile. If several profiles have the
extension and the intended one cannot be determined, ask which to use. Stop for
installation only when the intended profile lacks the extension. Explicitly set
`PLAYWRIGHT_MCP_PROFILE_DIR_NAME` to the selected directory when it is not
`Default` or when multiple profiles have the extension. Verify that same profile
after restart.

## Session tabs

For each connection, the extension opens one tab group in Chrome that starts
with one blank tab. With `--close-tabs-on-disconnect`, the extension closes
every tab of that group when the connection ends. The connection ends when the
agent session ends, when the client stops or restarts the server process, and
when the agent calls `browser_close`. Without the option, the tabs stay in a
gray tab group after each connection, and these groups add up.

The `use-playwright` skill has the rules for browser work after the setup: how
an agent keeps its work in one tab group, and how a script or a scheduled job
starts and stops its own server.

Before you register the server or change a registration, tell the user what the
option closes, and ask the user to confirm:

- It closes the tabs that the agent opened, and the tabs that those pages
  opened.
- It closes a tab that the user moved into the tab group of the session.
- If the registration uses `--resume-session` or
  `PLAYWRIGHT_MCP_RESUME_SESSION`, it also closes the tabs of a tab group that
  the session resumed.
- It does not close a tab outside the group. To keep a page, the user moves its
  tab out of the group before the connection ends.

A registration can also set the option, and the resume option, without an
argument: through the variables `PLAYWRIGHT_MCP_CLOSE_TABS_ON_DISCONNECT` and
`PLAYWRIGHT_MCP_RESUME_SESSION`, and through a configuration file that
`--config` or `PLAYWRIGHT_MCP_CONFIG` gives. The server reads the file first,
then the environment, then the arguments, and a later source overrides an
earlier one. If a registration has one of these variables or a configuration
file, its arguments alone do not show what the server does. Keep such a
registration as it is, and do not apply the checks for the argument in this
skill and in the reference to it. Tell the user which of these sources the
registration has, without their values, and ask the user how to continue.

If the user declines, leave `--close-tabs-on-disconnect` out of each command and
each check in this skill and in the reference, and leave a registration that
works as it is. A gray tab group that stays after a session is then the expected
result, not a failure. Tell the user this. If the registration already has the
argument, tell the user that the tabs still close, and ask before you remove it.

## Secret handling for both clients

The user installs the extension in their normal Chrome profile and opens its
status page to obtain this installation's `PLAYWRIGHT_MCP_EXTENSION_TOKEN`.
Normalize either a bare value or `PLAYWRIGHT_MCP_EXTENSION_TOKEN=<value>`; stop
if empty. Tokens from another computer or a rotated installation fail.

Use the host's secret-input tool when available, rather than requesting the
token in ordinary chat. Load it into the command process through the host's
secret delivery mechanism; never embed its literal value in tool commands. This
replaces the reference's request to send a token in a chat message.

When the user is adding a second client to an existing working connection, read
the token from the first client's private registration into process memory and
pass it to the target client's registration in the same process. Preserve the
first client's configuration. This avoids putting a token literal in tool calls
and works when the host has no secret-input tool. Verify that the target's
stored token matches the source in memory, reporting only the comparison result.

When the host has no secret-input tool and no other client holds the token, do
not ask for the token in chat. Give the user the registration command of the
selected client, with the selected profile variables and a quoted `<TOKEN>`
placeholder. Ask the user to run it in their own terminal with the normalized
token. Then check the stored entry with redaction. The agent never has the token
in this case, so check only that the stored token is not empty, and do not
report a comparison. The browser verification shows whether the token is
correct.

Never echo tokens, enable shell tracing, or write tokens into repository files,
notes, `.mcp.json`, or commits. Registration stores the token in the client's
private user configuration, potentially in plaintext; keep that config out of
version control. Capture CLI output and redact secrets before showing any
diagnostics. Check configuration in memory and report only the command, args,
scope, profile selection, and whether the token is present and matches.

## Client branches

### Claude Code

Follow the reference's Claude steps, including disabling a conflicting
marketplace plugin, examining all scopes, and using `claude mcp add -s user`. Do
not put `mcpServers` in `settings.json`. The user MCP registration belongs in
`~/.claude.json`. Keep an already-correct registration; preserve unrelated
servers and settings. A correct registration has the arguments
`@playwright/mcp@latest --extension --close-tabs-on-disconnect`. On Windows, a
registration with the command `cmd` and the arguments
`/c npx @playwright/mcp@latest --extension --close-tabs-on-disconnect` is also
correct. For a registration that works and only lacks
`--close-tabs-on-disconnect`, use "Add the option to an existing registration".
Ask before changing a shared project `.mcp.json`.

`claude mcp get playwright` prints the stored token. Redact its output on every
call, as step 6 of the reference does. This includes the calls in step 4.

Use native PowerShell on Windows if Bash is unavailable. The registration
command, assuming the normalized token was securely delivered to this process:

```powershell
claude mcp add -s user playwright -e "PLAYWRIGHT_MCP_EXTENSION_TOKEN=$env:PLAYWRIGHT_MCP_EXTENSION_TOKEN" -- npx @playwright/mcp@latest --extension --close-tabs-on-disconnect
```

In POSIX shells, use the reference command with the delivered token variable; do
not paste a literal secret into an `INPUT=` assignment in a tool call.

After registration, do "Optional: block `browser_close`". Then ask the user to
restart Claude Code and to invoke this skill again for verification. This
replaces the messages in "Steps for the user" in the reference. Those messages
refer to a file name that the user does not have.

### Codex

Adapt the reference as follows:

1. Run `codex --version`, `node --version`, and `npx --version`. Check the
   extension installation and Chrome profiles as the reference describes. On
   Windows, use `%LOCALAPPDATA%/Google/Chrome/User Data` through native
   PowerShell environment/path syntax. On macOS/Linux, use the reference paths.
2. Capture `codex mcp get playwright --json` without displaying its environment
   values. Inspect active project configuration, config profiles, and enabled
   plugins for competing Playwright registrations. Resolve overrides rather than
   assuming the user entry wins. Ask before modifying shared project
   configuration or managed policy. Do not run Claude plugin commands for Codex.
3. Keep a correct entry. A correct entry has the arguments
   `@playwright/mcp@latest --extension --close-tabs-on-disconnect`. For an entry
   that works and only lacks `--close-tabs-on-disconnect`, use "Add the option
   to an existing registration". Remove an incorrect user entry with
   `codex mcp remove playwright`. Before you remove an entry, read
   `disabled_tools` and `enabled_tools` from the output of step 2.
   `codex mcp add` replaces the `[mcp_servers.playwright]` table and removes
   both lists, so put them back in the table after step 4. Treat only an
   explicit not-found result as absence. Preserve unrelated configuration. If
   the installed CLI differs, check `codex mcp add --help`; if unavailable,
   report the limitation rather than configuring Claude instead.
4. Register the server with the securely delivered token. On Windows:

   ```powershell
   codex mcp add playwright --env "PLAYWRIGHT_MCP_EXTENSION_TOKEN=$env:PLAYWRIGHT_MCP_EXTENSION_TOKEN" -- npx @playwright/mcp@latest --extension --close-tabs-on-disconnect
   ```

   On Linux/macOS:

   ```bash
   codex mcp add playwright --env "PLAYWRIGHT_MCP_EXTENSION_TOKEN=$PLAYWRIGHT_MCP_EXTENSION_TOKEN" -- npx @playwright/mcp@latest --extension --close-tabs-on-disconnect
   ```

   Deliver the secret and run registration in the same process; shell state may
   not persist between tool calls. The CLI writes user configuration under
   `CODEX_HOME`, normally `~/.codex/config.toml`.
5. Apply the profile selection override above. For example, for `Profile 1`,
   insert `--env "PLAYWRIGHT_MCP_PROFILE_DIR_NAME=Profile 1"` before `-- npx`.
   For a confirmed nonstandard Chrome executable, add `--env
   PLAYWRIGHT_MCP_EXECUTABLE_PATH=<path>` there too. That variable names the
   executable, not a user data directory. The equivalent Claude option is `-e`
   instead of `--env`.
6. Capture `codex mcp get playwright --json` and verify `npx`,
   `@playwright/mcp@latest --extension --close-tabs-on-disconnect`, the nonempty
   matching token, and any required profile/executable variables. Emit a
   redacted summary only. A connected server status does not establish that the
   extension token works.
7. Do "Optional: block `browser_close`". Then ask the user to restart the actual
   Codex client owning the MCP connection, and to invoke this skill again for
   verification. Restarting a separate CLI need not refresh an IDE or desktop
   session. Stop until the restarted session exposes the server's tools.

## Add the option to an existing registration

Use this section when all of these are true: the user confirmed the option in
"Session tabs", a registration in the user scope works, and it only lacks
`--close-tabs-on-disconnect`. The stored entry holds a working token, so the
user does not provide the token again. If the user gives a new token, or the
registration does not work, register again with the client branch. For an entry
in another scope, use the scope instructions of the client branch.

1. Capture the stored entry without display: `claude mcp get playwright`, or
   `codex mcp get playwright --json`.
2. The entry is standard when all of these are true:
   - The command and arguments are `npx @playwright/mcp@latest --extension`, or
     on Windows `cmd /c npx @playwright/mcp@latest --extension`.
   - The environment has no variable other than
     `PLAYWRIGHT_MCP_EXTENSION_TOKEN`, `PLAYWRIGHT_MCP_PROFILE_DIR_NAME`, and
     `PLAYWRIGHT_MCP_EXECUTABLE_PATH`.
   - Codex: the `[mcp_servers.playwright]` table has only `command`, `args`, and
     `env`. The table is in `config.toml` in `CODEX_HOME`, which is `~/.codex`
     by default. `codex mcp get` does not show each setting of the table, so
     list the key names of the table with a command that prints no values.
3. For a standard entry, run one process that reads the entry, removes it, and
   adds it again with the same command, the same environment values, and
   `--close-tabs-on-disconnect` after `--extension`. The process prints no
   value. It gives the values only to the `mcp add` command of the client, as
   arguments, in the same way as the first registration. If the add fails, add
   the entry again with the original arguments in the same process. If that also
   fails, the registration is gone: tell the user, and start the setup again
   with a new copy of the token.
4. For any other entry, and when you cannot establish that the entry is
   standard, do not remove it: a remove and an add lose its other arguments and
   settings. Ask the user to add `"--close-tabs-on-disconnect"` after
   `"--extension"` in the argument list of the entry by hand. For Claude Code,
   the entry is `mcpServers.playwright` in `~/.claude.json`, or in
   `.claude.json` in the directory that `CLAUDE_CONFIG_DIR` gives. For Codex,
   the entry is the `[mcp_servers.playwright]` table in `config.toml`. Do not
   display these files: they hold the token.
5. Check that the stored entry has the same command, arguments, and settings as
   before, with `--close-tabs-on-disconnect` after `--extension`. Then do
   "Optional: block `browser_close`", and ask for the restart.

## Optional: block `browser_close`

`browser_close` ends the connection. The next browser tool call then makes a new
connection, with a new blank tab in a new tab group. The pages of the old group
are closed, or without `--close-tabs-on-disconnect` they stay in a gray group.
An agent does not need the tool: it closes an extra tab with `browser_tabs`, it
keeps the last tab of the session open, and the connection ends with the
session.

Ask the user if the client must block the tool, also when the registration is
already correct. If the user agrees, do this after the registration and before
the restart:

- Claude Code: add `mcp__playwright__browser_close` to the `permissions.deny`
  list of the user settings file. The file is `~/.claude/settings.json`, or
  `settings.json` in the directory that `CLAUDE_CONFIG_DIR` gives. Keep every
  other key and every other rule. The file can hold secrets in `env`, so change
  it with a command that displays nothing from the file, or ask the user to add
  the rule with `/permissions`. The rule applies in a new session, also in the
  `bypassPermissions` mode. The tool is then not in the tool list.
- Codex: add `disabled_tools = ["browser_close"]` to the
  `[mcp_servers.playwright]` table in `config.toml`, directly below the table
  header, with a command that displays nothing from the file. First read
  `disabled_tools` and `enabled_tools` from `codex mcp get playwright --json`.
  If `disabled_tools` has a list, add `browser_close` to that list. If the tool
  is in that list already, or `enabled_tools` has a list without the tool, the
  tool is blocked: change nothing. Then check with
  `codex mcp get playwright --json` that one of these two conditions is true. A
  later `codex mcp add` removes both lists. Step 3 of the Codex branch keeps
  them.

## Verification after restart

Follow the reference's live browser verification for either client, adapting
tool discovery to the actual host rather than assuming Claude's tool namespace.
Discover the Playwright `browser_navigate` and `browser_tabs` tools. If
unavailable, inspect `claude mcp list` or `codex mcp list` with redaction. Do
not use a different browser integration to claim success.

Before the navigation, call `browser_tabs` with `action: "list"`. If the list
has a page that is not blank, the session already controls a tab, and a
navigation replaces the page in that tab. In that case, open a new tab for the
test with `browser_tabs` and `action: "new"`, and afterward close only that tab
with `action: "close"`.

Navigate to `https://example.com`, check the `Example Domain` title and tab
listing, and ask the user to confirm the tab is in their normal Chrome window
and selected profile. An empty separate profile is a failure. Do not call
`browser_close`, and do not close the last tab of the session: after either one,
the next browser tool call opens a new tab group. On a new connection, leave the
test tab open. It is the first tab of the session. If the user asked for the
block of `browser_close`, check that the session has no `browser_close` tool. If
the registration has `--close-tabs-on-disconnect`, tell the user that the tab
group of the session closes when this session ends, and that a group that stays
is a failure in the reference's failure table. Report setup complete only after
these checks pass; otherwise report configured and awaiting restart or browser
verification. Approve no browser permission prompt on the user's behalf.

Token rotation, connection timeouts, missing extensions, wrong profiles, and
nonstandard Chrome paths follow the reference's failure table, using the
selected client's CLI. Keep `.playwright-mcp/` logs and snapshots ignored by
Git. Preserve the reference's warning that the token bypasses manual connection
approval and may be stored in plaintext.

The failure table gives `PLAYWRIGHT_MCP_EXECUTABLE_PATH` for a nonstandard
location. That variable sets only the Chrome executable. For a confirmed
nonstandard Chrome user data directory, add `--user-data-dir <path>` after
`--extension` in the server arguments. This comes from the source of
`@playwright/mcp` 0.0.86 and has no live test.

## Client documentation

- [https://learn.chatgpt.com/docs/extend/mcp](https://learn.chatgpt.com/docs/extend/mcp)
- [https://code.claude.com/docs/en/mcp](https://code.claude.com/docs/en/mcp)
