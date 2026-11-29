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

The shell of an agent can have a shorter `PATH` than the terminal of the user.
When a command is not found, look for the program and run it by its full path.
To list what the `PATH` has, run `which -a uv python3` on macOS and Linux. On
Windows, run `where.exe uv py python`, and `py -0p` lists the installed Python
versions. These are the default locations:

- **macOS**
  - uv: `~/.local/bin/uv` (the uv installer, or pipx), `/opt/homebrew/bin/uv`
    (Homebrew on Apple silicon), `/usr/local/bin/uv` (Homebrew on Intel),
    `/opt/local/bin/uv` (MacPorts).
  - Python: `/opt/homebrew/bin/python3` or `/usr/local/bin/python3` (Homebrew or
    the python.org installer), `/opt/local/bin/python3.X` (MacPorts; `X` is the
    minor version, and `python3` is there only after `port select`),
    `~/.pyenv/shims/python3` (pyenv), and `/usr/bin/python3`. The last one works
    only when Xcode or its Command Line Tools are installed.
- **Linux**
  - uv: `~/.local/bin/uv` (the uv installer, or pipx), `/usr/bin/uv` (a package
    of the system: pacman, dnf, apk, or apt on Debian 14 and Ubuntu 26.10 or
    later), `/usr/local/bin/uv`, and `/snap/bin/uv` or `/snap/bin/astral-uv.uv`
    (the snap `astral-uv`).
  - Python: `/usr/bin/python3` (a package of the system),
    `/usr/local/bin/python3` (built from source), `~/.pyenv/shims/python3`
    (pyenv). Many systems have `python3` and no `python`.
- **Windows**
  - uv: `%USERPROFILE%\.local\bin\uv.exe` (the uv installer, or pipx),
    `%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe` (WinGet),
    `%USERPROFILE%\scoop\shims\uv.exe` (Scoop),
    `C:\ProgramData\chocolatey\bin\uv.exe` (Chocolatey).
  - Python launcher: `C:\Windows\py.exe`,
    `%LOCALAPPDATA%\Programs\Python\Launcher\py.exe`, or
    `%LOCALAPPDATA%\Microsoft\WindowsApps\py.exe`.
  - Python: `%LOCALAPPDATA%\Programs\Python\Python3XX\python.exe` or
    `C:\Program Files\Python3XX\python.exe` (the python.org installer, also
    through WinGet), `C:\Python3XX\python.exe` (Chocolatey), or
    `%USERPROFILE%\scoop\shims\python.exe` (Scoop). `3XX` is the version, for
    example `Python312`.
  - `%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe` can be a real Python, or a
    stub that only prints a message. Run it to find out.
  - These paths have the `cmd.exe` form. In PowerShell, write `$env:USERPROFILE`
    for `%USERPROFILE%`, and put `&` before a path in quotes. In Git Bash, write
    `$USERPROFILE` and forward slashes.
- **Any system**
  - uv from Cargo, or from the uv installer before uv 0.5, is in `~/.cargo/bin`.
    uv from `pip install uv` is in the `bin` directory of that Python or virtual
    environment (`Scripts` on Windows). uv from `pip install --user uv` is in
    the scripts directory of the user: `~/.local/bin` on Linux,
    `~/Library/Python/3.X/bin` on macOS, and
    `%APPDATA%\Python\Python3XX\Scripts` on Windows. The variable
    `UV_INSTALL_DIR` changes the directory of the uv installer.
  - Python from conda is in the `bin` directory of the conda installation, for
    example `~/miniconda3/bin/python3` (the installation directory itself on
    Windows).

Look for uv first. uv finds a Python by itself, and by default it downloads one
when none is installed.

The script needs Python 3.9 or later and no packages. With uv it leaves no
`.venv` and no `uv.lock` in the project. If no command works, tell the user to
install uv or Python. Do not reflow by hand instead.

## Options

| Option                | Effect                                                    |
|-----------------------|-----------------------------------------------------------|
| `--width N`           | Wrap to N columns. The default is 80.                     |
| `--table-max-width N` | Do not pad a table whose aligned width is over N columns. |
| `--check`             | Write nothing. Exit with 1 if a file would change.        |
| `--lines A-B[,C-D]`   | Rewrite only the blocks on these lines. One file only.    |
| `--changed`           | Rewrite only the blocks that differ from Git `HEAD`.      |

## What stays unchanged

- Frontmatter, fenced and indented code, headings, horizontal rules, HTML
  blocks, `$$` math blocks, and reference link definitions.
- A paragraph that starts with an HTML tag, such as `<kbd>`.
- A `Key: value` line that fits in the width. It stays on its own line.
- The first line of a GitHub alert or an Obsidian callout, such as `> [!NOTE]`.
- A list item whose text starts with another block, such as `- > quote`.
- A table directly below a list item or a block quote. A blank line above the
  table makes it a table that the script aligns.
- A paragraph with a backtick that has no pair, or with a code span that has a
  space at a line end inside it.
- Line endings, a byte order mark, and a missing final newline.

Some lines stay longer than the width. That is correct, so do not fix them by
hand:

- A table is never wrapped. It is as wide as its widest row.
- A word is never split. A URL, a code span, a `[[wikilink]]`, and an HTML tag
  each count as one word.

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
