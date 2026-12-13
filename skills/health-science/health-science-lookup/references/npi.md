# NPI Registry (`npi`)

The NPPES registry of the U.S. Centers for Medicare & Medicaid Services (CMS)
has one record for each National Provider Identifier (NPI). An NPI is a
10-digit number for a U.S. health care provider. Anthropic operates this MCP
server. The data is the public NPPES data. The registry has self-reported
identity, taxonomy (specialty) code, and address data. It has no coverage,
claims, quality, or price data. It does not prove that a license is current,
and it has no board certification or sanction data. Tell the user when the
question needs such data.

## Tools

| Tool           | What it answers                                                    |
| -------------- | ------------------------------------------------------------------ |
| `npi_validate` | Is this string a well-formed NPI (format and check digit)?         |
| `npi_lookup`   | What is the registry record of this NPI?                           |
| `npi_search`   | Which records match a name, organization, specialty, or location?  |

## `npi_validate`

Checks the format (10 digits) and the check digit. It sends no registry
request. Leading and trailing spaces are removed first.

| Argument | Type    | Required | Meaning                      |
| -------- | ------- | -------- | ---------------------------- |
| `npi`    | `--arg` | yes      | The NPI as text, 10 digits.  |

```sh
python scripts/hsl.py call npi npi_validate --arg npi=1234567893
```

Valid result: `{"npi": "1234567893", "is_valid": true, "reason": null}`.
An invalid NPI does not give `is_valid: false`. The tool returns an error
instead (exit code 1). The message tells the cause, for example
`Invalid check digit: expected 3, got 0` or `NPI must be exactly 10 digits,
got 5`. Treat that error as the answer "not a valid NPI".

## `npi_lookup`

Returns the registry record of one NPI. The tool validates the NPI first.

| Argument | Type    | Required | Meaning                      |
| -------- | ------- | -------- | ---------------------------- |
| `npi`    | `--arg` | yes      | The NPI as text, 10 digits.  |

```sh
python scripts/hsl.py call npi npi_lookup --arg npi=1881018208
```

Fields of `result`:

- `found`: `true` or `false`. A well-formed NPI that has no record gives
  `{"found": false, "record": null}` with exit code 0.
- `record.npi`, `record.name`, `record.enumeration_type` (`Individual` or
  `Organization`).
- `record.basic`: `status` (`A` active, `D` deactivated), `credential`,
  `sex`, `enumeration_date` (date of issue), `last_updated`.
- `record.primary_taxonomy`: `code` (NUCC taxonomy code), `desc`, `state`,
  `license`. `state` and `license` are `null` when the provider gave none.
- `record.primary_practice_address`: `address_1`, `address_2`, `city`,
  `state`, `postal_code` (9 digits without a hyphen when known),
  `country_code`, `telephone_number`.
- `record.raw`: the full NPPES record. It has `addresses` (practice and
  mailing), `taxonomies` (all, with `primary`), `identifiers`, `endpoints`,
  `other_names`, `practiceLocations`, and, for an organization,
  `basic.authorized_official_*` fields (the name, title, and phone of a
  person). Read `raw` only when the user needs those details.

## `npi_search`

Searches the registry by name, organization, specialty, or place.

| Argument               | Type         | Meaning                                         |
| ---------------------- | ------------ | ----------------------------------------------- |
| `first_name`           | `--arg`      | Individuals only. Alias expansion is on.        |
| `last_name`            | `--arg`      | Individuals only.                               |
| `use_first_name_alias` | `--json-arg` | `false` turns off nickname expansion.           |
| `organization_name`    | `--arg`      | Organizations only. Also matches other names.   |
| `taxonomy_description` | `--arg`      | Specialty text, for example `Pharmacy`.         |
| `enumeration_type`     | `--arg`      | `NPI-1` (individual) or `NPI-2` (organization). |
| `city`, `state`        | `--arg`      | `state` is a 2-letter code.                     |
| `postal_code`          | `--arg`      | 5 or 9 digits. Trailing `*` allowed.            |
| `address_purpose`      | `--arg`      | `LOCATION`, `MAILING`, `PRIMARY`, `SECONDARY`.  |
| `country_code`         | `--arg`      | 2 letters. Alone only for non-US countries.     |
| `number`               | `--arg`      | An NPI. Use `npi_lookup` for this.              |
| `limit`                | `--json-arg` | 1 to 200. Default 10.                           |
| `skip`                 | `--json-arg` | 0 to 1000. Default 0.                           |

```sh
python scripts/hsl.py call npi npi_search --arg organization_name="Mayo*" --arg state=MN --arg enumeration_type=NPI-2 --json-arg limit=5
```

Fields of `result`: `count` (items in this reply), `total`, `next_skip`, and
`items`. Each item has `npi`, `name`, `enumeration_type`,
`primary_taxonomy_code`, `primary_taxonomy_desc`, `primary_practice_address`
(one text line), and `phone`. An item has no status field. Call
`npi_lookup` to see `status`.

## Read the results

- `npi_validate` and a valid check digit prove only the format. Many valid
  numbers were never issued. Use `npi_lookup` to see if a record exists.
- `found: false` from `npi_lookup` means that the registry returned no record
  for that NPI. It is not an error. A malformed NPI is an error (exit code
  1), not `found: false`.
- Check `record.basic.status`. `A` is active. `D` means deactivated. The tool
  description says that a deactivated record stays in the registry. How a
  deactivated record looks in a reply is not known.
- NPI-1 is a person. NPI-2 is an organization. `first_name` and `last_name`
  match NPI-1 records only. `organization_name` matches NPI-2 records only.
  An organization can hold many NPIs (for example, one for each site or
  service line), so one name can give several NPI-2 records with the same
  address. The registry does not mark one of them as the main NPI. Show the
  records, and say that the registry cannot tell which NPI the organization
  uses for a given purpose.
- Read the `name` of every item. A name search can return a record whose
  `name` does not contain the search text (a former or other name, or a
  middle name). Do not report such a record as a match.
- `address_purpose` is not set by default. The search then uses mailing
  addresses and practice addresses. An item can appear for a city that is
  only its mailing address, while `primary_practice_address` shows another
  place. Set `address_purpose=LOCATION` to match practice locations.
- `taxonomy_description` matches the text of the specialty. `Cardiology` does
  not match `Cardiovascular Disease`. Use a trailing `*` (`Cardio*`) to match
  more. A search for `Cardiology` in one city also returned pharmacists whose
  taxonomy text has the word.
- The registry is self-reported. NPPES does not verify it. The license
  fields (`license`, `state`) are often `null`. An active NPI is not proof of
  a current license. Send the user to the state licensing board for that.
- The registry has no patient data and no claims. Do not put patient data
  in an argument.

## Known limits

- A search that violates a rule often returns `count: 0` with no error. These
  gave empty results with exit code 0: `state` alone, `state` with only
  `enumeration_type`, a 1-character wildcard (`S*`), and `country_code=US`
  alone. Add a name, specialty, or city.
- A wildcard needs at least 2 characters before `*`. The tool description
  says the wildcard works for `first_name`, `last_name`, `organization_name`,
  `taxonomy_description`, and `postal_code`. A `last_name` wildcard (`Smit*`)
  returned records with other last names in the first results. Use the
  full last name when you can. A full `last_name` with `first_name=Jo*`
  also returned records whose last name differs. Check each `name`.
- `limit` above 200 and `skip` above 1000 give an error (exit code 1). A
  reply with `skip=1000` and `limit=200` had 191 items.
  The tool description says that at most 1,200 results are reachable.
  A query with more matches cannot be listed in full. Narrow the query.
- `total` is `0` and `next_skip` is `null` in every search reply, also when
  more results exist. Do not use them. Page with `skip`: add `limit` to
  `skip` until a reply has fewer items than `limit`. A `skip` above 1000 is
  an error, so the results after that are not reachable.
- Alias expansion is on by default (`Robert` also finds nicknames). Set
  `use_first_name_alias` to `false` to match the exact first name. For
  `Robert`, the results with and without the alias were the same.
- The registry reply has no data date. The `last_updated` field of a record
  is the date of the last change of that record.
