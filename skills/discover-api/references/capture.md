# Capture: the page hook, the ranking, and what reaches the chat

Parts of this file are adapted from webapp-re `plugin/references/capture.md`
(commit `83ebcaa`, MIT License; see `LICENSE` and `UPSTREAM.md` in the directory
of the skill).

## Limits of the page hook

`assets/capture-hook.js` replaces `fetch` and `XMLHttpRequest` in the page. It
does not see:

- **Requests with no label.** The hook records only while a label is set: not
  before the first `label` call, and not after `clear` until the next `label`
  call. So the request of a login form, which comes before the first label, is
  never kept. The loader `install-hook.js` registers the hook as an init script
  of the tab. Each page that the tab loads after that runs the hook before the
  page scripts. If the wanted request comes on page load, load the page again
  (`browser_navigate` to the same address) after you set the label.
- **A page that was loaded before the loader ran.** The hook is not in that
  page, and `window.__apiHook` does not exist there. Load the page again.
- **Another file system.** The loader holds the absolute path of the hook file
  on the computer where `workdir.py` ran. A Playwright MCP server in a container
  or on another computer does not find that path, and the loader fails. Use a
  HAR file.
- **Frames.** A page inside an `iframe` has its own `fetch`. The hook is only in
  the top page. Use a HAR file.
- **Other channels**: WebSocket messages, server-sent events, `sendBeacon`, form
  posts that load a new page, and requests of a service worker.
- **Cookies.** A page script cannot see the `Cookie` header, and it cannot read
  an `HttpOnly` cookie at all. So the request file of the hook has no cookies,
  and `pick.py` shows `cookies unknown`. A site that logs in only with cookies
  fails in `replay.py` with a login page, a redirect, or HTTP 401 or 403. A site
  can also answer a request that has no cookies with status 200 and only the
  public part of the data. `replay.py` then reports that the answer differs from
  the answer of the browser, for example in a count. In each of these cases, use
  a HAR file, or the request works only in the browser.
- **Headers of the browser.** The hook has only the headers that a page script
  set. The export adds `user-agent` and `origin`. It does not add `referer` or
  the `sec-` headers.
- **Long bodies.** A request body over 65,536 characters, and a body that is not
  text (a file upload, a `FormData`), cannot be sent again; `pick.py` says so.
  An answer over 1,000,000 characters is not kept; `pick.py` shows `answer cut`.
  The hook keeps the last 200 requests.
- **Marks for long numbers.** The hook reads a JSON body as the browser does. So
  two whole numbers above 2^53 that differ only in their last digits get the
  same mark in the output of `pick.py`. A HAR file does not have this limit.
- **Another site.** The hook keeps its records and its label when the tab loads
  another page of the same site. When the tab goes to a different site (another
  scheme, host, or port), the capture starts empty there, with no label.

A HAR file has the cookies, the headers of the browser, the long bodies, and the
requests of frames, but it holds every secret of the session. The scripts read
only the HTTP requests of a HAR file. WebSocket messages and server-sent events
are outside this skill with both capture sources.

## What `pick.py` leaves out, and what it ranks lower

Left out, and counted by host on the second line of the output. `--all` lists
them last:

| Pattern                                                                      | What it is                       |
|------------------------------------------------------------------------------|----------------------------------|
| Hosts with `google-analytics`, `googletagmanager`                            | Google Analytics and Tag Manager |
| Hosts with `segment.io`, `segment.com`, `mixpanel`, `amplitude`, `posthog`   | Product analytics                |
| Hosts with `sentry`                                                          | Error reports                    |
| Hosts with `datadoghq`, `browser-intake`, `newrelic`, `nr-data`, `dynatrace` | Performance monitoring           |
| Hosts with `hotjar`, `fullstory`, `clarity.ms`, `quantummetric`, `glassbox`  | Session recording                |
| Hosts with `doubleclick`, `bat.bing`; `facebook.com/tr`                      | Ad pixels                        |
| Paths that end in `.js`, `.css`, a font, an image, or `.map`                 | Static files                     |
| `chrome-extension://`, `moz-extension://`                                    | Other browser extensions         |

Only the host is checked for a service. A path of the site itself with such a
word in it, for example `/api/amplitude`, stays in the list.

Ranked lower, but listed: a path with a part such as `/track`, `/metrics`,
`/stats`, `/log`, `/events`, `/ping`, `/pixel`, `/beacon`, `/collect`, `/rum`,
or `/telemetry`. Most sites use these for tracking, and some use them for real
data.

Ranked higher: a JSON answer, a large answer, a `GET` or a path with a read
word such as `search` or `list`, and most of all a request with an answer for
both input A and input B.

Counted, and not listed: a request with no usable answer. Its answer is
`missing` (no answer came, or a HAR file does not hold the text), `unreadable`
(not text, or the page stopped the request before the answer was complete), or
`empty`. Most of them are requests that the page cancelled and sent again, for
example one request for each letter in a search box. Each address gets one line
with their number, and `--all` lists each one. Such a request gives its address
no rank, and an address with no usable answer at all comes after the other
candidates. Static files and analytics still come last with `--all`. An answer
that was `cut` stays in the list: the request can be the right one, and a HAR
file holds its full answer. A request with a failure status, 400 or higher, also
stays in the list with no usable answer, because status 429 tells the agent to
stop.

## When no candidate is right

Try the cheapest place first.

1. **The capture again.** A capture with many actions has many candidates. Start
   a new capture, and ask the user to do only the one action for each input.
2. **The page state.** Some pages get their data with the HTML, so there is no
   data request. Look with a short `browser_evaluate` that returns names and
   counts only:
   - `__NEXT_DATA__` (a `script` element), `__NUXT__`, `__remixContext`, or
     another JSON `script` element in the page;
   - `window.__APOLLO_CLIENT__.cache.extract()` for GraphQL pages;
   - a store on `window`, for example Redux.

   If the data is there, the request to record is the page itself. Say so in the
   report.
3. **A frame or another channel.** See the limits above. Use a HAR file.

A request that appears before the user showed the data is not the data request.

## Values that page code computes

Some sites sign each request. Signs of this: a header or a parameter that
changes with every request, that has a fixed length of hex or Base64 text, or
that has a name like `sign`, `signature`, `nonce`, or `_token`. A replay of the
captured request can still pass for a short time and fail later. Stop and tell
the user. This skill does not rebuild such code.

## What still reaches the chat

- Each `browser_run_code_unsafe` reply repeats the code that ran. The skill runs
  only the loader `install-hook.js` with that tool, so the reply has the 4 lines
  of the loader, with the absolute path of the run directory. The text of the
  hook file does not appear: Playwright reads that file itself. A Playwright MCP
  server started with `--codegen none` does not repeat the code.
- Playwright MCP adds the title and the address of the page to its replies. They
  can hold a name or an ID.
- `pick.py` prints paths, field names, header names, and GraphQL operation
  names. It shows a path part that looks like an ID as `<id>`, but a site can
  put a name or an ID in any of these.
- `pick.py` prints a mark for a query parameter or a body field that does not
  have the same value in each request of an address, for example `type~3`. The
  number is not a part of the value and not a hash of it. It shows which
  requests have the same value, and how many different values a name has. When a
  name has few possible values, for example true and false, a reader who knows
  one of them can work out the others.
- `replay.py` and `shape.py` print field names and the structure of an answer.

No script and no function of the hook returns a header value, a query value, a
body value, or a value of an answer, with one exception: `export` of the hook
returns the request file. Always save that result with `filename`.

A `browser_evaluate` result that is saved with `filename` does not appear in the
reply. Playwright MCP also writes a snapshot of the page and the messages of the
browser console to files in `.playwright-mcp/` in the workspace, and it gives
the paths of those files in its replies. Those files can hold text of the page.
Do not read them into the chat, and keep the directory out of Git.

## Checked behavior

On 2026-11-29, with `@playwright/mcp` 0.0.86 in extension mode and Chrome, each
of these runs gave the expected result:

- **The search page of clinicaltrials.gov**, a public site with no login. The
  page loads its data with a `GET` from `fetch`. `browser_run_code_unsafe` ran
  the loader with `filename` in an empty tab, and the reply repeated only the 4
  lines of the loader. The hook was in the page after the next
  `browser_navigate`. It recorded nothing before the first label, and the page
  still got its answers. It kept the request of input A and its label over two
  page loads of the same site. `browser_evaluate` with `filename` saved the rows
  and the request file as plain JSON, and the reply held only the path.
  `pick.py` counted two cancelled requests on one line, and `replay.py` proved
  both claims after 3 requests. A second run used a run directory from
  `workdir.py start --dir`. In that run, `--set` for two query parameters gave
  status 200 and a list of the new length, and the removal test sent 13 more
  requests, found 4 query parameters needed and 4 not needed, and confirmed that
  for both inputs.
- **hn.algolia.com**, a public site with no login. The page loads its data with
  a `POST` to another host, with a JSON body, and the answer comes with gzip
  compression. `replay.py --read-post` proved both claims, and `--set` changed a
  text field and a number field of the body.
- **A local test site with made-up data** that sets an `HttpOnly` cookie. The
  page loads one request with `fetch` and one with `XMLHttpRequest`, and the
  hook recorded both. The replay of the request that needs the cookie failed
  with status 401, as "Limits of the page hook" says. The replay of the request
  that needs no cookie proved both claims.
- **github.com**, for the loader only. An init script that is registered by its
  path, as the loader does it, ran on a page with a Content-Security-Policy that
  blocks inline scripts.
- **github.com with the login of a real account**, with the page hook. The
  search page sends `GET /search/count` with `fetch`, and the hook recorded it.
  For a search in a public repository, `replay.py` proved both claims with no
  cookies. For a search that also covers private repositories, the request with
  no cookies got status 200 and another `total`, and the first claim was "not
  proved: the answer differs from the answer of the browser in 1 field". So the
  missing cookie showed as other data, not as status 401 or as an HTML page.
- **HAR files from the developer tools of Chrome 158.** A separate Chrome with a
  new profile recorded the pages, and the code behind the **Export HAR** button
  wrote each file. That code ran through the debugging port, so no person
  clicked the button, and the "Save as" dialog was not used.
  - The local test site with the `HttpOnly` cookie. From the export with
    sensitive data, `pick.py` showed `cookies sent`, `replay.py` proved both
    claims, and the removal test found the header `cookie` needed and 12 other
    headers not needed. From the sanitized export, `pick.py` showed
    `cookies unknown`, and the replay failed with status 401.
  - Two public search pages of github.com: a file of 16 MB with 188 requests.
    `pick.py` listed them, and `replay.py` proved both claims for
    `GET /search/count`.

  The developer tools had the setting "Allow to generate HAR with sensitive
  data", and the control **Export HAR (either sanitized or with sensitive
  data)**, as `references/har.md` describes them.
- **The marks of `pick.py`.** In a hook capture of clinicaltrials.gov, the two
  requests of `/api/int/studies` had `cond~1` and `cond~2`. In a HAR file from
  the developer tools of Chrome 158, of two public search pages of github.com,
  the 20 requests of `GET /search/count` had 10 values of `type` and 6 values of
  `q`: the page changes `q` for some kinds of result. The marks gave the two
  requests of one kind, and `replay.py` proved both claims for that pair.

Not checked in a browser: a HAR file of a site with the login of a real account
(the HAR runs used a made-up login and public pages), a page with frames, an
answer in a charset other than UTF-8, a browser other than Chrome, and a
Playwright MCP server that does not run in extension mode. The tests of the HAR
scripts in the repository use a made-up file in the layout that Chrome writes.
`tests/discover-api/test_hook.py` in the repository of the skill checks the
other cases of the hook in Node.js.
