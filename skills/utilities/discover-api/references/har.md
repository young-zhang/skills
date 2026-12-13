# Capture with a HAR file

A HAR file is a record of the network traffic of one browser tab. The user
exports it from the developer tools. It needs no browser tool for the agent, and
it holds what the page hook cannot see: the cookies, the headers that the
browser sets, and the requests of frames.

## Steps for the user (Chrome and Edge)

Give the user these steps. The agent does not do them.

1. Open the page and log in.
2. Open the developer tools (F12) and select the **Network** panel.
3. Select **Preserve log** and **Disable cache**. Without "Disable cache", the
   browser can answer the second input from its cache, and the HAR then has no
   request for it.
4. One time only: open the settings of the developer tools (the gear icon), then
   **Preferences**, then **Network**, and select **Allow to generate HAR with
   sensitive data**.
5. Clear the network log. Show the wanted data for the first input. Wait until
   the page is complete. Then show the same kind of data for a second input.
   Change nothing on the site.
6. Open the menu of the **Export HAR** button (a long click on the download
   arrow) and select **Export HAR (with sensitive data)**. Save the file. The
   best place is the `.discover-api/` directory in the workspace, because the
   skill deletes that directory at the end. The agent creates that directory
   before it gives these steps.
7. Give the path of the file to the agent.

The export without sensitive data leaves out the `Cookie`, `Set-Cookie`, and
`Authorization` headers. Such a file is enough to find the request. It is not
enough for a replay of a request that needs a login.

Other browsers can also save a HAR file from their network panel. The scripts
read the HAR format, not a browser, but they are tested only with the layout
that Chrome writes.

## What the file holds

The file holds every request of the tab while the network panel recorded: each
address, each header with its value, each cookie, each request body, and each
answer. Treat it as a password.

- Never read the file with a tool that puts its text into the chat. Use only
  `pick.py` and `har.py`, which print names.
- Never put the file in a directory that Git tracks, other than
  `.discover-api/`.
- At the end of the run, tell the user to delete the file. If the session can be
  used by another person who gets the file, the user can also log out, which
  ends the session on most sites.

## What the scripts report

`pick.py` gives one line for each request. Two parts of the line say what the
HAR holds for that request:

- `cookies sent` or `cookies unknown`. "Unknown" means that the request has no
  `Cookie` header in the file. Either the site sent none, or the export was
  without sensitive data. The file cannot tell which.
- `answer present`, `empty`, `missing`, or `unreadable`. "Missing" means that
  the HAR has no text for the answer. The developer tools drop the content of an
  answer when the page went to another page before the export, or when the
  answer was too large. "Unreadable" means that the answer is not text.

`replay.py` can compare only an answer that is `present`. For another state, it
sends the request once and reports the claims as `not tested`.

`har.py` refuses a request whose body is not in the file as text. The same bytes
cannot be sent again from the parsed fields of a form or from a size.

## The two inputs in a HAR file

A HAR file has no labels for the inputs. `pick.py` lists the requests of one
address in the order of the file. Chrome writes the requests in the order of
time, so the first one is usually input A and the second one input B.

A page can send an address several times for one input, for example one request
for each kind of result. The marks at the end of each line then show which
requests belong together. A mark stands for a value, not for an input: a page
can change the value of the input for each kind of result, so the requests of
one input can have several marks for it. Pick two requests that have the same
mark for each other name and another mark for the input, for example
`q~1 type~3` and `q~2 type~3`. A name with another value in each request, for
example a time stamp, has a mark of its own on each line and does not count. The
earlier one in the file is input A. Ask the user when the marks and the order do
not show which request belongs to which input. The replay gives the same result
when A and B change places; only the record needs the right names. When the
input is a part of the path, the two requests have two addresses and are two
candidates; give `har.py` one ID from each. When an address has only one
request, the second one came from the cache, or the second action used another
request. Ask the user what they did.
