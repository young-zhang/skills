# ChEMBL (`chembl`)

ChEMBL has compounds, targets, measured bioactivity, and drug mechanisms. The
European Molecular Biology Laboratory's European Bioinformatics Institute
(EMBL-EBI) has the data. Anthropic operates this MCP server. Most
bioactivity values come from published papers. ChEMBL has no dosing, no
prescribing information, no adverse event data beyond the flags of a compound
record, no price, and no approval status for one country. Tell the user when
the question needs such data. Nothing here is medical advice about a drug for
a person.

## Tools

| Tool              | What it answers                                              |
| ----------------- | ------------------------------------------------------------ |
| `compound_search` | Which compounds match a name, a ChEMBL ID, or a structure?   |
| `get_bioactivity` | Which measurements exist for a compound, a target, or both?  |
| `target_search`   | Which targets match a name, a gene symbol, or a ChEMBL ID?   |
| `get_mechanism`   | What is the curated mechanism of action of a drug?           |
| `drug_search`     | Which drugs have an indication that matches a disease term?  |
| `get_admet`       | What are the calculated properties of a compound?            |

## Identifiers

- A compound has an ID such as `CHEMBL25` (aspirin). A drug is a compound
  with a clinical phase. The tool description says that a compound with lab
  data only has no `max_phase`.
- A target has an ID such as `CHEMBL203` (EGFR). It is a protein, a family,
  a cell line, or an organism.
- A salt has its own compound ID, and `molecule_hierarchy` gives
  `parent_chembl_id`. Imatinib is `CHEMBL941`. Its mesylate is `CHEMBL1642`.

## `compound_search`

Finds compounds. Give `name`, `chembl_id`, or `smiles`. A call with none of
them gives an error (exit code 1).

| Argument               | Type         | Required | Meaning                          |
| ---------------------- | ------------ | -------- | -------------------------------- |
| `name`, `chembl_id`, `smiles` | `--arg` | one of 3 | Name text, exact ID (wins over `name`), or structure. |
| `similarity_threshold` | `--json-arg` | no       | Integer 70 to 100. With `smiles`.|
| `max_phase`            | `--json-arg` | no       | 0, 1, 2, 3, or 4.                |
| `limit`                | `--json-arg` | no, 20   | 1 to 1000.                       |

```sh
python scripts/hsl.py call chembl compound_search --arg name=imatinib --json-arg max_phase=4 --json-arg limit=5
```

- `name` is a substring match on the name and on synonyms. `aspirin` gave 8
  compounds, with `ASPIRIN` (`CHEMBL25`) and its forms and also compounds
  with a different name. `asp` gave 168, including a protein record. A brand
  name works: `Gleevec` gave `CHEMBL941` and `CHEMBL1642`. Choose the
  compound by `pref_name` and `molecule_chembl_id`, not by order.
- `smiles` with `similarity_threshold` is a similarity search. `smiles` alone
  is a substructure search. `total` was 30000 for benzoic acid, so treat
  `total` as a limit of the server, not as an exact count. A text that is
  not a SMILES string gave an error (exit code 1).
- A name with no match gives `count: 0`, `total: 0`, `compounds: []`.
  A `chembl_id` that does not exist gives an error (exit code 1).

Result: `count` (items returned), `total` (matches), and `compounds`. Fields
of a compound: `molecule_chembl_id`, `pref_name` (can be `null`),
`molecule_type`, `max_phase`, `first_approval` (year), `withdrawn_flag`,
`black_box_warning`, `molecule_properties` (calculated: `alogp`, `full_mwt`,
`hba`, `hbd`, `psa`, `rtb`, `num_ro5_violations`, `qed_weighted`),
`smiles`, `inchi_key`, `synonyms`, `atc_classifications`, and
`molecule_hierarchy` (can be `null`).

## `get_bioactivity`

Gives measurements from the literature. A call with no filter gave 20 of
24,527,044 activities, so always give a compound, a target, or both.

| Argument             | Type         | Required | Meaning                         |
| -------------------- | ------------ | -------- | ------------------------------- |
| `molecule_chembl_id` | `--arg`      | no       | Compound ID.                    |
| `target_chembl_id`   | `--arg`      | no       | Target ID.                      |
| `activity_type`      | `--arg`      | no       | `IC50`, `EC50`, `Ki`, `Kd`, `AC50`, `GI50`, `ED50`, `Potency`. |
| `min_value`, `max_value` | `--json-arg` | no   | Range of the standard value. Give `unit` too. |
| `unit`               | `--arg`      | no       | `pM`, `nM`, `uM`, `mM`, `M`.    |
| `min_pchembl`        | `--json-arg` | no       | 0 to 14.                        |
| `limit`              | `--json-arg` | no, 20   | 1 to 1000. 1000 gave 1.8 MB.    |

```sh
python scripts/hsl.py call chembl get_bioactivity --arg molecule_chembl_id=CHEMBL941 --arg target_chembl_id=CHEMBL1862 --arg activity_type=IC50 --json-arg limit=20 --out act.json
```

The result has `count`, `total`, `summary`, and `activities`. There is no
paging argument: you get the first `limit` rows, not sorted by potency. Use
the filters to reach other rows.

Fields of an activity that matter:

- `standard_type`, `standard_relation`, `standard_value`, `standard_units`:
  the value that ChEMBL converted to one unit. `standard_relation` is `=`,
  `>`, or `<`. A `>` value is a limit, not a measurement.
- `type`, `relation`, `value`, `units`: the value as the paper gave it. They
  can differ from the standard fields (for example `uM` for `0.038`).
- `pchembl_value`: see Read the results. It is `null` for many rows.
- `target_chembl_id`, `target_pref_name`, `target_organism`.
- `document_chembl_id`, `document_journal`, `document_year` (the paper).
- `assay_chembl_id`, `assay_description`, `assay_type` (`B` binding, `F`
  functional, `A` ADME, `T` toxicity, `P` physicochemical).
- `data_validity_comment`, `potential_duplicate` (1: a likely repeat).

## `target_search`

| Argument           | Type         | Required | Meaning                          |
| ------------------ | ------------ | -------- | -------------------------------- |
| `target_name`, `gene_symbol`, `target_chembl_id` | `--arg` | no | Part of a name, a gene symbol such as `EGFR`, or an exact ID. |
| `target_type`      | `--arg`      | no       | `SINGLE PROTEIN`, `PROTEIN COMPLEX`, `PROTEIN FAMILY`, `ORGANISM`, `TISSUE`, `CELL-LINE`, `NUCLEIC-ACID`, `SUBCELLULAR`. |
| `organism`         | `--arg`      | no       | For example `Homo sapiens`.      |
| `limit`            | `--json-arg` | no, 20   | 1 to 1000.                       |

```sh
python scripts/hsl.py call chembl target_search --arg gene_symbol=EGFR --arg organism="Homo sapiens" --json-arg limit=5
```

`gene_symbol=EGFR` with `organism` `Homo sapiens` gave 15 targets. The first
was `CHEMBL203` (`SINGLE PROTEIN`). The others were families and complexes
that include EGFR. No match gives `count: 0`. Fields: `target_chembl_id`,
`pref_name`, `target_type`, `organism`, `tax_id`, and `components`
(`accession`, `gene_symbol`).

## `get_mechanism`

Gives the curated mechanism of action of drugs and drug candidates.

| Argument             | Type         | Required | Meaning                       |
| -------------------- | ------------ | -------- | ----------------------------- |
| `molecule_chembl_id`, `target_chembl_id` | `--arg` | no | Compound ID, or target ID (finds the drugs that act on it). |
| `action_type`        | `--arg`      | no       | `INHIBITOR`, `AGONIST`, `ANTAGONIST`, `BLOCKER`, `MODULATOR`, `OPENER`, `ACTIVATOR`, `POSITIVE ALLOSTERIC MODULATOR`, `NEGATIVE ALLOSTERIC MODULATOR`, `PARTIAL AGONIST`, `INVERSE AGONIST`. |
| `limit`              | `--json-arg` | no, 20   | 1 to 1000.                    |

```sh
python scripts/hsl.py call chembl get_mechanism --arg molecule_chembl_id=CHEMBL941
```

Result: `count`, `total`, `summary`, and `mechanisms`. Each item has
`mechanism_of_action`, `target_chembl_id`, `action_type`,
`direct_interaction`, `disease_efficacy`, `mechanism_comment`,
`parent_molecule_chembl_id`, `max_phase`, and `mechanism_refs`. For
`CHEMBL941` the 4 rows have `molecule_chembl_id` `CHEMBL1642` (the mesylate)
and `parent_molecule_chembl_id` `CHEMBL941`. A compound with no mechanism
and an ID that does not exist both give `count: 0`.

## `drug_search`

Finds drugs by an indication term. `indication` is required.

| Argument             | Type         | Required | Meaning                       |
| -------------------- | ------------ | -------- | ----------------------------- |
| `indication`         | `--arg`      | yes      | Disease term.                 |
| `drug_name`, `molecule_chembl_id` | `--arg` | no | Part of a name, or a compound ID. |
| `max_phase`          | `--json-arg` | no       | 0 to 4.                       |
| `only_approved`      | `--json-arg` | no, false| `true` keeps `max_phase` 4.   |
| `limit`              | `--json-arg` | no, 20   | 1 to 1000. Keep it small.     |

```sh
python scripts/hsl.py call chembl drug_search --arg indication=hypertension --json-arg only_approved=true --json-arg limit=5
```

The match is on the MeSH heading and the EFO term of an indication, by part
of the text. `hypertension` also matched `Ocular Hypertension`.
`high blood pressure` and `Diabetes Mellitus, Type 2` gave nothing. Use the
MeSH heading. Each drug has `indications`: a list with `mesh_id`,
`mesh_heading`, `efo_id`, `efo_term`, `max_phase_for_ind`, and
`indication_refs`. The lists were short: `hypertension` with
`only_approved` gave 2 drugs, and `asthma` gave 1 drug. They are not
complete lists of drugs for a disease.

## `get_admet`

Gives calculated properties of one compound. `molecule_chembl_id` is required.

```sh
python scripts/hsl.py call chembl get_admet --arg molecule_chembl_id=CHEMBL25
```

Result: `found` and `properties`: `alogp`, `molecular_weight`, `mw_freebase`,
`psa`, `hba`, `hbd`, `rtb`, `aromatic_rings`, `heavy_atoms`,
`num_ro5_violations`, `ro3_pass`, `qed_weighted`, `molecular_formula`. The
values come from the structure, not from measurements. A peptide
(`CHEMBL387244`) had `null` for most of them.

## Read the results

- `max_phase` 4 means approved somewhere (the tool description says
  "e.g., FDA/EMA approved"). It does not say where, for which indication, or
  that the drug is on the market now. `max_phase_for_ind` is the phase for one
  indication: a phase 4 drug can be phase 1 for another one (indomethacin for
  asthma: 1). `withdrawn_flag` and `black_box_warning` are flags only.
- A `count: 0` result means no row for these IDs and filters, not that no
  data exists. The tool message says that ChEMBL lists a parent compound and
  its salts under separate IDs, so try both IDs, or fewer filters.
- A bioactivity row is one measurement from one paper. Assay conditions
  differ, so two IC50 values are not directly comparable. When you give a
  value, give the type, the relation, the value and unit, the target, and the
  `assay_chembl_id` or `document_chembl_id`. Never drop a `>` or `<`.
- `pchembl_value` is -log10 of the molar IC50, Ki, Kd, EC50, AC50, Potency, or
  ED50. The tool description says that ChEMBL sets it only when the relation
  is `=` and the unit is `nM`. `7.42` is 38 nM. A higher value means a lower
  concentration: more potency or affinity in that assay. It does not mean a
  larger maximum effect. It is `null` for other rows.
- `standard_value` can be of a type that is not a potency (`Log K'`,
  `Activity` in percent). Set `activity_type` when you want potency.
- `total` can be larger than `count`. There is no paging: only the first
  `limit` rows come. Say so when `total` is larger.
- `get_admet` gives calculated values. The tool description says to use
  `get_bioactivity` with an ADMET target for measured data, for example
  `CHEMBL240` (hERG) or `CHEMBL340` (CYP3A4). This use is not verified.

## Known limits

- A call with a small `limit` took about 2 seconds. `drug_search` with a
  `limit` of 100 and of 1000 timed out (exit code 3). Keep `limit` small.
- An ID that does not exist gives an error (exit code 1) in
  `compound_search` and `get_admet`. The other tools give `count: 0`. A
  limit outside 1 to 1000 and a threshold below 70 give an error.
- The data age and the ChEMBL version are not stated by the server.
