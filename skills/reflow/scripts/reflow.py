# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Reflow Markdown prose to 80 columns and align Markdown tables.

Usage:
    reflow.py [--width N] [--table-max-width N] [--check]
              [--lines A-B[,C-D] | --changed] FILE...
    reflow.py [options] -          (read stdin, write stdout)

What is rewritten:
- Paragraphs, list items (with a hanging indent), and block quotes are wrapped
  to the width. A paragraph that is indented keeps its indent on every line.
- Every table is padded so that its columns line up. A table is not wrapped:
  it is as wide as its widest row. With --table-max-width N, a table whose
  aligned width is over N columns gets one space around each cell instead.

What is left unchanged:
- YAML and TOML frontmatter, fenced and indented code, headings (ATX and
  setext), horizontal rules, `$$` math blocks, reference link definitions,
  definition list lines (`: text`), and Claude Code shell lines of the form
  !`command`.
- HTML blocks, and a paragraph that starts with an HTML tag.
- A line whose indent has a tab.
- A `Key: value` line that fits in the width. It stays on its own line.
- The first line of a GitHub alert or an Obsidian callout (`> [!NOTE]`).
- A list item whose text starts with another block, such as `- > quote`.
- A table that has a row with more cells than its header row. Such a row
  usually has a `|` that must be written as `\\|`.
- Any paragraph for which no safe set of line breaks exists.

Wrapping rules:
- A word is never split. A code span and a `[[wikilink]]` count as one word,
  so a long URL, code span, or link can pass the width.
- A wrapped line never starts with text that begins a block, such as `- `,
  `1. `, `> `, `# `, `|`, or an HTML tag. The word before it moves down.
- A hard line break (two trailing spaces or a backslash) is kept.
- Width is counted in display columns: a wide character (for example CJK)
  counts as two columns.

Bytes that do not belong to a rewritten block are kept: the line ending of
each line (LF, CRLF, or CR), a byte order mark, and a missing final newline.
A second run on the output changes nothing.

Exit codes: 0 for success, 1 when --check finds a file that would change, and
2 for an error.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import unicodedata
from collections.abc import Callable

# An older Python can start this file, because uv is not the only way to run
# it. ruff calls the check outdated for its target version (UP036).
if sys.version_info < (3, 9):  # noqa: UP036
    sys.exit("reflow.py needs Python 3.9 or later.")

WIDTH = 80
BOM = chr(0xFEFF)  # byte order mark

# Line ranges that limit a reflow to some blocks. Each item is (first line,
# last line, both), with 1-based line numbers. A block is selected when it
# contains a line of the range, or, when ``both`` is true, both lines.
Ranges = list[tuple[int, int, bool]]

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^#{1,6}(\s|$)")
# A thematic break: three or more of one of - * _, with optional spaces.
RULE_RE = re.compile(r"^([-*_])( *\1){2,}$")
# A setext heading underline. Below a paragraph, any number of = or - makes
# that paragraph a heading.
UNDERLINE_RE = re.compile(r"^(=+|-+)$")
LIST_RE = re.compile(r"^([ \t]*)([-*+]|\d{1,9}[.)])([ \t]+)(.*)$")
# A "Key: value" metadata line, such as "Status: draft".
META_RE = re.compile(r"^[A-Z][A-Za-z0-9 /&()._-]*:\s\S")
# A reference link definition or a footnote definition: `[id]: url`.
REF_DEF_RE = re.compile(r"^\s*\[[^\]]+\]:\s")
# A Markdown hard line break: two trailing spaces or a trailing backslash.
HARD_BREAK_RE = re.compile(r"(  |\\)$")
DELIMITER_CELL_RE = re.compile(r":?-+:?")
# The first line of a GitHub alert or an Obsidian callout, without the `>`.
ALERT_RE = re.compile(r"^\[![A-Za-z][\w-]*\][+-]?(\s.*)?$")
# A definition line of a definition list (Pandoc, PHP Markdown Extra).
DEFINITION_RE = re.compile(r"^:\s+\S")
HTML_RE = re.compile(r"^<[A-Za-z/!?]")
AUTOLINK_RE = re.compile(r"^<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\s]*>")
# An HTML block that starts with one of these tags ends at the closing tag,
# not at a blank line. The tag name must end there: "<pretty>" is not "<pre>".
RAW_TAG_RE = re.compile(r"^<(pre|script|style|textarea)(?=[\s>]|$)", re.I)
# One word: characters other than a space or a tab. A code span, a wikilink,
# and a link destination in angle brackets count as one character even when
# they contain spaces. Every other space character, such as a non-breaking
# space, is part of a word, so the text keeps it.
WORD_RE = re.compile(r"(?:(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)|!?\[\[[^\[\]]+\]\]|\]\(<[^<>]*>|[^ \t])+")


def columns(text: str) -> int:
    """Return the display width of ``text``.

    A wide or fullwidth character counts as 2 columns. A combining mark or a
    format character counts as 0.
    """
    if text.isascii():
        return len(text)
    total = 0
    for ch in text:
        if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        total += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return total


def indent_of(line: str) -> str:
    """Return the indent of ``line``: its leading spaces and tabs.

    Any other space character, such as a non-breaking space, is text.
    """
    return line[: len(line) - len(line.lstrip(" \t"))]


def fence_marker(line: str) -> str | None:
    """Return the fence characters if ``line`` opens a fenced code block."""
    match = FENCE_RE.match(line)
    if not match:
        return None
    marker, info = match.groups()
    # The info string of a backtick fence cannot contain a backtick. A line
    # such as "```a``` b" is a code span, not a fence.
    if marker[0] == "`" and "`" in info:
        return None
    return marker


def closes_fence(line: str, marker: str, indent: int) -> bool:
    """True if ``line`` closes a code fence that ``marker`` opened.

    A closing fence repeats the opening character at least as many times and
    has no info string. A line that only starts with the opening characters,
    such as "```bash" inside a "````text" block, does not close the block.
    ``indent`` is the indent of the opening fence. A line that is indented 4
    or more columns deeper is content of the block, not a closing fence.
    """
    candidate = line.strip()
    run = len(candidate) - len(candidate.lstrip(marker[0]))
    deeper = len(indent_of(line)) - indent
    return deeper < 4 and run >= len(marker) and not candidate[run:].strip()


def is_shell_line(line: str) -> bool:
    """True for a Claude Code shell line: !`command` alone on a line."""
    s = line.strip()
    return len(s) > 3 and s.startswith("!`") and s.endswith("`")


def split_row(row: str) -> list[str]:
    """Split a table row into cell strings without the outer spaces and tabs.

    Any other space character, such as a non-breaking space, stays in the
    cell.
    """
    s = row.strip(" \t")
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [cell.strip(" \t") for cell in re.split(r"(?<!\\)\|", s)]


def is_delimiter(cells: list[str]) -> bool:
    return bool(cells) and all(DELIMITER_CELL_RE.fullmatch(cell) for cell in cells)


def is_table_start(lines: list[str], i: int) -> bool:
    """True if ``lines[i]`` is a table header row: the next line is a
    delimiter row with the same number of cells."""
    if i + 1 >= len(lines) or "|" not in lines[i] or "|" not in lines[i + 1]:
        return False
    delimiter = split_row(lines[i + 1])
    return is_delimiter(delimiter) and len(split_row(lines[i])) == len(delimiter)


def line_kind(lines: list[str], i: int, width: int) -> str:
    """Return the kind of block that starts at ``lines[i]``.

    "text" means prose: the line can start or continue a paragraph. Every
    other kind ends the paragraph above it.
    """
    line = lines[i]
    s = line.strip(" \t")
    if not s:
        return "blank"
    if fence_marker(line):
        return "fence"
    if HEADING_RE.match(s):
        return "heading"
    if RULE_RE.match(s) or UNDERLINE_RE.match(s):
        return "rule"
    if s.startswith(">"):
        return "quote"
    if s.startswith("|"):
        return "table"
    if LIST_RE.match(line):
        return "list"
    if REF_DEF_RE.match(line):
        return "ref"
    if is_shell_line(line):
        return "shell"
    if s.startswith("$$"):
        return "math"
    if DEFINITION_RE.match(s):
        return "definition"
    if HTML_RE.match(s) and not AUTOLINK_RE.match(s):
        return "html"
    if is_table_start(lines, i):
        return "table"
    if META_RE.match(line) and columns(line.rstrip()) <= width:
        return "meta"
    return "text"


def wrap(text: str, first: str, rest: str, width: int) -> list[str]:
    """Wrap ``text`` to ``width`` columns.

    ``first`` is the prefix of the first line and ``rest`` the prefix of
    every other line. A line after the first never starts a block: when the
    next word would start one, words move down from the line above. If that
    does not help, the word stays on the line above, past the width.
    """
    words: list[tuple[int, str]] = []  # spaces before the word, the word
    position = 0
    for match in WORD_RE.finditer(text):
        words.append((match.start() - position, match.group(0)))
        position = match.end()
    if not words:
        return [first.rstrip()]

    def fill(start: int, prefix: str, stop: int = len(words), forced: int = 0) -> tuple[int, str]:
        """Build the line that starts at word ``start``.

        Return the index after its last word, and the line. Words before
        index ``forced`` are added even when they pass the width.
        """
        line = prefix + words[start][1]
        used = columns(line)
        end = start + 1
        while end < stop:
            gap, word = words[end]
            need = columns(word)
            if used + gap + need > width:
                # Use one space when the source gap is wider and only the
                # gap keeps the word off this line. A second run then sees
                # the same line.
                gap = 1
                if used + gap + need > width and end >= forced:
                    break
            line += " " * gap + word
            used += gap + need
            end += 1
        return end, line

    def unsafe(line: str) -> bool:
        return line_kind([line], 0, width) != "text"

    rows: list[tuple[int, int, str]] = []  # first word, index after last, line
    start = 0
    while start < len(words):
        end, line = fill(start, rest if rows else first)
        if rows and unsafe(line):
            above = rows[-1][0]
            above_prefix = rest if len(rows) > 1 else first
            for earlier in range(start - 1, above, -1):
                new_end, candidate = fill(earlier, rest)
                if not unsafe(candidate):
                    rows[-1] = (above, *fill(above, above_prefix, stop=earlier))
                    start, end, line = earlier, new_end, candidate
                    break
            else:
                later = start + 1
                while later < len(words) and unsafe(fill(later, rest)[1]):
                    later += 1
                rows[-1] = (above, *fill(above, above_prefix, stop=later, forced=later))
                start = later
                continue
        rows.append((start, end, line))
        start = end
    return [line for _, _, line in rows]


def wrap_block(parts: list[str], first: str, rest: str, width: int) -> list[str] | None:
    """Wrap the source lines of one paragraph or one list item.

    A source line that ends with a hard break ends a wrapped line too.
    Return None when the wrapped lines would not be read as one block of
    prose again; the caller then keeps the source lines.
    """
    out: list[str] = []
    chunk: list[str] = []

    def flush(two_spaces: bool) -> None:
        text = " ".join(part.strip(" \t") for part in chunk if part.strip(" \t"))
        wrapped = wrap(text, rest if out else first, rest, width)
        if two_spaces:
            wrapped[-1] += "  "
        out.extend(wrapped)
        chunk.clear()

    for raw in parts:
        chunk.append(raw)
        if HARD_BREAK_RE.search(raw):
            flush(raw.endswith("  "))
    if chunk:
        flush(False)

    if is_table_start(out, 0):
        return None
    if any(line_kind(out, k, width) != "text" for k in range(1, len(out))):
        return None
    return out


def format_table(rows: list[str], max_width: int | None) -> list[str]:
    """Return the table with its columns lined up.

    Return ``rows`` unchanged when they are not a table, or when a row has
    more cells than the header row. When ``max_width`` is set and the aligned
    table is wider, return the table with one space around each cell.
    """
    if len(rows) < 2:
        return rows
    parsed = [split_row(row) for row in rows]
    count = len(parsed[0])
    if not is_delimiter(parsed[1]) or len(parsed[1]) != count or any(len(cells) > count for cells in parsed):
        return rows
    for cells in parsed:
        cells.extend([""] * (count - len(cells)))

    indent = indent_of(rows[0])
    marks = [(":" if cell.startswith(":") else "-", ":" if cell.endswith(":") else "-") for cell in parsed[1]]
    body = [cells for k, cells in enumerate(parsed) if k != 1]
    widths = [max(3, *(columns(cells[c]) for cells in body)) for c in range(count)]

    def pad(cell: str, c: int) -> str:
        space = widths[c] - columns(cell)
        if marks[c] == (":", ":"):
            before = space // 2 + (space & widths[c] & 1)
        elif marks[c][1] == ":":
            before = space
        else:
            before = 0
        return " " * before + cell + " " * (space - before)

    aligned = []
    for k, cells in enumerate(parsed):
        if k == 1:
            parts = [left + "-" * widths[c] + right for c, (left, right) in enumerate(marks)]
        else:
            parts = [" " + pad(cells[c], c) + " " for c in range(count)]
        aligned.append(indent + "|" + "|".join(parts) + "|")
    if max_width is None or columns(aligned[0]) <= max_width:
        return aligned

    compact = []
    for k, cells in enumerate(parsed):
        if k == 1:
            compact.append(indent + "|" + "|".join(left + "-" + right for left, right in marks) + "|")
        else:
            compact.append(indent + "| " + " | ".join(cells) + " |")
    return compact


def reflow_lines(
    lines: list[str],
    width: int,
    table_max_width: int | None,
    selected: Callable[[int, int], bool] | None = None,
    top: bool = True,
) -> list[tuple[str, int]]:
    """Reflow ``lines`` and return (text, source index) pairs.

    The source index of an unchanged line is its own index. The lines of a
    rewritten block carry the index of the first source line of the block,
    and the last one carries the index of its last source line. The caller
    uses the index to give each output line the line ending of its source.

    ``selected(i, j)`` says whether the block in ``lines[i:j]`` may be
    rewritten; None allows every block. ``top`` is False for the text inside
    a block quote, where frontmatter does not exist.
    """
    out: list[tuple[str, int]] = []
    n = len(lines)

    def keep(i: int, j: int) -> None:
        out.extend((lines[k], k) for k in range(i, j))

    def put(i: int, j: int, new: list[str] | None) -> None:
        if new is None or new == lines[i:j] or (selected and not selected(i, j)):
            keep(i, j)
        else:
            out.extend((text, i) for text in new[:-1])
            out.append((new[-1], j - 1))

    i = 0
    if top and lines and lines[0].strip() in ("---", "+++"):
        marker = lines[0].strip()
        close = next((k for k in range(1, n) if lines[k].strip() == marker), None)
        if close is not None:
            keep(0, close + 1)
            i = close + 1

    # The column where the text of the most recent list item starts. A line
    # that is indented less than 4 columns past it belongs to the list. With
    # no list open, 4 columns of indent make a line indented code.
    list_content: int | None = None

    while i < n:
        line = lines[i]
        lead = indent_of(line)
        kind = line_kind(lines, i, width)

        if kind == "blank":
            keep(i, i + 1)
            i += 1
            continue

        if "\t" in lead or (len(lead) >= 4 and (list_content is None or len(lead) >= list_content + 4)):
            keep(i, i + 1)
            i += 1
            continue

        if not lead and kind != "list":
            list_content = None

        fence = fence_marker(line)
        if fence:
            j = i + 1
            while j < n and not closes_fence(lines[j], fence, len(lead)):
                j += 1
            j = min(j + 1, n)
            keep(i, j)
            i = j
            continue

        if kind in ("heading", "rule", "ref", "shell", "definition", "meta"):
            keep(i, i + 1)
            i += 1
            continue

        if kind == "math":
            s = line.strip()
            if len(s) > 2 and s.endswith("$$"):
                j = i + 1
            else:
                j = next((k + 1 for k in range(i + 1, n) if lines[k].strip().endswith("$$")), 0)
            if j:
                keep(i, j)
                i = j
                continue
            # No closing "$$": the line is prose. It is handled below.

        if kind == "html":
            raw_tag = RAW_TAG_RE.match(line.strip())
            if line.lstrip().startswith("<!--"):
                closing = "-->"
            elif raw_tag:
                closing = "</" + raw_tag.group(1).lower() + ">"
            else:
                closing = ""
            j = i
            if closing:
                while j < n and closing not in lines[j].lower():
                    j += 1
                j = min(j + 1, n)
            else:
                while j < n and lines[j].strip():
                    j += 1
            keep(i, j)
            i = j
            continue

        if kind == "quote":
            # The lines of one quote can differ in indent by up to 3 columns.
            # A quote line on the other side of the text column of the list
            # item is not in the same quote: one is in the item, one is not.
            inside = list_content is not None and len(lead) >= list_content
            j = i + 1
            while j < n:
                depth = len(lines[j]) - len(lines[j].lstrip(" "))
                if lines[j][depth : depth + 1] != ">" or abs(depth - len(lead)) > 3:
                    break
                if (list_content is not None and depth >= list_content) != inside:
                    break
                j += 1
            inner = []
            for quoted in lines[i:j]:
                text = quoted.lstrip(" ")[1:]
                inner.append(text[1:] if text.startswith(" ") else text)
            # The marker line of an alert or callout must stay alone.
            head = inner[:1] if ALERT_RE.match(inner[0].rstrip()) else []
            inner_width = max(width - len(lead) - 2, 1)
            body = reflow_lines(inner[len(head) :], inner_width, table_max_width, top=False)
            new = [lead + ">" if text == "" else lead + "> " + text for text in head + [text for text, _ in body]]
            put(i, j, new)
            i = j
            continue

        if kind == "table":
            # Rows are the lines with a "|", up to a blank line or another
            # block. Lines without a "|" directly below belong to the table
            # in GitHub Flavored Markdown, so they stay as they are.
            j = i + 2 if is_table_start(lines, i) else i + 1
            while j < n and "|" in lines[j] and line_kind(lines, j, width) in ("table", "text", "meta"):
                j += 1
            tail = j
            while tail < n and line_kind(lines, tail, width) in ("text", "meta"):
                tail += 1
            put(i, j, format_table(lines[i:j], table_max_width))
            keep(j, tail)
            i = tail
            continue

        item = LIST_RE.match(line)
        if kind == "list" and item:
            indent, bullet, gap, content = item.groups()
            prefix = indent + bullet + gap
            list_content = len(prefix) if len(gap) <= 4 else len(indent + bullet) + 1
            j = i + 1
            while j < n and line_kind(lines, j, width) == "text":
                j += 1
            # The item is prose when its text does not start another block
            # and no setext underline follows it.
            is_prose = (
                len(gap) <= 4
                and line_kind([content] + lines[i + 1 : i + 2], 0, width) in ("text", "meta")
                and not (j < n and UNDERLINE_RE.match(lines[j].strip()))
            )
            parts = [content] + lines[i + 1 : j]
            put(i, j, wrap_block(parts, prefix, " " * len(prefix), width) if is_prose else None)
            i = j
            continue

        # A paragraph. A setext underline below it makes it a heading, which
        # stays as it is together with the underline.
        j = i + 1
        while j < n and line_kind(lines, j, width) == "text":
            j += 1
        if j < n and UNDERLINE_RE.match(lines[j].strip()):
            keep(i, j + 1)
            i = j + 1
            continue
        put(i, j, wrap_block(lines[i:j], lead, lead, width))
        i = j

    return out


def reflow(
    text: str,
    width: int = WIDTH,
    table_max_width: int | None = None,
    selection: Ranges | None = None,
) -> str:
    """Return ``text`` with prose wrapped to ``width`` and tables aligned.

    ``text`` is the complete content of a file. ``selection`` limits the
    change to some blocks: it is a list of ``(first, last, both)`` tuples of
    1-based line numbers. A block is rewritten when it contains a line of a
    range, or, when ``both`` is true, when it contains both lines. None
    selects every block.
    """
    mark = BOM if text.startswith(BOM) else ""
    # The split gives line, ending, line, ending, ..., line.
    parts = re.split(r"(\r\n|\r|\n)", text[len(mark) :])
    lines = parts[0::2]
    ends = parts[1::2] + [""]  # nothing follows the last line
    default_end = ends[0] or "\n"

    def selected(i: int, j: int) -> bool:
        """True if the selection covers the source lines ``lines[i:j]``."""
        low, high = i + 1, j
        return any(
            (low <= first and last <= high) if both else (first <= high and low <= last)
            for first, last, both in selection or []
        )

    out = reflow_lines(lines, width, table_max_width, None if selection is None else selected)
    final = len(out) - 1
    return mark + "".join(
        line + (ends[source] or ("" if k == final else default_end)) for k, (line, source) in enumerate(out)
    )


class GitError(Exception):
    """Git could not tell which lines changed."""


def changed_ranges(path: str) -> Ranges | None:
    """Return the line ranges of ``path`` that differ from Git ``HEAD``.

    The result has the form that ``reflow`` takes as ``selection``. None
    means every line: the file is not in ``HEAD`` or not tracked.
    """
    folder, name = os.path.split(os.path.abspath(path))

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["git", "-C", folder, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as error:
            raise GitError(f"--changed needs Git: {error}") from error

    if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        raise GitError("--changed needs a file in a Git work tree")
    if (
        git("rev-parse", "--verify", "--quiet", "HEAD").returncode != 0
        or git("ls-files", "--error-unmatch", "--", name).returncode != 0
    ):
        return None
    diff = git("diff", "--no-color", "--no-ext-diff", "-U0", "HEAD", "--", name)
    if diff.returncode != 0:
        raise GitError(f"Git diff failed: {diff.stderr.strip()}")
    ranges: Ranges = []
    for match in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", diff.stdout, re.M):
        start = int(match.group(1))
        count = 1 if match.group(2) is None else int(match.group(2))
        if count:
            ranges.append((start, start + count - 1, False))
        else:
            # Lines were removed between ``start`` and the next line. The
            # block changed only if it contains both of these lines.
            ranges.append((start, start + 1, True))
    return ranges


def parse_lines(spec: str) -> Ranges:
    """Parse "10-20,35" into the form that ``reflow`` takes as ``selection``."""
    ranges: Ranges = []
    for part in spec.split(","):
        match = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", part)
        if not match:
            raise argparse.ArgumentTypeError(f"not a line range: {part!r}")
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if first < 1 or last < first:
            raise argparse.ArgumentTypeError(f"not a line range: {part!r}")
        ranges.append((first, last, False))
    return ranges


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reflow.py",
        description="Reflow Markdown prose to a column width and align Markdown tables.",
    )
    parser.add_argument(
        "files",
        nargs="+",
        metavar="FILE",
        help="file to reflow in place; '-' reads stdin and writes stdout",
    )
    parser.add_argument("--width", type=int, default=WIDTH, metavar="N", help="column width (default: 80)")
    parser.add_argument(
        "--table-max-width",
        type=int,
        metavar="N",
        help="do not align a table whose aligned width is over N columns",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit with 1 if a file would change",
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--lines",
        type=parse_lines,
        metavar="A-B[,C-D]",
        help="reflow only the paragraphs and tables on these lines (one file)",
    )
    scope.add_argument(
        "--changed",
        action="store_true",
        help="reflow only the paragraphs and tables that differ from Git HEAD",
    )
    args = parser.parse_args(argv)
    if args.width < 1:
        parser.error("--width must be 1 or more")
    if args.lines and len(args.files) != 1:
        parser.error("--lines takes exactly one file")
    if "-" in args.files and (len(args.files) != 1 or args.changed):
        parser.error("'-' cannot be used with other files or with --changed")

    failed = False
    would_change = False
    for name in args.files:
        try:
            if name == "-":
                data = sys.stdin.buffer.read()
            else:
                with open(name, "rb") as source:
                    data = source.read()
            text = data.decode("utf-8")
            selection = changed_ranges(name) if args.changed else args.lines
        except (OSError, UnicodeDecodeError, GitError) as error:
            print(f"reflow: {name}: {error}", file=sys.stderr)
            failed = True
            continue

        new = reflow(text, args.width, args.table_max_width, selection)
        if name == "-":
            if not args.check:
                sys.stdout.buffer.write(new.encode("utf-8"))
        elif new == text:
            print(f"unchanged: {name}", file=sys.stderr)
        elif args.check:
            print(f"would reflow: {name}", file=sys.stderr)
        else:
            try:
                with open(name, "wb") as target:
                    target.write(new.encode("utf-8"))
            except OSError as error:
                print(f"reflow: {name}: {error}", file=sys.stderr)
                failed = True
                continue
            print(f"reflowed: {name}", file=sys.stderr)
        would_change = would_change or new != text

    if failed:
        return 2
    return 1 if args.check and would_change else 0


if __name__ == "__main__":
    raise SystemExit(main())
