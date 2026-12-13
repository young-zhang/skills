# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Reflow Markdown prose to 80 columns and align Markdown tables.

Usage:
    reflow.py [--width N] [--table-max-width N] [--check]
              [--lines A-B[,C-D] | --changed] [--align-tables] FILE...

The --align-tables option has no effect, because the script aligns tables
without it. The script accepts it so that a command that passes it does not
fail.

What is rewritten:
- Paragraphs, list items (with a hanging indent), and block quotes are wrapped
  to the width. A paragraph that is indented keeps its indent on every line.
- Every table is padded so that its columns line up. A table is not wrapped:
  it is as wide as its widest row. With --table-max-width N, a table whose
  aligned width is over N columns gets one space around each cell instead.
  The delimiter row keeps its style: when the source row has a space or a tab
  on each side of every `|`, as in `| --- | --- |`, the new row has one space
  there. If not, the new row has no spaces, as in `|-----|-----|`.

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
- A table directly below a list item or a block quote, with no blank line
  between them. A Markdown parser can read those lines as text of the
  paragraph above.
- A list item, a quote, a heading, or another block whose first line has a
  `|` and is directly above a table delimiter row, and the lines below it
  that markdown-it reads as rows of that table. markdown-it reads such a line
  as a table header, and GitHub reads the block.
- A quote that a join would make one line directly above a table delimiter
  row, and the lines below it, for the same reason.
- A table whose rows do not all have the same indent.
- A table that has a row with more cells than its header row. Such a row
  usually has a `|` that must be written as `\\|`.
- A paragraph in which a code span crosses a line end that has a space next
  to it, or in which a quoted attribute value of an HTML tag crosses a line
  end. Those spaces and that line end are text.
- A paragraph that opens a code span or an HTML tag and does not close it,
  for example one with a single backtick.
- Any paragraph for which no safe set of line breaks exists.

Wrapping rules:
- A word is never split. A code span, a `[[wikilink]]`, an HTML tag, and a
  link destination in angle brackets each count as one word. So a long URL,
  code span, tag, or link can pass the width.
- A wrapped line never starts with text that begins a block, such as `- `,
  `1. `, `> `, `# `, `|`, or an HTML tag. The word before it moves down.
- A wrapped line never ends with a backslash, because a backslash before a
  line end makes a hard line break.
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
import bisect
import functools
import html
import html.entities
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Callable, Hashable, Iterable, Sequence
from typing import Any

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

# Only spaces and tabs can be in front of a fence, as in markdown-it and
# GitHub. With a non-breaking space in front of it, the line is paragraph
# text.
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^#{1,6}(\s|$)")
# A thematic break: three or more of one of - * _, with optional spaces
# or tabs.
RULE_RE = re.compile(r"^([-*_])([ \t]*\1){2,}$")
# A setext heading underline. Below a paragraph, any number of = or - makes
# that paragraph a heading.
UNDERLINE_RE = re.compile(r"^(=+|-+)$")
# A list item: its indent, its marker, the spaces and tabs after the
# marker, and its text. The parsers read a list number only in ASCII
# digits, so the patterns of list markers use [0-9]: in Python, \d also
# matches other digits, such as the full-width digits.
LIST_RE = re.compile(r"^([ \t]*)([-*+]|[0-9]{1,9}[.)])([ \t]+)(.*)$")
# A line with a list marker and no text: an empty list item.
MARKER_RE = re.compile(r"^[ \t]*([-*+]|[0-9]{1,9}[.)])[ \t]*$")
# A quote marker at the start of a line, or at the start of the text of a
# list item on the line, as in "> a" and "1. - > a".
MATH_QUOTE_RE = re.compile(r"[ \t]*(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)*>")
# The characters of a fence at the start of the text of a quote line or of
# a list item line, as in "> ```" and "- > ~~~".
MATH_FENCE_RE = re.compile(r"[ \t]*(?:>[ \t]*|(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)+(?:```|~~~)")
# The start of a list item at a given index: its indent, its marker, and
# the spaces and tabs after the marker. See item_columns().
ITEM_START_RE = re.compile(r"([ \t]*)([-*+]|[0-9]{1,9}[.)])([ \t]*)")
# A character that is not a space or a tab.
NOT_BLANK_RE = re.compile(r"[^ \t]")
# Spaces, tabs, and quote markers at the start of a line, and a list marker
# with a space or a tab after it. See line_start_end().
QUOTE_START_RE = re.compile(r"[ \t>]*")
# Quote markers at the start of a line, each with up to 3 spaces before it
# and one space after it. See quote_text().
QUOTE_MARKERS_RE = re.compile(r"(?: {0,3}> ?)+")
ITEM_MARKER_RE = re.compile(r"(?:[-*+]|[0-9]{1,9}[.)])(?=[ \t])")
# The box of a task list item at the start of the text of a list item, with
# the spaces and tabs after it up to its text, or to the line end. cmark-gfm
# (GitHub) also takes a form feed or a vertical tab as a space in front of
# the box and after it.
TASK_RE = re.compile(r"[ \t\v\f]*\[[ xX]\](?:[ \t\v\f]+(?=[^ \t\v\f])|[ \t\v\f]*$)")
# A box that marks a task as done. cmark-gfm (GitHub) marks a task as done
# when one is anywhere on the first line of the item from the box on.
DONE_RE = re.compile(r"\[[xX]\]")
# A "Key: value" metadata line, such as "Status: draft".
META_RE = re.compile(r"^[A-Z][A-Za-z0-9 /&()._-]*:\s\S")
# A reference link definition or a footnote definition: `[id]: url`, with
# the label up to the colon in group 1. The destination can follow the colon
# with no space, or be on the next line. A label holds a character that is
# no space or tab, and a "[" or "]" in it must be escaped. markdown-it also
# rejects a label with only other spaces, such as a non-breaking space, but
# GitHub does not. See ref_def_end(). In a text of more than one line, the
# label can go over a line end, also after a backslash.
REF_DEF_RE = re.compile(r"^(\s*\[(?![ \t]*\])(?:\\.|[^\[\]\\])*\]:)", re.S)
# The start of a label, and a line of text in a label: it has no "[" or "]"
# that no backslash escapes, and it can end with a backslash. See
# label_end_line().
LABEL_START_RE = re.compile(r"\s*\[")
LABEL_LINE_RE = re.compile(r"(?:\\.|[^\[\]\\])*\\?")
# For each first character of a link title, the text of the title up to
# its last character. A title in parentheses cannot hold "(" or ")" unless
# it is escaped.
TITLE_BODY_RE = {
    '"': re.compile(r"""(?:\\.|[^"\\])*"""),
    "'": re.compile(r"""(?:\\.|[^'\\])*"""),
    "(": re.compile(r"""(?:\\.|[^()\\])*"""),
}
# The characters that a backslash can escape.
ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
# The number of nested block quotes that the reflow reads. The text below
# more levels stays as it is. markdown-it in CommonMark mode shows no text
# below 20 levels of nesting.
MAX_QUOTE_DEPTH = 32
# The number of earlier breaks that wrap_once() tries when a line would
# start a block. Each try builds a whole line, so without a limit a long
# line of words that each start a block, as "a - - - -", takes time that
# grows with the square of its length.
MAX_EARLIER_BREAKS = 32
# The kinds of lines that start no block in a reference definition for
# markdown-it. See continues_definition().
TITLE_KINDS = ("text", "meta", "ref", "shell", "definition", "math")
# A line end and the spaces and tabs after it.
LINE_END_RE = re.compile(r"\n([ \t]*)")
# A Markdown hard line break: two trailing spaces or a trailing backslash.
HARD_BREAK_RE = re.compile(r"(  |\\)$")
DELIMITER_CELL_RE = re.compile(r":?-+:?")
# The characters that markdown-it removes from both ends of a table header
# row before it counts the cells. Among them is the non-breaking space.
MARKDOWN_IT_SPACES = "\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000" + "".join(map(chr, range(0x2000, 0x200B)))
# The first line of a GitHub alert or an Obsidian callout, without the `>`.
ALERT_RE = re.compile(r"^\[![A-Za-z][\w-]*\][+-]?(\s.*)?$")
# A definition line of a definition list (Pandoc, PHP Markdown Extra).
DEFINITION_RE = re.compile(r"^:\s+\S")
HTML_RE = re.compile(r"^<[A-Za-z/!?]")
AUTOLINK_RE = re.compile(r"^<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\s]*>")
# The list markers in front of a quote marker, as "- " in "- > a".
ITEM_QUOTE_RE = re.compile(r"[ \t]*(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)+(?=>)")
# An HTML block that starts with one of these tags ends at the line with the
# end tag of any of them (RAW_TAG_END_RE), not at a blank line. The tag name
# must end there: "<pretty>" is not "<pre>". Both parsers read the name only
# in ASCII letters, so a name with a dotless i is no such tag. markdown-it
# reads any Unicode white space after the name, as RAW_TAG_RE does.
RAW_TAG_RE = re.compile(r"^<(?a:(pre|script|style|textarea))(?=[\s>]|$)", re.I)
RAW_TAG_END_RE = re.compile(r"</(?a:pre|script|style|textarea)>", re.I)
# Text that a start tag of such an element starts with, anywhere in a line.
RAW_TAG_START_RE = re.compile(r"<(?a:pre|script|style|textarea)", re.I)
# The modes of a reading of HTML (see read_html()), and the reading at the
# start of the HTML. A reading is its mode, the name of the element that it
# has open or "", and a text for the mode.
HTML_TEXT, HTML_COMMENT, HTML_NAME, HTML_TAG, HTML_QUOTED, HTML_END_NAME, HTML_END_TAG = range(7)
HtmlReading = tuple[int, str, str]
HTML_START: tuple[HtmlReading, ...] = ((HTML_TEXT, "", ""),)
# The name of a tag after its first letter. A browser ends a name at a
# space, a tab, a line end, a form feed, a carriage return, "/", or ">".
TAG_NAME_RE = re.compile(r"[^\t\n\f\r />]*")
TAG_STOP_RE = re.compile(r"""[<>"']""")
END_TAG_STOP_RE = re.compile(r"[<>]")
RAW_ELEMENTS = ("pre", "script", "style", "textarea")
# GitHub reads such a tag only with ASCII white space after the name.
GITHUB_RAW_TAG_RE = re.compile(r"<(?a:pre|script|style|textarea)(?=[ \t\v\f\r>]|$)", re.I)
# A line where only markdown-it reads such a tag, also after list markers:
# other white space follows the name, such as a non-breaking space. The match
# ends at the "<". GitHub reads such a line as paragraph text.
MARKDOWN_IT_RAW_TAG_RE = re.compile(
    r"[ \t]*(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)*(?=<(?a:pre|script|style|textarea)[^\S \t\n\v\f\r])", re.I
)
# The other HTML blocks that a blank line does not end, in both parsers: a
# comment, a CDATA section, a processing instruction, and a declaration,
# which starts with "<!" and an uppercase letter. Each one ends at the line
# that holds its end (see RAW_ENDS), which can be its first line.
RAW_START_RE = re.compile(r"<(!--|!\[CDATA\[|\?|![A-Z])")
RAW_ENDS = {"!--": "-->", "![CDATA[": "]]>", "?": "?>"}
# markdown-it also reads "<!" and a lowercase letter as the start of a
# declaration, also after list markers. GitHub reads such a line as
# paragraph text.
LOWERCASE_DECLARATION_RE = re.compile(r"[ \t]*(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)*<![a-z]")
# The tag names that start an HTML block of type 6 in CommonMark in both
# parsers. markdown-it also has "search", and GitHub also has "source".
HTML_BLOCK_NAMES = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|"
    "dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|"
    "menu|menuitem|nav|noframes|ol|optgroup|option|p|param|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    "track|ul"
)


def html_block_patterns(
    names: str, space: str, unquoted: str, end: str
) -> tuple[re.Pattern[str], Callable[[str], bool]]:
    """Return the tests of a line that starts an HTML block that a blank
    line ends, for one parser: a pattern for a tag from ``names`` (type 6 in
    CommonMark), and a function that is True for a whole open or closing tag
    with only ``end`` characters after it on the line (type 7). A tag name
    has only ASCII letters, digits, and hyphens, so "<a_b>" starts no block.
    ``space`` matches one white space character in a tag, and ``unquoted``
    one character of an attribute value without quotes.

    The open tag is "<", the name, attributes, white space, an optional
    "/", and ">". Each attribute is white space, a name, and an optional
    value after "=". A character such as a non-breaking space can be both
    white space and a character of a value without quotes for markdown-it,
    so a regular expression can try many ways to split a run of them, in
    time that grows exponentially with the length of the line. So the
    function reads the open tag with a set of states, one for each place in
    the tag where the text read so far can end, in linear time.
    """
    # Without the ASCII flag, re.I also matches the dotless "i" to "i".
    start = re.compile(rf"</?(?a:{names})(?={space}|/?>|$)", re.I)
    closing = re.compile(rf"</[A-Za-z][A-Za-z0-9-]*{space}*>{end}*$")
    is_space, is_unquoted, is_end = re.compile(space).match, re.compile(unquoted).match, re.compile(end).match
    name_start, name_char = re.compile("[A-Za-z_:]").match, re.compile("[A-Za-z0-9_.:-]").match
    tag_char = re.compile("[A-Za-z0-9-]").match
    # The states: in the tag name, after a quoted value, in white space
    # after the name or an attribute, in an attribute name, in white space
    # after an attribute name, after "=", in a value without quotes, in a
    # value in single or double quotes, after "/", and after ">".
    name, quoted, spaced, key, key_spaced, equals, bare, single, double, slash, closed = range(11)

    def matches(text: str) -> bool:
        if text.startswith("</"):
            return bool(closing.match(text))
        if len(text) < 2 or text[0] != "<" or not ("A" <= text[1] <= "Z" or "a" <= text[1] <= "z"):
            return False
        states = {name}
        for char in text[2:]:
            after: set[int] = set()
            space_char = bool(is_space(char))
            for state in states:
                if state in (single, double):
                    after.add(quoted if char == ("'" if state == single else '"') else state)
                elif state == closed:
                    if is_end(char):
                        after.add(closed)
                elif state == slash:
                    if char == ">":
                        after.add(closed)
                elif state == equals:
                    if space_char:
                        after.add(equals)
                    if is_unquoted(char):
                        after.add(bare)
                    if char in "'\"":
                        after.add(single if char == "'" else double)
                else:
                    # In the name, after a value, in white space, or in an
                    # attribute name: the tag can end here.
                    if char == "/":
                        after.add(slash)
                    elif char == ">":
                        after.add(closed)
                    if state == name and tag_char(char):
                        after.add(name)
                    elif state == key and name_char(char):
                        after.add(key)
                    elif state == bare and is_unquoted(char):
                        after.add(bare)
                    if space_char:
                        after.add(key_spaced if state in (key, key_spaced) else spaced)
                    if state in (spaced, key_spaced) and name_start(char):
                        after.add(key)
                    if state in (key, key_spaced) and char == "=":
                        after.add(equals)
            if not after:
                return False
            states = after
        return closed in states

    return start, matches


# markdown-it reads any Unicode white space as space in a tag, and it allows
# no control character in an attribute value without quotes. GitHub reads
# only ASCII white space, and it allows no vertical tab after the tag.
MARKDOWN_IT_HTML = html_block_patterns(HTML_BLOCK_NAMES + "|search", r"\s", r"[^\x00-\x20\"'=<>`]", r"\s")
GITHUB_HTML = html_block_patterns(
    HTML_BLOCK_NAMES + "|source", r"[ \t\n\v\f\r]", r"[^ \t\n\v\f\r\x00\"'=<>`]", r"[ \t\n\f]"
)


def html_block_starts(text: str, open_both: bool, closed_both: bool) -> tuple[bool, bool]:
    """Return whether both parsers, and whether at least one of them, read
    ``text``, a line without its indent, as the start of an HTML block that
    a blank line ends.

    A tag of type 7 cannot start a block directly below paragraph text: it
    continues the paragraph. ``open_both`` is True when both parsers read
    paragraph text directly above the line in its block, and
    ``closed_both`` when neither parser does. Both parsers replace NUL with
    U+FFFD first.
    """
    s = text.replace(chr(0), chr(0xFFFD))
    md6, md7 = MARKDOWN_IT_HTML
    gh6, gh7 = GITHUB_HTML
    both = (md6.match(s) or (closed_both and md7(s))) and (gh6.match(s) or (closed_both and gh7(s)))
    one = md6.match(s) or gh6.match(s) or (not open_both and (md7(s) or gh7(s)))
    return bool(both), bool(one)


def is_tag_text(text: str, width: int) -> bool:
    """True if ``text``, a line without its indent, starts with a tag and
    neither parser starts an HTML block at it in any place, as
    "<span>a</span>": the line is paragraph text.
    """
    return (
        line_kind([text], 0, width) == "html"
        and not starts_raw_region(text)
        and not html_block_starts(text, False, True)[1]
    )


def quote_text_column(text: str, width: int) -> int:
    """Return the first column of the block that holds the paragraph that
    starts on ``text``, a line that starts with quote markers, as "> - b",
    "> > b", or "> - > - b": the text column of the list items that the
    text of the last quote on the line starts with, counted from the column
    where that text starts, or 0 when no list item starts there. Return -1
    when a tab or 5 columns of spaces are in the markers, or when the text
    past them is no paragraph text (see is_plain_text() and is_tag_text()):
    then the script does not tell the column.
    """
    markers_end = line_start_end(text)
    after_marker = text[text.rfind(">", 0, markers_end) + 1 :]
    after_marker = after_marker[1:] if after_marker[:1] == " " else after_marker
    columns, rest = item_columns(after_marker)
    if (
        text[:1] == ">"
        and "\t" not in text[:markers_end]
        and all(len(run) < 5 for run in re.findall(" +", text[:markers_end]))
        and indent_columns(after_marker) < 4
        and rest[:1] not in (" ", "\t")
        and (is_plain_text(rest, width) or is_tag_text(rest, width))
    ):
        return columns[-1] if columns else 0
    return -1


def quote_line_block(text: str, width: int) -> tuple[int, int, bool, int, tuple[int, ...] | None] | None:
    """Return the block of the paragraph that starts on ``text``, a line
    that starts with quote markers, as "> - b", "> > - b", or "> - > - b",
    as four of the values of paragraph_block_at_end in reflow_lines(): the
    column (see quote_text_column()), the number of quotes at the start of
    the line in a row (2 for "> > - b", 1 for "> - > - b"), whether the
    column is in the text of the last of them, and the text column of the
    list item in that text that holds the paragraph or the next quote: the
    column, or the text column of the last list item that the text starts
    with when a quote follows it, as 2 for "> - > - b". Also return the
    text columns of the list items that the text of the last of the quotes
    in a row starts with, as (2, 4) for "> - - b" and (2,) for
    "> - > - b". The last one is the holder. Return None when
    quote_text_column() does not tell the column.
    """
    column = quote_text_column(text, width)
    if column < 0:
        return None
    run = len(text) - len(text.lstrip(" \t>"))
    depth = text[:run].count(">")
    after = text[text.rfind(">", 0, run) + 1 :]
    columns = tuple(item_columns(after[1:] if after[:1] == " " else after)[0])
    if ">" not in text[run : line_start_end(text)]:
        return column, depth, True, column, columns
    return column, depth, False, columns[-1] if columns else -1, columns if columns else None


def container_lines(depth: int, items: tuple[int, ...]) -> list[str]:
    """Return lines of the text of a quote below which a line is in
    ``depth - 1`` more quotes in a row and in the list items with the text
    columns ``items`` in the text of the last of them, with no paragraph
    open: a line of these quotes and items with the text "x", and a blank
    line of the quotes. Return no lines when ``items`` is empty: the lines
    then read the same with no line above them.

    The marker of each item fills the columns from the text column of the
    item before it: "-" and 1 to 4 spaces, or a number of up to 9 digits
    and "." with up to 4 spaces after it and up to 3 spaces in front of it.
    A list item in another one has its marker at the text column of that
    item or up to 3 columns right of it, so these markers fill any such
    gap.
    """
    if not items:
        return []
    markers = []
    column = 0
    for item in items:
        width = item - column
        if width <= 5:
            markers.append("-" + " " * (width - 1))
        else:
            digits = min(9, width - 2)
            spaces = min(4, width - 1 - digits)
            markers.append(" " * (width - 1 - digits - spaces) + "1" * digits + "." + " " * spaces)
        column = item
    quotes = "> " * (depth - 1)
    return [quotes + "".join(markers) + "x", quotes.rstrip(" ")]


# One character of the alt text of an image. markdown-it reads the alt text
# to the "]" that balances the "[" of the image, so a character is a
# backslash escape, a character other than a bracket, or a pair of brackets
# around alt text, up to 32 deep. ALT_WORD_CHARACTER also is no backtick and
# no "<" (see WORD_PART_RE).
ALT_CHARACTER = r"""(?:\\.|[^\[\]\\])"""
ALT_WORD_CHARACTER = r"""(?:\\.|[^\[\]`<\\])"""
for _ in range(32):
    ALT_CHARACTER = r"""(?:\\.|[^\[\]\\]|\[""" + ALT_CHARACTER + r"""*\])"""
    ALT_WORD_CHARACTER = r"""(?:\\.|[^\[\]`<\\]|\[""" + ALT_WORD_CHARACTER + r"""*\])"""
# A "code" or a "pre" element in HTML, from its start tag to its end tag,
# with no backtick, no "<", and no "](" in its text. A backslash escapes
# the character after it, so "\</code>" is text. markdown-it keeps each
# space and each line end of its text, and GitHub shows them. A code span,
# an HTML tag, or a link can hold a "</code>" that ends no element, and
# each of them starts with one of these, so in other text the end tag can
# be in the wrong place, and the regex does not read the element (see
# raw_code_spans()).
RAW_CODE_RE = re.compile(
    "|".join(
        rf"""<(?i:{name})(?=[\s>])(?:"[^"]*"|'[^']*'|[^<>"'])*>(?:\\[^\n]|[^<`\]\\]|\](?!\())*</(?i:{name})\s*>"""
        for name in ("code", "pre")
    )
)
# The start of the start tag of a "code" or a "pre" element in HTML.
RAW_CODE_START_RE = re.compile(r"<(?i:code|pre)(?=[\s>])")
# The parts of a word other than a code span that count as one character
# even when they contain spaces (see word_spans()): a wikilink with no
# backtick, the start of an image up to the end of its alt text with no
# backtick or "<", an inline link or image from its destination to the end
# of a title with no backtick and no "<", a link destination in angle
# brackets with no backtick, a "code" or a "pre" element in HTML, and an
# HTML tag. The parsers read no wikilinks, and "](<" is no link without a
# "[", so a backtick in such a part can open a code span.
WORD_PART_RE = re.compile(
    r"""!?\[\[[^\[\]`]+\]\]|!\[""" + ALT_WORD_CHARACTER + r"""*(?=\])"""
    r"""|\]\([ \t]*(?:<[^<>`]*>|[^ \t<`\]]+)[ \t]+(?:"[^"`<]*"|'[^'`<]*'|\([^()`<]*\))[ \t]*\)"""
    r"""|\]\(<[^<>`]*>|""" + RAW_CODE_RE.pattern + r"""|</?[A-Za-z](?:"[^"]*"|'[^']*'|[^<>"'])*>"""
)
# An HTML tag with its quoted attribute values. It can cross a line end.
TAG_RE = re.compile(r"""</?[A-Za-z](?:("[^"]*"|'[^']*')|[^<>"'])*>""")
# The start of an HTML comment, processing instruction, and CDATA section,
# its end, and an end that such HTML cannot hold, so that it ends at the
# first such end after its start or before it (see html_holds_backtick()).
# The parsers read the longest HTML that they can: a comment can hold
# "-->" with a "-" before it, as in "<!-- ---> -->", and for cmark-gfm a
# processing instruction can hold "?>" with a "?" before it, and a CDATA
# section "]]>" with a "]" before it.
HTML_MARKERS = (
    ("<!--", "-->", re.compile(r"(?<!-)-->")),
    ("<?", "?>", re.compile(r"(?<!\?)\?>")),
    ("<![CDATA[", "]]>", re.compile(r"(?<!\])\]\]>")),
)
# From each "<" on, as a group in a lookahead, so that the matches can
# overlap: text that can be an HTML tag, with its quoted attribute values,
# and text that can be an autolink, with no space in it (see
# html_holds_backtick()).
HTML_SCAN_RES = (
    re.compile(r"""<(?=([A-Za-z/!?][^<>"']*(?:(?:"[^"]*"|'[^']*')[^<>"']*)*>))"""),
    re.compile(r"<(?=([^<> \t\n\v\f\r]*>))"),
)
# The start of an HTML declaration, which goes to the next ">".
DECLARATION_START_RE = re.compile(r"<![A-Za-z]")
# The start of a URL that cmark-gfm makes a link of with no angle brackets,
# and the character that ends its text: the first backtick, space, tab,
# line end, or "<" (see url_holds_backtick()). cmark-gfm reads the scheme in
# upper or lower case, and a vertical tab or a form feed does not end the
# URL.
URL_START = r"(?i:https?://|ftp://|www\.)"
URL_START_RE = re.compile(URL_START)
URL_STOP_RE = re.compile(r"[ \t\n\r<`]")
# An inline link or image whose destination is such a URL, in a form that
# both parsers always read as a link when the "[" is text of a paragraph
# (see url_holds_backtick()). The destination is then no text, so cmark-gfm
# makes no link of the URL. The "[" has no backslash in front of it, and no
# "]", since a reference link "[a][b]" can end at the "]" of the label. The
# label holds no bracket, parenthesis, angle bracket, backslash, backtick,
# "|", or line end, and the destination no parenthesis, angle bracket,
# backslash, backtick, "|", space, or control character: with one of these,
# other markup or a table cell can end between the "[" and the ")".
URL_LINK_RE = re.compile(
    r"(?<![\\\]])\[[^\[\]()<>\\`|\n]*\]\((?P<url>(?=" + URL_START + r")[^\x00-\x20\x7f()<>\\`|]*)\)"
)
# The destination of an inline link or image: in angle brackets, or with
# parentheses in balanced pairs up to 32 deep, as markdown-it reads it. A
# backslash at the end of the text is a character of the destination.
LINK_DESTINATION = r"""(?:\\(?:.|$)|[^ \t\n()\\])"""
for _ in range(32):
    LINK_DESTINATION = r"""(?:\\(?:.|$)|[^ \t\n()\\]|\(""" + LINK_DESTINATION + r"""*\))"""
# The destination of a reference definition, and the spaces in front of it,
# as markdown-it reads it.
REF_DESTINATION_RE = re.compile(r"""[ \t]*(?:<(?:\\.|[^<>\\\n])*>|(?!<)""" + LINK_DESTINATION + r"""+)""")
# The same as GitHub reads it. A backslash escapes only ASCII punctuation, so
# "a\ b" ends at the space. A "(" that no ")" closes is a character of the
# destination, as in "a(b". For both parsers, a ")" that closes no "(" ends
# the destination.
GITHUB_ATOM = r"""\\(?:[!-/:-@\[-`{-~]|(?![!-/:-@\[-`{-~]))|[^ \t\n()\\]"""
GITHUB_DESTINATION = "(?:" + GITHUB_ATOM + ")"
for _ in range(32):
    GITHUB_DESTINATION = "(?:" + GITHUB_ATOM + r"|\(" + GITHUB_DESTINATION + r"*\))"
GITHUB_REF_DESTINATION_RE = re.compile(
    r"""[ \t]*(?:<(?:\\.|[^<>\\\n])*>|(?!<)(?:""" + GITHUB_DESTINATION + r"""|\()+)"""
)
# GitHub reads a backslash at the end of a line in angle brackets as text
# of the destination, which then goes on in the next line. These match the
# first line of such a destination, a line in it, and its last line.
GITHUB_ANGLE_START_RE = re.compile(r"[ \t]*<(?:\\.|[^<>\\\n])*\\")
GITHUB_ANGLE_LINE_RE = re.compile(r"(?:\\.|[^<>\\\n])*\\")
GITHUB_ANGLE_END_RE = re.compile(r"(?:\\.|[^<>\\\n])*>")
# The link schemes that markdown-it rejects, and the images as data that it
# accepts. See markdown_it_rejects().
BAD_SCHEME_RE = re.compile(r"(?:vbscript|javascript|file|data):")
IMAGE_DATA_RE = re.compile(r"data:image/(?:gif|png|jpeg|webp);")
# A backslash escape of an ASCII punctuation character, with the character
# in group 1, or an entity that markdown-it can decode: a number of up to 8
# digits, or a name.
UNESCAPE_RE = re.compile(r"""\\([!-/:-@\[-`{-~])|&(?:#[0-9]{1,8}|#[xX][0-9a-fA-F]{1,8}|[A-Za-z][A-Za-z0-9]{1,31});""")
# The title of an inline link or image, in group 1. A title can cross a
# line end. A title that is not closed goes to the end of the text.
LINK_TITLE_RE = re.compile(
    r"""\]\([ \t\n]*(?:<(?:\\.|[^<>\\\n])*>|"""
    + LINK_DESTINATION
    + r"""+)[ \t\n]+("(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?|\((?:\\.|[^()\\])*\)?)""",
    re.S,
)
# Patterns for github_links(): text that is not space for GitHub
# around a destination and a title, the end of a destination that is not in
# angle brackets, a parenthesis, a destination in angle brackets, and, for
# each kind of title, a character with no backslash before it that ends the
# title or makes it no title.
GITHUB_NOT_SPACE_RE = re.compile(r"[^ \t\n\v\f\r]")
GITHUB_DESTINATION_END_RE = re.compile(r"[ \t\n\r]")
GITHUB_PAREN_RE = re.compile(r"[()]")
GITHUB_ANGLE_DESTINATION_RE = re.compile(r"<(?:\\[\s\S]|[^<>\n\\])*>")
GITHUB_TITLE_STOP_RES = {'"': re.compile(r'(?<!\\)"'), "'": re.compile(r"(?<!\\)'"), "(": re.compile(r"(?<!\\)[()]")}
# A link destination in angle brackets, which holds no line end that no
# backslash escapes, after a "](" or at the start of the text, and its text
# (see angle_destinations()). Only space and then a ")" or the end of the
# text can follow it, or space and then the start of a title. The text can
# be a part of a paragraph, so a destination with no ">" up to the end of
# the text counts too.
ANGLE_DESTINATION_RE = re.compile(
    r"""(?:\]\(|\A)[ \t\n\v\f]*<((?:\\[\s\S]|[^<>\\\n])*\\?)"""
    r"""(?:>(?=[ \t\n\v\f]*(?:\)|\Z)|[ \t\n\v\f]+["'(])|\Z)"""
)
# Space up to the end of the text.
SPACE_TO_END_RE = re.compile(r"[ \t\n\v\f]*\Z")
# A backslash and the character that it escapes (see link_state()).
ESCAPED_CHARACTER_RE = re.compile(r"\\.")
# The rest of a link destination in angle brackets that starts in the line
# above the text, up to its ">" if the text has it (see angle_destinations()).
ANGLE_DESTINATION_REST_RE = re.compile(r"(?:\\[\s\S]|[^<>\\\n])*\\?>?")
# The destination of an inline link or image, with its title if it has one,
# from the "]" to the ")".
LINK_TARGET_RE = re.compile(
    r"""\]\([ \t\n]*(?:<(?:\\.|[^<>\\\n])*>|"""
    + LINK_DESTINATION
    + r"""+)(?:[ \t\n]+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)))?[ \t\n]*\)""",
    re.S,
)
# The label of a full reference link, from the "]" after the text of the
# link to the "]" of the label.
LINK_LABEL_RE = re.compile(r"\]\[(?:\\.|[^\[\]\\])*\]", re.S)
# The alt text of an image, in group 1: the text in the brackets of
# "![alt](src)" or "![alt][ref]", with brackets in balanced pairs (see
# ALT_CHARACTER). markdown-it puts each space and each line end of it in
# the alt attribute of the image.
IMAGE_ALT_RE = re.compile(r"""!\[(""" + ALT_CHARACTER + r"""*)\]""", re.S)
# A character that starts a token in an alt text that markdown-it reads and
# IMAGE_ALT_RE does not: a code span, an HTML tag or an autolink, or the
# destination of a link (see image_alts()).
ALT_TOKEN_RE = re.compile(r"[`<]|\]\(")
# Text that starts a span of inside_spans(): a code span, an HTML tag, a
# "code" or a "pre" element, a link title (from its destination on), or the
# alt text of an image.
SPAN_START_RE = re.compile(r"[`<]|\]\(|!\[")
# An HTML tag, or the destination and the title of a link. inline_spans()
# adds the code spans. Of two that overlap, markdown-it reads the one that
# starts first.
INLINE_RE = re.compile("|".join((TAG_RE.pattern, LINK_TITLE_RE.pattern)), re.S)
# What open_raw_code() reads: a run of backticks, which can start a code
# span ("ticks"); a backslash escape ("escaped"); a start tag or an end tag
# of a "code" or a "pre" element in HTML as the tests compare them
# ("exact"); another HTML tag ("tag"); a "](", a "![", a "]:", or a "]["
# ("hidden"), after which text can be in a link destination or title, an alt
# text, a reference definition, or a link label, which the HTML shows in no
# tag; the start of a comment, a processing instruction, a declaration, or a
# CDATA section ("markup"), where a backtick is text; and the start of a URL
# that cmark-gfm can make a link of ("autolink"). A backslash escapes only
# ASCII punctuation, and a start tag or an end tag of a "code" or a "pre"
# element in a paragraph, but in an HTML block, a backslash is text and the
# tag is a tag (see open_raw_code()). Another "<" after a backslash can
# start a tag in an HTML block, so the escape leaves it out.
RAW_CODE_SCAN_RE = re.compile(
    r"(?P<ticks>`+)|(?P<escaped>\\(?:</?(?:code|pre)>|[!-/:;=-@\[-`{-~]))"
    r"|(?P<exact></?(?:code|pre)>)|(?P<tag>" + TAG_RE.pattern + r")|(?P<hidden>\]\(|!\[|\]:|\]\[)"
    r"|(?P<markup><[!?])|(?P<autolink>(?i:(?:https?|ftp)://|www\.))",
)
# The text of a link that cmark-gfm makes of a URL ends at the first space,
# tab, line end, or "<". Up to there, it holds each backtick and backslash,
# which then start no code span and escape nothing. This finds the first of
# these characters, or the first backtick or backslash.
RAW_CODE_AUTOLINK_END_RE = re.compile(r"[ \t\n<`\\]")
# The "]" that no backslash escapes, which ends a link label.
RAW_CODE_LABEL_END_RE = re.compile(r"(?<!\\)(?:\\\\)*\]")
# cmark-gfm reads no code span with more backticks in a row than this.
MAX_CODE_SPAN_TICKS = 80
# A line end in a code span before a line where the parsers can start
# another block, which then ends the paragraph and the code span, though the
# script does not end its paragraph there (see ends_paragraph()): a list
# item, an ATX heading, a setext heading underline, a thematic break, or a
# quote, when the line has more quote markers than the line above (see
# open_raw_code()). An HTML block can start there too.
RAW_CODE_BREAK_RE = re.compile(
    r"\n[ \t]*(?:(?:[-+*]|[0-9]{1,9}[.)]|#{1,6})(?:[ \t]|$)|=+[ \t]*$|-+[ \t]*$|([*_])[ \t]*(?:\1[ \t]*){2,}$|>)",
    re.M,
)
# The start of a line that can start a list item or a quote.
CONTAINER_START_RE = re.compile(r"[ \t]*(?:>|(?:[-+*]|[0-9]{1,9}[.)])(?:[ \t]|$))")
# The start of a line that can be an ATX heading, which ends at its line
# end, after the markers of containers: quote markers, and list markers,
# each with a space or a tab after it.
RAW_CODE_HEADING_RE = re.compile(r"(?:[ \t]*(?:>|(?:[-+*]|[0-9]{1,9}[.)])[ \t]))*[ \t]*#{1,6}(?:[ \t]|$)", re.M)
# A line that can be the delimiter row of a table, which can cut a code span
# at a line end into two table rows. Besides spaces and tabs, cmark-gfm
# reads a vertical tab and a form feed as space in it, and markdown-it each
# white space character in a cell.
RAW_CODE_DELIMITER_RE = re.compile(r"^(?=(?:[>|:-]|[^\S\n])*$)[^\n-]*-", re.M)
# The start of a reference definition, after the markers of containers and
# the box of a task list item, which GitHub reads after a list marker: a
# link label at the start of a line with a character other than white
# space, a ":" right after it, and a destination. The label can go over
# line ends, and a backslash escapes a bracket in it. The destination can
# start on the next line. Text other than a title after it on its line
# makes no definition. In a destination, markdown-it reads a backslash and
# any character other than a space as an escape, and cmark-gfm only a
# backslash and ASCII punctuation, so it can end the destination after a
# backslash. The destination ends at a space, a tab, or a line end, so it
# does not hold the white space before a title, and at a ")" when no "("
# is before it. cmark-gfm reads a vertical tab and a form feed as text of
# a destination that is not in angle brackets, also at its start, and
# neither parser reads them as space around a destination.
RAW_CODE_LABEL_RE = re.compile(
    r"^(?:[ \t]*(?:>|(?:[-+*]|[0-9]{1,9}[.)])[ \t](?:[ \t]*\[[ \txX]\][ \t])?))*[ \t]*"
    r"\[(?![ \t\n]*\])(?:[^\\\[\]]|\\[\s\S])*\]:[ \t]*(?:\n[ \t]*)?"
    r"(?:<(?:[^<>\n\\]|\\[\s\S])*>"
    r"|(?=[^ \t\n\r<])(?:[^ \t\n\r\\()]|\\[^ \n])*(?:\((?:[^ \t\n\r\\]|\\[^ \n])*)?\\?)"
    r"(?:[ \t\r]*$|[ \t]+[\"'(])",
    re.M,
)
# A line that is blank, or that holds only quote markers and ends a
# paragraph in a quote. A ">" after more than 3 spaces at the start of the
# line, or after more than 4 spaces past the ">" before it, can be text.
RAW_CODE_BLANK_RE = re.compile(r"(?: {0,3}>(?: {0,4}>)*)?[ \t]*")
# A start tag or an end tag of a "code" or a "pre" element in HTML, as the
# tests compare them: "<code>" and "</code>", "<pre>" and "</pre>".
RAW_CODE_TAG_RE = re.compile(r"<(/?)(code|pre)>")
# The start of a line where a code block can start: a fence, or an indented
# code block, after the markers of containers.
RAW_CODE_BLOCK_RE = re.compile(r"[ \t>*+\-.)0-9]*(?:```|~~~| {4}|\t)")
# For each element name, other text on a line that can start a span or be a
# tag that ends the element in the HTML of the parsers: a code span ends a
# "code" element, and an end tag with the name ends the element, also after a
# backslash in an HTML block.
RAW_CODE_CLOSER_RES = {"code": re.compile(r"(?<!\\)(?:\\\\)*`|</code>"), "pre": re.compile(r"</pre>")}
# For each element name, an end tag with the name and with no backslash that
# escapes it.
RAW_CODE_END_RES = {name: re.compile(rf"(?<!\\)(?:\\\\)*</{name}>") for name in ("code", "pre")}
# Text after which an end tag on the same line or a line below can be in a
# link destination or title, an alt text, or a link label (see
# raw_code_reach()).
RAW_CODE_HIDE_RE = re.compile(r"\]\(|!\[|\]\[")
# The start of a line that can start an HTML block: the markers of
# containers, and a "<".
HTML_LINE_RE = re.compile(r"[ \t>*+\-.)0-9]*<")
# For each kind of HTML block that a blank line does not end, the text after
# the "<" that starts it, and the text that ends it: a pre, script, style, or
# textarea element, a comment, a processing instruction, a CDATA section,
# and a declaration.
HTML_BLOCK_ENDS = (
    (re.compile(r"(?ai:pre|script|style|textarea)(?=\s|>|$)"), re.compile("</(?ai:pre|script|style|textarea)>")),
    (re.compile("!--"), re.compile("-->")),
    (re.compile(r"\?"), re.compile(r"\?>")),
    (re.compile(r"!\[CDATA\["), re.compile(r"\]\]>")),
    (re.compile("![A-Za-z]"), re.compile(">")),
)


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


def line_start_end(line: str) -> int:
    """Return the index where the text of ``line`` starts, past its
    spaces, tabs, quote markers, and list markers.

    The function reads each run of spaces, tabs, and quote markers with a
    character class, and each list marker with a regex of its own. On lines
    of 2000 to 32000 quote markers, measured with CPython 3.9 and 3.13, one
    regex with a repeated group took 10 to 70 times as long as the
    character class, and from 4000 to 16000 markers its time grew faster
    than the length of the line.
    """
    end = 0
    while True:
        start = QUOTE_START_RE.match(line, end)
        end = start.end() if start else end
        marker = ITEM_MARKER_RE.match(line, end)
        if not marker:
            return end
        end = marker.end()


def expand_marker_tabs(line: str, item_line: bool = False) -> str | None:
    """Return ``line``, which starts at column 0, with the tabs in its quote
    markers and list markers (see line_start_end()) expanded to spaces, or
    None when the parsers put a tab there at different columns.

    GitHub puts a tab at the next multiple of 4 columns of the line.
    markdown-it counts the columns of a tab from a column that the quotes
    around it give. In the spaces and tabs directly after the n-th ">" of
    the line, it counts from the column where the text of quote n - 2
    starts, and past them, from the column where the text of quote n - 1
    starts. The text of a quote starts past its ">" and one space or tab,
    and "quote 0" and "quote -1" start at column 0. So both parsers put a
    tab at the same column only when markdown-it counts it from a multiple
    of 4, as for each tab before the third ">".

    The column of a tab matters only up to the text of the line. White
    space at the end of the line is no text, as in the empty list item
    "-\t". When ``item_line`` is True, the line is the line of a list item,
    where each marker past the indent opens a new block. There, past 5
    columns of white space after a ">" or a list marker, the rest of the
    line is text of indented code, as "> \t-\t>" in "- >\t\t> \t-\t>"
    shows: both parsers keep the tabs in that text, and read no marker
    there. So the function expands the tabs up to that point only, and
    leaves the rest of the line as it is. On another line, the white space
    after the first ">" can be the indent of a list item that is open in
    the quote, as ">     \t-" below "> 1. a", where "-" starts a list in
    that item. The function then reads the whole line.
    """
    end = line_start_end(line)
    # From this index on, the line holds only spaces and tabs.
    blank_from = len(line.rstrip(" \t"))
    # The columns where the text of each quote starts, after two zeros for
    # quotes 0 and -1.
    starts = [0, 0]
    origin = column = 0
    # The column past the last ">" or list marker, while only spaces and
    # tabs follow it, or -1.
    marker_end = -1
    parts: list[str] = []
    for k in range(end):
        if k >= blank_from or (item_line and marker_end >= 0 and column - marker_end >= 5):
            return "".join(parts) + line[k:]
        char = line[k]
        if char == "\t":
            if origin % 4:
                return None
            parts.append(" " * (4 - column % 4))
            column += 4 - column % 4
            continue
        if char == ">":
            starts.append(column + (2 if line[k + 1 : k + 2] in (" ", "\t") else 1))
            origin = starts[-3]
        elif char != " ":
            origin = starts[-2]
        if char != " ":
            marker_end = column + 1 if char in ">-+*.)" else -1
        parts.append(char)
        column += 1
    return "".join(parts) + line[end:]


def without_quote_markers(text: str) -> str:
    """Return ``text`` without the quote markers at its start: each ">",
    the spaces and tabs before it, and one space after it. The function
    reads them with a character class (see line_start_end()).
    """
    start = QUOTE_START_RE.match(text)
    end = text.rfind(">", 0, start.end() if start else 0) + 1
    if not end:
        return text
    if text[end : end + 1] == " ":
        end += 1
    return text[end:]


def quote_text(line: str) -> str:
    """Return the text of ``line`` after its quote markers, each with up to
    3 spaces before it and one space after it, as the parsers read them. A
    ">" after more spaces is text. For a line with a tab, or with no such
    marker, return the text of without_quote_markers().
    """
    markers = QUOTE_MARKERS_RE.match(line)
    return line[markers.end() :] if markers and "\t" not in line else without_quote_markers(line)


def tab_column(text: str, column: int) -> int:
    """Return the column after ``text`` when ``text`` starts at ``column``,
    with tab stops of 4 columns. ``text`` holds no line end.
    """
    for char in text:
        column = column + 4 - column % 4 if char == "\t" else column + 1
    return column


def indent_columns(line: str) -> int:
    """Return the width of the indent of ``line``, with tab stops of 4 columns."""
    return len(indent_of(line).expandtabs(4))


def is_underline(line: str, block: int) -> bool:
    """True if ``line`` can be a setext underline below a paragraph whose
    block starts at column ``block``: a line of "=" or "-" with less than 4
    columns of indent past the block. A line with more indent is text of the
    paragraph. When the block is unknown, ``block`` is -1, and any line of
    "=" or "-" counts. Only spaces and tabs can be around the "=" or "-": a
    line such as "-" and a vertical tab is a list item or text.
    """
    return bool(UNDERLINE_RE.match(line.strip(" \t"))) and not (block >= 0 and indent_columns(line) >= block + 4)


def keeps_line_ends(parts: list[str], indent: int, outer: Iterable[int] = ()) -> bool:
    """True if joining the lines ``parts`` with one space would change text.

    That is so in four cases:

    - A code span crosses a line end that has a space or a tab next to it.
      Those spaces are text of the code span. Or a backslash is in front of
      the line end: the script wraps the lines on each side of such a line
      end apart (see ``wrap_block``), but in a code span the backslash is
      text, and the line end is a space. Indent of ``indent`` columns
      on the next line is not text: ``indent`` is the first column of the
      list item that holds the lines, or 0. A line with less indent is a
      lazy continuation line, and GitHub keeps its indent in the code span.
      An indent of 0 is no text either, and neither is an indent of the
      first column of a list item in ``outer`` left of ``indent``: that
      item holds the line and takes the indent.
    - A quoted attribute value of an HTML tag crosses a line end.
    - The lines open a code span or an HTML tag and do not close it, or they
      close one that they do not open. The rest of it is in another block,
      for example below a "Key: value" line.
    - HTML or a URL that starts in no code span holds a backtick (see
      ``html_holds_backtick`` and ``url_holds_backtick``), or a link target
      does (see ``first_backtick_target``).
    """
    text = "\n".join(parts)
    taken = {0, indent} | {column for column in outer if column < indent}
    spans = inline_spans(text)
    if first_backtick_target(text, spans) >= 0:
        return True
    if html_holds_backtick(text, spans) or url_holds_backtick(text, spans):
        return True
    for first, last, _ in spans:
        # Each line end, with the spaces and tabs after it. The spaces and
        # tabs in front of it are those that the line end above did not
        # take. A search for "[ \t]*\n" would start again at each space of
        # a long run of spaces, which takes quadratic time.
        body, end = text[first:last], 0
        for line_end in LINE_END_RE.finditer(body):
            start = line_end.start()
            if (start > end and body[start - 1] in " \t\\") or len(line_end.group(1).expandtabs(4)) not in taken:
                return True
            end = line_end.end()
    if any(
        "\n" in tag.group(0) and "\n" in "".join(re.findall(r""""[^"]*"|'[^']*'""", tag.group(0)))
        for tag in TAG_RE.finditer(text)
    ):
        return True
    outside, at = [], 0
    for first, last, _ in spans:
        outside.append(text[at:first])
        at = last
    outside.append(text[at:])
    rest = TAG_RE.sub("", "".join(outside))
    return bool(re.search(r"""(?<!\\)(?:\\\\)*`|</?[A-Za-z]|["']\s*/?>""", rest))


def code_span_ends(text: str, spans: list[tuple[int, int, re.Match[str] | None]]) -> Callable[[int], int]:
    """Return a function that gives the end of the code span of ``spans``
    that holds a position after its start, or -1 if no code span holds it.

    ``spans`` are the spans of inline_spans() in ``text``, from left to
    right. The parsers read text from left to right, so HTML or a URL that
    starts in a code span is text of the code span for them too, where the
    script reads the same code spans up to that point. The positions of the
    calls must not go down, so the calls take linear time together.
    """
    index = 0

    def end_of(position: int) -> int:
        nonlocal index
        while index < len(spans) and spans[index][1] <= position:
            index += 1
        if index < len(spans) and spans[index][0] < position:
            return spans[index][1]
        return -1

    return end_of


def html_holds_backtick(text: str, spans: list[tuple[int, int, re.Match[str] | None]]) -> bool:
    """True if a backtick can be in inline HTML or in an autolink that
    starts in no code span of ``spans`` (see code_span_ends()).

    The parsers read such a backtick as text of the HTML or as the start or
    the end of a code span, as their HTML rules decide: a tag that starts
    first holds its backticks, as in '<i a="`"> `a`', but '<i a=`>' is no
    tag, since an attribute value with no quotes holds no backtick. The two
    parsers also follow these rules in a different way for some comments.
    The script does not model these rules, so where a backtick can be in
    such text, it cannot tell which code spans the parsers read, and the
    lines stay.

    The function reads more text as HTML than the parsers do, so that it
    misses none: from each "<" on, as a tag with quoted attribute values
    and as an autolink (see HTML_SCAN_RES), from each start of a
    declaration to the next ">", and from each start of a comment, a
    processing instruction, or a CDATA section to the first end after its
    opener that it cannot hold, or else to the last end (see
    HTML_MARKERS). The parsers end such HTML there or before, as "<!-->",
    or read no HTML there. Each search for a quoted value or for the end
    of a tag stops at the next quote of its kind, "<", or ">", and the
    searches for the next end and the next backtick after a start only
    move forward, so the function takes linear time.
    """
    if "`" not in text:
        return False
    for start, end, stop_re in HTML_MARKERS:
        end_of = code_span_ends(text, spans)
        last = text.rfind(end)
        close = tick = -1
        first = text.find(start)
        while first >= 0:
            if end_of(first) < 0:
                if close < first + len(start):
                    # With no end that the HTML cannot hold, it can end at
                    # the last end.
                    stop = stop_re.search(text, first + len(start))
                    close = last if stop is None else stop.start()
                if tick < first:
                    tick = text.find("`", first)
                    tick = len(text) if tick < 0 else tick
                if close < first + len(start) or tick == len(text):
                    break
                if tick < close:
                    return True
            first = text.find(start, first + 1)
    for pattern in HTML_SCAN_RES:
        end_of = code_span_ends(text, spans)
        if any("`" in found.group(1) and end_of(found.start()) < 0 for found in pattern.finditer(text)):
            return True
    end_of = code_span_ends(text, spans)
    close = tick = -1
    for declaration in DECLARATION_START_RE.finditer(text):
        if end_of(declaration.start()) >= 0:
            continue
        if close < declaration.start():
            close = text.find(">", declaration.start())
        if tick < declaration.start():
            tick = text.find("`", declaration.start())
        if close < 0 or tick < 0:
            break
        if tick < close:
            return True
    return False


def url_holds_backtick(text: str, spans: list[tuple[int, int, re.Match[str] | None]]) -> bool:
    """True if a URL that cmark-gfm makes a link of (see URL_START_RE) holds
    a backtick, and starts in no code span of ``spans`` (see
    code_span_ends()).

    Such a backtick is text of the link for cmark-gfm, as in
    "https://example.com/` `a`", but the script can read it as the start or
    the end of a code span. The text of a URL ends at the first backtick
    (see URL_STOP_RE), so a URL that starts in a code span ends in it and
    hides no start of a URL after the code span.

    A URL that is the destination of an inline link does not count (see
    URL_LINK_RE): the parsers read it as the destination, so cmark-gfm
    makes no link of the text from it on. An example is
    "[a](https://example.com/)", a no-break space, and "`c`": a no-break
    space ends no URL, and without the link the URL would hold the
    backtick. A URL that starts after the ")" of the link counts again. But
    when the text of a URL that counts holds the "[" of the link, cmark-gfm
    can read the "[" as text of that URL and so read no link, as in
    "www.example.com/[a b](https://example.com/)" in front of the no-break
    space, so the destination counts too.

    The search for the end of a URL only moves forward, so the function
    takes linear time.
    """
    end_of = code_span_ends(text, spans)
    # The start of each URL that is the destination of a link, with the
    # offsets of the "[" and of the end of the link.
    links = {link.start("url"): link.span() for link in URL_LINK_RE.finditer(text)}
    link_end = 0  # the end of the last link whose destination does not count
    stop = -1  # the end of the text of the last URL that counts
    for url in URL_START_RE.finditer(text):
        start = url.start()
        if start < link_end:
            continue
        opener, close = links.get(start, (-1, 0))
        if opener >= max(stop, 0):
            link_end = close
            continue
        if stop < start:
            found = URL_STOP_RE.search(text, start)
            stop = found.start() if found else len(text)
        if text[stop : stop + 1] == "`" and end_of(start) < 0:
            return True
    return False


def first_backtick_target(text: str, spans: list[tuple[int, int, re.Match[str] | None]]) -> int:
    """Return the start of the first destination or title of a link, or
    label of a full reference link, that holds a "`" (see LINK_TARGET_RE,
    LINK_LABEL_RE, and github_links(), since GitHub can read a longer title
    and a destination with a "(" that no ")" closes) and starts in no code
    span of ``spans`` (see code_span_ends()), or -1 if there is none.

    The parsers read such a target as raw text when it is a link, so its
    "`" opens no code span, as in "[x](`) `a  b`", and as in
    "[x][`] `a  b`" with a definition "[`]: /v". But "](" is not a link in
    "\\[x](`)", and a label is not one when no definition has it, and then
    the "`" can open a code span. The script cannot tell these apart, and a
    text can mix them, so from such a target on it cannot tell which code
    spans the parsers read. Before it, the parsers read the code spans that
    the script reads. A target that starts in a code span is text of the
    code span, as in "`[x](u`)`".
    """
    first = len(text)
    for pattern in (LINK_TARGET_RE, LINK_LABEL_RE):
        end_of = code_span_ends(text, spans)
        position = 0
        # A match that does not count can hide one that starts in it, as
        # "](`)" in "`](u`[x](`))", so the search goes on from the next
        # character. A title ends at the next quote of its kind, a label at
        # the next bracket, and a destination holds parentheses only up to
        # 32 deep, so the matches overlap only so far, and the search takes
        # linear time.
        while (match := pattern.search(text, position)) and match.start() < first:
            if "`" in match.group(0) and end_of(match.start()) < 0:
                first = match.start()
                break
            position = match.start() + 1
    # Links can share a title, and a link whose "]" is in a code span can
    # come before one whose "]" is not, as in '`](u`[x](u "a\\"`")', so
    # each link counts. Each title is read for a "`" once. The destinations
    # start in order, so the search for the next "`" goes only forward.
    end_of = code_span_ends(text, spans)
    ticks: dict[int, bool] = {}
    tick = -1  # the first "`" from the start of the last destination on
    for link, start, end, title in github_links(text):
        if link >= first:
            break
        if tick < start:
            tick = text.find("`", start)
            tick = len(text) if tick < 0 else tick
        holds = tick < end
        if title is not None:
            if title[0] not in ticks:
                ticks[title[0]] = "`" in text[title[0] : title[1]]
            holds = holds or ticks[title[0]]
        if holds and end_of(link) < 0:
            first = link
            break
    return first if first < len(text) else -1


def inline_spans(text: str, other: re.Pattern[str] | None = None) -> list[tuple[int, int, re.Match[str] | None]]:
    """Return the code spans in ``text`` and the matches of ``other`` that
    no code span holds, from left to right, as (start, end, match), where
    ``match`` is None for a code span.

    A code span starts at a run of backticks and ends at the next run of as
    many backticks. It can cross a line end. A backslash escapes the
    character after it, so after an odd number of backslashes the first
    backtick of the run is text, and the rest of the run can start a code
    span, as in "\\``a`". After an even number, as in "\\\\`a`", the
    whole run can. Of a code span and a match of ``other`` that overlap,
    the one that starts first counts, as the parsers read them.

    A regex that reads code spans searches the rest of the text from each
    run that no later run of as many backticks ends, and with many runs of
    distinct lengths, as in "`x``x```x", that takes more than linear time.
    So the function finds the end of each code span with a forward index
    into the starts of the runs of each length, as raw_code_spans() does,
    and reads ``text`` in linear time, apart from the time that ``other``
    takes.
    """

    def next_match(at: int) -> re.Match[str] | None:
        return other.search(text, at) if other else None

    runs = [(run.start(), run.end()) for run in re.finditer("`+", text)]
    starts: dict[int, list[int]] = {}  # the starts of the runs of each length
    for start, end in runs:
        starts.setdefault(end - start, []).append(start)
    # For each length, the index in ``starts`` of the first run that can end
    # a code span from the last run that the loop read on.
    cursors: dict[int, int] = {}
    found: list[tuple[int, int, re.Match[str] | None]] = []
    position = k = 0  # the end of the last span, and the index of the next run
    match = next_match(0)
    while True:
        span: tuple[int, int] | None = None
        while k < len(runs) and not (match and runs[k][0] > match.start()):
            start, end = runs[k]
            k += 1
            if start < position:
                continue
            escape = start
            while escape > 0 and text[escape - 1] == "\\":
                escape -= 1
            start += (start - escape) % 2
            size = end - start
            ends = starts.get(size, [])
            index = cursors.get(size, 0)
            while index < len(ends) and ends[index] <= start:
                index += 1
            cursors[size] = index
            if index < len(ends):
                span = (start, ends[index] + size)
                break
        if span:
            found.append((span[0], span[1], None))
            position = span[1]
            if match and match.start() < position:
                match = next_match(position)
        elif match:
            found.append((match.start(), match.end(), match))
            position = match.end()
            match = next_match(position)
        else:
            return found


def word_spans(text: str) -> list[tuple[int, int]]:
    """Return the start and the end of each word in ``text``.

    A word is a run of characters other than a space or a tab. A code span
    (see inline_spans()) and each part of WORD_PART_RE count as one
    character even when they contain spaces. Every other space character,
    such as a non-breaking space, is part of a word, so the text keeps it.
    A backtick can open a code span and a "<" an HTML tag, so a link title
    or an alt text with one is not one character; ``link_titles`` and
    ``image_alts`` find a change in such a text.
    """
    held = [(start, end) for start, end, _ in inline_spans(text, WORD_PART_RE)]
    spans: list[tuple[int, int]] = []
    start = index = 0
    for gap in re.finditer(r"[ \t]+", text):
        while index < len(held) and held[index][1] <= gap.start():
            index += 1
        if index < len(held) and held[index][0] < gap.start():
            continue  # the gap is in a span of ``held``
        if gap.start() > start:
            spans.append((start, gap.start()))
        start = gap.end()
    if len(text) > start:
        spans.append((start, len(text)))
    return spans


def link_titles(lines: list[str], indent: int = 0, outer: Iterable[int] = ()) -> list[str]:
    """Return the text of each link title in ``lines``.

    Each space and each line end in a title is text of the title, and so is
    the indent of a line in it: markdown-it keeps the indent right of the
    text column of the block, and GitHub keeps the indent of a lazy line.
    As in a code span (see ``keeps_line_ends``), an indent of 0 columns, of
    ``indent`` columns, or of the first column of a list item in ``outer``
    left of ``indent`` is no text, and the function leaves it out.
    """
    joined = "\n".join(lines)
    titles = [title.group(1) for title in LINK_TITLE_RE.finditer(joined)]
    titles += [joined[first:end] for _, first, end in github_link_titles(joined)]
    return without_taken_indents(titles, indent, outer)


def without_taken_indents(texts: list[str], indent: int, outer: Iterable[int]) -> list[str]:
    """Return each of ``texts`` without the indent of each line where it is
    no text.

    markdown-it keeps the indent right of the text column of the block, and
    GitHub keeps the indent of a lazy line. As in a code span (see
    ``keeps_line_ends``), an indent of 0 columns, of ``indent`` columns, or
    of the first column of a list item in ``outer`` left of ``indent`` is
    no text.
    """
    taken = {0, indent} | {column for column in outer if column < indent}

    def kept(line_end: re.Match[str]) -> str:
        return "\n" if len(line_end.group(1).expandtabs(4)) in taken else line_end.group(0)

    return [LINE_END_RE.sub(kept, text) for text in texts]


def without_block_indent(text: str, indent: int) -> str:
    """Return ``text`` with the indent of each line after the first that is
    at most ``indent`` columns wide removed.

    markdown-it removes up to ``indent`` columns, the indent of the block,
    from the start of each line of a paragraph, also from a lazy line with
    less indent, and keeps the rest of the indent as text.
    """

    def kept(line_end: re.Match[str]) -> str:
        return "\n" if len(line_end.group(1).expandtabs(4)) <= indent else line_end.group(0)

    return LINE_END_RE.sub(kept, text)


def after_link_space(text: str, start: int) -> int:
    """Return the offset after the spaces, tabs, and line ends at ``start``
    in ``text``, which markdown-it skips before and after a link
    destination.
    """
    while start < len(text) and text[start] in " \t\n":
        start += 1
    return start


def first_unescaped(text: str, character: str) -> int:
    """Return the offset of the first ``character`` in ``text`` that no
    backslash escapes, or -1 for none.
    """
    found = text.find(character)
    while found >= 0:
        before = found
        while before > 0 and text[before - 1] == "\\":
            before -= 1
        if (found - before) % 2 == 0:
            return found
        found = text.find(character, found + 1)
    return -1


def plain_destination_end(text: str, start: int, parens: bool = True) -> int:
    """Return the offset after the link destination that is not in angle
    brackets and starts at ``start`` in ``text``, as markdown-it reads it,
    or -1 when it reads no destination there.

    A backslash escapes each character but a space, also a line end, and a
    space or another control character ends the destination, but not NUL,
    which the parsers read as U+FFFD. With ``parens``, a ")" that closes no
    "(" of the destination ends it too, and markdown-it reads no
    destination with more than 32 open parentheses, or with an open one
    where it ends before the end of ``text``. A destination with an open
    one at the end of ``text`` counts up to there, as it can go on below
    ``text``, and so does an empty one. Without ``parens``, the destination
    starts above ``text``, where its parentheses are not known, so a ")"
    does not end it.

    Where k scans with ``parens`` read one character, the first of them
    counts the "(" of each "](" of the others as open there, and it stops
    at more than 32 open ones, so k is at most 33: the scans of each "]("
    of a text take linear time.
    """
    size = len(text)
    end = start
    level = 0
    while end < size:
        character = text[end]
        if character == "\\" and end + 1 < size:
            if text[end + 1] == " ":
                break
            end += 2
            continue
        if "\x00" < character <= " " or character == "\x7f":
            break
        if parens and character == "(":
            level += 1
            if level > 32:
                return -1
        elif parens and character == ")":
            if level == 0:
                break
            level -= 1
        end += 1
    return -1 if level and end < size else end


def plain_destinations(
    lines: list[str],
    indent: int = 0,
    above: str = "",
    state: tuple[bool, bool, bool] = (False, False, False),
    open_end: bool = True,
    lazy: bool = False,
) -> list[tuple[int, str]]:
    """Return each link destination that is not in angle brackets in
    ``lines``, as markdown-it reads it (see plain_destination_end()): the
    number of "](" up to it, and its text.

    A backslash before a line end escapes the line end there. markdown-it
    removes up to ``indent`` columns, the indent of the block, from the
    start of the next line (see ``without_block_indent``), and a space or a
    tab that is left ends the destination. So a wrap that changes whether a
    line has an indent wider than ``indent`` can change the destination.
    GitHub ends such a destination at the line end. A destination counts
    only where markdown-it can read a link: space and a ")", or space and
    the start of a title, follows it, or, with ``open_end``, the end of
    the text, where the link can go on below. As in angle_destinations(), a
    "](" counts only when no backslash escapes the "]", and only with a "["
    before it that no backslash escapes, or below a line ``above`` that is
    not blank.

    ``state`` is the link state at the end of the line above (see
    ``link_state``). With its third part, a destination is open at the
    start of the text, or can start there. Then the "[" is above the
    lines, which can be lazy text of a
    block whose indent the function does not know, so the rest of that
    destination counts with the indent of each line in it. With ``lazy``,
    the lines can be lazy text of a list item or a quote in a quote above
    them, where markdown-it can remove more than ``indent`` columns from
    each line, so a destination
    that ends at the indent after an escaped line end counts with that
    indent, also where no link follows.

    The function does not check whether the "[" starts a link or is in a
    code span, so the lines can stay where no link changes.
    """
    joined = "\n".join(lines)
    text = without_block_indent(joined, indent)

    def link_goes_on(end: int) -> bool:
        after = after_link_space(text, end)
        if after == len(text):
            return open_end
        return text[after] == ")" or (after > end and text[after] in "\"'(")

    found: list[tuple[int, str]] = []
    if state[2]:
        lead = end = len(joined) - len(joined.lstrip(" \t"))
        while True:
            while end < len(joined) and joined[end] in " \t":
                end += 1
            stop = plain_destination_end(joined, end, False)
            if stop == end or stop == len(joined) or not joined.endswith("\n", 0, stop):
                break
            end = stop
        found.append((0, joined[lead:stop]))
    opening = first_unescaped(text, "[")
    open_text = bool(above.strip(" \t"))
    count = 0
    start = text.find("](")
    while start >= 0:
        count += 1
        before = start
        while before > 0 and text[before - 1] == "\\":
            before -= 1
        first = after_link_space(text, start + 2)
        if (start - before) % 2 == 0 and (open_text or 0 <= opening < start) and not text.startswith("<", first):
            end = plain_destination_end(text, first)
            if end >= 0 and lazy and text.endswith("\n", first, end):
                stop = end
                while stop < len(text) and text[stop] in " \t":
                    stop += 1
                found.append((count, text[first:stop]))
            elif end >= 0 and link_goes_on(end):
                found.append((count, text[first:end]))
        start = text.find("](", start + 2)
    return found


def github_link_titles(text: str) -> list[tuple[int, int, int]]:
    """Return the titles of the inline links in ``text`` as GitHub reads them
    (see github_links()), each once, with the first link that has it, from
    left to right.

    Each item has the offset of the "]" before the "(" of the link, of the
    first character of the title, and of the character after the title.
    """
    found: list[tuple[int, int, int]] = []
    seen: set[int] = set()
    for link, _, _, title in github_links(text):
        if title is not None and title[0] not in seen:
            seen.add(title[0])
            found.append((link, *title))
    return found


def github_links(text: str) -> list[tuple[int, int, int, tuple[int, int] | None]]:
    """Return the inline links in ``text`` as GitHub reads them, from left
    to right.

    Each item has the offset of the "]" before the "(" of the link, of the
    first character of the destination, and of the character after the
    destination, and the offsets of the first character of the title and
    of the character after it, or None if the link has no title. GitHub
    reads a link in other ways than markdown-it (see LINK_TITLE_RE):

    - A backslash escapes only ASCII punctuation, so "u\\ " ends at the
      space.
    - A vertical tab and a form feed are space before the destination and
      before the title, but a destination that is not in angle brackets
      includes them. Such a destination ends at a space, a tab, or a line
      end, or at a ")" that closes no "(" of the destination. A "(" that no
      ")" closes is text of the destination.
    - A destination with more than 32 open parentheses is no destination.
    - In a title in quotes, each quote of that kind has a backslash right
      before it, and in a title in parentheses, each "(" and ")" does. The
      title ends at the first closing character with no backslash before
      it, or else at the last closing character: GitHub reads the longest
      title that it can.
    - Only space comes between the title and the ")" of the link.

    ``text`` can be a part of a paragraph, so a title counts up to the end
    of ``text`` when no character with no backslash before it ends it
    there, and a link with only space after its destination or its title
    counts too. The function reads each "](" on its own, so a false title
    of an outer link does not hide a link in it. It does not check the "["
    of a link, so it can return a link that GitHub does not read; then
    lines only stay as they are. The run time is linear: the text of a
    title holds no opening character of another title of the same kind,
    as that character has a space before it, and the links whose
    destinations end at the same space share the work after it.
    """
    found: list[tuple[int, int, int, tuple[int, int] | None]] = []
    size = len(text)
    # The end of the destination, and the first "(" or ")", after the last
    # offset that the function looked at, the ends of the destinations
    # that start in the text that it looked at, and the text after the
    # last end of a destination that it looked at.
    space = paren = -1
    stops: dict[int, int] = {}
    last: tuple[int, tuple[bool, tuple[int, int] | None]] = (-1, (False, None))

    def read_stops(begin: int, end: int) -> None:
        # The depth of the open parentheses before each offset. For each
        # offset, the first ")" that takes the depth below its own ends
        # the destination, or -1 if the depth goes more than 32 above its
        # own before that.
        depth = [0]
        escaped = False
        for char in text[begin:end]:
            depth.append(depth[-1] + (0 if escaped else (char == "(") - (char == ")")))
            escaped = char == "\\" and not escaped
        lower: list[int] = []
        highest = depth[:]
        for k in range(end - begin, -1, -1):
            while lower and depth[lower[-1]] >= depth[k]:
                highest[k] = max(highest[k], highest[lower.pop()])
            if k < end - begin:
                stop = begin + lower[-1] - 1 if lower else end
                stops[begin + k] = -1 if highest[k] - depth[k] > 32 else stop
            lower.append(k)

    def after_destination(end: int) -> tuple[bool, tuple[int, int] | None]:
        # Whether a link can have the destination that ends at ``end``, and
        # its title.
        found_start = GITHUB_NOT_SPACE_RE.search(text, end)
        if found_start is None or found_start.group() == ")":
            return True, None
        if found_start.start() == end or found_start.group() not in "\"'(":
            return False, None
        opening = found_start.start()
        closing = ")" if text[opening] == "(" else text[opening]
        stop = GITHUB_TITLE_STOP_RES[text[opening]].search(text, opening + 1)
        if stop is None:
            return True, (opening, size)
        if stop.group() == closing:
            last_char = stop.start()
        else:
            last_char = text.rfind(closing, opening + 1, stop.start())
            if last_char < 0:
                return False, None
        after = GITHUB_NOT_SPACE_RE.search(text, last_char + 1)
        return (True, (opening, last_char + 1)) if after is None or after.group() == ")" else (False, None)

    link = text.find("](")
    while link >= 0:
        found_start = GITHUB_NOT_SPACE_RE.search(text, link + 2)
        if found_start is None:
            break
        first = found_start.start()
        end = -1  # the end of the destination, or -1 if there is none
        if text[first] == "<":
            angle = GITHUB_ANGLE_DESTINATION_RE.match(text, first)
            end = angle.end() if angle is not None else -1
        else:
            if space < first:
                found_space = GITHUB_DESTINATION_END_RE.search(text, first)
                space = size if found_space is None else found_space.start()
            if paren < first:
                found_paren = GITHUB_PAREN_RE.search(text, first)
                paren = size if found_paren is None else found_paren.start()
            if paren < space and first not in stops:
                read_stops(first, space)
            if paren < space and 0 <= stops[first] < space:
                # A ")" ends the destination and the link.
                found.append((link, first, stops[first], None))
            elif paren >= space or stops[first] == space:
                end = space
        if end >= 0:
            if last[0] != end:
                last = (end, after_destination(end))
            if last[1][0]:
                found.append((link, first, end, last[1][1]))
        link = text.find("](", link + 2)
    return found


def image_alt_spans(text: str) -> list[tuple[int, int]]:
    """Return the start and the end in ``text`` of the alt text of each image.

    In an alt text, markdown-it reads a code span, an HTML tag, an autolink,
    and a link as one token, so a bracket in one does not end the alt text.
    IMAGE_ALT_RE does not read them. So when the alt text that it reads has
    a backtick, a "<", or a link (see ALT_TOKEN_RE), or when it reads no alt
    text after a "![", the alt text of that image goes from the "![" to the
    end of ``text``.
    """
    spans: list[tuple[int, int]] = []
    start = text.find("![")
    while start >= 0:
        alt = IMAGE_ALT_RE.match(text, start)
        if alt is None or ALT_TOKEN_RE.search(alt.group(1)):
            return spans + [(start, len(text))]
        spans.append(alt.span(1))
        start = text.find("![", alt.end())
    return spans


def link_state(state: tuple[bool, bool, bool], line: str) -> tuple[bool, bool, bool]:
    """Return the link state at the end of ``line``, from ``state``, the
    link state at the end of the line above it.

    The state has three parts. The first tells whether a link destination in
    angle brackets can be open at the end of the line and go on in the next
    line: the line ends with a backslash that escapes the line end, and
    past its quote markers it holds a "<" with no ">" after it, or it holds
    neither and the first part is True for the line above. A "<" or a ">"
    that a backslash escapes does not count. The second part tells whether
    a destination can start at the start of the next line: the line ends
    with a "](" that no backslash escapes and space, or it holds only
    space, quote markers, and a vertical tab or a form feed, which GitHub
    reads as space after a "](", and the second part is True for the line
    above. See angle_destinations(). The third part tells whether a link
    destination that is not in angle brackets can be open at the end of
    the line, or start at the start of the next line, as markdown-it reads
    it: the line ends with a "](" that no backslash escapes and spaces or
    tabs, or it ends with a backslash that escapes the line end, and a
    destination after a "](" in it that no backslash escapes, or the rest
    of a destination for which the third part is True for the line above,
    reaches that backslash (see plain_destination_end()). See
    plain_destinations().
    """
    open_now, start_now, plain_now = state
    past_markers = line.lstrip(" \t>")
    plain = ESCAPED_CHARACTER_RE.sub("", past_markers)
    if not ends_with_backslash(line):
        open_now = False
    elif plain.rfind("<") > plain.rfind(">"):
        open_now = True
    elif ">" in plain:
        open_now = False
    end = past_markers.rstrip(" \t\v\f")
    if end.endswith("]("):
        start_now = (len(end) - 2 - len(end[:-2].rstrip("\\"))) % 2 == 0
    elif end or not ("\v" in past_markers or "\f" in past_markers):
        start_now = False
    size = len(past_markers)
    escaped_end = ends_with_backslash(line)
    plain_now = escaped_end and plain_now and plain_destination_end(past_markers, 0, False) == size
    opening = past_markers.find("](") if escaped_end else -1
    while opening >= 0 and not plain_now:
        first = after_link_space(past_markers, opening + 2)
        before = opening
        while before > 0 and past_markers[before - 1] == "\\":
            before -= 1
        escaped = (opening - before) % 2
        plain_now = (
            not escaped
            and not past_markers.startswith("<", first)
            and plain_destination_end(past_markers, first) == size
        )
        opening = past_markers.find("](", opening + 2)
    tail = past_markers.rstrip(" \t")
    if not plain_now and tail.endswith("]("):
        before = len(tail) - 2
        while before > 0 and tail[before - 1] == "\\":
            before -= 1
        plain_now = (len(tail) - 2 - before) % 2 == 0
    return open_now, start_now, plain_now


def angle_destinations(
    lines: list[str],
    above: str = "",
    indent: int = 0,
    outer: Iterable[int] = (),
    open_end: bool = True,
    state: tuple[bool, bool, bool] = (False, False, False),
) -> list[tuple[int, str]]:
    """Return each link destination in angle brackets in ``lines`` (see
    ANGLE_DESTINATION_RE): the number of "](" before it, and its text.

    A line end that no backslash escapes makes the brackets no destination,
    and a joined line end can make them one, so the list changes when a
    wrap moves a line end into or out of a destination. ``above`` is the
    line directly above the lines, or "". A "](" counts only when no
    backslash escapes the "]", and only with a "[" before it in the text
    that no backslash escapes, or below a line that is not blank: the "["
    can be there, as in a quote above lazy text. ``state`` is the link
    state at the end of the line above (see ``link_state``). With its first
    part, a destination can go on in the text, so its rest up to the ">"
    counts. With its second part, angle brackets at the start of the text
    count. A destination with no ">" up
    to the end of the text, or with only space after the ">" there, counts
    only with ``open_end``: its link can go on below the text. This holds
    for the rest of a destination from above too, and a line end that no
    backslash escapes or a "<" before its ">" makes that rest no
    destination. Without ``open_end``, a blank line is below. The indent of
    a line
    counts where it is text (see ``without_taken_indents``). The function
    does not check whether the "[" starts a link or is in a code span, so
    the lines can stay where no link changes.
    """
    text = without_taken_indents(["\n".join(lines)], indent, outer)[0]
    open_above = bool(above.strip(" \t"))
    in_destination, at_start = state[0], state[1]
    found: list[tuple[int, str]] = []
    if in_destination:
        rest = ANGLE_DESTINATION_REST_RE.match(text)
        end = rest.end() if rest else 0
        closed = text.endswith(">", 0, end) and (end - 1 - len(text[: end - 1].rstrip("\\"))) % 2 == 0
        if (closed or end == len(text)) and (open_end or not SPACE_TO_END_RE.match(text, end)):
            found.append((-1, text[:end]))
    opening = first_unescaped(text, "[")
    count = start = 0
    for match in ANGLE_DESTINATION_RE.finditer(text):
        count += text.count("](", start, match.start())
        start = match.start()
        if text.startswith("](", start):
            before = start
            while before > 0 and text[before - 1] == "\\":
                before -= 1
            if (start - before) % 2 or not (open_above or 0 <= opening < start):
                continue
        elif not at_start:
            continue
        if open_end or not SPACE_TO_END_RE.match(text, match.end()):
            found.append((count, match.group(1)))
    return found


def image_alts(lines: list[str]) -> list[str]:
    """Return the alt text of each image in ``lines`` (see image_alt_spans()).

    Each space and each line end in an alt text is text of it. The indent
    of a line is not.
    """
    text = "\n".join(line.lstrip(" \t") for line in lines)
    return [text[start:end] for start, end in image_alt_spans(text)]


def open_raw_code(text: str, literal: bool) -> dict[str, list[int]]:
    """Return, for "code" and "pre", the offset in ``text`` of each start tag
    of such an element in HTML that can end below ``text``, the text of one
    paragraph, in order.

    The tests compare the text of the HTML from "<code>" to the next
    "</code>", and from "<pre>" to the next "</pre>", so only these tags
    count. A start tag in the element is its text. An end tag ends the
    element. So does a code span, which the parsers show in "code" tags, for
    a "code" element. A start tag in a code span is text. A code span can
    hold an end tag, so a "pre" element counts as open at a backtick.
    Before an end tag, a "](", a "![", a "]:", or a "][" can start text that
    the HTML shows in no tag (see RAW_CODE_SCAN_RE), so each element counts
    as open there. So does each element at another HTML tag that holds such
    text, a backtick, or a backslash, which the parsers can read as no tag.

    A code span ends at the next run of as many backticks. cmark-gfm reads
    no code span with more than MAX_CODE_SPAN_TICKS backticks in a row, so
    the function reads none either. The function finds the end of each code
    span with a forward index into the starts of the runs of backticks of
    each length, so it reads ``text`` in linear time.

    The parsers can read no code span where the function finds one, and
    then they can pair the backticks after it in another way: in an HTML
    block, in a comment, in a link destination or title, in a URL that
    cmark-gfm makes a link of, in a reference definition, and in a table,
    where a "|" ends a code span. A code span that crosses a line end can
    cross the end of a heading or of another block too (see
    RAW_CODE_BREAK_RE), such as an HTML block that can start below a
    paragraph (see markdown_it_html_start()). So with ``literal``, and from
    the start of a code span with a "|" or over such a line end, the start
    of a comment (see RAW_CODE_SCAN_RE), a link destination or title that
    can hold a backtick (see tick_targets()), a link label after a "]["
    that holds a backtick, a URL that holds a backtick or a backslash, or
    such an HTML tag on, the function reads no code span.
    Each tag counts, each run of backticks counts as a place where a "pre"
    element can go on, and a start tag after a backslash counts too, as in
    an HTML block.
    """
    opens: dict[str, list[int]] = {"code": [], "pre": []}
    waiting: dict[str, int] = {}
    held = tick_targets(text) if not literal and "](" in text and "`" in text else set()
    runs: dict[int, list[int]] = {}  # the starts of the runs of backticks of each length
    for run in re.finditer("`+", text):
        runs.setdefault(run.end() - run.start(), []).append(run.start())
    # For each length, the index in ``runs`` of the first run that can end a
    # code span from the scan position on.
    cursors: dict[int, int] = {}
    table = bool(RAW_CODE_DELIMITER_RE.search(text)) if runs else False
    url_end = -1  # where the text of the last URL ends (see RAW_CODE_AUTOLINK_END_RE)
    # The end of the next link label and the next backtick, from the last
    # "][" on. They only move forward, so the function stays linear.
    label_end = label_tick = -1

    def give_up(*names: str) -> None:
        for name in names:
            if name in waiting:
                opens[name].append(waiting.pop(name))

    def read_tags(found: str, offset: int, ends: bool) -> None:
        for tag in RAW_CODE_TAG_RE.finditer(found):
            if not tag.group(1):
                waiting.setdefault(tag.group(2), offset + tag.start())
            elif ends:
                waiting.pop(tag.group(2), None)

    def depth(at: int) -> int:
        # The number of ">" at the start of the line at ``at``, or -1 when a
        # tab is among them.
        found = QUOTE_START_RE.match(text, at)
        markers = found.group(0) if found else ""
        return -1 if "\t" in markers else markers.count(">")

    def is_break(found: re.Match[str]) -> bool:
        # A line with no more quote markers than the line above, and with
        # text after them, goes on with the paragraph of that line: in the
        # same quote, or as a lazy line. A line with only quote markers can
        # end the paragraph.
        if found.group(0)[-1:] != ">":
            return True
        below = depth(found.start() + 1)
        above = depth(text.rfind("\n", 0, found.start()) + 1)
        line_end = text.find("\n", found.end())
        rest = text[found.end() : len(text) if line_end < 0 else line_end]
        return below < 0 or above < 0 or below > above or not rest.strip(" \t>")

    def is_cut(span: str, start: int) -> bool:
        # True if a table cell or another block can end the code span
        # ``span`` at ``start``, so that the parsers read no code span.
        if "|" in span:
            return True
        if "\n" not in span:
            return False
        if table or any(map(is_break, RAW_CODE_BREAK_RE.finditer(text, start, start + len(span)))):
            return True
        if RAW_CODE_HEADING_RE.match(text, text.rfind("\n", 0, start) + 1):
            return True
        rows = (line.lstrip(" \t") for line in span.split("\n")[1:])
        return any(row[:1] == "<" and (markdown_it_html_start(row) or GITHUB_HTML[0].match(row)) for row in rows)

    position = 0
    while True:
        token = RAW_CODE_SCAN_RE.search(text, position)
        if token is None:
            break
        found = token.group(0)
        position = token.end()
        if token.group("ticks"):
            give_up("pre")
            if literal:
                continue
            size = len(found)
            # After an escaped backtick, the run is shorter than the run in
            # ``runs``.
            ends = runs.get(size, []) if size <= MAX_CODE_SPAN_TICKS else []
            closer = cursors.get(size, 0)
            while closer < len(ends) and ends[closer] < position:
                closer += 1
            cursors[size] = closer
            if closer == len(ends):
                continue
            if is_cut(text[token.start() : ends[closer] + size], token.start()):
                literal = True
                continue
            position = ends[closer] + size
            waiting.pop("code", None)
        elif token.group("autolink"):
            if position > url_end:
                stop = RAW_CODE_AUTOLINK_END_RE.search(text, position)
                url_end = stop.start() if stop else len(text)
            literal = literal or text[url_end : url_end + 1] in ("`", "\\")
        elif token.group("escaped"):
            # In an HTML block, a backslash escapes nothing.
            if literal:
                read_tags(found, token.start(), False)
        elif token.group("exact"):
            read_tags(found, token.start(), True)
        elif token.group("tag"):
            if any(mark in found for mark in ("`", "](", "![", "]:", "][", "\\")):
                literal = True
                give_up("code", "pre")
                read_tags(found, token.start(), False)
                give_up("code", "pre")
            else:
                read_tags(found, token.start(), True)
        elif token.group("hidden"):
            give_up("code", "pre")
            literal = literal or token.start() in held
            if found == "][" and not literal:
                # The parsers read the link label after a "][" up to the
                # next "]" that no backslash escapes, also over a backtick.
                if label_end < position:
                    close = RAW_CODE_LABEL_END_RE.search(text, position)
                    label_end = close.end() if close else len(text)
                if label_tick < position:
                    label_tick = text.find("`", position)
                    label_tick = len(text) if label_tick < 0 else label_tick
                literal = label_tick < label_end
        elif token.group("markup"):
            literal = True
    give_up("code", "pre")
    return opens


def tick_targets(text: str) -> set[int]:
    """Return the offset of each "](" in ``text`` after which a link
    destination or title can hold a backtick.

    The function reads a destination up to the first space, tab, or line
    end, or up to the first ")" when no "(" is before it, or in angle
    brackets up to the first ">", and a title
    after it and after spaces, tabs, line ends, vertical tabs, and form
    feeds, up to the first quote or ")" that ends it. A space, a tab, a
    line end, a quote, a ")", or a ">" after a backslash ends nothing,
    unless a backslash escapes that backslash: markdown-it reads a
    backslash before a tab or a line end as an escape, and both parsers do
    in angle brackets. The parsers end a destination and a title there or
    before, so the function can find more such "](" than they read.
    """
    n = len(text)

    def next_of(pattern: str) -> list[int]:
        # The first offset at or after each offset where ``pattern`` ends.
        found = [n] * (n + 1)
        ends = [match.end() - 1 for match in re.finditer(pattern, text)]
        for k in range(n - 1, -1, -1):
            found[k] = ends.pop() if ends and ends[-1] == k else found[k + 1]
        return found

    unescaped = r"(?<!\\)(?:\\\\)*"
    # cmark-gfm also reads a vertical tab and a form feed as space before a
    # title.
    ticks, solids = next_of("`"), next_of("[^ \t\n\v\f]")
    # The ends of a destination in each parser: cmark-gfm ends it at a space
    # after a backslash too.
    space_sets = (next_of("[ \t\n]"), next_of(unescaped + "[ \t\n]"))
    closers = {mark: next_of(unescaped + re.escape(mark)) for mark in "\"')>("}
    held: set[int] = set()
    for link in re.finditer(r"\]\(", text):
        start = solids[link.end()]
        if start < n and text[start] == "<":
            # The parsers read no angle destination over a line end that
            # no backslash escapes, but the function reads such a line end
            # as a space, so that a new wrap of the text gives the same
            # result.
            if closers[">"][start] == n:
                continue
            stops = [closers[">"][start] + 1]
        else:
            stops = [spaces[start] for spaces in space_sets]
            stops = [
                min(stop, closers[")"][start]) if closers[")"][start] < closers["("][start] else stop for stop in stops
            ]
        end = 0
        for stop in stops:
            title = solids[stop] if stop < n else n
            if title < n and text[title] in "\"'(":
                stop = max(stop, closers[")" if text[title] == "(" else text[title]][title + 1] + 1)
            end = max(end, stop)
        if ticks[link.start()] < end:
            held.add(link.start())
    return held


def html_block_lines(lines: list[str]) -> list[bool]:
    """Return, for each line, True if the line can be text of an HTML block.

    An HTML block starts at a line whose text, after the markers of its
    containers, starts with a tag of type 6 or 7 in CommonMark (see
    html_block_starts()), and a blank line ends it. A comment, a processing
    instruction, a CDATA section, a declaration, or a pre, script, style, or
    textarea element starts one too, which goes on up to the text that ends
    it, also over blank lines. The function reads each such line as the
    start of a block of each kind that the line can start, also where the
    parsers read no block, so it can find more lines than the parsers.
    """
    marked: list[bool] = []
    inside = False  # in a block that a blank line ends
    waiting: set[int] = set()  # the indexes in HTML_BLOCK_ENDS of open blocks
    for line in lines:
        if not waiting and not line.strip(" \t"):
            inside = False
        start = HTML_LINE_RE.match(line)
        text = line[start.end() - 1 :] if start else ""
        matches = [(kind, opener.match(text, 1)) for kind, (opener, _) in enumerate(HTML_BLOCK_ENDS)]
        heads = [(kind, head.end()) for kind, head in matches if head]
        starts = bool(heads) or (start is not None and html_block_starts(text, False, False)[1])
        marked.append(inside or bool(waiting) or starts)
        waiting = {kind for kind in waiting if not HTML_BLOCK_ENDS[kind][1].search(line)}
        if starts:
            # A line where one parser starts a block of type 1 to 5 starts no
            # block that a blank line ends in either parser.
            inside = inside or not heads
            waiting.update(kind for kind, end in heads if not HTML_BLOCK_ENDS[kind][1].search(text, end))
    return marked


def raw_code_reach(lines: list[str], open_elements: dict[str, set[int]]) -> list[int]:
    """Return, for each index k from 0 to len(lines), the number of lines
    above line k that can be text of a "code" or a "pre" element in HTML
    that starts on a line above them.

    ``open_elements`` holds, for each name, the index of each line with a
    start tag of such an element that can end below its paragraph (see
    inside_spans()). In the HTML of the parsers, the element goes on up to
    the next end tag with its name, which a code span (for "code"), a code
    block, or an end tag in a block below can give. The text of the blocks
    between is text of the element, where each space and each line end
    counts. So the lines from the line below the start tag to the first
    line where an end tag surely ends the element count, or else to the
    last line that can end it (see RAW_CODE_CLOSER_RES and
    RAW_CODE_BLOCK_RE).

    An end tag surely ends the element when no backslash escapes it, when
    it is in no code block, and when no text above it in its lines between
    blank lines starts a link destination or title, an alt text, or a link
    label (see RAW_CODE_HIDE_RE), and none of these lines holds a "]:" that
    can start a reference definition. An end tag of a "pre" element must
    also be in no code span: the line holds no backtick, and no code span
    can start above it and end below it in these lines.
    """
    n = len(lines)
    change = [0] * (n + 1)
    blank = [bool(RAW_CODE_BLANK_RE.fullmatch(line)) for line in lines] if any(open_elements.values()) else []
    for name, firsts in open_elements.items():
        if not firsts:
            continue
        # The lines between blank lines (see RAW_CODE_BLANK_RE), a run, as
        # their first line, the first and the last line in them with a
        # backtick, and whether one of them holds a "]:".
        runs: list[tuple[int, int, int, bool]] = []
        for k, line in enumerate(lines):
            if blank[k]:
                continue
            if not runs or blank[k - 1]:
                runs.append((k, n, -1, False))
            first, low, high, ref = runs[-1]
            tick = "`" in line
            runs[-1] = (first, min(low, k) if tick else low, k if tick else high, ref or "]:" in line)
        sure = [n] * (n + 1)  # the first line at or below each line with a sure end tag
        run = -1
        hidden = False
        for k, line in enumerate(lines):
            if blank[k]:
                continue
            if run + 1 < len(runs) and runs[run + 1][0] == k:
                run += 1
                hidden = False
            _, low, high, ref = runs[run]
            hidden = hidden or bool(RAW_CODE_HIDE_RE.search(line))
            if (
                not hidden
                and not ref
                and RAW_CODE_END_RES[name].search(line)
                and not RAW_CODE_BLOCK_RE.match(line)
                and (name == "code" or not ("`" in line or low < k < high))
            ):
                sure[k] = k
        for k in range(n - 1, -1, -1):
            sure[k] = min(sure[k], sure[k + 1])
        last = max(
            (
                k + 1
                for k, line in enumerate(lines)
                if RAW_CODE_CLOSER_RES[name].search(line) or RAW_CODE_BLOCK_RE.match(line)
            ),
            default=0,
        )
        for first in firsts:
            end = sure[first + 1] + 1 if sure[first + 1] < n else last
            if end > first + 1:
                change[first + 1] += 1
                change[end] -= 1
    reach = [0]
    count = 0
    for k in range(n):
        count += change[k]
        reach.append(reach[-1] + (count > 0))
    return reach


def raw_code_spans(text: str) -> list[tuple[int, int]]:
    """Return the start and the end in ``text`` of each "code" or "pre"
    element in HTML, from its start tag to its end tag.

    RAW_CODE_RE does not read every element, for example one that holds
    another HTML tag. When it reads no element at a start tag, the element
    goes from its start tag to the end of ``text``. A start tag in a code
    span is text, but the script can read a code span where markdown-it
    reads none, for example from a backtick in a link destination. So a
    start tag in a code span counts too.
    """
    spans: list[tuple[int, int]] = []
    tag = RAW_CODE_START_RE.search(text)
    while tag is not None:
        element = RAW_CODE_RE.match(text, tag.start())
        if element is None:
            return spans + [(tag.start(), len(text))]
        spans.append(element.span())
        tag = RAW_CODE_START_RE.search(text, element.end())
    return spans


def raw_code_texts(lines: list[str]) -> list[str]:
    """Return the text of each "code" or "pre" element in HTML in ``lines``,
    with its tags (see raw_code_spans()).

    Each space and each line end in an element is text of it. The indent of
    a line is not.
    """
    text = "\n".join(line.lstrip(" \t") for line in lines)
    return [text[start:end] for start, end in raw_code_spans(text)]


def top_fences(lines: list[str], marked: list[bool], first: int) -> tuple[set[int], set[str | None]]:
    """Read ``lines`` from the line ``first`` on as lines at the top level
    of a document. Return the index of each line that both parsers read as
    text of a fenced code block at the top level: the lines from an opening
    fence to the line above its closing fence, or to the last line. And
    return the fences that can be open at the top level below the last line
    that the function read, with None for no fence.

    A line at column 0 that is not lazy text, as a fence is not, ends each
    list item, quote, and paragraph above it. So both parsers read such a
    fence as a block at the top level, unless it is text of a fenced code
    block above it or of an HTML block. A fence with 1 to 3 spaces of
    indent is such a block too when no line above it can start a list item
    or a quote. ``marked`` holds, for each line, True if the line can be
    text of an HTML block (see html_block_lines()).

    Another fence with 1 to 3 spaces of indent can open a block at the top
    level, or in a list item, and a fence that ``marked`` marks can be text
    of an HTML block. The function reads both ways from such a fence on: it
    keeps the set of the fences that can be open at the top level, and a
    line counts only when it is text of a fenced code block in each way.
    When the set grows past a few fences, the function stops, and the set
    that it returns holds those fences.
    """
    code: set[int] = set()
    contained = False  # True if a line above can start a list item or a quote
    # The fences that can be open at the top level above the line, or None
    # for no fence.
    states: set[str | None] = {None}
    for k in range(first, len(lines)):
        line = lines[k]
        below: set[str | None] = set()
        inside = True
        for marker in states:
            if marker is None:
                found = fence_marker(line) if indent_columns(line) < 4 else None
                if found is None or marked[k] or (contained and not line.startswith(("`", "~"))):
                    below.add(None)
                    inside = False
                if found is not None:
                    below.add(found)
            elif closes_fence(line, marker, 0):
                below.add(None)
                inside = False
            else:
                below.add(marker)
        if inside:
            code.add(k)
        states = below
        contained = contained or bool(CONTAINER_START_RE.match(line))
        if len(states) > 8:
            break
    return code, states


def fenced_code_lines(lines: list[str], marked: list[bool]) -> set[int]:
    """Return the index of each line of ``lines``, the lines of a whole
    document, that both parsers read as text of a fenced code block at the
    top level (see top_fences()).

    The tests leave out frontmatter, but the checks of this script also
    render a document with its frontmatter. So a line of frontmatter counts
    only when it is text of a fenced code block in such a document too.
    """
    code = top_fences(lines, marked, 0)[0]
    if lines and lines[0] in ("---", "+++"):
        first = next((k + 1 for k in range(1, len(lines)) if lines[k] == lines[0]), 0)
        if first:
            code &= set(range(first)) | top_fences(lines, marked, first)[0]
    return code


def inside_spans(
    lines: list[str],
    open_elements: dict[str, set[int]] | None = None,
    document: bool = False,
    code_inside: set[int] | None = None,
) -> set[int]:
    """Return the indexes of the lines below the first line of a code span,
    an HTML tag, a link title (from its destination on), a "code" or a "pre"
    element in HTML, or the alt text of an image that crosses a line end.

    The script can read the lines of one paragraph as more than one block,
    for example above and below a "Key: value" line that it keeps. A block
    that starts on such a line can be in the code span, the tag, the title,
    the element, or the alt text, where joining its lines can change text,
    and its lines do not show that. So the caller keeps such a block as it
    is. None of the five crosses a line that ends a paragraph (see
    ``ends_paragraph``).

    When ``open_elements`` is a dict, the function adds to it, for "code"
    and "pre", the index of each line with a start tag of such an element in
    HTML that can end below the paragraph of the line (see open_raw_code()).
    With ``document``, ``lines`` are the lines of a whole document, and a
    line of a fenced code block that both parsers read (see
    fenced_code_lines()) holds no such start tag.

    When ``code_inside`` is a set, the function adds to it the indexes of
    the lines below the first line of a code span, or of the text from a
    link target with a "`" on, or of a region where HTML or a URL holds a
    "`" (see first_backtick_target(), html_holds_backtick(), and
    url_holds_backtick()).
    """
    inside: set[int] = set()
    # The lines of one paragraph in a quote stay together: a code span can
    # cross them, and its last line alone can show a backtick that closes
    # no code span. A paragraph in a quote starts at a line whose text, with
    # no ">", ends a paragraph, or below a heading or a fence line. A lazy
    # line, text with no ">" below such a paragraph, can go on with it, and
    # so can a line with a ">" below the lazy line. The script does not tell
    # each line that ends the quote there, and a region that is too large
    # can read a code span across two paragraphs, which hides a span that
    # the smaller regions find. So the regions of both readings count.
    # The regions of the blocks of the script and of markdown-it and GitHub
    # count too (see the ``strict`` argument of ``ends_paragraph``): a span
    # can cross a line that only the script reads as a fence, a heading, or
    # a list item. A ">" after 4 columns or more past the marker before it
    # is text of the quote, and so is the indent before it.
    texts = [quote_text(line) if line.lstrip(" \t").startswith(">") else None for line in lines]
    # A quote can also open after list markers, as "> a" in "- > a". The
    # line below can go on with the paragraph of that quote. The script does
    # not tell whether the line is in the list item, or whether the marker
    # starts a list item at all, so the regions of both readings count.
    openers = list(texts)
    for k, line in enumerate(lines):
        item = ITEM_QUOTE_RE.match(line)
        if openers[k] is None and item:
            openers[k] = without_quote_markers(line[item.end() :])
    regions: set[tuple[int, int]] = set()
    # A fence line with 4 columns of indent or more ends a region (see
    # ends_paragraph()), and so does a quote line below the text of a quote
    # that is such a fence line or that starts with "#". But the parsers can
    # read such text as text of a paragraph. A backtick above it can then
    # start a code span that ends below it, and the code spans below pair
    # other backticks. So for the start tags of "code" and "pre" elements,
    # the regions of readings where such text ends no paragraph count too,
    # in ``raw_regions``. For the code spans, the regions of readings where
    # such text ends no paragraph only directly below paragraph text count
    # too: below a blank line, or below an indented code block or the text
    # of a fence, the text is no paragraph text, and the fence lines there
    # pair as false code spans.
    # A ">" with 4 columns of indent or more in the text of a quote is text
    # too, though the script reads it as a quote marker.
    merges = [""]
    if open_elements is not None and any(
        indent_columns(text) >= 4 and text.lstrip(" \t")[:1] in ("`", "~", "#", ">")
        for text in lines + texts + openers
        if text is not None
    ):
        merges += ["raw", "text"]
    raw_regions: set[tuple[int, int]] = set()
    # The text of each line past its quote markers, and the list items that
    # start on that text (see item_columns()), for the "text" readings. Below
    # paragraph text, the first list item starts only if it has text, and an
    # ordered one only if its number is 1.
    owns = [line if quoted is None else quoted for line, quoted in zip(lines, texts)]
    owned_items = [item_columns(own) if "text" in merges else ([], "") for own in owns]
    interrupts = [
        bool(item and own[item.end() :].strip(" \t") and (item.group(2) in "-*+" or int(item.group(2)[:-1]) == 1))
        for own, item in zip(owns, (ITEM_START_RE.match(own) for own in owns))
    ]

    def is_fence(text: str, merge: bool) -> bool:
        return bool(fence_marker(text)) and not (merge and indent_columns(text) >= 4)

    def is_heading(text: str, strict: bool, merge: bool) -> bool:
        return is_heading_line(text.strip(" \t"), strict) and not (merge and indent_columns(text) >= 4)

    def ends(line: str, strict: bool, merge: bool) -> bool:
        if merge and indent_columns(line) >= 4 and line.lstrip(" \t")[:1] == ">":
            return False
        return ends_paragraph(line, strict) and not (merge and fence_marker(line) and not is_fence(line, merge))

    # quote_text() reads the text after all the quote markers of a line. But
    # a line with more quote markers than the quotes that hold the paragraph
    # above starts a quote in the innermost one, which ends the paragraph, as
    # "> > x" below "> `". A lazy line with fewer markers stays in all those
    # quotes, so "> > c" below "> > a" and "> b" goes on with the paragraph.
    # So the regions of readings that count the quotes that hold the
    # paragraph count too.

    def depths_of(quote_texts: list[str | None]) -> list[int]:
        return [
            0 if text is None else line[: len(line) - len(text)].count(">") for line, text in zip(lines, quote_texts)
        ]

    depths = depths_of(texts)
    opener_depths = depths_of(openers)
    nests = [False, True] if max(depths, default=0) > 1 else [False]
    readings = [
        (above, through, strict, merge, nest)
        for above in ([texts] if openers == texts else [texts, openers])
        for through, strict in ((False, False), (True, False), (False, True), (True, True))
        for merge in merges
        for nest in nests
    ]
    for above_texts, through_lazy_lines, strict, merge, nest in readings:
        bounds: list[int] = []
        # The text of the quote line above can stay the same for many lazy
        # lines, so the checks of that text run once, when it changes.
        quoted_above: str | None = None  # the text of the quote line above
        opens = False  # the quote line above is text, no fence or heading
        filled = False  # the quote line above holds text
        in_text = False  # the line above is paragraph text
        fence: str | None = None  # the characters of the open fence
        fence_in_quote = False  # the open fence is in a quote
        fence_indent = 0  # the text column of the block that holds the fence
        fence_above = False  # the line above is a fence line
        above_depths = depths if above_texts is texts else opener_depths
        held = 0  # the number of quotes that hold the paragraph above
        text_above = False  # the line above can be text of a paragraph
        items: list[int] = []  # the text columns of the open list items
        items_in_quote = False  # the open list items are in a quote
        for k, line in enumerate(lines):
            quoted = texts[k]
            # A quote line below a line of no quote starts a quote, which
            # holds no paragraph text yet.
            in_text = in_text and not (quoted is not None and quoted_above is None)
            merged = merge == "raw" or (merge == "text" and in_text)
            if (
                (ends(line, strict, merged) and not (opens and quoted is not None and not ends(quoted, strict, merged)))
                or fence_above
                or (nest and depths[k] > held)
            ):
                bounds.append(k)
                held = above_depths[k]
            elif not text_above:
                # No paragraph is open, so the line holds no lazy text, and
                # its quotes hold the paragraph that it starts.
                held = above_depths[k]
            lazy = quoted is None and filled and not ends(line, strict, merged)
            if not (through_lazy_lines and opens and lazy):
                quoted_above = above_texts[k]
                opens = quoted_above is not None and not (
                    is_fence(quoted_above, merged) or is_heading(quoted_above, strict, merged)
                )
                filled = bool((quoted_above or "").strip(" \t"))
            # A line with 4 columns of indent past the text column of its
            # list item, also before a ">", starts no paragraph text: it can
            # be indented code, or text of a fence in a list item, as
            # "    > c". The text of a fence with less indent is no paragraph
            # text either, as "  c" in a fence of a list item, and neither is
            # a thematic break. A fence can open past list markers, as in
            # "- - ```", or with indent in a list item, as "      ```" below
            # "  - a". The fence ends at a line of its fence characters with
            # less than 4 columns of indent past the text column of its list
            # item, read with its quote markers for a fence in no quote.
            # It also ends where its list item or quote ends: at a line with
            # less indent than the text column of the list item, or with no
            # ">" for a fence in a quote. A line of text keeps the list items
            # open, as a lazy line does, unless it can start a block. The
            # script can end a fence too late, but not too early: then the
            # reading only finds fewer code spans.
            own = owns[k]
            stripped = own.strip(" \t")
            column = indent_columns(own)
            text_above = bool(stripped) and not (is_fence(own, False) or is_heading(own, strict, False))
            fence_line = False  # the line opens or closes a fence
            if fence and (
                (fence_in_quote and quoted is None)
                or (stripped and (column if fence_in_quote else indent_columns(line)) < fence_indent)
            ):
                fence = None
            if fence:
                close = own if fence_in_quote else line
                close_text = close.strip(" \t")
                if (
                    indent_columns(close) - fence_indent < 4
                    and len(close_text) >= len(fence)
                    and close_text == fence[0] * len(close_text)
                ):
                    fence = None
                    fence_line = True
                in_text = False
            elif not stripped:
                in_text = False
            else:
                columns, body = owned_items[k] if interrupts[k] or not in_text else ([], own)
                if not (in_text and not columns and not fence_marker(stripped) and not is_heading(own, strict, False)):
                    if items_in_quote != (quoted is not None):
                        items, items_in_quote = [], quoted is not None
                    while items and column < items[-1]:
                        items.pop()
                base = items[-1] if items else 0
                if column - base < 4 and (quoted is None or indent_columns(line) < 4):
                    indent = column - base
                    if columns:
                        items += columns
                        base, own, indent = columns[-1], body, indent_columns(body)
                    fence = fence_marker(own) if indent < 4 else None
                    fence_in_quote, fence_indent, fence_line = quoted is not None, base, bool(fence)
                    in_text = (
                        indent < 4
                        and bool(own.strip(" \t"))
                        and not (fence or is_heading(own, strict, False) or RULE_RE.match(own.strip(" \t")))
                    )
            if merge == "text" and fence_line and not (bounds and bounds[-1] == k):
                bounds.append(k)
            # In these readings, a region also ends below a fence line, so
            # its fence does not pair with a "`" in the text below it.
            fence_above = merge == "text" and (
                fence_line or is_fence(line, merged) or (quoted is not None and is_fence(quoted, merged))
            )
        (raw_regions if merge == "raw" else regions).update(zip([0] + bounds, bounds + [len(lines)]))
    # Lines with 4 columns of indent or more at the start of a region, after
    # blank lines, can be an indented code block, which holds no code span
    # of the paragraph below it. So for the start tags, the region below
    # them counts too.
    if open_elements is not None:
        plain = [line if quoted is None else quoted for line, quoted in zip(lines, texts)]
        for start, end in list(regions | raw_regions):
            below = start
            while below < end and not plain[below].strip(" \t"):
                below += 1
            code_start = below
            while below < end and max(indent_columns(lines[below]), indent_columns(plain[below])) >= 4:
                below += 1
            if code_start < below < end:
                raw_regions.add((below, end))
    # The number of lines above each line that can be text of an HTML block.
    html_marks = [0]
    marked = html_block_lines(lines) if open_elements is not None else []
    for mark in marked:
        html_marks.append(html_marks[-1] + mark)
    code = fenced_code_lines(lines, marked) if document and open_elements is not None else set()
    for start, end in regions | raw_regions:
        if end - start < 2 and open_elements is None:
            continue
        raw_only = (start, end) not in regions
        # markdown-it reads the text of a quote without the ">" markers. A
        # line with a ">" can also be text of a paragraph, so the spans of
        # both readings count.
        bare = [line if quoted is None else quoted for line, quoted in zip(lines[start:end], texts[start:end])]
        for part in (lines[start:end], bare) if bare != lines[start:end] else (bare,):
            text = "\n".join(part)
            starts = [0]  # the offset in ``text`` of each line
            for line in part[:-1]:
                starts.append(starts[-1] + len(line) + 1)
            if open_elements is not None and ("<code>" in text or "<pre>" in text):
                # Text that can be in an HTML block or hold a reference
                # definition can hold code spans that the parsers do not
                # read (see open_raw_code()).
                literal = html_marks[end] > html_marks[start] or ("]:" in text and bool(RAW_CODE_LABEL_RE.search(text)))
                for name, offsets in open_raw_code(text, literal).items():
                    row = 0
                    for offset in offsets:
                        while row + 1 < len(starts) and starts[row + 1] <= offset:
                            row += 1
                        if start + row not in code:
                            open_elements[name].add(start + row)
            if end - start < 2 or raw_only:
                continue
            # The link titles as GitHub reads them count too (see
            # github_link_titles()), and so does the text from a link target
            # with a "`" on (see first_backtick_target()). A match of
            # LINK_TITLE_RE with no "[" before it is no link, but it can hide
            # the start of a code span, as in "](` ()" with a "`" below it,
            # so the code spans without the links count too. Where HTML or a
            # URL holds a "`" (see html_holds_backtick() and
            # url_holds_backtick()), the whole region counts:
            # keeps_line_ends() keeps only the block with the HTML or the
            # URL, and a code span that the parsers read can go on into the
            # blocks below it.
            code_spans = inline_spans(text)
            spans = [(first, last) for first, last, _ in inline_spans(text, INLINE_RE)]
            spans += [(first, last) for first, last, _ in code_spans]
            spans += [(link, end) for link, _, end in github_link_titles(text)]
            target = first_backtick_target(text, code_spans)
            if html_holds_backtick(text, code_spans) or url_holds_backtick(text, code_spans):
                target = 0
            if target >= 0:
                spans.append((target, len(text)))
            spans += raw_code_spans(text) + image_alt_spans(text)
            if not spans:
                continue
            # The row of each offset in ``text``. A search in ``starts`` for
            # each span would take more than linear time for many spans.
            rows: list[int] = []
            for row, line in enumerate(part):
                rows += [row] * (len(line) + 1)
            for first, last in spans:
                inside.update(range(start + rows[first] + 1, start + rows[max(last - 1, first)] + 1))
            if code_inside is not None:
                code_marks = [(first, last) for first, last, _ in code_spans]
                for first, last in code_marks + ([(target, len(text))] if target >= 0 else []):
                    code_inside.update(range(start + rows[first] + 1, start + rows[max(last - 1, first)] + 1))
    return inside


def ends_paragraph(line: str, strict: bool) -> bool:
    """True if ``line`` ends the paragraph above it in any container, or is
    a fence line.

    A paragraph ends at a blank line, and at a line with less than 4 columns
    of indent that is a fence, a heading, a quote, or a list item with text
    and, if it is ordered, with the number 1. Any other line can be text of
    the paragraph in some container. A fence line with more indent can be
    such text too, but it is True here: else the closing line of one fence
    and the opening line of the next, such as the fences of two list items,
    look like one code span, and the lines between them stay as they are.

    Without ``strict``, a line is a heading as the script reads blocks.
    With ``strict``, it is one only as markdown-it and GitHub read it (see
    ``is_heading_line``).
    """
    s = line.strip(" \t")
    if not s or fence_marker(line):
        return True
    if indent_columns(line) >= 4:
        return False
    item = LIST_RE.match(line)
    if item and item.group(4).strip(" \t"):
        return item.group(2) in ("-", "*", "+") or int(item.group(2)[:-1]) == 1
    return is_heading_line(s, strict) or s.startswith(">")


def starts_block_below_text(line: str) -> bool:
    """True if both parsers start a block at ``line``, a line that is not
    blank and has less than 4 columns of indent, also directly below
    paragraph text: the line ends any paragraph (see ends_paragraph()), or
    it is a thematic break or an HTML block of type 1 to 6. Both parsers
    start an HTML block of type 1 at "<pre", "<script", "<style", or
    "<textarea" when a space, a tab, a vertical tab, a form feed, a
    carriage return, ">", or the line end follows (GITHUB_RAW_TAG_RE).
    """
    text = line.strip(" \t")
    return (
        ends_paragraph(line, True)
        or bool(RULE_RE.match(text) or RAW_START_RE.match(text) or GITHUB_RAW_TAG_RE.match(text))
        or html_block_starts(text, True, False)[0]
    )


def markdown_it_html_start(text: str) -> bool:
    """True if markdown-it starts an HTML block at ``text``, a line with no
    indent, also directly below paragraph text: a block of type 1 to 6.
    GitHub can read such a line as paragraph text, as "<search>", "<!a>",
    or "<pre" and a non-breaking space.
    """
    s = text.replace(chr(0), chr(0xFFFD))
    return bool(
        MARKDOWN_IT_HTML[0].match(s)
        or RAW_START_RE.match(s)
        or LOWERCASE_DECLARATION_RE.match(s)
        or MARKDOWN_IT_RAW_TAG_RE.match(s)
        or GITHUB_RAW_TAG_RE.match(s)
    )


def is_plain_text(line: str, width: int) -> bool:
    """True if ``line`` is paragraph text in any place: below paragraph
    text, as lazy text, and with no paragraph above it. A setext
    underline, a delimiter row, and an empty list item are read in another
    way below a paragraph, so they do not count.
    """
    text = line.strip(" \t")
    return (
        line_kind([line], 0, width) in ("text", "meta")
        and not UNDERLINE_RE.match(text)
        and not MARKER_RE.match(text)
        and not is_delimiter_row(line, 0)
    )


def math_line_ends_text(line: str, column: int, width: int) -> bool:
    """True if ``line``, a line of a math block in a list item with the
    text column ``column``, can end the paragraph of the item or start a
    list. Below such a line, a line left of the item can end the item: it
    is lazy text only below paragraph text.

    That is a blank line, and a line that is no paragraph text in any place
    (see is_plain_text()), as a heading, a setext underline, or a list
    item. A line that starts with "$$" is paragraph text. A list item at or
    right of ``column`` whose text is paragraph text does not count: it
    holds a paragraph, so a line left of it is lazy text of that paragraph,
    as "$$" below "  - y" in "- a".
    """
    if is_plain_text(line, width) or line_kind([line], 0, width) == "math":
        return False
    item = LIST_RE.match(line)
    return not (item and indent_columns(line) >= column and is_plain_text(item.group(4), width))


def is_lazy_row(line: str) -> bool:
    """True if ``line``, a line with less than 4 columns of indent, is a
    setext underline or a delimiter row that is no thematic break and no
    empty list item. Such a line starts no block. Below a paragraph in a
    quote, outside the quote, both parsers read it as lazy text of that
    paragraph, and GitHub tries no table in a lazy line.
    """
    text = line.strip(" \t")
    return bool(UNDERLINE_RE.match(text) or is_delimiter_row(line, 0)) and not (
        RULE_RE.match(text) or MARKER_RE.match(text)
    )


def is_heading_line(text: str, strict: bool) -> bool:
    """True if ``text``, a line with no indent, is an ATX heading.

    HEADING_RE takes any space character after the "#" characters, such as
    a non-breaking space. With ``strict``, only a space or a tab counts, as
    in markdown-it and GitHub.
    """
    return bool(HEADING_RE.match(text)) and (not strict or bool(re.match(r"#{1,6}(?:[ \t]|$)", text)))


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


def starts_raw_region(line: str) -> bool:
    """True if ``line`` opens a region that a blank line does not end.

    Such a region is a fenced code block, an HTML block of RAW_START_RE, or
    a pre, script, style, or textarea element.
    """
    s = line.strip(" \t")
    return bool(fence_marker(line) or RAW_START_RE.match(s) or RAW_TAG_RE.match(s))


def quote_line_has_no_paragraph(text: str) -> bool:
    """True if both parsers read no paragraph at the end of ``text``, a line
    that starts with a quote marker.

    The innermost block of the line starts past its quote markers and list
    markers. It holds no paragraph when it is empty, an empty list item, a
    thematic break, an ATX heading, a fence, an HTML block of both parsers,
    or indented code, as after ">" and 5 spaces. A tab in front of the text
    can make indented code too. The function does not count the columns of
    a tab: it reads the text past the tab, so for "> \\tabc" it returns
    False.

    A thematic break goes before a list item, as "- --" in "> - --". So the
    function skips the quote and list markers up to the first position at
    or past ``tail``, where the run of the last character of the line
    starts, and looks for a thematic break there. Only there can one start,
    so the time stays linear in the length of the line.
    """
    s = text.rstrip(" \t")
    if s[-1:] in ("-", "*", "_"):
        tail = len(s.rstrip(s[-1] + " \t"))
        end = 0
        while True:
            start = QUOTE_START_RE.match(text, end)
            end = start.end() if start else end
            if end >= tail:
                if RULE_RE.match(s[end:]):
                    return True
                break
            marker = ITEM_MARKER_RE.match(text, end)
            if not marker:
                break
            end = marker.end()
    end = line_start_end(text)
    prefix, rest = text[:end], text[end:].strip(" \t")
    return bool(
        not rest
        or "     " in prefix
        or MARKER_RE.match(rest)
        or is_heading_line(rest, True)
        or fence_marker(rest)
        or RAW_START_RE.match(rest)
        or GITHUB_RAW_TAG_RE.match(rest)
        or html_block_starts(rest, False, True)[0]
    )


def quote_ends_with_no_paragraph(text: str, items: bool = True, dash: bool = False) -> bool:
    """True if both parsers read no paragraph at the end of ``text``, the
    last line of a quote, whatever the lines above it in the quote hold.

    Past its quote markers, the line is blank, a thematic break, an ATX
    heading, or a fence line. Each of them ends a paragraph above it. A
    fence line, and a line in a fence, in an HTML block, or in indented
    code, is in no paragraph either. A list item with text and a bullet or
    the number 1 ends a paragraph above it too, and then the line has a
    paragraph at its end only when the item has one, as "- a" and not
    "- ***" (see quote_line_has_no_paragraph()). With ``items`` False, the
    function returns False for such a list item: a line below it can be
    text of the item, as ">     code" below "> - ***".

    A "-" with no text is a setext underline directly below a paragraph of
    its block, and an empty list item below any other line, as below a
    paragraph in a list item or in a quote in the quote. So it ends a
    paragraph above it too, and it has none. But cmark-gfm (GitHub) makes
    no heading of a paragraph that holds only reference definitions, and
    reads "-" as text of that paragraph. So the function returns True for
    "-" only with ``dash`` True, which the caller passes when no such
    paragraph can be above the line.

    Another list marker, as in "> 2.", or indented code, as after ">" and 5
    spaces, can be text of a paragraph above it. A tab in front of the text
    can make indented code. Then the function returns False.
    """
    start = QUOTE_START_RE.match(text)
    prefix = start.group() if start else ""
    if "\t" in prefix or "     " in prefix:
        return False
    rest = text[len(prefix) :].rstrip(" \t")
    if not rest or RULE_RE.match(rest) or is_heading_line(rest, True) or fence_marker(rest):
        return True
    if dash and rest == "-":
        return True
    return items and bool(LIST_RE.match(rest)) and ends_paragraph(rest, True) and quote_line_has_no_paragraph(text)


def empty_item_below(above: str, last: str) -> bool:
    """True if ``last``, a quote line directly below the quote line
    ``above``, is an empty list item that continues no paragraph.

    Past its quote markers, ``last`` must be a list marker with no text, as
    "> 2.". Directly below paragraph text of its block, the parsers read
    such a line as text of that paragraph, and below any other line as an
    empty list item. When ``last`` has fewer quote markers than ``above``,
    a quote holds the text of ``above``, and neither parser reads an empty
    list item as a lazy line of it.

    An empty list item left of the text column of a list item above it is
    in another block too, as "> +" below "> - a", but the function does not
    count it. A join of the lines of that item can put the line of its
    marker directly above ``last``, and the reads of the two runs would
    then differ.

    A tab can stand for another number of columns, and 4 columns of indent
    past a quote marker make the ">" or the list marker after them text or
    indented code. So the function returns False for a tab or 5 spaces in
    front of a quote marker of ``above``, and anywhere in the quote markers
    of ``last``. The text of ``above`` past its last quote marker can have
    any indent: that quote holds it either way. A join of the lines of
    that quote can change the indent of the text above ``last``.
    """
    start_above = QUOTE_START_RE.match(above)
    start_last = QUOTE_START_RE.match(last)
    prefix_above = start_above.group() if start_above else ""
    prefix_last = start_last.group() if start_last else ""
    markers_above = prefix_above[: prefix_above.rfind(">")]
    if "\t" in markers_above + prefix_last or "     " in markers_above or "     " in prefix_last:
        return False
    return bool(MARKER_RE.match(last[len(prefix_last) :])) and prefix_last.count(">") < prefix_above.count(">")


def reads_otherwise_below_text(lines: list[str], k: int, width: int, header: bool) -> bool:
    """True if the parsers can read ``lines[k]``, a line with less than 4
    columns of indent, in another way directly below paragraph text in its
    block than as the first line of a block, with the lines below it.

    Below paragraph text, "-", "=", and "--" are setext underlines, which
    the first line of a block reads as an empty list item or as text. A run
    of three or more "-", as "---", is a setext underline there too, but
    the lines below it are read in the same way as below a thematic break.
    So it counts only when ``header`` is True: then markdown-it can read the
    text above as a table header, the line as its delimiter row, and the
    lines below as rows. An empty list item, a list item that
    starts with another number than 1, a reference definition (also one
    with a label that crosses a line end, as "[a" above "b]: /u"), a tag
    that starts no HTML block of type 1 to 6, and a line that starts with
    "|" are text of the paragraph or can be. A heading that only the script
    reads, as "#" and a non-breaking space, is text too. A blank line, a
    fence, a quote, an ATX heading, a thematic break, a list item that can
    end a paragraph, and paragraph text are read in the same way in both
    places.
    """
    line = lines[k]
    s = line.strip(" \t")
    if not s:
        return False
    kind = line_kind([line], 0, width)
    if kind == "text" and label_end_line(lines, k, width) > k:
        return True
    if kind in ("text", "meta", "shell", "math", "definition", "fence", "quote"):
        return False
    if kind == "heading":
        return not is_heading_line(s, True)
    if kind == "rule":
        return not RULE_RE.match(s) or (header and s[0] == "-")
    item = LIST_RE.match(line)
    if kind == "list" and item:
        return not (item.group(4).strip(" \t") and (item.group(2) in "-*+" or item.group(2)[:-1] == "1"))
    if kind == "html":
        return not html_block_starts(s, True, False)[0]
    return True


def split_quote_markers(line: str) -> tuple[int, str]:
    """Return the number of quote markers at the start of ``line`` and the
    text after them.

    A quote marker can have up to 3 spaces in front of it, and one space
    after it is part of the marker. So two lines with the same number and
    text are the same to a parser. A tab can stand for another number of
    columns in each line, so for a line with a tab, the number is 0 and the
    text is the whole line.
    """
    if "\t" in line:
        return 0, line
    text = re.sub(r"^(?: {0,3}> ?)*", "", line)
    return line[: len(line) - len(text)].count(">"), text


def ends_with_backslash(text: str) -> bool:
    """True if ``text`` ends with a backslash that no other backslash escapes."""
    return (len(text) - len(text.rstrip("\\"))) % 2 == 1


def html_event(text: str, state: list[Any]) -> int:
    """Return the offset in ``text`` of the next text that changes the
    reading ``state`` of read_html(), or ``len(text) + 1`` for none. For a
    reading in a tag name, that is the end of the name.
    """
    mode, extra, pos = state[0], state[2], state[3]
    if mode in (HTML_NAME, HTML_END_NAME):
        name = TAG_NAME_RE.match(text, pos)
        return name.end() if name else pos
    if mode == HTML_TEXT:
        found = text.find("<", pos)
    elif mode == HTML_COMMENT:
        found = text.find("-->", pos)
    elif mode == HTML_QUOTED:
        found = text.find(extra, pos)
    else:
        match = (TAG_STOP_RE if mode == HTML_TAG else END_TAG_STOP_RE).search(text, pos)
        found = match.start() if match else -1
    return len(text) + 1 if found < 0 else found


def read_html(text: str, readings: tuple[HtmlReading, ...], end: bool) -> tuple[HtmlReading, ...]:
    """Read the HTML in ``text`` on from ``readings``, and return the
    readings at the end of ``text``. With ``end``, the HTML ends with
    ``text``, and one reading is left: its name is the name of the pre,
    script, style, or textarea element that is open at the end of the
    HTML, or "". Else ``text`` ends with a line end.

    A comment starts with "<!--" and ends after the first "-->" that starts
    after it. It holds no tags. A start tag is "<", an ASCII letter, and the
    rest of the name (see TAG_NAME_RE). It goes on up to the first "<" or
    ">", and over each quoted attribute value, which can hold them; a ">"
    is part of the tag. An end tag is "</" and a name, and then ">", or a
    character that ends the name and text with no "<" or ">" up to a ">".
    The first start tag of such an element opens it, and its end tag
    closes it. The tags between them do not count.

    A quote that no quote of the same kind closes in the HTML ends the tag,
    and "</" and a name with no ">" as above is text. A later line can show
    that. So the reading forks there into one reading of the attribute
    value or the end tag, which waits for its end, and one with the end of
    the tag or with text. The readings are in the order in which they
    forked, and the last one reads the HTML now. The text that ends the
    value or the end tag of a reading drops the readings after it, and the
    end of the HTML drops each reading that still waits. At most four
    readings wait at a time: one for each kind of quote, as a quote of the
    same kind ends the value, and two for end tags, as a "<" past the name
    ends an end tag.
    """
    size = len(text)
    # The mode, the name, and the text of each reading, the offset where it
    # reads on, the offset of the name of its tag, and the offset of its
    # next change (see html_event()), or -1 when it is not known.
    states: list[list[Any]] = [[mode, name, extra, 0, 0, -1] for mode, name, extra in readings]
    while True:
        first, at = -1, size + 1
        for k, state in enumerate(states):
            if state[5] < 0:
                state[5] = html_event(text, state)
            if state[5] < at:  # of two at the same offset, the first reads it
                first, at = k, state[5]
        if first < 0:
            break
        state = states[first]
        mode, name, extra, start = state[0], state[1], state[2], state[4]
        char = text[at] if at < size else ""
        if mode == HTML_TEXT:
            letter = text[at + 1 : at + 2]
            if text.startswith("<!--", at):
                state[:] = [HTML_COMMENT, name, "", at + 4, 0, -1]
            elif letter.isascii() and letter.isalpha():
                state[:] = [HTML_NAME, name, "", at + 1, at + 1, -1]
            elif letter == "/" and text[at + 2 : at + 3].isascii() and text[at + 2 : at + 3].isalpha():
                states.insert(first, [HTML_END_NAME, name, "", at + 2, at + 2, -1])
                state[3:] = [at + 1, 0, -1]
            else:
                state[3:] = [at + 1, 0, -1]
        elif mode == HTML_COMMENT:
            state[:] = [HTML_TEXT, name, "", at + 3, 0, -1]
        elif mode == HTML_NAME:
            tag = text[start:at].lower()
            state[:] = [HTML_TAG, name or (tag if tag in RAW_ELEMENTS else ""), "", at, 0, -1]
        elif mode == HTML_TAG:
            if char in "\"'":
                states.insert(first, [HTML_QUOTED, name, char, at + 1, 0, -1])
            state[:] = [HTML_TEXT, name, "", at if char == "<" else at + 1, 0, -1]
        elif mode == HTML_QUOTED:
            del states[first + 1 :]
            state[:] = [HTML_TAG, name, "", at + 1, 0, -1]
        elif mode == HTML_END_NAME and char not in ("", ">"):
            # The name of the element after the end tag.
            after = "" if text[start:at].lower() == name else name
            state[:] = [HTML_END_TAG, name, after, at + 1, 0, -1]
        elif char == ">":
            del states[first + 1 :]
            after = extra if mode == HTML_END_TAG else ("" if text[start:at].lower() == name else name)
            state[:] = [HTML_TEXT, after, "", at + 1, 0, -1]
        else:  # a "<" after the name of an end tag, or the end of the HTML
            del states[first]
    if end:
        states = [state for state in states if state[0] < HTML_QUOTED]
    return tuple((state[0], state[1], state[2]) for state in states)


def open_element(text: str) -> str:
    """Return the name of the pre, script, style, or textarea element that
    is open at the end of the HTML in ``text``, or "" (see read_html()).
    """
    return read_html(text, HTML_START, True)[-1][1]


class LineFinder:
    """Finds the next line of ``lines`` that passes a test.

    A text can hold many regions with no closing line, and the script looks
    for the end of each one: each search reads to the end of the text. So
    the finder keeps, for each test, the last range of lines that it read
    and the lines in it that pass the test. A search from a line in that
    range reads no line again. Searches from lines in order then read each
    line once for each test.

    Many regions can also end at the same line, or hold the same lines,
    and the script reads the HTML in each one (see open_element_end()). So
    the finder also keeps what open_element() reads in a line and in the
    lines below it, what html_block_end() reads in a line (see
    line_facts()), and the lines that end a region for each column (see
    region_end()).
    """

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self.read: dict[Hashable, tuple[int, int, list[int]]] = {}
        self.html_reads: dict[tuple[int, int, tuple[HtmlReading, ...], bool], tuple[HtmlReading, ...]] = {}
        self.html_jumps: dict[tuple[int, tuple[HtmlReading, ...], int], tuple[HtmlReading, ...]] = {}
        self.facts: dict[tuple[int, int], tuple[bool, int, bool, str, bool]] = {}
        self.html_starts: dict[tuple[int, bool], bool] = {}
        self.region_ends: dict[int, tuple[int, list[int], list[int]]] = {}

    def line_facts(self, k: int, width: int) -> tuple[bool, int, bool, str, bool]:
        """Return for ``lines[k]`` whether it is blank, its indent in columns,
        whether starts_raw_region() is true for it, its line_kind() at
        ``width``, and whether it is a delimiter row for is_delimiter_row()
        when it has less than 4 columns of indent past the list item that
        holds it.

        html_block_end() reads a line for each list item whose lines go on
        to it, and a line has as many columns of indent as such items at
        most. The finder reads the line once, so the time stays linear in
        the length of the text.
        """
        facts = self.facts.get((k, width))
        if facts is None:
            line = self.lines[k]
            indent = indent_columns(line)
            blank = not line.strip(" \t")
            facts = (
                blank,
                indent,
                not blank and starts_raw_region(line),
                "blank" if blank else line_kind(self.lines, k, width),
                not blank and is_delimiter_row(line, indent),
            )
            self.facts[(k, width)] = facts
        return facts

    def html_block_start(self, k: int, open_both: bool) -> bool:
        """Return whether a parser can start an HTML block at ``lines[k]``
        (see html_block_starts()) below a line that is paragraph text for
        both parsers when ``open_both`` is True.
        """
        starts = self.html_starts.get((k, open_both))
        if starts is None:
            starts = html_block_starts(self.lines[k].lstrip(" \t"), open_both, False)[1]
            self.html_starts[(k, open_both)] = starts
        return starts

    def read_html_line(
        self, k: int, start: int, readings: tuple[HtmlReading, ...], end: bool
    ) -> tuple[HtmlReading, ...]:
        """Return read_html() for the text of ``lines[k]`` from the offset
        ``start``, with a line end after it unless ``end``.
        """
        key = (k, start, readings, end)
        found = self.html_reads.get(key)
        if found is None:
            text = self.lines[k][start:]
            found = read_html(text if end else text + "\n", readings, end)
            self.html_reads[key] = found
        return found

    def html_jump(self, k: int, readings: tuple[HtmlReading, ...], level: int) -> tuple[HtmlReading, ...]:
        """Return the readings of read_html() at the start of
        ``lines[k + 2**level]`` from ``readings`` at the start of
        ``lines[k]``, with a line end after each line.
        """
        key = (k, readings, level)
        found = self.html_jumps.get(key)
        if found is None:
            if level == 0:
                found = self.read_html_line(k, 0, readings, False)
            else:
                half = self.html_jump(k, readings, level - 1)
                found = self.html_jump(k + (1 << (level - 1)), half, level - 1)
            self.html_jumps[key] = found
        return found

    def html_state(self, k: int, readings: tuple[HtmlReading, ...], stop: int) -> tuple[HtmlReading, ...]:
        """Return the readings of read_html() at the start of
        ``lines[stop]`` from ``readings`` at the start of ``lines[k]``, with
        a line end after each line.

        The finder goes over 2**level lines at once from a line whose index
        is a multiple of 2**level, and keeps each such step. So a search
        takes a number of steps that grows with the logarithm of the number
        of lines, and the searches from many lines above the same lines, as
        for the tags of many list items, take the same steps there.
        """
        while k < stop:
            level = 0
            while k % (2 << level) == 0 and k + (2 << level) <= stop:
                level += 1
            readings = self.html_jump(k, readings, level)
            k += 1 << level
        return readings

    def open_element(self, i: int, j: int, head: str, code: Sequence[range] = ()) -> str:
        """Return open_element() for the HTML in ``head`` and the lines of
        ``lines[i + 1 : j]`` that are in no range of ``code``, joined with
        line ends. ``head`` is the text of ``lines[i]`` that the HTML starts
        with. The ranges of ``code`` are in order and do not overlap.

        A line holds as many readings of read_html() at its start as there
        are different ones at most, and the finder reads it once for each.
        The finder reads the lines between the code lines with
        html_state(), so calls for many tags above the same lines read
        them about once, also when the calls end at different lines.
        """
        rows: list[tuple[int, int]] = []  # the ranges of the lines to read
        k = i + 1
        for r in code:
            if k < min(r.start, j):
                rows.append((k, min(r.start, j)))
            k = max(k, r.stop)
        if k < j:
            rows.append((k, j))
        last = rows[-1][1] - 1 if rows else i
        line = self.lines[i]
        if line.endswith(head):
            readings = self.read_html_line(i, len(line) - len(head), HTML_START, last == i)
        else:
            readings = read_html(head if last == i else head + "\n", HTML_START, last == i)
        if last == i:
            return readings[-1][1]
        for a, b in rows:
            readings = self.html_state(a, readings, min(b, last))
        return self.read_html_line(last, 0, readings, True)[-1][1]

    def region_end(self, i: int, base: int, end_column: Callable[[str], int]) -> int:
        """Return the index of the first line below ``lines[i]`` for which
        ``end_column`` is at most ``base``, or ``len(lines)``. Calls with
        the same ``i`` must give the same ``end_column``.

        html_block_end() reads a region at the same line for each list item
        whose lines go on to it, with the column of the item as ``base``.
        The finder keeps the lines below ``lines[i]`` where the least value
        of ``end_column`` so far drops, and the first line that the search
        finds is one of them. So the searches for all columns read each
        line once.
        """
        read, found, negated = self.region_ends.get(i, (i + 1, [], []))
        # The values of the lines in found drop, so their negated values
        # rise.
        k = bisect.bisect_left(negated, -base)
        if k < len(found):
            return found[k]
        for m in range(read, len(self.lines)):
            value = end_column(self.lines[m])
            if not negated or -value > negated[-1]:
                found.append(m)
                negated.append(-value)
            if value <= base:
                self.region_ends[i] = (m + 1, found, negated)
                return m
        self.region_ends[i] = (len(self.lines), found, negated)
        return len(self.lines)

    def next(self, key: Hashable, test: Callable[[str], object], start: int) -> int:
        """Return the index of the first line from ``start`` that passes
        ``test``, or ``len(lines)``. Calls with the same ``key`` must give
        the same ``test``.
        """
        n = len(self.lines)
        low, high, found = self.read.get(key, (0, 0, []))
        if not low <= start <= high:
            low, high, found = start, start, []
        k = bisect.bisect_left(found, start)
        if k < len(found):
            return found[k]
        m = next((m for m in range(high, n) if test(self.lines[m])), n)
        if m < n:
            found.append(m)
        self.read[key] = (low, min(m + 1, n), found)
        return m


def fence_end(
    lines: list[str], i: int, marker: str, base: int, finder: LineFinder | None = None, start: int = 0
) -> int:
    """Return the index after the fenced code block that opens at ``lines[i]``.

    ``base`` is the first column of the list item that holds the block, or 0.
    The block ends after its closing fence. It also ends before a line that
    is not blank and is left of ``base``: that line is outside the list item.
    A block with neither goes to the end of ``lines``. ``finder`` is a
    LineFinder for ``lines``, or None. When ``start`` is past ``i + 1``, the
    search for the end starts at ``start``, and the result is the end of the
    block or a line below it.
    """

    def left(line: str) -> bool:
        return bool(line.strip(" \t")) and indent_columns(line) < base

    finder = finder or LineFinder(lines)
    j = finder.next(
        ("fence", marker, base), lambda line: left(line) or closes_fence(line, marker, base), max(i + 1, start)
    )
    return j if j == len(lines) or left(lines[j]) else j + 1


def raw_region_end(
    lines: list[str],
    i: int,
    base: int,
    first: str | None = None,
    finder: LineFinder | None = None,
    columns: bool = False,
) -> int:
    """Return the index after the region that starts at ``lines[i]``.

    ``first`` is the text of ``lines[i]`` that starts the region, such as
    the text of a list item after its marker, or None for the whole line.
    That text is a line for which ``starts_raw_region`` is true, or a line
    that LOWERCASE_DECLARATION_RE matches: that region ends at the line with
    ">". A pre, script, style, or textarea element ends at the line with
    the end tag of any of these elements, as in both parsers. The element
    can then still be open in the HTML (see open_element_end()). ``base``
    is the first column of the list item that holds the region, or 0. A
    region with no closing line goes to the end of ``lines``, or to a line
    left of ``base`` that is not blank: that line ends the list item, and
    the region with it. ``finder`` is a LineFinder for ``lines``, or None.
    With ``columns``, the finder reads the region once for calls with the
    same ``i`` and ``first`` and any ``base`` (see LineFinder.region_end()).
    """
    line = lines[i] if first is None else first
    fence = fence_marker(line)
    if fence and not columns:
        return fence_end(lines, i, fence, base, finder)
    s = line.strip(" \t")
    tag = RAW_TAG_RE.match(s)
    start = RAW_START_RE.match(s)
    closing = RAW_ENDS.get(start.group(1) if start else "", ">")

    def closes(text: str) -> bool:
        return bool(RAW_TAG_END_RE.search(text)) if tag else closing in text

    def left(text: str) -> bool:
        return bool(text.strip(" \t")) and indent_columns(text) < base

    def end_column(text: str) -> int:
        # The least column of a list item for which the region ends at
        # ``text``: a line left of the item ends it, and so does a closing
        # fence less than 4 columns past the item, or a line that closes
        # another region.
        if not text.strip(" \t"):
            return sys.maxsize
        indent = indent_columns(text)
        if fence:
            return indent - 3 if closes_fence(text, fence, indent) else indent + 1
        return 0 if closes(text) else indent + 1

    if not fence and closes(line):
        return i + 1
    finder = finder or LineFinder(lines)
    if columns:
        j = finder.region_end(i, base, end_column)
    else:
        j = finder.next(("raw", None if tag else closing, base), lambda text: left(text) or closes(text), i + 1)
    return j if j == len(lines) or left(lines[j]) else j + 1


def open_element_end(
    lines: list[str],
    i: int,
    j: int,
    first: str | None = None,
    code: Sequence[range] = (),
    finder: LineFinder | None = None,
) -> int:
    """Return the end of the lines that stay as they are below the HTML in
    ``lines[i:j]``: a region of starts_raw_region(), or the lines of an
    HTML block. ``first`` is as in raw_region_end(). ``code`` holds the
    ranges of the indexes of the lines in ``lines[i:j]`` that hold code and
    no HTML, such as the lines of a fenced code block, in order and with no
    overlap.

    Both parsers copy such HTML as it is. A pre, script, style, or textarea
    element can start in it and have no end tag in it: the HTML block ended
    at a blank line, at the end tag of another of these elements, or with
    its list item. The element is then still open in the HTML below the
    block, and holds the text there. So the end is after the first line
    from ``j`` with its end tag, or at the end of ``lines``. Else it is
    ``j``. A fence, a comment, a processing instruction, a CDATA section,
    and a declaration open no element. ``finder`` is a LineFinder for
    ``lines``, or None.
    """
    n = len(lines)
    head = lines[i] if first is None else first
    if j >= n or fence_marker(head) or RAW_START_RE.match(head.strip(" \t")):
        return j
    finder = finder or LineFinder(lines)
    # A start tag of such an element starts with "<" and the name of the
    # element in one line, as "<pre": a line end ends a name. With no such
    # text in ``first`` and the lines below it, no element opens.
    if not RAW_TAG_START_RE.search(head) and finder.next(("raw tag",), RAW_TAG_START_RE.search, i + 1) >= j:
        return j
    name = finder.open_element(i, j, head, code)
    if not name:
        return j
    end_tag = re.compile("</" + name + r"(?=[\t\n\f\r />])[^<>]*>", re.I | re.A)
    k = finder.next(("element", name), end_tag.search, j)
    return min(k + 1, n)


def first_list_line(lines: list[str]) -> int:
    """Return the index of the first line that can start a list item, or
    ``len(lines)``.

    The script can keep a list item line in a block that it does not read
    line by line, and then it does not know the item. So only above this
    line is the text column of the block that holds a line sure to be 0.
    With no list item above it, a line with 4 columns of indent starts no
    list item: it is indented code or paragraph text, as "    - a".
    """
    return next(
        (
            k
            for k, line in enumerate(lines)
            if (LIST_RE.match(line) or MARKER_RE.match(line)) and indent_columns(line) < 4
        ),
        len(lines),
    )


def markdown_it_only_block_start(lines: list[str]) -> int:
    """Return the index of the first line where markdown-it alone reads an
    HTML block that a blank line does not end, and the two parsers can read
    the lines below it in different ways, or ``len(lines)``.

    markdown-it reads "<!" and a lowercase letter as the start of a
    declaration, an HTML block that ends at the line with ">". It also reads
    a line that MARKDOWN_IT_RAW_TAG_RE matches as the start of a pre,
    script, style, or textarea element, which ends at the line with its end
    tag. GitHub reads such a line as paragraph text. A blank line in the
    block ends the paragraph of GitHub, and a fence or a raw HTML region
    that opens in the block for GitHub is text for markdown-it. In both
    cases the two parsers can read the lines below in different ways up to
    the end of the text.

    The function does not know the block that holds a line, so it reads
    each such line as the start of such a block, and the block ends only at
    its end text. Above the first list item, a line with 4 columns of indent
    is paragraph text or indented code, and starts no block. A block that
    holds no blank line and no region also holds no line below it that
    starts such a block, so the search goes on below its end.
    """
    n = len(lines)
    first_item = first_list_line(lines)
    i = 0
    while i < n:
        tag = MARKDOWN_IT_RAW_TAG_RE.match(lines[i])
        starts = tag or LOWERCASE_DECLARATION_RE.match(lines[i])
        if not starts or (i <= first_item and indent_columns(lines[i]) >= 4):
            i += 1
            continue
        end = raw_region_end(lines, i, 0, lines[i][tag.end() :] if tag else None)
        if any(not lines[k].strip(" \t") or starts_raw_region(lines[k]) for k in range(i + 1, end)):
            return i
        i = max(end, i + 1)
    return n


def html_block_end(
    lines: list[str],
    i: int,
    text: str,
    base: int,
    width: int,
    open_both: bool,
    closed_both: bool,
    first_item: int,
    finder: LineFinder | None = None,
) -> tuple[int, int]:
    """Return the end of the lines that stay as they are from ``lines[i]``,
    and the end of the lines below them that stay too, which is the first
    end or later.

    ``text`` is the text of ``lines[i]`` without its indent and list
    markers. It starts with a tag, and starts no region of
    starts_raw_region(). ``base`` is the first column of the list item that
    holds the text, or 0. ``open_both`` and ``closed_both`` are as in
    html_block_starts(). ``first_item`` is the index of the first list item
    line (see first_list_line()). ``finder`` is a LineFinder for ``lines``,
    or None.

    When both parsers read an HTML block, it ends at a blank line. A line
    left of the list item that holds the block ends the item and the block.
    When the first line starts no HTML block, it starts a paragraph. A
    fence, a comment, or a pre, script, style, or textarea element in it is
    kept whole then: a blank line does not end such a region. Above
    ``first_item``, a line with 4 columns of indent is paragraph text or
    text of the HTML block, and opens no region. A line with a non-breaking
    space is no blank line.

    A parser can read an HTML block that starts on a line above such a
    region. The region can then be text of that block, and a fence in it can
    open or close on other lines. If the region holds a blank line, the
    parsers can end the block at another line than the script. Then they can
    read the lines below in different ways up to the end of the text, so
    these lines stay as they are. Other blocks, such as a heading or a list
    item, keep the fences below them as they are, but a tag of type 7 can
    start an HTML block below them.

    A pre, script, style, or textarea element can start in these lines and
    still be open below them (see open_element_end()). The lines up to its
    end tag stay as they are too. A fenced code block that no parser reads
    as text of an HTML block holds no HTML. In paragraph text, a code span
    can hold the start tag, which then opens no element, but the lines stay
    all the same.
    """
    n = len(lines)
    both, one = html_block_starts(text, open_both, closed_both)
    # other is True when a parser can read an HTML block that starts on a
    # line above. above_text is True when both parsers read the line above
    # as paragraph text. Below a table header or a delimiter row, a parser
    # can read the lines as rows of a table, which are no paragraph text
    # (tabled).
    other = one and not both
    above_text, tabled, unsure = True, False, False
    code: list[range] = []
    finder = finder or LineFinder(lines)
    j = i + 1
    while j < n:
        blank, indent, raw, kind, delimiter = finder.line_facts(j, width)
        if blank or indent < base:
            break
        indented = indent >= 4 and j <= first_item
        if both:
            j += 1
        elif indented:
            # Paragraph text, or indented code below a block.
            j += 1
        elif raw:
            end = raw_region_end(lines, j, base, None, finder, True)
            unsure = unsure or (other and finder.next(("blank",), lambda text: not text.strip(" \t"), j) < end)
            # A fenced code block holds code, with no HTML, unless a parser
            # reads it as text of an HTML block that starts above. A
            # non-breaking space in front of a fence makes it paragraph text
            # for both parsers.
            fence = lines[j].lstrip(" \t")
            if not other and fence[:1] in "`~" and fence_marker(fence):
                code.append(range(j, end))
            j, above_text = end, False
        else:
            if kind == "html":
                starts = finder.html_block_start(j, above_text)
                other = other or starts
            else:
                starts = kind not in ("text", "shell", "definition", "meta")
            tabled = tabled or kind == "table" or (delimiter and indent < base + 4)
            above_text = not (starts or tabled)
            j += 1
    return j, n if unsure else open_element_end(lines, i, j, text, code, finder)


def closes_fence(line: str, marker: str, base: int) -> bool:
    """True if ``line`` closes a code fence that ``marker`` opened.

    A closing fence repeats the opening character at least as many times and
    has no info string. A line that only starts with the opening characters,
    such as "```bash" inside a "````text" block, does not close the block.
    ``base`` is the first column of the list item that holds the block, or
    0. A line that is indented 4 or more columns past ``base`` is content
    of the block, not a closing fence. Only spaces and tabs can be in front
    of the fence and after it: with a non-breaking space, the line is
    content.
    """
    candidate = line.strip(" \t")
    run = len(candidate) - len(candidate.lstrip(marker[0]))
    deeper = indent_columns(line) - base
    return deeper < 4 and run >= len(marker) and not candidate[run:].strip(" \t")


def is_shell_line(line: str) -> bool:
    """True for a Claude Code shell line: !`command` alone on a line."""
    s = line.strip()
    return len(s) > 3 and s.startswith("!`") and s.endswith("`")


def split_row(row: str) -> list[str]:
    """Split a table row into cell strings without the outer spaces and tabs.

    Any other space character, such as a non-breaking space, stays in the
    cell. Both parsers also remove form feeds and vertical tabs after the
    last "|" of the row, so "a|" and a vertical tab is a row of one cell.
    cmark-gfm keeps them at the end of a last cell with no "|" after it.
    """
    s = row.strip(" \t")
    if s.startswith("|"):
        s = s[1:]
    end = s.rstrip(" \t\v\f")
    if end.endswith("|") and not end.endswith("\\|"):
        s = end[:-1]
    return [cell.strip(" \t") for cell in re.split(r"(?<!\\)\|", s)]


def is_delimiter(cells: list[str]) -> bool:
    return bool(cells) and all(DELIMITER_CELL_RE.fullmatch(cell) for cell in cells)


def is_table_start(lines: list[str], i: int) -> bool:
    """True if ``lines[i]`` is a table header row: the next line is a
    delimiter row with the same number of cells.

    A next line such as "- | -" starts a list item, and a list item ends
    the paragraph above it, so it is not a delimiter row. markdown-it reads
    no delimiter row with a form feed or a vertical tab in it.
    """
    if i + 1 >= len(lines) or "|" not in lines[i] or "|" not in lines[i + 1]:
        return False
    if "\v" in lines[i + 1] or "\f" in lines[i + 1]:
        return False
    if LIST_RE.match(lines[i + 1]):
        return False
    delimiter = split_row(lines[i + 1])
    return is_delimiter(delimiter) and len(split_row(lines[i])) == len(delimiter)


def is_markdown_it_table_start(lines: list[str], i: int, base: int) -> bool:
    """True if markdown-it can read ``lines[i]`` as a table header row.

    markdown-it reads more pairs of lines as a table than
    ``is_table_start`` finds:

    - A header row of one cell, such as "a |", above a delimiter row with
      no "|", such as "---" or ":---". GitHub reads such a pair as a table
      only when the delimiter row has a colon. Without one, GitHub reads a
      heading.
    - A header row that ends with a non-breaking space or another space
      character in ``MARKDOWN_IT_SPACES``. markdown-it removes these
      characters before it counts the cells.

    A delimiter row indented 4 columns past ``base`` is indented code, and
    is not a delimiter row. ``base`` is the first column of the list item
    that holds ``lines[i]``, or 0. Below a header that is not left of
    ``base``, a delimiter row left of ``base`` is a lazy continuation line
    of the paragraph in the item, and no table starts. markdown-it reads a
    table before a list item, so a header on the marker line of the item
    can start a table with such a row.
    """
    if i + 1 >= len(lines) or indent_columns(lines[i + 1]) >= base + 4:
        return False
    if indent_columns(lines[i]) >= base > indent_columns(lines[i + 1]):
        return False
    if is_table_start(lines, i):
        return True
    header = lines[i].strip(MARKDOWN_IT_SPACES)
    row = lines[i + 1]
    if "|" not in header or LIST_RE.match(row) or "\v" in row or "\f" in row:
        return False
    delimiter = split_row(row) if "|" in row else [row.strip(" \t")]
    return len(row.strip(" \t")) > 1 and is_delimiter(delimiter) and len(split_row(header)) == len(delimiter)


def is_delimiter_row(row: str, base: int) -> bool:
    """True if GitHub can read ``row``, a line of a paragraph, as the
    delimiter row of a table.

    Such a row has a colon or a "|", such as ":-", "-|", or "--|--", and is
    no list item. GitHub also takes a form feed or a vertical tab around a
    cell as a space. A row of only "-" is a setext underline, which makes
    the paragraph a heading, but not with a form feed or a vertical tab in
    it: GitHub reads "a" above "-" and a vertical tab as a table. A row
    indented 4 columns past ``base`` is not a delimiter row. ``base`` is the
    first column of the list item that holds the row, or 0.

    GitHub tries such a row once. When the row makes no table, because the
    line above has another number of cells, no later line of the paragraph
    starts a table.
    """
    if indent_columns(row) >= base + 4 or LIST_RE.match(row):
        return False
    cells = [cell.strip(" \t\v\f") for cell in split_row(row)]
    return is_delimiter(cells) and any(mark in row for mark in ":|\v\f")


def github_paragraph_start(lines: list[str], i: int, base: int, stop: int) -> int:
    """Return the index of the first line of the paragraph of GitHub that
    goes on to ``lines[i]``, or ``stop`` when no line from ``lines[stop]``
    to ``lines[i - 1]`` ends a paragraph. ``base`` is the first column of
    the list item that holds the lines, or 0.

    The paragraph goes up to a blank line at most. It starts below an ATX
    heading, a thematic break, a fence, or the first line of an HTML block
    of GitHub that can end a paragraph (types 1 to 6 in CommonMark). No
    paragraph holds these lines unless they have 4 columns of indent past
    ``base``. A fence must have only spaces and tabs in front of it here: a
    non-breaking space makes it paragraph text.
    """
    k = i
    while k > stop:
        text = lines[k - 1].lstrip(" \t")
        if not text:
            break
        if indent_columns(lines[k - 1]) < base + 4 and (
            is_heading_line(text, True)
            or RULE_RE.match(text.rstrip(" \t"))
            or (text[0] in "`~" and fence_marker(text))
            or GITHUB_RAW_TAG_RE.match(text)
            or RAW_START_RE.match(text)
            or GITHUB_HTML[0].match(text)
        ):
            break
        k -= 1
    return k


def is_github_delimiter(row: str, base: int) -> bool:
    """True if GitHub reads ``row`` as the delimiter row of a table of one
    column, below a header row with no "|" (see ``is_delimiter_row``)."""
    return is_delimiter_row(row, base) and len(split_row(row)) == 1


def is_github_table_start(lines: list[str], i: int, base: int) -> bool:
    """True if GitHub reads ``lines[i]``, paragraph text with no "|", as
    the header row of a table of one column (see ``is_github_delimiter``).

    markdown-it reads no table there: it needs a "|" in the header row.
    ``base`` is the first column of the list item that holds ``lines[i]``,
    or 0.
    """
    if i + 1 >= len(lines) or "|" in lines[i] or not lines[i].strip(" \t"):
        return False
    return is_github_delimiter(lines[i + 1], base)


def github_reads_table(lines: list[str], i: int, base: int) -> bool:
    """True if GitHub reads ``lines[i]``, paragraph text, as the header row
    of a table of any number of columns: the next line is a delimiter row
    for GitHub (see ``is_delimiter_row``) with the same number of cells.

    This finds the tables of is_github_table_start() and the tables that
    only GitHub reads because the delimiter row has a form feed or a
    vertical tab in it, as "|-|-|" and a form feed below "a|b". It also
    finds tables that both parsers read.
    """
    if i + 1 >= len(lines) or not lines[i].strip(" \t"):
        return False
    row = lines[i + 1]
    return is_delimiter_row(row, base) and len(split_row(lines[i])) == len(split_row(row))


def has_markdown_it_table(lines: list[str], i: int, j: int, base: int) -> bool:
    """True if markdown-it reads a table in ``lines[i:j]``, lines that start
    as paragraph text. Then the last of these lines are table rows for it.

    A line indented 4 columns past ``base`` starts no table: markdown-it
    reads it as text of the paragraph above, or as indented code. ``base``
    is the first column of the list item that holds the lines, or 0.
    """
    return any(indent_columns(lines[k]) < base + 4 and is_markdown_it_table_start(lines, k, base) for k in range(i, j))


def ends_in_item_text(lines: list[str]) -> bool:
    """True if the last of ``lines`` is less than 4 columns past the text
    column of a list item that starts on a line above it and can be open
    at the last line, and holds a paragraph at its end when it is read in
    that item (see quote_line_has_no_paragraph()), as paragraph text or a
    list item with text. Then the line can end in a paragraph of that
    item, and is no indented code there.

    Each line is read in the open item with the largest text column at or
    left of its indent. When that column is at most 3 columns left of the
    line, the line can start a block there, as "    # b" in "10. a", a
    heading that ends the paragraph. Further left, the line is indented
    code, or lazy text below a paragraph.

    A line that is not blank and is left of the text column of an item
    ends the item, unless it is lazy text of a paragraph. It can be lazy
    text only directly below a line that can end in a paragraph, and only
    when it starts no block below paragraph text: a line that does, read
    in its item (see starts_block_below_text()), ends each item that it is
    left of, as "# h" below "- a". A line can end in a paragraph when it
    holds one, read in its item, or when it is directly below such a line
    and starts no block there, as "    b" or "*". So below "- ```" or
    "- # a", the line "x" ends the item, and below "- a", it does not.

    A list item line left of the text column of an open item, and less
    than 4 columns past the block that holds it, starts a list in both
    readings, also "2." or an empty list item: the item does not hold the
    line, so the line goes on with no paragraph of it, and it ends each
    item that it is left of. In "- a", "100. a", "", "    y", "y" is
    indented code. A list item line in the item that starts no block below
    paragraph text, as "  2. b" below "- a", is paragraph text. markdown-it
    ends an item whose text is 5 or more columns past its block at a line
    with 4 columns of indent past that block that starts a block, as
    "    #" below "100. a", where GitHub reads lazy text (see ends_item in
    reflow_lines()). The function reads such a line as lazy text, so the
    item stays open. Where the function cannot tell, the item stays open,
    so the result is True more often than the parsers need.

    Each text column goes on the stack and off it once, and a line looks
    up at most 4 columns, so the time is linear in the length of the
    lines.
    """
    indent_last = indent_columns(lines[-1])
    text_last = lines[-1].lstrip(" \t")
    # The text columns of the list items that can be open, smallest first,
    # and the same columns as a set.
    stack: list[int] = []
    open_columns: set[int] = set()
    # Whether the line above can end in a paragraph.
    paragraph = False
    for line in lines[:-1]:
        text = line.lstrip(" \t")
        if not text:
            paragraph = False
            continue
        indent = indent_columns(line)
        held = next((column for column in range(indent, indent - 4, -1) if column in open_columns), 0)
        # The indent of the line past its item: 4 means 4 or more.
        past = min(indent - held, 4)
        read = " " * past + text
        found = item_columns(line)[0] if past < 4 else []
        starts = (
            (past < 4 and starts_block_below_text(read))
            or not paragraph
            or bool(found and stack and stack[-1] > indent)
        )
        if starts:
            while stack and stack[-1] > indent:
                open_columns.discard(stack.pop())
            stack.extend(found)
            open_columns.update(found)
        paragraph = not quote_line_has_no_paragraph("> " + read) or (paragraph and not starts)
    return any(
        column in open_columns
        for column in range(indent_last - 3, indent_last + 1)
        if column > 0 and not quote_line_has_no_paragraph("> " + " " * (indent_last - column) + text_last)
    )


def item_columns(line: str) -> tuple[list[int], str]:
    """Return the text column of each list item that starts on ``line``,
    and the text of the last one.

    A list item can start with another one, as in "- - a" or "1. - a",
    where the text columns are 2 and 4, and 3 and 5. The text column of an
    item with no text is one column past its marker, and so is the text
    column of an item whose marker has more than 4 columns of spaces or
    tabs after it: those columns start indented code in the item, so its
    text starts with a space or a tab. A tab goes to the next multiple of 4
    columns. ``line`` holds no line end.
    """
    # The loop reads each character of the line a fixed number of times, so
    # a line with many markers takes linear time. ``offset`` is the index
    # where the text of the last item starts, and ``column`` its column.
    found: list[int] = []
    offset = 0
    column = 0
    # For "-", "*", and "_": the index past the last character of the line
    # that is not that character, a space, or a tab.
    rule_starts: dict[str, int] = {}

    def is_rule(start: int) -> bool:
        """True if ``line[start:]`` is a thematic break."""
        first = NOT_BLANK_RE.search(line, start)
        char = line[first.start()] if first else ""
        if char not in ("-", "*", "_"):
            return False
        if char not in rule_starts:
            rule_starts[char] = len(line.rstrip(" \t" + char))
        return start >= rule_starts[char] and line.count(char, start) >= 3

    while not is_rule(offset):
        item = ITEM_START_RE.match(line, offset)
        if not item:
            break
        marker_end, gap_end = item.end(2), item.end(3)
        if gap_end == marker_end and gap_end < len(line):
            break
        start = tab_column(line[offset:marker_end], column)
        if gap_end == len(line):
            found.append(start + 1)
            return found, ""
        end = tab_column(line[marker_end:gap_end], start)
        if end - start > 4:
            found.append(start + 1)
            return found, line[marker_end + 1 :]
        found.append(end)
        offset, column = gap_end, end
    return found, line[offset:]


def continues_table(lines: list[str], i: int, width: int, strict: bool) -> bool:
    """True if ``lines[i]``, directly below a table, is a row of that table.

    In GitHub Flavored Markdown a table goes on to a blank line, or to the
    start of a heading, a fence, a quote, a list, a thematic break, or an
    HTML block, as a comment. Every other line is a row, with or without a
    ``|``. A tag of type 7, as "<i>b</i>", starts no HTML block there, as
    below paragraph text, so its line is a row for both parsers.

    line_kind() reads some text lines as a heading, which keeps their lines
    in a paragraph. Without ``strict``, such a line ends the rows, as the
    script reads blocks. With ``strict``, it is a row, as in markdown-it and
    GitHub: a heading needs a space or a tab after its "#" characters. So a
    line that starts with "#" and a non-breaking space is a row. Each line
    that ends the rows with ``strict`` also ends them without it.
    """
    kind = line_kind(lines, i, width)
    if kind == "rule":
        return not RULE_RE.match(lines[i].strip(" \t"))
    if kind == "html":
        return not starts_raw_region(lines[i]) and not html_block_starts(lines[i].lstrip(" \t"), True, False)[1]
    if not strict:
        return kind not in ("blank", "fence", "heading", "quote", "list", "marker", "html")
    text = lines[i].lstrip(" \t")
    if kind == "heading":
        return not re.match(r"#{1,6}(?:[ \t]|$)", text)
    return kind not in ("blank", "fence", "quote", "list", "marker", "html")


def header_region_end(
    lines: list[str],
    i: int,
    base: int,
    width: int,
    item: bool,
    finder: LineFinder | None = None,
    indents: list[int] | None = None,
    next_text: list[int] | None = None,
) -> int:
    """Return the end of the lines that stay as they are below ``lines[i]``,
    the line directly above a table delimiter row.

    These lines stay when markdown-it reads ``lines[i]`` as a table
    header, or would read it so after a rewrite, and GitHub reads another
    block, such as a list item, a quote, or a heading. markdown-it tries
    its table rule before its other block rules, so it reads a line such as
    "- a | b" above "--- | ---" as a table header, where GitHub reads a list
    item. The two parsers then read the lines below in different ways too.

    The table of markdown-it goes on to a blank line, to a line left of
    ``base``, or to the start of another block (see ``continues_table``).
    ``base`` is the first column of the list item that holds ``lines[i]``,
    or 0. So the end is after the rows of that table.

    ``item`` is True when ``lines[i]`` starts a list item for GitHub, and
    markdown-it reads the whole line, with the list marker, as the table
    header. The item of GitHub goes on past blank lines, over the lines
    indented past its marker, and markdown-it can read such a line as
    indented code. So the end is then after the blank lines and the
    indented lines below the rows too. A fence or a
    raw HTML region among those lines goes on to its closing line for
    markdown-it, which has no list item there. So the end is after that
    closing line. A line indented 4 columns past ``base`` opens no such
    region: it is indented code.

    Without the ``strict`` reading of ``continues_table``, the rows end at
    each line that the script reads as another block. With it, they end
    only where markdown-it and GitHub start another block. The end is the
    later of the two ends, so the lines that stay include the lines of each
    reading. ``finder`` is a LineFinder for ``lines``, or None.

    Below nested list items with a table header on the line of each item,
    the lines below each item go on to the end of the list. ``indents``
    holds the indent of each line, or -1 for a blank line, or is None.
    ``next_text`` holds for each line the index of the first line from it
    that is not blank, or ``len(lines)``, or is None. With them, a line or
    a run of blank lines takes the same time for each item, not a time that
    grows with the indent of the line or the length of the run, and only a
    line less than 4 columns past ``base`` is read for a region.
    """
    n = len(lines)
    margin = indent_columns(lines[i])
    end = i + 2

    def indent_of_line(k: int) -> int:
        if indents is not None:
            return indents[k]
        return indent_columns(lines[k]) if lines[k].strip(" \t") else -1

    for strict in (False, True):
        # The delimiter row can be "---", which continues_table() reads as
        # a rule.
        j = i + 2
        while j < n and indent_columns(lines[j]) >= base and continues_table(lines, j, width, strict):
            j += 1
        while item and j < n and (indent_of_line(j) < 0 or indent_of_line(j) > margin):
            # A blank line opens no region.
            if indent_of_line(j) < 0:
                j = next_text[j] if next_text is not None else j + 1
                continue
            opens = indent_of_line(j) < base + 4 and starts_raw_region(lines[j])
            k = raw_region_end(lines, j, base, None, finder) if opens else j + 1
            end = max(end, open_element_end(lines, j, k, finder=finder) if opens else k)
            j = k
        end = max(end, j)
    return end


def ends_lazy_region(line: str) -> bool:
    """True if ``line``, a line with less than 4 columns of indent, ends a
    paragraph in both readings of lazy_region_end(), and no paragraph is
    open below it: an ATX heading, or a quote line whose text past its quote
    markers is blank, a thematic break, an ATX heading, a fence line, or a
    list item that ends a paragraph and holds none (see
    quote_ends_with_no_paragraph()). In both readings a quote line starts or
    continues a quote and ends the paragraph.
    """
    text = line.lstrip(" \t")
    return is_heading_line(text, True) or (text[:1] == ">" and quote_ends_with_no_paragraph(text))


def suffix_minima(values: list[int]) -> list[int]:
    """Return, for each index p of ``values``, the least of ``values[p:]``."""
    least = list(values)
    for p in range(len(least) - 2, -1, -1):
        least[p] = min(least[p], least[p + 1])
    return least


def lazy_region_end(
    lines: list[str],
    i: int,
    column: int,
    finder: LineFinder | None = None,
    indents: list[int] | None = None,
    margin: int | None = None,
    ends: list[bool] | None = None,
) -> int:
    """Return the end of the lines that stay as they are from ``lines[i]``.

    ``lines[i]`` is a line of paragraph text left of ``column``, the text
    column of a list item. Directly below an open paragraph of the item, a
    Markdown parser reads the line as a lazy continuation line of that
    paragraph, and the item goes on. Below any other block, the line starts
    a paragraph below the list. The script cannot always tell which block
    ends the item. The two readings put the lines below in different blocks:
    a line indented past ``lines[i]`` can be in the item, or it can be text
    or indented code below the list.

    So the end is at the first line that is not indented past ``lines[i]``
    and is directly below a blank line. Below a line that is not blank, a
    line can be a lazy continuation line again. An ATX heading with less
    than 4 columns of indent that is not indented past ``lines[i]`` is an
    end too: it ends a paragraph in both readings. So is a quote line there
    that ends a paragraph (see ends_lazy_region()). A fence or a raw HTML
    region among the lines goes on to its closing line in both readings.

    ``lines[i]`` can also be the line with the least indent of a reference
    definition that markdown-it and GitHub read in different ways (see
    definition_end()). ``column`` is then the text column of the list item
    that holds the definition, or 0. The two parsers can put the lines below
    in different blocks in the same way. At the end, both read the same
    blocks again: no paragraph is open there, and the line ends each list
    item that is indented past it.

    For a line ``k`` in these lines that is not left of ``lines[i]``, the
    end is the same or before. So the caller need not call the function for
    ``k``. ``finder`` is a LineFinder for ``lines``, or None. ``indents``
    holds the indent of each line in columns, or -1 for a blank line, or
    is None. A read of an indent from the line takes time in proportion to
    the indent.

    ``margin`` is the indent in columns that an end must not pass, or None
    for the indent of ``lines[i]``. When the two readings differ only in a
    paragraph that a quote above ``lines[i]`` can hold at its end, a blank
    line ends that paragraph and the quote in both readings. Then each line
    directly below a blank line is an end, and the caller passes
    sys.maxsize.

    ``ends`` holds for each line whether ends_lazy_region() is True for it
    and its indent is less than 4 columns, or is None. A read of a quote
    line takes time in proportion to its length, and below nested list
    items, the scans from each item can read each line below it.
    """
    n = len(lines)

    def indent_of_line(k: int) -> int:
        if indents is not None:
            return indents[k]
        return indent_columns(lines[k]) if lines[k].strip(" \t") else -1

    if margin is None:
        margin = indent_columns(lines[i])
    j = i
    while j < n:
        line = lines[j]
        indent = indent_of_line(j)
        if indent < 0:
            j += 1
            continue
        heading = indent < 4 and (ends[j] if ends is not None else ends_lazy_region(line))
        if j > i and indent <= margin and (heading or indent_of_line(j - 1) < 0):
            break
        end = j + 1
        # A fence opens in the item at less than 4 columns past ``column``,
        # and below the list at less than 4 columns. A line indented past
        # both is read for no region: below nested list items, each line is
        # indented past the item above, and a read of each line would take
        # time in proportion to its indent.
        if indent < max(column, 0) + 4 and starts_raw_region(line):
            if indent < column + 4:
                end = max(
                    end, open_element_end(lines, j, raw_region_end(lines, j, column, None, finder), finder=finder)
                )
            if indent < 4:
                end = max(end, open_element_end(lines, j, raw_region_end(lines, j, 0, None, finder), finder=finder))
        j = end
    return j


def markdown_it_rejects(destination: str) -> bool:
    """True if markdown-it rejects ``destination``, the link destination of
    a reference definition as it is in the source, with the spaces in front
    of it and its angle brackets.

    markdown-it decodes the escapes and the entities in one pass, and
    rejects a "javascript:", "vbscript:", "file:", or "data:" link, except a
    "data:" link to a GIF, PNG, JPEG, or WebP image. Then the definition is
    paragraph text for it. So an escaped "&" starts no entity, and an entity
    without its ";" stays as it is.
    """

    def decode(match: re.Match[str]) -> str:
        entity = match.group()
        if match.group(1):
            return match.group(1)
        if entity[1] != "#":
            return html.entities.html5.get(entity[1:], entity)
        code = int(entity[3:-1], 16) if entity[2] in "xX" else int(entity[2:-1])
        # markdown-it does not decode the number of a control character, a
        # surrogate, or a noncharacter, or a number past the last character.
        invalid = (
            code < 9
            or code == 11
            or 14 <= code < 32
            or 127 <= code < 160
            or 0xD800 <= code < 0xE000
            or 0xFDD0 <= code < 0xFDF0
            or code & 0xFFFE == 0xFFFE
            or code > 0x10FFFF
        )
        return entity if invalid else chr(code)

    url = destination.strip(" \t")
    if url.startswith("<"):
        url = url[1:-1]
    url = UNESCAPE_RE.sub(decode, url).strip().lower()
    return bool(BAD_SCHEME_RE.match(url)) and not IMAGE_DATA_RE.match(url)


def ref_def_end(
    lines: list[str], i: int, width: int, md_base: int | None = None, first: str | None = None
) -> int | None:
    """Return the end of the lines of the reference definition at line ``i``,
    or None when the lines there are no definition but paragraph text. See
    ref_def_read().
    """
    return ref_def_read(lines, i, width, md_base, first)[0]


def ref_def_read(
    lines: list[str], i: int, width: int, md_base: int | None = None, first: str | None = None
) -> tuple[int | None, int, int]:
    """Return the end of the lines of the reference definition at line ``i``,
    or None when the lines there are no definition but paragraph text, and
    the index of the first and of the last line of its title, valid or not.
    When no title starts, both indexes are the same line.

    The destination of a definition can be on the line below the label, and
    its title can start on the line of the destination or on the line below
    it. Only the lines of a valid definition count: the lines below them are
    blocks of their own. ``first`` is the text of the definition up to the
    end of ``lines[i]`` when its label starts on a line above (see
    label_end_line()), or None.

    The two parsers read some definitions in different ways. With
    ``md_base`` unset, the lines are read as GitHub reads them: a label of
    more than 999 characters starts no definition. When ``md_base`` is set,
    the lines are read as markdown-it reads them in a block whose first
    column is ``md_base``. Then a label of only white space, such as a
    non-breaking space, starts no definition, a table header ends the
    definition, and some destinations are not valid (see
    markdown_it_rejects()).
    """
    k, line = i, lines[i] if first is None else first
    label = REF_DEF_RE.match(line)
    if not label:
        return None, i, i
    # GitHub rejects a label of more than 999 characters. The check counts
    # UTF-8 bytes, which are at least as many. When the two readings differ,
    # the caller keeps the lines, so a label that is too long here is safe.
    if md_base is None and len(label.group(1).strip()[1:-2].encode("utf-8")) > 999:
        return None, i, i
    if md_base is not None and not label.group(1).strip()[1:-2].strip(MARKDOWN_IT_SPACES + "\ufeff"):
        return None, i, i
    start = label.end(1)
    if not line[start:].strip():
        k += 1
        if not continues_definition(lines, k, width, md_base):
            return None, i, i
        line, start = lines[k], 0
    destination = (GITHUB_REF_DESTINATION_RE if md_base is None else REF_DESTINATION_RE).match(line, start)
    if md_base is None and not destination and GITHUB_ANGLE_START_RE.fullmatch(line, start):
        while continues_definition(lines, k + 1, width):
            k += 1
            line, start = lines[k], 0
            destination = GITHUB_ANGLE_END_RE.match(line)
            if destination or not GITHUB_ANGLE_LINE_RE.fullmatch(line):
                break
    if not destination or (md_base is not None and markdown_it_rejects(destination.group())):
        return None, k, k
    rest = line[destination.end() :]
    if not rest.strip(" \t"):
        # A title below the destination is optional: when it is not valid,
        # the definition ends at the destination.
        if not continues_definition(lines, k + 1, width, md_base):
            return k + 1, k + 1, k + 1
        indent = len(lines[k + 1]) - len(lines[k + 1].lstrip(" \t"))
        title_end, last = ref_title_end(lines, k + 1, indent, width, md_base)
        return k + 1 if title_end is None else title_end, k + 1, last
    # A title on the line of the destination must be valid, and spaces must
    # come before it. ``rest`` is the end of ``lines[k]``, also when ``line``
    # is ``first``.
    if rest[:1] not in " \t":
        return None, k, k
    title_end, last = ref_title_end(lines, k, len(lines[k]) - len(rest.lstrip(" \t")), width, md_base)
    return title_end, k, last


def definition_end(
    lines: list[str], i: int, width: int, base: int, first: str | None = None
) -> tuple[int | None, bool]:
    """Return the end of the lines of the reference definition at line
    ``i``, and True if markdown-it and GitHub read these lines in different
    ways. ``base`` is the first column of the list item that holds the line,
    or 0. See ref_def_read() for ``first``.

    The end is None when both parsers read paragraph text there. When the
    readings differ, one parser can read paragraph text or a table below a
    shorter definition, and the end covers the lines of both readings.

    The readings also differ when both parsers read the same definition,
    but not the line below it. GitHub reads a definition as text of a
    paragraph, and takes it out of the paragraph when the paragraph ends.
    So for GitHub the paragraph goes on in the line below, unless that line
    starts a block that ends a paragraph. markdown-it reads the definition
    as a block of its own. Both read the line below in the same way when it
    is a blank line, paragraph text, a heading, a fence, a quote, another
    definition, or a list item with text and a bullet or the number 1 (see
    ends_paragraph()), in the block of the definition. Any other line counts
    as read in different ways, such as indented code, a line left of the
    list item, a table, an empty list item, "2. x", or "---". GitHub also
    ends a list item that holds only definitions at the line below two
    blank lines, and markdown-it does not. So two blank lines below a
    definition in a list item count as read in different ways too.
    """
    github = ref_def_end(lines, i, width, None, first)
    markdown_it = ref_def_end(lines, i, width, base, first)
    if github != markdown_it:
        return max(end for end in (github, markdown_it, i + 1) if end is not None), True
    if github is None or github >= len(lines):
        return github, False
    if not lines[github].strip(" \t"):
        below = lines[github + 1 : github + 2]
        return github, base > 0 and bool(below) and not below[0].strip(" \t")
    kind = line_kind(lines, github, width)
    alike = (
        kind
        in (
            "text",
            "meta",
            "shell",
            "definition",
            "ref",
            "heading",
            "fence",
            "quote",
            "math",
        )
        or (kind == "list" and ends_paragraph(lines[github], True))
    ) and base <= indent_columns(lines[github]) < base + 4
    return github, not alike


def ref_title_end(lines: list[str], k: int, start: int, width: int, md_base: int | None) -> tuple[int | None, int]:
    """Return the end of the title of a reference definition that starts at
    column ``start`` of line ``k``, or None when no valid title starts there,
    and the index of the last line of the title, valid or not.

    A title can cross line ends, but not a blank line or a line that starts
    another block. Only spaces can follow it on its last line. See
    ref_def_end() for ``md_base``. GitHub reads the title in another way
    (see github_title()).
    """
    head = lines[k][start : start + 1]
    if head not in TITLE_BODY_RE:
        return None, k
    if md_base is None:
        title, last, rest = github_title(lines, k, start, width)
        return (last + 1 if title is not None and not rest.strip(" \t") else None), last
    close = ")" if head == "(" else head
    body = lines[k][start + 1 :]
    while True:
        found = TITLE_BODY_RE[head].match(body)
        end = found.end() if found else 0
        if body[end : end + 1] == close:
            return (k + 1 if not body[end + 1 :].strip(" \t") else None), k
        if body[end : end + 1] == "(":
            return None, k
        if not continues_definition(lines, k + 1, width, md_base):
            return None, k
        k += 1
        body = lines[k]


def github_title(
    lines: list[str], k: int, start: int, width: int, stop: int | None = None
) -> tuple[str | None, int, str]:
    """Read the title that starts at column ``start`` of line ``k`` as
    GitHub reads it. Return the title with its quotes, or None when no
    closing quote ends it; the index of its last line; and the text after
    it on that line.

    GitHub ends the title at the last closing quote that it can reach. A
    backslash can be an escape or text, so in '" a\\" b' the title is
    '" a\\"', and in '" a\\" b" c' it is '" a\\" b"'. On a line of its own,
    '" a\\"' is a valid title for GitHub, and markdown-it reads no title
    there. The title can go on over the lines of the paragraph that holds
    the definition: the lines that continues_definition() allows, or, with
    ``stop``, the lines above line ``stop``. GitHub removes the spaces and tabs at the start of
    each line of a paragraph. Without a closing quote, the last line is
    the last line that a reading can get to.
    """
    head = lines[k][start]
    close = ")" if head == "(" else head
    parts: list[str] = []  # the text of each line of the title
    text = lines[k][start + 1 :]
    # The indexes in ``text`` that a reading of the title can get to. Each
    # index is reached from a smaller one, so the scan ends past the last.
    reach = {0}
    found: tuple[int, int, int] | None = None  # line, part, index in text
    while True:
        top, p = 0, 0
        while p < len(text) and p <= top:
            if p in reach:
                if text[p] == close:
                    found = (k, len(parts), p)
                elif not (head == "(" and text[p] == "("):
                    reach.add(p + 1)
                    top = p + 1
                    if text[p] == "\\" and text[p + 1 : p + 2] in ASCII_PUNCTUATION:
                        reach.add(p + 2)
                        top = p + 2
            p += 1
        parts.append(text)
        goes_on = k + 1 < stop if stop is not None else continues_definition(lines, k + 1, width)
        if len(text) not in reach or not goes_on:
            break
        k += 1
        text, reach = lines[k].lstrip(" \t"), {0}
    if found is None:
        return None, k, ""
    line, part, index = found
    return head + "\n".join(parts[:part] + [parts[part][: index + 1]]), line, parts[part][index + 1 :]


def stray_title(lines: list[str], i: int, width: int) -> str | None:
    """Return the title that GitHub gives the reference definition at line
    ``i`` although the title is not valid, or None.

    When other text follows a title on its last line, the definition ends
    at the destination, and the lines of the title are paragraph text. But
    when the title starts on the line below the destination, GitHub still
    gives the definition that title, with the line ends in it (see
    github_title()). markdown-it gives such a definition no title. The
    lines up to the next blank line count: the paragraph ends there or
    above, so the comparison of the titles of two wraps sees every line
    that the title can take.
    """
    end, first, _ = ref_def_read(lines, i, width)
    if end is None or end != first or first == len(lines):
        return None
    start = len(indent_of(lines[first]))
    if lines[first][start : start + 1] not in TITLE_BODY_RE:
        return None
    stop = next((k for k in range(first, len(lines)) if not lines[k].strip(" \t")), len(lines))
    return github_title(lines, first, start, width, stop)[0]


def label_end_line(lines: list[str], i: int, width: int, first: str | None = None, base: int = 0) -> int:
    """Return the index of the line where the label of a reference
    definition ends, when the label starts on ``lines[i]`` and crosses a
    line end, as "[a" above "b]: /u". Else return ``i``. ``first`` is the
    text of ``lines[i]`` in its block, such as the text of a list item
    without its marker, or None for the whole line.

    The label goes on over the lines that continues_definition() allows for
    GitHub. It ends at the first "[" or "]" that no backslash escapes, which
    must be the "]" of "]:" for a definition. A backslash at the end of a
    line is text of the label.

    In a list item, ``base`` is the text column of the item. A line
    indented 4 columns or more is text for continues_definition(), but a
    line in the item less than 4 columns past ``base`` is read from
    ``base``, as "```" in "- [a" above "    ```", which opens a fence in the
    item. When the line there ends a paragraph, the label ends. A tab in the
    indent of the line goes to the next multiple of 4 columns, as "\\t```"
    below "- [a", which is "```" 2 columns past ``base``.
    """
    line = lines[i] if first is None else first
    start = LABEL_START_RE.match(line)
    if not start or REF_DEF_RE.match(line):
        return i
    k, text = i, line[start.end() :]
    while LABEL_LINE_RE.fullmatch(text):
        if not continues_definition(lines, k + 1, width):
            return i
        below = lines[k + 1]
        columns = indent_columns(below)
        if max(4, base) <= columns < base + 4:
            inside = " " * (columns - base) + below.lstrip(" \t")
            if not continues_definition([inside], 0, width):
                return i
        k += 1
        text = lines[k]
    return k if k > i and REF_DEF_RE.match("\n".join([line] + lines[i + 1 : k + 1])) else i


def continues_definition(lines: list[str], k: int, width: int, md_base: int | None = None) -> bool:
    """True if ``lines[k]`` can be a line of the reference definition above
    it: it is not blank, and it starts no block that ends the definition.

    A line of "=" or of "--" ends no definition, but "---" and an empty list
    item "-" do. So does a heading, but not "#" and a non-breaking space,
    which line_kind() reads as a heading and the parsers read as text. A
    line with only a non-breaking space is not blank.
    See ref_def_end() for ``md_base``. A line with a "|" that starts no table is
    text. So is a line indented 4 columns past the block: no block starts
    there. For GitHub, the block starts at column 0, which counts more lines
    as text in a list item. markdown-it ends a definition at any list item.
    GitHub reads a definition as text of a paragraph, and below paragraph
    text a list starts only at an item that has text and a bullet or the
    number 1. So for GitHub, "2) x", "*", and "1." go on with the
    definition.
    """
    if k >= len(lines) or not lines[k].strip(" \t"):
        return False
    if indent_columns(lines[k]) >= (md_base or 0) + 4:
        return True
    if md_base is not None and is_markdown_it_table_start(lines, k, md_base):
        return False
    kind = line_kind(lines, k, width)
    if kind == "heading":
        return not is_heading_line(lines[k].lstrip(" \t"), True)
    if kind == "table":
        return md_base is not None or not is_table_start(lines, k)
    if kind == "rule":
        return not RULE_RE.match(lines[k].strip(" \t")) and not MARKER_RE.match(lines[k])
    if md_base is None and kind in ("list", "marker"):
        item = LIST_RE.match(lines[k])
        number = item.group(2)[:-1] if item else ""
        return not (item and item.group(4).strip(" \t") and (not number or int(number) == 1))
    return kind in TITLE_KINDS


def ends_lazy_text(line: str) -> bool:
    """True if ``line`` ends a quote in both readings when it is below
    paragraph text of the quote and is not a line of the quote. Both
    parsers then start a block at ``line``: a blank line, or a line with
    less than 4 columns of indent that starts a block below paragraph text
    (see starts_block_below_text()) or is a list item of any kind. Inside
    the quote, a list item with no text or with a number other than 1 is
    text of the paragraph (see ends_paragraph()).
    """
    return ends_paragraph(line, True) or (
        indent_columns(line) < 4
        and (starts_block_below_text(line) or bool(LIST_RE.match(line) or MARKER_RE.match(line.strip(" \t"))))
    )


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
    if MARKER_RE.match(line):
        return "marker"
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


def indented_text_end(lines: list[str], i: int, base: int | None) -> int:
    """Return the end of the lines that stay as they are because of
    ``lines[i]``, the line directly below paragraph text that the script
    does not join to that text, or 0 when no lines stay.

    A line indented 4 columns past ``base`` is text of the paragraph for a
    Markdown parser, whatever it holds: indented code cannot start below
    paragraph text, and no other block starts at that indent. So "    ```"
    there opens no fence, and a code span can go on past it. The script
    reads such a line as another block. So the lines from ``lines[i]`` on
    stay as they are, up to the next blank line, and the caller keeps the
    paragraph too where a code span can cross into them. ``base`` is the
    first column of the list item that holds the paragraph, or 0. It is
    None when the script cannot tell that block.
    """
    n = len(lines)
    if base is None or i >= n or not lines[i].strip(" \t") or indent_columns(lines[i]) < base + 4:
        return 0
    while i < n and lines[i].strip(" \t"):
        i += 1
    return i


def wrap_once(text: str, first: str, rest: str, width: int) -> list[str]:
    """Wrap ``text`` to ``width`` columns.

    ``first`` is the prefix of the first line and ``rest`` the prefix of
    every other line. A line after the first must not start a block: when
    the next word would start one, words move down from the line above. If
    none of the ``MAX_EARLIER_BREAKS`` breaks before it helps, the line
    stays as it is, and ``wrap_block`` rejects the result.
    """
    words: list[tuple[int, str]] = []  # spaces before the word, the word
    position = 0
    for start, end in word_spans(text):
        words.append((start - position, text[start:end]))
        position = end
    if not words:
        return [first.rstrip()]

    def fill(start: int, prefix: str, stop: int = len(words)) -> tuple[int, str]:
        """Build the line that starts at word ``start``.

        Return the index after its last word, and the line.
        """
        line = prefix + words[start][1]
        used = columns(line)
        sizes = [len(line)]  # the length of the line after each word
        end = start + 1
        while end < stop:
            gap, word = words[end]
            need = columns(word)
            if used + gap + need > width:
                # Use one space when the source gap is wider and only the
                # gap keeps the word off this line. A second run then sees
                # the same line.
                gap = 1
                if used + gap + need > width:
                    break
            line += " " * gap + word
            used += gap + need
            sizes.append(len(line))
            end += 1
        # A line must not end with a backslash: before a line end it makes
        # a hard break, and the backslash is not shown. So the word with
        # the backslash goes to the next line, and so does each word before
        # it that ends with a backslash too.
        while start + 1 < end < len(words) and ends_with_backslash(words[end - 1][1]):
            end -= 1
        return end, line[: sizes[end - start - 1]]

    def unsafe(line: str) -> bool:
        return line_kind([line], 0, width) != "text"

    rows: list[tuple[int, int, str]] = []  # first word, index after last, line
    start = 0
    while start < len(words):
        end, line = fill(start, rest if rows else first)
        if rows and unsafe(line):
            above = rows[-1][0]
            above_prefix = rest if len(rows) > 1 else first
            for earlier in range(start - 1, max(above, start - 1 - MAX_EARLIER_BREAKS), -1):
                new_end, candidate = fill(earlier, rest)
                above_end, above_line = fill(above, above_prefix, stop=earlier)
                if above_end == earlier and not unsafe(candidate):
                    rows[-1] = (above, above_end, above_line)
                    start, end, line = earlier, new_end, candidate
                    break
        rows.append((start, end, line))
        start = end
    return [line for _, _, line in rows]


def wrap(text: str, first: str, rest: str, width: int) -> list[str] | None:
    """Wrap ``text`` to ``width`` columns with ``wrap_once``, so that a
    second run gives the same lines.

    A line keeps the source gap of more than one space between two words.
    At a line break, a second run sees one space in place of that gap, and
    can break the lines in another way, for example when a word moved down
    to the next line above. So the text that a second run sees is wrapped
    again. If that gives other lines, the same check is done on them. If
    they change again, return None: the caller keeps the source lines.
    """
    result = wrap_once(text, first, rest, width)
    for _ in range(2):
        again = " ".join(line[len(rest if k else first) :].strip(" \t") for k, line in enumerate(result))
        if again == text:
            return result
        retry = wrap_once(again, first, rest, width)
        if retry == result:
            return result
        text, result = again, retry
    return None


def wrap_block(
    parts: list[str],
    first: str,
    rest: str,
    width: int,
    below: list[str],
    container: int,
    outer: Iterable[int] = (),
    above: str = "",
    state: tuple[bool, bool, bool] = (False, False, False),
    lazy: bool = False,
) -> list[str] | None:
    """Wrap the source lines of one paragraph or one list item.

    A source line that ends with a hard break ends a wrapped line too.
    Return None when joining the lines would change text (see
    ``keeps_line_ends``), when two source lines are a table header row and
    its delimiter row for markdown-it (see ``is_markdown_it_table_start``),
    when a source line or a wrapped line is a delimiter row for GitHub (see
    ``is_delimiter_row``),
    when a second run would wrap the lines in another way (see ``wrap``),
    when the wrapped lines would not be read as one block of prose again,
    or when they change the text of a link title, of a link destination in
    angle brackets, of the alt text of an image, or of a "code" or a "pre"
    element in HTML (see ``link_titles``, ``angle_destinations``,
    ``image_alts``, and ``raw_code_texts``); the caller then keeps the
    source lines. ``below`` holds the
    source line under the block, if there is one: a wrapped last line must
    not become the header row of a table whose delimiter row is that line.
    ``container`` is the first column of the list item that holds the
    block, or 0. ``outer`` holds the first columns of the list items that
    are open (see ``keeps_line_ends``). ``above`` is the line directly
    above the block, or "": the block can be lazy text of a paragraph in a
    quote there, and a link can start in that line (see
    ``angle_destinations``). ``state`` is the link state at the end of
    that line (see ``link_state``). A blank line in ``below`` tells that no
    line of the paragraph goes on below the block. ``lazy`` tells that the
    block can be lazy text of a list item or a quote in a quote above it
    (see ``plain_destinations``).
    """
    if keeps_line_ends(parts, container, outer):
        return None
    # The label of a reference definition can go over more than one line,
    # as "[a" above "b]: /u", and the script reads such a definition as
    # paragraph text. Joined with "foo" below it, the lines would be
    # "[a b]: /u foo", which is no definition.
    label = REF_DEF_RE.match("\n".join(parts))
    if label and "\n" in label.group(0):
        return None
    # Such a pair is a one-column table, such as "a |" above ":---", which
    # is_table_start() does not find. GitHub reads it as a table too when
    # the delimiter row has a colon, and it reads "a" above ":---" as one.
    # GitHub also reads a table where the delimiter row has a form feed or
    # a vertical tab in it (see github_reads_table()).
    if any(
        is_markdown_it_table_start(parts, k, container) or github_reads_table(parts, k, container)
        for k in range(len(parts) - 1)
    ):
        return None
    # A delimiter row that makes no table stops a table below it in the
    # paragraph of GitHub, which can go on past the block, for example past
    # a line "$$" that the script reads as math. Joined, the row is gone.
    if any(is_delimiter_row(part, container) for part in parts):
        return None
    # The paragraph can go on below the block: past a line that the script
    # reads as another block, such as "[a]: /u" below "a\ ", or on a lazy
    # line below a quote. A backslash at the end of the last line is then a
    # hard line break, and the rewrite would remove the spaces after it.
    last = parts[-1].rstrip(" \t")
    if last != parts[-1] and ends_with_backslash(last):
        return None
    out: list[str] = []
    chunk: list[str] = []
    chunk_ends: set[int] = set()  # indexes in ``out`` of the last line of each chunk

    def flush(tail: str) -> bool:
        """Wrap the lines in ``chunk``, and put ``tail`` at the end of the
        last line. Return False if ``wrap`` cannot."""
        text = " ".join(part.strip(" \t") for part in chunk if part.strip(" \t"))
        wrapped = wrap(text, rest if out else first, rest, width)
        if wrapped is None:
            return False
        wrapped[-1] += tail
        out.extend(wrapped)
        chunk_ends.add(len(out) - 1)
        chunk.clear()
        return True

    for raw in parts:
        chunk.append(raw)
        if HARD_BREAK_RE.search(raw):
            text = raw.rstrip(" \t")
            tail = raw[len(text) :]
            # Two spaces make the hard break. But markdown-it keeps a tab in
            # front of the last spaces as text, and a backslash takes the
            # space or tab after it as text. Then the line keeps its spaces
            # and tabs.
            if tail and "\t" not in tail and not ends_with_backslash(text):
                tail = "  "
            if not flush(tail):
                return None
    if chunk and not flush(""):
        return None

    check = out + below
    if any(
        is_markdown_it_table_start(check, k, container) or github_reads_table(check, k, container)
        for k in range(len(out))
    ):
        return None
    if any(is_delimiter_row(line, container) for line in [out[0][len(first) :]] + out[1:]):
        return None
    if any(line_kind(check, k, width) != "text" for k in range(1, len(out))):
        return None
    # The text of the first line keeps its first word, but it can end there.
    # Then the line, or its text in a list item, can be a thematic break,
    # such as "***" or "* **", which ends the paragraph or fills the item.
    if any(RULE_RE.match(text.strip(" \t")) for text in (out[0], out[0][len(first) :])):
        return None
    # Only the last line of a chunk can end with a backslash. There it is
    # the hard break of the source, or the end of the block.
    if any(ends_with_backslash(out[k]) for k in range(len(out)) if k not in chunk_ends):
        return None
    if link_titles([out[0][len(first) :]] + out[1:], container, outer) != link_titles(parts, container, outer):
        return None
    open_end = not below or bool(below[0].strip(" \t"))
    wrapped_destinations = angle_destinations(
        [out[0][len(first) :]] + out[1:], above, container, outer, open_end, state
    )
    if wrapped_destinations != angle_destinations(parts, above, container, outer, open_end, state):
        return None
    wrapped_plain = plain_destinations([out[0][len(first) :]] + out[1:], container, above, state, open_end, lazy)
    if wrapped_plain != plain_destinations(parts, container, above, state, open_end, lazy):
        return None
    if image_alts([out[0][len(first) :]] + out[1:]) != image_alts(parts):
        return None
    if raw_code_texts([out[0][len(first) :]] + out[1:]) != raw_code_texts(parts):
        return None
    return out


def format_table(rows: list[str], max_width: int | None) -> list[str]:
    """Return the table with its columns lined up.

    Return ``rows`` unchanged when they are not a table, or when a row has
    more cells than the header row. markdown-it reads no delimiter row with
    a form feed or a vertical tab in it, so such rows are no table either.
    markdown-it removes the characters of ``MARKDOWN_IT_SPACES`` at the
    ends of a row, and cmark-gfm keeps them in the first and the last cell,
    but for a form feed or a vertical tab after the last "|". So the rows
    stay as they are too when the two read other cells: when such
    characters alone are the first cell of a row, as in "\v|c", the cells
    "c" for markdown-it and "\v", "c" for cmark-gfm, or the last cell of
    the header row, as a non-breaking space after "a|b|". cmark-gfm also
    keeps a form feed or a vertical tab at the start of the row in the
    first cell, but removes it at the start of a cell of an aligned row. No
    aligned row has both readings then. When ``max_width`` is set and the
    aligned table is wider, return the table with one space around each
    cell.

    The delimiter row keeps its style. When the source row has a "|" and no
    hyphen or colon directly next to a "|", as in "| --- | :-: |", each cell
    of the new row has one space on each side. If not, the new row has no
    spaces, as in "|-----|:---:|".
    """
    if len(rows) < 2 or "\v" in rows[1] or "\f" in rows[1]:
        return rows
    for row in rows:
        start = row.lstrip(" \t")[:1]
        if start in ("\v", "\f") or (start != "|" and row.lstrip(MARKDOWN_IT_SPACES)[:1] == "|"):
            return rows
    header = rows[0].rstrip(MARKDOWN_IT_SPACES)
    if header != rows[0].rstrip(" \t\v\f") and header.endswith("|") and not header.endswith("\\|"):
        return rows
    parsed = [split_row(row) for row in rows]
    count = len(parsed[0])
    if not is_delimiter(parsed[1]) or len(parsed[1]) != count or any(len(cells) > count for cells in parsed):
        return rows
    for cells in parsed:
        cells.extend([""] * (count - len(cells)))

    indent = indent_of(rows[0])
    marks = [(":" if cell.startswith(":") else "-", ":" if cell.endswith(":") else "-") for cell in parsed[1]]
    gap = " " if "|" in rows[1] and not re.search(r"[-:]\||\|[-:]", rows[1]) else ""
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

    def rule(c: int, hyphens: int) -> str:
        """Return the delimiter cell of column ``c`` with ``hyphens`` hyphens
        between its two marks."""
        return gap + marks[c][0] + "-" * hyphens + marks[c][1] + gap

    aligned = []
    for k, cells in enumerate(parsed):
        if k == 1:
            # With spaces, the two marks stand in the columns of the text.
            parts = [rule(c, widths[c] - 2 * len(gap)) for c in range(count)]
        else:
            parts = [" " + pad(cells[c], c) + " " for c in range(count)]
        aligned.append(indent + "|" + "|".join(parts) + "|")
    if max_width is None or columns(aligned[0]) <= max_width:
        return aligned

    compact = []
    for k, cells in enumerate(parsed):
        if k == 1:
            compact.append(indent + "|" + "|".join(rule(c, 1) for c in range(count)) + "|")
        else:
            compact.append(indent + "| " + " | ".join(cells) + " |")
    return compact


def reflow_lines(
    lines: list[str],
    width: int,
    table_max_width: int | None,
    selected: Callable[[int, int], bool] | None = None,
    quote_depth: int = 0,
    open_at_end: list[bool | None] | None = None,
    paragraph_at_end: list[int] | None = None,
    paragraph_block_at_end: list[tuple[int, int, int, bool, int]] | None = None,
    above_first: str = "",
    state_first: tuple[bool, bool, bool] = (False, False, False),
    lines_below: bool = False,
) -> list[tuple[str, int]]:
    """Reflow ``lines`` and return (text, source index) pairs.

    The source index of an unchanged line is its own index. The lines of a
    rewritten block carry the index of the first source line of the block,
    and the last one carries the index of its last source line. The caller
    uses the index to give each output line the line ending of its source.

    ``selected(i, j)`` says whether the block in ``lines[i:j]`` may be
    rewritten; None allows every block. ``quote_depth`` is the number of
    block quotes that hold the lines. Frontmatter exists only at depth 0.
    ``above_first`` is the line directly above the lines, as a lazy line
    above a quote, or "". A link can start there and go on in the lines
    (see ``angle_destinations``). ``state_first`` is the link state at the
    end of that line (see ``link_state``). ``lines_below`` is True when
    lines that can go on the last paragraph follow the lines, as lazy lines
    below a quote.

    When ``open_at_end`` is a list, the function appends to it False if no
    paragraph is open at the end of the lines, True if a paragraph is open
    there for both parsers, and None if it cannot tell. It appends False
    only for a last block that it reads as the parsers do: a fence, an HTML
    block that both parsers read, or an empty list item, a setext heading,
    or a quote with no line above it from the blank line above that the
    function can read in another way than the parsers, as a table, math, or
    a line that can be lazy text. It appends True only when the last line
    is paragraph text of the parsers, with no such line above it, also in a
    quote at the end whose end it reads as the parsers do.

    When ``paragraph_at_end`` is a list and a paragraph can be open at the
    end of the lines, as the function reads them, it appends to
    ``paragraph_at_end`` the index of the line where that paragraph starts:
    for a list item, the line of the item. It appends it also when it
    appends None to ``open_at_end``.

    When ``paragraph_block_at_end`` is a list, the function appends to it a
    tuple of five values for the paragraph that it reads as open at the end
    of the lines. The first value is the first column of the block that holds the
    paragraph: the text column of a list item, or 0 when no list item holds
    it or when a quote holds it. It is sys.maxsize when markdown-it reads
    no paragraph open there: when the function appends False to
    ``open_at_end``, or when a table of markdown-it holds the last line. It
    is 0 when the function cannot tell the block, or whether a paragraph is
    open there. The second value is the number of quotes that hold the
    paragraph in a row from the first column of the lines, each directly
    in the one before it: 2 for "> > - a", 1 for "> - > - a", and 0 for
    "- > a". A line below with that many quote markers or fewer, and with
    paragraph text past them, goes on with the paragraph. The third value
    is the index of the line where a quote starts that holds the last line,
    also as lazy text, when that quote goes on from no line above it and no
    list item holds it: then the lines above do not change how the lines
    from there on are read. Else it is -1. The fourth value is True when the
    first two are exact: the paragraph is directly in the text of the last
    of those quotes, not in a quote that a list item there holds, and its
    block starts at the first value. Then a line of that quote below with
    as many quote markers is in the block of the paragraph when its indent
    is not left of the first value. The fifth value is the text column of
    the list item in the text of the last of those quotes, or in the lines
    when the second value is 0, that holds the paragraph or the quote that
    holds it: the first value when the fourth value is True, and 2 for
    "> - > - a". A line of that quote below with as many quote markers is in
    that list item when its indent is not left of the fifth value. It is -1
    when the function cannot tell it.

    The function fills ``paragraph_at_end`` and ``paragraph_block_at_end``
    only when ``open_at_end`` is a list.
    """
    out: list[tuple[str, int]] = []
    n = len(lines)
    # The link state at the end of the output lines so far (see
    # link_state()), and the number of output lines that it reads. The
    # state comes from the output, not from the source lines: a wrap of
    # the block above can move a "<" or a "](" to another line, and a second
    # run reads the output.
    output_state = state_first
    state_read = 0

    def state_above(i: int) -> tuple[bool, bool, bool]:
        """Return the link state at the end of the line above ``lines[i]``."""
        nonlocal output_state, state_read
        if i == 0:
            return state_first
        if not out or out[-1][1] != i - 1:
            return link_state((False, False, False), lines[i - 1])
        for text, _ in out[state_read:]:
            output_state = link_state(output_state, text)
        state_read = len(out)
        return output_state

    # A block that starts above this index stays as it is. The loop still
    # reads each such block, so that the state below stays correct. See
    # header_region_end().
    frozen = 0
    # Ends for frozen that keep_below_lazy_item() found, each with the line
    # where the script starts the block that the end is for. put() moves
    # frozen to the end when it writes a block that ends below that line, so
    # the blocks above the line are read as usual. The lines go up.
    late_frozen: list[tuple[int, int]] = []
    late_frozen_done = 0
    # For each base column, the end of the table rows below the last table
    # header that freeze_tables() found and that is no list item.
    table_reach: dict[int, int] = {}
    finder = LineFinder(lines)
    open_elements: dict[str, set[int]] = {"code": set(), "pre": set()}
    # A block stays as it is when a code span crosses its end too: the
    # reflow of a quote reads the text of the quote without the lazy lines
    # below it, so it does not see the end of a code span there, as in
    # "> Key: a`", "> text a  b", "end `".
    code_spanned: set[int] = set()
    spanned = inside_spans(lines, open_elements, quote_depth == 0, code_spanned)
    # A block with a line that can be text of a "code" or a "pre" element in
    # HTML that starts in a block above stays as it is (see
    # raw_code_reach()). The block of the start tag keeps the text of the
    # element (see raw_code_texts()).
    raw_reach = raw_code_reach(lines, open_elements)
    # Each block that ends below this line stays as it is (see
    # markdown_it_only_block_start()). The line can be in any block, also in
    # one that a scan of the loop reads, so the loop does not look for it.
    first_item = first_list_line(lines)
    markdown_it_only = markdown_it_only_block_start(lines)
    # The reference definitions, valid or not, that a paragraph on one of the
    # two lines below can change: there the paragraph can hold the
    # destination or the start of the title. For each: the index of its first
    # line, the text of that line, which in a list item has no marker, and the
    # first column of the list item that holds it, or 0.
    definitions: list[tuple[int, str, int]] = []

    def note_definition(source: list[str], k: int, i: int, base: int, first: str | None = None) -> None:
        """Note the reference definition, valid or not, at ``lines[i]``.
        ``source[k]`` is its first line, which in a list item has no marker,
        and the lines below it are the lines below ``lines[i]``. ``base`` is
        the first column of the list item that holds it, or 0. See
        ref_def_read() for ``first``.

        Where its title goes on past its first line, a new wrap of a
        paragraph can end the title on another line, or make it valid or not
        valid. Then the definition takes text of the paragraph, or gives text
        back. So the lines up to the last line of the title stay as they are.
        """
        nonlocal frozen
        for md_base in (None, base):
            _, title, last = ref_def_read(source, k, width, md_base, first)
            if last > title:
                frozen = max(frozen, i + last - k + 1)
        definitions.append((i, source[k] if first is None else first, base))

    def keep_definition(source: list[str], k: int, i: int, base: int, first: str) -> None:
        """Keep the lines that the parsers read for the reference definition
        at ``lines[i]``, which is not valid and has a label of more than one
        line, up to the line where each reading stops. See note_definition()
        for the arguments.

        The script can read the lines of the label as more than one block, as
        above and below ": x" in "[a", ": x", "b]:". A rewrite of a line that
        a parser reads can then make the definition valid, as a wrap of the
        line "destination another" below "b]:" to "destination" and
        "another". The blocks keep their kinds, as a fence in a list item
        between the lines of the label: no parser reads a definition there.
        """
        nonlocal frozen
        for md_base in (None, base):
            last = ref_def_read(source, k, width, md_base, first)[2]
            frozen = max(frozen, i + last - k + 1)

    def keep(i: int, j: int) -> None:
        out.extend((lines[k], k) for k in range(i, j))

    def freeze_tables(block: list[str], start: int, base: int) -> None:
        """Keep the lines below each line of ``block`` that markdown-it or
        GitHub reads as a table header, with the line below it as the
        delimiter row. ``block[k]`` stands for ``lines[start + k]``, and the
        line below the block is ``lines[start + len(block)]``. ``block[0]``
        can be the text of a list item without its marker. ``base`` is the
        first column of the list item that holds the block, or 0. See
        header_region_end(). The table rows of GitHub end where the rows of
        markdown-it end.
        """
        nonlocal frozen
        end = start + len(block)
        check = block + lines[end : end + 1]
        reach = table_reach.get(base, 0)
        for k in range(len(block)):
            if is_markdown_it_table_start(check, k, base) or is_github_table_start(check, k, base):
                item = check[k] == lines[start + k] and bool(LIST_RE.match(check[k]))
                # Which lines are rows does not depend on the header. So for
                # a header that is no list item, with its delimiter row in
                # those rows, the end is the same or before. This holds
                # across calls too, for the same base.
                if not item and start + k + 2 <= reach:
                    continue
                region = header_region_end(lines, start + k, base, width, item, finder, indents(), next_texts())
                reach = reach if item else region
                frozen = max(frozen, region)
        table_reach[base] = reach

    def put(i: int, j: int, new: list[str] | None) -> None:
        nonlocal frozen, late_frozen_done
        while late_frozen_done < len(late_frozen) and late_frozen[late_frozen_done][0] < j:
            frozen = max(frozen, late_frozen[late_frozen_done][1])
            late_frozen_done += 1
        # A new first line "---" or "+++" at the start of the document would
        # open frontmatter.
        opens = quote_depth == 0 and i == 0 and new is not None and bool(new) and new[0].strip() in ("---", "+++")
        stays = (
            i < frozen
            or j > markdown_it_only
            or i in spanned
            or j in code_spanned
            or opens
            or raw_reach[j] > raw_reach[i]
        )
        if new is None or new == lines[i:j] or stays or (selected and not selected(i, j)):
            keep(i, j)
        else:
            out.extend((text, i) for text in new[:-1])
            out.append((new[-1], j - 1))

    i = 0
    # The closing line of frontmatter starts at column 0, as Jekyll and Hugo
    # require. An indented line such as "    ---" does not close it.
    if quote_depth == 0 and lines and lines[0].strip() in ("---", "+++"):
        marker = lines[0].strip()
        close = next((k for k in range(1, n) if lines[k].rstrip() == marker), None)
        if close is not None:
            # A renderer that does not leave out frontmatter reads its lines
            # as Markdown. A fence in them that none of them closes is open
            # for that renderer below the frontmatter, up to the line that
            # closes it. That line opens a fence for a renderer that leaves
            # out frontmatter. So each line below can be text of a fenced
            # code block for one of the two renderers, and all lines stay.
            head = lines[: close + 1]
            marked = html_block_lines(head)
            if top_fences(head, marked, 0)[1] != {None}:
                close = n - 1
            else:
                # Other blocks of the frontmatter can go on below it for that
                # renderer too. Each block of the script that starts in a
                # line that can be in such a block stays as it is.
                if marked[close]:
                    # An HTML block: a quote marker or a list marker that
                    # the script puts on a new line would be text of it.
                    marked = html_block_lines(lines)
                    frozen = close + 1
                    while frozen < n and marked[frozen]:
                        frozen += 1
                    # A fence in these lines is text of the HTML block for
                    # that renderer. So below them, the two kinds of
                    # renderer do not read the same fences.
                    if any("```" in line or "~~~" in line for line in lines[close + 1 : frozen]):
                        frozen = n
                toml = marker == "+++"
                if toml or is_markdown_it_table_start(head, close - 1, 0) or github_reads_table(head, close - 1, 0):
                    # A paragraph or a table. The closing line "+++" is
                    # paragraph text for that renderer, and the lines below
                    # it, up to a blank line, go on with its paragraph: they
                    # can be the title of a reference definition or rows of
                    # a table, and "2. a" starts no list item there. The
                    # closing line "---" can be the delimiter row of a table
                    # below a header row with a "|", and the lines below it
                    # are rows.
                    rows = close + 1
                    while rows < n and lines[rows].strip(" \t"):
                        rows += 1
                    frozen = max(frozen, rows)
                # A list item or a quote: the closing line "+++" can be lazy
                # text of it. A line with no indent below a blank line ends
                # each list item and quote above it.
                in_item = False
                for k in range(1, close):
                    if CONTAINER_START_RE.match(head[k]):
                        in_item = True
                    elif head[k][:1] not in ("", " ", "\t") and not head[k - 1].strip(" \t"):
                        in_item = False
                in_item = in_item and bool(head[close - 1].strip(" \t"))
                # The lines below can be in that list item, also below a
                # blank line. And a list item or a quote that starts directly
                # below the closing line is not the same block for the two
                # kinds of renderer. So all lines stay.
                if toml and (in_item or (close + 1 < n and CONTAINER_START_RE.match(lines[close + 1]))):
                    frozen = n
            keep(0, close + 1)
            i = close + 1

    # The text columns of the list items that are open, outermost first. A
    # line that is indented less than 4 columns past the last one belongs to
    # the list. With no list open, 4 columns of indent make a line indented
    # code.
    items: list[int] = []
    # The last list item that starts on a line, for item_paragraph(): its
    # text column, the text column of the item that holds it or 0, the next
    # line that item_paragraph() reads, and the block that holds the
    # paragraph of its text for GitHub, as item_paragraph() gives it.
    paragraph_item = [-1, 0, 0, 0]
    # True while a line can continue a paragraph in a list item or in a
    # quote: no blank line, heading, rule, or fence came after that block.
    # A Markdown parser reads such a line as text of that paragraph, even
    # when it looks like a table row. So a table is not formatted then.
    lazy = False
    # True while paragraph text is directly above the current line. Then a
    # list item cannot start with a number other than 1, or with no text,
    # in the block that holds that paragraph: a Markdown parser reads such a
    # line as text of the paragraph.
    text_above = False
    # The end of the lines that stay as they are below the last lazy
    # continuation line that lazy_region_end() was called for in the main
    # loop, and the indent of that line.
    lazy_end = lazy_margin = 0
    # For each column that keep_lazy_region() called lazy_region_end() with,
    # the end that its last call gave, and the indent of the line of that
    # call. The same for the last call with any column, with the line of
    # that call and the suffix_minima() of the indents of the lines that
    # start a raw region (see starts_raw_region()) from that line to that
    # end, which keep_lazy_region() computes when it needs them first. And
    # the indexes of the lines that start a raw region, with the number of
    # such lines above each line, which keep_lazy_region() finds when it
    # needs them first.
    lazy_ends: dict[int, tuple[int, int]] = {}
    lazy_any = (0, 0)
    lazy_start = 0
    lazy_least: list[int] | None = None
    raw_starts: list[int] | None = None
    raw_above: list[int] = []
    # The number of searches that keep_lazy_region() can still start below
    # a quote from a line that earlier searches keep (see there).
    quote_searches = 8
    # The line that quote_rest_end() last walked from, the end that it
    # gave, the ranges of lines that it went over, and the number of walks
    # that keep_lazy_region() can still start (see there).
    rest_start = rest_end = 0
    rest_jumps: list[int] = []
    rest_walks = 8
    # The indent of each line in columns, or -1 for a blank line. See
    # indents().
    line_indents: list[int] | None = None

    def indents() -> list[int]:
        """Return the indent of each line in columns, or -1 for a blank
        line. The indents are found once, when they are needed first. A
        read of the indent takes time in proportion to the indent, and below
        nested list items, the scans from each item can read each line
        below it.
        """
        nonlocal line_indents
        if line_indents is None:
            line_indents = [indent_columns(text) if text.strip(" \t") else -1 for text in lines]
        return line_indents

    line_region_ends: list[bool] | None = None

    def region_ends() -> list[bool]:
        """Return for each line whether lazy_region_end() can end at it
        (see ends_lazy_region()). The results are found once, when they are
        needed first, as for indents().
        """
        nonlocal line_region_ends
        if line_region_ends is None:
            deep = indents()
            line_region_ends = [0 <= deep[k] < 4 and ends_lazy_region(text) for k, text in enumerate(lines)]
        return line_region_ends

    # For each line, the index of the first line from it that is not blank,
    # or n. See next_texts().
    line_next_text: list[int] | None = None

    def raw_lines() -> tuple[list[int], list[int]]:
        """Return the indexes of the lines that start a raw region (see
        starts_raw_region()), and for each line and for n, the number of
        such lines above it. Both are found once, when they are needed
        first, as for indents().
        """
        nonlocal raw_starts, raw_above
        if raw_starts is None:
            raw_starts = []
            raw_above = [0] * (n + 1)
            for k, text in enumerate(lines):
                raw_above[k] = len(raw_starts)
                if starts_raw_region(text):
                    raw_starts.append(k)
            raw_above[n] = len(raw_starts)
        return raw_starts, raw_above

    def quote_rest_end(k: int) -> tuple[int, list[int]]:
        """Return the end of the lines from ``lines[k]`` that stay below a
        quote whose end the script cannot read, when keep_lazy_region()
        starts no more searches (see there). Also return the ranges of
        lines that the walk to that end goes over, as a list of the first
        index and the end of each range.

        The function walks the lines as lazy_region_end() does with the
        margin sys.maxsize, for all columns at once. For a column,
        lazy_region_end() goes from line to line, and from a line that
        starts a raw region to the end of that region (see raw_region_end()
        and open_element_end()). The end for no list item is at or below
        the end in a list item. So the walk reads the end for no list item,
        and ``reach`` is the farthest end of the regions that it read. Each
        search reaches a line at or below ``reach``, unless it stopped above
        it. So at such a line that ends the lines, directly below a blank
        line or as region_ends() gives, each search stops, and the walk
        returns it. A region that starts at such a line with less than 4
        columns of indent ends at the same line for each column, so the walk
        goes over it. From each line that the walk reads, lazy_region_end()
        gives this end or a line above it, for any column.

        For a fence that starts above ``reach``, a closing fence above
        ``reach`` gives an end that changes nothing. So the search for its
        closing fence starts at ``reach`` (see fence_end()). The searches for
        fences with markers of other lengths read the lines apart (see
        LineFinder), and they then read each line about once.

        A region that starts at a line with 4 or more columns of indent
        starts only in a list item whose text column is at most 3 columns
        left of the line: for a column further left, the line is indented
        code. The region ends at the latest at the first line below that is
        not blank and has at least 4 columns less of indent, as that line is
        left of the item. The walk reads the lines from ``reach`` to that
        line, as an end above ``reach`` changes nothing, so it reads each
        line once.
        """
        deep = indents()
        stops = region_ends()
        jumps: list[int] = []
        reach = j = k
        while j < n:
            if deep[j] < 0:
                j += 1
                continue
            if j > k and reach <= j and (stops[j] or deep[j - 1] < 0):
                return j, jumps
            step = j + 1
            if starts_raw_region(lines[j]):
                fence = fence_marker(lines[j])
                if deep[j] >= 4:
                    region = max(step, reach)
                    while region < n and not 0 <= deep[region] <= deep[j] - 4:
                        region += 1
                    region = open_element_end(lines, j, region, finder=finder)
                elif fence and step < reach:
                    region = fence_end(lines, j, fence, 0, finder, reach)
                else:
                    region = open_element_end(lines, j, raw_region_end(lines, j, 0, None, finder), finder=finder)
                if deep[j] < 4 and reach <= j and region > step:
                    jumps += [step, region]
                    step = region
                reach = max(reach, region)
            j = step
        return n, jumps

    def next_texts() -> list[int]:
        """Return for each line the index of the first line from it that is
        not blank, or the number of lines. The list is found once, when it
        is needed first. Below nested list items, the scans from each item
        can read each run of blank lines below it.
        """
        nonlocal line_next_text
        if line_next_text is None:
            found = indents()
            line_next_text = [n] * (n + 1)
            for k in range(n - 1, -1, -1):
                line_next_text[k] = k if found[k] >= 0 else line_next_text[k + 1]
        return line_next_text

    # See index_lines().
    indexed_lines: tuple[list[int], list[dict[int, list[int]]]] | None = None
    # The end of the lines with 4 columns of indent past its base below the
    # last list item line that keep_below_lazy_item() read (see there).
    lazy_item_stop = 0

    def index_lines() -> tuple[list[int], list[dict[int, list[int]]]]:
        """Return for each line, and for n, the index of the first line
        from it that is blank or has less than 4 columns of indent, or n.
        Also return three maps from an indent in columns to the indexes of
        the lines with that indent, in order: of the lines that are not
        blank, of the lines that start a raw region (see
        starts_raw_region()), and of the list item lines and the quote lines.
        They are found once, when they are needed first, as for indents().
        """
        nonlocal indexed_lines
        if indexed_lines is None:
            deep = indents()
            shallow = [n] * (n + 1)
            for k in range(n - 1, -1, -1):
                shallow[k] = k if deep[k] < 4 else shallow[k + 1]
            maps: list[dict[int, list[int]]] = [{}, {}, {}]
            for k, text in enumerate(lines):
                if deep[k] >= 0:
                    maps[0].setdefault(deep[k], []).append(k)
                    if starts_raw_region(text):
                        maps[1].setdefault(deep[k], []).append(k)
                    if LIST_RE.match(text) or MARKER_RE.match(text) or text.lstrip(" \t")[:1] == ">":
                        maps[2].setdefault(deep[k], []).append(k)
            indexed_lines = shallow, maps
        return indexed_lines

    def lines_at(kind: int, k: int, low: int, high: int) -> int:
        """Return the index of the first line from ``lines[k]`` in the map
        ``kind`` of index_lines() whose indent is at least ``low`` and less
        than ``high`` columns, or n. The call reads no line: it takes time in
        proportion to ``high - low`` and to the logarithm of the number of
        lines.
        """
        found = n
        lines_by_indent = index_lines()[1][kind]
        for indent in range(max(low, 0), high):
            at = lines_by_indent.get(indent)
            if at:
                q = bisect.bisect_left(at, k)
                if q < len(at):
                    found = min(found, at[q])
        return found

    def code_lines_end(k: int, base: int) -> int:
        """Return the index of the first line from ``lines[k]`` that is
        blank or has less than 4 columns of indent past ``base``, or n. A
        line left of ``base`` counts with all its indent, as in in_base() of
        keep_unsure_lines(). The call reads no line (see lines_at()).
        """
        end = index_lines()[0][k]
        return min(end, lines_at(0, k, base, base + 4)) if base else end

    # For each line, whether a quote above it can be open, whether a line
    # with a "[" is in the lines from the blank line above it to it, whether
    # a quote above it can hold an open list item or quote, whether it can
    # hold an open quote directly in it, whether it can hold an open quote
    # at any depth, and whether it can hold an open list item. See
    # quote_runs().
    line_quote_runs: tuple[list[bool], list[bool], list[bool], list[bool], list[bool], list[bool]] | None = None

    def quote_runs() -> tuple[list[bool], list[bool], list[bool], list[bool], list[bool], list[bool]]:
        """Return for each line whether a quote above it can be open,
        whether a line with a "[" is in the lines from the blank line above
        it to it, whether a quote above it can hold an open list item or
        quote, whether it can hold an open quote directly in it, with no
        list item between them, whether it can hold an open quote at any
        depth, and whether it can hold an open list item. The lists are
        found once, when they are needed first.

        A quote above the line can be open when a line with a quote marker
        in its markers is between the blank line above and the line, and
        no line below the last such line ends any paragraph, as a list
        item "- x" or a heading with less than 4 columns of indent does.
        A new wrap of the lines between keeps each such line, so the
        result stays the same in a second run. Such a quote can hold an
        open list item or quote when a line with a quote marker in these
        lines also has a list marker or a second quote marker in its
        markers, or is an empty list item, as "> -", where no space follows
        the marker. A line without a quote marker starts no block in the
        quote: it is lazy text, or it ends the quote. The quote can hold an
        open quote directly in it when such a line has a second quote
        marker directly after the first one, with only spaces or tabs
        between them, as "> > a" or "- > > a". It can hold an open
        quote at any depth when such a line has two quote markers in its
        markers, as "> > a" or "> - > a", and no line below it in the quote
        has only quote markers, as ">": such a line ends each quote that is
        deeper than its markers. It can hold an open list item when such a
        line has a list marker directly after its first quote marker, or is
        an empty list item there, as "> - a" or "> -", and no line below it
        ends that item: a quote line whose text after the first marker and
        one space starts a block below paragraph text with less than 2
        columns of indent, as "> > a" or "> # h", is left of the text of
        any such item. A line with only quote markers ends no list item. A
        list item in a quote in the quote, as in "> > - a", does not count:
        a blank line ends that quote, and the uses of this list read lines
        below a blank line.
        """
        nonlocal line_quote_runs
        if line_quote_runs is None:
            quoted, bracket, holds, nests = [False] * n, [False] * n, [False] * n, [False] * n
            nested, listed = [False] * n, [False] * n
            has_quote = has_bracket = has_holder = has_nest = has_nested = has_item = False
            for k, text in enumerate(lines):
                if not text.strip(" \t"):
                    has_quote = has_bracket = has_holder = has_nest = has_nested = has_item = False
                    continue
                start = text[: line_start_end(text)]
                if ">" in start:
                    has_quote = True
                    # The markers after the first quote marker, and the text
                    # after that marker and one space.
                    inner_start = start[start.index(">") + 1 :].lstrip(" \t")
                    inner = text[text.index(">") + 1 :]
                    inner = inner[1:] if inner[:1] == " " else inner
                    if inner_start[:1] not in ("", ">") or (not inner_start and MARKER_RE.match(text[len(start) :])):
                        has_item = True
                    elif (
                        inner.strip(" \t")
                        and indent_columns(inner) < 2
                        and (inner.lstrip(" \t")[:1] == ">" or starts_block_below_text(inner))
                    ):
                        has_item = False
                    has_holder = (
                        has_holder
                        or start.count(">") > 1
                        or bool(start.strip(" \t>"))
                        or bool(MARKER_RE.match(text[len(start) :]))
                    )
                    has_nest = has_nest or inner_start[:1] == ">"
                    has_nested = start.count(">") > 1 or (has_nested and bool(text.strip(" \t>")))
                elif indent_columns(text) < 4 and ends_paragraph(text, True):
                    has_quote = has_holder = has_nest = has_nested = has_item = False
                has_bracket = has_bracket or "[" in text
                quoted[k], bracket[k], holds[k], nests[k] = has_quote, has_bracket, has_holder, has_nest
                nested[k], listed[k] = has_nested, has_item
            line_quote_runs = (quoted, bracket, holds, nests, nested, listed)
        return line_quote_runs

    # For each base that tried_delimiter() was called with, the line of its
    # last call, the first line of the paragraph there, and its result.
    tried: dict[int, tuple[int, int, bool]] = {}
    # The end of the lines that keep_quoted_definition() last read.
    quote_end = 0
    # The index of the line below a reference definition that markdown-it
    # and GitHub read in different ways (see definition_end()), where the
    # definition of markdown-it ends, or -1. For GitHub, the paragraph of the
    # definition can go on in that line. For markdown-it, the definition is
    # a block of its own, and no paragraph is open there.
    split = -1
    # The first column of the block that holds the paragraph text above: 0
    # for no list item, or the text column of a list item. -1 when that text
    # can be lazy text of a quote, and the script cannot tell the block.
    text_in = 0
    # True directly below a list item with no text.
    below_empty = False
    # The result of math_marks(). Empty until the first call.
    math_mark_list: list[tuple[int, int, int]] = []
    # For each text column of a list item, or 0, the lines that start a
    # fence or a raw HTML block from which the search for the closing line
    # of a math block (see the math branch) finds none. A search that
    # reaches one of them finds no closing line either, so it stops there.
    # So the searches from many opening lines above the same blocks pass
    # each block once for each column.
    math_no_end: dict[int, set[int]] = {}

    def math_marks() -> list[tuple[int, int, int]]:
        """Return, for each line, what the search for the closing line of a
        math block (see the math branch of the main loop) finds first from
        that line on, as (kind, index, least):

        - kind 1: the line ``lines[index]`` ends with "$$".
        - kind 2: the line ``lines[index]`` starts a fence or a raw HTML
          block (see starts_raw_region()). Above the first list item line
          (see first_list_line()), a line with 4 columns of indent starts
          none.
        - kind 0: neither is below, and ``index`` is the number of lines.

        ``least`` is the least indent of the lines from that line to
        ``lines[index]`` that have text and that are below a blank line, or
        that have less than 4 columns of indent and start a block below
        paragraph text (see starts_block_below_text()), or sys.maxsize.
        Such a line ends a list item whose text column is right of its
        indent, so a search in that item ends there with no closing line. A
        line with 4 columns of indent or more can be lazy text of the
        paragraph of the item. The first call reads all the lines once,
        from the last one up. So a search takes a few steps for each fence
        or raw HTML block that it passes, and none for the other lines.
        """
        if not math_mark_list:
            kind, at, least = 0, n, sys.maxsize
            for k in range(n - 1, -1, -1):
                text = lines[k].strip(" \t")
                indent = indent_columns(lines[k])
                if text.endswith("$$"):
                    kind, at, least = 1, k, sys.maxsize
                elif starts_raw_region(lines[k]) and not (indent >= 4 and k <= first_item):
                    kind, at, least = 2, k, sys.maxsize
                if text and (
                    k == 0 or not lines[k - 1].strip(" \t") or (indent < 4 and starts_block_below_text(lines[k]))
                ):
                    least = min(least, indent)
                math_mark_list.append((kind, at, least))
            math_mark_list.reverse()
        return math_mark_list

    # True when no line from the blank line above, or from the first line,
    # is read in a way that can leave text_above, text_in, and lazy other
    # than the parsers read them, as an HTML block that ends at a blank
    # line, math, or a line that can be lazy text. And True when the last
    # block, as the loop reads it, ends any paragraph at the end of the
    # lines. See open_at_end.
    known = True
    # True when a table is in the lines from the blank line above, or from
    # the first line, with no heading, thematic break, fence, or HTML block
    # that both parsers end at a line (see starts_raw_region()) below it.
    # The parsers can read another number of lines as its rows, so then the
    # state is not known. Both end the table at such a block, and read the
    # lines below it in the same way.
    table_above = False
    # The index past the last fence or HTML block that both parsers end at
    # a line (see starts_raw_region()). The lines in it are no paragraph
    # text.
    raw_end = 0
    # The line from which lines stay below text below a quote or a list
    # item whose end the script cannot read, or -1, and the column and the
    # margin of the lines that stay from it (see keep_unsure_lines()).
    item_keep, item_keep_column, item_keep_margin = -1, 0, sys.maxsize
    # The index below the last lines with a tab in their indent that open a
    # quote or a list item, or go on directly below such a line, or -1 (see
    # the branch of the main loop for a line with a tab in its indent).
    tab_block_end = -1
    # A keep that keep_below_lazy_item() found, with the line where it
    # starts, or None. The main loop makes the keep when it reaches the
    # line, so the blocks above the line are read as usual (see
    # late_frozen).
    late_keep: tuple[int, Callable[[], object]] | None = None
    # The line below an open list item where the script starts to read the
    # lines in other blocks than the parsers, or -1, and the column, the
    # margin, and the base for the lines that stay from it, whether
    # markdown-it ends the item at the line, and whether the line makes the
    # paragraph above it a heading or a table header (see keep_open_item()).
    open_item_stop, open_item_args = -1, (0, 0, 0, False, False)
    closed_at_end = False
    # The index past the last lines at whose end both parsers read a
    # paragraph open, or -1: a quote with a paragraph open at its end for
    # both parsers (see the quote branch), paragraph text that is no table
    # for either parser (see the branch of tables), the text of a list item
    # on the last line, the text of a list item that starts with a tag that
    # starts no HTML block for either parser (see is_tag_text()), and lazy
    # text of such a paragraph directly below
    # them, as a line of plain text with 4 columns of indent or a line of
    # "=" or "--" (see is_lazy_rule).
    open_paragraph_end = -1
    # The first column of the block that holds that paragraph. A line at or
    # right of it is in that block, where a line of "=" is a setext
    # underline and no lazy text. A paragraph in a quote holds no line with
    # no quote marker, so then no column counts (sys.maxsize). When the
    # script cannot tell the block, the column is -1.
    open_paragraph_column = sys.maxsize
    # The index where lazy text of the paragraph that is open at the end of
    # the last quote can start: the line below the quote, or below lazy
    # text of that paragraph directly below the quote. And the first
    # column, in the text of the quote, of the block that holds that
    # paragraph (see paragraph_block_at_end). In a lazy line of the
    # paragraph, markdown-it takes that many columns of indent, and no
    # more, as the indent of the block: a quote holds its paragraph at
    # column 0. sys.maxsize when markdown-it reads no paragraph open
    # there, and below a line that ends the quote in both readings, as a
    # list item: then no line below is lazy text of the quote. 0 when the
    # script cannot tell the column.
    quote_paragraph_end, quote_paragraph_column = -1, 0
    # The number of quotes that hold that paragraph in a row from the
    # quote that starts at the quote line, each directly in the one before
    # it (see paragraph_block_at_end), and the text column of the list item
    # that holds that quote, or 0. A line of that quote has its first
    # marker at that column or up to 3 columns right of it. And the index
    # of the line where that quote starts, when it goes on from no line
    # above it and no list item holds it, or -1.
    quote_paragraph_depth, quote_paragraph_indent, quote_paragraph_start = 0, 0, -1
    # True when that column and that number of quotes are exact, and the
    # text column of the list item in the text of the last of those quotes
    # that holds the paragraph or the quote that holds it, or -1 (see
    # paragraph_block_at_end).
    quote_paragraph_exact, quote_paragraph_holder = False, -1
    # The text columns of the open list items in the text of the last of
    # those quotes, from the first one on, when the script knows each of
    # them, or None. The last one is that holder.
    quote_paragraph_items: tuple[int, ...] | None = None
    # True when the last table that the loop reads is a table of
    # markdown-it with no row indented 4 columns past its block. Its rows
    # end at table_end, and table_base is the first column of its block.
    table_at_end = False
    table_end, table_base = n, 0
    # The first column of the block that holds the paragraph at the end of
    # lines that the HTML branch keeps up to the last line, the number of
    # quotes that hold it in a row, whether both are exact, and the column
    # of the list item that holds it (see paragraph_block_at_end), when the
    # script can tell them, or None.
    html_at_end: tuple[int, int, bool, int] | None = None
    # For each column of a list item that held the lines of a call of
    # html_block_end() in the HTML branch, the end of the lines that the
    # last such call gave (see the HTML branch).
    html_region_ends: dict[int, int] = {}
    # The index of the line where the paragraph that is open at line i
    # starts (see paragraph_at_end). A block that starts with no paragraph
    # open above it starts there, and so does a list item. A quote holds
    # its paragraph in its lines, where the reflow of its text reads it.
    paragraph_first = 0
    # The line of the last list item that starts with a quote, and the index
    # of the line below the lines that the list branch reads with it: the
    # item line and the lazy text of the quote below it, as "  b" below
    # "- > a". A quote at that index can go on with the paragraph of that
    # quote.
    quote_item_line = quote_item_end = -1
    # The index past the last quote line, and the end of the lines that
    # stay below a quote marker indented 4 columns (see the branch of
    # indented code).
    quote_lines_end = -1
    quote_code_end = 0
    # The end of the run of quote lines below the last quote line indented
    # 4 columns whose text opens a raw region.
    quote_run_end = 0

    def open_items(line: str) -> str:
        """Add the list items that start on ``line`` to ``items``, after the
        items that end there, and return the text of the last one."""
        nonlocal below_empty
        while items and items[-1] > indent_columns(line):
            items.pop()
        found, text = item_columns(line)
        items.extend(found)
        if found:
            quote = text[:1] == ">"
            body = text[1:].lstrip(" \t") if quote else text
            block = (2 if quote else 1) if body.strip(" \t") and is_plain_text(body, width) else 0
            paragraph_item[:] = [found[-1], items[-2] if len(items) > 1 else 0, i + 1, block]
        below_empty = not text.strip(" \t")
        return text

    def held_column(indent: int) -> int:
        """Return the last text column in ``items`` that is not right of
        ``indent``, or 0. The columns go up from 2 or more, so the column at
        index k is more than k, and the search reads no index at or past
        ``indent``. So its time grows with the logarithm of the indent, not
        with the number of items, and the line with the indent pays for it.
        """
        held_by = bisect.bisect_right(items, indent, 0, min(len(items), indent))
        return items[held_by - 1] if held_by else 0

    def ends_text_in_item(line: str) -> bool:
        """True if ``line`` ends a quote in both readings below paragraph
        text of the quote (see ends_lazy_text()), with the indent of the
        line counted from the text column of the list item that holds it, as
        for "2." in "10. a", "    > b", "    2.".
        """
        held_at = held_column(indent_columns(line))
        text = line if line[:held_at].strip(" ") else line[held_at:]
        # Text with 4 columns of indent past that column starts no block,
        # also when it looks like a fence, as "      ~~~" below "- > a" and
        # "  >     b": it is lazy text of the paragraph.
        return ends_lazy_text(text) and (indent_columns(text) < 4 or not text.strip(" \t"))

    def goes_on_in_quote(line: str) -> bool:
        """True if ``line``, where lazy text of the paragraph of the last
        quote can start (see quote_paragraph_end), goes on with that
        paragraph. A line with no quote marker goes on when it does not end
        the quote (see ends_text_in_item()). A quote line goes on when it is
        a line of that quote (see quote_paragraph_indent), has no more quote
        markers than the quotes that hold the paragraph in a row (see
        paragraph_block_at_end) and no tab in them, and has paragraph text
        past them, as "> c" below "- > - b".
        """
        rest = without_quote_markers(line)
        markers = line[: len(line) - len(rest)]
        if ">" not in markers:
            return ">" not in line[: line_start_end(line)] and not ends_text_in_item(line)
        return (
            "\t" not in markers
            and 0 <= indent_columns(line) - quote_paragraph_indent < 4
            and markers.count(">") <= quote_paragraph_depth
            and is_plain_text(rest, width)
        )

    # The end of the lines that the last call of indented_text_end() kept.
    text_end = 0

    def keep_lazy_region(k: int, column: int, margin: int | None = None, quote: bool = False) -> None:
        """Keep the lines that lazy_region_end() gives for ``lines[k]``,
        ``column``, and ``margin``. A ``margin`` of None stands for the
        indent of ``lines[k]``.

        For a line in the lines that the last call for ``column`` kept, and
        not left of the line of that call, the end is the same or before.
        So the function makes no new call for it. Else the line of each list
        item below a long region could search to the end of the region. The
        end can depend on the column, so each column has its own last call.
        The column changes the end only through a raw region that starts in
        the lines less than 4 columns past it. So when no line from
        ``lines[k]`` to the end of the last call with any column starts
        one, the end is the same or before too. Each nested list item has a
        column of its own, so without this rule each item would search to
        the end of the list.

        The check reads the least indent of these raw regions from the
        suffix_minima() of the last call with any column, which it computes
        once for each call from the raw regions in the lines of that call.
        Each call reads those lines anyway, so the checks add time in
        proportion to the lines that the calls read. ``lines[k]`` is never
        above the line of an earlier call: the main loop goes past the line
        of each call.

        Below nested list items, a raw region left of each column, as a
        fence at column 0 below a long region, still makes each column
        search to it. ``quote`` is True for the lines below a quote whose
        end the script cannot read. Below nested list items with such a
        quote in each, the search for each column would read the lines
        below again. So after a search that starts below the lines that
        stay, at most 8 such searches (quote_searches) can start in the
        lines that stay. Past that, the lines from ``lines[k]`` to the end
        that quote_rest_end() gives stay as they are. Keeping lines is safe.
        That end is at or below the end of a search for any column, from
        each line that its walk reads. So a call from such a line returns
        at once. The main loop can read a region that the walk went over in
        another way, and call the function from a line in it. Then the
        function walks again, at most 8 times (rest_walks), and past that,
        each line from ``lines[k]`` stays as it is. The next search that
        starts below the lines that stay starts below each line that the
        searches and walks before it read. So the searches read each line at
        most 9 times, and the walks at most 8 times. A second run keeps the
        same lines, so it counts the same searches.
        """
        nonlocal frozen, lazy_any, lazy_start, lazy_least, quote_searches
        nonlocal rest_start, rest_end, rest_jumps, rest_walks
        if margin is None:
            margin = indent_columns(lines[k])
        end, last_margin = lazy_ends.get(column, (0, 0))
        if k >= end or margin < last_margin:
            end, last_margin = lazy_any
            if lazy_start <= k < end and margin >= last_margin:
                starts, above = raw_lines()
                start, stop = above[lazy_start], above[end]
                if lazy_least is None:
                    deep = indents()
                    lazy_least = suffix_minima([deep[j] for j in starts[start:stop]])
                first = above[k]
                if first == stop or lazy_least[first - start] >= max(column, 0) + 4:
                    return
            if k >= frozen:
                quote_searches = rest_walks = 8
            elif quote:
                if not quote_searches:
                    if rest_start <= k < rest_end and bisect.bisect_right(rest_jumps, k) % 2 == 0:
                        return
                    if not rest_walks:
                        frozen = n
                        return
                    rest_walks -= 1
                    rest_start = k
                    rest_end, rest_jumps = quote_rest_end(k)
                    frozen = max(frozen, rest_end)
                    return
                quote_searches -= 1
            end = lazy_region_end(lines, k, column, finder, indents(), margin, region_ends())
            lazy_ends[column] = lazy_any = (end, margin)
            lazy_start, lazy_least = k, None
            frozen = max(frozen, end)

    def item_paragraph(k: int, column: int) -> int:
        """Return the block that holds a paragraph open for GitHub at
        ``lines[k]``, when that paragraph starts in the text of the last
        list item that starts on a line, and that item has the text column
        ``column``: 1 for the item, 2 for a quote at the start of its text,
        as "> a" in "100. > a", and 0 when the block is not known.

        The block holds the paragraph when the text of the item, or of the
        quote, is paragraph text, and each line below the item line to
        ``lines[k]`` goes on with the paragraph for GitHub: paragraph text
        with its indent removed, a line with 4 or more columns of indent
        past the item that holds the item, or past column 0, and left of
        ``column``, or a line with 4 or more columns of indent past
        ``column``. When the quote holds the paragraph, so does a line less
        than 4 columns past ``column`` that is_lazy_row() accepts. GitHub
        starts no block at such a line, so it is lazy text of the
        paragraph, or text of it. A blank line, or a line that
        starts a block in the item, as "     > b", can end the paragraph or
        start another block that holds the next one, so the block is then
        not known.

        The main loop calls the function with ``k`` in order, so it reads
        each line at most once for each list item line.
        """
        item_column, outer, start, block = paragraph_item
        while block and start <= k:
            text = lines[start]
            indent = indent_columns(text)
            if not text.strip(" \t") or not (
                is_plain_text(text.lstrip(" \t"), width)
                or outer + 4 <= indent < item_column
                or indent >= item_column + 4
                or (block == 2 and is_lazy_row(text.lstrip(" \t")))
            ):
                block = 0
            start += 1
        paragraph_item[2:] = [start, block]
        return block if item_column == column else 0

    def keep_unsure_lines(
        k: int,
        column: int,
        margin: int = sys.maxsize,
        base: int = 0,
        code_above: bool = False,
        holder: int = 0,
    ) -> bool:
        """Keep the lines from ``lines[k]``, where the two readings of the
        parsers can put the lines in other blocks: lazy text of a paragraph
        in a quote or a list item above, or a new block. ``column`` is the
        first column of the list item that holds the lines in one reading,
        or 0. ``base`` is the first column of the list item that holds them
        in both readings, or a column left of it, as 0. The checks below
        read each line with ``base`` columns less of indent: a line less
        than 4 columns past ``base`` is no indented code in either reading.
        ``margin`` is the indent that an end of the lines must not pass
        (see lazy_region_end()). Below a quote, a blank line ends the
        paragraph and the quote in both readings, so no indent counts
        (sys.maxsize). Below a list item, a line indented past ``margin``
        below a blank line can be in the item in one reading only. Return
        True if the lines from ``lines[k]`` to the end are paragraph text
        (see below): both readings then have a paragraph open at the end.

        ``code_above`` is True when markdown-it ends a list item at
        ``lines[k - 1]`` and reads indented code there, and GitHub reads
        lazy text of a paragraph of the item, left of ``column`` (see
        ends_item in the main loop). markdown-it then reads the lines with 4
        columns of indent past ``base`` directly below as more indented
        code, and so does the script, so the checks start below them. With
        no paragraph open for markdown-it, and a block other than the
        paragraph around the line for GitHub, a list item or a quote line
        starts a block in both readings there, also "2." or an empty list
        item. Below paragraph text, a line with 4 columns of indent past
        ``base`` is paragraph text for markdown-it. When it is left of
        ``column``, it is paragraph text for GitHub too. GitHub reads a line
        at ``column`` or right of it in the item, as "     :-", a delimiter
        row below the lazy line "a". ``holder`` is the block that holds the
        paragraph for GitHub (see item_paragraph()). With 1, the item holds
        it, and GitHub reads such a line as paragraph text, as "     +" or
        "     2. x", unless it starts a block below paragraph text, or is a
        setext underline or a delimiter row. With 2, a quote at the start
        of the item text holds it, as "> a" in "100. > a", and the line is
        in the item and not in that quote. GitHub then starts any block
        there, also "+", and reads a setext underline or a delimiter row
        that is no thematic break and no empty list item, and a line with 4
        columns of indent past ``column``, as lazy text of the paragraph:
        it makes no heading and no table in the quote. With 0, the line
        must be plain text in the item. A quote line that
        ends the text starts a quote in both readings. A delimiter row
        directly below, as ":---", is paragraph text in both readings:
        markdown-it reads no table with no header row above it, and GitHub
        reads no table in a line left of the list item that holds the
        paragraph.

        With or without ``code_above``, a line of "=" or "--" directly
        below is paragraph text in both readings: lazy text of a paragraph
        that the line does not continue in its block, or text with no
        paragraph above it. Neither parser reads a setext underline there.

        A line that ends any paragraph above it, as a heading, a list item
        with text and a bullet or the number 1, a thematic break, a fence,
        or an HTML block of type 1 to 6, as "<!-- x -->" (see
        starts_block_below_text()), starts the same block in both readings,
        so then no line needs to stay. Neither does a blank line below a quote. Nor does
        any other list item line with no "|", as "2. z" or "+". Below a
        quote, markdown-it ends the quote at it, as at any block that ends
        a quote, and GitHub reads it outside the quote, so not in its
        paragraph, where it starts a list. Below a line where markdown-it
        ends the quotes or a list item, the line is less than 4 columns past
        ``base``, so left of the list item, and the same holds.

        Paragraph text is one paragraph in both readings: lazy text of the
        paragraph above, or a new paragraph. Below such text, a line with 4
        columns of indent past ``base`` whose text is plain text goes on
        with that paragraph in both readings. So the text wraps as it does
        below a paragraph, when the line below it is blank, or is no quote
        line and starts a block also below paragraph text, as a heading,
        "***", an HTML comment, or "<pre>" (see starts_block_below_text()).
        A line such as "---" below the text can be a setext underline in one
        reading only, so the lines stay then. Lazy text that a reference
        definition in the quote can go on over stays (see
        keep_quoted_definition()).

        A list item line below the text that starts no block below
        paragraph text, as "2. z" or "+", starts a list below lazy text, and
        is text of a new paragraph. A new wrap of the text above it changes
        neither reading. So the text wraps, and the lines stay from the item
        line (item_keep). The text is a paragraph of its own in the main
        loop, so the next block starts at the item line. When the item text
        is paragraph text, and so is each line below it up to a blank line
        or a line with less than 4 columns of indent past ``base`` that
        starts a block below paragraph text, those lines are paragraph text
        in both readings too: text of the item, or of a paragraph that goes
        on over the item line. Then they wrap as the item, and the lines
        stay from the line below them, where the main loop ends the item.
        Below a list item, the lines also stay from a blank line below the
        text.
        """
        nonlocal item_keep, item_keep_column, item_keep_margin

        def in_base(text: str) -> str:
            indent = indent_columns(text)
            return text if not base or indent < base else " " * (indent - base) + text.lstrip(" \t")

        if code_above:
            k = code_lines_end(k, base)
        if k >= n:
            return False
        line_below = in_base(lines[k])
        blank = not line_below.strip(" \t")
        start = line_below.lstrip(" \t")
        same_below = (
            not blank
            and indent_columns(line_below) < 4
            and (start[:1] != ">" or code_above)
            and (
                starts_block_below_text(line_below)
                or (code_above and start[:1] == ">")
                or bool((code_above or "|" not in start) and (LIST_RE.match(start) or MARKER_RE.match(start)))
            )
        )
        if same_below or (blank and margin == sys.maxsize):
            return False
        plain_end = k
        while plain_end < n:
            text = in_base(lines[plain_end])
            if code_above and plain_end > k and text.strip(" \t") and indent_columns(text) >= 4:
                indent = indent_columns(lines[plain_end])
                past = " " * min(indent - column, 4) + lines[plain_end].lstrip(" \t")
                stripped = past.strip(" \t")
                if holder == 2:
                    in_text = (
                        indent >= column + 4
                        or is_plain_text(past, width)
                        or (
                            bool(UNDERLINE_RE.match(stripped) or is_delimiter_row(past, 0))
                            and not RULE_RE.match(stripped)
                            and not MARKER_RE.match(past)
                        )
                    )
                elif holder == 1:
                    in_text = not (
                        is_delimiter_row(past, 0)
                        or (indent < column + 4 and bool(starts_block_below_text(past) or UNDERLINE_RE.match(stripped)))
                    )
                else:
                    in_text = is_plain_text(past, width)
                if indent >= column and not in_text:
                    break
                plain_end += 1
                continue
            if (
                plain_end == k
                and indent_columns(text) < 4
                and (UNDERLINE_RE.match(text.strip(" \t")) or (code_above and is_delimiter_row(text, 0)))
            ):
                plain_end += 1
                continue
            if plain_end > k and indent_columns(text) >= 4 and is_plain_text(text.lstrip(" \t"), width):
                plain_end += 1
                continue
            if indent_columns(text) >= 4 or not is_plain_text(text, width):
                break
            plain_end += 1
        plain_below = in_base(lines[plain_end]) if plain_end < n else ""
        below_text = plain_below.strip(" \t")
        plain_ends = not below_text or (
            indent_columns(plain_below) < 4
            and (below_text[:1] != ">" or code_above)
            and not UNDERLINE_RE.match(below_text)
            and starts_block_below_text(plain_below)
        )
        item_line = (
            indent_columns(plain_below) < 4
            and below_text[:1] != ">"
            and "|" not in below_text
            and not UNDERLINE_RE.match(below_text)
            and bool(LIST_RE.match(plain_below) or MARKER_RE.match(plain_below))
        )
        if plain_end == k or not (plain_ends or item_line):
            keep_lazy_region(k, column, margin, quote=True)
        elif not plain_ends or (not below_text and margin < sys.maxsize):
            item_end = plain_end
            item = LIST_RE.match(plain_below) if item_line else None
            if item and is_plain_text(item.group(4), width):
                end = plain_end + 1
                while end < n and is_plain_text(lines[end].lstrip(" \t"), width):
                    end += 1
                line_end = in_base(lines[end]) if end < n else ""
                if not line_end.strip(" \t") or (indent_columns(line_end) < 4 and starts_block_below_text(line_end)):
                    item_end = end
            item_keep, item_keep_column, item_keep_margin = item_end, column, margin
        return plain_end == n > k

    # For each line, the greatest text column of a list item line there for
    # which raw_region_in_lazy_item() is true. Empty until the first call.
    lazy_item_reach: list[int] = []

    def raw_region_in_lazy_item(k: int, column: int) -> bool:
        """True if a fence or a raw HTML block (see starts_raw_region())
        can start below ``lines[k]`` in a list item that only the parsers
        read, whose first text column is ``column``: a list item line below
        lazy text of a quote, or a line in such an item. The script reads
        the item line as paragraph text, so it reads no item, and a line of
        the fence or the block can be paragraph text for it, as "y" and "z"
        in "> b", "a", "2. x", "    ~~~", "   y", "   z".

        The item ends at the first line below a blank line that is left of
        ``column``, or above it. The opening line of the fence or the block
        is at ``column`` or right of it. So an opening line with the indent
        ``r`` counts for each column up to ``r`` and up to the indent of
        each first line of text below a blank line between ``lines[k]`` and
        the opening line. The first call reads all the lines once, from the
        last one up, and keeps the greatest such column for each line.
        """
        if not lazy_item_reach:
            reach = -1
            lazy_item_reach.append(reach)
            for j in range(n - 1, 0, -1):
                indent = indent_columns(lines[j])
                if lines[j].strip(" \t") and not lines[j - 1].strip(" \t"):
                    reach = min(reach, indent)
                if starts_raw_region(lines[j]):
                    reach = max(reach, indent)
                lazy_item_reach.append(reach)
            lazy_item_reach.reverse()
        return column <= lazy_item_reach[k]

    def keep_below_lazy_item(k: int, base: int) -> int:
        """Keep the lines below ``lines[k]``, a list item line below lazy
        text of a quote, in whose item the parsers read no open paragraph,
        as "2." or "2. # h" below "> b", "a" (see the list branch of the main
        loop). The script reads the line as paragraph text, and the item is
        open for the parsers only, so the two readings can put the lines
        below in other blocks. ``base`` is the first column of the block
        that holds the line in both readings, or 0. Return the end of the
        lines from ``lines[k]`` that the caller keeps as they are and does
        not read, which is ``k + 1`` or more.

        A fence or a raw HTML block (see starts_raw_region()) in the text of
        the item goes on to its closing line or to the end of the item, also
        past blank lines. Another HTML block that a parser reads there goes
        on to a blank line. As for a list item that the script reads in the
        list branch, those lines stay as they are, and the end of the lines
        that stay is the end of the block. Below them, the lines stay as
        keep_unsure_lines() gives, with the text column of the item as the
        column that holds them in one reading.

        No indent counts there (sys.maxsize), as below a quote. A blank line
        ends the paragraph that the script reads. For the parsers, it ends
        an empty item, and in the item a heading, a quote, a paragraph, and
        an HTML block that is not raw. Indented code in the item goes on
        below a blank line only at 4 or more columns past the text column of
        the item, where the script reads indented code too, which stays as
        it is. So below the blank line, the item is closed, or open for the
        parsers only with no paragraph in it, as below the item line, where
        the script reads indented code in the lines with 4 columns of indent
        past ``base``. A fence or a raw HTML block that the parsers start in
        such a line in the item goes on below those lines. So when the line
        below the blank line is in the item, the lines from there are read
        again as below the item line (see below). A fence or a raw HTML
        block that starts below the item line goes on past blank lines too.

        The script reads the lines directly below that have 4 columns of
        indent past ``base`` as lazy text. For the parsers, a fence or a raw
        HTML block can start in such a line, in the item whose text column
        is the last one of the item line that is not right of the line,
        less than 4 columns past it. It goes on to its closing line or to
        the end of that item, and its lines stay as they are. The script can
        read a list item or a quote in a line of the block with less than 4
        columns of indent past ``base``, and that block can still be open
        below the block of the parsers. Then the lines stay as
        keep_lazy_region() gives, with that text column. The script can also
        start a fence or a raw HTML block in such a line, and its block can
        go on past the block of the parsers: then the lines stay as below a
        block that ends at other lines in the two readings (see below). Else
        the lines below the block are read again in the same way: for the
        parsers, the item is open with no paragraph in it, as below the item
        line, or a line left of the item ended it.

        For the parsers, a line left of the text column of an item ends
        that item when it starts a block there. With no paragraph open above
        it, as below the item line, below a block, or below a blank line,
        any line does. With a paragraph open, a fence or a raw HTML block
        does. A blank line directly below the item line ends the empty item
        of the last marker, as "-" in "2. -", and not the items that hold
        it. When the item line ends in paragraph text of an item or a quote
        in it, as "x" in "2. - x", that paragraph is open below the item
        line. The searches here use only the items that are still open.

        Below those lines, paragraph text is a paragraph in both readings.
        When no paragraph can be open in the item, as directly below the
        item line or below a block in the item, text left of the item ends
        the item for the parsers. Then the lines stay as keep_unsure_lines()
        gives. Else the first line below that text can start a fence or a
        raw HTML block in both readings: for the script below paragraph
        text, which such a block ends, and for the parsers in the item whose
        text column is the last one of the item line that is not right of
        the line, or left of all the items. Left of all the items, both
        readings have the same block there, and no line needs to stay. In an
        item, when the block ends at the same line in both readings, the
        lines below it are read again in the same way. Else the block of one
        reading ends first, and that reading reads the lines below its block
        as new blocks, where the other reading is still in its block. A
        fence or a raw HTML block that it starts there can go on past the
        end of the other block, and so on. The lines stay up to the first
        line where neither reading is in such a block, and from there as
        keep_unsure_lines() gives, as a paragraph can be open in one reading
        only. In these searches, a block goes on to its end in the block
        that holds the item line (raw_region_end() with ``base``): a block
        in an item ends there or above. A heading or a thematic break in the
        item is one block in both readings, and the lines below it are read
        again in the same way, as below the item line. Below the last block,
        the lines stay as keep_unsure_lines() gives (see code_above there).

        Below a blank line or a heading, and at a fence or a raw HTML block
        below text, the script starts a new block. The lines that stay from
        there stay only from that block on (see late_frozen and late_keep),
        so the blocks above it wrap as usual, as a paragraph in the item
        between two such places.

        The function finds those lines with code_lines_end() and lines_at(),
        which read no line. Below nested list items, the item lines below
        each other at less and less indent would each read the same lines
        again. For the same reason, an item line in the lines that the
        function read for an item line above it, up to the line where it
        calls keep_unsure_lines(), reads no line: the lines below it stay as
        keep_lazy_region() gives, which limits its searches (see there).
        """
        nonlocal frozen, lazy_item_stop
        columns, text = item_columns(lines[k])
        column = columns[-1]
        start = k + 1
        if text[:1] not in ("", " ", "\t") and starts_raw_region(text):
            start = raw_region_end(lines, k, column, text, finder)
            frozen = max(frozen, open_element_end(lines, k, start, text, finder=finder))
        elif text[:1] not in ("", " ", "\t") and html_block_starts(text, False, True)[1]:
            start, open_end = html_block_end(lines, k, text, column, width, False, True, first_item, finder)
            frozen = max(frozen, open_end)
        stop = code_lines_end(start, base)
        if k < lazy_item_stop:
            keep_lazy_region(start, column, sys.maxsize, quote=True)
            return start
        lazy_item_stop = stop
        # The indents less than 4 columns past a text column of the line, as
        # ranges. The text columns go up from left to right.
        spans: list[list[int]] = []
        for at in columns:
            if spans and at <= spans[-1][1]:
                spans[-1][1] = at + 4
            else:
                spans.append([at, at + 4])

        # The line where the script starts the block that holds the lines
        # below, when that block does not hold the item line.
        at = start

        def freeze(stay: int) -> None:
            """Keep the blocks that start from ``at`` and above ``stay``.
            With ``at`` at ``start``, keep the block that holds the item line
            too."""
            nonlocal frozen
            if at == start:
                frozen = max(frozen, stay)
            else:
                late_frozen.append((at, stay))

        def keep_from(k: int, keep: Callable[[], object]) -> None:
            """Make ``keep``, a keep of the lines from ``lines[k]``: with
            ``at`` at ``start`` at once, else when the main loop reaches
            ``lines[k]``."""
            nonlocal late_keep
            if at == start:
                keep()
            else:
                late_keep = (k, keep)

        def close_items(indent: int) -> None:
            """End the items of the line whose text column is right of
            ``indent``, and remove their indents from ``spans``."""
            del columns[bisect.bisect_right(columns, indent) :]
            while spans and (not columns or spans[-1][0] > columns[-1]):
                spans.pop()
            if columns:
                spans[-1][1] = columns[-1] + 4

        # True when the item line ends in paragraph text of an item or a
        # quote in it, as "x" in "2. - x": the lines directly below can be
        # lazy text of that paragraph, which ends no item.
        if text[:1] == ">":
            lazy_text = not quote_line_has_no_paragraph(text)
        else:
            lazy_text = text[:1] not in ("", " ", "\t") and is_plain_text(text, width)
        end = start
        while True:
            if end < stop and indents()[end] >= columns[0] and not (lazy_text and end == start):
                # No paragraph is open above the line, so it starts a block
                # and ends the items right of it.
                close_items(indents()[end])
            m = min(lines_at(1, end, low, high) for low, high in spans)
            if m < stop:
                close_items(indents()[m])
                held = columns[-1]
                parsers_end = raw_region_end(lines, m, held, None, finder)
                freeze(open_element_end(lines, m, parsers_end, finder=finder))
                if min(lines_at(2, m + 1, 0, 4), lines_at(2, m + 1, base, base + 4)) < parsers_end:
                    keep_from(end, functools.partial(keep_lazy_region, end, held, sys.maxsize, quote=True))
                    return start
                m = lines_at(1, m + 1, 0, base + 4)
                script_end = raw_region_end(lines, m, base, None, finder) if m < parsers_end else parsers_end
            else:
                m = stop
                # True while the item can hold an open paragraph, which
                # text left of the item goes on with.
                paragraph = stop > end or (lazy_text and end == start)
                while m < n and indents()[m] >= 0:
                    past = lines[m] if indents()[m] < base else " " * (indents()[m] - base) + lines[m].lstrip(" \t")
                    if not is_plain_text(past.lstrip(" \t") if indent_columns(past) >= 4 else past, width):
                        break
                    if indents()[m] >= columns[0]:
                        if not paragraph:
                            close_items(indents()[m])
                        paragraph = True
                    elif not paragraph:
                        # The text ends the item, so no block below it is
                        # in the item.
                        m = n
                        break
                    m += 1
                # Below a blank line, the item goes on for the parsers when
                # the next line is in it. A blank line directly below ends
                # the empty item of the last marker, and not the items that
                # hold it.
                after = next_texts()[m] if m < n and indents()[m] < 0 else n
                if after < n and m == k + 1 and not text.strip(" \t"):
                    close_items(columns[-1] - 1)
                if after < n and columns and indents()[after] >= columns[0]:
                    close_items(indents()[after])
                    end = at = after
                    stop = code_lines_end(end, base)
                    lazy_item_stop = max(lazy_item_stop, stop)
                    continue
                stripped = lines[m].strip(" \t") if m < n else ""
                if (
                    m < n
                    and 0 <= indents()[m] < base + 4
                    and indents()[m] >= columns[0]
                    and bool(
                        HEADING_RE.match(stripped) or (RULE_RE.match(stripped) and not UNDERLINE_RE.match(stripped))
                    )
                ):
                    # A heading or a thematic break in the item is one block
                    # in both readings, with no paragraph below it.
                    close_items(indents()[m])
                    end = at = m + 1
                    stop = code_lines_end(end, base)
                    lazy_item_stop = max(lazy_item_stop, stop)
                    continue
                if not (m < n and 0 <= indents()[m] < base + 4 and starts_raw_region(lines[m])):
                    break
                if indents()[m] < columns[0]:
                    return start
                close_items(indents()[m])
                held = columns[-1]
                at = m
                parsers_end = raw_region_end(lines, m, held, None, finder)
                script_end = raw_region_end(lines, m, base, None, finder)
            if parsers_end != script_end:
                while parsers_end != script_end:
                    low, high = sorted((parsers_end, script_end))
                    m = min(lines_at(1, low, at, past) for at, past in [[0, base + 4], *spans])
                    if m >= high:
                        break
                    m_end = raw_region_end(lines, m, base, None, finder)
                    freeze(open_element_end(lines, m, m_end, finder=finder))
                    if parsers_end < script_end:
                        parsers_end = m_end
                    else:
                        script_end = m_end
                end = max(parsers_end, script_end)
                freeze(end)
                lazy_item_stop = max(lazy_item_stop, end)
                keep_from(end, functools.partial(keep_unsure_lines, end, held, sys.maxsize, base))
                return start
            end = parsers_end
            stop = code_lines_end(end, base)
            lazy_item_stop = max(lazy_item_stop, stop)
        # A line in the item that is no paragraph text, as "   > y" or
        # "   - y" below "2.", starts a block in the item for the parsers and
        # outside it for the script. Below it, a fence or a raw HTML block
        # can still start in the item, and the script can read its lines as
        # lazy text of that block. Then all the lines from the block that
        # holds the lines below stay as they are (see freeze()).
        if m < n and columns and indents()[m] >= columns[0] and raw_region_in_lazy_item(m, columns[0]):
            freeze(n)
            return start
        held = columns[-1] if columns else column
        keep_from(end, functools.partial(keep_unsure_lines, end, held, sys.maxsize, base, True))
        return start

    def keep_open_item(k: int, column: int, margin: int, base: int) -> None:
        """Find the line from which the script reads the lines from
        ``lines[k]`` in other blocks than the parsers, and set
        open_item_stop to it. ``lines[k - 1]`` is lazy text of the paragraph
        of a list item with text column ``column`` for both parsers,
        ``margin`` columns in, and the script ends the item there. ``base``
        is the first column of the block left of the item, or 0. The main
        loop keeps the lines from that line when it reaches it (see
        keep_below_open_item()). A keep at once would keep the lazy text
        above that line too, as the blocks above ``frozen`` stay.

        Both parsers keep the item open below the line, and the script
        reads the lines below in the same way, up to the first of these:

        - A line less than 4 columns past ``base`` that starts a block
          below paragraph text, or a list item line there. It ends the item
          in all readings, so no line needs to stay.
        - A blank line. The item goes on below it in both readings, and
          the script reads a line in the item below it as indented code.
          See keep_below_open_item().
        - A line left of ``column`` where markdown-it ends the item (see
          ends_item in the main loop). The lines below it stay as
          keep_unsure_lines() gives.
        - A line in the item that starts a block below paragraph text, or
          that is a setext underline or a delimiter row there. The script
          reads indented code there, so the lines below it stay as
          keep_unsure_lines() gives. The underline or the delimiter row
          makes the paragraph above it a heading or a table header, so the
          main loop keeps that paragraph as it is. A delimiter row whose
          number of cells differs from that of the line above, which makes
          no table in either reading, stops the scan too: a new wrap of
          the line above it, or of the row into other text, can give a
          line above the row, or above a later row of the paragraph, with
          the same number of cells, and GitHub then reads a table. A
          line that is_lazy_row() accepts does not stop the scan when a
          quote at the start of the item text holds the paragraph (see
          item_paragraph()): both parsers read it as lazy text of the
          paragraph in the quote.
        - A line in the item that is no plain text, when a quote above can
          hold the paragraph, as "> a" in "100. > a". There the line is in
          the item and not in the quote, and both parsers start a block
          there also when it cannot start one below paragraph text, as "+"
          or "2. x".

        markdown-it also ends the item at a line left of ``column`` where
        it starts an HTML block that GitHub does not, as "<search>" (see
        markdown_it_html_start()).

        Lazy text goes on in the paragraph for all readings, also a list
        item line left of ``column`` with 4 columns of indent past
        ``base``. Each line is read once: the script ends the item at
        ``lines[k - 1]``, so the main loop calls the function again only
        below a line where the scan stops.
        """
        nonlocal open_item_stop, open_item_args
        ends = header = False
        while k < n:
            line = lines[k]
            text = line.lstrip(" \t")
            if not text:
                break
            indent = indent_columns(line)
            if indent < base + 4:
                past = " " * (indent - base) + text if indent >= base else line
                if starts_block_below_text(past) or LIST_RE.match(past) or MARKER_RE.match(past):
                    return
            elif indent < column:
                if text[:1] == ">" or (
                    (starts_block_below_text(text) or markdown_it_html_start(text))
                    and not (LIST_RE.match(text) or MARKER_RE.match(text))
                ):
                    margin, ends = indent, True
                    break
            elif indent < column + 4:
                past = " " * (indent - column) + text
                if UNDERLINE_RE.match(text.rstrip(" \t")) or is_delimiter_row(past, 0):
                    if item_paragraph(k - 1, column) == 2 and is_lazy_row(past):
                        k += 1
                        continue
                    header = True
                    break
                if starts_block_below_text(past) or (quote_runs()[0][k] and not is_plain_text(past, width)):
                    break
            k += 1
        if k < n:
            open_item_stop, open_item_args = k, (column, margin, base, ends, header)

    def keep_below_open_item(k: int) -> bool:
        """Keep the lines from ``lines[k]``, the line that keep_open_item()
        found, and return False if the state at the end of the lines is
        not known. Below any line other than a blank line, the lines stay
        as keep_unsure_lines() gives.

        Below a blank line, both parsers keep the item open. The script
        reads each line with 4 or more columns of indent past ``base`` as
        indented code there, and keeps it as it is. In both readings, the
        first line below with less indent is lazy text of a paragraph at
        the end of the item, or starts a new block, as when the script
        reads it below indented code. So the lines from that line stay as
        keep_unsure_lines() gives.
        """
        column, margin, base, ends, _ = open_item_args
        if not lines[k].strip(" \t"):
            while k < n and (not lines[k].strip(" \t") or indent_columns(lines[k]) >= base + 4):
                k += 1
            return k == n or keep_unsure_lines(k, column, margin, base)
        return keep_unsure_lines(k + 1, column, margin, base, ends, item_paragraph(k - 1, column) if ends else 0)

    def tried_delimiter(k: int, base: int) -> bool:
        """True if GitHub can have tried a delimiter row in the paragraph
        that goes on to ``lines[k]``, a table header row of the script.
        ``base`` is the first column of the list item that holds the lines,
        or 0.

        After a delimiter row that makes no table, GitHub starts no table in
        the paragraph (see is_delimiter_row()). So it reads no table at
        ``lines[k]``, where markdown-it can read one. Such a row can also be
        ``lines[k]`` itself, below the paragraph.

        When the paragraph also goes on to the header row of the last call
        for ``base``, only the rows below that row are new. Else each header
        row in a long paragraph could read back to the start of the
        paragraph.
        """
        last, start, found = tried.get(base, (0, 0, False))
        if last >= k:
            last, start, found = 0, 0, False
        first = github_paragraph_start(lines, k, base, last)
        if first > last:
            start, found = first, False
        found = found or any(is_delimiter_row(lines[m], base) for m in range(max(start, last) + 1, k + 1))
        tried[base] = (k, start, found)
        return found

    def quote_lines_block(
        start: int, end: int, above: tuple[int, int, int, bool, int, tuple[int, ...] | None]
    ) -> tuple[bool, bool, int, int, bool, int, int, tuple[int, ...] | None, list[str]]:
        """Read the block at the end of the quote lines ``lines[start:end]``,
        which go on in the quote of the paragraph open above them.

        ``above`` holds the column, the depth, the indent, the exactness,
        the holder, and the list items of that paragraph (see
        quote_paragraph_column), with a column of sys.maxsize when no
        paragraph is open there. Return whether no paragraph is open at the
        end; whether one is open there, with its column, depth, exactness,
        and holder; the index of the first line from which the lines read
        the same with no line above them, or -1; the list items of the
        paragraph at the end; and the lines of the text of the quote that
        open the quotes and list items that hold that first line (see
        container_lines()), which a reflow reads above it. When none of
        these holds, the script cannot tell the block at the end. Each line
        is read once, so the run time is linear in the number of lines.
        """
        column, depth, indent, exact, holder, items = above
        # The lines go on in the quote above when each one is a
        # line of that quote (see quote_paragraph_indent), with
        # its tabs at a column that both parsers give them, and
        # with no more ">" than the quotes that hold the
        # paragraph above in a row (see paragraph_block_at_end).
        # Paragraph text past them goes on with that paragraph,
        # as "\t> b" below "- > - a" and "\t> > b" below
        # "- > > - a", and keeps its column. So does a tag that
        # starts no HTML block for either parser (see
        # is_tag_text()), as "\t> <span>b</span>", and any text with
        # 4 columns of indent past the text column of the list
        # item that holds the paragraph or its quote (see
        # quote_paragraph_holder), as "\t>       - c" below
        # "- > - > - b", or past the markers of a quote that
        # holds the quote of the paragraph, as "\t>     - c" below
        # "- > > - b". A list
        # item with paragraph text starts a paragraph at the text
        # column of the item, as "\t> - b" below "- > - a", and
        # a list item whose text starts with a quote starts one
        # in that quote, as "\t> - > - b" below "- > a" (see
        # quote_text_column()). A list item that can start below
        # paragraph text ends the paragraph in any block, and in
        # the block of the paragraph no other one does. A list
        # item of any kind with less than 4 columns of indent
        # ends the paragraph when it is in a quote that holds the
        # quote of the paragraph, or left of the list item that
        # holds the paragraph or its quote, as "\t> 2. b" there,
        # or in that item, with the indent counted from its text
        # column. A ">" past
        # the quotes that hold the paragraph starts a new quote
        # when it is left of the text of any list item in the
        # last of them, with less than 2 columns of indent in its
        # text, as "\t> > - b" below "- > - a". So do the ">"
        # markers after it, with no 4 columns of indent between
        # them. A blank line, an ATX heading, or a thematic break
        # with less than 4 columns of indent in the text of the
        # quote, or past the text column of that list item when
        # the line is in it, ends the paragraph, as "\t>" below
        # "- > a", and
        # so does a line of "=" or "--" with less than 4 columns
        # of indent in the block of the paragraph, which is a
        # setext underline. In other places, a line of "=" or
        # "-", a thematic break, or a heading ends the paragraph
        # or goes on with it, so the column still counts. Such a
        # line counts only as the last of the lines: below it, a
        # new paragraph can start in another block. But when the
        # paragraph is directly in a quote (see
        # quote_paragraph_holder), no list item of that quote is
        # open, so the lines below a line that ends the
        # paragraph read the same with no line above them, as
        # "  > - b" below "\t> # h" and "- > a". A reflow of
        # their text then gives the block at the end (see
        # fresh_start).
        goes_on_text = column < sys.maxsize
        new_column, new_depth, new_exact, new_holder = column, depth, exact, holder
        # A paragraph directly in the quote is in no list item of it.
        new_items = () if exact and holder == 0 else items if items and items[-1] == holder else None
        fresh_lines: list[str] = []
        closed = ends_text = after_close = False
        # fresh_start is the index that the function returns, and
        # paragraph_start the index of a line with a "|" that starts a
        # paragraph below a line that ends one (see after_close), or -1.
        fresh_start = paragraph_start = -1
        for k in range(start, end):
            spaced = expand_marker_tabs(lines[k]) if (goes_on_text and not ends_text) or after_close else None
            quoted_text = without_quote_markers(spaced) if spaced is not None else ""
            marker_run = spaced[: len(spaced) - len(quoted_text)] if spaced is not None else ""
            markers = marker_run.count(">")
            past = marker_run.split(">", new_depth)[-1].removeprefix(" ")
            # A ">" past the quotes that hold the paragraph, in the list item
            # that holds the paragraph and 4 or more columns past its text
            # column, is text of the paragraph, as "  >       > b" below
            # "- > - a": no block starts there below paragraph text. Left of
            # that item, markdown-it can end the item at such a line, and
            # GitHub reads it as lazy text, so the script does not tell the
            # block there.
            past_indent = indent_columns(past)
            in_holder_past = 0 <= new_holder <= past_indent
            if new_exact and 0 < new_depth < markers and in_holder_past and past_indent - new_holder >= 4:
                quoted_text = past + quoted_text
                marker_run = marker_run[: len(marker_run) - len(past)]
                markers = new_depth
            new_quote = (
                0 < new_depth < markers
                and indent_columns(past) < 2
                and all(len(run) < 5 for run in re.findall(" +", past.rstrip(" ")))
            )
            in_quote = (
                spaced is not None
                and new_depth > 0
                and (markers <= new_depth or new_quote)
                and 0 <= indent_columns(spaced) - indent < 4
            )
            stripped_text = quoted_text.strip(" \t")
            item_indent = indent_columns(quoted_text)
            # Below a line that ends the paragraph (see after_close), a
            # line of the quote left of the list item that holds the
            # paragraph ends that item. When the script knows the list items
            # of the quote, the line is in the last one that is not right
            # of it, or directly in the quote, as "  >   b" in "- > - - a",
            # "  >", "  >   b".
            if after_close and new_items and in_quote and stripped_text and markers == new_depth:
                new_items = tuple(item for item in new_items if item <= item_indent)
                new_holder = new_items[-1] if new_items else 0
            in_holder = new_holder >= 0 and markers == new_depth and item_indent >= new_holder
            # A line of the quote of the paragraph left of the
            # list item that holds it is in no list item of that
            # quote when it has less than 2 columns of indent, or
            # when that item has its text in the first 4
            # columns: a list item in another one has its text at
            # column 4 or later.
            outside_items = new_exact and markers == new_depth and not in_holder and (item_indent < 2 or new_holder < 4)
            in_block = new_exact and in_holder
            block_indent = item_indent - new_holder if in_holder else item_indent
            if in_block:
                item_ends_text = ends_paragraph(quoted_text[new_column:], True)
            elif markers < new_depth or (new_holder >= 0 and markers == new_depth):
                item_ends_text = block_indent < 4
            else:
                item_ends_text = ends_paragraph(quoted_text, True)
            new_item_columns, new_item_text = item_columns(quoted_text)
            nested_column = (
                quote_text_column(new_item_text, width) if new_item_columns and new_item_text[:1] == ">" else -1
            )
            new_item = (
                bool(new_item_columns)
                and item_ends_text
                and (
                    nested_column >= 0
                    or (
                        new_item_text[:1] not in (" ", "\t")
                        and (is_plain_text(new_item_text, width) or is_tag_text(new_item_text, width))
                    )
                )
            )
            underline = bool(UNDERLINE_RE.match(stripped_text))
            rule_or_heading = bool(RULE_RE.match(stripped_text)) or is_heading_line(stripped_text, True)
            # Text with 4 columns of indent goes on with the paragraph.
            # But with 2 or more ">" fewer than the quotes that hold the
            # paragraph, markdown-it reads a line that starts a block as
            # indented code there, as ">     +" below "> > > a", and with
            # one fewer, a ">" there starts a quote.
            deep_line = (in_holder or markers < new_depth) and block_indent >= 4 and bool(stripped_text)
            deep_text = deep_line and (
                in_holder
                or is_plain_text(stripped_text, width)
                or (markers == new_depth - 1 and stripped_text[:1] != ">")
            )
            # Below a line that ends the paragraph in the list
            # item that holds it (see after_close), that item is
            # still open. A blank line, and indented code, a
            # thematic break, or a heading in that item, leave no
            # paragraph open. Paragraph text in the item starts a
            # paragraph at the text column of the item, as
            # "  >     b" below "\t>" and "- > - a", and a list
            # item in the item with paragraph text starts one at
            # its own text column. A line left of that item in
            # no list item of the quote (see outside_items), as
            # "  > - b" there, ends that item, so the lines from
            # it on read the same with no line above them (see
            # fresh_start). In other lines the script cannot tell
            # the block.
            if after_close:
                if in_quote and stripped_text and outside_items:
                    fresh_start, closed, goes_on_text, after_close = k, False, False, False
                    break
                # Where the script knows the list items of the quote, a line
                # that it does not read here reads the same as below the
                # lines that open them (see container_lines()).
                known_items = in_quote and new_items is not None
                if not (in_quote and markers == new_depth and (in_holder or not stripped_text)):
                    closed = goes_on_text = after_close = False
                    if known_items:
                        fresh_start, fresh_lines = k, container_lines(new_depth, new_items or ())
                    break
                if not stripped_text or block_indent >= 4 or rule_or_heading:
                    continue
                if (
                    new_item_columns
                    and new_item_text[:1] not in (" ", "\t")
                    and (nested_column >= 0 or is_plain_text(new_item_text, width) or is_tag_text(new_item_text, width))
                ):
                    new_column = nested_column if nested_column >= 0 else new_item_columns[-1]
                    new_exact, new_holder = nested_column < 0, new_item_columns[-1]
                    new_items = new_items + tuple(new_item_columns) if new_items is not None else None
                elif not new_item_columns and (
                    is_plain_text(quoted_text.lstrip(" \t"), width) or is_tag_text(quoted_text.lstrip(" \t"), width)
                ):
                    new_column = new_holder
                elif not new_item_columns and line_kind([quoted_text], 0, width) == "table":
                    # A line with a "|" starts a paragraph in the item, or
                    # a table with the line below it, as the loop reads
                    # below (see paragraph_start).
                    new_column, paragraph_start = new_holder, k
                else:
                    closed = goes_on_text = after_close = False
                    if known_items:
                        fresh_start, fresh_lines = k, container_lines(new_depth, new_items or ())
                    break
                closed = after_close = ends_text = False
                goes_on_text = True
                if paragraph_start != k:
                    continue
            # Below paragraph text in the list item that holds it, a ">" past
            # the quotes of the paragraph, less than 4 columns past the text
            # column of that item, starts a quote in that item, which ends
            # the paragraph, as "  >     > b" below "- > - - a". When the
            # text past it is paragraph text (see quote_text_column()), the
            # paragraph that it starts is in that quote (see
            # quote_paragraph_exact).
            if (
                goes_on_text
                and new_exact
                and not after_close
                and spaced is not None
                and 0 < new_depth < markers
                and not new_quote
                and new_holder > 0
                and in_holder_past
                and past_indent - new_holder < 4
                and 0 <= indent_columns(spaced) - indent < 4
            ):
                item_quote_column = quote_text_column((past + quoted_text).lstrip(" "), width)
                if item_quote_column < 0:
                    closed = goes_on_text = False
                    break
                new_column, new_exact = item_quote_column, False
                continue
            # When the paragraph is in a quote in the list item that holds it
            # (see quote_paragraph_exact), as "a" in "- > - > - a", a line
            # with no more ">" than the quotes before that item is no line of
            # that quote. The list items of the quote of the line that hold
            # it hold no paragraph, so a block of any kind, as a list item
            # with no text, can start at the line when it has less than 4
            # columns of indent past the last of them. When the line starts a
            # block for both parsers (see ends_lazy_text()), the lines from it
            # on read the same as below the lines that open those items (see
            # container_lines()). Paragraph text, a tag that starts no HTML
            # block (see is_tag_text()), a line of "=" or "--" or a delimiter
            # row (see is_lazy_row()), a line that starts with "|", and a
            # line that looks like a reference definition, as "[r]: /u", are
            # lazy text of the paragraph, and so is any text with 4 or more
            # columns of indent in the item that holds the quote of the
            # paragraph. Neither parser starts a table or a definition in a
            # lazy line, but a line with a "|" counts only with no delimiter
            # row on the next quote line. A line with one more ">" in that
            # item, less than 4 columns past its text column, is a line of
            # that quote, and paragraph text past it goes on with the
            # paragraph too. With more indent, markdown-it goes on with that
            # quote at the ">" too, and GitHub reads lazy text, as
            # "\t>        > > b" below "  >  - > - a", so the script does not
            # tell the block there. The code below reads a blank line, a
            # heading or a thematic break in that item, which ends the
            # paragraph, and a list item in that item or in a quote that
            # holds the quote of that item, which starts one (see new_item),
            # as "\t>     - c" below "> - > - b". The script does not tell the
            # block at other lines.
            # With fewer ">", markdown-it reads a line that starts a block 4
            # or more columns past the quote as indented code or a quote (see
            # deep_line below), so only paragraph text counts there. A ">"
            # that starts a new quote (see new_quote) is left of that item,
            # as in "\t> > - b" below "- > - > - a". It ends the item, and the
            # code below reads the new quote.
            if (
                goes_on_text
                and not new_exact
                and not new_quote
                and not after_close
                and spaced is not None
                and stripped_text
            ):
                in_lines = new_holder >= 0 and 0 <= indent_columns(spaced) - indent < 4
                if in_lines and markers <= new_depth:
                    if markers < new_depth:
                        base = 0
                    elif item_indent >= new_holder:
                        base = new_holder
                    elif new_items is not None or item_indent < 2:
                        # A line with less than 2 columns of indent in the
                        # quote is in no list item of it.
                        base = max((item for item in new_items or () if item <= item_indent), default=0)
                    else:
                        base = -1
                    rest = quoted_text.lstrip(" \t")
                    deep = base >= 0 and item_indent - base >= 4
                    holder_line = markers == new_depth and base == new_holder
                    read_below = not deep and (
                        (holder_line and rule_or_heading) or ((holder_line or markers < new_depth) and new_item)
                    )
                    if base >= 0 and not read_below:
                        below = expand_marker_tabs(lines[k + 1]) if k + 1 < end else ""
                        row_below = below is None or is_delimiter_row(without_quote_markers(below).lstrip(" \t"), 0)
                        if ("|" not in rest or not row_below) and (
                            is_plain_text(rest, width)
                            or is_tag_text(rest, width)
                            or (not deep and (is_lazy_row(rest) or line_kind([rest], 0, width) in ("table", "ref")))
                            or (deep and holder_line)
                        ):
                            continue
                        if (
                            not deep
                            and ends_lazy_text(rest)
                            and (markers < new_depth or new_items is not None or item_indent < 2)
                        ):
                            fresh_start, closed, goes_on_text = k, False, False
                            if markers == new_depth:
                                fresh_lines = container_lines(
                                    new_depth, tuple(item for item in new_items or () if item <= item_indent)
                                )
                            break
                        closed = goes_on_text = False
                        break
                    if base < 0:
                        closed = goes_on_text = False
                        break
                elif in_lines and in_holder_past:
                    if markers == new_depth + 1 and past_indent - new_holder < 4 and is_plain_text(quoted_text, width):
                        continue
                    closed = goes_on_text = False
                    break
                else:
                    closed = goes_on_text = False
                    break
            if in_quote and deep_line and not deep_text:
                closed = goes_on_text = False
                break
            # A thematic break or a heading in no list item of the
            # quote of the paragraph ends the paragraph and each
            # list item of that quote, as "\t> ---" below
            # "- > - a". So the lines from it on read the same with
            # no line above them (see fresh_start).
            if in_quote and outside_items and new_holder > 0 and rule_or_heading:
                fresh_start, closed, goes_on_text = k, False, False
                break
            # A list item with no text and with fewer ">" than the quotes
            # that hold the paragraph, as "  > -" below "- > > a", ends the
            # quotes right of its markers, which hold no list item between
            # them, and starts a list item in the quote of its markers: no
            # paragraph is open there. So the lines from it on read the same
            # with no line above them.
            if (
                in_quote
                and new_exact
                and markers < new_depth
                and block_indent < 4
                and new_item_columns
                and not new_item_text.strip(" \t")
            ):
                fresh_start, closed, goes_on_text = k, False, False
                break
            # A new quote whose text has 4 or more columns of indent holds
            # indented code, as "  > >     b" below "- > a".
            closed = in_quote and (
                not stripped_text
                or (block_indent < 4 and rule_or_heading)
                or (in_block and block_indent < 4 and underline)
                or (new_quote and item_indent >= 4)
            )
            # A line outside the list item or the quote that holds
            # the paragraph goes on with it as lazy text, unless it
            # starts a block there. A line of "=" or "--" starts
            # none for both parsers (see is_lazy_row()), as
            # "\t> --" below "- > - a".
            lazy_line = new_exact and (markers < new_depth or (markers == new_depth and item_indent < new_holder))
            lazy_underline = underline and not rule_or_heading and not MARKER_RE.match(stripped_text) and lazy_line
            ends_text = closed or (
                in_quote and not new_quote and not deep_text and not lazy_underline and (underline or rule_or_heading)
            )
            if closed and k + 1 < end and new_exact and new_holder == 0:
                fresh_start, closed, goes_on_text = k + 1, False, False
                break
            # A blank line, or a line in the list item that holds
            # the paragraph, ends the paragraph and leaves that
            # item open (see after_close above). When the paragraph is in
            # a quote in that item (see quote_paragraph_exact), the line ends
            # that quote too, as ">" below "- > - > - a", and the script
            # knows the item when it knows the list items of the quote of
            # the line.
            if (
                closed
                and (new_exact or new_items is not None)
                and new_holder > 0
                and markers == new_depth
                and (in_holder or not stripped_text)
            ):
                new_exact = after_close = True
                continue
            # A blank line with fewer ">" than the quotes that hold the
            # paragraph ends the quotes right of its markers, which hold no
            # list item between them, and the paragraph. So the lines below
            # it read the same with no line above them.
            if closed and not stripped_text and k + 1 < end and markers < new_depth:
                fresh_start, closed, goes_on_text = k + 1, False, False
                break
            # A table header in the block of the paragraph, with
            # a delimiter row in that block on the next line of
            # the same quote, starts a table for both parsers,
            # which ends the paragraph, as "\t> |a|" and
            # "  > |-|" below "- > a". When each line below them
            # is a row of that table in that block, no paragraph
            # is open at the end. Else a paragraph can start in
            # another block below the table, and only when the
            # paragraph is directly in a quote do the lines from
            # the table on read the same with no line above them.
            # The loop stops at the table, so it reads no line
            # twice.
            # A new quote holds its first line directly.
            table_depth, table_holder, table_exact = (
                (markers, 0, True) if new_quote else (new_depth, new_holder, new_exact)
            )
            table_rows: list[str] = []
            if (in_block or new_quote) and in_quote and block_indent < 4 and k + 1 < end and "|" in quoted_text:
                for m in range(k, end):
                    row_spaced = expand_marker_tabs(lines[m])
                    if row_spaced is None:
                        break
                    row_text = without_quote_markers(row_spaced)
                    row_markers = row_spaced[: len(row_spaced) - len(row_text)].count(">")
                    if (
                        row_markers != table_depth
                        or not 0 <= indent_columns(row_spaced) - indent < 4
                        or not 0 <= indent_columns(row_text) - table_holder < 4
                        or (m > k + 1 and not continues_table([row_text], 0, width, False))
                    ):
                        break
                    table_rows.append(row_text)
                    if len(table_rows) == 2 and not (
                        is_table_start(table_rows, 0) and is_markdown_it_table_start(table_rows, 0, table_holder)
                    ):
                        table_rows = []
                        break
            if len(table_rows) >= 2:
                closed, goes_on_text = len(table_rows) == end - k, False
                if not closed and table_exact and table_holder == 0:
                    fresh_start = k
                break
            # A line with a "|" where no table starts goes on with
            # the paragraph too. A delimiter row left of the block
            # of the paragraph is lazy text of it, as "  > |-|"
            # below "- > - a", and "\t>   |a|". So is another line
            # with a "|" when the quote line below it is no
            # delimiter row in that block, or when no quote line
            # is below it: neither parser starts a table in a
            # lazy line.
            # A delimiter row that starts a paragraph, where no table
            # starts, is paragraph text too. Neither parser starts a
            # table at lazy text with a lazy delimiter row below it.
            pipe_text = False
            if in_quote and "|" in quoted_text and line_kind([quoted_text], 0, width) == "table":
                if is_delimiter_row(quoted_text, new_holder if in_holder else 0):
                    # In the block of the paragraph, a delimiter row whose
                    # cells do not match the line above makes no table for
                    # either parser, as "|-|-|" below "a".
                    above_line = lines[k - 1] if k > start else lines[start - 1] if start > 0 else ""
                    header = [above_line[line_start_end(above_line) :], quoted_text]
                    pipe_text = (
                        lazy_line
                        or k == paragraph_start
                        or (
                            in_block
                            and k > 0
                            and not is_table_start(header, 0)
                            and not is_markdown_it_table_start(header, 0, 0)
                        )
                    )
                elif k + 1 == end:
                    pipe_text = True
                else:
                    below_spaced = expand_marker_tabs(lines[k + 1])
                    below_text = without_quote_markers(below_spaced) if below_spaced is not None else None
                    if below_spaced is not None and below_text is not None:
                        below_markers = below_spaced[: len(below_spaced) - len(below_text)].count(">")
                        below_lazy = new_exact and (
                            below_markers < new_depth
                            or (below_markers == new_depth and indent_columns(below_text) < new_holder)
                        )
                        pair = [quoted_text, below_text]
                        pipe_text = not (is_table_start(pair, 0) or is_markdown_it_table_start(pair, 0, 0)) or (
                            (in_block or lazy_line) and below_lazy
                        )
            # A line that looks like a reference definition, as "[r]: /u",
            # is text of the paragraph above it: no definition starts below
            # paragraph text, also in a lazy line.
            goes_on_text = in_quote and (
                is_plain_text(quoted_text, width)
                or (block_indent < 4 and is_tag_text(quoted_text.lstrip(" \t"), width))
                or ((lazy_line or in_block) and block_indent < 4 and line_kind([stripped_text], 0, width) == "ref")
                or new_item
                or deep_text
                or ends_text
                or lazy_underline
                or pipe_text
                or (in_block and bool(new_item_columns) and not item_ends_text)
            )
            if new_item:
                # The new list item is in the items of the quote that are
                # not right of its marker.
                new_items = (
                    tuple(item for item in new_items if item <= item_indent) + tuple(new_item_columns)
                    if new_items is not None and markers == new_depth
                    else None
                )
                new_column = nested_column if nested_column >= 0 else new_item_columns[-1]
                new_depth, new_exact, new_holder = markers, nested_column < 0, new_item_columns[-1]
            elif new_quote:
                new_column, new_depth, new_exact, new_holder, new_items = 0, markers, True, 0, ()
        return closed, goes_on_text, new_column, new_depth, new_exact, new_holder, fresh_start, new_items, fresh_lines

    def keep_indented_text(k: int, base: int | None) -> None:
        """Keep the lines that indented_text_end() gives for ``lines[k]``.

        ``lines[text_end]`` is blank or past the last line. So a line above
        ``text_end`` gives no later end, and the search is not done again.
        Else each line of a long block could search to its end.
        """
        nonlocal frozen, text_end
        if k >= text_end:
            text_end = max(text_end, indented_text_end(lines, k, base))
            frozen = max(frozen, text_end)

    def keep_quoted_definition(
        j: int, texts: list[str], base: int, same_quote: bool = False, first: int | None = None
    ) -> bool:
        """Keep the lines from ``lines[j]`` on that a reference definition
        in a quote above them can go on over, and return True if they stay.
        ``texts`` holds the lines of that quote below its last blank line,
        without the ">" marker of the quote itself. ``base`` is the first
        column of the list item that holds the quote, or 0. ``same_quote``
        is True when ``lines[j]`` can be a line of that quote, as below a
        list item whose text starts the quote. ``first`` is the index of
        the line of ``texts`` where the paragraph at the end of the quote
        starts, when one can be open there (see paragraph_at_end in
        reflow_lines()), or None.

        The definition can go on below the quote, on lazy continuation
        lines: its label, its destination, and its title. A quote line below
        them continues the same paragraph when its text can be a line of the
        definition, so the definition can go on past it. That holds for
        "> ===" too: markdown-it reads it as a line of a title that is still
        open. A quote line left of ``base`` starts another quote. markdown-it
        ends the quote at a lazy line that is a list item of any kind, as
        "2. b", and a quote line below it starts a new quote, which this
        function reads when the main loop gets to it. So the lines end above
        such a list item. Each line is then read for at most one quote, and
        the run time stays linear. A quote line in the lines read can start
        a quote that ends at or above ``quote_end``. Its lines and the lines
        below it give no new end and no new "]:", so they are not read
        again. That holds because the lines read go on with the paragraph at
        the end of the quote: the caller must call the function only when a
        line below the quote can be lazy text of that paragraph.

        A definition starts a paragraph, so its label starts a line of
        ``texts``, after any quote markers and list markers. With no such
        line, the lines below hold no definition of the quote. They do not
        count as read either: a quote below them can hold a definition.

        When markdown-it can read a definition over lines that stay, as "[a"
        in a quote above the lazy line "b]: /u", that ends where GitHub
        keeps the paragraph open (see definition_unsure_line()), the state
        at the end is not known. From the line below the definition, the
        lines are lazy text of the paragraph of the quote for GitHub and
        new blocks for markdown-it, as below a quote whose end the script
        cannot read. So they stay as keep_unsure_lines() gives. Below a
        definition in a quote inside the quote, a line of the quote is
        lazy text of the inner quote, and the lines from ``lines[j]`` stay
        as lazy_region_end() gives.
        """
        nonlocal frozen, quote_end, known
        starts = [p for p, text in enumerate(texts) if text[line_start_end(text) :].startswith("[")]
        if j <= quote_end or not starts:
            return False
        k = j
        # The text of each line from lines[j] that the definition can go on
        # over, and True for each such line that is a line of the quote.
        below: list[str] = []
        quoted_below: list[bool] = []
        # A line 4 columns past ``base`` or more goes on with the definition
        # as text, also when it starts with ">".
        while k < n:
            quoted = lines[k].lstrip(" ")[1:].removeprefix(" ")
            if (
                (j < k or same_quote)
                and lines[k].lstrip(" ").startswith(">")
                and base <= indent_columns(lines[k]) < base + 4
                and continues_definition([quoted], 0, width)
            ):
                below.append(quoted)
                quoted_below.append(True)
            elif continues_definition(lines, k, width):
                text = " " * max(0, indent_columns(lines[k]) - base) + lines[k].lstrip(" \t")
                if indent_columns(text) < 4 and (LIST_RE.match(text) or MARKER_RE.match(text.strip(" \t"))):
                    break
                below.append(text)
                quoted_below.append(False)
            else:
                break
            k += 1
        quote_end = k
        if k > j and any("]:" in text for text in texts + lines[j:k]):
            frozen = max(frozen, k)
            unsure = definition_unsure_line(j, k, texts, below, quoted_below, base, first)
            if unsure is not None:
                known = False
                if unsure >= j and (unsure == k or not quoted_below[unsure - j]):
                    keep_unsure_lines(unsure, base)
                else:
                    keep_lazy_region(min(range(j, k), key=lambda m: indent_columns(lines[m])), base, quote=True)
            return True
        return False

    def definition_unsure_line(
        j: int,
        k: int,
        texts: list[str],
        below: list[str],
        quoted_below: list[bool],
        base: int,
        first: int | None,
    ) -> int | None:
        """Return the index of the line below a reference definition that
        markdown-it can read in the paragraph at the end of ``texts``, when
        the definition ends where GitHub keeps the paragraph open, or None.
        For a line of ``texts``, the index is below ``j``. ``texts``, ``j``,
        ``base``, and ``first`` are as in keep_quoted_definition(),
        ``lines[j:k]`` are the lines below that the definition can go on
        over, ``below`` holds their text, and ``quoted_below`` is True for
        each one that is a line of the quote.

        A definition starts a paragraph, at ``texts[first]``. markdown-it
        reads no paragraph below a definition, and GitHub keeps the
        paragraph open (see definition_end()). A line of the quote that
        holds the definition can start the next definition. Else it is
        paragraph text in the quote for both. A line that is not a line of
        that quote, as a lazy line, is outside the quote for markdown-it and
        in the paragraph of the quote for GitHub, unless it ends the quote
        for both (see ends_lazy_text()). The same holds for ``lines[k]``
        below a definition that goes on to ``lines[k - 1]``. A line in a
        list item is read from ``base``. A line indented 4 columns or more
        that is left of ``base`` is text for GitHub, and for markdown-it a
        line at ``base``.
        """
        if first is None:
            return None
        head = texts[first]
        depth = head[: line_start_end(head)].count(">")
        if not head[line_start_end(head) :].startswith("["):
            return None
        rest = texts[first + 1 :]
        source = [head[line_start_end(head) :]] + [without_quote_markers(text) for text in rest] + below
        in_quote = (
            [True]
            + [text[: line_start_end(text)].count(">") == depth for text in rest]
            + [quoted and not depth for quoted in quoted_below]
        )
        start = 0
        end = None
        while start < len(source) and in_quote[start]:
            label_end = label_end_line(source, start, width)
            label = "\n".join(source[start : label_end + 1]) if label_end > start else None
            found = (
                ref_def_end(source, label_end, width, 0, label) if label or REF_DEF_RE.match(source[start]) else None
            )
            if found is None or found <= start:
                break
            end = start = found
        if end is None or end < len(source) and in_quote[end]:
            return None
        m = j + end - (len(source) - len(below))
        if m == k == n:
            return m
        if m == k:
            indent = indent_columns(lines[k])
            text = " " * max(0, indent - base) + lines[k].lstrip(" \t")
        else:
            indent = indent_columns(lines[m]) if m >= j and not quoted_below[m - j] else 0
            text = source[end]
        return None if (indent < 4 or base <= indent < base + 4) and ends_lazy_text(text) else m

    while i < n:
        if late_keep and late_keep[0] <= i:
            keep_lines = late_keep[1]
            late_keep = None
            keep_lines()
        if 0 <= item_keep <= i:
            keep_lazy_region(item_keep, item_keep_column, item_keep_margin, quote=True)
            item_keep = -1
        if 0 <= open_item_stop <= i:
            known = keep_below_open_item(open_item_stop) and known
            open_item_stop = -1
        if not text_above and i != open_paragraph_end:
            paragraph_first = i
        line = lines[i]
        lead = indent_of(line)
        kind = line_kind(lines, i, width)
        list_content = items[-1] if items else None
        # A line that ends a quote in both readings below paragraph text of
        # the quote (see ends_text_in_item()), as "2." or "-", ends the quote
        # for any text of it. So no line below it is lazy text of a quote
        # above. A quote that starts on the line sets the state below. The
        # check is needed only while the state is set.
        if (
            (quote_paragraph_end >= 0 or quote_paragraph_column < sys.maxsize)
            and ">" not in line[: line_start_end(line)]
            and ends_text_in_item(line)
        ):
            quote_paragraph_end, quote_paragraph_column = -1, sys.maxsize

        if kind == "blank":
            # A list item can start with at most one blank line, and the
            # first line of an item with no text counts as one. So a blank
            # line directly below such an item ends it.
            if below_empty and items:
                items.pop()
            keep(i, i + 1)
            lazy = text_above = below_empty = table_above = False
            known = True
            # A blank line ends a paragraph and a table, so none is open
            # below a blank last line.
            closed_at_end = i + 1 == n
            i += 1
            continue
        # The text column of an empty list item on the line above, or -1.
        empty_column = items[-1] if below_empty and items else -1
        below_empty = False

        # A block that starts left of the text of the list item ends the
        # item. A line that only continues the paragraph of the item does
        # not. Directly below an item or a quote, these lines are paragraph
        # text for a Markdown parser: a "Key: value" line, a reference
        # definition, a shell line, a definition line, and a line of "=" or
        # of "--", and a line with a "|" that starts no table. A table
        # cannot start there when its delimiter row is left of the list item.
        # A single "-" is an empty list item there. A line that only the
        # script reads as a heading, such as "#" and a non-breaking space, is
        # paragraph text for markdown-it and GitHub.
        loose_heading = kind == "heading" and not is_heading_line(line.lstrip(" \t"), True)
        continues = lazy and (
            kind in ("meta", "ref", "shell", "definition")
            or loose_heading
            or (kind == "rule" and not RULE_RE.match(line.strip(" \t")) and not MARKER_RE.match(line))
            or (
                kind == "table"
                and (not is_table_start(lines, i) or (bool(items) and indent_columns(lines[i + 1]) < items[-1]))
            )
        )
        margin = indent_columns(line)
        # Left of the text of the list item, paragraph text can continue the
        # paragraph of the item or start a paragraph below the list. See
        # lazy_region_end(). A line in the lines that it keeps for a lazy line
        # above, and not left of that line, needs no new call. Indented code
        # cannot start below a paragraph, so GitHub reads a line with 4
        # columns of indent past the block left of the item as paragraph text
        # there too, of any kind. markdown-it can read such a line as a block
        # that ends the item, and the script reads it as indented code. A code
        # span can then start on the line, as on a line of four spaces and
        # "```", and go on in the lines below it, where GitHub keeps the indent
        # in the span. The script does not see such a span.
        new_lazy = i >= lazy_end or margin < lazy_margin
        indented = "`" in line and margin >= held_column(margin) + 4
        if new_lazy and lazy and items and margin < items[-1] and (continues or indented or kind in ("text", "math")):
            lazy_end, lazy_margin = lazy_region_end(lines, i, items[-1], finder, indents(), None, region_ends()), margin
            frozen = max(frozen, lazy_end)
        # The text column of the list item that the line is left of, while
        # a paragraph in that item can be open, or -1 (see ends_item).
        left_column = items[-1] if lazy and items and margin < items[-1] else -1
        # True if the line is left of the text of the list item that holds
        # the line above it (see goes_on in the quote branch).
        leaves_item = bool(items) and margin < items[-1]
        if not continues:
            while items and margin < items[-1]:
                items.pop()
            list_content = items[-1] if items else None

        # The line is indented code when it has 4 columns of indent past the
        # list item that is still open, or past the margin when no item is open.
        # Any other line with a tab in its indent stays as it is too, except a
        # fence line or an HTML line: the code block or the HTML block that
        # it opens must be known.
        is_code = margin >= 4 and (list_content is None or margin >= list_content + 4)
        # The first column of the list item that holds this line, or 0.
        item_column = list_content if list_content is not None and margin >= list_content else 0
        # The value of text_in for paragraph text that starts or goes on at
        # this line. Text that continues the paragraph above is in the same
        # block. Directly below a quote, text can be lazy text of the quote,
        # also of a quote in a list item, as "Key: v" below "- > a". Then the
        # block is not known. Below lines at whose end both parsers read a
        # paragraph open in a block that the script knows, text goes on with
        # that paragraph, as "c" below "- a" and "--".
        if text_above:
            holder = text_in
        elif i == open_paragraph_end and 0 <= open_paragraph_column < sys.maxsize:
            holder = open_paragraph_column
        elif continues and list_content is not None and not quote_runs()[0][i - 1]:
            holder = list_content
        elif lazy:
            holder = -1
        else:
            holder = item_column

        # markdown-it reads any block as a table when its first line is a
        # table header, such as a list item, a quote, a heading, or a
        # "Key: value" line. A table that both parsers read is formatted
        # below, and a line of indented code is no table header. Directly
        # below paragraph text, a line with 4 columns of indent is no code
        # but text of the paragraph. The script keeps it as it is, so the
        # rows of a table that it starts must stay too. So must the rows of a
        # table whose header has a tab in its indent: the script keeps such
        # a line as it is.
        if text_above if is_code else not (kind == "table" and is_table_start(lines, i) and "\t" not in lead):
            freeze_tables(lines[i : i + 1], i, item_column)

        # True if the line is paragraph text. A line of "=" or of "--" with
        # no paragraph text above it is no setext underline but paragraph
        # text. A single "-" is an empty list item there. The script keeps a
        # line that only it reads as a heading as it is.
        is_text = (
            kind in ("text", "shell", "definition", "meta")
            or (
                kind == "rule"
                and not continues
                and not text_above
                and line.strip(" \t") != "-"
                and not RULE_RE.match(line.strip(" \t"))
            )
            or loose_heading
        )

        if is_code or ("\t" in lead and not fence_marker(line) and kind != "html"):
            # A line with a tab that is no code can be paragraph text of a
            # list item. Below paragraph text, "2." starts no list.
            j = i + 1
            # Such a line can also open a quote or a list item, as a tab and
            # "> b" or a tab and "- b" below "- a". The script reads no block
            # in the line. A ">" line below a quote that can be open is a
            # line of that quote, which the script reads, so it does not
            # count. Lines with a tab in their indent directly below the
            # line can go on with its block. A line below them with no tab
            # in its indent can be lazy text of the block, or a line of the
            # quote: in "- a", a tab and "> b", "  `x", "  y`", markdown-it
            # keeps the indent of "y`" in the code span, and in "- a", a tab
            # and "- b", "  --", the "--" is no setext underline of "a". So
            # the lines from there stay as they are, up to the end that
            # lazy_region_end() gives, unless both parsers start another
            # block than a quote at that line (see
            # starts_block_below_text()). keep_lazy_region() limits these
            # searches, so many such lines do not each read the lines below.
            if "\t" in lead:
                opens = not is_code and (
                    (line.lstrip(" \t")[:1] == ">" and not (i - 1 >= 0 and quote_runs()[0][i - 1]))
                    or bool(LIST_RE.match(line) or MARKER_RE.match(line))
                )
                if opens or i == tab_block_end:
                    tab_block_end = j
                line_below = lines[j] if j < n else ""
                if (
                    j == tab_block_end
                    and line_below.strip(" \t")
                    and "\t" not in indent_of(line_below)
                    and not (
                        indent_columns(line_below) < 4
                        and line_below.lstrip(" \t")[:1] != ">"
                        and starts_block_below_text(line_below)
                    )
                ):
                    keep_lazy_region(j, list_content if list_content is not None else 0, quote=True)
            # markdown-it reads a ">" with any indent directly below a line
            # of a quote, or below lazy text of a paragraph in the quote (see
            # quote_runs()), as a line of that quote. GitHub reads a ">"
            # indented 4 columns past its block as indented code, or as lazy
            # text of a paragraph. Below a heading in the quote, as in
            # "> # h" above "    >a", the two parsers then read the lines
            # below in other blocks: markdown-it reads "|a|" and "|-|" below
            # "    >a" as text of the paragraph "a", and GitHub as a table. So
            # the lines below stay as they are, up to where both read the
            # same blocks again (see lazy_region_end()). A line in the lines
            # that stay needs no end of its own: a smaller indent can move
            # the end only past lines indented 4 columns past their block,
            # which both parsers read as indented code. So each line is read
            # once.
            quote_below = (
                is_code
                and line.lstrip(" \t")[:1] == ">"
                and (i == quote_lines_end or (lazy and i > 0 and quote_runs()[0][i - 1]))
            )
            if quote_below:
                quote_lines_end = quote_paragraph_end = i + 1
                quote_paragraph_column, quote_paragraph_exact, quote_paragraph_holder = 0, False, -1
                quote_paragraph_items = None
                quote_paragraph_depth, quote_paragraph_indent, quote_paragraph_start = 0, 0, -1
                if i >= quote_code_end:
                    column = list_content if list_content is not None else 0
                    quote_code_end = lazy_region_end(lines, i, column, finder, indents(), None, region_ends())
                    frozen = max(frozen, quote_code_end)
                # When the text of the quote line opens a fence or a raw
                # region for markdown-it, as "~~~" in "    > ~~~" or in
                # "    > - ~~~", that region goes on in the quote lines below,
                # also in a line with only quote markers, as "> > ", whose
                # trailing space is code text there. So these lines stay as
                # they are. The run of quote lines below a line in such a run
                # ends where the run ends, so each line is read once.
                quote_body = item_columns(without_quote_markers(line))[1]
                if indent_columns(quote_body) < 4 and starts_raw_region(quote_body):
                    if quote_run_end <= i:
                        quote_run_end = i + 1
                        while quote_run_end < n and lines[quote_run_end].lstrip(" \t")[:1] == ">":
                            quote_run_end += 1
                    quote_code_end = max(quote_code_end, quote_run_end)
                    frozen = max(frozen, quote_code_end)
            # markdown-it marks a lazy line of a quote with an indent of -1.
            # A quote in that quote checks such a line for a block start with
            # no check of its indent. So below a paragraph in a quote in a
            # quote, as "> > a" or "> - > a", markdown-it ends the quotes at a
            # line with 4 columns of indent whose text starts a block, as
            # "    # b", "    +", or "    > b", and reads indented code there.
            # GitHub reads lazy text of that paragraph. Below a quote of one
            # level, both parsers read such a line as lazy text.
            block_text = line.lstrip(" \t")
            ends_quotes = (
                is_code
                and quote_runs()[4][i]
                and (
                    block_text[:1] == ">"
                    or bool(LIST_RE.match(block_text) or MARKER_RE.match(block_text))
                    or starts_block_below_text(block_text)
                    or markdown_it_html_start(block_text)
                )
            )
            # In a list item, markdown-it also checks a line left of the item
            # text for a block start with no check of its indent. So below a
            # paragraph of an item whose text is 5 or more columns past its
            # block, as "  1. a" or "100. a", markdown-it ends the paragraph
            # and the item at a line with 4 columns of indent past that block
            # whose text starts a block, as "    # b" or "    > b", and reads
            # indented code there. It checks the indent of a list marker
            # against the block that holds the list, so "    - b" does not
            # end the item. GitHub reads lazy text of the paragraph. An HTML
            # block that only markdown-it starts there, as "<search>", ends
            # the item too.
            ends_item = (
                is_code
                and left_column >= 0
                and (block_text[:1] == ">" or starts_block_below_text(block_text) or markdown_it_html_start(block_text))
                and not (LIST_RE.match(block_text) or MARKER_RE.match(block_text))
            )
            # Indented code with no paragraph text above it and with no list
            # item line above it is indented code for both parsers, so no
            # paragraph is open at its end. So is indented code directly
            # below an empty list item and left of its text column, as
            # "    b" below "   -": a list item that starts with a blank line
            # ends at the next line that is not in it. A ">" that markdown-it
            # reads as a line of the quote above can start a paragraph in
            # that quote.
            if j == n:
                closed_at_end = (
                    is_code
                    and known
                    and not (lazy or text_above or table_above or quote_below)
                    and i != open_paragraph_end
                    and (i <= first_item or margin < empty_column)
                    and i < markdown_it_only
                )
            # Indented code cannot start directly below lines at whose end
            # both parsers read a paragraph open, so the line is lazy text of
            # that paragraph, unless markdown-it ends the quotes or the list
            # item there, or reads a line of a quote above whose text is no
            # paragraph text, as ">       >" below "> a". Its text ends the
            # paragraph there. Paragraph text, as "b" in "    > b", goes on
            # with the paragraph.
            quote_text_ends = quote_below and not is_plain_text(block_text[1:].lstrip(" \t"), width)
            if is_code and i == open_paragraph_end and not (ends_quotes or ends_item or quote_text_ends):
                open_paragraph_end = j
            # So is indented code where lazy text of the paragraph of a quote
            # can start (see quote_paragraph_end), as "    - c" below "|a|"
            # and "|-|" below "> - a". When the paragraph is not known to be
            # open, the column of the quote stays 0.
            if (
                is_code
                and i == quote_paragraph_end
                and quote_paragraph_column < sys.maxsize
                and not (ends_quotes or ends_item or quote_text_ends)
            ):
                quote_paragraph_end = j
            # Where markdown-it ends the quotes or the list item, the two
            # readings put the lines below in other blocks, as below a quote
            # whose end the script cannot read (see keep_unsure_lines()).
            # GitHub keeps the item open below a blank line, so there a line
            # indented past this line can be in the item for GitHub only.
            # Paragraph text from the line below to the end of the lines
            # holds a paragraph open at the end in both readings. But that
            # paragraph starts below the indented code for markdown-it, and
            # above this line for GitHub. Only markdown-it can then read a
            # reference definition at the start of that text, as "[a" below
            # "    >" in "-    a", "    >", "[a", "b]: /u". When the label
            # of such a definition ends with "]:" in the lines, the state at
            # the end is not known. When the label goes on to the last line,
            # lazy text below a quote that holds the lines can end it. The
            # paragraph at the end then starts there (see paragraph_at_end),
            # so that the quote branch of the caller reads that definition
            # (see keep_quoted_definition()). GitHub reads no definition
            # there, because a label cannot hold the "[" of that line.
            if ends_item or (ends_quotes and lazy):
                base = list_content if list_content is not None and ends_item else 0
                if ends_item:
                    text_to_end = keep_unsure_lines(
                        j, left_column, margin, base, True, item_paragraph(i - 1, left_column)
                    )
                else:
                    text_to_end = keep_unsure_lines(j, list_content if list_content is not None else 0)
                md_first = code_lines_end(j, base) if ends_item else j
                label_open = LABEL_START_RE.match(lines[md_first]) if text_to_end and md_first < n else None
                if label_open and (
                    REF_DEF_RE.match(lines[md_first]) or label_end_line(lines, md_first, width) > md_first
                ):
                    text_to_end = False
                elif label_open and all(
                    LABEL_LINE_RE.fullmatch(lines[m] if m > md_first else lines[m][label_open.end() :])
                    for m in range(md_first, n)
                ):
                    paragraph_first = md_first
                known = known and text_to_end
            elif is_code and left_column >= 0:
                # Both parsers read any other such line as lazy text of the
                # paragraph of the item, as "    - b" or "    <span>" below
                # "  1. a". The script ends the item at the line (see the
                # loop that ends list items above). See keep_open_item().
                base = list_content if list_content is not None else 0
                keep_open_item(j, left_column, margin, base)
            if not is_code:
                lazy = True
                known = False
                # A quote, a heading, and a list item with text and with no
                # number other than 1 end the paragraph above them. When the
                # text past the list and quote markers is paragraph text, a
                # new paragraph starts in a block that the script cannot
                # tell, so the state stays as it is.
                ends_text = kind == "quote" or (kind == "heading" and not loose_heading)
                item = LIST_RE.match(line)
                if item and item.group(4).strip(" \t"):
                    ends_text = ends_text or int(item.group(2)[:-1] or 1) == 1
                text = line[line_start_end(line) :]
                if line_kind([text], 0, width) in ("text", "meta", "shell", "definition", "ref"):
                    ends_text = False
                if is_text:
                    text_above, text_in = True, holder
                elif ends_text:
                    text_above = False
                if kind == "ref" and not (text_above or continues):
                    note_definition(lines, i, i, item_column)
                # The quote lines below a quote line with a tab in its indent
                # stay too: they can be in the same quote, for example in a
                # fence that the line opens.
                if kind == "quote":
                    while j < n and lines[j].lstrip(" \t").startswith(">"):
                        j += 1
                    # The lines go on in the quote above when each one is a
                    # line of that quote (see quote_lines_block()).
                    tab_above = (
                        quote_paragraph_column if i == quote_paragraph_end else sys.maxsize,
                        quote_paragraph_depth,
                        quote_paragraph_indent,
                        quote_paragraph_exact,
                        quote_paragraph_holder,
                        quote_paragraph_items,
                    )
                    (
                        closed,
                        goes_on_text,
                        new_column,
                        new_depth,
                        new_exact,
                        new_holder,
                        fresh_start,
                        new_items,
                        fresh_lines,
                    ) = quote_lines_block(i, j, tab_above)
                    quote_paragraph_items = None
                    # A quote line that no quote above can hold, as a ">"
                    # left of the list item that holds the quote above,
                    # starts a new quote. Its lines read the same with no
                    # line above them. So when each one is a line of that
                    # quote, with its tabs at a column that both parsers
                    # give them, a reflow of their text gives the block at
                    # the end. So does a reflow of the text of the lines
                    # from fresh_start, which read the same with no line
                    # above them. The script reads that text in no other
                    # place, so the run time stays linear.
                    text_start = -1
                    if not is_code and quote_depth == 0:
                        text_start = (
                            i
                            if i == 0
                            or not quote_runs()[0][i - 1]
                            or (i == quote_paragraph_end and indent_columns(line) < quote_paragraph_indent)
                            else fresh_start
                        )
                    quote_texts: list[str] = []
                    if text_start >= 0:
                        for k in range(text_start, j):
                            spaced = expand_marker_tabs(lines[k])
                            marker_at = len(spaced) - len(spaced.lstrip(" ")) if spaced is not None else -1
                            if spaced is None or not item_column <= marker_at < item_column + 4:
                                break
                            new_text = spaced[marker_at + 1 :]
                            quote_texts.append(new_text[1:] if new_text[:1] == " " else new_text)
                    quote_lines_end = quote_paragraph_end = j
                    # A last line of the quote that has no paragraph at its
                    # end, whatever the lines above it hold (see
                    # quote_ends_with_no_paragraph()), as "  >", leaves none
                    # open.
                    last_spaced = expand_marker_tabs(lines[j - 1]) if not is_code else None
                    last_at = len(last_spaced) - len(last_spaced.lstrip(" ")) if last_spaced is not None else -1
                    if last_spaced is not None and item_column <= last_at < item_column + 4:
                        closed = closed or quote_ends_with_no_paragraph(last_spaced[last_at:])
                    if closed:
                        quote_paragraph_column, quote_paragraph_depth, quote_paragraph_exact = sys.maxsize, 0, False
                        quote_paragraph_holder = -1
                    elif text_start >= 0 and len(quote_texts) == j - text_start:
                        new_block: list[tuple[int, int, int, bool, int]] = []
                        reflow_lines(
                            (fresh_lines if text_start == fresh_start else []) + quote_texts,
                            width,
                            table_max_width,
                            quote_depth=1,
                            open_at_end=[],
                            paragraph_block_at_end=new_block,
                        )
                        quote_paragraph_column, new_depth, _, quote_paragraph_exact, quote_paragraph_holder = new_block[
                            0
                        ]
                        quote_paragraph_depth, quote_paragraph_indent = 1 + new_depth, item_column
                        quote_paragraph_start = i if item_column == 0 and text_start == i else -1
                    elif goes_on_text:
                        quote_paragraph_column, quote_paragraph_depth = new_column, new_depth
                        quote_paragraph_exact, quote_paragraph_holder = new_exact, new_holder
                        quote_paragraph_items = new_items
                    else:
                        quote_paragraph_column, quote_paragraph_depth, quote_paragraph_indent = 0, 0, 0
                        quote_paragraph_start, quote_paragraph_exact, quote_paragraph_holder = -1, False, -1
            keep(i, j)
            i = j
            continue

        fence = fence_marker(line)
        if fence:
            j = fence_end(lines, i, fence, item_column, finder)
            keep(i, j)
            lazy = text_above = table_above = False
            raw_end = j
            closed_at_end = j == n
            i = j
            continue

        # A line such as "[a" above "b]: /u" starts a reference definition
        # with a label that crosses a line end, where line_kind() reads text.
        # The script can read the lines of the definition as more than one
        # block, as above and below a "Key: value" line in its title, and a
        # rewrite of a block below the first one can change the definition.
        # So when a parser reads a definition there, the line counts as one,
        # with the text of the label in the line where the label ends. Else
        # the lines are paragraph text, which wrap_block() keeps.
        label_line, label = i, None
        if kind == "text" and not (text_above or lazy):
            label_last = label_end_line(lines, i, width)
            if label_last > i:
                label_text = "\n".join(lines[i : label_last + 1])
                if definition_end(lines, label_last, width, item_column, label_text)[0] is not None:
                    kind, label_line, label = "ref", label_last, label_text
                else:
                    keep_definition(lines, label_last, label_last, item_column, label_text)

        if kind in ("heading", "rule", "ref", "shell", "definition", "meta", "marker"):
            # A line with only a list marker, such as "-" or "1.", is an
            # empty list item, except directly below paragraph text in the
            # same block, and in a list item whose paragraph can be open.
            # When the script knows the block of the paragraph text above,
            # only that block counts: in "-", "  - z", "  +", the "+" is left
            # of the text of "- z", so it is an empty list item. A
            # line below the empty item that is indented to its text column
            # is in the item. Below text that can be lazy text of a quote
            # (text_in is -1), the line is text too. But below lazy text, the
            # parsers read an empty list item, as "+" in "> > b", "> a",
            # "> +": the block that holds the line holds no paragraph. And
            # below a paragraph that can be open in a list item, the line can
            # be lazy text of a quote too. So the state is not known then,
            # and the lines below stay as keep_below_lazy_item() gives.
            if MARKER_RE.match(line):
                block = list_content if list_content is not None else 0
                in_paragraph = text_above and text_in <= block
                if not (text_above and text_in >= 0):
                    in_paragraph = in_paragraph or (lazy and bool(items) and margin >= items[-1])
                if in_paragraph and not (text_above and text_in >= 0):
                    known = False
                    keep_below_lazy_item(i, item_column)
                # Below paragraph text of its block, "-" is a setext
                # underline. In any other place, it is an empty list item.
                closed_at_end = (
                    known and not table_above and i + 1 == n and (not in_paragraph or line.strip(" \t") == "-")
                )
                if not in_paragraph:
                    open_items(line)
                    lazy = text_above = False
                elif line.strip(" \t") == "-":
                    # There "-" is a setext underline, or it ends the
                    # paragraph. No line can continue the paragraph below it.
                    lazy = False
            if (kind == "heading" and not is_text) or RULE_RE.match(line.strip(" \t")):
                lazy = table_above = False
            # A setext underline cannot be lazy text. So a line of "=" or
            # "--" that can continue a paragraph (see continues) is lazy text
            # of it when that paragraph is open for both parsers: directly
            # below lines at whose end both read a paragraph open, left of
            # the block of that paragraph (open_paragraph_column), or below
            # paragraph text of a block right of the line, as "--" below
            # "- a". The paragraph stays open, and the state stays known. A
            # line of "=" in that block is a setext underline, as the second
            # "=" in "- a", "=", "    =".
            below_open = i == open_paragraph_end and margin < open_paragraph_column
            is_lazy_rule = kind == "rule" and continues and (below_open or (text_above and 0 <= margin < text_in))
            # A line of "=" or "--" in the block of paragraph text directly
            # above it, as "--" below "=", is a setext underline for both
            # parsers. The paragraph is a heading, and none is open below it.
            is_setext = (
                kind == "rule"
                and not is_text
                and not RULE_RE.match(line.strip(" \t"))
                and text_above
                and i != split
                and 0 <= text_in <= margin
                and is_underline(line, text_in)
                and not has_markdown_it_table(lines, i - 1, i, item_column)
            )
            if is_setext:
                lazy = False
                closed_at_end = known and not table_above and i + 1 == n
            if is_lazy_rule:
                if not below_open:
                    open_paragraph_column = text_in
                open_paragraph_end = i + 1
            # A line of paragraph text, as ": x" or "Key: value", or a line
            # of "=" or "--", where lazy text of the paragraph of a quote can
            # start (see quote_paragraph_end) is lazy text of that paragraph,
            # also below a quote on the line of a list item.
            lazy_quote_text = is_text or (kind == "rule" and not RULE_RE.match(line.strip(" \t")))
            if lazy_quote_text and i == quote_paragraph_end and quote_paragraph_column < sys.maxsize:
                quote_paragraph_end = i + 1
            # A reference definition and an empty list item cannot start
            # below paragraph text: there they are text of that paragraph,
            # and so are the lines below them. In any other place they are
            # not text. So they leave the state as it is.
            if kind not in ("ref", "marker"):
                text_above, text_in = is_text, holder
            # A "Key: value" line is paragraph text for the parsers, and
            # is_text is True for it. So it leaves the state known. So does
            # a line of "=" or "--" for which is_text is True, as "=" on the
            # first line: no paragraph of its block is above it, so it is no
            # setext underline, and it starts a paragraph.
            if not (
                MARKER_RE.match(line)
                or (kind == "heading" and not is_text)
                or RULE_RE.match(line.strip(" \t"))
                or kind == "meta"
                or (kind == "rule" and is_text)
                or is_lazy_rule
                or is_setext
            ):
                known = False
            # A line that looks like a reference definition, but starts no
            # valid one, is paragraph text. Below a quote or a list item
            # whose paragraph can be open, the line can be paragraph text of
            # that paragraph for one parser and a definition for the other:
            # markdown-it reads a definition at the end of a quote as no
            # paragraph, and GitHub as one. So the line counts as unsure.
            starts_definition = kind == "ref" and not (text_above or continues)
            if starts_definition:
                end, unsure = definition_end(lines, label_line, width, item_column, label)
            else:
                end, unsure = i + 1, kind == "ref" and continues and not text_above
            if end is None:
                text_above, text_in = True, holder
            elif unsure:
                # markdown-it and GitHub read these lines, or the line below
                # them, in different ways (see definition_end()). Below them,
                # one parser can read paragraph text and the other a new
                # block, so the two can also read the lines below in
                # different ways: "===" is a setext underline below paragraph
                # text and text below a definition. And a line left of the
                # list item ends the item for one parser and not for the
                # other. So the lines stay as they are up to the end that
                # lazy_region_end() gives, where both readings agree again.
                # The line with the least indent gives the last end.
                text_above, text_in = True, max(holder, 0)
                split = end if ref_def_end(lines, label_line, width, item_column, label) == end else -1
                keep_lazy_region(min(range(i, end), key=lambda k: indent_columns(lines[k])), item_column)
            # As an indented paragraph below, such a line of text can be in a
            # list item.
            if text_above and lead:
                lazy = True
            j = i + 1 if end is None else end
            if starts_definition:
                note_definition(lines, label_line, label_line, item_column, label)
            # markdown-it can read a table in the lines of the definition,
            # with rows below them. A line left of the list item can be
            # outside the item, so such a table is looked for in the item
            # and outside it.
            freeze_tables(lines[i:j], i, item_column)
            if any(indent_columns(lines[k]) < item_column for k in range(i + 1, j)):
                freeze_tables(lines[i:j], i, 0)
            keep(i, j)
            i = j
            continue

        if kind == "math":
            known = False
            s = line.strip()
            open_end = 0  # see open_element_end()
            if len(s) > 2 and s.endswith("$$"):
                j = i + 1
            else:
                # A fence or a raw HTML region inside the block is kept whole.
                # A region left of the list item is outside that item. Above
                # the first list item line (see first_list_line()), a line
                # with 4 columns of indent opens no region: it is paragraph
                # text or indented code. Below a region or a blank line, no
                # paragraph is open, so a line left of the item ends the
                # item: the block has no closing line. Below paragraph text,
                # a line left of the item with less than 4 columns of indent
                # ends the item when both parsers start a block at it (see
                # starts_block_below_text()), as "# h" below "  $$" in
                # "- a". math_marks() gives the next line of each of these
                # kinds from each line, so the search reads no other line.
                j = i + 1
                in_paragraph = True
                no_end = math_no_end.setdefault(item_column, set())
                passed: list[int] = []
                while j < n:
                    mark, at, least = math_marks()[j]
                    if least < item_column or (
                        not in_paragraph and lines[j].strip(" \t") and indent_columns(lines[j]) < item_column
                    ):
                        j = n
                    elif mark == 1:
                        j = at
                        break
                    elif mark == 0 or at in no_end:
                        j = n
                    else:
                        passed.append(at)
                        # Nested list items give a search for each text column.
                        # The finder reads the lines of the region once for
                        # all the columns (see LineFinder.region_end()).
                        base = item_column if indents()[at] >= item_column else 0
                        end = raw_region_end(lines, at, base, None, finder, True)
                        open_end = max(open_end, open_element_end(lines, at, end, finder=finder))
                        j = end
                        in_paragraph = False
                if j >= n:
                    no_end.update(passed)
                j = j + 1 if j < n else 0
            if j:
                # markdown-it and GitHub read the block as paragraph text, in
                # which a table can start.
                freeze_tables(lines[i:j], i, item_column)
                frozen = max(frozen, open_end)
                keep(i, j)
                # So a "-" below the block is a setext underline, not a list
                # item, and "2)" starts no list, unless the block ends with a
                # table.
                text_above = not has_markdown_it_table(lines, i, j, item_column)
                text_in = holder
                if lead:
                    lazy = True  # an indented paragraph can be in a list item
                # The block is lazy text of the paragraph of a quote above
                # it, as for the paragraph branch below, when each line in it
                # goes on with that paragraph, as "$$", "> c", "$$" below
                # "- > - b".
                lazy_math = holder < 0 and text_above and i == quote_paragraph_end
                if (
                    lazy_math
                    and quote_paragraph_column < sys.maxsize
                    and all(goes_on_in_quote(lines[k]) for k in range(i, j))
                ):
                    quote_paragraph_end = j
                # Both parsers read the lines of the block as Markdown, and
                # the script reads no block in them. So the lines below the
                # block stay as they are when a line of the block can put
                # them in another block than the script reads:
                #
                # - A quote line, as "> q" or "- > q": the lines below the
                #   block can be lazy text of the quote, and markdown-it
                #   keeps the indent of a lazy line in a code span. A block
                #   that goes on with the paragraph of a quote above it
                #   opens no quote.
                # - A line left of the list item, in a block with a line
                #   that can end the paragraph of the item or start a list
                #   there (see math_line_ends_text()). The lines below the
                #   block are then outside the item.
                #
                # They stay up to the end that lazy_region_end() gives from
                # the last line of the block, where both readings agree
                # again. The least indent of the lines of the block gives
                # the last end. A fence at the start of the text of a quote
                # line or of a list item line, as "> ```" or "- ~~~", can
                # hold each line below it as code, so then all the lines
                # below stay.
                inner = [lines[k] for k in range(i + 1, j)]
                if any(MATH_FENCE_RE.match(text) for text in inner):
                    known = False
                    frozen = n
                elif (quote_paragraph_end != j and any(MATH_QUOTE_RE.match(text) for text in inner)) or (
                    any(text.strip(" \t") and indent_columns(text) < item_column for text in inner)
                    and any(math_line_ends_text(text, item_column, width) for text in inner)
                ):
                    known = False
                    least = min(indent_columns(text) for text in [line, *inner] if text.strip(" \t"))
                    keep_lazy_region(j - 1, item_column, least, quote=True)
                i = j
                continue
            # No closing "$$": the line is prose. It is handled below.

        if kind == "html":
            # The block of the paragraph text directly above a table that
            # ends the lines below, or -1 (see tag_setext).
            tag_table_block = -1
            if starts_raw_region(line):
                # The HTML block does not end at a blank line. When both
                # parsers read it, they end it at the same line, and no
                # paragraph is open below it. So the state below it is known
                # when it is known above it, and a table above ends at it.
                j = raw_region_end(lines, i, item_column, None, finder)
                frozen = max(frozen, open_element_end(lines, i, j, finder=finder))
                s = line.strip(" \t")
                if RAW_START_RE.match(s) or GITHUB_RAW_TAG_RE.match(s):
                    lazy = table_above = False
                    closed_at_end = j == n
                    raw_end = j
                else:
                    known = False
            else:
                known_above, known = known, False
                # text_above shows paragraph text that both parsers read in
                # the block of this line. Directly below a blank line, no
                # paragraph is open, and neither is it on the first line of
                # the text. In other places, the script can read a block where
                # the parsers read text, as for "#" and a non-breaking space.
                # The text of a quote can start below text that the parsers
                # read in the same paragraph, such as the head of an alert.
                # Directly below a definition that the parsers read in
                # different ways, only GitHub can have paragraph text above.
                open_both = text_above and text_in == item_column and i != split
                closed_both = (quote_depth == 0 and i == 0) or (i > 0 and not lines[i - 1].strip(" \t"))
                # A tag that starts no HTML block for either parser (see
                # is_tag_text()) in the lines of the last call of
                # html_block_end() for a list item at the same column ends
                # with them, and that call froze the lines below them that
                # must stay. The loop reads a line in those lines when the
                # lines of a tag end above a block (see tag_setext). A call
                # for another column, as for a tag in a list item between
                # such tags, keeps the end for this column. So the lines of
                # the calls for one column do not overlap, and the run time
                # stays linear.
                if i < html_region_ends.get(item_column, -1) and is_tag_text(line.lstrip(" \t"), width):
                    j = html_region_ends[item_column]
                else:
                    j, open_end = html_block_end(
                        lines, i, line.lstrip(" \t"), item_column, width, open_both, closed_both, first_item, finder
                    )
                    frozen = max(frozen, open_end)
                    html_region_ends[item_column] = j
                # A tag that starts no HTML block for either parser (see
                # is_tag_text()) goes on with a paragraph directly above it:
                # lazy text of the paragraph of a quote (see
                # quote_paragraph_end), as "<span>a</span>" below "- > - b",
                # or other paragraph text that both parsers read open
                # (text_above and open_paragraph_end). So does
                # each line below it that is paragraph text in any place or
                # such a tag. Below them, both parsers start a block at a line
                # with no quote marker that starts a block below paragraph
                # text in the list item that holds it (see
                # starts_block_below_text()), as "- c". A line that ends a
                # quote in both readings (see ends_lazy_text()), as "2. c",
                # ends the paragraph of the quote when that paragraph is
                # known to be open, and ends a paragraph in a list item when
                # the line is left of the text of the item, as "2. c" below
                # "- b" and "<span>a</span>". Then that line ends the lines,
                # and the loop reads it in the next step.
                tag_block = -1
                if text_above and i != split:
                    tag_block = text_in
                elif i == open_paragraph_end and i != split and open_paragraph_column < sys.maxsize:
                    tag_block = open_paragraph_column
                tag_quote = i == quote_paragraph_end and quote_paragraph_column < sys.maxsize
                # A line of "=" or "-" in the block of the paragraph below such
                # lines is a setext underline for both parsers when the
                # script knows that block: the block of the paragraph that
                # the tag goes on with, or the block of the line directly
                # below a blank line or on the first line, where a paragraph
                # starts. A quote whose first line is such a tag goes on from
                # no line above it when the quote branch uses its block (see
                # first_same there). The paragraph is a heading then, and none
                # is open below it, as below "<span>a</span>", "Key: v", "--".
                # Lazy text of a quote has no setext underline. In that block,
                # a table header that GitHub reads (see is_table_start()) ends
                # the lines, and the loop reads the table in the next step
                # below that paragraph text, as "|a|", "|-|" below
                # "<span>a</span>". A line with a "|" where neither parser
                # starts a table is paragraph text there too, as "|a|" above
                # "=".
                tag_setext = False
                if is_tag_text(line.lstrip(" \t"), width):
                    setext_block = tag_block if tag_block >= 0 else item_column if closed_both or i == 0 else -1
                    tag_in_block = not tag_quote and not table_above and setext_block >= 0
                    k = i + 1
                    while (
                        k < j
                        and not is_table_start(lines, k)
                        and not is_markdown_it_table_start(lines, k, 0)
                        and (
                            is_plain_text(lines[k], width)
                            or is_tag_text(lines[k].lstrip(" \t"), width)
                            or (line_kind([lines[k]], 0, width) == "table" and not is_delimiter_row(lines[k], 0))
                        )
                    ):
                        k += 1
                    if (
                        k < j
                        and tag_in_block
                        and setext_block <= min(indent_columns(row) for row in lines[k : k + 2])
                        and is_table_start(lines, k)
                    ):
                        j, tag_table_block = k, setext_block
                    elif (
                        k < j
                        and tag_in_block
                        and setext_block <= indent_columns(lines[k])
                        and is_underline(lines[k], setext_block)
                        and not has_markdown_it_table(lines, k - 1, k, item_column)
                    ):
                        # Both parsers read the heading, so the state below
                        # it is known when it is known above the lines.
                        j, tag_setext, known = k + 1, True, known_above
                    elif k < n and ">" not in lines[k][: line_start_end(lines[k])]:
                        held_at = held_column(indent_columns(lines[k]))
                        rest = lines[k] if lines[k][:held_at].strip(" ") else lines[k][held_at:]
                        known_open = (
                            quote_paragraph_column > 0 or quote_paragraph_exact
                            if tag_quote
                            else indent_columns(lines[k]) < tag_block
                        )
                        if indent_columns(rest) < 4 and (
                            starts_block_below_text(rest) or (known_open and ends_lazy_text(rest))
                        ):
                            j = k
                        # A line of "=" or "--", or a table header, left of the
                        # block of the paragraph that the lines go on with is
                        # lazy text of that paragraph, as "--" below "- a" and
                        # "<span>b</span>". So the lines end there, and the
                        # loop reads that line in the next step below the open
                        # paragraph (see is_lazy_rule and lazy_rows), also when
                        # it is left of the list item that holds the lines. So
                        # is a line of "=" or "--", or a table header, below
                        # lazy text of a quote, in any place: no setext
                        # underline and no table can be in lazy text (see
                        # quote_paragraph_end).
                        elif (
                            not table_above
                            and indent_columns(rest) < 4
                            and (
                                re.fullmatch("=+|--", lines[k].strip(" \t")) is not None
                                or is_table_start(lines, k)
                                or is_markdown_it_table_start(lines, k, 0)
                            )
                            and (tag_quote or indent_columns(lines[k]) < tag_block)
                        ):
                            j = k
                            if not tag_quote:
                                open_paragraph_end, open_paragraph_column = k, tag_block
                    if tag_quote:
                        quote_paragraph_end = k
                # When a parser reads a paragraph that starts with a tag, a
                # line left of the list item below the lines can be a lazy
                # continuation line of that paragraph, as "|a|" and "|-|" in
                # "- a", "", "  <x> text", "|a|", "|-|": they are no table.
                # A heading, a thematic break, or a closing fence on the last
                # line ends the paragraph, and none is open below it then.
                last = lines[j - 1].strip(" \t")
                ended = indent_columns(lines[j - 1]) < item_column + 4 and bool(
                    is_heading_line(last, True) or RULE_RE.match(last) or fence_marker(last)
                )
                both, one = html_block_starts(line.lstrip(" \t"), open_both, closed_both)
                lazy = not tag_setext and (lazy or not (ended or both))
                closed_at_end = (both or tag_setext) and j == n
                # When neither parser reads an HTML block, the line is
                # paragraph text, as "<span>a</span>". The lines stay as they
                # are, so the loop reads no block in them. For the block at
                # the end of the lines (see paragraph_block_at_end), a second
                # reflow reads them with an "x" in place of the "<" of the
                # line and of each line below it that is such a tag in any
                # place (see is_tag_text()). It reads one level of quotes in
                # them and makes no such second reflow, so the run time
                # stays linear. A paragraph at its end that starts at the
                # first line can go on from a paragraph above that line, so
                # its block is known only directly below a blank line, or
                # when a quote below the first line that goes on from no
                # line above it holds the last line, as "> - b" below
                # "<span>a</span>". Below paragraph text that both parsers
                # read open (text_above and open_paragraph_end), the lines go
                # on with that paragraph, in its
                # block, when each one is paragraph text in any place or such
                # a tag, as "<span>a</span>" below "- b". A second reflow can
                # read another line in another way with no text above it:
                # "2. c" below "10. b" and "<span>a</span>" starts an item.
                if (
                    j == n
                    and not one
                    and tag_block >= 0
                    and all(
                        is_plain_text(lines[k], width)
                        or is_tag_text(lines[k].lstrip(" \t"), width)
                        or (
                            line_kind([lines[k]], 0, width) == "table"
                            and not is_delimiter_row(lines[k], 0)
                            and not is_table_start(lines, k)
                            and not is_markdown_it_table_start(lines, k, 0)
                        )
                        or (is_lazy_row(lines[k]) and indent_columns(lines[k]) < tag_block)
                        for k in range(i + 1, j)
                    )
                ):
                    html_at_end = tag_block, 0, True, tag_block
                elif j == n and not one and paragraph_block_at_end is not None and quote_depth < MAX_QUOTE_DEPTH - 1:
                    html_lines: list[str] = []
                    for row in lines[i:j]:
                        tag_at = len(row) - len(row.lstrip(" \t"))
                        if not html_lines or is_tag_text(row[tag_at:], width):
                            row = row[:tag_at] + "x" + row[tag_at + 1 :]
                        html_lines.append(row)
                    html_first: list[int] = []
                    html_block: list[tuple[int, int, int, bool, int]] = []
                    reflow_lines(
                        html_lines,
                        width,
                        table_max_width,
                        quote_depth=MAX_QUOTE_DEPTH - 1,
                        open_at_end=[],
                        paragraph_at_end=html_first,
                        paragraph_block_at_end=html_block,
                    )
                    # The first of the lines starts a paragraph in a quote
                    # too: the quote branch uses the block at the end of a
                    # quote whose first line is such a tag only when the quote
                    # goes on from no line above it (see first_same there).
                    if closed_both or i == 0 or (html_first and html_first[0] > 0) or html_block[0][2] > 0:
                        html_at_end = html_block[0][0], html_block[0][1], html_block[0][3], html_block[0][4]
            keep(i, j)
            text_above = tag_table_block >= 0
            if text_above:
                text_in = tag_table_block
            i = j
            continue

        if kind == "quote":
            # Both parsers end a table at a quote line that starts a block
            # below paragraph text.
            if starts_block_below_text(line):
                table_above = False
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
            # The reflow below reads the text of the quote from column 0,
            # where a tab can stand for another number of columns than for
            # the parsers. So when a tab is in the markers of a line, the
            # reflow reads the lines with the tabs in their markers expanded
            # to spaces (see expand_marker_tabs()). The lines of the
            # outermost call start at column 0, so only there the columns of
            # the tabs are known. Below it, the call above has expanded the
            # tabs of each line of a quote and of the line of the list item
            # that the quote starts on (see below). When the parsers put a
            # tab at different columns, the lines stay as they are read.
            quoted_lines = lines[i:j]
            tabs = any("\t" in text[: line_start_end(text)] for text in quoted_lines)
            expanded = tabs and quote_depth == 0
            if expanded:
                marker_lines = [expand_marker_tabs(text) for text in quoted_lines]
                spaced_lines = [text for text in marker_lines if text is not None]
                expanded = len(spaced_lines) == len(marker_lines)
                if expanded:
                    quoted_lines = spaced_lines
            inner = []
            for quoted in quoted_lines:
                text = quoted.lstrip(" ")[1:]
                inner.append(text[1:] if text.startswith(" ") else text)
            # The quote can start on the line of the list item above, as
            # "> ~~~" in "- > ~~~". When it opens a fence or a raw HTML region
            # there, or another HTML block of both parsers with no marker in
            # front of it, the lines below are in that block. So the reflow
            # reads the text of the quote on that line first. That line is
            # not output here, so the quote stays as it is if the reflow
            # changes more of it than the spaces of its quote markers, as in
            # "><!-- -->" to "> <!-- -->".
            opener: list[str] = []
            columns, quote_above = item_columns(lines[i - 1]) if i > 0 else ([], "")
            item_quote = bool(columns) and columns[-1] == list_content and quote_above[:1] == ">" and inside
            if item_quote and quote_depth == 0 and "\t" in quote_above[: line_start_end(quote_above)]:
                spaced_above = expand_marker_tabs(lines[i - 1], True)
                if spaced_above is None:
                    tabs, expanded = True, False
                else:
                    quote_above = spaced_above[columns[-1] :]
            item_text = quote_above[2:] if quote_above[1:2] == " " else quote_above[1:]
            item_start = line_start_end(item_text)
            item_rest = item_text[item_start:].strip(" \t")
            if item_quote and (
                starts_raw_region(item_rest)
                or (html_block_starts(item_rest, False, True)[0] and not item_text[:item_start].strip(" "))
            ):
                opener = [item_text]
            # The marker line of an alert or callout must stay alone. It is
            # the first line of the quote, so with an opener, no line here is
            # one. The parsers read the lines below it as text of its
            # paragraph: "-" there is a setext underline, and "2. x" and
            # "    x" are text. So the reflow reads "x\" in place of the
            # marker line. It is one word with a hard break at its end, so
            # the reflow keeps it alone on its line, as the first line of a
            # paragraph.
            alert = None if opener else ALERT_RE.match(inner[0].rstrip())
            head = inner[:1] if alert else []
            alert_title = (alert.group(1) or "") if alert else ""
            source = ["x\\"] + inner[1:] if head else opener + inner
            inner_width = max(width - len(lead) - 2, 1)
            # The text of a quote is reflowed as a document of its own, one
            # call for each level of quotes. Below MAX_QUOTE_DEPTH levels the
            # text stays as it is, so the run time stays linear and the calls
            # stay within the recursion limit of Python.
            inner_end: list[bool | None] = []
            inner_start: list[int] = []
            inner_block: list[tuple[int, int, int, bool, int]] = []
            if quote_depth < MAX_QUOTE_DEPTH:
                body = reflow_lines(
                    source,
                    inner_width,
                    table_max_width,
                    quote_depth=quote_depth + 1,
                    open_at_end=inner_end,
                    paragraph_at_end=inner_start,
                    paragraph_block_at_end=inner_block,
                    above_first=lines[i - 1] if i > 0 else above_first,
                    state_first=state_above(i),
                    lines_below=bool(lines[j].strip(" \t")) if j < n else lines_below,
                )
            else:
                body = [(text, k) for k, text in enumerate(source)]
            texts = [text for text, _ in body[len(opener) :]]
            if head and texts[:1] == source[:1]:
                texts[0] = head[0]
            new = [lead + ">" if text == "" else lead + "> " + text for text in texts]
            if head and texts[:1] != head:
                new = lines[i:j]
            # The reflow reads "x\" in place of the marker line, so it does
            # not see a link that starts in the title of the alert and goes
            # on below it, as "[x](" above "<1", "2>)", or a link title that
            # goes on below it. So the quote stays as it is when the link
            # destinations in angle brackets or the link titles of the
            # paragraph that starts with the title change, also those not
            # in angle brackets (see plain_destinations()). The paragraph
            # ends at a blank line or at a line where both parsers start a
            # block (see starts_block_below_text()).
            elif head:

                def paragraph_ends(line: str) -> bool:
                    return not line.strip(" \t") or (indent_columns(line) < 4 and starts_block_below_text(line))

                old_end = next((k for k in range(1, len(inner)) if paragraph_ends(inner[k])), len(inner))
                new_end = next((k for k in range(1, len(texts)) if paragraph_ends(texts[k])), len(texts))
                old_paragraph = [alert_title] + inner[1:old_end]
                new_paragraph = [alert_title] + texts[1:new_end]
                paragraph_open = old_end == len(inner) and (bool(lines[j].strip(" \t")) if j < n else lines_below)
                if (
                    angle_destinations(old_paragraph, open_end=paragraph_open)
                    != angle_destinations(new_paragraph, open_end=paragraph_open)
                    or link_titles(old_paragraph) != link_titles(new_paragraph)
                    or plain_destinations(old_paragraph, open_end=paragraph_open)
                    != plain_destinations(new_paragraph, open_end=paragraph_open)
                ):
                    new = lines[i:j]
            if opener and split_quote_markers(body[0][0]) != split_quote_markers(opener[0]):
                new = lines[i:j]
            # When the text of the quote on the line of the list item starts
            # a paragraph, the parsers read the lines below as text of it,
            # and the reflow above reads them as a document of their own. A
            # line indented 4 columns is text then, and indented code for
            # the reflow, which keeps it. The first other line below can be
            # read in another way, as "-" and "2. x", which are a setext
            # underline and text below paragraph text. Then the quote stays
            # as it is. When the text on the line of the list item is no
            # paragraph, as a heading, a thematic break, an empty list item,
            # or indented code, the reflow reads the lines below as the
            # parsers do. The quote stays as it is when a list marker or
            # another quote marker is in front of that text, as in "- > - foo"
            # and "- > > foo": the reflow reads the lines below outside that
            # block, where the parsers can read a lazy line of it or a block
            # in it. It stays too when only one parser reads an HTML block
            # there, and when a tab is in front of the text, which can stand
            # for another number of columns there (see below).
            elif item_quote and not opener and not RULE_RE.match(item_text.strip(" \t")):
                if item_text[:item_start].strip(" ") or html_block_starts(item_rest, False, True)[1]:
                    new = lines[i:j]
                elif (
                    item_rest
                    and not MARKER_RE.match(item_rest)
                    and not RULE_RE.match(item_rest)
                    and not is_heading_line(item_rest, True)
                    and indent_columns(item_text) < 4
                ):
                    k = 0
                    while k < len(inner) and inner[k].strip(" \t") and indent_columns(inner[k]) >= 4:
                        k += 1
                    if k < len(inner) and reads_otherwise_below_text(inner, k, width, k == 0 and "|" in item_rest):
                        new = lines[i:j]
            # Joined, the quote would be one line above a delimiter row, and
            # markdown-it reads such a line as a table header. The lines below
            # stay as they are too: a rewrite can remove the delimiter row,
            # and then a second run would join the quote.
            if is_markdown_it_table_start(new + lines[j : j + 1], 0, item_column):
                frozen = max(frozen, header_region_end(lines, j - 1, item_column, width, False, finder))
            # The reflow above does not see the marker line of an alert. In
            # the quote, markdown-it reads a marker line such as
            # "[!NOTE] a |" above "---" as a table header, and the lines
            # below it as rows, and GitHub reads "[!NOTE]" above ":-" so.
            # The table ends with the quote.
            if head and (is_markdown_it_table_start(inner, 0, 0) or is_github_table_start(inner, 0, 0)):
                new = lines[i:j]
            # The header row of a table of GitHub can be above the first
            # line of the quote, which is then its delimiter row: on the line
            # of a list marker, as in "- > foo" above "  > :-", or on a lazy
            # line of the quote, as "a|b" above "> |-|-|". The reflow above
            # does not see it, and it can read another table in the quote,
            # as "|-|-|" above ":-|-", whose rows are rows of the table of
            # GitHub. It does not see the marker line of an alert either,
            # and GitHub reads the line below such a marker line as text of
            # its paragraph, as in "[!NOTE]" above "|-|-|" and ":-|-".
            if any(is_delimiter_row(text, 0) for text in inner[: len(head) + 1]):
                new = lines[i:j]
            # A quote with a tab in the start of a line stays as it is, so
            # that its tabs stay: the reflow above writes spaces for them.
            if tabs:
                new = lines[i:j]
            # Directly below lazy text of a quote, as "b" in "> a", "b",
            # "> = x", the quote goes on, and its first line is read below
            # the text of that paragraph. The reflow above reads that line as
            # the first line of a document. Lines indented 4 columns continue
            # the paragraph, and the reflow keeps them as indented code. So
            # the quote stays as it is when the first line past them can be
            # read in another way below paragraph text, as "-" in "> -",
            # which is a setext underline there, or "*" in "> *", which is
            # text of the paragraph there (see reads_otherwise_below_text()).
            # It also stays when the reflow wraps that line to a line of "="
            # or "-", as "= x" to "=" and "x". For a quote on the line of a
            # list item, the check of item_quote above reads the first line,
            # and only the wrap is checked here.
            if lazy and i > 0 and lines[i - 1].strip(" \t"):
                k = 0
                while k < len(inner) and inner[k].strip(" \t") and indent_columns(inner[k]) >= 4:
                    k += 1
                if (
                    k < len(inner)
                    and not item_quote
                    and reads_otherwise_below_text(inner, k, width, k == 0 and "|" in lines[i - 1])
                ) or (
                    k < min(len(inner), len(texts))
                    and texts[:k] == inner[:k]
                    and texts[k] != inner[k]
                    and UNDERLINE_RE.match(texts[k].strip(" \t"))
                ):
                    new = lines[i:j]
            # A ">" with 4 or more columns of indent past the block of the
            # quote starts no quote line for GitHub: it is indented code
            # below an empty quote, as in " >" above "    > b", or text of
            # the paragraph of the quote. markdown-it reads a quote line. The
            # reflow puts the marker at the indent of the first line, where
            # GitHub reads a quote line too. So the quote stays as it is.
            base = list_content if inside and list_content is not None else 0
            indented = any(indent_columns(quoted) >= base + 4 for quoted in lines[i + 1 : j])
            if indented:
                new = lines[i:j]
            # A reference definition in the last paragraph of the quote can
            # go on below it. Then the quote stays as it is too, where the
            # title can start. The reflow of the text gives the line where
            # that paragraph starts, when one can be open there.
            quoted_above, bracket_above, holds_above, nests_above, _, items_above = quote_runs()
            line_above = lines[i - 1] if i > 0 else ""
            # A quote line left of the text of the list item that holds the
            # line above ends that item, so in both readings it starts a new
            # quote, also below a quote in the item or lazy text of it, as
            # "> [a" below "-" and "  > x".
            goes_on = (
                i > 0
                and not leaves_item
                and quoted_above[i - 1]
                and (lazy or (text_above and text_in < 0) or ">" in line_above[: line_start_end(line_above)])
            )
            blank = max((k for k, text in enumerate(inner) if not text.strip(" \t")), default=-1)
            inner_first = inner_start[0] - len(opener) if inner_start else -1
            # The first line of the quote can go on with a paragraph that
            # starts above the quote: it can be a line of a definition (see
            # continues_definition()), and it has no more ">" markers than
            # the line above. That paragraph is the paragraph text of a quote
            # on the line of a list item, as "- [r" in "- > - [r" above
            # "  > s]: /u", also with lazy text of that quote between them, as
            # "  b" in "- > a", "  b", "  > [r". Or it is the paragraph of a
            # quote above that lazy text directly above goes on with, as "a"
            # in "> a", "b", "> [r" and in "> a", "    b", "> [r". A list item
            # there, as "2. b", is no such text: markdown-it ends the quote
            # above at it, and "> [r" starts a new quote. The paragraph then
            # starts above the quote, and a definition that starts there is
            # read with the quote that holds its first line.
            first_rest = without_quote_markers(inner[0])
            first_depth = inner[0][: len(inner[0]) - len(first_rest)].count(">")
            item_line = quote_item_line if i == quote_item_end and not opener else -1
            head_columns, head_quote = item_columns(lines[item_line]) if item_line >= 0 else ([], "")
            head_text = head_quote[2:] if head_quote[1:2] == " " else head_quote[1:]
            head_end = line_start_end(head_text)
            # The text of the quote past its markers must be paragraph text,
            # and not indented code: less than 4 columns of indent, and less
            # than 5 columns of spaces after each marker, as in "-     x".
            # The ">" markers of the first line must be the first markers of
            # that text: a quote line ends a list item that it is left of, so
            # "> > [r" below "- > - > a" starts a new quote.
            from_item = (
                bool(head_columns)
                and head_columns[-1] == list_content
                and head_quote[:1] == ">"
                and inside
                and line_kind([head_text[head_end:].strip(" \t")], 0, width) in (*TITLE_KINDS, "table")
                and indent_columns(head_text) < 4
                and "\t" not in head_text[:head_end]
                and all(len(run) < 5 for run in re.findall(" +", head_text[:head_end].lstrip(" ")))
                and head_text[:head_end].replace(" ", "").startswith(">" * first_depth)
            )
            from_above = (
                inner_first == 0
                and continues_definition([first_rest], 0, width)
                and (
                    from_item
                    or (goes_on and (text_in < 0 if text_above else i == open_paragraph_end) and not first_depth)
                )
            )
            texts_first = inner_first - blank - 1 if inner_first > blank and not from_above else None
            # The lines of the quote below its last blank line.
            tail_texts = inner[blank + 1 :]
            # A line can continue the last paragraph of the quote. But a list
            # item below the quote starts a list, also with a number other
            # than 1 or with no text: that paragraph is not in the same block.
            # A quote of one line, as "> ***", can have no paragraph (see
            # quote_line_has_no_paragraph()). Then no line continues it. The
            # quote must start at the first line or below a blank line:
            # below lazy text of a quote above, as "bar" in "> foo", "bar",
            # "> 2.", the line goes on in that quote, where it can continue
            # a paragraph. A quote of any number of lines has no paragraph at
            # its end when its last line ends any paragraph, as "> ***" or
            # ">" below "> a" (see quote_ends_with_no_paragraph()). When the
            # line above the last line does so, the last line starts a block
            # or is in a fence or an HTML block, as for a quote of one line.
            # The line above the last line must be no list item: the last
            # line can be text of the item, as ">     code" below "> - ***".
            # A blank line does not end a list item either, so indented code
            # below a blank quote line can be paragraph text of a list item
            # in the quote, as ">     y" below ">" in "> - > a", ">",
            # ">     y". Then the rule does not hold. The reflow above reads
            # the list items of the quote, and it reads a paragraph at the
            # end then, or it cannot tell the end, as below "> 100. a" and
            # ">     > b", where GitHub reads ">      d" below ">" as text of
            # the list item and markdown-it as indented code (see
            # ends_in_item_text()). When the quote goes on in a quote above, a
            # list item of that quote can hold the line too (see quote_runs()).
            # An empty list item as the last line has no paragraph also when
            # it is in another block than the text above it, as "> +" below
            # "> > a" (see empty_item_below()).
            # A ">" indented 4 columns, as above, starts no quote line for
            # GitHub, so then the quote can end in a paragraph.
            #
            # The quote goes on in a quote above it only through lazy text of
            # that quote, as "bar" in "> foo", "bar", "> 2.". So when no quote
            # above can be open (see quote_runs()), or when the line above
            # can be no lazy text of a quote, as the main loop reads it, and
            # has no quote marker, as a ">" indented 4 columns that
            # markdown-it reads as a quote line, the first line starts a new
            # quote, below a heading, a list item, or a paragraph too, and
            # the reflow above reads its text as the parsers do. Then the
            # quote has a paragraph at its end only when the reflow above can
            # read one there. For example, "<div>" starts an HTML block, "-"
            # and "--" below a paragraph of their block make it a heading,
            # "--" below a paragraph in a quote or a list item in the quote is
            # lazy text of it, and "+" is an empty list item below a paragraph
            # in a quote in the quote. When the reflow above reads a tab in
            # the start of a line from column 0, where it can stand for
            # another number of columns, the quote does not count.
            #
            # But GitHub makes no heading of a paragraph that holds only
            # reference definitions, and reads the underline below it as text
            # of that paragraph, and then an empty list item below it as text
            # too. Such a paragraph starts with a "[". So the reading of the
            # reflow above and a last "-" count only when no line of the
            # quote has a "[", and when the quote goes on in a quote above
            # it, no line from the blank line above. A "[" anywhere in a line
            # counts, so that a new wrap,
            # which can move a "[" to the start of a line or away from it,
            # gives the same result. A "-" with no "[" there counts also when
            # the quote goes on in a quote above it: below a paragraph of its
            # block, it is a setext underline, and below any other line, an
            # empty list item.
            last = quoted_lines[-1].lstrip(" ")
            rest = without_quote_markers(last).strip(" \t")
            brackets = bracket_above[j - 1] if goes_on else any("[" in text for text in lines[i:j])

            # When the quote goes on in a quote above it through lazy text, as
            # "> c" in "> a", "b", "> c", the reflow above reads its text
            # without the paragraph above it. When that paragraph is in no
            # list item and no quote of the quote above, it changes only how
            # the first line is read. Both readings go on in the same way from
            # a first line that is blank, that starts a block below paragraph
            # text (see starts_block_below_text()), or that is paragraph text
            # (see is_plain_text()), which goes on with the paragraph above or
            # starts a new one. Then the reflow above reads the end of the
            # quote as the parsers do.
            #
            # In a list item or a quote of the quote above, a line with no
            # marker of that block is lazy text, and it can start a block that
            # paragraph text cannot interrupt: in "> - a", "b", "> c", "> 2.",
            # "2." starts a list left of the list item, and below "c" alone,
            # it is paragraph text. So there each line up to the first line
            # with no indent that starts a block below paragraph text must be
            # paragraph text. From that line on, both readings hold the same
            # open blocks in the quote. A quote line is no such line: it can go
            # on in a quote of the quote above, where the next line can be
            # lazy text again, and the text after its marker can be read in
            # another way there, as "=" below a paragraph of that quote. But a
            # quote line can be above such a line, as "> > a" above "> # h" in
            # "> > a", "b", "> > a", "> # h". The line ends the quote in
            # both readings, and with it the blocks that the quote line opens.
            # When no quote in the quote above can be open (see
            # quote_runs()), the block there is a list item, and a quote line
            # with no indent ends it: both readings start a quote there. A
            # quote line with indent can start a quote in that list item, as
            # ">   > b" in "> - a", "    > a", ">   > b".
            # A blank line can be in these lines too: it is no lazy text, it
            # ends each quote in the quote above, also a quote that a quote
            # line above it opens, and below it, paragraph text is paragraph
            # text in a list item there too. So can a line
            # with a "|" that is no delimiter row, as "|a|": it starts no
            # block, so it is lazy text, and the reflow above reads it as
            # paragraph text or as a row of a table, after which it reports
            # that it cannot tell the end (see open_at_end). But below a
            # blank line, a line indented 4 columns is indented code for the
            # reflow above, and paragraph text of a list item of the quote
            # above that holds it, as ">     y" below ">" in "> - a", "b",
            # ">", ">     y". So when the quote above can hold an open list
            # item (see quote_runs()), the lines must not end in such code.
            # A blank line ends each quote in the quote above, so no quote
            # there holds the line, as in "> > a", "b", ">", ">     y".
            def lazy_text(text: str) -> bool:
                return is_plain_text(text, width) or (
                    line_kind([text], 0, width) == "table" and not is_delimiter_row(text, 0)
                )

            first = inner[0]
            first_same = (
                goes_on
                and indent_columns(first) < 4
                and (not first.strip(" \t") or starts_block_below_text(first) or lazy_text(first))
            )
            lazy_rows_end = lines_end_at = 0
            # When the paragraph above is known to be directly in the quote
            # above (see quote_paragraph_exact), no list item or quote of that
            # quote holds it, as "b" in "- > a", "  b", "  > |a|".
            in_quote_above = (
                i == quote_paragraph_end
                and quote_paragraph_exact
                and quote_paragraph_depth == 1
                and quote_paragraph_column == 0
            )
            # A line with no indent directly below a blank line is in no list
            # item of the quote above: the blank line ended each quote there,
            # and the line ends each list item. So it ends the lines too, as
            # "|a|" in "- > - a", "  b", "  >", "  > |a|", "  > |-|". A first
            # line that is a delimiter row is lazy text only when the script
            # knows that the paragraph above is in a block of the quote above
            # right of it, as "|-|" below "- > - a" and "b": directly in that
            # quote, it can make a table with the line above.
            first_row = (
                goes_on
                and indent_columns(first) < 4
                and is_delimiter_row(first, 0)
                and i == quote_paragraph_end
                and quote_paragraph_exact
                and (quote_paragraph_depth > 1 or quote_paragraph_column > indent_columns(first))
            )
            if (first_same or first_row) and holds_above[i - 1] and not in_quote_above:
                first_same = True
                below_quote_line = in_code = blank = blank_above = lines_end = False
                for row_end, inner_line in enumerate(inner, 1):
                    if not inner_line.strip(" \t"):
                        below_quote_line = False
                        blank = blank_above = True
                        continue
                    if inner_line[:1] not in ("", " ", "\t", ">") and (blank or starts_block_below_text(inner_line)):
                        below_quote_line = in_code = False
                        lines_end, lines_end_at = True, row_end - 1
                        break
                    if indent_columns(inner_line) < 4 and inner_line.lstrip(" \t")[:1] == ">":
                        if not nests_above[i - 1] and inner_line[:1] == ">":
                            below_quote_line = in_code = False
                            lines_end, lines_end_at = True, row_end - 1
                            break
                        below_quote_line = True
                        in_code = False
                    elif is_delimiter_row(inner_line, 0) and not blank_above:
                        lazy_rows_end = lazy_rows_end or row_end
                        in_code = False
                    elif not lazy_text(inner_line):
                        first_same = False
                        break
                    else:
                        in_code = indent_columns(inner_line) >= 4 and (in_code or blank)
                    blank = False
                first_same = (
                    first_same
                    and (lines_end or not lazy_rows_end)
                    and not below_quote_line
                    and not (in_code and items_above[i - 1])
                )
            # A delimiter row in these lines, with no blank line above it, is
            # lazy text of the paragraph in the list item or the quote of the
            # quote above, and neither
            # parser reads a table at it, as "--|--" in "> - x", "a",
            # "> a|b", "> --|--". The reflow above reads a table there, so the
            # quote stays as it is. Below such rows, a line that ends the
            # lines above, as "- c", ends them in both readings, and the
            # reflow above reads the end of the quote as the parsers do. The rows are in the block of that
            # paragraph only when it is known (see quote_paragraph_exact),
            # and each line from the first line of the quote is at or right
            # of its column, as in "> - x", "a", ">   a|b", ">   --|--".
            # There, when the delimiter row is the last line of the quote,
            # the rows are a table that ends the paragraph in both readings,
            # and the reflow above reads the end of the quote as the parsers
            # do.
            rows_in_block = (
                lazy_rows_end > 0
                and i == quote_paragraph_end
                and quote_paragraph_exact
                and quote_paragraph_depth == 1
                and quote_paragraph_column <= min(indent_columns(text) for text in inner[:lazy_rows_end])
            )
            lazy_rows = lazy_rows_end > 0 and not rows_in_block
            if lazy_rows and first_same and new != lines[i:j]:
                # The lines from the line that ends the lazy rows read the
                # same in both readings (see lines_end), so the reflow of
                # their text stays.
                new = lines[i : i + lines_end_at] + [
                    lead + ">" if text == "" else lead + "> " + text
                    for text, k in body[len(opener) :]
                    if k - len(opener) >= lines_end_at
                ]
            elif lazy_rows:
                new = lines[i:j]
            elif rows_in_block and lazy_rows_end == len(inner):
                first_same = True
            # When the quote goes on in the quote of a paragraph whose block
            # the script knows (see quote_paragraph_exact), its lines read
            # the same as the lines of a tab quote there, and
            # quote_lines_block() reads the block at the end line by line.
            # The reflow above reads the text alone, which can put a
            # paragraph in another block, as "    b" below "- > - a", "  b",
            # and "  >", where it reads indented code, and the parsers text
            # of the list item "- a". When the lines from a line on read the
            # same with no line above them, a reflow of their text gives the
            # block at the end. The outermost call does that reflow, so each
            # line is reflowed at most twice and the run time stays linear.
            # In other places the block stays as the code below reads it.
            line_closed = line_open = line_fresh = False
            read_block = (0, 0, False, -1)
            if (
                goes_on
                and i == quote_paragraph_end
                and quote_paragraph_column < sys.maxsize
                and (quote_paragraph_exact or quote_paragraph_items is not None)
                and quote_paragraph_depth > 0
                and not opener
                and not head
                and not brackets
                and (expanded or not tabs)
                and quote_depth < MAX_QUOTE_DEPTH
            ):
                above_state = (
                    quote_paragraph_column,
                    quote_paragraph_depth,
                    quote_paragraph_indent,
                    quote_paragraph_exact,
                    quote_paragraph_holder,
                    quote_paragraph_items,
                )
                (
                    line_closed,
                    line_open,
                    line_column,
                    line_depth,
                    line_exact,
                    line_holder,
                    line_start,
                    line_items,
                    line_containers,
                ) = quote_lines_block(i, j, above_state)
                read_block = (line_column, line_depth, line_exact, line_holder)
                fresh_end: list[bool | None] = []
                fresh_block: list[tuple[int, int, int, bool, int]] = []
                if line_start == i:
                    fresh_end, fresh_block = inner_end, inner_block
                elif line_start > i and quote_depth == 0:
                    reflow_lines(
                        line_containers + inner[line_start - i :],
                        inner_width,
                        table_max_width,
                        quote_depth=1,
                        open_at_end=fresh_end,
                        paragraph_block_at_end=fresh_block,
                    )
                if fresh_block:
                    line_fresh = True
                    fresh_column, fresh_depth, _, fresh_exact, fresh_holder = fresh_block[0]
                    line_closed = fresh_end == [False]
                    line_open = fresh_end == [True] and fresh_exact
                    read_block = (fresh_column, 1 + fresh_depth, fresh_exact, fresh_holder)
            closed = (not goes_on or first_same) and (expanded or not tabs) and not brackets and inner_end == [False]
            closed = (closed and not line_open) or line_closed
            lazy = indented or not (
                quote_ends_with_no_paragraph(last, dash=rest == "-" and not brackets)
                or closed
                or (
                    quote_line_has_no_paragraph(last)
                    and (
                        (
                            quote_ends_with_no_paragraph(quoted_lines[-2].lstrip(" "), False)
                            and not (
                                "     " in last[: line_start_end(last)]
                                and (
                                    inner_end == [True]
                                    or (goes_on and items_above[j - 1])
                                    or (inner_end == [None] and ends_in_item_text(inner))
                                )
                            )
                        )
                        or empty_item_below(quoted_lines[-2].lstrip(" "), last)
                        if j > i + 1
                        else not goes_on
                    )
                )
            )
            # A definition can go on below the quote only in a paragraph that
            # is open at its end, so the lines below need no check when no
            # line there can be lazy text. A check would read them for this
            # quote, and keep_quoted_definition() reads a line for one quote
            # only. Then a quote below them with a definition of its own, as
            # "> [c" in ">     [a", "b]: /u", "> [c", "d]: /v", would not be
            # read.
            if lazy and keep_quoted_definition(j, tail_texts, item_column, first=texts_first):
                new = lines[i:j]
            put(i, j, new)
            closed_at_end = known and not table_above and not lazy and j == n
            # When a paragraph can be open at the end of the quote, and the
            # reflow above does not read one there as the parsers do, a line
            # below the quote can be lazy text of that paragraph or start a
            # block. The two readings put the lines below in other blocks:
            # below "> a" and "> <div>", "=" is a paragraph, "-" makes it a
            # heading, and "    b" is indented code, and below a paragraph,
            # "=" and "    b" are lazy text. So the lines below stay as they
            # are, up to where both readings read the same blocks again (see
            # lazy_region_end()). A blank line ends the paragraph and the
            # quote in both readings, so a line directly below a blank line
            # is such an end at any indent. The reflow above reads the text of
            # the quote as the parsers do only when it reads each tab in the
            # start of a line at its column, and when the quote starts a new
            # quote or goes on from a first line that reads the same in both
            # readings. It reports that it cannot tell for a paragraph that
            # starts with a reference definition: cmark-gfm keeps such a
            # paragraph open below a definition whose label crosses a line
            # end, as "[a" above "b]: /u", and markdown-it reads the
            # definition as a block of its own.
            sure = (not goes_on or first_same) and (expanded or not tabs) and inner_end == [True]
            open_paragraph_end = j if lazy and sure else -1
            if sure and from_above and from_item:
                paragraph_first = item_line
            elif sure and inner_first >= 0 and not from_above:
                paragraph_first = i + inner_first
            if line_open:
                sure = True
                open_paragraph_end = j if lazy else -1
            open_paragraph_column = sys.maxsize
            # When the quote goes on from a quote above and its first line is
            # lazy text, a paragraph at its end that starts at that line goes
            # on with the paragraph of the quote above, in the block that
            # holds that paragraph, as "c" in "- > - b", "  > c". The reflow
            # above reads it at column 0.
            above_end = quote_paragraph_end
            paragraph_above = (
                quote_paragraph_column,
                quote_paragraph_depth,
                quote_paragraph_indent,
                quote_paragraph_start,
                quote_paragraph_exact,
                quote_paragraph_holder,
                quote_paragraph_items,
            )
            quote_paragraph_items = None
            quote_paragraph_end = j
            quote_paragraph_indent = item_column
            quote_paragraph_start = i if item_column == 0 and not goes_on else -1
            if (not goes_on or first_same) and (expanded or not tabs) and quote_depth < MAX_QUOTE_DEPTH:
                quote_paragraph_column, inner_depth, _, quote_paragraph_exact, quote_paragraph_holder = inner_block[0]
                quote_paragraph_depth = 1 + inner_depth
                if goes_on and inner_first == 0 and first.strip(" \t") and not starts_block_below_text(first):
                    quote_paragraph_column, quote_paragraph_depth, quote_paragraph_exact = 0, 0, False
                    quote_paragraph_holder = -1
                    if above_end == i and paragraph_above[0] < sys.maxsize:
                        (
                            quote_paragraph_column,
                            quote_paragraph_depth,
                            quote_paragraph_indent,
                            quote_paragraph_start,
                            quote_paragraph_exact,
                            quote_paragraph_holder,
                            quote_paragraph_items,
                        ) = paragraph_above
            elif item_quote and not opener and not tabs and quote_depth < MAX_QUOTE_DEPTH:
                # The quote goes on from the quote on the line of the list
                # item above, and its first line can be read in another way
                # below the text there, as "-" below "[b]", which makes a
                # setext heading, or "|-|" below "|a|". So a second reflow
                # reads the text of the quote with that text, only for the
                # block at the end. It reads no quote in the text, so the run
                # time stays linear. A quote that it does not read gives
                # column 0, except a quote that starts at a line of the text
                # of the quote and goes on from no line above it (see
                # paragraph_block_at_end): the lines from there on read the
                # same with no text above them, as in the reflow above.
                joined_block: list[tuple[int, int, int, bool, int]] = []
                reflow_lines(
                    [item_text, *inner],
                    inner_width,
                    table_max_width,
                    quote_depth=MAX_QUOTE_DEPTH,
                    open_at_end=[],
                    paragraph_block_at_end=joined_block,
                )
                joined_column, joined_depth, joined_start, joined_exact, joined_holder = joined_block[0]
                if joined_start > 0 and inner_block[0][2] == joined_start - 1:
                    joined_column, joined_depth, _, joined_exact, joined_holder = inner_block[0]
                quote_paragraph_column, quote_paragraph_depth = joined_column, 1 + joined_depth
                quote_paragraph_exact, quote_paragraph_holder = joined_exact, joined_holder
            else:
                # At the maximum depth the script reads no text of a quote.
                # A quote of one line that goes on from no line above it
                # holds the paragraph that starts on the line, as "> a" in
                # the second reflow above (see quote_line_block()).
                line_block = (
                    quote_line_block(line.lstrip(" "), width) if not goes_on and j == i + 1 and not tabs else None
                )
                (
                    quote_paragraph_column,
                    quote_paragraph_depth,
                    quote_paragraph_exact,
                    quote_paragraph_holder,
                    quote_paragraph_items,
                ) = line_block or (0, 0, False, -1, None)
            # A first line with more than one quote marker goes on with the
            # paragraph above too, when the quotes that hold that paragraph
            # hold the line in a row (see paragraph_block_at_end) and the
            # text past the markers is paragraph text, as "> > c" below
            # "- > > - b", where "c" is lazy text of "b".
            if (
                goes_on
                and inner_first == 0
                and above_end == i
                and paragraph_above[0] < sys.maxsize
                and first_depth < paragraph_above[1]
                and is_plain_text(first_rest, width)
            ):
                (
                    quote_paragraph_column,
                    quote_paragraph_depth,
                    quote_paragraph_indent,
                    quote_paragraph_start,
                    quote_paragraph_exact,
                    quote_paragraph_holder,
                    quote_paragraph_items,
                ) = paragraph_above
            # When each line of the quote is lazy text of the paragraph above
            # or a delimiter row in it (see lazy_rows), that paragraph goes on
            # to the end of the quote, as "|a|" and "|-|" below "> - a" and
            # "b".
            if (
                lazy_rows
                and above_end == i
                and paragraph_above[0] < sys.maxsize
                and all(lazy_text(text) or is_delimiter_row(text, 0) for text in inner)
            ):
                (
                    quote_paragraph_column,
                    quote_paragraph_depth,
                    quote_paragraph_indent,
                    quote_paragraph_start,
                    quote_paragraph_exact,
                    quote_paragraph_holder,
                    quote_paragraph_items,
                ) = paragraph_above
            if line_closed:
                quote_paragraph_column, quote_paragraph_depth, quote_paragraph_exact = sys.maxsize, 0, False
                quote_paragraph_holder, quote_paragraph_items = -1, None
            elif line_open:
                quote_paragraph_column, quote_paragraph_depth, quote_paragraph_exact, quote_paragraph_holder = (
                    read_block
                )
                quote_paragraph_items = None if line_fresh else line_items
                quote_paragraph_indent, quote_paragraph_start = (
                    (item_column, -1) if line_fresh else (paragraph_above[2], paragraph_above[3])
                )
            if lazy and not sure:
                keep_unsure_lines(j, list_content if list_content is not None else 0)
            text_above = False
            quote_lines_end = j
            i = j
            continue

        if kind == "table":
            # The rows to format are the lines with a "|". The lines below
            # them, up to a blank line or another block, are rows of the
            # table too in GitHub Flavored Markdown, so they stay as they are.
            # A line left of the list item that holds the table is outside it.
            table = is_table_start(lines, i)
            # Below paragraph text that both parsers read open (text_above
            # and open_paragraph_end), a delimiter row left of the block of
            # that paragraph is lazy text of it, and neither parser starts a
            # table at it: markdown-it needs the delimiter row in that block,
            # and GitHub starts no table in a lazy line. So the rows are text
            # of that paragraph, as "|a|" and "|-|" below "- a".
            block_above = -1
            if text_above:
                block_above = holder
            elif i == open_paragraph_end and open_paragraph_column < sys.maxsize:
                block_above = open_paragraph_column
            lazy_rows = block_above > 0 and i + 1 < n and indent_columns(lines[i + 1]) < block_above
            table = table and not lazy_rows
            j = i + 2 if table else i + 1
            while (
                j < n
                and "|" in lines[j]
                and indent_columns(lines[j]) >= item_column
                and line_kind(lines, j, width) in ("table", "text", "meta")
            ):
                j += 1
            # Below lines that are no table, a tag line is read in the HTML
            # branch: GitHub can start an HTML block at it, as at
            # "    <span>" below lazy text of a quote in a list item.
            tail = j
            while (
                tail < n
                and indent_columns(lines[tail]) >= item_column
                and continues_table(lines, tail, width, False)
                and (table or line_kind(lines, tail, width) != "html")
            ):
                tail += 1
            # Rows with different indents can be a table for one Markdown
            # parser and paragraph text for another, so they stay as they are.
            # So do rows that GitHub reads as paragraph text after a
            # delimiter row that it tried, and the rows of a table with a line
            # of only "|" and white space: markdown-it reads that line as a
            # row, and GitHub as paragraph text below the table. GitHub also
            # takes a vertical tab and a form feed as white space there.
            uniform = all(indent_of(row) == lead for row in lines[i:j])
            uniform = uniform and not (table and tried_delimiter(i, item_column))
            uniform = uniform and not any(row.strip(" \t\v\f") == "|" for row in lines[i + 1 : j])
            # Lines that are no table are paragraph text, in which
            # markdown-it can read a table that the script does not find.
            # The paragraph goes on over a line with 4 columns of indent
            # below them (see indented_text_end()).
            if not table:
                freeze_tables(lines[i:tail], i, item_column)
                keep_indented_text(tail, holder if holder >= 0 else None)
            put(i, j, format_table(lines[i:j], table_max_width) if uniform and not lazy and not lazy_rows else None)
            # The rows of a table can go on below the tail, past a line that
            # only the script reads as another block (see header_region_end()).
            if table:
                frozen = max(frozen, header_region_end(lines, i, item_column, width, False, finder))
                # A delimiter row with 4 columns of indent is text of the
                # paragraph of the header row for the parsers, and the
                # paragraph goes on below it (see indented_text_end()). The
                # paragraph branch keeps the lines below such a row when a
                # line of text is between the header row and the row. The
                # script can join that line to the header row, so the lines
                # stay here too: a second run then changes nothing.
                keep_indented_text(i + 1, holder if holder >= 0 else None)
            # Lines that are no table for either parser are paragraph text.
            # Below them, a line such as "2) second" is text too, not a list
            # item. Lazy text of a list item or a quote does not count: below
            # it, such a line starts a list. Text that goes on below paragraph
            # text in a known block (text_above) counts. An underline as the
            # last line makes the text a heading.
            markdown_it_table = any(
                is_markdown_it_table_start(lines, k, block_above if lazy_rows else item_column)
                and not (lazy_rows and indent_columns(lines[k + 1]) < block_above)
                for k in range(i, tail)
            )
            text_above = (
                (text_above or not lazy) and not is_underline(lines[tail - 1], holder) and not markdown_it_table
            )
            text_in = holder
            # markdown-it ends the rows of a table above a line indented 4
            # columns past the block, and a paragraph can start below it.
            # When the rows can be lazy text of a quote (holder -1), they can
            # be text of a paragraph in a quote in the quote: markdown-it
            # reads no table in a lazy line of a quote, as "|a|" and "|-|"
            # below "- > b".
            table_end, table_base = tail, item_column
            for k in range(i + 2, tail):
                if indent_columns(lines[k]) >= item_column + 4:
                    table_end = k
                    break
            table_at_end = (
                holder >= 0
                and markdown_it_table
                and all(indent_columns(lines[k]) < item_column + 4 for k in range(i, table_end))
            )
            # Rows where lazy text of the paragraph of a quote can start
            # (see quote_paragraph_end) are lazy text of that paragraph when
            # the script cannot tell their block (holder -1): neither parser
            # starts a table in a lazy line of a quote.
            if holder < 0 and i == quote_paragraph_end and quote_paragraph_column < sys.maxsize:
                quote_paragraph_end = tail
            # Lines that are no table for either parser, as "|x|", are
            # paragraph text and leave table_above as it is.
            table_above = table_above or table or markdown_it_table

            # Below a quote or a list item, such text, as "|a|" below "> a",
            # is lazy text of the paragraph there or a paragraph of its own.
            # text_above does not count it, but both readings have a
            # paragraph open at its end, unless its last line is an
            # underline. An underline above the last line makes the text
            # above it a heading, and the lines below it start other blocks,
            # as the indented code "    --" in "|a|", "===", "    --". The
            # script does not read those blocks, so the state is not known.
            # When the script cannot tell the block of the text (holder -1),
            # a line of "=" below it can be a setext underline of a new
            # paragraph, so no column counts for is_lazy_rule.
            # With lazy rows, a line of "=" or "-" left of the block of their
            # paragraph is lazy text of it too, as "--" below "|a|" in
            # "- a", "|a|", "--".
            underline_block = block_above if lazy_rows else holder
            underlines = [
                is_underline(lines[k], underline_block) and not (lazy_rows and indent_columns(lines[k]) < block_above)
                for k in range(i, tail)
            ]
            if not table and any(underlines[1:-1]):
                known = False
            elif not table and not markdown_it_table and not underlines[-1]:
                open_paragraph_end = tail
                open_paragraph_column = block_above if lazy_rows else holder
            elif (
                known
                and not table
                and not markdown_it_table
                and holder >= 0
                and not lazy_rows
                and tail > i + 1
                and not (i > 0 and (is_table_start(lines, i - 1) or is_markdown_it_table_start(lines, i - 1, 0)))
                and not any(is_delimiter_row(lines[k], 0) for k in range(i + 1, tail - 1))
            ):
                # The last line is a setext underline of the text in its
                # block, as "--" below "x" and "|-|-|": both parsers read a
                # heading, and no paragraph is open below it, when the
                # script knows the state above. A delimiter row above it can
                # start a table that holds it.
                lazy = text_above = False
                closed_at_end = tail == n
            # As an indented paragraph, such text can be in a list item.
            if text_above and lead:
                lazy = True
            keep(j, tail)
            i = tail
            continue

        item = LIST_RE.match(line)
        if kind == "list" and item:
            indent, bullet, gap, content = item.groups()
            prefix = indent + bullet + gap
            # Directly below a paragraph, a number other than 1 or an item
            # with no text does not start a list: the line is text. The
            # paragraph must be in the block that holds the line. Below a
            # paragraph in a list item that the line ends, the line starts a
            # list item. Below text that can be lazy text of a quote (text_in
            # is -1), the line is text too.
            number = bullet[:-1]
            block = list_content if list_content is not None else 0
            is_item = not (text_above and text_in <= block and ((number and int(number) != 1) or not content))
            if is_item:
                paragraph_first = i
            # Below lazy text, the parsers read a list item, as "2." in
            # "> a", "b", "2. x". When its text is paragraph text in any
            # place (see is_plain_text()), the item holds an open paragraph,
            # as the paragraph that the line goes on with does. With no
            # text, with text that starts another block, as "# h", "~~~",
            # "***", or ">", or with indented code, as "x" in "2.     x",
            # where item_columns() gives text that starts with a space or a
            # tab, no paragraph is open in it. So the state is not known
            # then, and the script, which reads the line as paragraph text,
            # can read the lines below in other blocks than the parsers.
            # They stay as keep_below_lazy_item() gives. A fence or an HTML
            # block in the text of the item stays as it is, up to the end
            # that keep_below_lazy_item() gives, and the script reads no
            # block in its lines, as for a list item that it reads below. As
            # there, a line below can be lazy text of a paragraph that only
            # one of the parsers reads (see html_block_starts()).
            if (
                not is_item
                and text_in < 0
                and (not is_plain_text(content, width) or item_columns(line)[1][:1] in (" ", "\t"))
            ):
                known = False
                j = keep_below_lazy_item(i, item_column)
                if j > i + 1:
                    keep(i, j)
                    lazy, text_above = True, False
                    i = j
                    continue
            # When the item line ends in paragraph text, also of an item or
            # a quote in it, as "x" in "2. x", "2. - x", and "2. > x", a
            # fence or a raw HTML block can still start in the item below
            # the line, also below a blank line, as "    ~~~" below "2. x".
            # The script reads no item, so it can read a line of that block
            # as paragraph text, and it does not know where the block ends.
            # So all the lines below stay as they are.
            item_text = item_columns(line)[1]
            if item_text[:1] == ">":
                open_text = not quote_line_has_no_paragraph(item_text)
            else:
                open_text = item_text[:1] not in ("", " ", "\t") and is_plain_text(item_text, width)
            if not is_item and text_in < 0 and open_text and raw_region_in_lazy_item(i, item_columns(line)[0][0]):
                known = False
                keep(i, n)
                lazy, text_above = True, False
                i = n
                continue
            # Both parsers end a table at a list item that starts a block
            # below paragraph text, as "- a" or "1. a", but not "2. a".
            if is_item and starts_block_below_text(line):
                table_above = False
            # A fence can open in the last list item that starts on the line,
            # as "```" in "- - ```". The text of that item starts with a space
            # or a tab when it starts with indented code.
            text = open_items(line) if is_item else ""
            if text[:1] == ">":
                quote_lines_end = quote_paragraph_end = i + 1
                quote_paragraph_column, quote_paragraph_depth, quote_paragraph_indent = 0, 0, items[-1]
                quote_paragraph_start, quote_paragraph_exact, quote_paragraph_holder = -1, False, -1
                quote_paragraph_items = None
                # The paragraph of a quote that starts on the line, as "b" in
                # "- > b" and in "- > - b", is in the list items that the
                # text of the last quote on the line starts with, at column 0
                # and 2 of that text, also in "- > > - b" and "- > - > - b".
                # The quotes in a row at the start of the text hold it: 2 in
                # "- > > - b", and 1 in "- > - > - b", where the quote in the
                # list item is not directly in the first quote. A tab in the
                # markers counts at the column that both parsers give it, in
                # the outermost call only, where the line starts at column 0
                # (see expand_marker_tabs()). quote_line_block() gives the
                # block, or None when the script does not tell it.
                spaced_text = text
                if "\t" in line[: line_start_end(line)]:
                    spaced_line = expand_marker_tabs(line, True) if quote_depth == 0 else None
                    spaced_text = item_columns(spaced_line)[1] if spaced_line is not None else ""
                item_block = quote_line_block(spaced_text, width)
                if item_block is not None:
                    (
                        quote_paragraph_column,
                        quote_paragraph_depth,
                        quote_paragraph_exact,
                        quote_paragraph_holder,
                        quote_paragraph_items,
                    ) = item_block
            if text[:1] not in ("", " ", "\t") and starts_raw_region(text):
                # A fence or a raw HTML block in the item goes on past blank
                # lines, to its closing line or to the end of the item. When
                # both parsers read the block, no paragraph is open below it.
                # Else GitHub reads the text as a paragraph.
                j = raw_region_end(lines, i, items[-1], text, finder)
                frozen = max(frozen, open_element_end(lines, i, j, text, finder=finder))
                keep(i, j)
                s = text.strip(" \t")
                lazy = not (fence_marker(text) or RAW_START_RE.match(s) or GITHUB_RAW_TAG_RE.match(s))
                if not lazy:
                    raw_end = j
                    closed_at_end = j == n
                text_above = False
                i = j
                continue
            if text[:1] not in ("", " ", "\t") and html_block_starts(text, False, True)[1]:
                # A parser reads an HTML block in the item, which can start
                # with a tag of type 7: no paragraph is open there. The
                # lines stay as they are, as for an HTML line in the main
                # loop. One of the parsers can read a paragraph.
                j, open_end = html_block_end(lines, i, text, items[-1], width, False, True, first_item, finder)
                frozen = max(frozen, open_end)
                keep(i, j)
                lazy, text_above, text_in = True, False, items[-1]
                i = j
                continue
            # The first column of the block that holds the text of the line.
            # When the line is text below lazy text of a quote, the script
            # cannot tell that block.
            column = items[-1] if is_item else item_column
            # The lines below an item continue its text only when that text
            # starts a paragraph. They are blocks of their own, in the item or
            # below it, when the item has no text, as the second item in
            # "- -", and when its text is a heading, a rule, a reference
            # definition, or indented code. Then the item ends at the first
            # such line left of its text. The same is true for a quote with
            # no paragraph on the line, as "> ***" (see
            # quote_line_has_no_paragraph()): a line left of the text of the
            # item ends the quote and the item.
            stripped = text.strip(" \t")
            # The destination and the title of a definition can be on the
            # lines below. A definition ends at a line that does not continue
            # it, so the lines up to such a line are enough. A list item left
            # of the text of the item starts another item, which ends the
            # definition for both parsers. But a marker 4 columns or more past
            # the text column of the open item that holds the line, or past
            # column 0, starts no item: as "    - x" below "   - [a", it is
            # text of the definition. line_kind() reads the line below a line,
            # so the lines end two lines past the stop.
            # The label of the definition can cross line ends, as "[a" above
            # "b]: /u" (see label_end_line()), but not the line at ``stop``.
            # Then the definition is one only when a parser reads one there,
            # as in the ref branch above. Less than 4 columns past the text
            # column of the item, GitHub reads a line of the label that is a
            # line of "=" or "-", or a delimiter row, as a setext underline
            # or as the delimiter row of a table: there it reads no
            # definition, and markdown-it does. So the readings differ.
            # A line indented 4 columns continues a definition. So below
            # nested items, as "- [a]: /u" above "  - [b]: /u" and
            # "    - [c]: /u", the scan for each item goes on to the end of the
            # list. The scan reads the indent of each line from indents(), so
            # its time grows with the number of lines, not with their indent.
            ref_end = None
            unsure = False
            label_end = label_end_line(lines, i, width, text, column) if is_item else i
            if is_item and (REF_DEF_RE.match(text) or label_end > i):
                stop = i + 1
                deep = indents()
                while stop < n:
                    if deep[stop] < max(column, 4):
                        if not continues_definition(lines, stop, width):
                            break
                        # ``items`` holds the text columns of the open items
                        # in order, so the last one not right of the line
                        # holds the line.
                        held = bisect.bisect_right(items, deep[stop])
                        if deep[stop] < min(column, (items[held - 1] if held else 0) + 4) and (
                            LIST_RE.match(lines[stop]) or MARKER_RE.match(lines[stop])
                        ):
                            break
                    stop += 1
                source = [text] + lines[i + 1 : stop + 2]
                label = "\n".join(source[: label_end - i + 1]) if i < label_end < stop else None
                if label is not None or REF_DEF_RE.match(text):
                    k = label_end - i if label is not None else 0
                    found = definition_end(source, k, width, column, label)
                    if label is None or found[0] is not None:
                        ref_end, unsure = found
                        unsure = unsure or any(
                            column <= indent_columns(lines[m]) < column + 4
                            and (
                                UNDERLINE_RE.match(lines[m].strip(" \t")) or is_delimiter_row(lines[m].lstrip(" \t"), 0)
                            )
                            for m in range(i + 1, label_end + 1)
                        )
                        note_definition(source, k, i + k, column, label)
                    else:
                        keep_definition(source, k, i + k, column, label)
            # A tab in the quote markers of the text can stand for another
            # number of columns than it does from column 0, as in "- >\t\tfoo",
            # where "foo" is indented code. In the outermost call, the line
            # starts at column 0 (see the quote branch), so the quote is read
            # there with the tabs in the markers of the line expanded to
            # spaces. When the parsers put a tab at different columns (see
            # expand_marker_tabs()), the state at the end of the quote is not
            # known, and the lines below stay as for a definition.
            quote_text: str | None = text
            if is_item and quote_depth == 0 and text[:1] == ">" and "\t" in line[: line_start_end(line)]:
                spaced_line = expand_marker_tabs(line, True)
                quote_text = spaced_line[items[-1] :] if spaced_line is not None else None
                unsure = unsure or quote_text is None
            has_text = (
                text[:1] not in ("", " ", "\t")
                and not is_heading_line(stripped, True)
                and not RULE_RE.match(stripped)
                and ref_end is None
                and not (text[:1] == ">" and (quote_text is None or quote_line_has_no_paragraph(quote_text)))
                if is_item
                else content
            )
            j = i + 1 if ref_end is None else i + ref_end
            while has_text and j < n and line_kind(lines, j, width) == "text":
                j += 1
            if has_text:
                keep_indented_text(j, column if is_item or text_in >= 0 else None)
            # The item is prose when its text starts no reference definition
            # and no other block, and no setext underline follows it. A label
            # over two lines is text for line_kind(). More than 4 columns of
            # spaces and tabs after the marker start indented code. A tab
            # goes to the next multiple of 4 columns of the line.
            is_prose = (
                ref_end is None
                and len(prefix.expandtabs(4)) - len((indent + bullet).expandtabs(4)) <= 4
                and (
                    line_kind([content] + lines[i + 1 : i + 2], 0, width) in ("text", "meta")
                    or (HEADING_RE.match(content) is not None and not is_heading_line(content, True))
                )
                and not (j < n and UNDERLINE_RE.match(lines[j].strip(" \t")))
            )
            parts = [content] + lines[i + 1 : j]
            # Inside the item, markdown-it can read its text, or a line of
            # it, as a table header, such as "a |" above the underline "---".
            # The rows of a table that both parsers read there stay too: the
            # script reads them from the delimiter row on, which starts no
            # table for it, so it can end them too early. A line left of the
            # item can start a table outside the item. markdown-it tries its
            # table rule before its list rule, so in "- - a |" above "    ---"
            # it reads a table in the first item of the line. GitHub reads one
            # in the last item, as "- - foo" above "      :-". So both items
            # count.
            for base in sorted({len(prefix.expandtabs(4)), column}):
                freeze_tables(parts, i, base)
            if any(indent_columns(lines[k]) < column for k in range(i + 1, j)):
                freeze_tables(parts, i, 0)
            # A quote can start in the item, and its lines can go on below
            # the line. A reference definition in its paragraph can go on
            # below the line too, also past a quote line below. The text
            # keeps the markers of the quotes inside that quote: a quote
            # line below is a lazy line for them.
            if is_item and text[:1] == ">":
                quote_item_line, quote_item_end = i, j
                # The lines below the line up to j are read with the line,
                # as lazy text of the paragraph of that quote when it has
                # one. Lazy text of it can start at j.
                quote_paragraph_end = j
                quoted = without_quote_markers(text)
                if line_kind([quoted], 0, width) in TITLE_KINDS:
                    keep_quoted_definition(i + 1, [text[1:].removeprefix(" ")], column, True, 0)
            below = lines[j : j + 1]
            # GitHub shows the box of a task list item as a checkbox only
            # when a space or a tab follows it on the line. So the box keeps
            # the first word after it on its line. When no text follows the
            # box on its line, the lines of the item stay as they are. They
            # stay too when the text after the box starts like a reference
            # definition: GitHub reads that text as the start of a paragraph,
            # where a wrap can make a definition or end one, as when the
            # line "- [ ] [r]: /u abc" becomes "- [ ] [r]:", "  /u", "  abc".
            task = TASK_RE.match(content) if is_item else None
            first, words = (prefix + task.group(0), [content[task.end() :]] + parts[1:]) if task else (prefix, parts)
            is_prose = is_prose and not (task and (task.end() == len(content) or REF_DEF_RE.match("\n".join(words))))
            item_lines = None
            if is_prose:
                # With no lines below the lines, no lazy line can go on
                # below the block (see angle_destinations()).
                end_below = below or ([] if lines_below else [""])
                item_lines = wrap_block(
                    words,
                    first,
                    " " * len(prefix),
                    width,
                    end_below,
                    column,
                    items,
                    lines[i - 1] if i > 0 else above_first,
                    state_above(i),
                )
            # The first line of the item must not get a box, as when "[" and
            # "]" on two lines join, and a task stays done or not done (see
            # DONE_RE). GitHub reads the text after the box, without the box,
            # as the header row of a table above a delimiter row. markdown-it
            # reads the box too, and the two can count other cells, as in
            # "- [x] | a | b |" above "  | - | - |". So a task keeps its lines
            # when the line below its first line is a delimiter row, in the
            # source or in the wrapped lines. A line that is no list item has
            # no box: its text wraps as paragraph text.
            if item_lines is not None and is_item:
                first_text = item_lines[0][len(prefix) :]
                second_lines = (parts[1:] + below)[:1] + (item_lines[1:] + below)[:1]
                if bool(TASK_RE.match(first_text)) != bool(task) or (
                    task
                    and (
                        bool(DONE_RE.search(first_text)) != bool(DONE_RE.search(content))
                        or any(is_delimiter(split_row(line)) for line in second_lines)
                    )
                ):
                    item_lines = None
            put(i, j, item_lines)
            if is_item:
                lazy = bool(has_text)
                # When the text of the item starts a paragraph, "2)" in the
                # item below it is text of that paragraph. A quote or an HTML
                # block is no paragraph. A line that looks like a reference
                # definition and has text is no valid definition, so it is
                # paragraph text. has_text is False for a heading of the
                # parsers, so a heading here is one that only the script
                # reads, such as "#" and a non-breaking space: paragraph text.
                text_above = bool(has_text) and line_kind([text], 0, width) in (
                    "text",
                    "meta",
                    "shell",
                    "definition",
                    "ref",
                    "heading",
                )
                text_in = column
                # The text of an item on the last line, as "|a|" or "> b", is
                # paragraph text also when line_kind() reads a table row or a
                # quote: no delimiter row is below it, and has_text is False
                # for a quote with no paragraph. text_above does not count it,
                # but a paragraph is open at its end. When the text of the
                # quote is a reference definition, as "[r]: /u" in
                # "- > [r]: /u", markdown-it reads it as a block of its own,
                # and GitHub keeps the paragraph open (see definition_end()).
                # So the state at the end is not known then.
                if has_text and i + 1 == j == n and line_kind([text], 0, width) in ("table", "quote"):
                    open_paragraph_end, open_paragraph_column = n, column if text[:1] != ">" else sys.maxsize
                    rest = text[line_start_end(text) :]
                    if (
                        rest[:1] == "["
                        and REF_DEF_RE.match(rest)
                        and definition_end([rest], 0, width, 0)[0] is not None
                    ):
                        known = False
                # A tag that starts no HTML block for either parser, as
                # "<span>a</span>", starts a paragraph in the item, which
                # text_above does not count, and both parsers read it open
                # at the end of the lines of the item.
                if has_text and is_tag_text(text, width):
                    open_paragraph_end, open_paragraph_column = j, column
                if unsure:
                    # See the ref branch above.
                    lazy = text_above = True
                    known = False
                    keep_lazy_region(min(range(i, j), key=lambda k: indent_columns(lines[k])), column)
            i = j
            continue

        # A paragraph. A setext underline below it makes it a heading, which
        # stays as it is together with the underline.
        # The block that holds the paragraph is unknown below lazy text of a
        # quote. See text_in.
        j = i + 1
        while j < n and j != open_item_stop and line_kind(lines, j, width) == "text":
            j += 1
        # Where keep_open_item() stops at a setext underline or a delimiter
        # row in the list item, the parsers read the paragraph above it as a
        # heading or a table header in the item, and the script reads
        # indented code at the line. So the paragraph stays as it is.
        if j == open_item_stop and open_item_args[4]:
            frozen = max(frozen, j)
        # The lines from lines[j] on that indented_text_end() gives stay as
        # they are (see the put() below). The paragraph stays too when a
        # span of inside_spans() can cross into them: a new wrap of the
        # paragraph can change that span. The spans of ``spanned`` are not
        # enough: inside_spans() ends its regions at each fence line, also
        # at one that is text of the paragraph, as "    ```" here. Such a
        # span starts with "`", "<", "](", or "![" in the paragraph (see
        # SPAN_START_RE). The script does not look for the spans themselves
        # there: inline_spans() can read a code span where the parsers read a
        # link and a tag, as in "[x](`) <i a="`d".
        if j >= text_end:
            indented_end = indented_text_end(lines, j, holder if holder >= 0 else None)
            if indented_end and (j in spanned or any(SPAN_START_RE.search(line) for line in lines[i:j])):
                keep_indented_text(j, holder if holder >= 0 else None)
        # markdown-it can read a line of the paragraph as a table header,
        # such as "a |" above the setext underline "---".
        freeze_tables(lines[i:j], i, item_column)
        # A line of "=" or "-" with 4 or more columns of indent past the block
        # is text of the paragraph, which indented_text_end() keeps.
        if j < n and is_underline(lines[j], holder):
            # The underline makes the paragraph a heading when it is in the
            # block that holds the paragraph. Left of the list item that
            # holds the paragraph, a rule such as "---" and an empty list
            # item "-" end the item, so the loop reads them as the next
            # block, and "===" is a lazy continuation line of the paragraph.
            # Below lazy text of a quote, a list item can start below it in
            # both readings.
            heading = holder >= 0 and indent_columns(lines[j]) >= holder
            starts_block = RULE_RE.match(lines[j].strip(" \t")) or MARKER_RE.match(lines[j])
            end = j if holder >= 0 and not heading and starts_block else j + 1
            # markdown-it can read a line of the paragraph and the underline
            # as a table, as "-|" above "--", where GitHub reads a heading.
            # Then the lines below can be rows of that table. Neither parser
            # reads a lazy line in a table or a heading, so at the end of the
            # lines, both end the block.
            table_above = table_above or (end < n and has_markdown_it_table(lines, i, j, item_column))
            closed_at_end = known and not table_above and heading and end == n
            keep(i, end)
            # Where lazy text of the paragraph of a quote can start (see
            # quote_paragraph_end), the lines are lazy text of that
            # paragraph, and so is a line of "=" or "--" below them: no
            # setext underline can be below lazy text, as "=" below "b" in
            # "> - a", "b", "=".
            if holder < 0 and not starts_block and i == quote_paragraph_end and quote_paragraph_column < sys.maxsize:
                quote_paragraph_end = end
            lazy = not heading
            # When the block of the paragraph is not known (holder -1), the
            # loop does not read the line. A rule with less than 4 columns of
            # indent past the list item that holds it, as "---" in "- a",
            # "  > b", "  x", "---", then ends the list items whose text
            # column is right of it in each reading: a thematic break ends
            # them, and a setext underline is in the block of the paragraph,
            # which is not in those items. With more indent, the line is
            # lazy text, and the items go on. Directly below lines at whose
            # end both parsers read a paragraph open, left of the block of
            # that paragraph (see below_open), the paragraph is lazy text,
            # and no setext underline can be below lazy text. So "-" there is
            # an empty list item in both readings: it ends the items right of
            # it, starts an item, and leaves no paragraph open.
            margin_j = indent_columns(lines[j])
            if end > j and not heading and starts_block and margin_j < held_column(margin_j) + 4:
                lazy_above = i == open_paragraph_end and margin < open_paragraph_column
                empty_item = bool(MARKER_RE.match(lines[j]))
                while (lazy_above or not empty_item) and items and items[-1] > margin_j:
                    items.pop()
                if lazy_above and empty_item:
                    items.extend(item_columns(lines[j])[0])
                    lazy, below_empty = False, True
            text_above, text_in = not heading and holder >= 0, holder
            i = end
            continue
        # The block that holds the paragraph is right of the block of its
        # lines when the lines go on with the paragraph of a list item that
        # the loop has ended, as " [x](\\" and "      v)" below "1.   a" and
        # "    - b": the loop reads "    - b" as a list item, and both
        # parsers read it as lazy text of "a", and the lines below it too.
        # markdown-it takes the indent of the item from each of these lines,
        # so they are lazy text for wrap_block(). So are lines whose block
        # the loop does not know (holder -1) when they are no lazy text of
        # a quote: a paragraph of a list item can be open above them, as
        # with "     <b>x</b>" between "1.   a" and "    - b".
        paragraph = wrap_block(
            lines[i:j],
            lead,
            lead,
            width,
            lines[j : j + 1] or ([] if lines_below else [""]),
            item_column,
            items,
            lines[i - 1] if i > 0 else above_first,
            state_above(i),
            quote_runs()[2][i] or holder > item_column or (holder < 0 and not quote_runs()[0][i]),
        )
        # The lines can be lazy text of a paragraph in a quote in a list
        # item, as "`x" and "y`" in "- a", "  > b", "  `x", "  y`". GitHub
        # takes the indent of the item as the indent of the block there, and
        # markdown-it takes only the indent of the block in the quote that
        # holds the paragraph (see quote_paragraph_column). It keeps the rest
        # in a code span and in a link title over a line end, and after a
        # backslash line end in a link destination, where it ends the
        # destination. So there an indent right of that column is text of
        # the code span or the title, or ends the destination, also the
        # indent of the item. A paragraph that does not
        # start where lazy text of that paragraph can start is lazy text of
        # no quote when markdown-it reads no paragraph open in the quote, or
        # when a line that ends the quote in both readings is between them.
        # Else the script cannot tell the column.
        if paragraph is not None and holder < 0 and quote_runs()[0][i]:
            known_column = i == quote_paragraph_end or quote_paragraph_column == sys.maxsize
            limit = min(quote_paragraph_column if known_column else 0, item_column)
            dropped = [column for column in (0, item_column, *items) if column <= limit]
            line_above = lines[i - 1] if i > 0 else above_first
            plain_above = state_above(i)
            if (
                keeps_line_ends(lines[i:j], max(dropped), dropped)
                or link_titles(paragraph, max(dropped), dropped) != link_titles(lines[i:j], max(dropped), dropped)
                or plain_destinations(paragraph, max(dropped), line_above, plain_above)
                != plain_destinations(lines[i:j], max(dropped), line_above, plain_above)
            ):
                paragraph = None
        # Lazy text of a quote above a quote line with a delimiter row, as
        # "a|b" above "> |-|-|": GitHub reads the last line of the paragraph
        # as the header row of a table, and markdown-it reads paragraph text.
        # A new wrap would change the header row. So the lines stay, and the
        # quote stays too (see the quote branch). The paragraph can be lazy
        # text of a quote when its block is unknown, and when the lines above
        # it can have lazy text, as in a list item that starts with a quote.
        # The delimiter row can have any indent after the ">": a tab there
        # can stand for less than 4 columns.
        if (
            paragraph is not None
            and (holder < 0 or lazy)
            and j < n
            and line_kind(lines, j, width) == "quote"
            and is_delimiter_row(without_quote_markers(lines[j]).lstrip(" \t"), 0)
        ):
            paragraph = None
        # Directly below paragraph text that the loop keeps, such as an empty
        # list item "1." that cannot interrupt a paragraph, the lines continue
        # that paragraph. A first line of "=" or "--" would make the text
        # above a setext heading, as when "= a" wraps to "=" and "a".
        if paragraph is not None and text_above and is_underline(paragraph[0], holder):
            paragraph = None
        # On the two lines below a reference definition, the paragraph can
        # hold the destination or the start of the title of the definition.
        # A new wrap can then make the definition valid or not valid: a line
        # of one word can be a destination, and a line that ends with a quote
        # can end a title. Then the definition takes text of the paragraph,
        # or gives text back. So the end of each such definition, as GitHub
        # and as markdown-it read it, must stay the same, and so must the
        # lines that it takes, and so must a title that GitHub gives the
        # definition although the title is not valid (see stray_title()). A
        # title that goes on past its first line keeps its lines (see
        # note_definition()), so the line below the paragraph is enough.
        # line_kind() reads the line below a line too.
        definitions = [entry for entry in definitions if i <= entry[0] + 2]
        for start, opening, base in definitions:
            if paragraph is not None:
                above, below = [opening] + lines[start + 1 : i], lines[j : j + 2]
                taken = []
                for source in (above + lines[i:j] + below, above + paragraph + below):
                    ends = (ref_def_end(source, 0, width), ref_def_end(source, 0, width, base))
                    taken.append(
                        ([None if end is None else source[:end] for end in ends], stray_title(source, 0, width))
                    )
                if taken[0] != taken[1]:
                    paragraph = None
        put(i, j, paragraph)
        keep_indented_text(j, holder if holder >= 0 else None)
        if lead:
            lazy = True  # an indented paragraph can be in a list item
        # Below a table, "2) second" starts a list.
        text_above = not has_markdown_it_table(lines, i, j, item_column)
        text_in = holder
        # Lazy text of the paragraph of a quote is in that paragraph, so the
        # lines below it can be lazy text of it too.
        if holder < 0 and text_above and i == quote_paragraph_end and quote_paragraph_column < sys.maxsize:
            quote_paragraph_end = j
        i = j

    if open_at_end is not None:
        # GitHub can read paragraph text above a delimiter row as a table
        # where markdown-it reads a paragraph, as "a" above "-|" (see
        # github_reads_table()). The table rows go on to a blank line or to
        # a line that starts a block. So with such a row in the text from
        # the last blank line or the last line that starts a block, the
        # paragraph at the end can be open for markdown-it only.
        if known and not table_above and (text_above or open_paragraph_end == n):
            start = n
            while start > raw_end and lines[start - 1].strip(" \t"):
                start -= 1
                if indent_columns(lines[start]) < 4 and starts_block_below_text(lines[start]):
                    # Only the text of a list item can be a header row there.
                    # The line below a quote line is lazy text, which is no
                    # delimiter row, and a heading, a fence, a thematic
                    # break, and an HTML block hold no paragraph text.
                    if not LIST_RE.match(lines[start]):
                        start += 1
                    break
            base = max(items, default=0)
            known = not any(github_reads_table(lines, k, base) for k in range(start, n - 1))
        sure = known and not table_above
        is_open = text_above or open_paragraph_end == n
        open_at_end.append(False if closed_at_end else True if sure and is_open else None)
        if is_open and not closed_at_end and paragraph_at_end is not None:
            paragraph_at_end.append(paragraph_first)
        if paragraph_block_at_end is not None:
            # A paragraph that is open at the end of a quote at the end, or
            # at the end of lazy text of the paragraph of that quote, is in
            # the block that the reflow of the text of that quote reads.
            depth, start, exact, holder = 0, quote_paragraph_start if quote_paragraph_end == n else -1, False, -1
            # Below the rows of a table of markdown-it, lines with 4 columns
            # of indent past its block are indented code for markdown-it, as
            # "    - c" below "|a|", "|-|". So with only such lines below the
            # rows, no paragraph is open at the end.
            table_closed = table_at_end and all(
                lines[k].strip(" \t") and indent_columns(lines[k]) >= table_base + 4 for k in range(table_end, n)
            )
            if closed_at_end or table_closed:
                column = sys.maxsize
            elif quote_paragraph_end == n:
                column = quote_paragraph_column
                if quote_paragraph_indent == 0:
                    depth, exact, holder = quote_paragraph_depth, quote_paragraph_exact, quote_paragraph_holder
                else:
                    # The list item that holds the quote holds the paragraph.
                    holder = quote_paragraph_indent
            elif html_at_end is not None:
                column, depth, exact, holder = html_at_end
            elif is_open:
                column = text_in if text_above else open_paragraph_column
                exact = 0 <= column < sys.maxsize
                column, holder = (column, column) if exact else (0, -1)
            else:
                column = 0
            paragraph_block_at_end.append((column, depth, start, exact, holder))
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

    A text with a run of more than MAX_CODE_SPAN_TICKS backticks stays as it
    is. markdown-it can read a code span from such a run, but cmark-gfm reads
    it as text and pairs the backticks after it in another way, also across
    blocks, which the script does not model. Real text almost never has such
    a run.
    """
    if "`" * (MAX_CODE_SPAN_TICKS + 1) in text:
        return text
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

    select = None if selection is None else selected
    out = reflow_lines(lines, width, table_max_width, select)
    # GitHub removes a byte order mark, and markdown-it reads it as text of
    # the first line. So for markdown-it, the first line is paragraph text,
    # and for GitHub it can start another block, such as a list item or a
    # table. The lines above are the reading of GitHub. When the reading of
    # markdown-it gives other lines, the text stays as it is.
    if (
        mark
        and reflow_lines([mark + lines[0]] + lines[1:], width, table_max_width, select)
        != [(mark + out[0][0], out[0][1])] + out[1:]
    ):
        return text
    final = len(out) - 1
    return mark + "".join(
        line + (ends[source] or ("" if k == final else default_end)) for k, (line, source) in enumerate(out)
    )


class GitError(Exception):
    """Git could not tell which lines changed."""


def changed_ranges(path: str, text: str) -> Ranges | None:
    """Return the line ranges of the file ``path`` that differ from Git
    ``HEAD``. ``text`` is the content of the file.

    The result has the form that ``reflow`` takes as ``selection``. None
    means every line: Git does not track the file, there is no ``HEAD``, or
    the file is not in ``HEAD`` and was not moved.

    A file that was moved has no file at its path in ``HEAD``. When Git
    finds the move, the ranges are the lines that differ from the file at
    the old path. Git finds a move from the index: the new path is staged,
    as after ``git mv``, and most of the staged text is the same.

    On a file system that ignores the case of a file name, the name in
    ``path`` can have other capitalization than the name that Git has for
    the file.

    Git compares the text that it stores for the file. A filter or an
    encoding from ``.gitattributes`` can make the stored text different from
    ``text``, with other line numbers. Git also counts lines by line feeds,
    but ``reflow`` reads a carriage return with no line feed after it as a
    line end too. For a file with such an attribute, or with such a carriage
    return in ``text`` or in a changed line of ``HEAD``, the comparison is
    between two texts that a checkout writes: the text for the file in
    ``HEAD``, and the text for ``text`` as Git stores it. When the second
    text differs from ``text``, a third comparison of the two gives the lines
    of ``text`` for the changed lines.
    """
    folder, name = os.path.split(os.path.abspath(path))
    # Each path argument for Git starts with the mark ":(literal)". Without
    # the mark, Git reads the argument as a pattern, so "[a].md" also finds
    # "a.md". With GIT_LITERAL_PATHSPECS, Git does not read the mark, and
    # each of the three other pathspec settings changes the files that a
    # path argument finds. GIT_DIFF_OPTS adds unchanged lines to each group
    # of changed lines in a diff. With GIT_CONFIG, ``git config`` reads only
    # that file, and the other commands do not read it.
    env = dict(os.environ)
    for key in (
        "GIT_LITERAL_PATHSPECS",
        "GIT_GLOB_PATHSPECS",
        "GIT_NOGLOB_PATHSPECS",
        "GIT_ICASE_PATHSPECS",
        "GIT_DIFF_OPTS",
        "GIT_CONFIG",
    ):
        env.pop(key, None)

    def git(
        *args: str, data: bytes | None = None, outside: str = "", extra: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        """Run Git in ``folder``, with the variables in ``extra`` added to its
        environment. With ``outside``, run it in that directory with no
        repository, no attribute file, no configuration file, and no
        variable of Git in its environment, so that no setting of the user
        or of a repository applies to a file there."""
        # The output is bytes, because the text of a file can have bytes that
        # are not UTF-8, and a carriage return in it must stay one. With
        # diff.relative, a diff leaves out the paths that are not in
        # ``folder``, such as the old path of a file that was moved there.
        command = ["git", "-C", outside or folder, "-c", "diff.relative=false"]
        run_env = env
        if outside:
            # A repository around ``outside``, or one that GIT_DIR gives, has
            # attribute files, and GIT_OBJECT_DIRECTORY with attr.tree gives
            # attributes from a commit. Without a repository, Git stops when
            # GIT_ATTR_SOURCE is set. GIT_DIR is relative to ``outside``,
            # because Git for Windows stops when GIT_DIR is longer than about
            # 220 characters. Git before 2.32 does not read GIT_CONFIG_GLOBAL,
            # and with core.autocrlf it changes the line ends of a file, but
            # not of the text on its input.
            command += [
                "-c",
                "core.attributesFile=" + os.path.join(outside, "no attributes"),
                "-c",
                "core.autocrlf=false",
            ]
            run_env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
            run_env.update(
                GIT_DIR="no repository",
                GIT_CONFIG_GLOBAL="no configuration",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_ATTR_NOSYSTEM="1",
            )
        if extra:
            run_env = {**run_env, **extra}
        try:
            return subprocess.run(
                [*command, *args],
                env=run_env,
                input=data,
                capture_output=True,
            )
        except OSError as error:
            raise GitError(f"--changed needs Git: {error}") from error

    def decode(raw: bytes) -> str:
        """Return a path or a name from the output of Git as an argument
        for Git."""
        # On POSIX, Python gives Git the bytes of os.fsencode for each
        # argument. With the usual file system encoding UTF-8, os.fsdecode
        # is its inverse, also for a name that is not UTF-8. Git for Windows
        # gives UTF-8.
        return raw.decode("utf-8", "replace") if os.name == "nt" else os.fsdecode(raw)

    def failure(message: str, result: subprocess.CompletedProcess[bytes]) -> GitError:
        return GitError(f"{message}: {result.stderr.decode('utf-8', 'replace').strip()}")

    # ``prefix`` is the path of ``folder`` from the top of the work tree. It
    # is empty or ends with "/".
    inside, _, prefix = git("rev-parse", "--is-inside-work-tree", "--show-prefix").stdout.partition(b"\n")
    if inside != b"true":
        raise GitError("--changed needs a file in a Git work tree")
    prefix = prefix[:-1]

    def diff(*args: str, data: bytes | None = None, outside: str = "") -> bytes:
        # A diff must give the numbers of the changed lines of the file, and
        # of no other line. Without --text, Git gives no line numbers for a
        # file that it reads as binary, for example because of a rule in
        # .gitattributes. Without --no-textconv, a text conversion filter of
        # the user gives the line numbers of its output. Without
        # --inter-hunk-context=0, the setting diff.interHunkContext puts two
        # groups of changed lines, and the unchanged lines between them, in
        # one group.
        result = git(
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--text",
            "--no-textconv",
            "--inter-hunk-context=0",
            "-M",
            *args,
            data=data,
            outside=outside,
        )
        # Outside the repository, the diff is of two files, and exit code 1
        # with a diff as the output means that the two files differ.
        if result.returncode != 0 and not (outside and result.returncode == 1 and result.stdout):
            raise failure("Git diff failed", result)
        return result.stdout

    def lookup(entry: str) -> bytes | None:
        """Return the path of the tracked file ``entry`` of ``folder`` from
        the top of the work tree. None means that Git does not track it."""
        result = git("ls-files", "--full-name", "-z", "--error-unmatch", "--", ":(literal)" + entry)
        # Exit code 1 means that Git does not track the file. Another code
        # that is not 0 means that Git cannot tell.
        if result.returncode not in (0, 1):
            raise failure("Git cannot list the tracked files", result)
        # For a tracked directory, Git gives the files in it. The first path
        # of the list shows which of the two it is.
        found = result.stdout.split(b"\0")[0]
        return found if result.returncode == 0 and b"/" not in found[len(prefix) :] else None

    new_path = lookup(name)
    if new_path is None:
        # On a file system that ignores the case of a file name, ``name``
        # can be another spelling of the entry of ``folder`` that the file
        # system opens, and Git can track that entry under a name with other
        # capitalization. The Git commands below need the name that Git
        # has. Without the list of the entries, no other name is tried.
        try:
            entries = set(os.listdir(folder))
            own = os.lstat(path)
        except OSError:
            entries, own = set(), None

        def same_file(other: str) -> bool:
            # A symbolic link to the file is not the file, so os.lstat and
            # not os.path.samefile.
            try:
                return own is not None and os.path.samestat(own, os.lstat(os.path.join(folder, other)))
            except OSError:
                return False

        def entry_of(spelling: str) -> str | None:
            """Return the entry of ``folder`` that the file system opens for
            ``spelling`` when that entry is the file. None means that it is
            not the file, or that the entry is not certain."""
            if spelling in entries:
                return spelling if same_file(spelling) else None
            if not same_file(spelling):
                return None
            links = [entry for entry in entries if same_file(entry)]
            if len(links) == 1:
                return links[0]
            # Of several hard links to the file, the file system opens the
            # one whose name differs from ``spelling`` only in case.
            for fold in (str.lower, str.casefold):
                matches = [link for link in links if fold(link) == fold(spelling)]
                if len(matches) == 1:
                    return matches[0]
            return None

        disk = entry_of(name)
        if disk is not None:
            # The pattern "*" finds the tracked files in ``folder``, and none
            # in its subdirectories.
            tracked = git("ls-files", "-z", "--", ":(glob)*")
            if tracked.returncode != 0:
                raise failure("Git cannot list the tracked files", tracked)
            # The list has a name once for each stage of a merge.
            names = {decode(other) for other in tracked.stdout.split(b"\0") if other}
            # When Git does not track ``disk``, it can track a name that is
            # not in ``folder`` and that the file system opens as ``disk``.
            # With more than one, the file is not certain.
            others = (
                [disk]
                if disk in names
                else [other for other in names if other not in entries and entry_of(other) == disk]
            )
            if len(others) == 1:
                name, new_path = others[0], lookup(others[0])
    if git("rev-parse", "--verify", "--quiet", "HEAD").returncode != 0 or new_path is None:
        return None
    # ``base`` is what ``git diff`` compares the file with. ``source`` is
    # the same file of ``HEAD`` as arguments for ``git cat-file``.
    base, source = "HEAD", ["HEAD:./" + name]
    # ``git ls-tree`` reads only the list of files of ``HEAD``, not the text
    # of the file. It gives no output when ``HEAD`` has no such file.
    listed = git("ls-tree", "-z", "HEAD", "--", ":(literal)" + name)
    if listed.returncode != 0:
        raise failure("Git cannot list the files of HEAD", listed)
    # A line of the list has the mode, the type, and the ID of the file,
    # then a tab and the path.
    fields = listed.stdout.split(b"\t")[0].split(b" ")
    old_id = fields[-1]
    if fields[1:2] != [b"blob"]:
        # Each line of a file that ``HEAD`` does not have is new. So the
        # comparison is with the file at the old path, when the index has a
        # move to this path. The index has the move also after a large edit
        # in the work tree. The list of moves has three parts for each move:
        # a line of facts, whose third word is the ID of the old file, then
        # the old path, then the new path from the top of the work tree.
        moves = diff("--cached", "--raw", "--no-abbrev", "-z", "--diff-filter=R", "HEAD").split(b"\0")
        for facts, new in zip(moves[0::3], moves[2::3]):
            if new == new_path:
                old_id = facts.split()[2]
                base = old_id.decode("ascii")
                # The attributes of the new path apply to the old text,
                # because the comparison is with the file at the new path.
                source = ["--path=" + decode(new_path), base]
                break
        else:
            return None
    hunk = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)

    def groups(output: bytes) -> list[tuple[int, int, int, int]]:
        """Return the groups of changed lines in the output of ``git diff
        -U0``: the first line and the number of lines in the old text, then
        in the new text. With 0 lines, the first line is the line before the
        group."""
        return [
            (int(old), int(old_count or 1), int(new), int(new_count or 1))
            for old, old_count, new, new_count in hunk.findall(output)
        ]

    hunks = diff("-U0", base, "--", ":(literal)" + name)

    def attributes() -> dict[bytes, bytes]:
        """Return the attributes of the file that are set, unset, or have a
        value, with their values."""
        # With a list of attributes, ``git check-attr`` gives "unspecified"
        # and "unset" also for a filter with that name. With --all, it gives
        # only the attributes that are set, unset, or have a value.
        result = git("check-attr", "-z", "--all", "--", name)
        if result.returncode != 0:
            raise failure("Git cannot give the attributes of the file", result)
        fields = result.stdout.split(b"\0")
        return dict(zip(fields[1::3], fields[2::3]))

    # ``changes`` are the groups of changed lines in the new text of a
    # comparison, and ``lines_of_file()`` gives the line numbers of the file
    # for those of the new text. Without the second comparison below, the
    # new text is the file.
    changes = groups(hunks)
    file_groups: list[tuple[int, int, int, int]] = []
    # ``hunks`` has the changed lines of the file in ``HEAD``, so the search
    # in it finds a carriage return that is a line end only there.
    carriage_return = re.search(r"\r(?!\n)", text) or re.search(rb"\r(?!\n)", hunks)
    given = attributes() if changes else {}
    # A filter or an encoding can make Git store another text than the text
    # of the file, with other line numbers.
    if changes and (carriage_return or given.keys() & {b"filter", b"working-tree-encoding"}):
        # The line numbers above are those of the stored text, in lines that
        # end with a line feed. So the second comparison is between two texts
        # that a checkout writes: ``old`` for the file in ``HEAD``, and
        # ``checkout`` for the file as Git stores it now. Git gives
        # ``checkout`` from a temporary object store, so it writes no object
        # to the repository. A line of the file that a checkout writes in
        # another way, for example with no space at its end, is then not a
        # change. The third comparison, of ``checkout`` and the file, gives
        # the line numbers of the file. ``git hash-object`` reads the path
        # from ``folder``, and ``git cat-file`` reads it from the top of the
        # work tree.
        file = text.encode("utf-8")
        # A checkout stops with an error when a required filter has no
        # smudge command. When the filter is not required, ``git cat-file``
        # gives the text that a checkout writes with no smudge command.
        driver = decode(given.get(b"filter", b""))
        smudges = bool(driver) and any(
            git("config", "--get", f"filter.{driver}.{key}").stdout.strip() for key in ("smudge", "process")
        )
        options = ["-c", f"filter.{driver}.required=false"] if driver and not smudges else []
        # Git LFS also reads a pointer file with CRLF line ends, or with no
        # line feed at the end.
        pointer = re.compile(
            rb"version https://git-lfs\.github\.com/spec/v1\r?\n"
            rb"(?:ext-\d-\S+ sha256:[0-9a-f]{64}\r?\n)*oid sha256:[0-9a-f]{64}\r?\nsize \d+(?:\r?\n)?"
        )

        def lfs_text(raw: bytes) -> bytes:
            """Return the text for ``raw`` from ``git cat-file``. Git LFS
            gives its pointer file in place of the text when
            GIT_LFS_SKIP_SMUDGE or a setting skips its smudge step, as
            ``git lfs install --skip-smudge`` does. When the file in the
            work tree is a pointer file too, the pointer file is the text,
            and Git LFS does not need the object. For a filter driver other
            than ``lfs``, ``raw`` is the text. Otherwise
            ``git lfs smudge`` with no option and GIT_LFS_SKIP_SMUDGE=0
            gives the text, unless lfs.fetchinclude or lfs.fetchexclude
            leaves out the path from the top of the work tree. Then it gives
            the pointer file, as a checkout does. Without a smudge command,
            Git LFS is not set up, and the pointer file is the text."""
            if driver != "lfs" or not smudges or not pointer.fullmatch(raw) or pointer.fullmatch(file):
                return raw
            result = git("lfs", "smudge", "--", decode(new_path), data=raw, extra={"GIT_LFS_SKIP_SMUDGE": "0"})
            if result.returncode != 0:
                raise failure("Git LFS cannot give the text of the file", result)
            return result.stdout

        old = git(*options, "cat-file", "--filters", *source)
        if old.returncode != 0:
            raise failure("Git cannot give the text of the file in HEAD", old)
        old_text = lfs_text(old.stdout)
        objects = git("rev-parse", "--git-path", "objects")
        if objects.returncode != 0:
            raise failure("Git cannot give its object directory", objects)
        with tempfile.TemporaryDirectory() as directory:
            store = os.path.join(directory, "objects")
            os.mkdir(store)
            alternates = (
                [env["GIT_ALTERNATE_OBJECT_DIRECTORIES"]] if env.get("GIT_ALTERNATE_OBJECT_DIRECTORIES") else []
            )
            repository = os.path.join(folder, decode(objects.stdout.rstrip(b"\n")))
            if os.pathsep in repository:
                # Git splits the list at each os.pathsep, except in a path in
                # double quotes with C escapes.
                repository = '"' + repository.replace("\\", "\\\\").replace('"', '\\"') + '"'
            extra = {
                "GIT_OBJECT_DIRECTORY": store,
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.pathsep.join([repository, *alternates]),
            }
            stored = git("hash-object", "-w", "--stdin", "--path=" + name, data=file, extra=extra)
            if stored.returncode != 0:
                raise failure("Git cannot store the text of the file", stored)
            stored_id = stored.stdout.strip()
            checkout = git(
                *options, "cat-file", "--filters", "--path=" + decode(new_path), decode(stored_id), extra=extra
            )
            if checkout.returncode != 0:
                raise failure("Git cannot give the text of the file", checkout)
            # With the attribute ``ident``, a checkout writes "$Id: ", the ID
            # of the stored text, and " $" for "$Id$". So in ``new_text``,
            # the ID of the new text becomes the ID of the old text.
            new_text = lfs_text(checkout.stdout).replace(b"$Id: " + stored_id + b" $", b"$Id: " + old_id + b" $")

            def compare(first: bytes, second: bytes, *options: str) -> list[tuple[int, int, int, int]]:
                with open(os.path.join(directory, "new"), "wb") as target:
                    target.write(second)
                return groups(diff("--no-index", "-U0", *options, "--", "-", "new", data=first, outside=directory))

            # Git counts lines by line feeds, and ``reflow`` also by a
            # carriage return with no line feed after it. For the changes,
            # each such carriage return becomes "\r\r\n", so that Git counts
            # the same lines, and a changed line end is a change. The third
            # comparison only pairs the lines of the two texts, so there each
            # line end is a line feed, spaces at a line end do not count, and
            # a run of spaces matches a run of another length. A line with no
            # indentation does not match an indented copy. With the attribute
            # ``ident``, each ID that a checkout writes in "$Id: ... $" becomes
            # the ID of the old text, because the file can have the ID from
            # another checkout. Without it, such text is text of the file.
            def kept(raw: bytes) -> bytes:
                return re.sub(rb"\r(?!\n)", b"\r\r\n", raw)

            written_id = re.compile(rb"\$Id: [0-9a-f]{%d} \$" % len(old_id))
            ident = given.get(b"ident") == b"set"

            def plain(raw: bytes) -> bytes:
                raw = re.sub(rb"\r\n?", b"\n", raw)
                return written_id.sub(b"$Id: " + old_id + b" $", raw) if ident else raw

            changes = compare(kept(old_text), kept(new_text))
            if changes and new_text != file:
                file_groups = compare(plain(new_text), plain(file), "--ignore-space-change")

    def lines_of_file(line: int) -> tuple[int, int]:
        """Return the first and the last line of the file for ``line`` of the
        new text. When the file has no such line, the first line is the line
        after it, and the last line is the line before it."""
        shift = 0
        for old_line, old_count, new_line, new_count in file_groups:
            if old_count and old_line <= line < old_line + old_count:
                # Git does not tell which lines of a group pair. When the
                # group has as many lines of the file as of the new text, the
                # lines pair in their order. That is correct for a filter that
                # changes text in lines and keeps their order. In another
                # group, ``line`` can pair with any line of the file in the
                # group.
                if old_count == new_count:
                    paired = new_line + line - old_line
                    return paired, paired
                return (new_line, new_line + new_count - 1) if new_count else (new_line + 1, new_line)
            old_end = old_line + old_count - 1 if old_count else old_line
            if old_end >= line:
                break
            shift = (new_line + new_count - 1 if new_count else new_line) - old_end
        return line + shift, line + shift

    ranges: Ranges = []

    def add(first: int, last: int) -> None:
        if first > last:
            # The block changed only if it contains both of these lines.
            ranges.append((last, last + 1, True))
        elif ranges and not ranges[-1][2] and ranges[-1][0] <= first <= ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], last), False)
        else:
            ranges.append((first, last, False))

    # The file can have lines that are not in the new text, for example lines
    # that a filter removes when Git stores the file. A change next to such
    # lines does not make them changed lines, so each changed line counts
    # alone, and lines removed next to such lines count as removed before
    # them and after them.
    for _, _, start, count in changes:
        for line in range(start, start + count):
            add(*lines_of_file(line))
        if not count:
            before, after = lines_of_file(start)[1], lines_of_file(start + 1)[0]
            if before < after:
                add(before + 1, before)
                if after - 1 > before:
                    add(after, after - 1)
            else:
                add(after, before)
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
        help="file to reflow in place",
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
    parser.add_argument(
        "--align-tables",
        action="store_true",
        help="accepted and ignored: tables are aligned without it",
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

    failed = False
    would_change = False
    for name in args.files:
        try:
            with open(name, "rb") as source:
                data = source.read()
            text = data.decode("utf-8")
            selection = changed_ranges(name, text) if args.changed else args.lines
        except (OSError, UnicodeDecodeError, GitError) as error:
            print(f"reflow: {name}: {error}", file=sys.stderr)
            failed = True
            continue

        new = reflow(text, args.width, args.table_max_width, selection)
        if new == text:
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
