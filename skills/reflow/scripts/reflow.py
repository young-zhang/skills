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
import unicodedata
from collections.abc import Callable, Container, Hashable, Iterable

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
# The start of a list item at a given index: its indent, its marker, and
# the spaces and tabs after the marker. See item_columns().
ITEM_START_RE = re.compile(r"([ \t]*)([-*+]|[0-9]{1,9}[.)])([ \t]*)")
# A character that is not a space or a tab.
NOT_BLANK_RE = re.compile(r"[^ \t]")
# Spaces, tabs, and quote markers at the start of a line, and a list marker
# with a space or a tab after it. See line_start_end().
QUOTE_START_RE = re.compile(r"[ \t>]*")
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
# The start of a comment, a start tag, or an end tag in HTML. Group 1 is
# the name of a start tag, and group 2 the name of an end tag. A browser ends
# a name at a space, a tab, a line end, "/", or ">". A start tag goes on over
# quoted attribute values, which can hold "<" and ">". A comment holds no
# tags, and it ends at the first "-->" after its start (comment_ends()).
# After the name of an end tag comes ">" or a character that ends the name,
# so the regex does not try each shorter part of a long name with no ">".
HTML_TOKEN_RE = re.compile(
    r"""<!--|<([A-Za-z][^\t\n\f\r />]*)(?:"[^"]*"|'[^']*'|[^<>"'])*>?|</([A-Za-z][^\t\n\f\r />]*)(?:[\t\n\f\r /][^<>]*)?>""",
    re.S,
)
COMMENT_START_RE = re.compile("<!--")
COMMENT_END_RE = re.compile("-->")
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


def html_block_patterns(names: str, space: str, unquoted: str, end: str) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """Return the patterns of a line that starts an HTML block that a blank
    line ends, for one parser: a tag from ``names`` (type 6 in CommonMark),
    and a whole open or closing tag with only ``end`` characters after it on
    the line (type 7). A tag name has only ASCII letters, digits, and
    hyphens, so "<a_b>" starts no block. ``space`` matches one white space
    character in a tag, and ``unquoted`` one character of an attribute
    value without quotes."""
    attribute = rf"""{space}+[A-Za-z_:][A-Za-z0-9_.:-]*(?:{space}*={space}*(?:{unquoted}+|'[^']*'|"[^"]*"))?"""
    tag = rf"<[A-Za-z][A-Za-z0-9-]*(?:{attribute})*{space}*/?>|</[A-Za-z][A-Za-z0-9-]*{space}*>"
    # Without the ASCII flag, re.I also matches the dotless "i" to "i".
    return re.compile(rf"</?(?a:{names})(?={space}|/?>|$)", re.I), re.compile(rf"(?:{tag}){end}*$")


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
    both = (md6.match(s) or (closed_both and md7.match(s))) and (gh6.match(s) or (closed_both and gh7.match(s)))
    one = md6.match(s) or gh6.match(s) or (not open_both and (md7.match(s) or gh7.match(s)))
    return bool(both), bool(one)


# One character of the alt text of an image. markdown-it reads the alt text
# to the "]" that balances the "[" of the image, so a character is a
# backslash escape, a character other than a bracket, or a pair of brackets
# around alt text, up to 32 deep. ALT_WORD_CHARACTER also is no backtick and
# no "<" (see WORD_RE).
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
# One word: characters other than a space or a tab. A code span, a wikilink,
# the start of an image up to the end of its alt text with no backtick or
# "<", a link destination in angle brackets, an inline link or image from
# its destination to the end of a title with no backtick and no "<", a
# "code" or a "pre" element in HTML, and an HTML tag count as one character
# even when they contain spaces. Every other space character, such as a
# non-breaking space, is part of a word, so the text keeps it. A backtick
# can open a code span and a "<" an HTML tag, so a link title or an alt text
# with one is not one character; ``link_titles`` and ``image_alts`` find a
# change in such a text.
WORD_RE = re.compile(
    r"""(?:(?<![`\\])(`+)(?!`).+?(?<!`)\1(?!`)|!?\[\[[^\[\]]+\]\]|!\[""" + ALT_WORD_CHARACTER + r"""*(?=\])"""
    r"""|\]\([ \t]*(?:<[^<>`]*>|[^ \t<`\]]+)[ \t]+(?:"[^"`<]*"|'[^'`<]*'|\([^()`<]*\))[ \t]*\)"""
    r"""|\]\(<[^<>]*>|""" + RAW_CODE_RE.pattern + r"""|</?[A-Za-z](?:"[^"]*"|'[^']*'|[^<>"'])*>|[^ \t])+"""
)
# A code span, and an HTML tag with its quoted attribute values. Both can
# cross a line end. A backtick after a backslash does not open a code span.
CODE_SPAN_RE = re.compile(r"(?<![`\\])(`+)(?!`).+?(?<!`)\1(?!`)", re.S)
TAG_RE = re.compile(r"""</?[A-Za-z](?:("[^"]*"|'[^']*')|[^<>"'])*>""")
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
# The alt text of an image, in group 1: the text in the brackets of
# "![alt](src)" or "![alt][ref]", with brackets in balanced pairs (see
# ALT_CHARACTER). markdown-it puts each space and each line end of it in
# the alt attribute of the image.
IMAGE_ALT_RE = re.compile(r"""!\[(""" + ALT_CHARACTER + r"""*)\]""", re.S)
# A character that starts a token in an alt text that markdown-it reads and
# IMAGE_ALT_RE does not: a code span, an HTML tag or an autolink, or the
# destination of a link (see image_alts()).
ALT_TOKEN_RE = re.compile(r"[`<]|\]\(")
# A code span, an HTML tag, or the destination and the title of a link.
# Of two that overlap, markdown-it reads the one that starts first.
INLINE_RE = re.compile("|".join((CODE_SPAN_RE.pattern, TAG_RE.pattern, LINK_TITLE_RE.pattern)), re.S)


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

    That is so in three cases:

    - A code span crosses a line end that has a space or a tab next to it.
      Those spaces are text of the code span. Indent of ``indent`` columns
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
    """
    text = "\n".join(parts)
    taken = {0, indent} | {column for column in outer if column < indent}
    for span in CODE_SPAN_RE.finditer(text):
        # Each line end, with the spaces and tabs after it. The spaces and
        # tabs in front of it are those that the line end above did not
        # take. A search for "[ \t]*\n" would start again at each space of a
        # long run of spaces, which takes quadratic time.
        body, end = span.group(0), 0
        for line_end in LINE_END_RE.finditer(body):
            start = line_end.start()
            if (start > end and body[start - 1] in " \t") or len(line_end.group(1).expandtabs(4)) not in taken:
                return True
            end = line_end.end()
    if any(
        "\n" in tag.group(0) and "\n" in "".join(re.findall(r""""[^"]*"|'[^']*'""", tag.group(0)))
        for tag in TAG_RE.finditer(text)
    ):
        return True
    rest = TAG_RE.sub("", CODE_SPAN_RE.sub("", text))
    return bool(re.search(r"""(?<!\\)`|</?[A-Za-z]|["']\s*/?>""", rest))


def link_titles(lines: list[str]) -> list[str]:
    """Return the text of each link title in ``lines``.

    Each space and each line end in a title is text of the title. The
    indent of a line is not.
    """
    text = "\n".join(line.lstrip(" \t") for line in lines)
    return [title.group(1) for title in LINK_TITLE_RE.finditer(text)]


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


def image_alts(lines: list[str]) -> list[str]:
    """Return the alt text of each image in ``lines`` (see image_alt_spans()).

    Each space and each line end in an alt text is text of it. The indent
    of a line is not.
    """
    text = "\n".join(line.lstrip(" \t") for line in lines)
    return [text[start:end] for start, end in image_alt_spans(text)]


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


def inside_spans(lines: list[str]) -> set[int]:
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
    # a list item.
    texts = [without_quote_markers(line) if line.lstrip(" \t").startswith(">") else None for line in lines]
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
    readings = [
        (above, through, strict)
        for above in ([texts] if openers == texts else [texts, openers])
        for through, strict in ((False, False), (True, False), (False, True), (True, True))
    ]
    for above_texts, through_lazy_lines, strict in readings:
        bounds: list[int] = []
        quoted_above: str | None = None  # the text of the quote line above
        for k, line in enumerate(lines):
            quoted = texts[k]
            opens = quoted_above is not None and not (
                fence_marker(quoted_above) or is_heading_line(quoted_above.strip(" \t"), strict)
            )
            if ends_paragraph(line, strict) and not (
                opens and quoted is not None and not ends_paragraph(quoted, strict)
            ):
                bounds.append(k)
            lazy = quoted is None and bool((quoted_above or "").strip(" \t")) and not ends_paragraph(line, strict)
            quoted_above = quoted_above if through_lazy_lines and opens and lazy else above_texts[k]
        regions.update(zip([0] + bounds, bounds + [len(lines)]))
    for start, end in regions:
        if end - start < 2:
            continue
        # markdown-it reads the text of a quote without the ">" markers. A
        # line with a ">" can also be text of a paragraph, so the spans of
        # both readings count.
        bare = [line if quoted is None else quoted for line, quoted in zip(lines[start:end], texts[start:end])]
        for part in (lines[start:end], bare) if bare != lines[start:end] else (bare,):
            text = "\n".join(part)
            starts = [0]  # the offset in ``text`` of each line
            for line in part[:-1]:
                starts.append(starts[-1] + len(line) + 1)
            spans = [match.span() for match in INLINE_RE.finditer(text)]
            for first, last in spans + raw_code_spans(text) + image_alt_spans(text):
                above = bisect.bisect_right(starts, first) - 1
                below = bisect.bisect_right(starts, last - 1) - 1
                inside.update(range(start + above + 1, start + below + 1))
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


class LineFinder:
    """Finds the next line of ``lines`` that passes a test.

    A text can hold many regions with no closing line, and the script looks
    for the end of each one: each search reads to the end of the text. So
    the finder keeps, for each test, the last range of lines that it read
    and the lines in it that pass the test. A search from a line in that
    range reads no line again. Searches from lines in order then read each
    line once for each test.

    Many regions can also end at the same line, and the script reads the
    HTML in each one (see open_element_end()). So the finder also keeps the
    results of open_element() for ``lines``.
    """

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self.read: dict[Hashable, tuple[int, int, list[int]]] = {}
        self.text = ""
        self.starts: list[int] = []
        self.elements: dict[tuple[int, int, str], str] = {}
        self.comment_ends: dict[int, int] = {}

    def open_element(self, i: int, j: int) -> str:
        """Return the result of open_element() for the HTML in
        ``lines[i:j]``, or in ``lines[i]`` when ``j`` is not past ``i``.
        """
        if not self.starts:
            self.text = "\n".join(self.lines)
            self.comment_ends = comment_ends(self.text)
            self.starts = [0]
            for line in self.lines:
                self.starts.append(self.starts[-1] + len(line) + 1)
        end = self.starts[max(i + 1, j)] - 1
        return open_element(self.text, self.starts[i], end, self.elements, self.comment_ends)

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
    lines: list[str], i: int, base: int, first: str | None = None, finder: LineFinder | None = None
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
    """
    line = lines[i] if first is None else first
    fence = fence_marker(line)
    if fence:
        return fence_end(lines, i, fence, base, finder)
    s = line.strip(" \t")
    tag = RAW_TAG_RE.match(s)
    start = RAW_START_RE.match(s)
    closing = RAW_ENDS.get(start.group(1) if start else "", ">")

    def closes(text: str) -> bool:
        return bool(RAW_TAG_END_RE.search(text)) if tag else closing in text

    def left(text: str) -> bool:
        return bool(base and text.strip(" \t")) and indent_columns(text) < base

    if closes(line):
        return i + 1
    finder = finder or LineFinder(lines)
    j = finder.next(("raw", None if tag else closing, base), lambda text: left(text) or closes(text), i + 1)
    return j if j == len(lines) or left(lines[j]) else j + 1


def comment_ends(text: str) -> dict[int, int]:
    """Map the offset of each "<!--" in ``text`` to the offset of the first
    "-->" that starts after it, or to -1 when no "-->" does. In "<!--->",
    the comment does not end. One pass over the offsets of both gives all
    the ends.
    """
    arrows = [match.start() for match in COMMENT_END_RE.finditer(text)]
    ends = {}
    k = 0
    for match in COMMENT_START_RE.finditer(text):
        while k < len(arrows) and arrows[k] < match.end():
            k += 1
        ends[match.start()] = arrows[k] if k < len(arrows) else -1
    return ends


def open_element(
    text: str,
    pos: int,
    endpos: int,
    memo: dict[tuple[int, int, str], str] | None = None,
    ends: dict[int, int] | None = None,
) -> str:
    """Return the name of the pre, script, style, or textarea element that
    is open at the end of the HTML in ``text[pos:endpos]``, or "".

    The first start tag of such an element opens it, and its end tag closes
    it. The tags between them do not count. A comment holds no tags. It
    ends after the first "-->" that starts after its "<!--", or at
    ``endpos``. ``ends`` is comment_ends() of ``text``, or None. With it, a
    scan finds the end of a comment without reading the comment.

    ``memo`` holds the results of earlier calls with the same ``text``, or
    is None. A scan reads a token from an offset, and goes on from the end
    of the token. The tokens from an offset are the same in each scan with
    the same ``endpos``. So two such scans with the same element open at
    the offset give the same result. The key is the offset, ``endpos``, and
    the name of the element open there. A scan stops at the first key that
    is in ``memo``, before it reads the token there. Scans of many regions
    that end at the same line then read each token about once.
    """
    memo = {} if memo is None else memo
    ends = comment_ends(text) if ends is None else ends
    name = ""
    passed: list[tuple[int, int, str]] = []
    offset = pos
    while True:
        key = (offset, endpos, name)
        if key in memo:
            name = memo[key]
            break
        passed.append(key)
        token = HTML_TOKEN_RE.search(text, offset, endpos)
        if not token:
            break
        start, end = token.group(1), token.group(2)
        offset = token.end()
        if token.group() == "<!--":
            arrow = ends[token.start()]
            offset = arrow + 3 if arrow >= 0 and arrow + 3 <= endpos else endpos
        elif start and not name and start.lower() in RAW_ELEMENTS:
            name = start.lower()
        elif end and end.lower() == name:
            name = ""
    for key in passed:
        memo[key] = name
    return name


def open_element_end(
    lines: list[str],
    i: int,
    j: int,
    first: str | None = None,
    code: Container[int] = (),
    finder: LineFinder | None = None,
) -> int:
    """Return the end of the lines that stay as they are below the HTML in
    ``lines[i:j]``: a region of starts_raw_region(), or the lines of an
    HTML block. ``first`` is as in raw_region_end(). ``code`` holds the
    indexes of the lines in ``lines[i:j]`` that hold code and no HTML, such
    as the lines of a fenced code block.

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
    if finder and first is None and not code:
        name = finder.open_element(i, j)
    else:
        markup = "\n".join([head] + [lines[k] for k in range(i + 1, j) if k not in code])
        name = open_element(markup, 0, len(markup))
    if not name:
        return j
    end_tag = re.compile("</" + name + r"(?=[\t\n\f\r />])[^<>]*>", re.I | re.A)
    k = (finder or LineFinder(lines)).next(("element", name), end_tag.search, j)
    return min(k + 1, n)


def first_list_line(lines: list[str]) -> int:
    """Return the index of the first line that can start a list item, or
    ``len(lines)``.

    The script can keep a list item line in a block that it does not read
    line by line, and then it does not know the item. So only above this
    line is the text column of the block that holds a line sure to be 0.
    """
    return next((k for k, line in enumerate(lines) if LIST_RE.match(line) or MARKER_RE.match(line)), len(lines))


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
    code: set[int] = set()
    j = i + 1
    while j < n and lines[j].strip(" \t") and indent_columns(lines[j]) >= base:
        indented = indent_columns(lines[j]) >= 4 and j <= first_item
        if both:
            j += 1
        elif indented:
            # Paragraph text, or indented code below a block.
            j += 1
        elif starts_raw_region(lines[j]):
            end = raw_region_end(lines, j, base, None, finder)
            unsure = unsure or (other and any(not lines[k].strip(" \t") for k in range(j, end)))
            # A fenced code block holds code, with no HTML, unless a parser
            # reads it as text of an HTML block that starts above. A
            # non-breaking space in front of a fence makes it paragraph text
            # for both parsers.
            fence = lines[j].lstrip(" \t")
            if not other and fence[:1] in "`~" and fence_marker(fence):
                code.update(range(j, end))
            j, above_text = end, False
        else:
            kind = line_kind(lines, j, width)
            if kind == "html":
                starts = html_block_starts(lines[j].lstrip(" \t"), above_text, False)[1]
                other = other or starts
            else:
                starts = kind not in ("text", "shell", "definition", "meta")
            tabled = tabled or kind == "table" or is_delimiter_row(lines[j], base)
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
    HTML block. Every other line is a row, with or without a ``|``.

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
    if end is None or end != first:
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
    reads such a line as another block. So the paragraph and the lines below
    it stay as they are, up to the next blank line. ``base`` is the first
    column of the list item that holds the paragraph, or 0. It is None when
    the script cannot tell that block.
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
    no earlier break helps, the line stays as it is, and ``wrap_block``
    rejects the result.
    """
    words: list[tuple[int, str]] = []  # spaces before the word, the word
    position = 0
    for match in WORD_RE.finditer(text):
        words.append((match.start() - position, match.group(0)))
        position = match.end()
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
            for earlier in range(start - 1, above, -1):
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
    parts: list[str], first: str, rest: str, width: int, below: list[str], container: int, outer: Iterable[int] = ()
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
    or when they change the text of a link title, the alt text of an image,
    or the text of a "code" or a "pre" element in HTML (see ``link_titles``,
    ``image_alts``, and ``raw_code_texts``); the caller then keeps the
    source lines. ``below`` holds the
    source line under the block, if there is one: a wrapped last line must
    not become the header row of a table whose delimiter row is that line.
    ``container`` is the first column of the list item that holds the
    block, or 0. ``outer`` holds the first columns of the list items that
    are open (see ``keeps_line_ends``).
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
    if link_titles([out[0][len(first) :]] + out[1:]) != link_titles(parts):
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
    quote_depth: int = 0,
    open_at_end: list[bool | None] | None = None,
    paragraph_at_end: list[int] | None = None,
) -> list[tuple[str, int]]:
    """Reflow ``lines`` and return (text, source index) pairs.

    The source index of an unchanged line is its own index. The lines of a
    rewritten block carry the index of the first source line of the block,
    and the last one carries the index of its last source line. The caller
    uses the index to give each output line the line ending of its source.

    ``selected(i, j)`` says whether the block in ``lines[i:j]`` may be
    rewritten; None allows every block. ``quote_depth`` is the number of
    block quotes that hold the lines. Frontmatter exists only at depth 0.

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
    """
    out: list[tuple[str, int]] = []
    n = len(lines)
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
    spanned = inside_spans(lines)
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
        stays = i < frozen or j > markdown_it_only or i in spanned or opens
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
        open quote directly in it when such a line starts with two quote
        markers with only spaces or tabs between them. It can hold an open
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
                    has_nest = has_nest or bool(re.match(r"[ \t]*>[ \t]*>", start))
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
    # on the last line, and lazy text of such a paragraph directly below
    # them, as a line of plain text with 4 columns of indent or a line of
    # "=" or "--" (see is_lazy_rule).
    open_paragraph_end = -1
    # The first column of the block that holds that paragraph. A line at or
    # right of it is in that block, where a line of "=" is a setext
    # underline and no lazy text. A paragraph in a quote holds no line with
    # no quote marker, so then no column counts (sys.maxsize).
    open_paragraph_column = sys.maxsize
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

        if kind == "blank":
            # A list item can start with at most one blank line, and the
            # first line of an item with no text counts as one. So a blank
            # line directly below such an item ends it.
            if below_empty and items:
                items.pop()
            keep(i, i + 1)
            lazy = text_above = below_empty = table_above = False
            known = True
            i += 1
            continue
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
        # block is not known.
        if text_above:
            holder = text_in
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
                quote_lines_end = i + 1
                if i >= quote_code_end:
                    column = list_content if list_content is not None else 0
                    quote_code_end = lazy_region_end(lines, i, column, finder, indents(), None, region_ends())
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
            # paragraph is open at its end. A ">" that markdown-it reads as a
            # line of the quote above can start a paragraph in that quote.
            if j == n:
                closed_at_end = (
                    is_code
                    and known
                    and not (lazy or text_above or table_above or quote_below)
                    and i != open_paragraph_end
                    and i < min(first_item, markdown_it_only)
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
                    quote_lines_end = j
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
            if is_lazy_rule:
                if not below_open:
                    open_paragraph_column = text_in
                open_paragraph_end = i + 1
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
                # item: the block has no closing line.
                j = i + 1
                in_paragraph = True
                while j < n:
                    text = lines[j].strip(" \t")
                    line_indent = indent_columns(lines[j])
                    base = item_column if line_indent >= item_column else 0
                    indented = line_indent >= 4 and j <= first_item
                    if text and not in_paragraph and line_indent < item_column:
                        j = n
                    elif text.endswith("$$"):
                        break
                    elif starts_raw_region(lines[j]) and not indented:
                        end = raw_region_end(lines, j, base, None, finder)
                        open_end = max(open_end, open_element_end(lines, j, end, finder=finder))
                        j = end
                        in_paragraph = False
                    else:
                        in_paragraph = bool(text)
                        j += 1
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
                i = j
                continue
            # No closing "$$": the line is prose. It is handled below.

        if kind == "html":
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
                known = False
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
                j, open_end = html_block_end(
                    lines, i, line.lstrip(" \t"), item_column, width, open_both, closed_both, first_item, finder
                )
                frozen = max(frozen, open_end)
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
                both = html_block_starts(line.lstrip(" \t"), open_both, closed_both)[0]
                lazy = lazy or not (ended or both)
                closed_at_end = both and j == n
            keep(i, j)
            text_above = False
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
            head = inner[:1] if not opener and ALERT_RE.match(inner[0].rstrip()) else []
            source = ["x\\"] + inner[1:] if head else opener + inner
            inner_width = max(width - len(lead) - 2, 1)
            # The text of a quote is reflowed as a document of its own, one
            # call for each level of quotes. Below MAX_QUOTE_DEPTH levels the
            # text stays as it is, so the run time stays linear and the calls
            # stay within the recursion limit of Python.
            inner_end: list[bool | None] = []
            inner_start: list[int] = []
            if quote_depth < MAX_QUOTE_DEPTH:
                body = reflow_lines(
                    source,
                    inner_width,
                    table_max_width,
                    quote_depth=quote_depth + 1,
                    open_at_end=inner_end,
                    paragraph_at_end=inner_start,
                )
            else:
                body = [(text, k) for k, text in enumerate(source)]
            texts = [text for text, _ in body[len(opener) :]]
            if head and texts[:1] == source[:1]:
                texts[0] = head[0]
            new = [lead + ">" if text == "" else lead + "> " + text for text in texts]
            if head and texts[:1] != head:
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
            if first_same and holds_above[i - 1]:
                below_quote_line = in_code = blank = False
                for inner_line in inner:
                    if not inner_line.strip(" \t"):
                        below_quote_line = False
                        blank = True
                        continue
                    if inner_line[:1] not in ("", " ", "\t", ">") and starts_block_below_text(inner_line):
                        below_quote_line = in_code = False
                        break
                    if indent_columns(inner_line) < 4 and inner_line.lstrip(" \t")[:1] == ">":
                        if not nests_above[i - 1] and inner_line[:1] == ">":
                            below_quote_line = in_code = False
                            break
                        below_quote_line = True
                        in_code = False
                    elif not lazy_text(inner_line):
                        first_same = False
                        break
                    else:
                        in_code = indent_columns(inner_line) >= 4 and (in_code or blank)
                    blank = False
                first_same = first_same and not below_quote_line and not (in_code and items_above[i - 1])
            closed = (not goes_on or first_same) and (expanded or not tabs) and not brackets and inner_end == [False]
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
            open_paragraph_column = sys.maxsize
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
            j = i + 2 if table else i + 1
            while (
                j < n
                and "|" in lines[j]
                and indent_columns(lines[j]) >= item_column
                and line_kind(lines, j, width) in ("table", "text", "meta")
            ):
                j += 1
            tail = j
            while (
                tail < n and indent_columns(lines[tail]) >= item_column and continues_table(lines, tail, width, False)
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
            put(i, j, format_table(lines[i:j], table_max_width) if uniform and not lazy else None)
            # The rows of a table can go on below the tail, past a line that
            # only the script reads as another block (see header_region_end()).
            if table:
                frozen = max(frozen, header_region_end(lines, i, item_column, width, False, finder))
            # Lines that are no table for either parser are paragraph text.
            # Below them, a line such as "2) second" is text too, not a list
            # item. Lazy text of a list item or a quote does not count: below
            # it, such a line starts a list. Text that goes on below paragraph
            # text in a known block (text_above) counts. An underline as the
            # last line makes the text a heading.
            markdown_it_table = any(is_markdown_it_table_start(lines, k, item_column) for k in range(i, tail))
            text_above = (
                (text_above or not lazy) and not is_underline(lines[tail - 1], holder) and not markdown_it_table
            )
            text_in = holder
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
            if not table and any(is_underline(lines[k], holder) for k in range(i + 1, tail - 1)):
                known = False
            elif not table and not markdown_it_table and not is_underline(lines[tail - 1], holder):
                open_paragraph_end, open_paragraph_column = tail, holder if holder >= 0 else 0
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
            # Both parsers end a table at a list item that starts a block
            # below paragraph text, as "- a" or "1. a", but not "2. a".
            if is_item and starts_block_below_text(line):
                table_above = False
            # A fence can open in the last list item that starts on the line,
            # as "```" in "- - ```". The text of that item starts with a space
            # or a tab when it starts with indented code.
            text = open_items(line) if is_item else ""
            if text[:1] == ">":
                quote_lines_end = i + 1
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
            item_lines = wrap_block(words, first, " " * len(prefix), width, below, column, items) if is_prose else None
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
                    open_paragraph_end = n
                    rest = text[line_start_end(text) :]
                    if (
                        rest[:1] == "["
                        and REF_DEF_RE.match(rest)
                        and definition_end([rest], 0, width, 0)[0] is not None
                    ):
                        known = False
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
        paragraph = wrap_block(lines[i:j], lead, lead, width, lines[j : j + 1], item_column, items)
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
        if lead:
            lazy = True  # an indented paragraph can be in a list item
        # Below a table, "2) second" starts a list.
        text_above = not has_markdown_it_table(lines, i, j, item_column)
        text_in = holder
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
            selection = changed_ranges(name) if args.changed else args.lines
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
