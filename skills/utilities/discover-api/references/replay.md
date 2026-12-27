## Read the result of the replay

`replay.py` prints one line for each claim:

- **works outside the browser**: the answer for input A from Python equals the
  answer that the browser got. A script can then use the request without a
  browser.
- **the input selects the data**: the browser got different data for A and B,
  and the answer for B from Python equals the answer of the browser for B. The
  request then gives the data of the input, not one fixed or cached answer.

Each claim is `proved`, `not proved` with the reason, or `not tested` with the
reason. Values that change between the two equal requests for A, such as a
request ID or a time, are not compared; the script lists their field names. The
script sends request B, and tests the second claim, only when the first claim is
proved.

The output ends with the structure of the answer for input A, to 3 levels of
field names. A list adds no level, so `items[].id` has 2 levels. One last line
gives the number of deeper fields that are not shown. `--depth N` prints `N`
levels. It changes only the output: the script compares each field of the answer
at every depth.

| Result                                                              | Meaning and next step                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|---------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Both `proved`                                                       | The request works. First read the line "not compared": if a field of the wanted data is in it, the proof does not cover that field; say so in the record. Then write the record.                                                                                                                                                                                                                                                                       |
| `not proved`: HTML, a redirect, or status 401 or 403                | The login values were not enough, or the site shows a challenge page. Look at the tab or ask the user: a challenge page or a warning stops the run (rule 8). If there is none and the source was the page hook, the usual cause is an `HttpOnly` cookie: ask the user, then run again with a HAR file. If the cause is not clear, stop. See `./failure-classification.md`.                                                                             |
| `not proved`: the answer differs in some fields                     | Read the field names. If they are not the wanted data, compare only the data with `--root`, for example `--root data.items`. If the data itself differs, it changed after the capture, or the request needs a value that expired: capture again. With a page hook capture there is one more cause: a site can answer a request that has no cookies with status 200 and only the public part of the data. Ask the user, then run again with a HAR file. |
| `not proved`: too few values stay the same                          | Most of the answer changes with each request. Use `--root`.                                                                                                                                                                                                                                                                                                                                                                                            |
| `not proved`: two equal requests gave answers with different fields | A list in the answer grows or shrinks between two requests. Use `--root` for a part that stays the same. If the data itself changes that fast, a comparison cannot prove the request.                                                                                                                                                                                                                                                                  |
| `not proved`: the browser got the same data for A and B             | The two inputs were not different for this request. Capture again with an input that changes the data, or pick another request.                                                                                                                                                                                                                                                                                                                        |
| `not tested`: no answer of the browser                              | The capture has no text for the answer (too long, not text, or not in the HAR). With a HAR, export again with the content. With the hook, use a HAR.                                                                                                                                                                                                                                                                                                   |
| Status 429                                                          | Stop (rule 8).                                                                                                                                                                                                                                                                                                                                                                                                                                         |

A request that works only in the browser is still a result. Write the record and
say that the first claim is not proved, with the reason.

### Check one more input with `--set`

The author of a script often needs an input that the capture does not have, for
example a range of several years in place of 90 days.
`replay.py --set NAME=VALUE` sends one more request for it: request A with
`VALUE` in place of the value that the page sent. `NAME` is a query parameter of
the request, or the dotted path of a field in a JSON body, for example
`variables.year`. The option can repeat, and each one changes the same request.
Export again first (step 5), because each run deletes the request file.

- The script sends the request only when both claims are proved.
- The browser has no answer for this input, so the result is not a proof. The
  script prints the status, the type, the field names that differ from the
  answer for input A, and the top level of both answers with the length of each
  list. An answer with status 200 and the same field names can still be an
  error. Write the result in the record as "not compared".
- `--set` changes only a value that the request has. It does not add a name, and
  a value in a JSON body keeps its type. It refuses the operation name, the
  document, and the persisted-query ID of a GraphQL request, and a change that
  makes the request a mutation. Rule 3 applies to the changed request: give only
  a value that selects other data.
- The value is in the command, so it is in the chat. Rule 4 gives the limit.

### Find the needed parameters and headers with `--remove`

A normal run shows which query parameters and headers the page sent, not which
of them the request needs. The removal test finds that, for a `GET` only. It is
optional. It sends more requests than a normal run, and some of them fail on
purpose, so it needs its own answer from the user.

1. A run of `replay.py` with both claims proved prints the number: "it sends up
   to N more requests". That is one request for each query parameter and each
   header that the test removes, and two last requests.
2. Read the names of the query parameters and of the headers (rule 3). The test
   keeps a name that can prevent a change, such as `dryRun`, `preview`, or
   `confirm`, but it cannot know each such name. If the request has another
   parameter of that kind, do not run the test.
3. Ask the user. Give the host, the path, and the number N. Say that some
   requests fail on purpose, for example a request without the login header, and
   that a site can count such failures.
4. Export again (step 5 of the procedure), then run `replay.py --remove N`. The
   script sends the 3 normal requests first. It refuses, before it sends
   anything, when the test can need more than N requests.

What the test does, and how to read it:

- It sends request A one time without each query parameter and without each
  header. A name is "needed" when the request then fails, or when its answer is
  not the answer that the browser got for input A. So a parameter such as
  `pageSize` or `sort` is needed, also when the site accepts a request without
  it: "needed" means "needed for the same answer".
- A name whose value differs between input A and input B stays, and the test
  does not remove it. It is an input, or it changes with each request.
- Then it sends request A and request B without each name that is not needed.
  Both answers must be the answers of the browser. If one is not, the output
  says "not confirmed": some names are needed together, or for input B only. Do
  not use the lists then.
- It stops at once at status 429, at a challenge page, and when a request gets
  no answer. Rule 8 applies.
- When the test removes `user-agent`, Python sends its own user agent. "Not
  needed" then means that the site does not need the user agent of the browser.

The result holds for the two inputs and the login of this run. Write the lists
in the record as "needed" and "not needed", and say that the removal test gave
them.
