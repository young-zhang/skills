# bioRxiv and medRxiv (`biorxiv`)

This server gives access to the preprint records of bioRxiv (biology) and
medRxiv (health science). The nonprofit organization openRxiv operates both
preprint servers. Anthropic operates the MCP server. A preprint is a manuscript
that its authors posted before a journal published it.

The server cannot search by keyword, title, author, or topic words. It lists
preprints by date window and subject category only. To find a paper on a topic,
list a window and read the `title` and `abstract_preview` fields yourself, or
tell the user that the server cannot do a topic search. The server has no full
text, no citation counts, and no peer review status other than the published
DOI of a preprint.

## Tools

| Tool | What it answers |
| ---- | --------------- |
| `search_preprints` | Which preprints were posted in a date window and category |
| `get_preprint` | What is in the record of one preprint DOI |
| `search_published_preprints` | Which preprints a journal published in a date window |
| `search_by_funder` | Which preprints a funder (ROR ID) supported in a date window |
| `get_categories` | Which subject categories exist |
| `get_content_statistics` | How many papers bioRxiv received over time |
| `get_usage_statistics` | How many views and downloads bioRxiv had over time |

Arguments of type string use `--arg`. Numbers, booleans, and lists use
`--json-arg`. A call can take several seconds.

## `search_preprints`

Lists preprints in a window. Use one method to set the window.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `date_from`, `date_to` | `--arg` | `YYYY-MM-DD`. Both ends are included. Other formats fail (exit 1). |
| `recent_days` | `--json-arg` | The last N days. |
| `recent_count` | `--json-arg` | A window of about 90 days. It does not mean "the N newest". |
| `category` | `--arg` | One of 27 values (see `get_categories`). |
| `server` | `--arg` | `biorxiv` (default) or `medrxiv`. |
| `limit` | `--json-arg` | 1 to 100. Default 10. 101 fails (exit 1). |
| `cursor` | `--json-arg` | Offset of the first result. Default 0. |

```sh
python scripts/hsl.py call biorxiv search_preprints --arg date_from=2024-03-01 --arg date_to=2024-03-03 --arg category=neuroscience --json-arg limit=30
```

Result: `success`, `results`, `cursor`, `count`, `total`, and `error`. Each
result has `doi`, `title`, `authors` (one string, separated by `;`), `date`,
`category`, `version`, and `abstract_preview` (about 200 characters, then
`...`).

Verified behavior:

- A call returns at most 30 results. `limit` 50 and `limit` 100 both returned
  30.
- `cursor` is an offset in the list after the category filter. For `limit` 10,
  `cursor` 10 gives the next 10. The page size is `limit`, or 30 when `limit`
  is above 30. Page until `count` is below the page size. A `cursor` past the
  end gives `count` 0.
- The response field `cursor` is always 0, and `total` is always 0. Ignore
  both. The tool gives no total count.
- Results are in order from the oldest date of the window. With
  `recent_days=3`, the first two pages (60 results) had only preprints of the
  oldest of the 3 days. To read the newest preprints, use a window of one day
  (`date_from` and `date_to` equal), or page with `cursor`.
- With no window argument, the window is the last 60 days (the tool description
  says so). With `recent_days` and a date range together, `recent_days` won.
  Use one method.
- A range with `date_from` after `date_to`, or in the future, returns `count` 0
  and no error.
- `category` for `medrxiv`: the allowed values are the bioRxiv categories. The
  value `epidemiology` worked. The value `neuroscience` returned unfiltered
  results of many medRxiv categories (`endocrinology`, `hiv aids`, and others).
  A medRxiv-only category such as `oncology` fails (exit 1). For medRxiv, read
  `category` in each result and filter yourself.

## `get_preprint`

Returns the record of one preprint DOI.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `doi` | `--arg` | `10.1101/...` or `https://doi.org/10.1101/...`. Required. |
| `server` | `--arg` | `biorxiv` (default) or `medrxiv`. Use the server of the preprint. |

```sh
python scripts/hsl.py call biorxiv get_preprint --arg doi=10.1101/2023.12.01.569634
```

Result: `success`, `preprint`, and `error`. `preprint` has `doi`, `title`,
`authors`, `author_corresponding`, `author_corresponding_institution`, `date`,
`version`, `type`, `category`, `license`, `abstract` (full), `jatsxml`,
`funding`, `published_doi`, `server`, `pdf_url`, and `web_url`.

- A DOI that does not exist gives exit code 0, `success` `false`, `preprint`
  `null`, and a text in `error`. Check `success`.
- A DOI on the other server also gives `success` `false`. medRxiv DOIs start
  with `10.1101/` or `10.64898/`. Try the other `server` before you say that
  the preprint does not exist.
- A DOI with a version suffix (`...569634v2`) is not found. A text that is not
  a DOI fails (exit 1).
- The call returns one version. In one case, the search listed a preprint as
  version 2 (date 2024-03-01), and `get_preprint` returned version 1 (date
  2023-12-03). Read `version` and `date`. Do not assume that this is the
  latest version.
- `published_doi` holds the DOI of the journal article when the preprint was
  published (for example `10.7554/elife.94191.3`). When it is `null`, the
  record shows no journal version. It does not prove that none exists.
- `funding` was `null` for a preprint that the funder search returned for NIH.
  Do not use `funding` to say that a preprint has no funder.

## `search_published_preprints`

Lists preprints that have a journal version. The window applies to the date of
the journal publication (`published_date`), not to the preprint date.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `date_from`, `date_to`, `recent_days`, `recent_count`, `cursor`, `limit`, `server` | as in `search_preprints` | Same use. Use one window method. |
| `publisher` | `--arg` | DOI prefix of the publisher, for example `10.7554` (eLife). |
| `include_details` | `--json-arg` | `true` (default) gives all fields. `false` leaves `published_journal`, `preprint_platform`, `preprint_authors`, and `preprint_abstract` `null`. |

```sh
python scripts/hsl.py call biorxiv search_published_preprints --arg date_from=2024-03-01 --arg date_to=2024-03-10 --arg publisher=10.7554 --json-arg limit=10
```

Result fields of each item: `biorxiv_doi` (also for a medRxiv preprint),
`published_doi`, `published_journal`, `preprint_platform`, `preprint_title`,
`preprint_authors`, `preprint_category`, `preprint_date`, `published_date`,
`preprint_abstract`, `preprint_author_corresponding`, and
`preprint_author_corresponding_institution`. The paging of this tool past the
first page is not verified.

## `search_by_funder`

Lists preprints that a funder supported. The result has the same shape as
`search_preprints`.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `funder_ror_id` | `--arg` | The 9-character ROR ID only, for example `01cwqze88` (NIH). The full URL `https://ror.org/01cwqze88` fails (exit 1). Required. |
| `date_from`, `date_to` | `--arg` | `YYYY-MM-DD`. Required. |
| `category`, `server`, `limit`, `cursor` | as in `search_preprints` | A call returns at most 30 results. |

```sh
python scripts/hsl.py call biorxiv search_by_funder --arg funder_ror_id=01cwqze88 --arg date_from=2025-06-01 --arg date_to=2025-06-07 --json-arg limit=30
```

An ID that matches no funder returns `count` 0 and exit code 0. The tool
description says that the funder metadata starts on 2025-04-10 and that an
earlier `date_from` is not allowed. A call with `date_from` 2025-01-01 was
accepted and returned results, so the limit is not enforced. Do not treat an
empty result as proof that the funder supported no preprint.

## `get_categories`

Returns `categories`: 27 objects with `name`, `api_format`, and `description`
(`null`). Use `name` as the `category` argument. The list is the bioRxiv
categories. medRxiv has other categories in its results.

## `get_content_statistics` and `get_usage_statistics`

Both take `interval`: `monthly` (default) or `yearly`. They describe bioRxiv
only and have no `server` argument.

```sh
python scripts/hsl.py call biorxiv get_content_statistics --arg interval=yearly
```

- `get_content_statistics` rows have `month`, `new_papers`,
  `new_papers_cumulative`, `revised_papers`, `revised_papers_cumulative`, and
  `preprint_date` (`null`). The monthly list has 157 rows from `2013-11`
  (about 34,000 characters).
- `get_usage_statistics` rows have `month`, `abstract_views`,
  `full_text_views`, `pdf_downloads`, `abstract_cumulative`,
  `full_text_cumulative`, and `pdf_cumulative`.
- With `yearly`, `month` is an empty string. The rows are in order from 2013,
  one for each year. The last row can have only zeros.
- The tool descriptions use other field names (`period`, `cumulative_papers`).
  Use the names above.

## Read the results

- A preprint is not certified by peer review. When you cite one, say
  "preprint, not certified by peer review". Do not state its findings as
  established. If `published_doi` is set, the journal version is a separate
  document, and its text can differ from the preprint.
- The tools cannot search by topic. Do not claim that a window listing is
  "all papers on X". Say that you read a window by date and category.
- A window listing is not complete. Each call returns at most 30 results, and
  the order is oldest first. Page with `cursor` until the page is short, and say
  when you stopped before the end.
- `total` and the echoed `cursor` are always 0. Do not report them as counts.
- `date` in a search result is the date of that version. The same DOI can
  appear with a different `version` and `date` in `get_preprint`. Cite the
  `version` that you read.
- Check `success` before you read `preprint`. A DOI that is not found still
  gives exit code 0.
- "Not found" can mean the wrong `server`. Try `medrxiv` for a DOI that
  `biorxiv` does not find, and the reverse.
- For medRxiv, the `category` filter does not work for values that medRxiv does
  not have. Filter by reading `category`.
- `get_preprint` gives the corresponding author and institution, not a
  contact address.
- The statistics are for bioRxiv only. Do not use them for medRxiv.

## Known limits

- No keyword, title, author, or full-text search.
- At most 30 results for each call, whatever `limit` says (the allowed `limit`
  is 1 to 100).
- No total count of matches.
- `search_preprints` returns the oldest preprints of a window first.
- The server states no data age. The newest preprint seen was about two
  days old.
- `funding` in `get_preprint` can be `null` for a preprint with a funder.
