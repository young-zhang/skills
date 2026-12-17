# Clinical Trials (`clinical-trials`)

This server gives access to the study records of ClinicalTrials.gov, the trial
registry of the U.S. National Library of Medicine. Anthropic operates the MCP
server. A record is what the sponsor or investigator reported. The only results
data that the server has are the counts of deaths and of participants with
serious adverse events. It has no outcome results, no last-update date, no drug
approvals, and no trial registries other than ClinicalTrials.gov (for example EU
CTIS or ISRCTN trials that are not also on ClinicalTrials.gov). Tell the user
when the answer needs such data.

## Tools

| Tool | What it answers |
| ---- | --------------- |
| `search_trials` | Which trials match a condition, drug, place, sponsor, or Essie query |
| `get_trial_details` | What is in the record of one NCT ID |
| `search_by_sponsor` | Which trials a company or institution sponsors |
| `search_investigators` | Which investigators and sites run trials in an area |
| `analyze_endpoints` | Which outcome measures one trial or a set of trials lists |
| `search_by_eligibility` | Which recruiting trials match a condition and do not exclude a given age and sex |

Arguments of type string use `--arg`. Numbers, booleans, and lists use
`--json-arg`.

## `search_trials`

Finds trials. Give at least one of `condition`, `intervention`, `location`,
`sponsor`, or `advanced_query`. With none of them, the call fails (exit 1).

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `condition`, `intervention`, `location`, `sponsor` | `--arg` | Text. Boolean `AND`, `OR`, `NOT`, quotes for a phrase, and parentheses work. |
| `status` | `--arg` or `--json-arg` | One value (`--arg status=RECRUITING`) or a list (`--json-arg status='["RECRUITING","NOT_YET_RECRUITING"]'`). A value outside the list of 14 statuses fails (exit 1). |
| `phase` | `--arg` or `--json-arg` | One of `EARLY_PHASE1`, `PHASE1`, `PHASE2`, `PHASE3`, `PHASE4`, `NA`, or a list of them. |
| `study_type` | `--arg` | `INTERVENTIONAL`, `OBSERVATIONAL`, or `EXPANDED_ACCESS`. |
| `advanced_query` | `--arg` | Essie expression. See "Essie queries" below. |
| `page_size` | `--json-arg` | 1 to 1000. Default 10. 1001 fails (exit 1). |
| `page_token` | `--arg` | The `next_page_token` of the previous page. |
| `count_total` | `--json-arg` | `true` fills `total`. Default `false`. |

```sh
python scripts/hsl.py call clinical-trials search_trials --arg condition="lung cancer" --arg intervention=pembrolizumab --json-arg status='["RECRUITING"]' --json-arg count_total=true --json-arg page_size=10
```

Result fields: `count` (items on this page), `total` (a number only when
`count_total` is `true`, else `null`), `next_page_token` (`null` on the last
page), and `items`. Each item has `nct_id`, `title`, `status`, `phase` (a list,
or `null` for studies without a phase), `conditions`, `interventions`,
`sponsor`, `enrollment`, `start_date`, `primary_completion_date`,
`locations_count`, `study_type`, and `status_verified_date`. Dates can have only
year and month (for example `2027-06`). An item has no results flag, no
last-update date, and no eligibility text. `get_trial_details` has the results
flag and the eligibility text. No tool returns the last-update date.

Essie queries: `AREA[StartDate]RANGE[2025-01-01,MAX]` and
`AREA[LastUpdatePostDate]RANGE[2026-01-01,MAX]` both work as filters, and
`AREA[OverallStatus]RECRUITING AND AREA[Phase]PHASE3` works. An unknown field
fails (exit 1, "Bad request"). Use `LastUpdatePostDate` to filter by update
date, because no tool returns that date.

A search with no match returns `count` 0, `total` 0 (with `count_total`), an
empty `items`, and exit code 0.

## `get_trial_details`

Returns the full record of one trial.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `nct_id` | `--arg` | `NCT` and 8 digits. Lower case works. Required. |

```sh
python scripts/hsl.py call clinical-trials get_trial_details --arg nct_id=NCT02142738 --out result.json
```

Result: `found` and `trial`. `trial` has `nct_id`, `title`, `brief_title`,
`acronym`, `status`, `why_stopped`, `phase`, `study_type`, `conditions`,
`interventions`, `intervention_details`, `arms`, `sponsor`, `collaborators`,
`enrollment`, `enrollment_type`, `allocation`, `intervention_model`, `masking`,
`start_date`, `primary_completion_date`, `completion_date`,
`status_verified_date`, `brief_summary`, `detailed_description`,
`eligibility_criteria` (free text), `minimum_age`, `maximum_age`, `sex`,
`healthy_volunteers`, `primary_outcomes`, `secondary_outcomes`,
`other_outcomes`, `adverse_events`, `locations`, `central_contacts`,
`references`, `note`, `url`, and `has_results`.

- `has_results` is `true` when the registry holds a results record. The tool
  does not return the outcome results (effect sizes, p-values). Send the user to
  `url` for them.
- `adverse_events` is `null` when the record has no such results. Else it has
  `time_frame`, `description`, `deaths_comment`, and `groups`. Each group has
  `title`, `description`, `deaths_from_any_cause`, `deaths_counted_among`,
  `participants_with_serious_events`, and `serious_events_counted_among`. Give
  each count together with its "counted among" number and the `time_frame`, and
  give each limit from `description`, for example when it leaves out some
  events. A count that is `null` was not reported: it is not zero. One
  participant can be in more than one group, for example after a switch to the
  other treatment, so do not add the groups. The tool does not return single
  event types or events that are not serious.
- `enrollment_type` is `ACTUAL`, `ESTIMATED`, or `null`. Say "planned" for an
  estimated number.
- `allocation`, `intervention_model`, and `masking` give the study design, for
  example `RANDOMIZED`, `PARALLEL`, and `DOUBLE`. They are `null` when the
  record does not state them, as for an observational study. `masking` `NONE`
  means open label.
- `minimum_age` or `maximum_age` is `null` when the record lists no such limit.
- `central_contacts` has the contacts for the whole study: `name`, `phone`,
  `phone_ext`, and `email`. Each site in `locations` has the same fields in
  `contact_details`. It is `null` when the record lists no phone and no email
  for the site, and for every site when more than 50 sites list one. Then use
  `central_contacts` or `url`.
- `references` has at most 50 articles of the record, each with `pmid`, `type`
  (for example `RESULT`, `DERIVED`, or `BACKGROUND`), `citation`, and
  `retractions`. The list can be incomplete. `retractions` `null` does not prove
  that an article was not retracted. Check the article in `pubmed`.
- `note` says which site contacts or articles the answer leaves out, and gives a
  warning about the articles. It is `null` when there is nothing to say.
- An NCT ID that has the right form but no record fails with exit 1
  ("Resource not found in upstream API"). A wrong form (for example `garbage`)
  fails with exit 1 ("nct_id must be 'NCT' followed by 8 digits").

## `search_by_sponsor`

Same as `search_trials` with a sponsor filter, with the same result shape.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `sponsor_name` | `--arg` | Organization name. Required. |
| `condition`, `phase`, `status` | as in `search_trials` | Optional filters. |
| `page_size`, `page_token`, `count_total` | as in `search_trials` | Paging. |

```sh
python scripts/hsl.py call clinical-trials search_by_sponsor --arg sponsor_name=Pfizer --arg phase=PHASE3 --json-arg count_total=true --json-arg page_size=20
```

The name match is not reliable for a company whose registered name differs.
`Moderna` found 1 trial (a trial of another sponsor), and `ModernaTX` found 29
Phase 3 trials. The matched organization can be a collaborator and not the lead
sponsor. Check the `sponsor` field of each item, and try the legal name.

## `search_investigators`

Lists investigators from the first `page_size` trials that match. It is a
sample of trials, not a full list of investigators.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `condition`, `institution`, `location`, `investigator_name` | `--arg` | At least one is required, or the call fails (exit 1). |
| `status` | as in `search_trials` | Optional. |
| `page_size` | `--json-arg` | Trials to analyze. Default 20. Maximum 1000. |

```sh
python scripts/hsl.py call clinical-trials search_investigators --arg condition=Alzheimer --arg institution="Mayo Clinic" --json-arg page_size=20
```

Result: `count`, `total_before_cut`, `trials_analyzed`, and `investigators`.
Each entry has `name`, `role` (for example `PRINCIPAL_INVESTIGATOR`,
`STUDY_DIRECTOR`), `affiliation`, `facility`, `location`, `nct_id`,
`study_title`, and `condition`. `facility` and `location` are often `null`.
Some entries are a job title (`Medical Director`), not a person. One person can
appear once for each trial. `investigator_name` matches by text, so `Smith`
returns many different people.

## `analyze_endpoints`

Lists the outcome measures that trials register. Give `nct_id` for one trial or
`condition` for many. If you give both, the tool description says `nct_id`
wins. If you give neither, the call fails (exit 1).

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `nct_id` | `--arg` | One trial. A missing trial fails (exit 1). |
| `condition` | `--arg` | Aggregate mode. |
| `phase` | `--arg` or `--json-arg` | As in `search_trials`. |
| `start_date_after` | `--arg` | `YYYY-MM-DD`. |
| `page_size` | `--json-arg` | Trials to analyze. Default 50. Maximum 1000. |

```sh
python scripts/hsl.py call clinical-trials analyze_endpoints --arg condition=diabetes --json-arg phase='["PHASE3"]' --json-arg page_size=20 --out endpoints.json
```

Result: `trials_analyzed`, `nct_id`, `condition`, `primary_endpoints`,
`secondary_endpoints`, `other_endpoints`, and `common_measures`. Each endpoint
has `measure`, `time_frame`, `description`, and `type`. `common_measures` is a
list of measure names. The result lists what each trial planned to measure. It
has no outcome values and does not say which endpoint a drug met. Aggregate
mode returns all endpoints in one flat list: 20 Phase 3 diabetes trials gave 29
primary and 150 secondary endpoints (about 82,000 characters). Use `--out` and
a small `page_size`.

## `search_by_eligibility`

Finds recruiting trials whose age and sex fields do not exclude a given profile.

| Argument | Type | Meaning |
| -------- | ---- | ------- |
| `condition` | `--arg` | Condition. |
| `eligibility_keywords` | `--arg` | Words to find in the criteria text, the title, the summary, and similar fields. |
| `min_age`, `max_age` | `--arg` | Text such as `45 Years` or `6 Months`. Other text fails (exit 1). See below. |
| `sex` | `--arg` | `ALL`, `MALE`, or `FEMALE`. |
| `status` | as in `search_trials` | The tool description says the default is `RECRUITING` only. |
| `page_size`, `page_token` | as in `search_trials` | Paging. There is no `count_total`, and `total` is `null`. |

`min_age` drops trials whose minimum age is above it. `max_age` drops trials
whose maximum age is below it. For one person, give the same age in both. With a
range, a trial must accept every age in the range. A trial that lists no minimum
age passes `min_age`, and a trial that lists no maximum age passes `max_age`.
With only one of the two arguments, the results also have trials for other age
groups: `min_age` `17 Years` alone also returns trials that accept adults.

```sh
python scripts/hsl.py call clinical-trials search_by_eligibility --arg condition="type 2 diabetes" --arg min_age="45 Years" --arg max_age="45 Years" --arg sex=FEMALE --json-arg page_size=10
```

Result: the same shape as `search_trials`. An item has no eligibility text, no
minimum age, and no sex. Call `get_trial_details` to read them. Send only the
age, the sex, and the condition. Never send a name, a date of birth, or another
identifier of a person.

## Read the results

- A registration is not a result. The status of a trial, also `COMPLETED`, does
  not tell whether results exist. Check `has_results` in `get_trial_details`
  (search items do not have it). `true` means only that results data exist in
  the registry. The tool returns only the counts of deaths and of participants
  with serious adverse events, in `adverse_events`. A journal article with the
  results is a separate record: look for it in `references` of
  `get_trial_details`, and search `pubmed` for the NCT ID.
- A registry entry is not evidence that a treatment works. Do not write that a
  drug "was shown to" help because a trial exists.
- A record is what the sponsor reported. No tool returns the last update date. A
  trial can be out of date. `status_verified_date` tells when the record was
  last confirmed, usually as a year and a month. It can be `null`. When status
  matters, give this date, and say that the status can be out of date when the
  date is old. To find recently updated records, filter with
  `AREA[LastUpdatePostDate]RANGE[...]`.
- Only some statuses can enroll a person. `RECRUITING` is open.
  `NOT_YET_RECRUITING` has not started to recruit, and it is possible that it
  never starts. `ENROLLING_BY_INVITATION` is closed to the public.
  `ACTIVE_NOT_RECRUITING`, `COMPLETED`, `SUSPENDED`, `TERMINATED`, and
  `WITHDRAWN` do not enroll. `UNKNOWN` is a registry status for a record that
  has not been confirmed for a long time (the server does not define it). 119
  of 1000 asthma trials had it. Do not offer such a trial as open.
  `search_trials` has no default status filter, so set `status` when the user
  wants a trial to join. A trial that is `RECRUITING` can have sites that are
  not open. When the user asks for a site, read the `status` of each site in
  `locations` of `get_trial_details`. It can be `null`. `locations_count` counts
  all sites, open or not.
- A search by eligibility returns candidates. The criteria are free text that a
  person and the study team must check. The keyword match is loose: the keywords
  `HER2 positive` returned a HER2-negative trial. The match can also be in an
  exclusion criterion. Read `eligibility_criteria` in `get_trial_details`. Never
  tell a user that a patient is eligible. Say that the trial may fit and that
  the study team decides. Show `nct_id` and `url`, and the contacts from
  `get_trial_details`, so that the user can contact the team.
- `total` is a count only with `count_total=true`. It is `null` otherwise. A
  `null` is not zero. `count` is the size of the page only.
- Page forward with `next_page_token` as `page_token`, and repeat the other
  arguments. The last page has `next_page_token` `null`.
- A failed call has an exit code other than 0 and no result. A search with no
  match has exit code 0. Do not mix them.

## Known limits

- `page_size` 1000 returned about 709,000 characters. Use `--out` and read the
  file in parts.
- Sponsor and investigator matching is text matching, as shown above.
