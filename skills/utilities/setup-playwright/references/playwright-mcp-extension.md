# Playwright MCP Extension Setup

This file is a set of instructions for Claude Code. It configures Playwright MCP
to control a running Chrome browser through Playwright Extension. Playwright
uses the logins and cookies of the Default Chrome profile. It does not start a
separate browser with an empty profile, and Chrome needs no debug port.

The user provides one value: `PLAYWRIGHT_MCP_EXTENSION_TOKEN`. Claude Code does
the rest of the configuration. The user then restarts Claude Code.

## Steps for the user

1. Install Playwright Extension in the Default profile of Chrome:
   [https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm)
2. Click the extension icon in Chrome. A status page opens.
3. Copy the token from the status page. Each extension installation generates
   its own token, so a token from another computer fails.
4. Send this message to Claude Code, with this file available on the computer:

   ```
   Follow the instructions in "Playwright MCP Extension.md". Token: <TOKEN>
   ```

5. Restart Claude Code when Claude Code asks for a restart.
6. Send this message to the new session:

   ```
   Run the section "Verify after the restart" in "Playwright MCP Extension.md".
   ```

## Instructions for Claude Code

### Rules

- Do not write the token to a project file, a `.mcp.json` file, a note, or a
  commit.
- Do not repeat the token in a reply.
- Do not add a `mcpServers` entry to `~/.claude/settings.json`. On Claude Code
  2.1.316, `claude mcp add -s user` writes to `~/.claude.json`, and the running
  server used the arguments from that file. It did not use a different entry in
  `~/.claude/settings.json`.
- Stop and report to the user if a check in this section fails. Do not start the
  next step.

### Step 1: Normalize the token

The copy button on the status page copies the full text
`PLAYWRIGHT_MCP_EXTENSION_TOKEN=<value>`. The user can send that text or only
the value. Remove the prefix if it is present:

```bash
INPUT='<text from the user>'
TOKEN="${INPUT#PLAYWRIGHT_MCP_EXTENSION_TOKEN=}"
```

If the result is empty, stop and ask the user for the token.

### Step 2: Check the prerequisites

Run:

```bash
claude --version
node --version
npx --version
```

`@playwright/mcp` 0.0.88 declares `"node": ">=20"` in its `package.json`. A
later version can need a later Node.js. `npm view @playwright/mcp engines` shows
the requirement of the current version. If Node.js is older than the requirement
or a command is not found, stop and report it.

Find the Chrome user data directory and the profiles that have the extension:

```bash
case "$(uname -s)" in
  Darwin) CHROME_DIR="$HOME/Library/Application Support/Google/Chrome" ;;
  Linux)  CHROME_DIR="$HOME/.config/google-chrome" ;;
  *)      CHROME_DIR="$LOCALAPPDATA/Google/Chrome/User Data" ;;
esac
ls -d "$CHROME_DIR"/*/Extensions/mmlmfjhmonkocbjadbfplnigmagldckm
```

Use the result as follows:

| Result of `ls -d`              | Action                                       |
|--------------------------------|----------------------------------------------|
| Only `Default` is listed       | Use the command in step 5 with no change.    |
| `Default` and other profiles   | Add the profile variable in step 5.          |
| `Default` is not listed        | Stop. Ask the user to install it in Default. |
| The command finds no directory | Stop. Ask the user to install the extension. |

`@playwright/mcp` 0.0.88 uses the profile directory `Default`, unless
`--profile-dir-name` or `PLAYWRIGHT_MCP_PROFILE_DIR_NAME` gives another
directory. It does not search the other profiles. For this reason, the profile
variable in the table only makes the selection explicit. If the extension is not
in the selected profile, the first browser tool call fails with
`Playwright Extension not found in ...`. With `PLAYWRIGHT_MCP_EXECUTABLE_PATH`,
the server does not make this check, and the call fails with the connection
timeout.

### Step 3: Disable the marketplace plugin

The `playwright@claude-plugins-official` plugin starts `@playwright/mcp@latest`
without `--extension`, so it opens a separate browser. Disable it:

```bash
claude plugin disable playwright@claude-plugins-official
```

The message `is already disabled` and exit status 1 are correct results here.
The same message appeared in a test on a configuration with no plugins
installed. Report any other error.

### Step 4: Examine existing entries

Run:

```bash
claude mcp get playwright
```

If the command finds no server, go to step 5.

The actions below remove the entry. If the user gave no new token, and the entry
in the user config works and only lacks `--close-tabs-on-disconnect`, do not use
the actions below. Use "Add the option to an existing registration" in
`SKILL.md`. That section keeps the token, the other arguments, and the other
settings of the entry.

Read the `Scope` line and do the action for that scope:

| Scope in the output | Action                                                 |
|---------------------|--------------------------------------------------------|
| User config         | Run `claude mcp remove playwright -s user`.            |
| Local config        | Run `claude mcp remove playwright -s local`.           |
| Project config      | Stop. Ask the user how to change the `.mcp.json` file. |

Run `claude mcp get playwright` again and repeat this step until it finds no
server. An entry in another scope can replace the entry from step 5. If `claude
mcp add` reports that the server already exists, this step is not complete.

### Step 5: Add the server

Run this command for the usual case, where only `Default` has the extension:

```bash
claude mcp add -s user playwright -e PLAYWRIGHT_MCP_EXTENSION_TOKEN="$TOKEN" -- npx @playwright/mcp@latest --extension --close-tabs-on-disconnect
```

If other profiles also have the extension, run this command. It states the
profile `Default`:

```bash
claude mcp add -s user playwright -e PLAYWRIGHT_MCP_EXTENSION_TOKEN="$TOKEN" -e PLAYWRIGHT_MCP_PROFILE_DIR_NAME=Default -- npx @playwright/mcp@latest --extension --close-tabs-on-disconnect
```

Shell state does not always persist between Bash tool calls. Set `TOKEN` in the
same call as this command.

`--close-tabs-on-disconnect` makes the extension close the tabs of the session
when the connection ends. Without it, each connection leaves its tabs in a gray
tab group. If the user does not want the option, leave it out of the command,
and out of the expected output in step 6.

### Step 6: Check the stored entry

Run:

```bash
claude mcp get playwright | sed -E 's/(PLAYWRIGHT_MCP_EXTENSION_TOKEN=).*/\1<redacted>/'
```

The output must show these values:

```
Scope: User config (available in all your projects)
Command: npx
Args: @playwright/mcp@latest --extension --close-tabs-on-disconnect
PLAYWRIGHT_MCP_EXTENSION_TOKEN=<redacted>
```

`Status: Connected` does not prove that the token is correct. It appeared in a
test with a dummy token. Only the browser test in the next section checks the
token and the extension.

### Step 7: Ask for the restart

Claude Code connects to MCP servers when a session starts, so the Playwright
tools are not available in this session. Tell the user to restart Claude Code
and to send the verification message from "Steps for the user". End the session
here.

## Verify after the restart

Run these checks in the new session:

1. Load `mcp__playwright__browser_navigate` and `mcp__playwright__browser_tabs`.
   If the tools are deferred, use ToolSearch. If they do not exist, run
   `claude mcp list` and use the failure table below.
2. Call `mcp__playwright__browser_tabs` with `action: "list"`. If the list has a
   page that is not blank, open a new tab with `action: "new"` for this test. A
   navigation replaces the page in the current tab. Then call
   `mcp__playwright__browser_navigate` with `https://example.com`. The result
   must show `Page URL: https://example.com/` and `Page Title: Example Domain`.
3. Call `mcp__playwright__browser_tabs` with `action: "list"`. The result must
   list the Example Domain tab.
4. Ask the user to confirm that the Example Domain tab appears in their normal
   Chrome window, with their usual extensions and profile. An empty, separate
   Chrome window means that the setup failed.
5. Leave the Example Domain tab open. If you opened it as a new tab in step 2,
   close only that tab with `action: "close"`. Do not call
   `mcp__playwright__browser_close`, and do not close the last tab of the
   session. After either one, the next browser tool call opens a new tab group.
   With `--close-tabs-on-disconnect`, the tab closes when the session ends.

Report the setup as complete only if all of these checks pass. A permission
prompt can appear at the first tool call. The user must approve it.

## Failures

| Symptom                                              | Cause                                                                                                                                                        | Action                                                                                                                                                |
|------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Playwright extension did not connect within 30s`    | The token does not match, the extension is disabled, the wrong profile opened, or the server has no token and the user did not allow the connection in time. | Check `chrome://extensions`. Run step 6. Copy the token again, then repeat steps 4 to 7.                                                              |
| The connect page shows `Invalid token provided.`     | The token does not match the token in this extension installation.                                                                                           | Copy the token from the status page, then repeat steps 4 to 7.                                                                                        |
| `Playwright Extension not found in ...`              | The extension is not in the selected profile, or Chrome uses a nonstandard directory.                                                                        | Install the extension in Default. For a nonstandard location, add `-e PLAYWRIGHT_MCP_EXECUTABLE_PATH=<path>` in step 5.                               |
| `executable not found`                               | Chrome is not at a standard location.                                                                                                                        | Add `-e PLAYWRIGHT_MCP_EXECUTABLE_PATH=<path>` in step 5.                                                                                             |
| A tab picker appears and the tool call waits         | The server process has no token.                                                                                                                             | Run step 6. Without a token, the user must allow the connection on the connect page before the connection timeout, which is 30 seconds by default.    |
| A separate Chrome window opens with an empty profile | The active server has no `--extension`.                                                                                                                      | Run `claude plugin list --json` and `claude mcp get playwright`. Repeat steps 3 to 7.                                                                 |
| The Playwright tools are not in the session          | The session started before the change, or the server failed to start.                                                                                        | Restart Claude Code. Run `claude mcp list`.                                                                                                           |
| Blank tabs in gray tab groups stay after a session   | The server ran without `--close-tabs-on-disconnect`, or the user disconnected the session in the extension.                                                  | Wait some seconds. Read the arguments of the entry with the command of step 6. If the option is missing and the user wants it, add it as step 4 says. |

If the user clicks "Generate new token" on the status page, the stored token
stops working. Copy the new token and repeat steps 4 to 7.

A gray tab group from a session that ran without `--close-tabs-on-disconnect`
stays in Chrome. The user closes these groups by hand.

## How the connection works

1. Claude Code starts
   `npx @playwright/mcp@latest --extension --close-tabs-on-disconnect` as a
   stdio MCP server. `npx` can download a newer package version when one is
   released.
2. The server starts a local WebSocket relay on a random port.
3. The server runs the Chrome executable with a `connect.html` page of the
   extension as the URL. That URL contains the relay address and the token.
4. If Chrome is already running, Chrome normally opens the URL as a tab in the
   running process. This setup needs no `--remote-debugging-port` flag.
5. The extension compares the token in the URL with the token in its
   `localStorage`. If they match, the connect page skips the tab picker and
   connects its own tab. The tab navigates to `about:blank` and becomes the
   first tab of the session. The extension puts the tabs of the session in one
   tab group.
6. The extension connects to the relay and calls `chrome.debugger.attach` on
   that tab. The relay sends Chrome DevTools Protocol commands to the tab
   through `chrome.debugger.sendCommand`.
7. When the connection ends, the extension closes the tabs of the session if the
   server ran with `--close-tabs-on-disconnect`. Without the option, the tabs
   stay, and the tab group turns gray. The connection ends when the server
   process stops, and when a client calls `browser_close`. After
   `browser_close`, the next browser tool call makes a new connection, with a
   new blank tab in a new tab group.

## Limits and risks

- Playwright starts in the connect tab, not in one of the open tabs. It has the
  logins of the profile, but it does not start on the page the user has open.
- The extension has the `debugger` and `<all_urls>` permissions. The token skips
  the manual approval step, and it is stored as plain text in `~/.claude.json`.
  It also appears in the transcript of the setup session. A local program that
  has the token can connect without an approval. If the token is exposed,
  generate a new one on the status page and repeat steps 4 to 7.
- The server writes page snapshots and console logs to `.playwright-mcp/` in the
  working directory. Add that directory to `.gitignore` in a Git repository.
- With `--close-tabs-on-disconnect`, each tab in the tab group of the session
  closes when the connection ends. This includes a tab that a page of the
  session opened, and a tab that the user moved into the group. A tab that the
  user moved out of the group stays open.

## Tested versions

This procedure was tested on Windows 11 with Claude Code 2.1.316, Node.js
24.15.0, `@playwright/mcp` 0.0.83, and Playwright Extension 0.4.0. The live
browser test and the commands in steps 1 to 6 ran on this configuration. The
commands that changed the configuration used a temporary `CLAUDE_CONFIG_DIR`.
The live browser test used the existing configuration, not a configuration that
these commands created.

These items were not run in that test. Their descriptions come from reading the
code of those versions:

- macOS and Linux. The Chrome directories in step 2 come from the Playwright
  source code.
- `PLAYWRIGHT_MCP_PROFILE_DIR_NAME` and `PLAYWRIGHT_MCP_EXECUTABLE_PATH` in a
  live browser connection.
- The failure messages in the failure table.
- The `Local config` and `Project config` scope labels in step 4. They were not
  observed in a test.

The option `--close-tabs-on-disconnect` was tested on Windows 11 with Node.js
24.22.2, `@playwright/mcp` 0.0.88, Playwright Extension 0.7.0, Claude Code
2.1.353, and Codex CLI 0.178.0. A test script started its own server with the
token and the profile of an existing registration. The profile was
`PLAYWRIGHT_MCP_PROFILE_DIR_NAME=Profile 1`, and only that profile had the
extension. To find a leftover tab, the test started a second server with
`--resume-session` and the same `--session-name`. That server takes over a
leftover tab group, and it starts with a blank tab when no group is left. These
results were observed:

- Without the option, the tab of a session stayed after the server stopped.
- With the option, the tab closed when the server stopped, when the process that
  started the server was killed, and when the client called `browser_close`.
  After the kill, the server processes stopped within a few seconds.
- A registration was changed with `claude mcp remove` and `claude mcp add` in a
  temporary `CLAUDE_CONFIG_DIR`, and with `codex mcp remove` and `codex mcp add`
  in a temporary `CODEX_HOME`. The new entry had the same token and the same
  profile variable.

The setup skill can block the `browser_close` tool in the client. With the same
versions, these results were observed:

- Claude Code in the `bypassPermissions` mode, with
  `mcp__playwright__browser_close` in `permissions.deny`: the session had the
  other Playwright tools and did not have `browser_close`.
- Codex CLI stored `disabled_tools = ["browser_close"]` in the
  `[mcp_servers.playwright]` table and showed it in
  `codex mcp get playwright --json`. A later `codex mcp add` for the same server
  removed the setting.

A Codex session with the setting was not checked for the tool. The Codex source
code removes each tool in `disabled_tools` from the tools of the server.

These items about the option were not run. Their descriptions come from the code
of Playwright Extension 0.7.0:

- A tab that the user moves into the tab group of a session, or out of it.
- A tab that a page of the session opens.
- macOS. On Linux, with the same versions of `@playwright/mcp` and the
  extension, one run of a script with the option left no tab.
