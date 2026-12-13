# CMS Coverage (`cms-coverage`)

The Medicare Coverage Database (MCD) of the U.S. Centers for Medicare &
Medicaid Services (CMS) has the Medicare coverage policy documents. National
documents are National Coverage Determinations (NCDs), National Coverage
Analyses (NCAs), Coding Analyses for Labs (CALs), MEDCAC meetings, and
technology assessments. Local documents are Local
Coverage Determinations (LCDs), proposed LCDs, and billing and coding
articles. Anthropic operates this MCP server. The server has policy
documents only. It has no claim data, no patient data, no payment rates, no
Part D formulary data, and no fee schedule. A document is a policy. It is not
a coverage decision for one patient or one claim, and it is not a promise of
payment. Tell the user when the question needs more than a policy.

## Tools

| Tool                       | What it answers                                          |
| -------------------------- | -------------------------------------------------------- |
| `search_national_coverage` | Which NCDs, NCAs, CALs, MEDCAC meetings match a title?   |
| `search_local_coverage`    | Which LCDs, proposed LCDs, articles match a title?       |
| `get_coverage_document`    | What is in one NCD, NCA, or CAL?                         |
| `batch_get_ncds`           | What is in each of up to 20 NCDs?                        |
| `get_contractors`          | Which Medicare Administrative Contractors (MACs) exist?  |
| `get_whats_new_report`     | Which documents are new or changed lately?               |
| `sad_exclusion_list`       | Which drugs are on a self-administered drug (SAD) list?  |

## Arguments that all search tools share

| Argument      | Type         | Meaning                                              |
| ------------- | ------------ | ---------------------------------------------------- |
| `keyword`     | `--arg`      | Matches the document title only.                     |
| `limit`       | `--json-arg` | 1 to 200. Default 20. Above 200 is an error.         |
| `page_token`  | `--arg`      | The `next_page_token` of the last reply, unchanged.  |
| `count_total` | `--json-arg` | `true` adds `total`. Otherwise `total` is `null`.    |
| `sort_by`     | `--arg`      | Depends on the tool. See each section.               |
| `sort_order`  | `--arg`      | `asc` or `desc`. Default `desc`.                     |

A reply has `count` (items in this reply), `total`, `next_page_token`, and
`items`. `next_page_token` is `null` on the last page. A made-up token gives
an error (exit code 1). Send the same arguments with the new token. The
reply of some tools has an extra `result` level.

## `search_national_coverage`

`document_type` is `ncd` (default), `nca`, `cal`, `medcac`, or
`technology_assessment`. `sort_by` is `title`, `last_updated_sort`, or
`document_id`.

```sh
python scripts/hsl.py call cms-coverage search_national_coverage --arg keyword=cardiac --json-arg limit=5 --json-arg count_total=true
```

An NCD item has `document_id`, `document_version`, `document_display_id`
(the manual section, for example `10.6`), `document_type`, `title`,
`chapter`, `last_updated` (MM/DD/YYYY), and `url` (a path on cms.gov). An NCA
item has `document_id`, `title`, `status`, `open_date`, `last_updated`. A
MEDCAC item has `medcacid`, `title`, `meeting_date`, `status`, `url`. Some
fields are `null` in the replies seen. A search with no match gives
`count: 0` and `items: []`, with exit code 0.

## `search_local_coverage`

`document_type` is `lcd` (default), `proposed_lcd`, or `article`. `sort_by`
is `title`, `updated_on_sort`, `effective_date`, or `document_id`.

```sh
python scripts/hsl.py call cms-coverage search_local_coverage --arg keyword=oxygen --arg document_type=lcd --json-arg count_total=true
```

An item has `document_id`, `document_version`, `document_display_id`
(`L` + number for an LCD, `A` + number for an article, `DL` for a proposed
LCD), `title`, `contractor_name_type` (the contractor and its type, for
example `(MAC - Part A, MAC - Part B)` or `(DME MAC)`), `effective_date`,
`retirement_date` (`N/A` when the document is in effect), `updated_on`, and
`url`. `contractor_name` is `null`. The `contractor_id` argument has no
effect. See "Known limits".

## `get_coverage_document`

Returns one document. `document_type` is `ncd`, `nca`, or `cal`. It does not
accept `lcd` or `article`. `document_id` is an integer (`--json-arg`).

```sh
python scripts/hsl.py call cms-coverage get_coverage_document --json-arg document_id=105 --arg document_type=ncd
```

- NCD fields: `document_display_id`, `title`, `publication_number`,
  `benefit_category`, `effective_date`, `effective_end_date` (`N/A` when in
  effect), `implementation_date`, `item_service_description`,
  `indications_limitations` (the coverage rule), `cross_reference`,
  `transmittal_number`, `revision_history`, `other_text`, `ama_statement`,
  `reasons_for_denial`. Text fields have escaped HTML (`&lt;p&gt;`). Remove
  the tags when you quote the text.
- NCA fields: `document_display_id`, `document_status`, `title`, contact
  fields, `last_updated`. It has the status of an analysis. It has no
  decision text.
- An ID that does not exist gives `count: 0`, not an error.
- To read an LCD or an article, take the `url` from the search item and give
  it to the user. This server has no tool that returns the text of an LCD or
  an article.

## `batch_get_ncds`

Same fields as `get_coverage_document` for each NCD. `document_ids` is a list
of 1 to 20 integers.

```sh
python scripts/hsl.py call cms-coverage batch_get_ncds --json-arg document_ids='[105, 362]'
```

The reply has `total_requested`, `successful`, `failed`, and `results`. Each
entry has `document_id`, `success`, `error`, and `item`. A missing ID fails
alone (`"error": "NCD document 999999 not found"`) and the other IDs still
return.

## `get_contractors`

Lists the MACs. The reply has 144 items: `contractor_id`, `contractor_version`,
`contractor_name`, `contract_type_id`, `contract_subtype_id`,
`contract_number`. One company can have several IDs (one for each contract).

```sh
python scripts/hsl.py call cms-coverage get_contractors
```

The reply has no state or region. The tool description says that the API has
no state-to-contractor map. The `contractor_id` argument did not filter the
list (see "Known limits").

## `get_whats_new_report`

`scope` is required: `national` or `local`.

| Argument        | Type         | Scope    | Meaning                                |
| --------------- | ------------ | -------- | -------------------------------------- |
| `document_type` | `--json-arg` | national | List of `NCD`, `NCA`, `CAL`, `MEDCAC`, `TA`, `MCD`. |
| `timeframe`     | `--json-arg` | national | Days back, 1 to 120. Default 30.       |
| `contractor_id` | `--json-arg` | local    | Described as a filter. Not verified.   |
| `start_date`    | `--arg`      | local    | `YYYYMMDD`. Gives an error.            |

```sh
python scripts/hsl.py call cms-coverage get_whats_new_report --arg scope=national --json-arg timeframe=60 --json-arg document_type='["NCD"]'
```

Items have `document_id`, `document_type`, `title`, `last_updated` or
`updated_on`, and `effective_date`. A local item can have `note`, for example
`FutureNotice Ends 01/23/2027`: the document is a notice and its
`effective_date` is in the future.

## `sad_exclusion_list`

Searches the self-administered drug (SAD) exclusion list. Each contractor
publishes its own list in an article.

| Argument      | Type    | Meaning                                              |
| ------------- | ------- | ---------------------------------------------------- |
| `keyword`     | `--arg` | Drug or brand text, for example `insulin`.           |
| `hcpcs_code`  | `--arg` | HCPCS code. See "Known limits".                      |
| `date_option` | `--arg` | `current` (default), `effect`, or `range`.           |
| `start_date`, `end_date` | `--arg` | `YYYYMMDD`, used with `date_option`.  |

```sh
python scripts/hsl.py call cms-coverage sad_exclusion_list --arg keyword=insulin --json-arg limit=5 --json-arg count_total=true
```

An item has `document_id` and `document_display_id` (an article, `A`+number),
`code_id`, `code_description`, `drug_brand_name`, `contractor_name_type`,
`effective_date`, `retirement_date`, `updated_on`, and `url`. The same drug
can appear in the list of several contractors, and one article has many
rows. `sort_by` is `title`, `code_id_sort`, `drug_brand_name`,
`updated_on_sort`, or `effective_date`.

## Read the results

- An NCD applies to all of Medicare. An LCD or an article applies only in the
  jurisdiction of the MAC that published it. `contractor_name_type` shows the
  MAC. Tell the user that a local rule depends on the MAC that processes the
  claim. For most services that is the MAC of the provider's state. For
  durable medical equipment it is the MAC of the place where the patient
  lives. This server cannot map a state to a MAC.
- An NCD can be silent on a service. Then a MAC can have an LCD for it. When
  no LCD exists, the MAC decides each claim. Search both lists.
- The IDs of NCDs, NCAs, and CALs are separate lists. ID 327 is a different
  document as an NCD and as an NCA. Always give `document_type` and use an ID
  from a search of the same type.
- `keyword` matches the title only, not the full text. A search for a drug,
  a code, or a condition can miss a document that has the word only in the
  body. Try several title words and shorter words.
- Check dates before you say that a rule applies. For an NCD, a title with
  `RETIRED` and a filled `effective_end_date` mean the NCD is no longer in
  effect. For a local document, `retirement_date` is `N/A` while the document
  is in effect, and a document can have an `effective_date` in the future.
- A document is not a decision for one claim. Coverage of one claim also
  depends on the contractor, the diagnosis, and the claim facts.
- The SAD list tells only that a contractor does not pay a drug under Part B
  as self-administered. No match does not mean that Part B pays. The tool
  description says that some pills are covered under Part B in set cases
  (for example some oral anticancer and antiemetic drugs) and that
  self-administered drugs usually belong to Part D. For a drug, read the
  article of the contractor that applies.
- Content license: the `ama_statement` field of an NCD is for the AMA
  statement on CPT. It was empty in NCD 105. The description of
  `sad_exclusion_list` says that its license token is managed by the server.
  CPT codes belong to the American Medical Association. Do not copy long
  CPT code tables into an answer. Give the document and link instead.

## Known limits

- `contractor_id` has no effect in `search_local_coverage`. The same
  `total` (939 without `keyword`) came back for IDs 236, 239, and 999999.
  Filter on `contractor_name_type` yourself.
- `get_contractors` with `contractor_id=236` returned all 144 contractors.
  Pick the entry in the list yourself.
- `get_whats_new_report` with `scope=local` and `start_date` and `end_date`
  returned `Bad request` (exit code 1), with the dates in
  `YYYYMMDD` form. Local scope without dates works. The reply for it had 24
  items. The 30-day national report returned 3 items.
- `hcpcs_code=J0135` and `keyword=imatinib` gave `total: 0` in
  `sad_exclusion_list`. The rows seen use the code `C9399` (unclassified
  drugs) with the drug in `drug_brand_name`. Search by `keyword` and read
  `drug_brand_name`. A search for `adalimumab` had 41 rows.
- Reply dates are MM/DD/YYYY. Input dates are `YYYYMMDD`. The server states
  no data date.
