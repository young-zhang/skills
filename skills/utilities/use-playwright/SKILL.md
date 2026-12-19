---
name: use-playwright
description: Rules for controlling the user's normal Chrome with the Playwright MCP server in extension mode, as the setup-playwright skill registers it. Use before the first Playwright MCP browser tool call of a session, before another agent gets browser work, and before writing a script or a scheduled job that starts its own Playwright MCP server, so that the work stays in one tab group, no blank tabs stay in Chrome, and no second server starts for the browser work of a session.
---

# Use Playwright MCP in extension mode

These rules apply to a Playwright MCP server that runs with `--extension` and
controls the user's normal Chrome. The `setup-playwright` skill registers such a
server. The rules do not apply to a server that starts its own browser. For that
server, `browser_close` is the correct end of the work.

[references/session-tabs.md](references/session-tabs.md) gives the reason for
each rule, the signs of a failure, the commands that find a leftover server, and
the alternatives. Read it when a rule does not fit the task, and before you
write a script that starts its own server.

## How the tabs behave

- Claude Code and Codex CLI start the registered server as a child process of
  each agent process. Each agent process therefore normally has its own server.
- The first browser tool call of a server makes one connection to Chrome. The
  connection has one tab group that starts with one blank tab.
- Each new connection has a new tab group. A connection ends when the server
  process stops, and when a client calls `browser_close`.
- With `--close-tabs-on-disconnect`, the tabs of the group close when the
  connection ends. Without it, they stay in a gray tab group.
- Chrome removes a tab group when its last tab closes. The next tab of the same
  connection then goes into a new group.
- `browser_tabs` with `action: "list"` shows only the tabs of this connection.
  It opens a blank tab when the connection has no tab.

## Rules in an agent session

1. For the browser work of the session, use the browser tools that the client
   registered. Load them if they are deferred. While they are available, do not
   start another Playwright MCP server for that work from a shell or a script.
   If they are missing, use the `setup-playwright` skill. A job script that you
   write or test is a different case: it starts its own server, by the rules for
   a script below.
2. Keep one work tab for the life of the connection, and navigate in it for each
   request. On a new connection, the work tab is the blank tab. When you do not
   know which tabs the connection has, for example at the first request or after
   the conversation was summarized, call `browser_tabs` with `action: "list"`.
3. Open another tab only when the task needs two pages at the same time, or when
   a skill needs a tab of its own, such as `discover-api`. Close that tab when
   its task is done. Read its index from a tab list immediately before the
   close, because an index changes when a tab closes.
4. Do not close the last tab of the connection, and do not call `browser_close`.
   After either one, the next request opens a new tab group. If a tab that you
   must close is the last tab, first open a new tab with `action: "new"`, and
   then close the other tab.
5. Do not close the work tab at the end of a task. With
   `--close-tabs-on-disconnect`, the tabs close when the session ends. If the
   user reports gray tab groups that stay after sessions, use the
   `setup-playwright` skill to check the registration. Add the option only if it
   is missing and the user wants it.
6. Let one agent at a time use a connection. Agents that use the same server,
   for example subagents in one agent process, use the same tabs and the same
   current tab. Let one agent finish its browser task before another agent
   starts one.
7. A tab that the user moves into the tab group belongs to the connection and
   closes with it. When the user wants to keep a page after the session, tell
   the user to move its tab out of the group.
8. If the tab list shows only a blank tab in the middle of a conversation, the
   page from before is gone. The cause can be a new connection, the close of the
   last tab, or a page that crashed. A connection is new when, for example, the
   client started a new agent process. The tabs of the old connection are then
   closed, or they are in a gray group that this connection does not control.
   Open the page again in the blank tab.
9. An agent in another client process normally has its own server and its own
   tab group. Do the browser work in your own session when you can. When you
   give browser work to such an agent, tell it these rules.

## Rules for a script or a scheduled job

A script that runs outside an agent session has no client, so it starts its own
server.

1. Start one server for each run, as a child process that the script talks to
   through standard input and output:
   `npx @playwright/mcp@latest --extension --close-tabs-on-disconnect`. Add
   `--background` for a job that runs while the user works. This option tells
   the extension not to activate the tab and not to focus the Chrome window.
2. Take the other arguments and the environment from a registration that works:
   an argument such as `--user-data-dir`, the variable
   `PLAYWRIGHT_MCP_EXTENSION_TOKEN`, and the variables
   `PLAYWRIGHT_MCP_PROFILE_DIR_NAME` and `PLAYWRIGHT_MCP_EXECUTABLE_PATH` if the
   registration has them. Do not display the registration, because it holds the
   token. The script reads the token from the environment of the job, or from a
   file outside the repository. Do not write the token into the script, a log,
   or a commit.
3. End each run in a `finally` block, or its equivalent, so that the end also
   runs after an error. Close the MCP client, or close the standard input of the
   server. Then wait for the server process to exit, with a time limit. The tabs
   close when the server exits.
4. If the server does not exit in the time limit, stop the server process
   itself, and the `npx` and shell processes between the script and it. The
   server is the `node` process that runs `@playwright/mcp`. A stop of only the
   first process can leave the server, and the server keeps the connection and
   its tabs. Do not stop the child processes of the server: if Chrome was not
   open, the server started Chrome, and Chrome is then a child process of the
   server.
5. After the first runs, check with the commands in the reference that no server
   process of the job is left. Ask the user to check that Chrome has no tab of
   the job.
6. Do not let a job take over a tab group. Leave out `--resume-session`, also
   when the registration has it, and set `PLAYWRIGHT_MCP_RESUME_SESSION=false`
   in the environment of the job. With `--close-tabs-on-disconnect`, a server
   that takes over a gray tab group closes the tabs of that group when the run
   ends. The reference describes the case of a job that keeps its tabs between
   runs.
