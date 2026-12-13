# Open Targets Platform (`open-targets`)

The Open Targets Platform links drug targets (genes and proteins), diseases,
and drugs. The Open Targets consortium has the data and operates the server.
The server code is open source
(https://github.com/opentargets/open-targets-platform-mcp). The data has
target-disease association scores with their evidence, known drugs and
clinical reports, drug mechanisms and warnings, target tractability and
safety, genetic constraint, and GWAS data. The source does not have patient
data, drug labels, dosing, prices, or the text of articles. For FDA records,
trials outside its clinical reports, or papers, use another source.

## Tools

| Tool | What it answers |
| --- | --- |
| `search_entities` | The identifier of a target, disease, drug, variant, or study from free text. |
| `get_open_targets_graphql_schema` | The GraphQL types and fields of chosen categories. |
| `get_type_dependencies` | The GraphQL types that one type uses. |
| `query_open_targets_graphql` | Runs one GraphQL query and returns the data. |

The server has a fifth tool, `batch_query_open_targets_graphql`. The script
does not call it. Run several queries one after the other.

## `search_entities`

Finds identifiers. It returns at most 3 hits for each query string. A hit has
only `id` and `type`. It has no name or score.

| Argument | Type | Meaning |
| --- | --- | --- |
| `query_strings` | `--json-arg`, list of strings, required | One result list for each string. A plain string gives an error. |

```sh
python scripts/hsl.py call open-targets search_entities --json-arg 'query_strings=["BRCA1","aspirin","breast cancer"]'
```

- `result` is an object: each query string maps to a list of `{id, type}`.
- Types seen: `target` (ENSG ID), `disease` (MONDO or EFO ID), `drug` (CHEMBL
  ID), `variant` (`19_44908822_C_T` form), `study` (GCST ID).
- The hits of one query can have different types. `BRCA1` returned the target
  first, then two diseases. `rs7412` returned the variant, then two targets.
  Read `type` for each hit.
- A string with no match gives an empty list and exit code 0.
- A hit has no name. Query the entity (see the examples below) and read its
  `name` or `approvedSymbol` before you use the first hit.

## `get_open_targets_graphql_schema`

Returns the GraphQL schema (SDL text) of one or more categories. The text is
in `result.result`. Each answer also has a block of guidance with common
mistakes and working examples.

| Argument | Type | Meaning |
| --- | --- | --- |
| `categories` | `--json-arg`, list of strings, required | Category names. A wrong name gives an error (exit 1) that lists the valid names. |

Always use `--out`. Each answer is large (characters, measured):

| Category | Size | Has |
| --- | --- | --- |
| `platform-metadata` | 7 K | `meta` (API and data version). The only small one. |
| `drug-safety` | 68 K | Drug warnings and FAERS adverse events. |
| `target-safety`, `target-tractability`, `genetic-constraint` | 88 K each | Target safety liabilities, tractability, constraint. |
| `drug-mechanisms` | 93 K | `mechanismsOfAction` and the `Drug` type. |
| `entity-search`, `drug-indications` | 106 K to 108 K | Search, `Drug`, `drugAndClinicalCandidates`, `indications`. |
| `literature-evidence` | 127 K | Publications. |
| `disease-associations` | 130 K | `associatedDiseases`, `associatedTargets`, `evidences`, `Target`, `Disease`. |
| `genetic-associations` | 135 K | GWAS, credible sets, variants. |

Other valid categories: `cancer-genomics`, `clinical-genetics`,
`comparative-genomics`, `disease-phenotypes`, `experimental-models`,
`functional-genomics`, `molecular-interactions`, `pharmacogenomics`,
`protein-information`, `variant-annotation`.

Do not read a whole file. Search it for the type or field that you need, for
example with `grep -n "associatedDiseases("` after you replace `\n` with
real new lines. The result is a JSON string, so new lines are `\n`.

## `get_type_dependencies`

Returns the SDL of one type and its dependencies. The answer is a JSON object
with one key for each input type and a `shared` key. It can be very large:
`ClinicalReport` gave about 226 K characters. Use `--out`. A type that does
not exist gives an error (exit 1) with a list of type names.

```sh
python scripts/hsl.py call open-targets get_type_dependencies --json-arg 'type_names=["Meta"]' --out meta.json
```

## `query_open_targets_graphql`

Runs one GraphQL query. The script sends only documents that have queries
and fragments.

| Argument | Type | Meaning |
| --- | --- | --- |
| `query_string` | string, required | The document: one query, as `query ... { }` or as `{ }`. |
| `variables` | object | Values for variables that the document declares. |

Send every document with `--args-file`. A document has quotes and braces that
a shell changes. The file holds one JSON object. Escape each `"` inside the
document as `\"` in the file. Declare each variable in the operation, for
example `query($id: String!)`. A paged list uses the type `Page!`.

### Example 1: basic facts of a target

`args.json`:

```json
{"query_string": "query($id: String!) { target(ensemblId: $id) { id approvedSymbol approvedName biotype functionDescriptions genomicLocation { chromosome start end strand } proteinIds { id source } } }", "variables": {"id": "ENSG00000012048"}}
```

```sh
python scripts/hsl.py call open-targets query_open_targets_graphql --args-file args.json
```

Result: `result.data.target` with `approvedSymbol` `BRCA1` and the fields
above. `functionDescriptions` is long text from UniProt. The field
`genomicLocations` does not exist: use `genomicLocation`.

### Example 2: diseases that are associated with a target

```json
{"query_string": "query($id: String!, $page: Page!) { target(ensemblId: $id) { approvedSymbol associatedDiseases(page: $page, indirectWeight: 1) { count rows { disease { id name } score datatypeScores { id score } } } } }", "variables": {"id": "ENSG00000012048", "page": {"index": 0, "size": 25}}}
```

- Rows are sorted by `score`, highest first. Sorting is the default. Use
  `sort: {key: "score", direction: DESCENDING}` to set it. The key can also
  be a data source or data type ID. The argument `orderByScore` does not
  exist.
- `indirectWeight` (0 to 1, default 0) sets the weight of evidence from
  descendant diseases. For BRCA1, the default gave `count` 1106. With
  `indirectWeight: 1` the count was 2172, and the scores changed. Tell the
  user which setting you used.
- `datatypeScores` gives one score for each data type, for example
  `genetic_association`, `literature`, `animal_model`, `affected_pathway`.

### Example 3: drugs for a disease, and drugs for a target

```json
{"query_string": "query($id: String!) { disease(efoId: $id) { id name drugAndClinicalCandidates(page: {index: 0, size: 10}) { count rows { drugName diseaseName maxClinicalStage clinicalReportCount drug { id name drugType maximumClinicalStage } } } } }", "variables": {"id": "MONDO_0007254"}}
```

- For a target, use `target(ensemblId: $id) { drugAndClinicalCandidates(...)
  { count rows { drugName maxClinicalStage drug { id name } } } }`. It
  returned 99 rows for EGFR (`ENSG00000146648`) and 0 for BRCA1. A row of a
  target has `diseases`, a list. It does not have `diseaseName`. An empty
  list means only that the data has no drug or clinical candidate for the
  target in this list. It does not prove that no drug acts on the target.
- `maxClinicalStage` of a row is the highest stage for that pair only.
  Cetuximab had `PHASE_4` in the EGFR row and `APPROVAL` in
  `drug.maximumClinicalStage`. Use the drug field for the stage of the drug.
- Do not ask for `clinicalReports` on many rows. It lists every report of a
  pair. Three EGFR rows gave 591,000 characters. If you need the trial
  sources, ask for one row and use `clinicalReports { id source clinicalStage
  evidenceType trialOverallStatus url }`. `url` is the link to the source
  record, for example a ClinicalTrials.gov study.
- `evidenceType` is `INDICATION` or `SAFETY`.
- For one drug: `drug(chemblId: "CHEMBL1201577") { name drugType
  maximumClinicalStage tradeNames { label source } mechanismsOfAction { rows
  { mechanismOfAction actionType targets { id approvedSymbol } } }
  indications(page: {index: 0, size: 5}) { count rows { diseaseName
  maxClinicalStage } } drugWarnings(page: {index: 0, size: 5}) { count rows {
  warningType description } } }`. This worked for cetuximab.

### Example 4: evidence for one target-disease pair

```json
{"query_string": "query($t: String!, $d: String!) { target(ensemblId: $t) { approvedSymbol evidences(efoIds: [$d], datasourceIds: [orphanet], page: {index: 0, size: 5}) { count rows { id datasourceId datatypeId score diseaseFromSource confidence literature clinicalSignificances urls { url niceName } } } } }", "variables": {"t": "ENSG00000012048", "d": "MONDO_0003582"}}
```

- `datasourceIds` takes enum values: no quotes in the document. An unknown
  value gives an error (exit code 1). Values seen in the schema include
  `orphanet`, `clingen`, `gene2phenotype`, `genomics_england`, `eva`,
  `intogen`, `cancer_gene_census`, `gwas_credible_sets`. Leave the argument
  out to get all sources.
- `literature` holds PubMed IDs as strings. Some rows have an empty list.
- `evidences` includes evidence for descendant diseases. A broad disease
  can fail: `MONDO_0007254` (breast cancer) with no source filter gave a
  server error `Max query size exceeded`. Use a specific disease, a source
  filter, or `evidenceViews`.
- A pair with no evidence for the chosen source gives `count` 0 and an empty
  `rows`.

### Other fields that worked

- `meta { name apiVersion { year month revision } dataVersion { year month
  revision } dataNamespace }`: the release of the data. See below.
- `target { tractability { label modality value } geneticConstraint {
  constraintType score exp obs oe upperBin } }`.

## Read the results

1. A document that the server cannot run is an error. The script prints no
   result and exits with 1. The message has the kind of the error in
   parentheses: `TransportQueryError` (a field or an argument is wrong) or
   `GraphQLSyntaxError`. It often has the correct field, for example `Unknown
   field "genomicLocations" on type "Target". Did you mean
   "genomicLocation"?`. Correct the document and send it again.
2. An identifier that does not exist is not an error. `target`, `disease`,
   and `drug` return `null` (exit code 0). Check the identifier with
   `search_entities` and check that the entity in `data` is not `null`.
3. An association score is a 0 to 1 summary of the evidence that links a
   target and a disease. It is not a probability, not an effect size, and
   not proof of causation. Scores of different data types come from
   different methods and are not comparable. A high score can come from
   many weak items of literature. Do not rank one data type against another.
4. Paging: `page: {index, size}`. `index` starts at 0. `size` must be at
   least 1. There is no cursor. Read `count` and `rows`. `count` is the total
   only when the page has rows: a page past the end gave `count` 0.
5. Identifier forms: target `ENSG...`, disease `MONDO_...` or `EFO_...`
   (argument `efoId`), drug `CHEMBL...` (argument `chemblId`), variant
   `chr_pos_ref_alt`, study `GCST...`. The root arguments are `ensemblId`,
   `efoId`, `chemblId`, `variantId`. The field `id` of a drug is its ChEMBL ID.
6. A disease can have a MONDO ID and an EFO ID, and similar diseases have
   separate IDs (`breast cancer` and `hereditary breast ovarian cancer
   syndrome`). Choose the disease from its `name` in an answer, not from the
   rank of a search hit.
7. Clinical stage and indications come from clinical reports (for example
   ClinicalTrials.gov). A row for a drug and a disease does not mean the
   drug is approved for it. Read `maxClinicalStage` (`APPROVAL`, `PHASE_3`
   and so on) and say which stage you report.
8. Cite the data release. Query `meta` and give `dataVersion` (year and
   month) or `dataNamespace` in the answer.

## Known limits

- The script refuses a document with a `mutation` or a `subscription` and
  exits with 2.
- The largest page that worked was `size: 10000` for a list of 1106 rows.
  `size: 100000` gave `Query is too complex`. `size: 0` and a negative
  `index` give an error (exit code 1).
- Ask only for the fields that you need. A large answer needs `--out`.
- `meta` gives the data release in `dataVersion` as a 2-digit `year` and a
  `month`, for example `26` and `12`, with `dataNamespace` `platform2612`.
  `dataVersion.revision` can be an empty string.
- A rate limit of the server is not known.
