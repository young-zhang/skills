---
name: icd10-lookup
description: Looks up, validates, and searches U.S. ICD-10-CM diagnosis codes and ICD-10-PCS inpatient procedure codes on the public Anthropic ICD-10 Codes server, with a bundled Python script or with the connector tools of the harness. Use when the user asks what an ICD-10 code means, asks for the code of a diagnosis or of an inpatient procedure, or asks whether a code exists, is billable, or was in effect on a date of service.
---

# ICD-10 Lookup

Get every code, description, and validity answer from the server. Do not answer
from memory. The code sets change every October 1, and some codes change on
April 1.

The server is the Anthropic ICD-10 Codes connector at
`https://hcls.mcp.claude.com/icd10_codes/mcp`. It is a public MCP (Model Context
Protocol) server that needs no sign-in. It has two U.S. code sets:

| Code set   | Codes for            | Example   |
|------------|----------------------|-----------|
| ICD-10-CM  | Diagnoses            | `E11.9`   |
| ICD-10-PCS | Inpatient procedures | `0DTJ4ZZ` |

The server does not have CPT or HCPCS codes, which are the codes for outpatient
procedures and services. It does not have ICD-9, ICD-11, or the ICD-10 editions
of other countries. Tell the user when the request is for one of these.

## What to send

The server is outside the system of the user. Send only these values:

- A code, or a short clinical term to search for.
- The code set.
- The date of service, only when the user gave one and the question depends on
  it.

Never send a patient name, a date of birth, a record number, or text copied from
a chart. When the user gives a chart note, take the shortest clinical term from
it, for example "type 2 diabetes with chronic kidney disease", and search for
that term. Ask the user when you cannot tell which term to search for.

## Choose the tools

1. If the harness has the tools `lookup_code`, `validate_code`, and
   `search_codes` of the Anthropic ICD-10 Codes connector, use them. See "Use
   the connector tools".
2. If the harness does not have these tools, run the bundled script. See "Run
   the script".

If the user or a rule of the harness refused a call to the connector tools, do
not run the script to get the same data. Tell the user that the lookup was
refused.

If two connected servers have these tools and you cannot tell which one is the
Anthropic connector, ask the user which one to use.

## Run the script

The script is `scripts/icd10.py`, relative to the directory of this `SKILL.md`.
Run it by its full path. Quote the path if it has a space.

Try the commands for the system in this order, and use the first one that starts
the script:

1. Any system, when uv is installed:
   `uv run --no-project --script scripts/icd10.py ARGS`
2. Windows: `py -3 scripts/icd10.py ARGS`, then `python scripts/icd10.py ARGS`
3. macOS and Linux: `python3 scripts/icd10.py ARGS`, then
   `python scripts/icd10.py ARGS`

When a command fails before the script starts, try the next one. When no command
in the list works, invoke the `find-python` skill. The script started when the
output is a JSON object, or has a line that begins with `icd10.py` or with
`usage: icd10.py`. Then do not try the next command: another Python does not
change the result. See "When the lookup fails".

The script needs Python 3.9 or later and no packages.

| Request                                           | Arguments                                  |
|---------------------------------------------------|--------------------------------------------|
| What is this code? Does it exist? Is it billable? | `code CODE`                                |
| Was this code in effect on a date of service?     | `code CODE --as-of YYYY-MM-DD`             |
| Which code is for this diagnosis?                 | `search "TERM" --type diagnosis`           |
| Which code is for this inpatient procedure?       | `search "TERM" --type procedure`           |
| Which codes start with these characters?          | `search PREFIX --type diagnosis --by code` |

- `code` accepts a diagnosis code with or without its dot: `E119` is looked up
  as `E11.9`.
- Give `--type diagnosis` or `--type procedure` to `code` only when the user
  stated the code set. With no `--type`, the script looks in each code set that
  the form of the code fits.
- `search` needs `--type`. If the request does not tell whether the user wants a
  diagnosis or an inpatient procedure, ask, or search both code sets and show
  the results apart.
- `search` returns at most 20 results. `--limit N` changes the number. The
  largest value is 200.
- A search by description returns only billable codes. Add
  `--include-non-billable` to get the category headers too. A search with
  `--by code` returns the category headers in each case. In each result,
  `valid_for_hipaa_transactions` tells whether the code is billable.
- `--exact`, with `--by code`, finds only the code that equals `PREFIX`.
- `--as-of YYYY-MM-DD` also works with `search`. Each result then tells whether
  the code was in effect on that date.

## Read the result of `code`

The script prints one JSON object.

- `found` is false: the server does not have the code. `tried` lists each code
  set and code form that the script looked up. Say "not found in ICD-10-CM", or
  the code sets in `tried`, and not "the code does not exist". A typing error is
  the usual cause.
- `matches` has one entry for each code set that has the code. With two entries,
  the same characters are a code in both code sets: show both and ask the user
  which one they mean. For example, `B02` is a diagnosis code and the header of
  a group of procedure codes.
- `code_used` is the code as the server has it. When it differs from the code
  that the user gave, tell the user which form you looked up.
- `lookup.code.long_description` is the description.
- `code_set_release` is the release that the server serves, for example
  `FY2027`. A fiscal year (FY) starts on October 1 of the year before: FY2027 is
  October 1, 2026 to September 30, 2027. When the value is `null`, say that the
  release is unknown.

A code has four separate facts. Report each one on its own, and do not work out
one from another:

| Fact                         | Where to read it                                          |
|------------------------------|-----------------------------------------------------------|
| It exists                    | `found`                                                   |
| It is billable now           | `lookup.code.valid_for_hipaa_transactions`                |
| It was in effect on the date | `lookup.code.as_of_note` and `validation.message`         |
| It was billable on the date  | `validation.valid_for_hipaa_transactions`, with `--as-of` |

"Billable" here means that the code is valid for HIPAA transactions: it is a
complete code that a claim can carry. It does not mean that an insurer pays the
claim. A code that is not billable is a category header, for example `E11`. A
claim needs one of the more specific codes below it. To list them, run
`search E11 --type diagnosis --by code`.

"In effect on the date" has three possible answers. Read them from the text of
`lookup.code.as_of_note`. `validation.message` gives the same answer in other
words, together with the billing status:

- "Code in effect on the date of service": yes.
- "NOT in effect": no. The note gives the reason, for example that the code took
  effect after that date.
- "in-effect status unknown": unknown. The server tracks diagnosis codes from
  FY2020 and procedure codes from FY2021, and it has no release after
  `code_set_release`. For a date outside that range, say that the status is
  unknown. Do not say that the code was valid.

"Billable on the date" depends on that answer. When the code was not in effect
on the date, it was not billable on the date. When the status is unknown, say
that the billing status on the date is unknown too, even when
`validation.valid_for_hipaa_transactions` is true.

Do not use `validation.is_valid` alone. It is true when the status on the date
is unknown. It is false for more than one reason: the code is a category header,
or the code was not in effect on the date. `validation.message` tells which.

Do not work out a start or end date from `first_fy` and `last_fy`. Some codes
start on April 1, in the middle of a fiscal year. Use `--as-of` for a date
question.

With no `--as-of`, the answer is about the release in `code_set_release` only.
Say that, and make no statement about an earlier date.

Pass these on when they are present:

- `lookup.replaced_by` and `lookup.replaced_by_note`: the codes that replace a
  code that is no longer billable. For example, `F01.51` was billable on
  September 30, 2022 and is a category header now, and the server lists the
  codes that replaced it.
- `lookup.description_note`: the server has only the newest wording of each
  description, so the wording on the date of service can differ.

## Read the result of `search`

- The server matches the words of the query against the official descriptions.
  It does not know other names for the same thing. `appendectomy` returns no
  result in either code set.
- No result does not mean that no code exists. Search again with the words of
  the official descriptions, and tell the user which words you used. ICD-10-PCS
  names a procedure by its root operation and body part: "resection" for the
  removal of a whole body part, "excision" for a part of it. The query
  `resection appendix` returns `0DTJ0ZZ` and the codes for the other approaches.
- Check each result against the request before you show it. The results can
  include codes that share words and mean something else. A search for type 2
  diabetes with kidney disease also returns `E10.29`, a type 1 code.
- `limit_reached` is true: the server can have more results. Use a narrower
  query or a larger `--limit`, and tell the user that the list can be
  incomplete.
- `query_used` is the query that gave the results. When a diagnosis code prefix
  with no dot, such as `E116`, gives no result, the script searches again for
  `E11.6`.
- A result has the fields of `lookup.code`, and with `--as-of` its `as_of_note`.
  It does not have the answer of `validate_code`. Before you say that a code
  from a search was billable on a date, run `code CODE --as-of YYYY-MM-DD` for
  that code.
- The results are codes that fit the words. They are candidates. The user
  decides which code fits the patient record.

## Reply

For each code, give:

- The code set, as `ICD-10-CM` or `ICD-10-PCS`, and the release.
- The code, as the server has it.
- The description.
- Whether it exists, and whether it is billable now.
- When the user gave a date: whether it was in effect on that date, and whether
  it was billable on that date. Each answer is yes, no, or unknown.
- The note of the server when the answer on the date is no or unknown, and the
  replacement codes when the server lists them.

Example:

```text
E66.811 (ICD-10-CM, FY2027 release): Obesity, class 1
- Exists: yes
- Billable now: yes
- In effect on 2024-09-30: no. The code was added in FY2025, which started on
  October 1, 2024.
- Billable on 2024-09-30: no, because it was not in effect.
```

## When the lookup fails

The script then prints no result, and its exit code is 1, 2, or 3. For exit
codes 1 and 3, the error is one line that begins with `icd10.py:`. Tell the user
that the lookup was not possible, and give the message. Never say that a code
does not exist, or that it is not valid, because of a failure. Do not give a
code or a validity answer from memory as if it came from the server.

| Exit code | Meaning                                                                  | What to do                            |
|-----------|--------------------------------------------------------------------------|---------------------------------------|
| 1         | The server answered with an error, or the script cannot read the answer. | Report the message.                   |
| 2         | The arguments are not valid.                                             | Correct the arguments and run again.  |
| 3         | The server did not answer, or it refused the request.                    | Read the message. See the list below. |

For exit code 3, the message tells the cause:

- "cannot reach the server": no connection. The message gives the reason of the
  system. One cause is a harness that runs commands in a sandbox with no network
  access, as Codex CLI does by default. Then ask for network access for this
  command in the way that the harness provides, and run the command one more
  time. Other causes are no network, a DNS or TLS failure, and a proxy. If the
  command cannot get a connection, the lookup is not available in this session.
- "no complete answer" or "the connection failed": the connection stopped before
  the answer was complete. Run the command one more time.
- "Cloudflare ... refused this client" or "challenge": Cloudflare, in front of
  the server, refused the script. Stop.
- "limits the rate of requests": stop, and wait before the next lookup. The
  message gives the wait time when the server sent one.
- "redirected the request" or "the server returned HTTP ...": the server did not
  accept the request. Report the status. Run the command again only for a status
  from 500 to 599, one time.

After a refusal or a rate limit, do not send the request again with another
program or under another client name. Tell the user what the message says. The
user can decide to connect the server to the harness. See the next section.

## Connect the server to the harness

The script needs no setup. A user can also connect the server to the harness, so
that the harness has the tools of the server. The harness then uses its own MCP
client. These commands change the configuration of the harness, so run them only
when the user asks.

Claude Code. This adds the server for the current project. Add `--scope user`
after `add` to have it in every project:

```sh
claude mcp add --transport http icd10-codes https://hcls.mcp.claude.com/icd10_codes/mcp
claude mcp get icd10-codes
```

Codex CLI:

```sh
codex mcp add icd10-codes --url https://hcls.mcp.claude.com/icd10_codes/mcp
codex mcp get icd10-codes
```

The second command of each pair shows the server and its state. Start a new
session to get the tools. For another harness, add a streamable HTTP MCP server
with the same URL in the way that the harness documents.

## Use the connector tools

The connector tools give the same data as the script. The script applies the
rules below. With the tools, apply them yourself:

- Give a diagnosis code with its dot. `lookup_code` does not find `E119`. Put
  the dot after the third character: `E11.9`.
- Call both `lookup_code` and `validate_code` for a code, with the same
  `code_type` and `as_of`, and read the result as in "Read the result of
  `code`". The fields of the two tools are in `lookup` and `validation` there.
- When the user did not state the code set, choose `code_type` from the form of
  the code: `diagnosis` for a code that starts with a letter, and `procedure`
  for a code that starts with a digit. For a code that starts with a letter and
  has no dot, look in both code sets, and show every match.
- `lookup_code` returns `found: false` for a code that it does not have in that
  code set.
- Give `code_type` to `search_codes` in every call. With no `code_type`, it
  searches the diagnosis codes only.
- `search_codes` takes `search_by` (`description` or `code`), `exact`, `limit`,
  and `valid_for_hipaa_only`.
- The results do not give the release. Read it from the description of the tool,
  which has text such as "FY2027 code set". If you cannot read it, say that the
  release is unknown.
- When a call fails, apply "When the lookup fails": report the failure, and
  never report it as "not found".
