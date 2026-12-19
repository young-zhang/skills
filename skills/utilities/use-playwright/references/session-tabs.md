# Session tabs of Playwright MCP in extension mode

This document gives the reasons for the rules in `SKILL.md`. It applies to a
Playwright MCP server that runs with `--extension` and controls the user's
normal Chrome through the Playwright Extension. "What was tested" at the end
says which statements come from a test and which come from the source code.

## Signs of a problem

| Sign                                                                                                     | Cause                                                                                                                |
|----------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------|
| A blank tab in a gray tab group stays in Chrome after each agent session or each job run.                | The server ran without `--close-tabs-on-disconnect`.                                                                 |
| In a long conversation, a request opens a new tab group, and the agent does not use the tab from before. | The connection ended, or its last tab closed. See "Why a new tab group opens in a long conversation".                |
| More Playwright MCP servers run than agent sessions and jobs.                                            | A process that started a server did not stop it. See "Find a leftover server".                                       |
| Tabs of a job stay open although the server has `--close-tabs-on-disconnect`.                            | The server process did not exit. See "Scripts and jobs".                                                             |
| Chrome comes to the front while the user works in another program.                                       | A new connection activates its tab and focuses the Chrome window. `--background` tells the extension not to do this. |

## How a connection works

1. Claude Code and Codex CLI start the registered server as a child process of
   each agent process. The server uses the standard input and output of its
   process. Each agent process therefore normally has its own server. A script
   that runs outside an agent session starts its own server.
2. The server connects to Chrome at the first browser tool call, not when it
   starts. It opens the connect page of the extension as a new tab. With a token
   that matches, that tab navigates to `about:blank` and becomes the first tab
   of the connection. The extension puts the tab in a new tab group.
3. Each tab of the connection is in that tab group: a tab that the agent opens
   with `browser_tabs`, a tab that a page of the connection opens, and a tab
   that the user moves into the group. A tab that the user moves out of the
   group leaves the connection.
4. `browser_tabs` with `action: "list"` shows the tabs of the connection, not
   the other tabs of Chrome. It opens a blank tab when the connection has no
   tab.
5. The connection stays until the server process stops or a client calls
   `browser_close`. The registration of the `setup-playwright` skill sets no
   idle time limit, so a pause between two requests does not end the connection.
6. When the connection ends, the extension closes the tabs of the tab group if
   the server ran with `--close-tabs-on-disconnect`. Without the option, the
   tabs stay, and the tab group turns gray. A later connection does not control
   those tabs, unless its server takes over the group with `--resume-session`.
   The user closes them by hand.

The environment variable `PLAYWRIGHT_MCP_CLOSE_TABS_ON_DISCONNECT` with the
value `true` or `1` has the same effect as the option.

If the user ends the connection on the status page of the extension, the tabs
stay open, also with the option.

## Why a new tab group opens in a long conversation

There are four causes. Each one ends with a new blank tab in a new tab group.

1. The agent called `browser_close`. In extension mode, this tool ends the
   connection. The next browser tool call makes a new connection. With
   `--close-tabs-on-disconnect`, the tabs of the old connection close. Without
   it, they stay in a gray group. The `setup-playwright` skill can block this
   tool in the client.
2. The agent closed the last tab of the connection. The connection stays, but
   Chrome removes a tab group that has no tab. The next tab goes into a new
   group.
3. The client started a new agent process, for example when it resumed the
   conversation. The new process starts a new server. When the old process
   stops, its server stops too. The new connection cannot control the tabs of
   the old one. This was observed one time with T3 Code, a desktop program that
   runs Claude Code: after the user interrupted a turn and sent a new message,
   the program started a new `claude` process with `--resume`. The old process
   and its server were gone, and the new process had a new server.
4. The connection dropped. For example, Chrome restarted, or the service worker
   of the extension restarted.

A page that crashed can have the same result as cause 2. At the next tool call,
the server closes the tab of the crashed page and opens a blank tab. If the
crashed tab was the only tab, the blank tab goes into a new group.

The rules prevent causes 1 and 2. The agent cannot prevent causes 3 and 4, and
it must open the page again after them. What stays in Chrome is different for
each cause:

- After cause 3, with `--close-tabs-on-disconnect`, the old tabs close when the
  old server stops, and no gray group stays.
- After a restart of the service worker, the extension closes the tab groups of
  the connections that had the option, and it turns the other groups gray.
- After a restart of Chrome, the extension has no record of the old connections,
  and it closes nothing. Tabs that Chrome opens again after the restart stay
  open.

## Shared connections

A server that a client starts as a child process has one client and one current
tab. Agents that use the same server, for example subagents in one agent
process, use the same tabs and the same current tab. `browser_tabs` with
`action: "select"` changes the current tab for all of them.

A browser task has more than one tool call, for example a snapshot and then a
click. If a second agent selects a tab or navigates between two calls of the
first agent, the first agent acts on the wrong page. A rule of one tool call at
a time does not prevent this. Let one agent finish its browser task before
another agent starts one.

An agent in another client process normally has its own server, its own
connection, and its own tab group. Each such agent opens a new tab group, so the
rules tell the agent to do the browser work in its own session when it can.

## Scripts and jobs

The tabs close only when the connection ends, and the connection of a script
ends when its server process exits. A job that leaves its server process in
operation leaves its tabs open, and each later run adds one more server and one
more tab group.

- Close the MCP client in a `finally` block, or its equivalent. The MCP
  specification tells a client to close the standard input of the server first,
  and to stop the process only if it does not exit. In the test, the server
  exited about 200 ms after its standard input closed.
- Wait for the server process to exit, with a time limit. If the time limit
  passes, stop the server process and the processes between the script and it.
  `npx` starts the server as a child process. On Windows, the test found a chain
  of four processes: `cmd.exe`, `node.exe`, `cmd.exe`, and `node.exe`. The last
  one is the server. A stop of only the first process can leave the server, and
  the server has the connection.
- Do not stop the child processes of the server, for example with `taskkill /T`.
  The server starts the Chrome program to open the connect page. If Chrome was
  not open, that process becomes the browser of the user, and it is a child
  process of the server.
- A job must not take over a tab group that another connection left. The server
  reads its options in this order: the file that `--config` gives, the
  environment, and the command line. A later source overrides an earlier one.
  For this reason, the job leaves out `--resume-session` and sets
  `PLAYWRIGHT_MCP_RESUME_SESSION=false`, which also overrides `resumeSession` in
  a configuration file.
- If the process that started the server is killed, the standard input of the
  server closes, and the server exits. In the test, the server processes were
  gone within a few seconds, and the tab was closed.
- A page that asks before it closes ("Leave site?", the `beforeunload` event)
  can prevent the close of its tab. Save or discard the changes in the page
  before the server stops.
- `--background` tells the extension not to activate the tab and not to focus
  the Chrome window when the job connects.

To check a job:

1. Ask the user to look at the tab groups in Chrome before the run. An agent
   cannot see the tabs of another connection.
2. Run the job one time.
3. Ask the user to check that Chrome has no new tab and no new gray tab group.
   Check with the commands in "Find a leftover server" that no server process of
   the job is left.

## Find a leftover server

These commands list each Playwright MCP server process with the processes that
started it. A server whose list of parents has a client program, such as
`claude` or `codex`, belongs to a session that can still be open. Do not stop
it: the session loses its browser tools.

A server whose list of parents has no client program can be a leftover. It can
also be a server that the user started on purpose, for example a server with
`--port`. Stop it only when you know which job started it and that the job is
finished, or when the user confirms. Stop only the server process, not its child
processes: Chrome can be one of them. With `--close-tabs-on-disconnect`, the
tabs of the server close when it stops.

Windows, in PowerShell:

```powershell
$all = Get-CimInstance Win32_Process; $ids = @{}; $all | ForEach-Object { $ids[[int]$_.ProcessId] = $_.Name }
$all | Where-Object { $_.Name -eq 'node.exe' -and $_.CommandLine -match '@playwright[\\/]mcp[\\/]cli\.js' } | ForEach-Object { $chain = @(); $id = [int]$_.ParentProcessId; while ($ids.ContainsKey($id) -and $chain.Count -lt 8) { $chain += $ids[$id]; $id = [int]($all | Where-Object ProcessId -eq $id).ParentProcessId }; '{0}  started {1:HH:mm}  parents: {2}' -f $_.ProcessId, $_.CreationDate, ($chain -join ' < ') }
```

Linux and macOS, in a POSIX shell:

```sh
for pid in $(pgrep -f 'playwright[-/]mcp'); do
  line="$pid  started $(ps -o lstart= -p "$pid")  parents:"; p=$pid
  while p=$(ps -o ppid= -p "$p" | tr -d ' ') && [ -n "$p" ] && [ "$p" -gt 0 ]; do
    line="$line $(ps -o comm= -p "$p") <"; done
  echo "${line% <}"
done
```

On Windows, the list of parents stops at a parent that no longer runs. On Linux
and macOS, a process whose parent stopped has the first process of the system,
or of the user session, as its parent. The POSIX command prints one line for
each process whose command line matches, so one server can give more than one
line.

## Alternatives that the rules do not use

- **`--resume-session` with `--session-name <title>`.** A server with these
  options takes over a gray tab group that an earlier connection left, if
  exactly one free gray group has that title. It reuses the tabs. The rules do
  not use it for agent sessions for two reasons. It needs the tabs to stay after
  a connection, so it does not work together with `--close-tabs-on-disconnect`:
  with both options, the tabs of the group that the server took over close at
  the next disconnect. And all sessions of one registration have the same title,
  so two sessions at the same time leave two gray groups, and then no server
  takes over a group. It can fit one job that has its own session name, whose
  runs never overlap, and that runs without `--close-tabs-on-disconnect`, so
  that its tabs stay in Chrome between the runs.
- **One server for all agents, over HTTP (`--port`).** By default, the server
  makes a separate browser connection for each HTTP client, which changes
  nothing. With `--shared-browser-context`, all clients use one connection and
  its tabs. Each client has its own current tab, and the connection ends when
  the last client disconnects. The rules do not use it: the user must start and
  stop that server, and agents that work at the same time use the same tab group
  and can change the pages of each other.
- **`playwright-cli`.** This program can attach to Chrome through the extension
  (`attach --extension`) and can close the tabs when it detaches
  (`detach --close-tabs`). It is not an MCP server: the agent runs shell
  commands. `@playwright/mcp` does not install it, so it needs a separate
  installation and other rules.
- **Close the blank tab with `browser_tabs` before the server stops.** Each
  script must do this, and it does not run when a script exits early.
  `--close-tabs-on-disconnect` also closes the tabs after an early exit.
- **Stop the servers that run.** Each server that has a client program as a
  parent belongs to a session. Without `--close-tabs-on-disconnect`, a stop of
  the server leaves a gray tab group. With the option, a server that stops
  leaves nothing. Stop only a leftover server.

## What was tested

The tests ran on Windows 11 with Node.js 24.22.2, `@playwright/mcp` 0.0.88,
Playwright Extension 0.7.0, Claude Code 2.1.353, and Codex CLI 0.178.0. A test
script started its own server with the token and the profile of a registration
that works. To find a leftover tab, the test started a second server with
`--resume-session` and the same `--session-name`. The test did not read the tab
list of Chrome. In the results, "the tab stayed" means that the second server
had the tab of the first server. "The tab closed" means that the second server
started with only a blank tab.

These results were observed:

- Without `--close-tabs-on-disconnect`, the tab of a connection stayed after the
  server stopped. With the option, the tab closed when the server stopped, when
  the process that started the server was killed, and when the client called
  `browser_close`.
- After `browser_close`, the next browser tool call made a new connection.
- After the last tab closed, the connection stayed. The next `browser_tabs` call
  with `action: "list"` opened a blank tab.
- Two navigations with a pause of 75 seconds between them used one connection
  and one tab.
- With `--resume-session` and `--close-tabs-on-disconnect`, the tabs of the
  group that the server took over closed at the disconnect.
- Without `--background`, the Chrome window came to the front at the connection.
  With `--background`, one measurement showed no change of the foreground
  window. The user worked on the computer during the test, so this result has
  low confidence.
- The PowerShell command in "Find a leftover server" listed two servers with
  their parents. The POSIX command ran on Ubuntu 24.04 with a process that had
  the package name in its command line, not with a server.
- In the Claude Code session logs of the test computer, 24 sessions used the
  Playwright browser tools. 5 of them called `browser_close`, 18 times in total.
  No session started a Playwright MCP server from a shell command.

These statements come from the source code of the same versions, or from their
help text. They were not tested:

- A tab that a page of the connection opens, and a tab that the user moves into
  or out of the tab group.
- A new tab group after the last tab closed, and a page that crashed.
- A disconnect on the status page of the extension, a restart of Chrome, and a
  restart of the service worker of the extension.
- A `--resume-session` server when two free gray groups have the title.
- The HTTP server, `--shared-browser-context`, and `playwright-cli`.
- A stop of only the first process of a server, and a server that starts Chrome
  because Chrome is not open.
- The order of the option sources, and `PLAYWRIGHT_MCP_RESUME_SESSION=false`.
- A page with a `beforeunload` dialog.
- A server on Linux or macOS.

The source code is in `lib/background.mjs` and `lib/ui/connect.js` of the
installed extension, and in `playwright-core/lib/coreBundle.js` of the installed
`@playwright/mcp` package. Run `npx @playwright/mcp@latest --help` for the
options of the server.
