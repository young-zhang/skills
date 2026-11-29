---
name: setup-playwright
description: Use when setting up, repairing, or verifying Playwright MCP Extension for Codex or Claude Code to control the user's normal Chrome profile with its existing logins and cookies.
---

# Set up Playwright MCP Extension

Configure a user-scoped stdio MCP server named `playwright` that runs `npx
@playwright/mcp@latest --extension`. Use the requested client, or the current
client if unspecified. Configure both clients only when requested. The goal is
the user's normal Chrome profile, with existing logins and cookies, without a
remote debugging port or an empty browser profile.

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
servers and settings. On Windows, a registration with the command `cmd` and the
arguments `/c npx @playwright/mcp@latest --extension` is also correct. Ask
before changing a shared project `.mcp.json`.

`claude mcp get playwright` prints the stored token. Redact its output on every
call, as step 6 of the reference does. This includes the calls in step 4.

Use native PowerShell on Windows if Bash is unavailable. The registration
command, assuming the normalized token was securely delivered to this process:

```powershell
claude mcp add -s user playwright -e "PLAYWRIGHT_MCP_EXTENSION_TOKEN=$env:PLAYWRIGHT_MCP_EXTENSION_TOKEN" -- npx @playwright/mcp@latest --extension
```

In POSIX shells, use the reference command with the delivered token variable; do
not paste a literal secret into an `INPUT=` assignment in a tool call.

After registration, ask the user to restart Claude Code and to invoke this skill
again for verification. This replaces the messages in "Steps for the user" in
the reference. Those messages refer to a file name that the user does not have.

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
3. Keep a correct entry. Remove an incorrect user entry with `codex mcp remove
   playwright`. Treat only an explicit not-found result as absence. Preserve
   unrelated configuration. If the installed CLI differs, check `codex mcp add
   --help`; if unavailable, report the limitation rather than configuring Claude
   instead.
4. Register the server with the securely delivered token. On Windows:

   ```powershell
   codex mcp add playwright --env "PLAYWRIGHT_MCP_EXTENSION_TOKEN=$env:PLAYWRIGHT_MCP_EXTENSION_TOKEN" -- npx @playwright/mcp@latest --extension
   ```

   On Linux/macOS:

   ```bash
   codex mcp add playwright --env "PLAYWRIGHT_MCP_EXTENSION_TOKEN=$PLAYWRIGHT_MCP_EXTENSION_TOKEN" -- npx @playwright/mcp@latest --extension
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
   `@playwright/mcp@latest --extension`, the nonempty matching token, and any
   required profile/executable variables. Emit a redacted summary only. A
   connected server status does not establish that the extension token works.
7. Ask the user to restart the actual Codex client owning the MCP connection,
   then invoke this skill again for verification. Restarting a separate CLI need
   not refresh an IDE or desktop session. Stop until the restarted session
   exposes the server's tools.

## Verification after restart

Follow the reference's live browser verification for either client, adapting
tool discovery to the actual host rather than assuming Claude's tool namespace.
Discover the Playwright `browser_navigate`, `browser_tabs`, and `browser_close`
tools. If unavailable, inspect `claude mcp list` or `codex mcp list` with
redaction. Do not use a different browser integration to claim success.

If the session already controls a tab, a navigation replaces the page in that
tab. In that case, open a new tab for the test with `browser_tabs` and `action:
"new"`, and afterward close only that tab with `action: "close"` in place of
`browser_close`.

Navigate to `https://example.com`, check the `Example Domain` title and tab
listing, and ask the user to confirm the tab is in their normal Chrome window
and selected profile. An empty separate profile is a failure. Close the test
connection with `browser_close` while preserving unrelated tabs. Report setup
complete only after these checks pass; otherwise report configured and awaiting
restart or browser verification. Approve no browser permission prompt on the
user's behalf.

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
