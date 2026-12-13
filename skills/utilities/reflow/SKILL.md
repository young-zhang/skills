---
name: reflow
description: Reflows Markdown prose to 80 columns and aligns Markdown tables with a bundled Python script. Use when the user asks to reflow, rewrap, or wrap a Markdown file, or only its changed paragraphs, at 80 columns or at another width, or asks to align or format Markdown tables.
---

# Reflow Markdown

Run the bundled script. Do not wrap prose or pad tables by hand.

The script wraps paragraphs, list items, and block quotes to 80 columns, and it
pads every table so that the columns line up. It changes only line breaks and
table padding. The rendered document stays the same.

## Choose the scope

Change only what the user asked for. A whole-file reflow can change most lines
of a file.

| Request                                        | Arguments               |
|------------------------------------------------|-------------------------|
| Reflow these files                             | `FILE...`               |
| Reflow only what changed since the last commit | `--changed FILE...`     |
| Reflow only some lines of one file             | `--lines 10-20,35 FILE` |
| Report what would change, and write nothing    | `--check FILE...`       |

- `--changed` rewrites only the paragraphs, list items, block quotes, and tables
  that differ from Git `HEAD`. All other bytes of the file stay the same. A file
  that Git does not track is reflowed completely.
- A file that was moved with `git mv` is compared with the file at its old path
  in `HEAD`. Git finds the move only when the new path is staged and most of the
  staged text is the same. If Git does not find the move, the file is reflowed
  completely.
- Use `--changed` when you edited a document and a project rule asks for wrapped
  prose, but the user did not ask for a whole-file reflow.
- Do not reflow a file that is a copy from another project unless the user asks
  for that file. The change makes a later comparison with the source harder.
- The script takes files, not directories. Pass each file that the user means.

## Run the script

The script is `scripts/reflow.py`, relative to the directory of this `SKILL.md`.
Run it by its full path, and keep the file arguments relative to the working
directory of the user. Quote each path that has a space.

Try the commands for the system in this order, and use the first one that starts
the script:

1. Any system, when uv is installed: `uv run --script scripts/reflow.py ARGS`
2. Windows: `py -3 scripts/reflow.py ARGS`, then `python scripts/reflow.py ARGS`
3. macOS and Linux: `python3 scripts/reflow.py ARGS`, then
   `python scripts/reflow.py ARGS`

A command can be on the `PATH` and still not work. On Windows, `python` and
`python3` can be Microsoft Store stubs that print "Python was not found". When a
command fails before the script starts, try the next one.

When no command in the list works, invoke the `find-python` skill. It lists the
default locations of uv and Python on each system, for the case that a program
is installed and not on the `PATH`.

The script needs Python 3.9 or later and no packages. With uv it leaves no
`.venv` and no `uv.lock` in the project. If no command works after that, tell
the user to install uv or Python. Do not reflow by hand instead.

## Options

| Option                | Effect                                                    |
|-----------------------|-----------------------------------------------------------|
| `--width N`           | Wrap to N columns. The default is 80.                     |
| `--table-max-width N` | Do not pad a table whose aligned width is over N columns. |
| `--check`             | Write nothing. Exit with 1 if a file would change.        |
| `--lines A-B[,C-D]`   | Rewrite only the blocks on these lines. One file only.    |
| `--changed`           | Rewrite only the blocks that differ from Git `HEAD`.      |
| `--align-tables`      | Accepted and ignored. Tables are aligned without it.      |

## What stays unchanged

- Frontmatter, fenced and indented code, headings, horizontal rules, HTML
  blocks, `$$` math blocks, and reference link definitions.
- A paragraph that starts with an HTML tag, such as `<kbd>`.
- A `Key: value` line that fits in the width. It stays on its own line.
- The first line of a GitHub alert or an Obsidian callout, such as `> [!NOTE]`.
- A list item whose text starts with another block, such as `- > quote`.
- A table directly below a list item or a block quote. A blank line above the
  table makes it a table that the script aligns.
- A list item, a quote, or a heading with a `|` directly above a table delimiter
  row, such as `- a | b` above `--- | ---`, and the lines below it that
  markdown-it reads as rows of that table. markdown-it reads such lines as a
  table, and GitHub does not.
- A paragraph with a backtick that has no pair, or with a code span that has a
  space at a line end inside it.
- A paragraph where a link title or the alt text of an image crosses a line end.
  The title or the alt text keeps its line end.
- Some lines of text left of the text of the list item above them (lazy
  continuation lines), and some lines below them. Markdown parsers can read such
  lines as part of the list item or as text below the list.
- A paragraph above a line that is indented 4 or more columns past it and starts
  another block, such as `    - item` or `    <pre>`, and the lines below that
  line up to the next blank line. Markdown parsers read such a line as text of
  the paragraph.
- The style of the delimiter row of a table. A row with a space or a tab on each
  side of every `|`, such as `| --- | --- |`, gets one space there. Any other
  row gets no spaces, as in `|-----|-----|`.
- Line endings, a byte order mark, and a missing final newline.

Some lines stay longer than the width. That is correct, so do not fix them by
hand:

- A table is never wrapped. It is as wide as its widest row.
- A word is never split. A URL, a code span, a `[[wikilink]]`, an HTML tag, a
  link destination with its title, and an image with its alt text each count as
  one word.

## After the run

The script prints one line for each file on standard error: `reflowed: FILE`,
`unchanged: FILE`, or with `--check`, `would reflow: FILE`. The exit code is 0
for success, 1 when `--check` finds a file that would change, and 2 for an
error.

1. Tell the user which files changed.
2. Read the diff of each changed file. Only line breaks and table padding can
   differ. If other text changed, restore the file and tell the user.
3. If a table is still not aligned, look for a row with more cells than the
   header row. The script leaves such a table unchanged. The usual cause is a
   `|` in a cell that must be written as `\|`. Tell the user; do not change the
   cell text without a request.
