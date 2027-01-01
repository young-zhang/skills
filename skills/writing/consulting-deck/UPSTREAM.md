# Upstream

This skill is copied from `hire-your-mck` by Brian Lee.

- Repository: <https://github.com/brianlee0113/hire-your-mck>
- Source path: `plugin/skills/hire-your-mck/SKILL.md`
- Commit: `a246c09152489aaa2f24324f9332f97f16692600` (2026-12-20)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `LICENSE` at the repository root. The map outlines in
  `scripts/renderer/geo/` are from Natural Earth, which is in the public domain.
- Checkout key: `UPSTREAM_BRIANLEE0113_HIRE_YOUR_MCK`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- Renamed the skill from `hire-your-mck` to `consulting-deck`, because the
  upstream name does not say what the skill does. This changes the directory
  name, and the `name` field and the title in `SKILL.md`.
- `SKILL.md`: added the frontmatter lines `license: MIT (see LICENSE)` and
  `disable-model-invocation: true`. Upstream lets the agent start the skill on
  its own. Here the skill runs only when you invoke it, because the agent reads
  about 100,000 characters before it writes the first slide.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own.
- `SKILL.md`, the three commands near the top and the paragraph below them: the
  commands use `uv run` with `scripts/requirements.txt`, `--python ">=3.9"`, and
  `python -X utf8`. The upstream commands start `python`, which does not work on
  every system: on Windows it can be a Microsoft Store stub. Without the version
  option, a `.python-version` file in the current folder can select an older
  Python, on which `scripts/verify.py` fails. `scripts/check.py` and
  `scripts/verify.py` open the spec with no encoding, so Python 3.14 or older on
  Windows can read it in the wrong encoding.
- `references/deep-deck.md`, "Independent verifier": the text applies to every
  harness, not only to Claude Code and claude.ai. The subagent gets the absolute
  path of the spec.
- `references/archetypes.md`, "Panels": removed the reference to
  `docs/research/composition.md`, a research note that is not in the upstream
  skill directory.
- `SKILL.md`, step 4: added a comparison of the numbers by hand, and a second
  run of `check.py` after `verify.py`. The text says what to do when a page does
  not open. `scripts/check.py` does not compare each number in the executive
  summary and on a backup slide with its data point, and not the number words
  and undeclared numbers in titles. It can accept an excerpt with the wrong
  sign. It can also accept a wrong scale when the excerpt does not state the
  scale, or when the unit is a text such as `customers`.
- `SKILL.md`, step 5: added that a new render replaces files with the same
  names.
- `SKILL.md`, step 2, and `references/spec-guide.md`: the text gives the right
  place of four fields. The schema has `url` and `accessed` on a source, and
  `derived_from` and `formula` on a data point. The upstream text has them the
  other way round, and a spec that follows it does not fit the schema.
- `references/spec-guide.md`: added a rule to copy the spec first, because
  `scripts/verify.py --write` rewrites it in place. `verified` is a field of a
  data point, and `inputs[]` says which `kind` a pasted text, a file, and an
  answer have. The example of a calculated data point has a `calc`. "Top level"
  says which fields a spec with one slide needs, because the schema requires
  `section_id` and `storyline` in every mode. "Benchmarks" says which charts
  draw a benchmark. The excerpt of a table cell has the column header. The sizes
  of bubbles must be above zero, and a mosaic chart has no value that is unknown
  or below zero. A scatter chart has a trend line only when every position is
  known. An unknown value on a `ghost` slide needs only the sticker. Rule CC-01
  includes the `tail` of a cost curve, rule MP-04 an unknown value, and rule
  B-13 an unknown `threshold`.
- `scripts/renderer/pptx_render.py`, labels: a chart with no `value_format` has
  the decimals that its values need or its data points ask for: none for whole
  numbers, cents for $7.55, one for $2.3M. Upstream gives `$M` no decimals and
  all other units one, so $2.3M becomes $2M, and 51,500 becomes 51,500.0. The
  numbers on the axes of a scatter chart have the decimals of the step, so steps
  of 0.25 do not show as 0.3, 0.5, and 0.8. A label keeps its unit (`pp`, `x`,
  `k`, `M`, `B`) and its decimals when the data point has `decimals`, also at a
  benchmark line, and in a bar table and a dot chart (`dumbbell`). There, the
  values of one column have the same number of decimals: the largest number that
  a data point has in `decimals` or, without this field, needs. `$0` is always
  shown with no decimals. The low end of a range is not rounded to fewer
  decimals than it needs (0.05-0.1%, not 0.1-0.1%). An unknown step of a
  waterfall has no plus sign. It shows the scale of the chart (`$?B`), not
  always `$?M`, and `?` when the unit is not in dollars. `value_format` sets
  only the digits of a chart: the percent sign, the `$`, and the scale letter
  come from the unit of the data, so the format `0.0` shows 42% as 42.0% and not
  as 0.4. It also sets the digits of a multiple, so 3.0x stands beside 1.9x.
  Upstream shows 3x there. In a chart with no format, the multiples have as many
  decimals as they need: at most two (1.04x), or three when all of them are
  below 1. With the format `0.0`, a multiple below 1 keeps its digits (0.864x),
  as upstream shows it. When two decimals show a multiple below 1 as 0 or 1, it
  gets more decimals (0.004x, 0.995x). When the decimals of the format are
  optional (`0.##`), all labels have as many of them as the values need, so
  $0.42M is not shown as $0M. The axes of a cost curve show 20%, not 0.2, and
  1,000,000, not 1e+06. The legend of a map keeps its unit when the first region
  has no value. It has more decimals, up to six, when two of its limits read the
  same ($1.21M and $1.24M). Upstream writes $1.2M for both. In a dumbbell chart
  that has the order of the gaps, the rows whose gap is not known come last.
  Upstream counts the unknown end as 0, so such a row can come first.
- `scripts/renderer/pptx_render.py`, axis: the value axis of a column chart, and
  of a line chart with a benchmark, holds all that the chart draws: negative
  values, both ends of a stack, the heights that stand in for unknown values,
  and the benchmark. The benchmark line has the height of its value, also below
  zero and on a `stacked_column` chart, where its name stands clear of the
  columns if there is room. A `stacked_column` chart with `forecast_from` has a
  legend when it has a benchmark or a negative value, because the renderer then
  does not write the names at the right. A line chart with `forecast_from` can
  be drawn before any value is known. Upstream stops with an error there. The
  `?` of an unknown part is gray in each layer. The lowest class of a shaded map
  is darker than a region with no data. With three or more classes, upstream
  gives both almost the same gray. The message for a benchmark label that meets
  a bar at both ends of its line also says what helps when every column passes
  the line: a bar chart, or the text of the slide.
- `scripts/renderer/pptx_render.py`, bars in a bar table, in a list of levers,
  and in the value rows of a sidebar: the bar of a negative value goes to the
  left of a zero line. Upstream draws the same bar for -$5M and $5M. The bars of
  one column of a bar table have one scale, and a column with too little room
  for its bars gives a warning. Upstream makes a bar shorter when its own label
  is wider. The scale also holds the benchmark row. Upstream leaves this row out
  and cuts its bar at the longest other bar, so a total of $180M looks equal to
  $100M. The bar of a lever with a `metric` is above that text. Upstream draws a
  long bar behind it. In a list of levers and in a sidebar, only the known
  values decide if the rows have bars. They need one unit and, in a list of
  levers, one `metric`. An unknown value has a dashed bar when the other rows
  have bars. Upstream counts it as another unit, so it draws no bar in any row,
  and rule B-10 in `scripts/check.py` asks for a `metric` in each lever.
- `scripts/renderer/pptx_render.py`, scatter charts: a point with an unknown
  bubble size has a dashed outline and a `?` after its name, like a point with
  an unknown position. Upstream draws it as a known bubble that has the average
  size. A chart with an unknown position has no trend line. Upstream draws the
  line, and the place that the renderer makes up for this point changes it. In
  the workbook that PowerPoint opens to edit the data of the chart, the values
  of x have the format of their unit. In a bubble chart they have no format,
  because the sizes always have the same one. Upstream gives x and the sizes the
  format of y, so $10M shows as 1000.0% there.
- `scripts/renderer/pptx_render.py` and `references/spec-guide.md`, source line:
  it has the source of each data point that the slide refers to, also in the
  `basis` strip, and of each data point with the `slide_id` of the slide. A
  bullet or another text shows a number without a reference. Upstream has only
  the sources of the data points in the body, the layout, and the title. For a
  calculated number, the line has the sources of all inputs in any number of
  steps. Upstream reads only the direct inputs, so a number that is built on
  another calculated number has fewer sources than it needs. A line with more
  than two rows starts higher, and the other parts of the slide end higher. In
  upstream, the third row is below the edge of the slide. Rule A-07 in
  `scripts/check.py` fails each data point whose source does not exist and each
  derived one with no inputs, unless it is a value that the team assumes.
  Upstream checks only the data points that a value on a slide refers to.
- `scripts/renderer/pptx_render.py`, note on low confidence: it also has each
  number of low confidence that is only in a text of the slide, such as a bullet
  or a footnote. This is a data point that has the `slide_id` of the slide, and
  whose value is in the text, rounded and in any scale. Upstream has only the
  numbers that a field of the slide refers to, so a number from a weak source in
  a bullet has no note. A sidebar ends above the notes. Upstream lets them
  overlap the lower edge of the sidebar by 6 pixels on a slide with this note, a
  footnote, and no `so_what`.
- `scripts/renderer/pptx_render.py`, footnotes: they have the numbers 1, 2, 3
  only when a text of the slide has the mark of the first one (¹). Without a
  mark, each one starts with "Note:", or with its own lead word ("Source: ...").
  Upstream gives each note a number, and most slides have no text that the
  number belongs to. The note on low confidence has no number. Rule A-01 in
  `scripts/check.py` accepts a title number with a mark after it ("$6M¹").
  `references/spec-guide.md` and `scripts/storyline.schema.json` explain the
  marks.
- `scripts/renderer/pptx_render.py`, milestones of a timeline: the line of the
  milestones leaves out the labels that stand in its row. A label that would
  cover the mark of another milestone goes to a lower row, if possible below the
  label of that milestone. When this needs more than a third of the height, such
  as for twelve milestones in twelve months, a label only stays away from the
  marks and from the other labels. The line from a mark down to its label leaves
  out the labels that it meets. The width of a label comes from the font. In
  upstream, the line runs through the labels, the next mark can stand on a
  label, and the width is an estimate from the number of letters.
- `scripts/renderer/pptx_render.py`, `badge` of a table row: a row id such as
  "1" or "R2" stands before the label. A word, such as "Recommended", has its
  own small line above the label. Upstream writes both before the label, so
  "Recommended" reads as a part of the name of the option. The description in
  `scripts/storyline.schema.json` and the list in `references/archetypes.md`
  explain the field.
- `scripts/renderer/pptx_render.py`, break in a title: PowerPoint also breaks a
  line after a hyphen, so a title could have "6-" in one line and "year limit"
  in the next one. The box of such a title is now a little narrower, so that
  "6-year" stays together, unless the title then needs one more line. A hyphen
  between two words can still be the end of a line. Upstream leaves both breaks
  to PowerPoint.
- `scripts/renderer/pptx_render.py`, height of a text with two lines: the header
  row of a bar table has room for all lines of `label_header`, and the rows of
  the contents page of the appendix are as high as the longest title needs,
  while the page has room. Upstream measures only the headers of the columns,
  and gives each title of the contents at most 0.55 inches.
- `scripts/check.py`, schema: when the spec does not fit the schema, the script
  prints these failures and stops with exit code 1. The other checks run when
  the spec is valid. Upstream always runs them all, and some of them stop with a
  Python error on a spec with a missing field. The author of the spec then sees
  this error and none of the failures. For a mistake in the body of a slide or a
  panel, the script prints each failure of the form that has the `kind` of the
  body, with its path, for example `slides/0/body/sort: 'up' is not one of
  ['desc', 'asc', 'none']`. For a backup slide with neither `backup_of` nor
  `tree_node`, it prints that one of the two is required. Upstream prints only
  the first 160 characters of the body or of the slide, because `jsonschema`
  reports only that no form in the schema fits. The schema check needs the
  package `jsonschema`, which `scripts/requirements.txt` lists. Without it, the
  script gives a warning and runs the other checks, as upstream does.
- `scripts/check.py`, `drawable`: a chart fails when its type cannot show its
  data. This covers a line, a stacked area, or a cost curve with a value that is
  not known, a range (also in a cost curve and on a shaded map), a value below
  zero in a stacked area or in columns with `growth`, and a benchmark beside a
  `gap` or on a chart that cannot show it. It also covers a value in a mosaic
  chart that is unknown or below zero. Upstream gives the place of an unknown
  value to the other values, and draws a value below zero as a positive one. It
  covers a bubble in a scatter chart whose size is not above zero, because
  PowerPoint leaves out such a bubble and the name of its point. A chart with
  the field `total` fails too. Upstream accepts the field and does not draw it,
  so rule A-01 accepts a number in the title that the chart does not show. Rule
  CC-01 (a width above zero in a cost curve) covers the bars and the last block
  (`tail`), on content and backup slides. Upstream checks only the bars on
  content slides, and draws a negative width as a positive one. An unknown value
  on a bubble map fails with this reason (rule MP-04). Upstream reports it as a
  second unit, or reports nothing when no value is known. A benchmark line whose
  value is not known gives a warning, because the slide does not show the line.
  So does an unknown `threshold` in the body `model` (rule B-13), and
  `trendline` in a scatter chart with an unknown position.
- `scripts/renderer/xlsx_render.py`, rows: the sheet of a slide has a row for
  each data point with the `slide_id` of that slide, also when only a text shows
  the number, such as a sample size in a caption. It also has a row for each
  data point of the `basis` strip. A slide with no sheet upstream, such as the
  executive summary, has a sheet when data points have its `slide_id`. The index
  shows the number of `?` values of a slide or the number of its open data
  requirements, the larger of the two. Upstream adds them, but a requirement
  describes the data that a `?` needs. A value that is a range has both ends on
  the sheet of a slide, and in the columns "Low" and "High" of the sheet
  "Calculations" when the data point has no `range`. Upstream writes only the
  low end. The value of a second source has up to 15 digits. Upstream writes
  1234568 as 1.23457e+06.
- `scripts/renderer/xlsx_render.py`, formulas: only the values on the sheet
  "Calculations" are formulas. A text that starts with `=`, for example an
  excerpt from a web page, stays text. A category or a series name such as
  `=Profit` is also a text in the workbook with the data of a chart
  (`scripts/renderer/pptx_render.py`). `**` in a `calc` becomes `^`, and an id
  that looks like a cell, such as `C5`, does not change the cell of another id.
- `scripts/renderer/grade.py`: to grade a number, the script finds the grade of
  each calculation behind it once. Upstream finds it again for each way from the
  number to its inputs, so a slide with a long chain of calculations can take
  hours. A number from the web in a title or in the executive summary has the
  grade A only when a second source has the same value, within 2%. When the only
  second source has another value and a `note`, the grade is B. Upstream gives
  it the grade A and calls it corroborated.
- `scripts/check.py`, `calc`: an id in `calc` that `derived_from` does not list
  is a failure. The Excel formula then had the id in place of a cell. Two data
  points that are calculated from each other fail too (rule A-07), because they
  have no source and Excel cannot calculate them. The check finds the ids in the
  text of `calc` in the same way as the workbook. The value can differ from the
  result by half a unit of its last stored digit, up to 0.011, or by 1%, and a
  percentage by at most half a percentage point. Upstream accepts a difference
  of 0.011 in every unit, so a result of 1% can be stored as 2%. For a value
  that is only the rounded result (3.4 for 3.355), the message and
  `references/spec-guide.md` say to store the result and to set `decimals` for
  the label. A formula gives only the low end of a range, so a calculated range
  gives a warning. A formula that only gives the wanted number gives a warning
  too: its result does not change with one of its inputs (`gap - gap + 30`), or
  it has a decimal number with four or more digits, such as 0.8008, that no text
  of the data point has. Without parentheses, the forms `-a ^ 2` and `a ^ b ^ c`
  fail, because Excel reads them in another order than Python. A driver of the
  body `model` must be in the formula of the result, directly or through another
  formula (rule B-13). The rule reads `derived_from` only for a data point with
  no formula. Upstream also accepts one that only `derived_from` lists, although
  it cannot move the result.
- `scripts/check.py`, estimates (rule B-08): the warning that a label "reads
  like an estimate" ignores the "would" in an answer of a survey, such as
  "members who say they would buy more". Upstream asks for `estimate: true`
  there.
- `scripts/check.py`, `scripts/renderer/grade.py`, and
  `scripts/renderer/xlsx_render.py`, assumed values: a value that the team
  assumes is an estimate with `assumptions` and with no `calc`, `formula`, or
  `derived_from`. Rules A-07 and B-08 accept it, unless its source is a web
  page. If the user is its source, the excerpt must show the value (V-01). The
  `basis_line` of its slide gives the reason. The line needs no formula if the
  slide has the basis of each calculated estimate in another place, such as the
  `basis` of a row. The sheet "Calculations" lists the value as an assumption
  that the reader can change, also when no formula reads it. Upstream fails such
  a value, although `references/compile.md` asks for this form, so an agent has
  to write a formula that only gives the wanted number. A new section of
  `references/spec-guide.md` explains the form, and step 2 of `SKILL.md` refers
  to it. The table in `references/compile.md` asks for a `basis_line`. Upstream
  asks for a `basis` there, but this field is a strip of at least three number
  cards. In the sheets of the slides, "live formula" now stands only beside a
  number that has a formula.
- `scripts/renderer/pptx_render.py`, label of a calculation: the label before a
  `basis_line` is "How we estimated it" only when the slide shows an estimate or
  a number that is built on one. The same rule sets the `header` of a `basis`
  strip that has none, from the numbers of the strip. In all other cases the
  label is "How we calculated it". Upstream calls each calculation an estimate.
- `scripts/check.py`, title numbers: a number in `lead_message.numbers` must
  occur in the title as a complete number, so `24%` fails for a title with 124%.
  It must be the value of its data point, rounded to the last digit in the
  title. An amount in full can be rounded like a label of its data point, by at
  most 5%, so "$29,000" passes for 29.457 `$K`, as "$29K" does. A number
  directly after `$` is the complete amount, so "$42" fails for $42M, but it
  passes in "from $42 to $50 million" and "$42-50 million", where the scale
  stands after the second number. The unit must fit, so "8%" fails for 8 `pp`,
  "$3" fails for 3 `x`, and "3 times" fails for 3 `$M`. When the title has the
  text of a declaration two times, the declaration is compared with the first
  place that no earlier declaration has. A plus or minus sign directly before a
  number must be the sign of the value. After a word such as "about" or "more
  than", a difference of more than 5% and a value on the wrong side ("more than
  40%" for 39.6%) are reported as warnings. In "only above 271 kWh", the number
  is the limit itself, so it can also be rounded up from 270.762. Number words,
  ratios such as "1 in 5", and ranges such as "4-5 years" are not compared. A
  scale word can start with a capital letter ("Million"). A title number that no
  value on the slide has can stand in a bullet of the sidebar, as `SKILL.md`
  says. Upstream accepts it only in `basis_line`. In both places, the number can
  have another scale: "$96,000" shows the "$96K" of a title. It can also have
  more digits: "$29,457" shows "$29K" and "$29,000", but not "$30K" and
  "$30,000". Upstream knows only the letters K, M, and B there, so it accepts
  "$1.7bn" for "$1.2bn". With its unit, the number can also stand in a label of
  the body, such as the category "Store with 600 kW or more". A whole number
  below 10 with no unit is a count, so "3 strong brands" and "3 billion-dollar
  brands" need no declaration. Upstream gives a warning for each of them. A
  `data_ref` that does not exist fails (rule A-07), also when the number is in
  the sidebar or in `basis_line`. Upstream accepts the second case. A share ("1
  in 5") and a ratio ("3:1") still need one, also when the title has the same
  digit in a period name such as "Q1".
- `scripts/check.py`, numbers in texts: the warning for a number that no data
  point has also covers the undeclared numbers in titles, backup slides, the
  governing thought, the executive summary, the key takeaways, and the next
  steps. It leaves out the titles of ghost slides, ghost backup slides, and the
  storyline of a `deck_flow` deck, because these have no data yet. A number in
  another scale than its data point gives no warning, so "$96,000" and "$0.1M"
  are the value 96 `$K`. Equal digits with another scale or another unit are not
  enough: for 96 `$M`, "$96B" and "$96" need their own data points, and so does
  "8%" for 8 `pp`, and "3x" for 3 `$M`. A number with a unit must be the value
  with the same number of decimals. Upstream compares only the digits, and it
  accepts "$12.4M" for 11.6 `$M`, because both round to 12. After a word such as
  "about" or "over", the number can be up to 5% from the value, on the side that
  the word says, as in a title. The unit must be the same, and a unit that is a
  word must follow the number. So "about $30,000" is right for 29.457 `$K`, but
  "about 160 stores" needs a data point beside 157 `kWh`. Upstream gives a
  warning for both. A number from 1900 to 2099 is a year only when it has no
  comma, no currency sign, and no unit directly after it, so "$1,950" and "2,050
  stores" need a data point. Upstream reads them as years, and it gives a
  warning for a year or a count at the end of a sentence ("in 2025.", "phase
  2."), and for the 51 in "51.5-62 thousand". The day of a date ("March 31",
  "1/20/2027", "2027-01-20") needs no data point, and no declaration in a title.
  Upstream reads it as a number. In "in March 31 stores opened", the 31 is still
  a number. A number of the calendar in a calculation ("x 365 days", "24 hours a
  day") and "24/7" need neither of them, but "a test of 365 days" and "24 hours
  a week" need a data point. Upstream reads each of these as a number. The
  warning quotes the start of the text as it is. Upstream leaves out the parts
  that it does not check. A range needs no data point. A letter after a number
  is a unit only when it is not a part of a word. Upstream reads "3 Midwest
  stores" as 3 million and gives a warning. The unit can also be a word, so "$3
  million", "$3bn", and "3 percent" need a data point. Upstream reads a number
  below 10 with such a word as a count and gives no warning. "$3" needs a data
  point too, but not the "$1" in "each $1 of sales". Upstream reads both as
  counts. The x in "3 x 3 grid" is not a unit, and neither is the x in "3 x 2000
  units" when a data point has the value 2000. The 3 in "3 billion-dollar
  brands" is a count. Several spaces in a row count as one.
- `scripts/check.py`, `value_in_excerpt`: a scale word in an excerpt counts when
  the unit has a known scale, so "$1.2 billion" does not confirm $1.2M. A
  percent sign counts in the same way, so "1.5%" confirms the value 0.015 and
  not 1.5, which a slide shows as 150%. Upstream also accepts equal digits with
  another scale, and it accepts any figure up to 0.5 for a value below
  0.0000005. In the excerpt of a table cell, only the cell counts, so the name
  of the column 2025 does not confirm the value 2025. In a row of a CSV file
  ("Denver,CO,31,286,0.8"), each comma separates two cells, so the row confirms
  31 and 286, and not 31286, also as an end of a range that is called evidence
  (rule B-13). Upstream reads only 31,286 there. "$31,286" is one amount, also
  in a row. A unit such as `customers` can hold the scale itself, so equal
  digits are still enough there. A number word from one to ninety-nine confirms
  the value too, so 3 is in "three runs of 2,000 cases". When the unit has a
  known scale, the scale must follow, so "twelve percent" confirms 12%, "two
  points" confirms 2 pp, and "the last two weeks" does not confirm 2%. "Two
  hundred", "two-thirds", "two point five", and "two and a half" do not confirm
  2, and a number word alone never refutes a value. "Three quarters" confirms 3
  only when the unit is `quarters`. Upstream reads only digits, so it fails the
  value 3 there. The `content` of an input of the kind `file` is its path, so
  the script does not look for a value in it. Upstream does, so with the path
  `sales-2025.xlsx` it fails the value 383 when it has only a `locator`.
- `scripts/check.py`, year of an excerpt (rule V-02): the warning that an
  excerpt is from another period needs a complete year or a date such as
  20240131 in the excerpt or in the `locator`, or a year at the start of the
  number of a column, a week, or a month (`column 202524`). Upstream also finds
  a year in a longer number, so it reads the year 1930 in a cell with 11930 or
  0.1930.
- `scripts/check.py`, second sources: a source of the tier T4 in `corroboration`
  fails (rule V-03), because such a source must not give numbers. Upstream
  checks only the first source of a data point.
- `scripts/check.py`, units: the values on one scale must have one unit. One
  scale is an axis of a chart with its benchmark, a column of a bar table or of
  a heat map without its benchmark rows, a dumbbell chart, a map, the widths or
  the heights of a cost curve, or the widths or one column of a mosaic chart.
  `$M` beside `$B` or beside `%` fails. Two other words can mean the same unit,
  so they give a warning. Upstream draws $900M beside $2.3B as 900 beside 2.3,
  with the label "$900.0B".
- `scripts/verify.py`, texts: a figure on a page counts only as a complete
  figure, so an excerpt with "12" is not in "120", "12.5", or "1,120". The minus
  sign, the currency sign before the digits, the percent sign, and a scale such
  as "million" are a part of the figure. A figure in digits, alone in
  parentheses, is a loss: "($97 million)" is -$97 million. A year in parentheses
  is not a loss. A number word such as "three" is a figure too. When the wording
  on the page differs, the figures must be the same ones in the same places,
  with no other figure between them. The number of a footnote does not count.
  This is a number of one or two digits in brackets ("firms [3] fell"), in a
  `<sup>` tag, after three small letters and before a space and a small letter
  ("firms3 fell"), or directly after `)`, `%`, or a period that follows a
  letter, `)`, `%`, or a year ("in 2025.3 The", but not "2025.3 million"). A
  `<sup>` tag directly after a digit counts, except after a year, because it can
  be a part of the figure, as in "$9<sup>99</sup>". Each part of an excerpt with
  an ellipsis must be on the page, in the same order, and a part of 12
  characters or less must be within 300 characters of the parts beside it.
  Upstream also accepts a part of a figure and a figure from another sentence
  nearby, and it ignores the parts of 12 characters or less.
- `scripts/verify.py`, tables: the column in an excerpt must exist, and its name
  can have several words. The row that fits the quoted labels best must have the
  value. A label that is an entire cell fits better than a row that only has its
  words. A label with another number does not fit: "at least 100 workers" is not
  the row "at least 500 workers", also when another cell of this row has the
  number 100. When the label has a number, the cell of the row can have no other
  one, except the mark of a footnote at its end, so "Scope 1" is not the row
  "Scope 1 and 2". The sign and the decimals are a part of the number, so "0% to
  5%" is not the row "-5% to 0%". A word with a digit counts as a number, so "Q3
  2025" is not the row "Q2 2025". "1,000" and "1000" are the same number, also
  as the value. Upstream accepts the value of any column when it does not find
  the column, and the value of each row that has 70% of the words of all labels.
  A CSV file can have the content type of Excel. Upstream then reports that it
  cannot open the page.
- `references/archetypes.md` and `scripts/storyline.schema.json`: the text about
  a benchmark row in a bar table says that its bars are on the scale of the
  column. The schema says that a chart does not draw `total`.
- `references/principles.md`: the text describes the changed scripts. B-08 says
  that a value that the team assumes has no formula and that the slide gives its
  reason. It also has the new conditions for a failure and for a warning about a
  `calc`. A-01 says that a limit in a title can stand in a label of the body.
  V-01 and V-05 include number words such as "three". Under "Grades", the grade
  E includes a value that the team assumes.
- `references/spec-guide.md`: these parts also describe the changed scripts: the
  title numbers that need no declaration, one unit on each scale, the high end
  of a calculated range, the decimals that `value_format` and `decimals` set, a
  number word in an `excerpt`, the label of a `basis_line`, and the B-08 rows in
  the table of checks.
- `scripts/storyline.schema.json`: the description of `estimate` says that it is
  also true for a value that the team assumes.
- The other text, the other scripts, the rest of the schema, the themes, the map
  data, and the examples are unchanged. The tests of the changed scripts are in
  `tests/consulting-deck/` of this repository.
- Not copied: `README.md`, `docs/`, `renderer/`, `requirements.txt`, `skill/`,
  `src/`, `templates/`, `tools/`, and the plugin manifests. Upstream builds the
  skill directory from `docs/spec/`, `renderer/`, `skill/`, `templates/`, and
  `tools/spec/`.

An update must keep `SKILL.md` below 24,000 bytes, because Antigravity does not
load the rest of a longer file.

## Missing references

These paths of the upstream repository occur only in comments, in help text, in
a description in the schema, and in a fallback in `scripts/check.py`. The skill
does not need them.

- `docs/archetypes/README.md` in `scripts/storyline.schema.json` (1): the
  upstream list of slide types.
- `docs/principles.md` in `scripts/check.py` (1): the upstream copy of the
  rules. The skill has them in `references/principles.md`.
- `docs/spec/storyline.schema.json` in `scripts/check.py` (2): the upstream path
  of the schema. The script looks there only when
  `scripts/storyline.schema.json` is missing.
- `renderer/measure.py` in `scripts/renderer/pptx_render.py` (2): the file is
  `scripts/renderer/measure.py`.
- `templates/themes.json` in `scripts/renderer/tokens.py` (1): the file is
  `scripts/templates/themes.json`.
