# Arca (`arca`)

Arca is a company. It runs a public MCP server over an index that it built
from public sources: FDA drug and device records (labels, approvals and their
review documents, warning letters, recalls, adverse event reports), FDA and
other regulatory guidance, non-US regulator documents, PubMed and preprints,
clinical trial registries, clinical guidelines, public health and payer
policies, press releases, company filings, patents, and ClinVar variants. The
index is a copy. It is not the original source and it is not an FDA service.
The server cannot file or report anything to an agency. It does not state
when the index was updated.

## Tools

| Tool | What it answers |
| --- | --- |
| `list_datasets` | Which source types the index has, and the source keys in each. |
| `search_medical` | Records that match a query, by source type, with an excerpt and a source URL. |
| `search_papers` | PubMed papers, with citation count and open access status. |
| `fetch_source_record` | The indexed text of one record that a search returned. |

## Rate limit

Arca states a limit of 120 requests per minute for one IP address. It also
states a daily allowance of anonymous searches that all anonymous users
share. Make few calls: a search, then a fetch of the one record that you
need to check. If the script exits with 3, stop and tell the user. Do not
run the command again. The one exception is the message "cannot reach the
server": the script got no connection to Arca.

## `list_datasets`

Takes no argument. Returns `datasets`: a list with one object for each source
type. Each object has `sourceType`, `description` (the records inside), and
`sourceKeys` (the upstream collections, for example `fda.warning_letters`,
`openfda.drug_label`, `clinicaltrials.studies`). It has no date for any
dataset.

```sh
python scripts/hsl.py call arca list_datasets --out datasets.json
```

The answer is about 20 K characters: use `--out`. The 13 source types are
`fda_records`, `regulatory_guidance`, `biomedical_literature`,
`clinical_trials`, `public_health`, `clinical_guidelines`,
`standards_quality`, `global_regulatory`, `device_vigilance`,
`press_releases`, `company_filings`, `patents`, `genetic_variants`.

## `search_medical`

Hybrid keyword and semantic search. Use `sourceTypes` to limit it to the
types that fit the question.

| Argument | Type | Meaning |
| --- | --- | --- |
| `query` | `--arg`, required | 2 to 400 characters. |
| `sourceTypes` | `--json-arg`, list | One or more of the 13 source types. Omit to search all. |
| `numResults` | `--json-arg`, integer | 1 to 25, default 10. 26 gives an error (exit 1). |
| `publicSourceFilters` | object, use `--args-file` | Exact filters, below. |

Verified filters of `publicSourceFilters`:

- `recordTypes: ["WARNING LETTER"]` with `startDate`, `endDate` (`YYYY-MM-DD`)
  and `dateField: "recordDate"` returned only FDA warning letters.
- `trialPhases: ["PHASE3"]` and `trialStatuses: ["COMPLETED"]` returned
  trial records that have these values.

The tool description lists more filters. These are not verified:
`studyTypes`, `applicationNumbers` (for example `NDA209637`, `K070051`),
`productCodes`, `recallNumbers`, `recallClasses`, `inspectionOutcomes`
(`NAI`, `VAI`, `OAI`), `productTypes`, `countries`, `states`, `recordIds`
(PMIDs, NCT IDs, SPL IDs, UNIIs), `ndcCodes`, `decisionCodes`,
`deviceClasses`, `dins`, `reactions`, `eventOutcomes`, `feiNumbers`. The
description says the filters share a total of 50 values, and that a record
with a partial or unknown date does not match a date range.

`args.json` (use a file for an object):

```json
{"query": "dietary supplement tianeptine", "sourceTypes": ["fda_records"], "numResults": 3, "publicSourceFilters": {"recordTypes": ["WARNING LETTER"], "startDate": "2020-01-01", "endDate": "2026-12-31", "dateField": "recordDate"}}
```

```sh
python scripts/hsl.py call arca search_medical --args-file args.json
python scripts/hsl.py call arca search_medical --arg 'query=pembrolizumab approval' --json-arg 'sourceTypes=["fda_records"]' --json-arg numResults=3
```

Result: an object with `results`, `returnedCount`, and `continueInArca` (a
link to Arca's own web page: the agent does not need it). Each result has:

- `recordId`: a UUID. Pass it to `fetch_source_record`.
- `sourceKey`: the upstream collection, for example `fda.warning_letters`,
  `fda.drugsfda_review_pdfs`, `openfda.drug_event`, `eu.ctis_trials`,
  `clinicaltrials.studies`.
- `title`, `url` (the link to the original document: cite it), `excerpt`.
- `metadata` (some results): `recordDate`, `postedDate`, `lastUpdateDate`,
  `trialStatuses`, `trialPhases`, `countries`, `recordIds` (registry IDs).

## `search_papers`

Ranked PubMed search with citation data from OpenAlex.

| Argument | Type | Meaning |
| --- | --- | --- |
| `query` | `--arg`, required | 2 to 400 characters, a question or topic. |
| `numResults` | `--json-arg`, integer | 1 to 25, default 10. |
| `minYear`, `maxYear` | `--json-arg`, integer | Year range, 1800 to 2100. |
| `publicationTypes` | `--json-arg`, list | Up to 10 of `Randomized Controlled Trial`, `Clinical Trial`, `Meta-Analysis`, `Systematic Review`, `Review`, `Observational Study`, `Comparative Study`, `Multicenter Study`, `Case Reports`, `Practice Guideline`. |
| `openAccessOnly`, `pmcOnly` | `--json-arg`, boolean | Open access only; free full text in PubMed Central only. |
| `minCitedByCount` | `--json-arg`, integer | Minimum citation count. |

`numResults`, `minYear`, `publicationTypes`, and `openAccessOnly` are
verified. `maxYear`, `pmcOnly`, and `minCitedByCount` are not verified.

```sh
python scripts/hsl.py call arca search_papers --arg 'query=semaglutide cardiovascular outcomes' --json-arg numResults=2 --json-arg minYear=2020 --json-arg 'publicationTypes=["Randomized Controlled Trial"]'
```

Result: `papers` (list), `returnedCount`, `continueInArca`. A paper has `pmid`
(string), `title`, `authors` (list), `journal`, `year` (integer), `doi`,
`pmcid`, `url` (the PubMed page), `abstract`, `publicationTypes` (list),
`citedByCount` (integer), `isOpenAccess` (boolean). The abstract can be
cut off. Cite the PMID or DOI.

## `fetch_source_record`

Returns the indexed text of one record, in windows.

| Argument | Type | Meaning |
| --- | --- | --- |
| `recordId` | `--arg`, required | The `recordId` of a `search_medical` result, as the bare UUID. |
| `startIndex` | `--json-arg`, integer | Character offset. Omit for the start. |
| `contentHash` | `--arg` | The `contentHash` of the first window. Omit for the start. |

```sh
python scripts/hsl.py call arca fetch_source_record --arg recordId=RECORD_ID --out page1.json
python scripts/hsl.py call arca fetch_source_record --arg recordId=RECORD_ID --json-arg startIndex=48000 --arg contentHash=HASH_FROM_PAGE1
```

Result fields: `recordId`, `sourceKey`, `title`, `url`, `text` (up to 48,000
characters), `truncated`, `startIndex`, `endIndex`, `totalLength`,
`contentCapped`, `contentHash`, and `nextInput`. When `truncated` is true,
call again with the three values of `nextInput`. One FDA review had
`totalLength` 417,629, which is 9 windows. Read only the windows that you
need. The text of a PDF can have broken characters.

## Read the results

1. Arca is a third party. A result is a copy of a public record. Cite the
   original: the `url` of the result (an FDA page, a ClinicalTrials.gov study,
   a registry page), the PMID, the DOI, or the NCT ID. Do not cite Arca as
   the source of a fact.
2. An excerpt is a fragment. One excerpt was only `"PEMBROLIZUMAB"}}]}}`, a
   piece of raw JSON of an adverse event report. For an important fact (a
   date, a dose, an indication, a status, a number), call
   `fetch_source_record` and read the record. Do not rely on the excerpt.
3. A result is "related", not "exact". Results have no relevance score. A
   search for a string with no meaning (`zzqxv flurbnotaword 98123`) still
   returned 3 records: a Health Canada drug record, a preprint, and a food
   adverse event report that matched the digits. A search for meaningless
   words with `search_papers` also returned papers. Read the title and the
   excerpt of every result and check that it fits the question. Whether a
   search can return no result is not known. A weak match is not proof that
   a record exists, and a missing record is not proof that none exists.
4. The same document can appear in several results, with different
   `recordId` values and the same `url` (different parts of one document).
5. An FDA warning letter states an allegation of the FDA at one date. An
   adverse event report (FAERS, MAUDE, food and supplement reports) is a
   report that anyone can submit. It is not proof that the product caused
   the harm. A recall or an inspection record is also not a finding of harm.
6. An approval record states an approval in the United States at one date.
   A label changes over time: the SPL effective date is the date of that
   version. Say which version and which date you read. Records outside the
   United States (EMA, Health Canada, PMDA) state decisions in those places.
7. A trial record shows the registry data at one date (`lastUpdateDate`). A
   status can be old. Say the date.
8. Use `sourceTypes` and filters to match the question: `fda_records` for
   labels and approvals, `clinical_trials` for trials, `biomedical_literature`
   for papers and reference data. For papers with citation data, use
   `search_papers`.
9. Make few calls. Stop at the first refusal or limit (exit code 3).

## Known limits

- `numResults` is at most 25 for both search tools.
- `fetch_source_record` returns 48,000 characters in one window. A wrong
  `contentHash` gives the error "The source changed between reads. Restart
  reading from the beginning". Exit code is 1. Start again with no
  `startIndex` and no `contentHash`.
- A `recordId` that does not exist gives the error "Pass an arca:public-source:
  <UUID> reference or an HTTP(S) source URL." (exit code 1). The same
  message came for a PubMed URL and for the form `arca:public-source:<UUID>`
  with a UUID from a warning letter result. The bare `recordId` of a search
  result worked for a review document. Whether the other forms ever work is
  not known.
- `list_datasets` gives no update date for any dataset. The age of the index
  is not known. The `year` and date fields of each record are the only dates.
- The tool description says that a record with a partial or unknown date
  does not match a date range.
- Excerpts can contain broken characters from PDF text.
- Arca states a limit of 120 requests per minute for one IP address and a
  shared daily allowance of anonymous searches.
