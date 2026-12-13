# /// script
# requires-python = ">=3.9"
# dependencies = ["markdown-it-py", "cmarkgfm"]
# ///
"""Tests for skills/utilities/reflow/scripts/reflow.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/reflow/test_reflow.py

uv reads the inline metadata above and installs markdown-it-py and cmarkgfm.
The corpus test and the random document test use them to compare the rendered
HTML before and after a reflow, with markdown-it-py and with cmark-gfm, the
Markdown parser of GitHub. With plain Python
(`python3 tests/reflow/test_reflow.py`) each comparison is skipped when its
package is not installed. The tests that need Git are skipped when `git` is
not on the PATH.
"""

from __future__ import annotations

import contextlib
import functools
import io
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "utilities" / "reflow" / "scripts"))

import reflow as script
from reflow import reflow

try:
    from markdown_it import MarkdownIt

    HAVE_MARKDOWN_IT = True
except ImportError:  # plain Python without the test dependency
    HAVE_MARKDOWN_IT = False

try:
    import cmarkgfm
    from cmarkgfm.cmark import Options as CmarkOptions

    HAVE_CMARKGFM = True
except ImportError:  # plain Python without the test dependency
    HAVE_CMARKGFM = False

GIT = shutil.which("git") or ""  # empty when Git is not installed

# 30 words, 149 columns. At width 80 a line holds 16 words (79 columns).
LONG = " ".join(["word"] * 30)
WRAPPED = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 14)
# 79 columns, so the next word starts the second line.
FILL = "aaaa " * 15 + "bbbb"
FILL_PULLED = ("aaaa " * 15).strip()

# Wide characters, built from code points so that this file stays ASCII.
CJK_NAME = chr(0x540D) + chr(0x79F0)  # 2 characters, 4 columns
CJK_HELLO = "".join(map(chr, (0x4F60, 0x597D, 0x4E16, 0x754C)))  # 4 characters, 8 columns
BOM = chr(0xFEFF)  # byte order mark
NBSP = chr(0xA0)  # non-breaking space
IDEOGRAPHIC_SPACE = chr(0x3000)


def words(text: str) -> list[str]:
    return text.split()


def linear_reflow(
    test: unittest.TestCase, make: Callable[[int], str], count: int, width: int | Callable[[int], int] = 80
) -> str:
    """Return the reflow of ``make(count)``, and fail when its run time does
    not grow in a linear way with the length of the text.

    ``width`` is the width, or a function that gives the width for a count,
    for a run time that can grow with the width.

    ``make(count // 2)`` gives a shorter text. The run time may grow by at
    most 1.5 times the factor by which the length grows: for a text twice
    as long, linear time takes about 2 times as long, and quadratic time 4
    times, over the limit of 3 times. 0.05 s more is allowed for short run
    times. The helper measures the processor time of this process, so other
    processes change the times less than they change the clock time. The
    times still vary, so a failed comparison is made a second time before
    the test fails. A limit in seconds would depend on the speed of the
    computer.
    """
    small, large = make(count // 2), make(count)
    small_width, large_width = (width(count // 2), width(count)) if callable(width) else (width, width)
    limit = 1.5 * len(large) / len(small)
    for _ in range(2):
        start = time.process_time()
        reflow(small, width=small_width)
        middle = time.process_time()
        result = reflow(large, width=large_width)
        end = time.process_time()
        if end - middle < limit * (middle - start) + 0.05:
            return result
    test.fail(f"{end - middle:.2f} s for {count} units, {middle - start:.2f} s for {count // 2}")


class WrapTests(unittest.TestCase):
    def test_paragraph_wraps_at_80_columns(self) -> None:
        self.assertEqual(reflow(LONG), WRAPPED)

    def test_width_argument_sets_the_column_limit(self) -> None:
        row = " ".join(["word"] * 8)
        last = " ".join(["word"] * 6)
        self.assertEqual(reflow(LONG, width=40), "\n".join([row, row, row, last]))

    def test_list_item_gets_a_hanging_indent(self) -> None:
        text = "- " + " ".join(["word"] * 20)
        expected = "- " + " ".join(["word"] * 15) + "\n  " + " ".join(["word"] * 5)
        self.assertEqual(reflow(text), expected)

    def test_task_list_box_keeps_its_first_word(self) -> None:
        # GitHub shows "[ ]", "[x]", or "[X]" at the start of the text of a
        # list item as a checkbox only when a space or a tab follows it on
        # the line, so the first word after the box stays on its line.
        word = "a" * 75
        for box, indent in (("- [ ] ", 2), ("- [x] ", 2), ("1. [X] ", 3), ("- [ ]\t", 2), ("- a\n  - [ ] ", 4)):
            with self.subTest(box=box):
                self.assertEqual(reflow(box + word + " b"), box + word + "\n" + " " * indent + "b")
        # With no text after the box on its line, the lines below stay
        # below it: "- [ ] a" would show a checkbox, and the two spaces at
        # the end of "- [ ]  " are a hard break.
        for text in ("- [ ]\n  a", "- [ ]  \n  a b"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # GitHub (cmark-gfm) marks a task as done when "[x]" is anywhere on
        # its first line, and a join of "[" and "]" would make a box.
        for text, width in (
            ("- [ ] <code>a  b</code> [x] task", 20),
            ("- [ ] <code>a  " + "b" * 61 + "</code> [x] task", 80),
            ("- [ ] a\n  [x] b", 80),
            ("- [\n  ] text", 80),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # GitHub reads the text after the box as the start of a paragraph,
        # where it can be a reference definition.
        for text, width in (
            ("- [ ] [r]: /u abc", 6),
            ("- [ ] [r]: /u\n  abc", 80),
            ("- [ ] [r\n  s]: /u abc", 8),
            # GitHub reads the text after the box as a table header, where
            # markdown-it reads the box as a cell too.
            ("- [x] | a | b |\n  | - | - |", 6),
            ("- [ ] # a\n  :-", 4),
            # A wrap would put ":-" below the first line.
            ("- [x] | a | :-", 11),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)

    def test_task_list_box_with_a_vertical_tab_or_a_form_feed_is_a_box(self) -> None:
        # GitHub (cmark-gfm) also takes a vertical tab or a form feed as a
        # space in front of the box and after it. So with no text after the
        # box on its line, the line below stays below it, and the box keeps
        # its first word. A join of "[x]" to the first line would mark the
        # task as done.
        for text in ("- \v[x]\nx", "- \f[ ]\nx", "- [x]\v\nx", "- [ ]\fa\n  [x] b"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        for text, expected in (
            ("- \v[x] a b c d e f", "- \v[x] a\n  b c\n  d e\n  f"),
            ("- [x]\va b c d e f", "- [x]\va\n  b c\n  d e\n  f"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 6), expected)

    def test_prose_lists_and_quotes_wrap_and_are_stable(self) -> None:
        for prefix in ("", "- ", "1. ", "> ", "  "):
            with self.subTest(prefix=prefix):
                result = reflow(prefix + "word " * 40)
                self.assertTrue(all(len(line) <= 80 for line in result.splitlines()))
                self.assertEqual(result.split().count("word"), 40)
                self.assertEqual(reflow(result), result)

    def test_short_lines_of_one_paragraph_are_joined(self) -> None:
        self.assertEqual(reflow("alpha\nbeta\ngamma"), "alpha beta gamma")

    def test_spaces_inside_a_line_are_kept(self) -> None:
        self.assertEqual(reflow("One.  Two.\nThree."), "One.  Two. Three.")

    def test_long_token_is_never_split(self) -> None:
        url = "https://example.com/" + "x" * 100
        self.assertIn(url, reflow("See " + url))

    def test_hard_breaks_and_reference_definitions_survive(self) -> None:
        text = "line one  \nline two\\\nline three\n\n[ref]: https://example.com\n[two]: https://example.org"
        self.assertEqual(reflow(text), text)

    def test_hard_break_after_a_tab_or_a_backslash_keeps_its_spaces(self) -> None:
        # markdown-it keeps a tab in front of the last spaces as text, and a
        # backslash takes the space or tab after it. With only two spaces,
        # "a\" above "b" has no hard break in markdown-it.
        for line in ("a\\\t  ", "a\\   ", "a\t  ", "x a \t  "):
            with self.subTest(line=line):
                self.assertEqual(reflow(line + "\nb c d", width=3), line + "\nb c\nd")
        # The line with the hard break wraps too, and keeps its spaces.
        self.assertEqual(reflow("x a\\   \nb", width=2), "x\na\\   \nb")
        # Other spaces at the end of a hard break become two spaces.
        self.assertEqual(reflow("a     \nb c d", width=3), "a  \nb c\nd")

    def test_wrapped_line_never_starts_a_block(self) -> None:
        for marker in ("-", "+", "*", ">", "1.", "2)", "#", "<dir>", "|", "$$", ":"):
            with self.subTest(marker=marker):
                text = FILL + " " + marker + " rest of the sentence goes on for a while."
                lines = reflow(text).split("\n")
                self.assertEqual(words(" ".join(lines)), words(text))
                self.assertEqual(lines[0], FILL_PULLED)
                self.assertTrue(lines[1].startswith("bbbb " + marker + " rest"))

    def test_paragraph_with_a_backtick_run_that_has_no_pair_is_unchanged(self) -> None:
        # The run can open a code span that closes in another block, so the
        # paragraph keeps its lines.
        text = FILL + " ``` rest of the sentence goes on for a while."
        self.assertEqual(reflow(text), text)

    def test_wrapped_line_never_starts_with_a_key_value_pair(self) -> None:
        text = FILL + " Example: the thing goes on and on for a while here."
        lines = reflow(text).split("\n")
        self.assertEqual(lines[0], FILL_PULLED)
        self.assertTrue(lines[1].startswith("bbbb Example: the"))

    def test_wrap_does_not_leave_dashes_alone_on_a_line(self) -> None:
        text = FILL + " -- " + "x" * 79
        lines = reflow(text).split("\n")
        self.assertEqual(lines, [FILL_PULLED, "bbbb --", "x" * 79])

    def test_paragraph_without_a_safe_break_is_unchanged(self) -> None:
        # The first line is one long word, so no word can move down to the
        # line that would start with "- ".
        text = "u" * 79 + " - note about it " + LONG
        self.assertEqual(reflow(text), text)

    def test_code_span_with_spaces_stays_on_one_line(self) -> None:
        span = "`git log -1 <ref> -- <dir>`"
        text = "aaaa " * 13 + span + " and the rest of the sentence."
        result = reflow(text)
        self.assertIn(span, result)
        self.assertEqual(words(result), words(text))

    def test_code_span_across_the_end_of_a_quote_stays(self) -> None:
        # The code span "`" ... "`" goes from the quote into the lazy line
        # below it, "end `", so its two spaces stay.
        for text, width in (
            ("> x\n> Key: a`\n> text a  b\nend ` end", 10),
            ("> x\n> Key: a`\n> text a  b c d e f\nend ` end", 10),
            ("- > x\n  > Key: a`\n  >   test a  b\n end ` end", 13),
            ("- > x <!-- a -->\n  > Key: a`\n  >   test a  b\n end ` <!-- b --> end", 13),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # A link title that goes on in the lazy lines still wraps.
        self.assertEqual(reflow('> [x](url "a\nb\nc")', width=6), '> [x](url\n> "a\nb\nc")')
        # A fence line with 4 columns of indent is lazy text of the paragraph
        # above for the parsers, so the code span from its "`" goes on below
        # it.
        for text in ("> x\n    ~~~`\n> a  b\n`", "> - x\n    ~~~`\n> a  b\n`"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=5), text)
        # Below a blank line in a fence, the fence lines are no paragraph
        # text, so they pair as no code span, and the text between the
        # fences wraps. So does a line with 4 columns of indent and a ">"
        # there, as "    > c", which is text of the fence, and a line of the
        # fence with less indent, as "  c" in a fence that opens at "  ```".
        for prefix in ("", "> "):
            fence = f"{prefix}    ```\n"
            for opener, inner in (("    ", "    c"), ("    ", "    > c"), ("  ", "  c"), ("  ", "   c")):
                head = f"{prefix}- a\n{prefix.rstrip()}\n{prefix}{opener}```\n{prefix}    b\n{prefix.rstrip()}\n{prefix}{inner}\n{fence}"
                text = head + f"{prefix}    " + "word " * 20 + "end.\n" + fence + fence
                with self.subTest(text=text):
                    result = reflow(text, width=40)
                    self.assertTrue(result.startswith(head), result)
                    self.assertTrue(all(len(line) <= 40 for line in result.splitlines()), result)
        # A closing fence pairs with no "`" in the text below it. A line of
        # a fence ends the fence only with less than 4 columns of indent in
        # its list item, and only without a ">" in front for a fence in no
        # quote, so "      ```" and "  > ```" are text of the fence.
        for text, expected in (
            ("```\n```\na b c d e f\n    ```\n", "```\n```\na b c d e\nf\n    ```\n"),
            (
                "- a\n\n  ```\n      ```\n\n  c\n    ```\n    a b c d e f\n    ```\n    ```\n",
                "- a\n\n  ```\n      ```\n\n  c\n    ```\n    a b c\n    d e f\n    ```\n    ```\n",
            ),
            (
                "- a\n\n  ```\n  > ```\n\n  c\n    ```\n    a b c d e f\n    ```\n    ```\n",
                "- a\n\n  ```\n  > ```\n\n  c\n    ```\n    a b c\n    d e f\n    ```\n    ```\n",
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), expected)
        # A quote line below a paragraph of no quote starts a quote, so
        # "    ~~~`" in it is indented code, and the text below it wraps.
        self.assertEqual(reflow("x\n>     ~~~`\n> a  b c d e f\n`", width=5), "x\n>     ~~~`\n> a b\n> c d\n> e f\n`")
        # A fence can open past list markers, as in "- - ```", or with
        # indent in its list item, as "      ```" below "  - c". The fence
        # line pairs with no "`" in the text below it, so that text wraps.
        for text, width, expected in (
            ("- - ```\nb\n  a\n    ```", 80, "- - ```\nb a\n    ```"),
            ("  - c\n      ```\nd e f g\n      ```", 6, "  - c\n      ```\nd e f\ng\n      ```"),
            ("- - a\n      ```\n$$\n  Key: v\n    ```", 80, "- - a\n      ```\n$$ Key: v\n    ```"),
            # Text with 4 columns of indent past a list marker is indented
            # code, no paragraph text.
            ("-      a\n      ```\n  b c d e f\n      ```", 6, "-      a\n      ```\n  b c\n  d e\n  f\n      ```"),
            # A thematic break is no paragraph text either.
            ("* * *\n    ```\nb c d e f\n    ```", 6, "* * *\n    ```\nb c d\ne f\n    ```"),
            # Below paragraph text, "2." starts no list item, so "~~~" is
            # text, and the code span from "    ~~~`" goes on below it.
            ("> x\n> 2. ~~~\n    ~~~`\n> a  b\n`", 5, "> x\n> 2. ~~~\n    ~~~`\n> a  b\n`"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), expected)
        # "> > x" starts a quote in the quote, which ends the paragraph "`"
        # above it, so the "`" of "Key: a`" opens the code span that ends
        # in the lazy line. A lazy line with fewer ">" stays in the inner
        # quote, so a line with two ">" below it starts no new quote. Below
        # an empty quote in the quote, "> `" starts a paragraph in the outer
        # quote, and "> > Key: a`" starts a quote in it again.
        for text in (
            "> `\n> > x\n> > Key: a`\n> > text a  b\n`",
            "> `\n> > > x\n> > > Key: a`\n> > text a  b\n`",
            "> `\n> > x\n> Key: a`\n> > text a  b\n`",
            "> >\n> `\n> > Key: a`\n> > text a  b\n`",
        ):
            with self.subTest(text=text):
                for width in (5, 12, 13, 20):
                    self.assertEqual(reflow(text, width=width), text)

    def test_wikilink_with_spaces_stays_on_one_line(self) -> None:
        link = "[[Some Page Name With Spaces|alias text]]"
        result = reflow("aaaa " * 12 + "see " + link + " for details.")
        self.assertIn(link, result)
        # The parsers read no wikilinks, so a "`" in one can open a code
        # span, here "`x]] a  bb`", which keeps its two spaces.
        for text in (
            "[[`x]] a  bb`",
            "[[`x]] " + "w " * 40 + "a  bb`",
            # After "\", the second "`" opens the code span, and after "\\",
            # the first.
            "[[\\``x]] a  bb`",
            "[[\\\\`x]] a  bb`",
            "[[\\\\`x]] " + "a" * 67 + "  bb`",
            # "](<" with no "[" is no link either.
            "](< `> a  bb`",
            "](< `> " + "a" * 69 + "  bb`",
        ):
            with self.subTest(text=text):
                for width in (3, 6, 12, 80):
                    self.assertIn("a  bb`", reflow(text, width=width))

    def test_non_ascii_spaces_are_kept(self) -> None:
        self.assertEqual(reflow("one" + NBSP + "two\nthree"), "one" + NBSP + "two three")
        pair = "a" + IDEOGRAPHIC_SPACE + "b"
        self.assertIn(pair, reflow(pair + " " + LONG))

    def test_leading_non_breaking_space_is_not_repeated(self) -> None:
        self.assertEqual(reflow(NBSP + "alpha beta"), NBSP + "alpha beta")
        result = reflow(NBSP + LONG)
        self.assertEqual(result.count(NBSP), 1)
        self.assertEqual(reflow(result), result)

    def test_wrapped_line_does_not_end_with_a_backslash(self) -> None:
        # A backslash before a line end is a hard break, and it is not shown.
        self.assertEqual(reflow("word " * 15 + "abc\\ def"), " ".join(["word"] * 15) + "\nabc\\ def")

    def test_backslash_and_a_space_at_the_end_of_a_paragraph_stay(self) -> None:
        # The paragraph goes on below the block: on a lazy line below a
        # quote, or past a line that the script reads as another block.
        # Without the spaces or tabs after it, the backslash is a hard line
        # break there.
        for text, width in (
            ("> a\\ \nc d", 80),
            ("> a\\\t\nc d", 80),
            ("> a\\\\\\ \nc d", 80),
            ("> \\ \n> [a]: /u 'ti", 3),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # In a list item, a quote line below "[a]:" holds no definition for
        # either parser. The script puts a space after ">", and the space
        # after the last backslash stays.
        self.assertEqual(reflow("- [a]:\n    >a\\ b\\ \n  c d"), "- [a]:\n    > a\\ b\\ \n  c d")
        # A backslash and a space in a line above another line of the
        # paragraph are text, and the lines join.
        self.assertEqual(reflow("a\\ \nb"), "a\\ b")

    def test_many_words_with_a_backslash_on_one_line(self) -> None:
        # Each word that ends with a backslash moves down to the next line,
        # one word at a time. Only the first word stays, and it ends with a
        # backslash too, so the paragraph stays as it is.
        text = "x\\ " * 1100 + "end"
        self.assertEqual(reflow(text, width=3000), text)

    def test_html_tag_with_attributes_stays_on_one_line(self) -> None:
        tag = '<a href="some file name.md">'
        self.assertIn(tag, reflow("word " * 12 + tag + "link</a>"))

    def test_html_tag_with_an_angle_bracket_in_an_attribute_stays_on_one_line(self) -> None:
        tag = '<a href="some > file name.md">'
        self.assertIn(tag, reflow("word " * 12 + tag + "link</a>"))

    def test_html_tag_with_a_line_end_in_an_attribute_keeps_the_paragraph(self) -> None:
        text = 'see <a href="some\nfile.md">link</a> ' + LONG
        self.assertEqual(reflow(text), text)

    def test_html_code_element_keeps_its_spaces(self) -> None:
        # markdown-it keeps each space and each line end in the text of a
        # "code" or a "pre" element in HTML, and GitHub shows them. So such
        # an element stays on one line, and a line end in it stays.
        for element in (
            "<code>a b  c</code>",
            "<CODE>a b</CODE>",
            '<code class="x">a b</code>',
            "<pre>a b</pre>",
        ):
            with self.subTest(element=element):
                result = reflow("word " * 13 + element + " " + LONG)
                self.assertIn(element, result)
                self.assertTrue(all(len(line) <= 80 for line in result.split("\n")))
        for text in (
            "see <code>a\nb</code> " + LONG,
            "- see <code>a\n  b</code> " + LONG,
            "see <pre>a\nb</pre> " + LONG,
            "see <code><em>a</em>\nb</code> " + LONG,
        ):
            with self.subTest(text=text[:12]):
                self.assertEqual(reflow(text), text)
        # A "</code>" in a code span, in an attribute value, or in a link
        # title ends no element, and an escaped "\</code>" is text. The text
        # of an element that holds another HTML tag stays as it is too.
        for text, width in (
            ("x <code>`b</code> c  d` tail", 19),
            ('x <code><a title="</code> a  b">z</a></code> tail', 25),
            ('x <code>[x](u "</code>\nKey: value\nb\nc\nKey: value\nd")</code>', 80),
            ('x <code>a b\\</code> c d</code> [x](u "<code>e f</code>")', 23),
            ('x <code><em>c d</em></code> [x](u "<code>e f</code>")', 16),
            # The backtick in the link destination opens no code span.
            ('x [x](u "<code>a b</code>") [x](u`v) <code>a \\`b c</code>', 23),
            ('x [x](u "<code>a b</code>") [x](u`v) <pre>a \\`b c</pre>', 23),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)

    def test_html_code_element_that_goes_on_below_its_paragraph_keeps_the_blocks(self) -> None:
        # A "code" or a "pre" element in HTML that does not end in its
        # paragraph goes on in the HTML of the parsers up to the next
        # "</code>" or "</pre>": here in a list item, a paragraph, a quote, a
        # code span, or a code block below it. Its text there keeps each
        # space and each line end. Only these exact tags count. An end tag
        # in an alt text, a link title, or a reference definition is no tag,
        # also when a line with a ">" after 4 spaces is in it. A code span
        # goes on over such a ">" after a quote marker, which is text, and
        # a line with more quote markers than the line above ends it, and
        # so does a line with only quote markers. A backtick in an indented
        # code block starts no code span in the paragraph below it. A
        # code span in an HTML block or a comment is no code span, and
        # neither is one
        # in a table cell that a "|" ends, in a URL that cmark-gfm makes a
        # link of, also after a backslash, in a link label after a "][", with
        # 81 backticks, or after an HTML tag that the parsers
        # do not read. Neither is a code span over the end of a heading, a
        # list item, a quote, a thematic break, a table row (also after a
        # form feed or a vertical tab), or an HTML block. A backtick after an
        # escaped backslash starts a code span, so "`b" opens none. Then the
        # backticks after it can start a code span that holds an end tag. A
        # link title after a vertical tab, or in a reference definition, can
        # hold a backtick, also after the box of a task list item, a
        # destination of only a backslash, or a vertical tab, and so can a
        # destination with a vertical tab or a form feed (cmark-gfm), or a
        # destination of a link or a definition with an escaped tab
        # (markdown-it) or an escaped line end in angle brackets. A fence in
        # frontmatter or in an HTML block, also after "<pre" and a vertical
        # tab, is no fence, and neither is a fence line with 4 spaces in a
        # paragraph: a backtick above it can start a code span below it. A
        # fence with 1 to 3 spaces is a fence, and a line that closes a fence
        # opens none. A renderer that does not leave out frontmatter reads a
        # start tag in it.
        for text in (
            "- a\n    - <code>x\ny\n- alpha beta</code>\n",
            "<code>x\n\nalpha beta</code>\n",
            "> <code>x\n\nalpha beta</code>\n",
            "a <code>x ![b](u)\n\nalpha beta</code>\n",
            "a <code>x\n\nalpha beta gamma `c`\n",
            "a <pre>x\n\nalpha beta gamma\n\n```\ny\n```\n",
            "<code>x </code >\n\nalpha beta gamma `c`\n",
            'a <code>x\n\n[a](u "t\n</code>")\n\nalpha beta gamma `c`\n',
            "a <code>x\n---\n[r]: </code>\n\nalpha beta gamma `c`\n",
            'a <code>x\n\n[r]: u\n"</code>"\n\nalpha beta gamma `c`\n',
            "<div>\n\\<code>x\n\nalpha beta gamma `c`\n",
            "<div>\n<code>x `y` z\n\nalpha beta gamma `c`\n",
            "a <!-- `<code>` -->\n\nalpha beta gamma `c`\n",
            "\\\\`a` <code>x `b\n\nalpha beta gamma `c`\n",
            "a <b! `x> y` <code>z `\n\nalpha beta gamma `c`\n",
            "# a `x\na <code>y ` z\n\nalpha beta gamma `c`\n",
            "<code>a\n\nb </code>\n\n<code>c\n\nalpha beta gamma `c`\n",
            "a <pre>x\n\n`a\n    >\nb </pre>\nc`\n\nalpha beta gamma\n\n</pre>\n",
            "a <code>x\n\n![a\n    >\nb </code>\nc](u)\n\nalpha beta gamma\n\n</code>\n",
            "a <code>x https://x.y/`z`\n\nalpha beta gamma `c`\n",
            "a <code>x www.x.y/`z`\n\nalpha beta gamma `c`\n",
            "https://x.y/\\<code>\n\nalpha beta gamma `c`\n",
            "a <code>x " + "`" * 81 + "y" + "`" * 81 + "\n\nalpha beta gamma `c`\n",
            "1. a `<code>\n2. b`\n\nalpha beta gamma `c`\n",
            "a `<code>\n===\nb`\n\nalpha beta gamma `c`\n",
            "a `<code>\n***\nb`\n\nalpha beta gamma `c`\n",
            "> a `<code>\n> > b`\n\nalpha beta gamma `c`\n",
            "- a `<code>\n  - b`\n\nalpha beta gamma `c`\n",
            "# a `<code>\nb`\n\nalpha beta gamma `c`\n",
            "---\n```\n---\n<code>x\n\nalpha beta gamma `c`\n",
            "<div>\n```\n<code>\n```\n\nalpha beta gamma `c`\n",
            "`\n    ```\n`a <pre>b` c </pre>`d`\n\nalpha beta gamma\n\n</pre>\n",
            "`\n    ```\n`a <code>b`\n\nalpha beta gamma `c`\n",
            "> x `\n>     ```\n> `a <code>b`\n\nalpha beta gamma `c`\n",
            "> `\n>     # a\n> `a <code>b`\n\nalpha beta gamma `c`\n",
            " ```\nx\n```\n<code>x\n\nalpha beta gamma `c`\n",
            "a `\n---\na <pre>`</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "a `\n* * *\n<pre>`</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "a `\n2) b <pre>`</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "a `<code>\n\f---\nb`\n\nalpha beta gamma `c`\n",
            "a `<code>\n\v---\nb`\n\nalpha beta gamma `c`\n",
            "a `<code>\n<div>\nb`\n\nalpha beta gamma `c`\n",
            "a `<code>\n<search>\nb`\n\nalpha beta gamma `c`\n",
            "a `<code>\n<source>\nb`\n\nalpha beta gamma `c`\n",
            '[b](<u>\v"`x") <code>x `\n\nalpha beta gamma `c`\n',
            "[r]: u '`'\n<pre>a `x</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "[a](u '`') <pre>a `x</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "<!-- ` --> <pre>a `x</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "https://x.y/` <pre>a `x</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "- ```\n  x\n```\n<code>\n```\n<code>y\n\nalpha beta gamma `c`\n",
            "<pre>\n```\n</pre>\n<code>x\n\nalpha beta gamma `c`\n",
            "  ~~~\n~~~\n<code>x\n\nalpha beta gamma `c`\n",
            "<pre\v>\n\n```\n<code>\n```\n</pre>\n\nalpha beta gamma `c`\n",
            "- [ ] [r]: u '`'\n  a <pre>x`</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "[r]: a\\\t`\na <code>x`\n\nalpha beta gamma `c`\n",
            "[r]: <\\\n`> \na <code>x`\n\nalpha beta gamma `c`\n",
            "[r]: \\ '`'\na <pre>x`</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "[r]:\vu '`'\na <pre>x`</pre>`\n\nalpha beta gamma\n\n</pre>\n",
            "[a](<\\\n`>) <code>x`\n\nalpha beta gamma `c`\n",
            "[a](u\\\t`) <code>x`\n\nalpha beta gamma `c`\n",
            "---\n<code>x\n---\n\nalpha beta gamma `c`\n",
            "[r]:u\v`\n<code>`\n\nalpha beta gamma `c`\n",
            "[r]:u\f`\n<code>`\n\nalpha beta gamma `c`\n",
            "[a][`] <code>`\n\nalpha beta gamma `c`\n\n[`]: u\n",
            "\\https://x\\<code>\n\nalpha beta gamma `c`\n",
            "> `\n>     ># `<code>`\n\nalpha beta gamma `c`\n",
            "> a `x\n> > b <code>y`\n\nalpha beta gamma `c`\n",
            "> `\n    >\n> <code>`\n\nalpha beta gamma `c`\n",
            "    `\n<code>`\n\nalpha beta gamma `c`\n",
            "    >`\n<code>`\n\nalpha beta gamma `c`\n",
            "[a](< `x>) <code>y\n\nalpha beta gamma `c`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), text)
        # In the table, the "|" ends the code span from the first backtick,
        # so "``x</pre>``" is a code span that holds the end tag.
        self.assertEqual(
            reflow("| a | b |\n|-|-|\n| ` | <pre> ``x</pre>`` ` |\n\nalpha beta gamma\n\n</pre>\n", width=10),
            "| a   | b                   |\n|-----|---------------------|\n| `   | <pre> ``x</pre>`` ` |\n\n"
            "alpha beta gamma\n\n</pre>\n",
        )
        # The two table rows cut the code span from "`<code>".
        self.assertEqual(
            reflow("x | y\n--|--\na `<code>\nb`\n\nalpha beta gamma `c`\n", width=10),
            "| x   | y   |\n|-----|-----|\na `<code>\nb`\n\nalpha beta gamma `c`\n",
        )
        # In the table, the "|" ends the code span from "a`", and "`<code>`"
        # is no code span.
        self.assertEqual(
            reflow("| a | b |\n| - | - |\n| a` | b` `<code>` |\n\nalpha beta gamma `c`\n", width=10),
            "| a   | b           |\n| --- | ----------- |\n| a`  | b` `<code>` |\n\nalpha beta gamma `c`\n",
        )
        # An element that ends in its paragraph leaves the blocks below free,
        # also when a code span in it ends it, and so does an element that
        # an end tag below surely ends. A start tag in a code span is no
        # tag, also in a code span over a line end, after a link, or after a
        # "]:" that starts no reference definition, as after a "1", before
        # text that is no title, before a ")" that closes no "(", or before
        # a form feed after a destination in angle brackets, or in a code
        # span over a lazy line with fewer quote markers. A line
        # in such a code span that starts with
        # a digit, a "-", a "#", an Arabic-Indic digit, or an HTML tag of no
        # HTML block starts no block, and neither does a line above it with
        # a tag name that only starts with "pre" or "scr" and a dotless "i".
        # A line that starts with "1#" is no heading. An escaped start tag in
        # a paragraph is no tag, and neither is a start tag in a fenced code
        # block, also in one with 1 space at the start of the document, in
        # frontmatter, or below a "pre" element in HTML that ends on its
        # line. A URL with no backtick holds no code span, and 80 backticks
        # start one. An element that no line below can end leaves them free
        # too: a code span ends no "pre" element, an escaped backtick starts
        # no code span, and "~~~" in text starts no fence.
        for text in (
            "<code>x</code>\n\nalpha beta gamma `c`\n",
            "<code>x `y` z</code>\n\nalpha beta gamma `c`\n",
            "a <code>x `y` z\n\nalpha beta gamma `c`\n",
            "`<code>`\n\nalpha beta gamma `c`\n",
            "[x](u)\n`<pre>`\n\nalpha beta gamma\n\n```\ny\n```\n",
            "a <code>x\n\ny</code>\n\nalpha beta gamma `c`\n",
            "<pre>\ntext `x`\n</pre>\n\nalpha beta gamma\n\n```\ny\n```\n",
            "a <pre>x\n\nalpha beta gamma `c`\n",
            "<code>x\n\nalpha beta gamma\n",
            "a <code>x\n\nalpha beta gamma\n\n\\`x\n",
            "a <code>x\n\nalpha beta gamma\n\n~~a~~~b~~\n",
            "a \\<code>x\n\nalpha beta gamma `c`\n",
            "a `<code>\nx`\n\nalpha beta gamma `c`\n",
            "a `<code>\n1x`\n\nalpha beta gamma `c`\n",
            "a `<code>\n-x`\n\nalpha beta gamma `c`\n",
            "#x `<code>\nx`\n\nalpha beta gamma `c`\n",
            "a `<code>\n<b>x`\n\nalpha beta gamma `c`\n",
            "<pretty>x\n`<code>`\n\nalpha beta gamma `c`\n",
            "[x]\na `<code>\nx`]:q\n\nalpha beta gamma `c`\n",
            "1[r]: u\n`<code>`\n\nalpha beta gamma `c`\n",
            "[r]: u invalid\n`<code>`\n\nalpha beta gamma `c`\n",
            "1# a `<code>\nx`\n\nalpha beta gamma `c`\n",
            "a `<code>\n١. x`\n\nalpha beta gamma `c`\n",
            "<scrıpt>\n`<code>`\n\nalpha beta gamma `c`\n",
            " ```\n<code>\n ```\n\nalpha beta gamma `c`\n",
            "---\n```\n<code>\n```\n---\n\nalpha beta gamma `c`\n",
            "<pre>x</pre>\n```\n<code>\n```\n\nalpha beta gamma `c`\n",
            "[r]: u)\n`<code>`\n\nalpha beta gamma `c`\n",
            "[r]: <u>\f\n`<code>`\n\nalpha beta gamma `c`\n",
            "> > a `x\n> b <code>y`\n\nalpha beta gamma `c`\n",
            "[x](u)`<code>`\n\nalpha beta gamma `c`\n",
            "x]:`<code>`\n\nalpha beta gamma `c`\n",
            "```\n<code>\n```\n\nalpha beta gamma `c`\n",
            "a <code>x https://x.y/z `c`\n\nalpha beta gamma `c`\n",
            "a <code>x " + "`" * 80 + "y" + "`" * 80 + "\n\nalpha beta gamma `c`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), text.replace("beta gamma", "beta\ngamma"))
        # An empty label starts no reference definition, so the first line
        # takes the next word, and a second run changes nothing.
        result = "[]: u a\n`<code>`\n\nalpha beta\ngamma `c`\n"
        self.assertEqual(reflow("[]: u\na `<code>`\n\nalpha beta gamma `c`\n", width=10), result)
        self.assertEqual(reflow(result, width=10), result)
        # A form feed after a destination in angle brackets ends no
        # reference definition, so the lines join, and a second run reads
        # the same code span.
        result = "[r]:<\\\n`>\f a<code>`\n\nalpha beta\ngamma `c`\n"
        self.assertEqual(reflow("[r]:<\\\n`>\f\na<code>`\n\nalpha beta gamma `c`\n", width=10), result)
        self.assertEqual(reflow(result, width=10), result)
        # A quote line with as many markers as the line above goes on with
        # its paragraph, so the code span holds the start tag before and
        # after the join.
        result = "> `a x <code>b`\n\nalpha beta\ngamma `c`\n"
        self.assertEqual(reflow("> `a\n> x <code>b`\n\nalpha beta gamma `c`\n", width=10), result)
        self.assertEqual(reflow(result, width=10), result)
        # A destination in angle brackets can hold a backtick also over a
        # line end, which the first run puts in its space, so a second run
        # changes nothing.
        result = reflow("](< `<code>`\n\nalpha beta gamma `c`\n", width=10)
        self.assertTrue(result.endswith("\n\nalpha beta gamma `c`\n"))
        self.assertEqual(reflow(result, width=10), result)

    def test_spans_over_many_lines_find_their_lines_in_linear_time(self) -> None:
        # inside_spans() finds the line of each end of a span in a table of
        # the rows of the text. A binary search for each of n spans would
        # take time in proportion to n log n.
        lines = ["x"] + ["`a` b `c` d", "e `f", "g` h"] * 200
        with unittest.mock.patch.object(script.bisect, "bisect_right", wraps=script.bisect.bisect_right) as spy:
            inside = script.inside_spans(lines, {"code": set(), "pre": set()}, True, set())
        self.assertEqual(spy.call_count, 0)
        self.assertEqual(inside, set(range(3, len(lines), 3)))

    def test_many_html_code_start_tags_take_linear_time(self) -> None:
        result = linear_reflow(self, lambda count: "x <code>" * count, 5000)
        self.assertEqual(reflow(result), result)

    def test_html_code_element_over_many_links_and_lines_takes_linear_time(self) -> None:
        # Each "](" has a destination and a title to read, each URL its
        # text, and each line below the element can end it.
        for unit in ('](<](x "`', "<!-- `<code>` ", "a <code>x [b](u) z</code>\n\n", "https://", "`\n    ```\n"):

            def make(count: int, unit: str = unit) -> str:
                return "<code>x " + unit * count

            with self.subTest(unit=unit):
                result = linear_reflow(self, make, 3000)
                self.assertEqual(reflow(result), result)

        # Each run of backticks has another length, so no run starts a code
        # span.
        def ticks(count: int) -> str:
            return "<code> " + "".join("`" * k + "x" for k in range(1, count + 1))

        result = linear_reflow(self, ticks, 800)
        self.assertEqual(reflow(result), result)

    def test_code_span_with_a_space_at_a_line_end_keeps_the_paragraph(self) -> None:
        # The spaces next to the line end are text of the code span.
        for text in ("`a \n b`", "`a \nb` " + LONG, "- `a\n     b` " + LONG):
            with self.subTest(text=text[:8]):
                self.assertEqual(reflow(text), text)

    def test_code_span_over_a_line_end_after_a_backslash_keeps_the_paragraph(self) -> None:
        # In a code span the backslash is text and the line end is a space,
        # so the line end is no hard break. Wrapped apart there, the lines
        # would get a line end in place of the two spaces in the code span.
        # In the last text, the "`" in the destinations opens no code span,
        # so the span is "`aaaa  bbbb\", "z`".
        for text in (
            "`aaaa  bbbb\\\nz`",
            "x `aa  bb cc dd\\\nz` y",
            "- x `aa  bb cc dd\\\n  z` y",
            "`a\\ a\\  a\\ b\\\nz`",
            "[x](`) `aaaa  bbbb\\\nz` [x](`)",
        ):
            with self.subTest(text=text):
                for width in (6, 12):
                    self.assertEqual(reflow(text, width=width), text)

    def test_lines_with_a_backtick_in_html_stay(self) -> None:
        # A tag that starts first holds its "`", as in the first two texts,
        # and so do a comment, a processing instruction, an autolink, and a
        # URL that cmark-gfm makes a link of. But "<i a=`>" and "<a`>" are no
        # tags, and their "`" opens a code span. The script cannot tell all
        # of these apart, so the lines stay.
        for text in (
            'x <i a="`"> `a  b\\\nz` <i a="`">',
            "x <i a='`'> `a \nb` <i a='`'>",
            'a <i a="`"> <i a=`> \nb <i a="`"> <i a=`>',
            "x <!-- ` --> `a  b\\\nz` <!-- ` -->",
            "x <!-- ---> ` --> `a  b\\\nz` <!-- ---> ` -->",
            "x <!-- a -- ` --> `a  b\\\nz` <!-- a -- ` -->",
            "x <!-- a --> <!-- ` --> `a  b\\\nz` <!-- ` -->",
            # The parsers read the longest HTML that they can, so a comment
            # can end at "-->" with a "-" before it, and for cmark-gfm a
            # processing instruction can hold "??>", and a CDATA section
            # "]]]>".
            "x <!-- > ` -----> `a  b` <!-- > ` ----->",
            "x <?a ??> ` ?> `a  b` <?a ??> ` ?>",
            "x <![CDATA[a ]]]> ` ]]> `a  b` <![CDATA[a ]]]> ` ]]>",
            "x <?a ` ?> `a  b\\\nz` <?a ` ?>",
            "x \\<!-- <?a --> ` ?> `a  b\\\nz` \\<!-- <?a --> ` ?>",
            'x <a "<b x="> ` " z> `a  b\\\nz` <a "<b x="> ` " z>',
            "x <1`@x.com> `a  b\\\nz` <1`@x.com>",
            "x https://example.com/` `a  b\\\nz` https://example.com/`",
            "x HTTP://example.com/` `a  b\\\nz` HTTP://example.com/`",
            "\\`https://example.com/` `a  b\\\nz` \\`https://example.com/`",
            # A URL that starts in a code span, and one after it that holds
            # a "`".
            "x `http://a`http://b/` `a  b` x`",
            # cmark-gfm reads no code span from a run of 81 backticks.
            "x " + "`" * 81 + "http://a/" + "`" * 81 + "/` `a  b` x`",
            "x " + "`" * 81 + '<i a="' + "`" * 81 + '"> `a  b\\\nz` <i a="`">',
            # A comment that starts in a code span, and one after it.
            "x `<!--` <!-- ` --> `a  b\\\nz` <!-- ` -->",
            "x https://example.com/\v` `a  b\\\nz` https://example.com/\v`",
            "x https://example.com/\f` `a  b\\\nz` https://example.com/\f`",
            "x <i a=`> a  b <i a=`>",
            "a<a`> \nKey: x`",
        ):
            with self.subTest(text=text):
                for width in (5, 12, 16, 25, 80):
                    self.assertEqual(reflow(text, width=width), text)
        # A "<" that starts no HTML, and HTML with no "`", do not count.
        text = "Press <kbd>Ctrl</kbd> + `C` and then <kbd>V</kbd> and more words."
        self.assertEqual(reflow(text, width=30), "Press <kbd>Ctrl</kbd> + `C`\nand then <kbd>V</kbd> and more\nwords.")
        # A comment and a processing instruction end at the first "-->" with
        # no "-" before it and at the first "?>", so a "`" after them counts
        # only for a later one.
        text = "x <!-- a --> `code` <!-- b --> and more words."
        self.assertEqual(reflow(text, width=20), "x <!-- a -->\n`code` <!-- b -->\nand more words.")
        text = "x <?a b ?> `code` <?a b ?> and more words."
        self.assertEqual(reflow(text, width=20), "x <?a b ?>\n`code` <?a b ?> and\nmore words.")
        # The "`" after "\\" opens a code span between the comments.
        text = "x <!-- a --> \\\\`a  bb\\` <!-- b --> end words"
        self.assertEqual(reflow(text, width=20), "x <!-- a -->\n\\\\`a  bb\\` <!-- b\n--> end words")
        # HTML or a URL that starts in a code span is text of the code span.
        text = "Put `<!-- a:start -->` and `<!-- a:end -->` around the part, and `<`/`>` too."
        self.assertEqual(
            reflow(text, width=30), "Put `<!-- a:start -->` and\n`<!-- a:end -->` around the\npart, and `<`/`>` too."
        )
        text = "Read `https://example.com/` and `www.example.com` for more words."
        self.assertEqual(reflow(text, width=30), "Read `https://example.com/`\nand `www.example.com` for more\nwords.")

        # Many starts of HTML with no end take linear time.
        for unit, end in (
            ('<!X "', ""),
            ('<a "<b ', ""),
            ("<!-- ` ", ""),
            ("<!-- a --> ", ""),
            ("<!-- --->", ""),
            ("<?a ?> ", ""),
            ("<!-- ---> ", "-->"),
            ("<?a ??> ", "?>"),
            ("<1@", ""),
            ('<a "x" ', ">"),
            ("<!X ", ">"),
            ("`http://a`x", ""),
            ("[a](http://a)", ""),
            ("www.a/[a b](http://a)", ""),
        ):

            def make(count: int, unit: str = unit, end: str = end) -> str:
                return "x " + unit * count + "`" + end

            with self.subTest(unit=unit):
                linear_reflow(self, make, 20000)

    def test_a_url_that_is_a_link_destination_holds_no_backtick(self) -> None:
        # The parsers read the URL as the destination of the link, so
        # cmark-gfm makes no link of the text from it on. A no-break space
        # ends no URL, so without the link the URL would hold the "`".
        link = "[a](https://example.com/)"
        tail = NBSP + "`c  d` and more words in the line."
        wrapped = NBSP + "`c  d`\nand more words in\nthe line."
        for start in (link, "!" + link, "[](HTTP://example.com/)", "[a](https://www.example.com/)"):
            with self.subTest(start=start):
                self.assertEqual(reflow(start + tail, width=20), start + wrapped)
        # A line can end at a space in the label.
        self.assertEqual(reflow("[a b](www.example.com)" + tail, width=20), "[a\nb](www.example.com)" + wrapped)
        text = "- one " + link + NBSP + "two" + NBSP + link + NBSP + "`c`" + NBSP + "three and more words."
        self.assertEqual(
            reflow(text, width=30),
            "- one\n  " + link + NBSP + "two" + NBSP + link + NBSP + "`c`" + NBSP + "three\n  and more words.",
        )
        # The blocks below a paragraph with such a link wrap too.
        text = link + NBSP + "`c`\nKey: value\nalpha beta gamma delta."
        self.assertEqual(reflow(text, width=12), link + NBSP + "`c`\nKey: value\nalpha beta\ngamma delta.")
        # The lines stay when the URL can be text: the "[" has a backslash or
        # the "]" of a reference link in front of it, or it is in an HTML
        # tag, in the destination of a link, or in the text of a URL; the
        # label holds a link; or the destination holds a parenthesis or a
        # backslash, or has no end. They also stay when a URL after the link
        # holds the "`".
        for start in (
            "\\" + link,
            "[x]" + link,
            '<i a="[x">a](https://example.com/)',
            '[x](/u[a "b")](https://example.com/)',
            "www.example.com/[a b](https://example.com/)",
            "www.example.com/" + link,
            "[a [b](u) c](https://example.com/)",
            "[a](https://example.com/(b))",
            "[a](https://example.com/\\)",
            "[a](https://example.com/",
            link + NBSP + "https://example.com/",
            link + "www.example.com",
        ):
            text = start + NBSP + "` `a  b` x` and more words in the line."
            with self.subTest(start=start):
                for width in (5, 12, 20, 80):
                    self.assertEqual(reflow(text, width=width), text)

    def test_text_with_a_run_of_more_than_80_backticks_stays(self) -> None:
        # cmark-gfm reads a run of more than 80 backticks as text, not as the
        # start of a code span, and then pairs the backticks after it in
        # another way than markdown-it. In the first two texts, it reads
        # "`<!-- ` ` -->`" as text and a code span, and "`a  b`" as a code
        # span. In the next two, the backticks pair across blocks: for
        # cmark-gfm, a code span crosses "Key: value"; for markdown-it,
        # "<code>" starts an element that holds the paragraph below.
        ticks = "`" * 81
        for text, width in (
            ("x " + ticks + "a`b" + ticks + "c`<!-- ` ` --> `a  b`d`", 12),
            ("x " + ticks + "a`b" + ticks + "c`<!-- ` ` --> `" + "a" * 70 + "  b`d`", 80),
            ("x " + ticks + "a`b" + ticks + "\nKey: value\naaaaaaaaaa  b` c ` end words", 12),
            ("x " + ticks + "a`b" + ticks + "<code>c`\n\nalpha beta gamma delta epsilon\n\n</code>", 12),
            ("Some words " + ticks + "a" + ticks + " and more words here.", 30),
        ):
            with self.subTest(text=text, width=width):
                self.assertEqual(reflow(text, width=width), text)
        # A run of 80 backticks opens a code span for both parsers.
        code = "`" * 80 + "a" + "`" * 80
        text = "Some words " + code + " and more words here."
        self.assertEqual(reflow(text, width=30), "Some words\n" + code + "\nand more words here.")

    def test_lines_from_a_link_target_with_a_backtick_on_stay(self) -> None:
        # The "`" in a link destination, title, or reference label opens no
        # code span when the target is a link, as in the first two texts,
        # where the parsers read the code span "`aaaa  bbbb z`". But
        # "\\[x](`)" is no link, and neither is a label that no definition
        # has, as "fake`". The script cannot tell these apart, so the lines
        # stay from such a target on, also below a "Key: value" line.
        for text, width in (
            ("[x](`) `aaaa  bbbb z` [x](`)", 6),
            ("[x](`) `aaaa  bbbb\nz` [x](`)", 6),
            ('[x](u "`") `aaaa  bbbb z`', 6),
            ("[x][`] `a  bb` [x][`]\n\n[`]: /v", 6),
            ("[x][a`b] y `a  bb` z `w\n\n[a`b]: /v", 6),
            ("[x](`) [x][fake`] a \nbb` [x](`)", 6),
            ("[x](`) [x][fake`] a\nKey: value\naaaaaaaa  bbbbbbbb\ncc` [x](`)", 15),
            ("[x](`) \\[x](`) a  bb` [x](`)", 6),
            ("[x][r`] [x][q`] a  bb` [x][r`]\n\n[r`]: /v", 6),
            # A match that starts in a code span holds a target after it.
            ("`](u`[x](`)) `a  bb` [x](`)", 6),
            # A label with a backslash in front of a line end.
            ("[x][a\\\n`b] `a  bb` [x](`)\n\n[a\\\n`b]: /v", 6),
            # GitHub reads the longest title that it can, here up to the
            # last quote, with the "`" in it.
            ('[x](u "a\\\\"`") `a  bb` [x](`)', 6),
            # Two links share that title, and the "]" of the first is in a
            # code span.
            ('`](u`[x](u "a\\\\"`") `a  bb` [x](`)', 6),
            ("`](u`[x](u 'a\\\\'`') `a  bb` [x](`)", 6),
            # GitHub reads a destination with a "(" that no ")" closes up to
            # the space after it, here with the "`" in it.
            ("[x](a(` ) `a  bb` [x](`)", 6),
            ("[x](a(`(b) ) `a  bb` [x](`)", 6),
            ('[x](a(`\n"t") `a  bb` [x](`)', 6),
            ("`](u`[x](a(` ) `a  bb` [x](`)", 6),
            # With no "[", "](` ()" is no link, and its "`" opens a code
            # span that goes on below "Key: value".
            ("](` ()\nKey: value\na  bb` [x](`)", 12),
            ('](a "`"\nKey: value\na  bb` [x](`)', 12),
            ("](` ()\nKey: value\n" + "a" * 73 + "  bb` [x](`)", 80),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # Many starts of link targets take linear time.
        for unit in ("](", "`](u`[x](", "](<", '](u "', "][", "](a(` "):

            def make(count: int, unit: str = unit) -> str:
                return "x " + unit * count + "`"

            with self.subTest(unit=unit):
                linear_reflow(self, make, 4000)
        # The lines above such a target wrap.
        text = "Some words here and\nmore words.\nKey: value\n[x](`) `a  b`"
        self.assertEqual(reflow(text, width=12), "Some words\nhere and\nmore words.\nKey: value\n[x](`) `a  b`")

    def test_backslash_escapes_only_the_first_backtick_of_a_run(self) -> None:
        # "\\" is an escaped backslash, so the backtick after it opens a
        # code span, and the two spaces in the span are text. After an odd
        # number of backslashes, the first backtick is text, and the rest of
        # the run can open a code span, as the second backtick in "\``a". In
        # a tag, such a backtick opens no code span.
        for text in (
            "\\\\`aaaa  bbbb\\\nz\\`",
            "> \\\\`aaaa  bbbb\\\nz`",
            "> \\``a\nbb  cc\\`",
            "\\\\\\`aa  bb` c",
            'x <i a="\\\\`"> `a  b\\\nz` <i a="`">',
            'x <i a="\\``"> `a  b\\\nz` <i a="`">',
            # A label of a full reference link is raw text, also with "\``".
            "[x][\\``] `a  bb` [x][`]\n\n[\\``]: /u\n[`]: /v",
            '[x][\\``] <i a="`b`"> `a  bb` [x][`]\n\n[\\``]: /u\n[`]: /v',
            "[x][\\``] http://a/`b` `a  bb` [x][`]\n\n[\\``]: /u\n[`]: /v",
            # The "`" after "\\" opens a code span.
            "\\\\`x` `a  bb` [x](`)",
            # A GitHub title, HTML, or a URL holds the "`" after "\`", also
            # when the code span goes on below a "Key: value" line.
            '[x](u "a\\\\"\\``") `a  bb` [x](`)',
            '[x](u "a\\\\"\\``") <i a="`b`"> `a  bb` [x](`)',
            "http://a/\\`` `a\nKey: value\naa  bbbb  cc\\`",
            "x <!-- \\`` --> `a\nKey: value\naa  bbbb  cc\\`",
            "x <?a \\`` ?> `a\nKey: value\naa  bbbb  cc\\`",
            # A tag that holds a "`" before a false tag or link title.
            'x <a b="`"> <a`>\nKey: value\na  bb` [x](`)',
            'x <a b="`"> ](` ()\nKey: value\na  bb` [x](`)',
            # GitHub reads a destination with a "(" that no ")" closes, with
            # the "`" after "\`" or "\\" in it.
            "[x](a(\\`` ) `a  bb` [x](`)",
            "[x](a(\\\\` ) `aa  bbbb` [x](`)",
        ):
            with self.subTest(text=text):
                for width in (3, 6, 12, 16):
                    self.assertEqual(reflow(text, width=width), text)
        self.assertEqual(reflow("a b c \\\\`aa  bb` cc dd ee", width=6), "a b c\n\\\\`aa  bb`\ncc dd\nee")

        # Runs of up to 80 backticks after backslashes, and long runs of
        # backslashes, take linear time too. The script counts each run of
        # backslashes once.
        for slashes in ("\\", "\\\\"):

            def ticks(count: int, slashes: str = slashes) -> str:
                return "".join(slashes + "`" * (k % 80 + 1) + "x " for k in range(count))

            with self.subTest(slashes=slashes):
                linear_reflow(self, ticks, 2000, width=6)

        def escaped_runs(count: int) -> str:
            return ("\\" * count + "`a  b` ") * 20

        linear_reflow(self, escaped_runs, 2000, width=6)

    def test_code_span_with_a_long_run_of_spaces_takes_linear_time(self) -> None:
        # The script looks for the spaces next to each line end in the code
        # span once, not once for each space of the run.
        def make(count: int) -> str:
            return "a `x" + " " * count + "y`"

        self.assertEqual(linear_reflow(self, make, 16000, width=20), "a\n`x" + " " * 16000 + "y`")

    def test_runs_of_backticks_of_distinct_lengths_take_linear_time(self) -> None:
        # No later run of as many backticks ends a code span from any of the
        # runs. The script finds that with an index into the runs of each
        # length, not with a search of the rest of the text from each run.
        def ticks(count: int) -> str:
            return "".join("`" * k + "x " for k in range(1, count + 1))

        for width in (6, 80):
            with self.subTest(width=width):
                result = linear_reflow(self, ticks, 400, width=width)
                self.assertEqual(words(result), words(ticks(400)))

    def test_words_hold_code_spans_and_the_parts_that_contain_spaces(self) -> None:
        # The tag starts first and holds the "`" in it. The code span after
        # it starts first and holds the link title and the "<b>" in it.
        text = 'a `b c`\td <i x="`"> `e](u "f g") <b>` [[h i]] `j k'
        words = [text[start:end] for start, end in script.word_spans(text)]
        self.assertEqual(words, ["a", "`b c`", "d", '<i x="`">', '`e](u "f g") <b>`', "[[h i]]", "`j", "k"])
        spans = [
            (start, end, match is None) for start, end, match in script.inline_spans("`<i>` <b> `c", script.INLINE_RE)
        ]
        self.assertEqual(spans, [(0, 5, True), (6, 9, False)])

    def test_spaces_that_are_the_indent_of_one_line_are_not_text_before_the_next_line_end(self) -> None:
        # The second line holds only its indent, so the line end below it
        # has no text in front of it. A tab goes to column 4, which is not
        # the first column of the item when that column is 2.
        for parts, indent, expected in (
            (["`a", "  ", "b`"], 2, False),
            (["`a", "\t", "b`"], 2, True),
            (["`a", "\t", "b`"], 4, False),
            (["`a ", "  ", "b`"], 2, True),
            (["`a", "  ", " b`"], 2, True),
        ):
            with self.subTest(parts=parts, indent=indent):
                self.assertEqual(script.keeps_line_ends(parts, indent), expected)

    def test_code_span_in_an_indented_paragraph_keeps_its_spaces(self) -> None:
        # The indent of the second line is not the indent of a list item, so
        # a parser can read it as text of the code span.
        self.assertEqual(reflow("  `a\n  b`"), "  `a\n  b`")
        # A line left of the text of the list item is a lazy continuation
        # line, and GitHub keeps its indent in the code span.
        # A line with 4 columns of indent below the paragraph is no indented
        # code but a lazy continuation line too, also when it looks like a
        # fence, as the lines of "```" around "a" and "b".
        for text in (
            "1. `x\n  y`",
            "- `x\n y` " + LONG,
            "- a\n  - `x\n   y` " + LONG,
            "   - x\n    ```\n   a\n   b\n    ```",
            "[a]: /u\n001. x\n    ```\n   a\n   b\n    ```",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # "`x" and "y`" are lazy text of a paragraph in the quote in the
        # list item. markdown-it takes as indent only the indent of the block
        # in the quote that holds that paragraph, and keeps the rest in the
        # code span, and GitHub takes the indent of the item. So the line
        # end stays when the paragraph is directly in the quote, as below
        # "> b" or below a blank line of the quote, or in a list item of the
        # quote whose text column, 2 in "> - b", is left of the indent. It
        # stays below lazy text "--" of the paragraph, below
        # "<span>a</span>", which only looks like an HTML block and starts a
        # paragraph directly in the quote, and below a quote in a list item
        # of the quote, as "c" below "> - > b". Below "> - > b", the lines
        # "|a|" and "|-|" are lazy text of "b" and no table. After a tab and
        # ">", "    - b" with 4 columns of indent is lazy text of "b" in
        # "> > b" too. A quote line left of the text column of the list item
        # that holds the quote above, as "> c" below "- - > - b", starts a
        # new quote in the outer item, and the lines below it are lazy text
        # of "c". Below
        # "> 10. b", "> <span>a</span>", and "> 2. c" in "10. a", "2. c"
        # starts an item with text column 3, and markdown-it keeps 1 column
        # of the indent. A tab and ">       ---" below "- > 10. > - a" is a
        # thematic break in the list item "10.", so "b" below it starts a
        # paragraph directly in the quote. Below "|x|", a paragraph in
        # "10. a" in the quote, "- |a|" starts an item with text column 2.
        # "      ~~~" is lazy text of "b", 4 columns past the item, and no
        # fence. Below "10. a" in the quote, "|-|-|" is no table, and
        # neither is "|-|-|" below it, which is indented 4 columns past the
        # quote. A blank line of the quote ends "- a", so "b" below it is
        # directly in the quote. A ">" less than 4 columns past the text
        # column of "- a" in "- > - - a" starts a quote in that item, which
        # holds "b", and "`x" and "y`" are lazy text of "b". A tab and
        # ">        > > b" below "- > - a" in a quote of the item "-" is lazy
        # text of "a" for GitHub, and markdown-it reads a new quote there.
        for text in (
            "- > a\n  >     b\n      ~~~\n  `x\n  y`\n",
            "- > a\n  >  - > - a\n\t>        > > b\n  `x\n  y`\n",
            "- >10. a\n  >|-|-|\n  >     |-|-|\n\t>     :-\n  `x\n  y`\n",
            "- > > a\n  > >     > a\n  >     -\na|b\n-|-\n",
            "- > - - a\n  >\n  > b\n  `x\n  y`\n",
            "- > - - a\n  > b\n  >     > b\n  `x\n  y`\n",
            "- > - - a\n  > b\n  >       > b\n  `x\n  y`\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        for text in (
            "- a\n  > b\n  `x\n  y`\n",
            "- - a\n    > b\n    `x\n    y`\n",
            "1. a\n   > b\n   `x\n   y`\n",
            "- a\n  > - b\n  >\n  > c\n  `x\n  y`\n",
            "10. a\n    > - b\n    `x\n    y`\n",
            "- a\n  > a\n  > |-|\n  `x\n  y`\n",
            "- a\n  > b\n  --\n  `x\n  y`\n",
            "- a\n  > <span>a</span>\n  `x\n  y`\n",
            "- a\n  > - > b\n  > c\n  `x\n  y`\n",
            "- a\n  > - > b\n  > |a|\n  > |-|\n  `x\n  y`\n",
            "- > > b\n\t>     - c\n  `x\n  y`\n",
            "- - > - b\n  > c\n  `x\n  y`\n",
            "10. - > - b\n\t> c\n    `x\n    y`\n",
            "10. a\n    > 10. b\n    > <span>a</span>\n    > 2. c\n    `x\n    y`\n",
            "- > 10. > - a\n\t>       ---\n\t> b\n  `x\n  y`\n",
            "10. a\n    > 10. a\n    >\n    >     |x|\n    > - |a|\n    `x\n    y`\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # In a list item of the quote with its text column at the indent, as
        # in "> - b" and "> > - b", both parsers take all the indent, also
        # below lazy text of the paragraph, as "c" below "> > - b", "x"
        # below "- > - b", ": x" below "- > - a", and "--", "=", or
        # "$$ x $$" below "> - b", and below a line that goes on in the
        # quote, as "> c" below "- > - b", "> b" and "> > c" below
        # "- > > - a", also with a tab in front, a tab and "> b" or "> - b"
        # below "- > - a", and "$$", "> c", "$$" below "> - b". So do they
        # in a list item of a quote in a list item of the quote, as in
        # "- > - > - a", with a tab after the quote marker, as in
        # "- >\t- a", below "|a|" and "|-|", which are lazy text of "b" in
        # "> > > - b", and in a list item that starts a paragraph in the
        # quote: "- c" below "<span>a</span>", which is no HTML block, and
        # below "|a|" and "|-|" there, "2. b" and "    - b" after a tab and
        # ">" below "- > - a", and "> - c" in a quote in the quote, also
        # after a tab. Below "<span>a</span>", the table in "> > |a|" and
        # "> > |-|" leaves no paragraph open. So do a blank line, "# h", and
        # "---" in the quote after a tab below "- > a", "=" and "--", which
        # are a setext heading, and indented code below a table in the
        # quote. A tab and "> - > - b" below "- > a" start a paragraph in
        # the inner quote. "<span>a</span>" is paragraph text in a list item
        # of the quote, as "> - <span>a</span>", and lazy text of "b" below
        # "> - b", and two such lines go on above "> - c". In a list item
        # whose text starts with a quote, as "- " in "> - > - b", text
        # indented 4 columns past the text column of that item is lazy text
        # of the inner quote, as a tab and ">       - c", or ">       ---"
        # below "> - > 10. a". "<span>a</span>" and "<span>b</span>" go on
        # with the paragraph above them as lazy text, below "> - > - a", in a
        # list item of the quote, as "> - <span>a</span>", and below "> a"
        # on the line of the item, and a list item below them ends that
        # paragraph and starts a new one: "2. c" left of the item that holds
        # the paragraph or its quote, and "- c". "=" and "--" below lazy text
        # of a quote, or left of a list item, are lazy text too. Below
        # "<span>a</span>" and "Key: v" at the start of the quote, "--" makes
        # a setext heading. "|a|" and "|-|" left of the list item that holds
        # the paragraph above are lazy text of it and no table, and below a
        # paragraph in the quote they are a table, which indented code below
        # it ends, as "    c" and "    d". Indented code in the quote, as
        # ">     - a" and ">     b", leaves no paragraph open, and so does a
        # setext heading of "<i>b</i>" and "|a|". A tab and "> <i>b</i>"
        # below "- > - a" go on with "a", and so do "--", or "|a|" and "|-|",
        # below "> <i>b</i>": they are lazy text of "a". So are "=" below
        # ">   <i>b</i>", and a tab and ">     <i>b</i>". Below "> <i>b</i>",
        # "a|b" and "--|--" are a table. A tab and ">     - c" below
        # "> - > - b" start a list item in the list item "- " of the quote.
        # Lazy text "|a|" and "--" below "<i>b</i>" in a list item of the
        # quote, also in a quote of that item, is no table and no heading.
        # Below "> a" and lazy text "b", "|a|" and "|-|" are a table, and
        # below "> - a" and "b", they are lazy text of "a". "    - a" in the
        # quote is text of "<i>a</i>", and "    b" below the blank line is
        # indented code.
        # Below a blank line, a heading, a setext heading, or a table in the
        # quote, no paragraph is open, and the lines are a paragraph in the
        # item, also when the quote starts on the line of the item. A list
        # item, as "2." below "- > b", ends the quote.
        # "c" below lazy text "--" of "> - a" is lazy text of "a" too. A
        # setext heading of "<i>b</i>" leaves no paragraph open above
        # indented code. Below "- > - a" and lazy text "b", "|-|", and "|a|"
        # with "|-|", are lazy text of "a", and "- c" below them starts a
        # list item in the quote. A tab and "> |a|" below "- > a" start a
        # table with "|-|", also with more rows, and a heading, a blank line,
        # indented code, or a list item can be below it, as below a heading
        # or a thematic break there. "a |" and "---" are a table for
        # markdown-it and a heading for GitHub, and "a" ends in both. A tab
        # and ">   |a|" below "- > - a" start a table in the list item with
        # ">   |-|", and are lazy text of "a" with "> |-|".
        # A table in a new quote ends with that quote, and "<i>b</i>" below
        # a table is a row of it. Below a blank line of the quote, the list
        # item "- a" of the quote is still open: "    b" and "  b" are
        # paragraph text in it, also below lazy text "b" of "a", and so is
        # "  |-|". "- b" left of its text column starts a list item in the
        # quote, also below a heading, which ends "- a". Lazy text "--" of
        # "a" goes on with it. Lazy text "|a|" with a lazy delimiter row
        # below it is no table, and neither is "|-|" with one ">" below
        # "> > a". "|-|-|" below "a" has more cells than "a", so it makes no
        # table either, and "--" below it is a setext underline. "<i>b</i>"
        # and "|-|" below "- a" in the quote are lazy text of "a".
        # Below a blank line of the quote, the list items of the quote that
        # hold the paragraph above are still open, and the lines read the
        # same as with no paragraph above them in those items: "b" in
        # "- - a" is paragraph text in the item "- a" of the quote, also
        # below lazy text "b", and "b" below "1. - a" in "1." of the quote.
        # The blank line ends a quote in a list item of the quote, as in
        # "- > - > - a", and that item stays open. A tab and "> " below it
        # make "      b" indented code in that item. "<i>b</i>" is no HTML
        # block, so it starts a paragraph in "- a". "2. b" at the text
        # column of "- a" is text of "a": a list item whose number is not 1
        # does not end a paragraph. In
        # "- > - a", "b", ">       > b" is text of "a" 4 columns past the
        # item. In "- > - > - a", "> b" in the list item of the quote is a
        # line of the quote in that item and lazy text "b" of "a", "-" there
        # is a list item that ends the inner quote, and "# h" there is a
        # heading that ends it. "|a|" with no delimiter row below it is lazy
        # text of "a", and so is "[r]: /u": no reference definition starts
        # in a paragraph. In "- > a", ">     b" in a new quote is indented
        # code, so no paragraph is open at its end, and "`x" starts a
        # paragraph in "-". In "- > > a", the list item "-" with no text in
        # the outer quote ends the inner quote, and "b" in that item starts a
        # paragraph there.
        for text in (
            "- > a\n  > >     b\n  `x\n  y`\n",
            "- > > a\n  > b\n  > -\n  >   b\n  `x\n  y`\n",
            "- > > - > - a\n  > > |a|\n  `x\n  y`\n",
            "- > 10. a\n\t>    [r]: /u\n  `x\n  y`\n",
            "- > - - a\n  >\n  >   b\n  `x\n  y`\n",
            "- > - - a\n  > b\n  >\n  >   c\n  `x\n  y`\n",
            "- > 1. - a\n  >\n  >    b\n  `x\n  y`\n",
            "- > - > - a\n  >\n  >   b\n  `x\n  y`\n",
            "- > - > - a\n\t>\n  >       b\n  `x\n  y`\n",
            "- > - a\n  >\n  >   <i>b</i>\n  `x\n  y`\n",
            "- > - a\n  b\n  >   2. b\n  `x\n  y`\n",
            "- > - a\n  b\n  >       > b\n  `x\n  y`\n",
            "- > - > - a\n  >   > b\n  `x\n  y`\n",
            "- > - > - a\n  >     -\n  `x\n  y`\n",
            "- > - > - a\n  >      # h\n  `x\n  y`\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text.replace("`x\n  y`", "`x y`"))
        for text in (
            "- a\n  > b\n\n  `x\n  y`\n",
            "- a\n  > # h\n  `x\n  y`\n",
            "- a\n  > - b\n  `x\n  y`\n",
            "- a\n  > > - b\n  `x\n  y`\n",
            "- a\n  > [b]\n  > -\n  `x\n  y`\n",
            "- a\n  > |a|\n  > |-|\n  `x\n  y`\n",
            "- a\n  > > - b\n  > c\n  `x\n  y`\n",
            "- > - b\n  > c\n  `x\n  y`\n",
            "- > - b\n  x\n  > c\n  `x\n  y`\n",
            "- > b\n  2.\n  `x\n  y`\n",
            "- a\n  > |a|\n  > |-|\n  --\n  `x\n  y`\n",
            "- a\n  > - b\n  --\n  `x\n  y`\n",
            "- a\n  > - b\n  =\n  `x\n  y`\n",
            "- a\n  > - b\n  $$ x $$\n  `x\n  y`\n",
            "- > - b\n  --\n  `x\n  y`\n",
            "- > > - a\n  > b\n  `x\n  y`\n",
            "- > - a\n\t> b\n  `x\n  y`\n",
            "- > - a\n\t> - b\n  `x\n  y`\n",
            "- > |a|\n  > |-|\n  > c\n  `x\n  y`\n",
            "- > [b]\n  > -\n  --\n  `x\n  y`\n",
            "- > - a\n  : x\n  `x\n  y`\n",
            "- > > - a\n  > > c\n  `x\n  y`\n",
            "- > - > - a\n  --\n  `x\n  y`\n",
            "- >\t- a\n  --\n  `x\n  y`\n",
            "- > > - a\n\t> > c\n  `x\n  y`\n",
            "- a\n  > - b\n  $$\n  > c\n  $$\n  `x\n  y`\n",
            "- a\n  > > > - b\n  > > |a|\n  > > |-|\n  `x\n  y`\n",
            "- a\n  > <span>a</span>\n  > - c\n  `x\n  y`\n",
            "- > - a\n\t> 2. b\n  `x\n  y`\n",
            "- > - a\n\t>     - b\n  `x\n  y`\n",
            "- > - b\n  > |a|\n  > |-|\n  > > - c\n  `x\n  y`\n",
            "- > - b\n\t> > - c\n  `x\n  y`\n",
            "- > <span>a</span>\n\t> > - c\n  `x\n  y`\n",
            "- a\n  > <span>a</span>\n  > > |a|\n  > > |-|\n  `x\n  y`\n",
            "- > a\n\t>\n  `x\n  y`\n",
            "- > a\n\t> # h\n  `x\n  y`\n",
            "- > a\n\t> ---\n  `x\n  y`\n",
            "- > a\n\t> - > - b\n  `x\n  y`\n",
            "- a\n  > - <span>a</span>\n  `x\n  y`\n",
            "- a\n  > - b\n  > <span>a</span>\n  `x\n  y`\n",
            "- a\n  > <span>a</span>\n  > <span>a</span>\n  > - c\n  `x\n  y`\n",
            "- a\n  > =\n  > --\n  `x\n  y`\n",
            "- a\n  > |a|\n  > |-|\n  >     - c\n  `x\n  y`\n",
            "- a\n  > a\n\t> - > - b\n\t>       - c\n  `x\n  y`\n",
            "- > - > 10. a\n\t>       ---\n\t> b\n  `x\n  y`\n",
            "- a\n  > - > - a\n  > <span>a</span>\n  `x\n  y`\n",
            "- a\n  > - a\n  > <span>a</span>\n  > 2. c\n  `x\n  y`\n",
            "- > > a\n  > <span>a</span>\n  > 2. c\n  `x\n  y`\n",
            "- > a\n  > <span>a</span>\n  > <span>b</span>\n  > - c\n  `x\n  y`\n",
            "- a\n  > - <span>a</span>\n  > <span>a</span>\n  > 2. c\n  `x\n  y`\n",
            "- a\n  > > - a\n  > b\n  > =\n  > --\n  `x\n  y`\n",
            "- a\n  > - <span>a</span>\n  > =\n  > --\n  `x\n  y`\n",
            "- a\n  > <span>a</span>\n  > Key: v\n  > --\n  `x\n  y`\n",
            "- > <span>a</span>\n  > Key: v\n  > --\n  `x\n  y`\n",
            "- a\n  > - a\n  > |a|\n  > |-|\n  >     c\n  > d\n  `x\n  y`\n",
            "- a\n  > - <span>a</span>\n  > |a|\n  > |-|\n  >     c\n  > d\n  `x\n  y`\n",
            "- a\n  > > - a\n  > |a|\n  > |-|\n  >     - c\n  `x\n  y`\n",
            "- a\n  > a\n  > | a   |\n  > |-----|\n  >     c\n  >     d\n  `x\n  y`\n",
            "- > <span>a</span>\n  > |a|\n  > |-|\n  >     - c\n  `x\n  y`\n",
            "- > 10. a\n  >\n  >     |x|\n  > - |a|\n  `x\n  y`\n",
            "- a\n  >     - a\n  >     b\n  `x\n  y`\n",
            "- a\n  > <i>b</i>\n  > |a|\n  > =\n  `x\n  y`\n",
            "- > - a\n\t> <i>b</i>\n  `x\n  y`\n",
            "- > - a\n  > <i>b</i>\n  > --\n  `x\n  y`\n",
            "- > - a\n  > <i>b</i>\n  > |a|\n  > |-|\n  `x\n  y`\n",
            "- a\n  > - > - b\n\t>     - c\n  `x\n  y`\n",
            "- > a\n  > <i>b</i>\n  > a|b\n  > --|--\n  `x\n  y`\n",
            "- > - a\n  >   <i>b</i>\n  > =\n  `x\n  y`\n",
            "- > - a\n\t>     <i>b</i>\n  `x\n  y`\n",
            "- a\n  > - a\n  > <i>b</i>\n  > |a|\n  > --\n  `x\n  y`\n",
            "- a\n  > - > - a\n  > <i>b</i>\n  > |a|\n  > --\n  `x\n  y`\n",
            "- a\n  > - > - a\n  > <i>b</i>\n  > --\n  `x\n  y`\n",
            "- > a\n  b\n  > |a|\n  > |-|\n  `x\n  y`\n",
            "- a\n  > - a\n  b\n  > |a|\n  > |-|\n  `x\n  y`\n",
            "- > <i>a</i>\n  >     - a\n  >\n  >     b\n  `x\n  y`\n",
            "- a\n  > - a\n  > --\n  > c\n  `x\n  y`\n",
            "- a\n  > <i>b</i>\n  > --\n  >     c\n  `x\n  y`\n",
            "- > - a\n  b\n  > |-|\n  `x\n  y`\n",
            "- > - a\n  b\n  > |a|\n  > |-|\n  > - c\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  > |b|\n  > c\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  >  |-|\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  > # b\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  >\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  >     b\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  > - b\n  `x\n  y`\n",
            "- > a\n\t> # h\n  > - b\n  `x\n  y`\n",
            "- > a\n\t> ---\n  >\n  `x\n  y`\n",
            "- > a\n\t> ---\n  >     b\n  `x\n  y`\n",
            "- > a\n\t> a |\n  > ---\n  `x\n  y`\n",
            "- > - a\n\t>   |a|\n  >   |-|\n  `x\n  y`\n",
            "- > - a\n\t>   |a|\n  > |-|\n  `x\n  y`\n",
            "- > a\n\t> > |a|\n  > > |-|\n  `x\n  y`\n",
            "- > a\n\t> |a|\n  > |-|\n  > <i>b</i>\n  `x\n  y`\n",
            "- > a\n  > |a|\n  > |-|\n  > <i>b</i>\n  `x\n  y`\n",
            "- > - a\n\t>\n  >\n  >     b\n  `x\n  y`\n",
            "- > - a\n  b\n  >\n  >     b\n  `x\n  y`\n",
            "- > - a\n  >\n  >   b\n  `x\n  y`\n",
            "- > - a\n\t>\n  >   |-|\n  `x\n  y`\n",
            "- > - a\n\t>\n  > - b\n  `x\n  y`\n",
            "- > - a\n\t> # h\n  > - b\n  `x\n  y`\n",
            "- > - a\n\t> --\n  > b\n  `x\n  y`\n",
            "- > - a\n\t>     b\n  > |a|\n  > |-|\n  `x\n  y`\n",
            "- > > a\n\t> |-|\n  > - b\n  `x\n  y`\n",
            "- > a\n\t> |-|-|\n  > - b\n  `x\n  y`\n",
            "- > a\n  b\n  > --\n  `x\n  y`\n",
            "- a\n  > a\n  > |-|-|\n  > --\n  `x\n  y`\n",
            "- a\n  > - a\n  > <i>b</i>\n  > |-|\n  `x\n  y`\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text.replace("`x\n  y`", "`x y`"))
        # "a|b" and "--|--" at the text column of "- a" in the quote are a
        # table in that list item, below lazy text "b" of "a".
        text = "- a\n  > - a\n  b\n  >   a|b\n  >   --|--\n  `x\n  y`\n"
        for width in (10, 80):
            with self.subTest(text=text, width=width):
                self.assertEqual(
                    reflow(text, width), "- a\n  > - a\n  b\n  >   | a   | b   |\n  >   |-----|-----|\n  `x y`\n"
                )
        # Below a blank line of the quote, "|a|" and "|-|" are a table
        # directly in the quote, and the lines below the quote are a
        # paragraph in the item.
        text = "- > - a\n  b\n  >\n  > |a|\n  > |-|\n  `x\n  y`\n"
        for width in (10, 80):
            with self.subTest(text=text, width=width):
                self.assertEqual(reflow(text, width), "- > - a\n  b\n  >\n  > | a   |\n  > |-----|\n  `x y`\n")
        # "2." ends the quote also when its indent is the text column of the
        # list item that holds it. A tab and ">" left of the text column of
        # "- > > b" start a new quote in "10.", and "    - c" there is
        # indented code, so no paragraph is open.
        for text in ("10. a\n    > b\n    2.\n    `x\n    y`\n", "10. - > > b\n\t>     - c\n    `x\n    y`\n"):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text.replace("`x\n    y`", "`x y`"))
        # For each line with a backtick, the script finds the list item
        # that holds the line, out of all the items that are open. The
        # search reads no item right of the indent of the line, so the run
        # time stays linear below many nested list items.
        linear_reflow(self, lambda count: "- " * count + "a\n" + "Key: `x`\n" * count, 12800)
        # An ATX heading at column 0 ends the paragraph for both parsers, so
        # the text below it wraps. With no backtick in the line of four spaces
        # and "# a", no code span can start there either.
        for above, below, wrapped in (
            ("   - x\n    ```\n# End\n", "alpha beta gamma delta epsilon", "alpha beta gamma\ndelta epsilon"),
            ("   - x\n    # a\n---\n", "alpha beta gamma delta epsilon", "alpha beta gamma\ndelta epsilon"),
            (
                "- a\n     - x\n      # a\n    # End\n",
                "  alpha beta gamma delta epsilon",
                "  alpha beta gamma\n  delta epsilon",
            ),
        ):
            with self.subTest(text=above):
                self.assertEqual(reflow(above + below, width=20), above + wrapped)
        # The outer list item holds a lazy line with its indent, and takes
        # that indent. So no indent is left for the code span.
        self.assertEqual(
            reflow("- a\n  - `x\n  y` word word word word", width=14),
            "- a\n  - `x y` word\n    word word\n    word",
        )

    def test_escaped_backtick_does_not_open_a_code_span(self) -> None:
        text = "\\` x `a \n b`"
        self.assertEqual(reflow(text), text)
        result = reflow("the \\` character and " + LONG)
        self.assertTrue(all(len(line) <= 80 for line in result.split("\n")))

    def test_block_that_does_not_close_a_code_span_or_a_tag_is_unchanged(self) -> None:
        # The "Key: value" line ends the block, but the code span or the tag
        # goes on below it.
        for text in (
            "`a \nKey: value\n b`",
            "word " * 12 + '<a href="some > file name\nKey: value\n z.md">link</a>',
        ):
            with self.subTest(text=text[:12]):
                self.assertEqual(reflow(text), text)

    def test_code_span_over_two_lines_is_joined(self) -> None:
        self.assertEqual(reflow("`a\nb` and c"), "`a b` and c")

    def test_first_line_does_not_become_another_block(self) -> None:
        # A line must not end with the backslash, so "x\" moves down. The
        # first word alone on the first line would be a thematic break.
        for head in ("***", "---", "_ _ _"):
            with self.subTest(head=head):
                text = head + " x\\ " + "b" * 74 + " *"
                self.assertEqual(reflow(text), text)
        # With its list marker, "* **" is a thematic break too. At the start
        # of the document, "+++" opens frontmatter.
        for text in ("* ** " + "b" * 76, "+++ " + "b" * 80 + "\n\n+++\n"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # A line of "=" or "--" with no paragraph above it is text.
        for head in ("=", "===", "--"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + " " + "b" * 80), head + "\n" + "b" * 80)

    def test_wide_gap_is_narrowed_when_the_word_then_fits(self) -> None:
        # 78 columns, two spaces, one character: 81 columns with the gap, 80 with one space.
        result = reflow("aaaa " * 15 + "bb.  X")
        self.assertEqual(result, "aaaa " * 15 + "bb. X")
        self.assertEqual(reflow(result), result)

    def test_wide_gap_at_a_moved_word_gives_a_stable_result(self) -> None:
        # With the gap, "-" does not fit on the first line, and a line must
        # not start with "- c". So "b" moves down, and the gap is gone. With
        # one space, "b -" fits on the first line, as in a second run.
        result = reflow("a" * 75 + "   b - c")
        self.assertEqual(result, "a" * 75 + " b -\nc")
        self.assertEqual(reflow(result), result)
        # Here each new run moves other words: no line can start with "1."
        # or end with a backslash.
        result = reflow(("ccc 1. ccc    x\\   bb    " * 5).rstrip(), width=40)
        self.assertEqual(reflow(result, width=40), result)

    def test_text_that_wraps_in_another_way_on_each_run_stays(self) -> None:
        # "#" and "+" must not start a line. The first run gives "a a" /
        # "ccc #  bb" / "bb   a +". A second run sees one space after "ccc"
        # and after "bb", and gives "a a ccc #" / "bb bb" / "a +". A third
        # run gives "a a ccc #" / "bb bb a +". So the lines stay as they are.
        text = "a a   ccc #  bb bb   a +"
        self.assertEqual(reflow(text, width=10), text)

    def test_link_destination_in_angle_brackets_stays_on_one_line(self) -> None:
        link = "[doc](<my long file name.md>)"
        result = reflow("aaaa " * 12 + "see " + link + " for details.")
        self.assertIn(link, result)

    def test_angle_destination_over_a_line_end_stays(self) -> None:
        # A line end in angle brackets makes them no destination. Joined
        # with a space, the lines would make a link.
        for text in ("[x](<a\nb>)", "a b c [x](<a\nb>) d e f", "![x](<a\nb\nc>) d", "[x](\n<a\nb>)"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), text)
        # A wrap does not put a line end in a destination, as that would
        # make it no destination.
        for text, width in (("[x]( <1 2>)", 8), ("[x](<1\\> 2>)", 10), ("[x](\v<1 2>)", 8)):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # The script checks the lazy lines apart from the quote, and the
        # "](" or the "[" is in the quote.
        for text in ("> [x](\n<1\n2>)", "> [x\ny](<1\n2>)"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=20), text)
        # The script reflows the text of a quote and a list item apart from
        # the line above it, and the "[" or the "](" is in that line.
        for text, width in (
            ("> a\n[x](\n> <1 2>)", 7),
            ("> a\n[x](\n> <1\n> 2>)", 20),
            ("- > [x](\n  > <1 2>)", 8),
            ("> > a\n[x](\n> > <1 2>)", 9),
            ("a [x\n2. y](<1\n2>)", 20),
            ("#\v[x](\n<1\n2>)", 20),
            ("> [x](\n> \v\n<1 2>)", 3),
            ("> [!NOTE] [x](\n> <1\n> 2>)", 80),
            ("> [!NOTE] ][x\n> y](<1\n> 2>)", 80),
            ("> [!NOTE] [x\\]\n> y](<1\n> 2>)", 80),
            ("> [!NOTE] ![x\n> y](<1\n> 2>)", 80),
            ('> [!NOTE] [x](u "a)\n> b c d e f")', 10),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # The destination starts in a line above, or it ends in a line
        # below that the script keeps.
        for text, width in (
            ("> [x](<1\\\n2 3>)", 3),
            ("> [x](<1\\\n> 2\\\n3 4>)", 3),
            ("> [x](<1\\>\\\n2 3>)", 3),
            ("[x]( <1 2 3 4 5\\\nKey: 3>)", 10),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # With no "<" open above it, a hard break does not keep the lines
        # below it. The script reads the "<" in the output, so a wrap that
        # moves it gives the same output in a second run.
        self.assertEqual(reflow("> a\\\nb c d e f g h", width=10), "> a\\\nb c d e f\ng h")
        out = reflow("`<b` c d e f\\\n* g h i j k l", width=8)
        self.assertEqual(out, "`<b` c d\ne f\\\n* g h i\n  j k l")
        self.assertEqual(reflow(out, width=8), out)
        # One link must not take the place of another.
        self.assertEqual(reflow("[x]( <1 2>) [y](<1\n2>)", width=8), "[x]( <1 2>) [y](<1\n2>)")
        # In these inputs no "](" is above the brackets, so they start no
        # destination.
        for text in ("x\n\n<1 2 3 4 5 6>", "\t\n<1 2 3 4 5 6>", "# h\n<1 2 3 4 5 6>", "> a\n<1 2 3 4 5 6>"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), text.replace(" 6>", "\n6>"))
        # An escaped "[" or "]", text after the brackets, or a title with no
        # space before it makes no link.
        self.assertEqual(reflow("\\[x](<1\n2>)"), "\\[x](<1 2>)")
        self.assertEqual(reflow("[x\\](<1\n2>)"), "[x\\](<1 2>)")
        self.assertEqual(reflow("> [x\\](\n<1\n2>)"), "> [x\\](\n<1 2>)")
        self.assertEqual(reflow("[x]( <1 2> z)", width=8), "[x]( <1\n2> z)")
        self.assertEqual(reflow('[x](<1\n2>"t")'), '[x](<1 2>"t")')
        # A backslash escapes the line end, and the lines can wrap. The
        # indent of a list item is no text of the destination, but GitHub
        # keeps the indent of a lazy line.
        self.assertEqual(reflow("[x](<u\\\nv>) a b c d e f", width=10), "[x](<u\\\nv>) a b c\nd e f")
        self.assertEqual(reflow("- [x](<u\\\nv>) a b c d e f", width=10), "- [x](<u\\\n  v>) a b\n  c d e f")
        self.assertEqual(reflow("- [x](<u\\\n v>)"), "- [x](<u\\\n v>)")
        # With no "[" before it, it is no link.
        self.assertEqual(reflow("a ](<1\n2>)"), "a ](<1 2>)")
        # At the end of the document, no ")" can follow the brackets.
        self.assertEqual(reflow("[x](<1\n2>"), "[x](<1 2>")
        self.assertEqual(reflow("> [x](<1\n> 2>"), "> [x](<1 2>")
        self.assertEqual(reflow("[x]( <1 2 3 4 5", width=8), "[x]( <1\n2 3 4 5")
        # The same holds for the rest of a destination that starts above.
        self.assertEqual(reflow("> [x](<a\\\nb c d e f", width=8), "> [x](<a\\\nb c d e\nf")
        self.assertEqual(reflow("a <b\\\n* c d e f g h", width=10), "a <b\\\n* c d e f\n  g h")
        # A title of an alert with a link that ends in it, a vertical tab
        # with no "](" above it, and a vertical tab that a wrap moves do not
        # keep the lines.
        for text in (
            "> [!NOTE] [optional]\n> a b c d e f",
            "> [!NOTE] [docs](https://example.com)\n> a b c d e f",
            "> [!NOTE] [docs](https://example.com).\n> a b c d e f",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), text.replace(" e f", "\n> e f"))
        # The paragraph of the title ends above a list item, so the indent
        # that a wrap gives to a line of the item does not keep the lines.
        self.assertEqual(
            reflow("> [!NOTE] t\n> - [x](<a\\\n> b>) a b c d e f", width=12),
            "> [!NOTE] t\n> - [x](<a\\\n>   b>) a b\n>   c d e f",
        )
        self.assertEqual(reflow("> \v\n<1 2 3 4 5 6>)", width=10), "> \v\n<1 2 3 4 5\n6>)")
        out = reflow("a \v b c d e\n> <1 2 3 4 5>", width=10)
        self.assertEqual(out, "a \v b c d\ne\n> <1 2 3 4\n> 5>")
        self.assertEqual(reflow(out, width=10), out)

    def test_indent_after_an_escaped_line_end_in_a_destination_stays(self) -> None:
        # markdown-it reads a backslash before a line end as an escape in a
        # link destination, and the indent of the next line as text there,
        # which ends the destination. Without the indent, "v)" would go on
        # with the destination and make a link.
        for text in (
            "[x](\\\n a)",
            "[x](u\\\n v)",
            "[x](u\\\n\tv)",
            "[x](\\<1\\\n 2>)",
            "a [x](u\\\n v) b c d e",
            "- [x](u\\\n   v)",
            "> [x](u\\\n>  v)",
            "[x](a(b\\\n c)d)",
            "[a](u)[x]( u\\\n v)",
            "> [!NOTE] [x](u\\\n>  v)",
            "[x](u\x00\\\n v)",
            "[`x]`](u\\\n v)",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # The destination can start in a line above the block, as in a
        # quote above lazy lines, also when the "](" ends that line, and
        # in a list item where markdown-it removes the indent of the item.
        for text in (
            "> [x](u\\\nv\\\n w)",
            "> [x](u\\\nv\\\n w) a",
            "> [x](\nu\\\n v)",
            "> - [x](u\\\n m\\\n   v)",
            "> [x](\na\\\n\v)",
            "> [x](\n> u\\\nv\\\n w)",
            "> - [x\n y](u\\\n   v)",
            "> - [x\n    y\n z](u\\\n   v)",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=8), text)
        # Both parsers read "    - b", "    2)", and "    </pre>" as lazy
        # text of the paragraph of "1.   a", and the lines below them too.
        # The script reads a list item or indented code there. markdown-it
        # takes 5 columns, the indent of the item, from "      v)", and the
        # space that is left ends the destination.
        for line in ("    - b", "    -", "    2)", "    </pre>", "    <b>"):
            for text in ("1.   a\n" + line + "\n [x](\\\n      v)", "1.   [\n" + line + "\n ](\\\n      v)"):
                with self.subTest(text=text):
                    self.assertEqual(reflow(text, width=8), text)
                    self.assertEqual(reflow(text, width=80), text)
        # Below "     <b>x</b>", the script does not know the block of the
        # lines, and they can be lazy text of the paragraph of "1.   a".
        text = "1.   a\n     <b>x</b>\n    - b\n [x](\\\n      v)"
        self.assertEqual(reflow(text, width=8), text)
        self.assertEqual(reflow(text, width=80), text)
        # With no line end in a destination, the lines below such a line
        # wrap.
        self.assertEqual(reflow("1.   a\n    - b\nc\n      d", width=80), "1.   a\n    - b\nc d")
        # Lazy text of a quote with no list item in it takes no indent from
        # the quote, and a vertical tab after a "](" is no space for
        # markdown-it, so these lines wrap.
        self.assertEqual(reflow("> a\n[x](u\\\n v w) a b c d", width=8), "> a\n[x](u\\\nv w) a b\nc d")
        self.assertEqual(reflow("> [x](\v\n> u\\\n v) [a](b)", width=8), "> [x](\v\n> u\\\n v)\n [a](b)")
        # The indent before a destination at the start of a line is no text
        # of it, and a wrap keeps the indent of the first line.
        self.assertEqual(reflow("> [x](\n   u) a b", width=7), "> [x](\n   u) a\n   b")
        # An indent that the block takes is no text, and the lines wrap.
        self.assertEqual(reflow("[x](u\\\nv) a b c d e f", width=10), "[x](u\\\nv) a b c d\ne f")
        self.assertEqual(reflow("- [x](u\\\n  v) a b c d e f", width=10), "- [x](u\\\n  v) a b c\n  d e f")
        # Where no destination goes on over the line end, the indent is no
        # text of one, and the lines wrap: the ")" ends the destination, the
        # "[" is escaped, no ")" or title follows the destination, or the
        # document ends.
        for text, out in (
            ("[x](u)\\\n v a b c d e f", "[x](u)\\\nv a b c d\ne f"),
            ("\\[x](u\\\n v) a b c d e f", "\\[x](u\\\nv) a b c d\ne f"),
            ("[x](u\\\n v w) a b c d e f", "[x](u\\\nv w) a b c\nd e f"),
            ("a b c d e [x](u\\\n v", "a b c d e\n[x](u\\\nv"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=10), out)
        self.assertEqual(reflow("> [x\\](u\\\nv\\\n w)"), "> [x\\](u\\\nv\\\nw)")

    def test_link_title_stays_as_it_is(self) -> None:
        # Each space and each line end in a link title is text of the title.
        # A link with a simple title moves down as one word.
        for link in ('[x](url "a  b")', "[x](url 'a  b')", "[x](url (a  b))", '![x](<a b> "c  d")'):
            text = "a" * 66 + " " + link + " end"
            self.assertEqual(reflow(text), "a" * 66 + "\n" + link + " end")
        # Other lines stay as they are when a line end would be in a title.
        for text in (
            "a" * 66 + ' [x](url "a \\"  b") end',
            "a" * 66 + ' [x](url "the `a`  b") end',
            'see [x](url "a\nb") and ' + ("aaaa " * 15).rstrip(),
            '[x](url "a\nb\\\nc")',
            '[x](a(b(c(d(e)))) "a\nb")',
            # The script keeps the "Key: value" line in the title.
            '[x](url "a\nb\nKey: value\nc")',
            # GitHub ends the destination "u\" at the space, as a backslash
            # before a space escapes nothing, and reads the title after it.
            '[x](u\\ "a\nb")',
            '[x](u\\ "a\nb") c d e f g h',
            '[x](u\\ "a (b) c\nd")',
            # GitHub reads a vertical tab or a form feed before a title as
            # space.
            '[x](u\\ \v"a\nb")',
            '[x](u \f"a\nb")',
            # The title of the inner link stays, though the outer link has
            # no title that ends.
            '[x](u\\ "[y](v "a\nb")',
            '![x](u\\ "![y](v "a\nb")',
            '[x](u\\ "[y](v\\ "a\nb")',
            '[[a](b)](u\\ "[y](v\\ ")\na")',
            # For GitHub, a "(" that no ")" closes is text of the
            # destination, and a title ends at its last quote when each
            # quote in it has a backslash before it.
            '[x](u( "a\nb")',
            '[x](u\\ "a\nb\\")\\',
            # The script reads "<c" as the start of an HTML block, so it
            # checks the lines above it with no end of the title.
            '[x](u\\ "a\nb\n<c")',
            '[x](u\\ "a\\"\nb\n<c")',
            '[x](u\\ "a\\")\nb\n<c")',
        ):
            self.assertEqual(reflow(text), text)
        # A destination that is not in angle brackets includes a vertical
        # tab, "<u>\" is no destination, a destination has at most 32 open
        # parentheses, and a link ends with a ")", so these have no title.
        for text in (
            '[x](u\v"a\nb")',
            '[x](u\\ "a\nb" junk)',
            '[x](<u>\\ "a\nb")',
            "[x](u" + "(" * 33 + ' "a\nb")',
        ):
            self.assertEqual(reflow(text), text.replace("\n", " "))
        for text in ('[x]( url "a  b")', '[x](a>b "a  b")', '[x](a(b(c)) "a  b")'):
            self.assertEqual(reflow(text, width=12), text)
        # A line end between the destination and the title is not text.
        self.assertEqual(reflow('[x](<a\\>b> "a  b")', width=12), '[x](<a\\>b>\n"a  b")')
        # The backticks after the destinations open code spans, and the "<"
        # opens an HTML tag.
        self.assertEqual(reflow("[x](url)`a  b`", width=13), "[x](url)`a  b`")
        self.assertEqual(reflow('\\[x](url` "a") b  c`', width=17), '\\[x](url` "a") b  c`')
        text = "\\[x](url \"<a title='a\") b  c'>text</a>"
        self.assertEqual(reflow(text, width=25), "\\[x](url\n\"<a title='a\") b  c'>text</a>")

    def test_indent_of_a_line_in_a_link_title_stays_where_it_is_text(self) -> None:
        # The script can break a title with a "<" or a backtick at its line
        # end, and then the line below takes the indent of the block. But
        # markdown-it keeps the indent right of the text column of the block
        # in the title: the 3 spaces right of "aaaa", and the space after
        # "> ". GitHub keeps the indent of a lazy line in it: the space in
        # front of "r" below "- aaaa", "- b", and "> b". In lazy text of a
        # quote in a list item, markdown-it keeps the indent of the item in
        # the title too, so "r" with no indent below "aaaa" keeps none.
        for text, width in (
            ('- aaaa [a](u "< q\n     r")\n', 20),
            ('- aaaa [a](u "< q\n r")\n', 20),
            ('> aaaa [a](u "< q\n>  r")\n', 20),
            ('- a\n    - b\n[a](u "< q\n r")\n', 10),
            ('- a\n    - b\n[a](u "< q\n r")\n', 20),
            ('> b\n[a](u "< q\n r")\n', 10),
            ('- a\n  > b\n  aaaa [a](u "< q\nr")\n', 20),
        ):
            with self.subTest(text=text, width=width):
                self.assertEqual(reflow(text, width=width), text)
        # The indent that the list item "- a" takes, or no indent, is no text
        # of the title, so the line below can take the indent of the block.
        for line in ("r", "  r"):
            with self.subTest(line=line):
                self.assertEqual(
                    reflow('- a\n    - [a](u "< q\n' + line + '") b c d e\n', width=10),
                    '- a\n    - [a](u\n      "< q\n      r")\n      b c\n      d e\n',
                )

    def test_image_alt_text_stays_as_it_is(self) -> None:
        # markdown-it puts each space and each line end of an alt text in the
        # alt attribute of the image, so an image moves down as one word.
        images = (
            "![Coverage Status](badge.svg)",
            "[![Build  Status](b.svg)](url)",
            '![a  b](x "c  d")',
            "![a \\] b][ref]",
            # Brackets in balanced pairs are text of the alt text.
            "![a [b] c](x.png)",
            "![a [b [c] d] e](x.png)",
        )
        for image in images:
            text = "a" * 66 + " " + image + " end"
            self.assertEqual(reflow(text), "a" * 66 + "\n" + image + " end")
        # Other lines stay as they are when a line end would be in an alt
        # text with a code span, or when the alt text has a line end.
        for text in (
            "a" * 66 + " ![a `b` c](x.png) end",
            "see ![a\nb](x.png) and " + ("aaaa " * 15).rstrip(),
            "![a [b]\nc](x.png)",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # markdown-it reads a code span, an HTML tag, or a link in an alt
        # text as one token, so a "]" in one does not end the alt text.
        # GitHub ends the alt text at the "]" that balances the "[" of the
        # image also when the brackets are 33 deep.
        for text, width in (
            ("x ![a `]` b c](x.png)", 10),
            ('x ![a <i x="]"> b c](x.png)', 15),
            ("![\\ [b](x]) c](x.png)", 10),
            ('x ![a [b](y "]") c](x.png)', 10),
            ("![a " + "[" * 33 + "b" + "]" * 33 + "    c](x.png)", 80),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)

    def test_lines_between_kept_lines_in_a_span_stay(self) -> None:
        # The script keeps each "Key: value" line, so "b" and "c" are a block
        # of their own. They are in a link title, an attribute value, a code
        # span, an alt text, or a "code" element in HTML, where the line end,
        # and the space before it, are text.
        for text in (
            '[x](url "a\nKey: value\nb\nc\nKey: value\nd")',
            'see <a title="a\nKey: value\nb\nc\nKey: value\nd">x</a>',
            "see `a\nKey: value\nb \nc\nKey: value\nd`",
            # The backtick in the attribute value opens no code span.
            'see <a title="`">x</a> and `a\nKey: value\nb \nc\nKey: value\nd`',
            "see ![a\nKey: value\nb\nc\nKey: value\nd](x.png)",
            "see ![a [x]\nKey: value\nb\nc\nKey: value\nd][r]",
            # The "]" in the code span does not end the alt text.
            "see ![a `]`\nKey: value\nb\nc\nKey: value\nd](x.png)",
            "see <code>a\nKey: value\nb\nc\nKey: value\nd</code>",
        ):
            self.assertEqual(reflow(text, width=20), text)
        # The script wraps "b  c" as a block of its own below the quote.
        # GitHub and markdown-it read it as lazy text of the quote, in the
        # alt text.
        text = "> ![a `]`\nb  c](x.png)"
        self.assertEqual(reflow(text, width=10), text)
        # A line with a ">" below the lazy line goes on with the paragraph of
        # the quote, and with the alt text.
        text = "> ![a\nb\n> c  d](x.png)"
        self.assertEqual(reflow(text, width=10), text)
        # Read as one region, the lines have a code span from the first
        # backtick to the backtick in the title, and the title below the
        # quote lines that end the quote paragraph is not found.
        title = '> [x](url "a`b\nc\nd")'
        for text in ("> `\n---\n" + title, ">     `\nb\n" + title, "> `\nb\n> > next\n" + title):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=20), text)
        # Each list item is a paragraph of its own, so the "<" and the ">"
        # make no tag.
        text = "- <a\n- ordinary words that wrap\n- b>"
        self.assertEqual(reflow(text, width=20), "- <a\n- ordinary words\n  that wrap\n- b>")
        # The quote holds the code span "foo bar", so its last backtick
        # opens no code span with the lazy line below, and that line wraps
        # on the first run. A title that starts in a quote can go on in the
        # lazy lines below it. A blank quote line and a heading end the
        # paragraph, so the backtick above opens no code span with the title.
        for text in ('> [x](url "a\nb\nc")', '> `\n>\n> [x](url "a`b\nc\nd")', '> # `\n> [x](url "a`b\nc\nd")'):
            self.assertEqual(reflow(text), text)
        # After the wrap, a ">" is between the destination and the title.
        # markdown-it reads the text of the quote without it, so the title
        # still goes on in the lazy lines, and a second run keeps them.
        text = '> [x](url\n> "a\nb\nc")'
        self.assertEqual(reflow('> [x](url "a\nb\nc")', width=10), text)
        self.assertEqual(reflow(text, width=10), text)
        text = reflow("> Use `foo\n> bar` here.\nlazy `code` " + LONG)
        words = " ".join(["word"] * 13) + "\n" + " ".join(["word"] * 16) + "\nword"
        self.assertEqual(text, "> Use `foo bar` here.\nlazy `code` " + words)

    def test_span_across_a_line_that_only_the_script_reads_as_a_block(self) -> None:
        # markdown-it and GitHub read "#" and a non-breaking space, a number
        # with a fullwidth digit, and a fence after a non-breaking space as
        # text. So an alt text or a link title goes on across such a line,
        # and the lines below it stay as they are.
        for middle in ("#\u00a0x", "\uff11. x", "\u00a0```\nc\n\u00a0```"):
            for span in ("![a\n" + middle + "\nd e f](x.png)", '[l](u\n"a\n' + middle + '\nd e f")'):
                for prefix, indent in (("", ""), ("> ", "> "), ("- ", "  ")):
                    text = prefix + span.replace("\n", "\n" + indent)
                    with self.subTest(text=text):
                        self.assertEqual(reflow(text, width=3), text)

    def test_span_in_a_quote_that_opens_in_a_list_item(self) -> None:
        # The quote opens after the list marker, and its paragraph goes on in
        # the quote lines below. The script reads the quote lines as a block
        # of their own, and it keeps the "Key: b" line. The lines below it
        # are in the alt text or the title.
        for prefix, indent in (("- ", "  "), ("1. ", "   ")):
            for span in ('[l](u\n"a\nKey: b\nd e f")', "![a\nKey: b\nd e f](x.png)", '[l](u\n"a\n#\u00a0x\nd e f")'):
                text = prefix + "> " + span.replace("\n", "\n" + indent + "> ")
                with self.subTest(text=text):
                    self.assertEqual(reflow(text, width=8), text)
        # The title starts on the first line of the quote block, so the
        # script keeps the block, and the title keeps its spaces.
        self.assertEqual(reflow('- > [x](url\n  > "a b c d")', width=6), '- > [x](url\n  > "a b c d")')
        # A quote line left of the ">" of the item is outside the item, and
        # "2." cannot start a list below a paragraph. Then the line with the
        # title starts a quote of its own, and the backtick above opens no
        # code span with the backtick in the title.
        for text in (
            '- > `\n> [x](url "a`b\nc\nd")',
            '- > `\n  > word\n> [x](url "a`b\nc\nd")',
            'prior\n2. > `\n   > [x](url "a`b\nc\nd")',
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_tag_after_a_backtick_in_a_link_destination_keeps_its_line_ends(self) -> None:
        # The parsers read "[x](`)" as a link, so its "`" starts no code
        # span, and the tag after it goes on past "Key: v", which the script
        # reads as a block of its own. The line ends in the quoted value of
        # the tag stay, also after a title, an image, or a line end in the
        # link, and with more lines of the tag below "Key: v".
        for text in (
            '[x](`) <i title="`d\nb\nKey: v">z</i>\n',
            '[x](` "t") <i title="`d\nb\nKey: v">z</i>\n',
            '![x](`) <i title="`d\nb\nKey: v">z</i>\n',
            '[x](\n`) <i title="`d\nb\nKey: v">z</i>\n',
            '[x](`) <i title="`d\nb\nKey: v\nc d">z</i>\ne\n',
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # A code span that starts before the "]" holds "](u`)", which is
        # then no link, so the paragraph wraps.
        self.assertEqual(
            reflow("prefix `[x](u`) tail words words words words", 20),
            "prefix `[x](u`) tail\nwords words words\nwords",
        )

    def test_wide_characters_count_as_two_columns(self) -> None:
        cell = CJK_HELLO[:2]  # 4 columns
        text = " ".join([cell] * 30)
        lines = reflow(text).split("\n")
        # 16 cells need 16 * 4 + 15 = 79 columns; 17 cells need 84.
        self.assertEqual(lines[0], " ".join([cell] * 16))


class BlockTests(unittest.TestCase):
    def assert_unchanged(self, text: str) -> None:
        self.assertEqual(reflow(text), text)

    def test_frontmatter_and_nested_fences_are_unchanged(self) -> None:
        for marker in ("---", "+++"):
            with self.subTest(marker=marker):
                self.assert_unchanged(
                    f"{marker}\nname: {'x' * 100}\n{marker}\n\n````text\n```bash\n" + "code " * 30 + "\n```\n````\n"
                )

    def test_indented_line_does_not_close_frontmatter(self) -> None:
        long = "word " * 18
        for text in (
            # With no closing line at column 0, "---" is a rule, and "~~~"
            # opens a fence that goes on to the end.
            "---\n~~~\n    ---\n- item " + long + "\n",
            # The YAML text has an indented "---", and the long value stays.
            "---\nnote: >\n    ---\nlong: " + long + "\n---\n\nBody.\n",
            # Hugo accepts an indented first line, and Jekyll accepts a
            # form feed after the closing line.
            " +++\ntitle = '" + long + "'\n+++\n\nBody.\n",
            "---\ntitle: " + long + "\n---\f\n\nBody.\n",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)

    def test_open_fence_in_frontmatter_keeps_all_lines(self) -> None:
        long = "word " * 18 + "word"
        wrapped = "word " * 15 + "word\nword word word"
        # A renderer that does not leave out frontmatter reads a fence in it.
        # With no line of the frontmatter that closes the fence, the text
        # below is code text for that renderer, up to a line that closes the
        # fence. For a renderer that leaves out frontmatter, that line opens
        # a fence, and the text below it is code text.
        for head in (
            "---\n```\n---\n",
            "+++\n~~~yaml\n+++\n",
            "---\nnote: |\n  ```\n---\n",
            "---\n```\n<code>```\n---\n",
            # A shorter fence, or a fence of the other character, closes none.
            "---\n````\n```\n---\n",
            "---\n~~~\n```\n---\n",
            # The renderers of the tests read no frontmatter here, and the
            # script does.
            " ---\n```\n---\n",
            "---\n```\n--- \n",
            # The fence can be in the list item or at the top level, and in
            # the HTML block or below it: the script does not tell which.
            "---\n- a\n  ```\n---\n",
            "---\n<!--\n```\n-->\n---\n",
        ):
            for tail in ("\n" + long + "\n", long + "\n", "\n" + long + "\n\n```\n\n" + long + "\n"):
                with self.subTest(head=head, tail=tail[:8]):
                    self.assert_unchanged(head + tail)
        # A fence that a line of the frontmatter closes leaves the text below
        # free. So does a fence in a quote, which the closing line of the
        # frontmatter ends, and a line that is no fence: one with 4 spaces of
        # indent, or with a backtick in its info string.
        for head in (
            "---\ntitle: x\n---\n",
            "---\n```\n```\n---\n",
            "---\n```\n````\n---\n",
            "---\nnote: |\n  ```\n  x\n  ```\n---\n",
            "+++\n~~~\n~~~\n+++\n",
            "---\n> ```\n---\n",
            "---\n    ```\n---\n",
            "---\n```a`\n---\n",
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + "\n" + long + "\n"), head + "\n" + wrapped + "\n")

    def test_block_of_frontmatter_that_goes_on_below_it_keeps_lines(self) -> None:
        long = "word " * 18 + "word"
        wrapped = "word " * 15 + "word\nword word word"
        quote = "> " + long
        wrapped_quote = "> " + "word " * 14 + "word\n> word word word word"
        # A renderer that does not leave out frontmatter can read the lines
        # below it as lines of a block that starts in it.
        for text in (
            # An HTML block that a blank line does not end, and one that a
            # blank line ends: the quote marker of a new line would be text
            # of the block.
            "---\n<!--\n---\n\n" + quote + "\n",
            "---\n<pre>\n---\n\n" + quote + "\n",
            "---\n<div>\n---\n" + quote + "\n",
            "---\nnote: |\n  <div>\n---\n" + quote + "\n",
            # The first "~~~" is text of the HTML block, so the second one
            # opens a fence. With frontmatter left out, it closes one.
            "---\n<div>\n---\n~~~\n\n   ~~~\n" + long + "\n",
            # A list item: "+++" is lazy text of it, so the fence is in the
            # item, and the next item ends the fence.
            "+++\n- a\n+++\n  ```\n- " + long + "\n\n````\n- " + long + "\n",
            "+++\n- a\n\n  b\n+++\n\n  ```\n- " + long + "\n\n````\n- " + long + "\n",
            # A paragraph: "+++" is paragraph text, so "2. a" below it
            # starts no list item, and the long line is indented code.
            "+++\na = 1\n+++\n2. a\n\n    " + long + "\n",
            "+++\na = 1\n+++\n" + quote + "\n",
            # A reference definition: "+++" is its destination, and the line
            # below is its title.
            '+++\n\n[a]:\n+++\n"' + long + '"\n\n[a]\n',
            # A table: "+++" and the long line are rows.
            "+++\na|b\n-|-\n+++\n" + long + "\n",
            # A table of markdown-it: "---" is the delimiter row below the
            # header row with a "|". The renderers of the tests read no
            # frontmatter here, and the script does.
            " ---\na |\n---\n" + long + "\n",
            "---\nnote: |\n--- \n" + long + "\n",
            # A table of GitHub: "---" and a form feed is a delimiter row.
            "---\na\n---\f\n" + long + "\n",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # No block goes on: a blank line or its end text ends the HTML
        # block, "---" ends a list item, a blank line ends the paragraph of
        # "+++" and the table, a line with no indent below a blank line ends
        # the list item, and a header row with another number of cells makes
        # no table.
        for head, body, new_body in (
            ("---\n<div>\n---\n\n", quote, wrapped_quote),
            ("---\n<!-- x -->\n---\n", quote, wrapped_quote),
            ("---\n<!--\n---\n\n-->\n", quote, wrapped_quote),
            ("+++\na = 1\n+++\n\n", quote, wrapped_quote),
            ("+++\na = 1\n+++\n" + long + "\n\n", long, wrapped),
            ('+++\nnote = """\n- a\n\nb\n"""\n+++\n\n', long, wrapped),
            ("+++\n- a\n\n+++\n\n", long, wrapped),
            ("---\n- a\n---\n", long, wrapped),
            ("+++\na|b\n-|-\n+++\n\n", long, wrapped),
            ("---\na | b\n---\n", long, wrapped),
            ("---\nnote: |\n---\n\n", long, wrapped),
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + body + "\n"), head + new_body + "\n")

    def test_heading_shell_line_and_indented_code_are_unchanged(self) -> None:
        for line in (
            "# " + "title " * 30,
            "!`" + "command " * 30 + "`",
            "    " + "code " * 30,
        ):
            with self.subTest(line=line[:12]):
                self.assert_unchanged(line)

    def test_setext_headings_are_unchanged(self) -> None:
        for text in (
            "Title\n=====\n\nBody text.",
            "Title\n--\nBody",
            LONG + "\n=====",
        ):
            with self.subTest(text=text[:12]):
                self.assert_unchanged(text)

    def test_line_of_dashes_four_columns_past_a_paragraph_is_text(self) -> None:
        # A line of "-" or "=" with 4 or more columns of indent past the
        # block of the paragraph is text of that paragraph, not a setext
        # underline. So "2)" below it starts no list, and the indented line
        # below the blank line is code.
        for text in (
            "a\n    ---\n2) b\n\n    c " + LONG,
            "a\n    ===\n2) b\n\n    c " + LONG,
            "a\n\t---\n2) b\n\n    c " + LONG,
            "- a\n\n  b\n      ---\n  2) b\n\n      c " + LONG,
            "> a\n>     ---\n> 2) b\n>\n>     c " + LONG,
            # A line with a "|" that starts no table is paragraph text too.
            "|a|\n    ===\n2) b\n\n    c " + LONG,
            "|a|\n    --\n2) b\n\n    c " + LONG,
        ):
            with self.subTest(text=text[:16]):
                self.assert_unchanged(text)

    def test_github_alert_marker_stays_on_its_own_line(self) -> None:
        lines = reflow("> [!NOTE]\n> " + LONG).split("\n")
        row = "> " + " ".join(["word"] * 15)
        self.assertEqual(lines, ["> [!NOTE]", row, row])

    def test_obsidian_callout_title_is_not_merged_with_the_body(self) -> None:
        self.assert_unchanged("> [!tip]- Title here\n> Body of the callout.")
        # A title longer than the width stays on its line, and the body wraps.
        self.assertEqual(reflow("> [!tip]- Title here\n> a b c d\n", 6), "> [!tip]- Title here\n> a b\n> c d\n")

    def test_lines_below_the_marker_line_of_an_alert_are_text_of_its_paragraph(self) -> None:
        # The parsers read the lines below the marker line as text of its
        # paragraph. "-" there is a setext underline, so "    a" below it is
        # indented code, and "b" is a paragraph of its own.
        for prefix in ("> ", "> > "):
            for head in ("[!NOTE]", "[!tip]- Title here and more words"):
                text = "".join(prefix + line + "\n" for line in (head, "-", "    a", "b"))
                for width in (80, 10, 5):
                    with self.subTest(text=text, width=width):
                        self.assertEqual(reflow(text, width), text)
        # Indented code there is text of the paragraph, and wraps with it.
        self.assertEqual(reflow("> [!NOTE]\n>     code a b c\n> d e f\n", 10), "> [!NOTE]\n> code a b\n> c d e f\n")

    def test_lines_below_a_quote_on_the_line_of_a_list_item_are_text_of_its_paragraph(self) -> None:
        # The quote starts on the line of the list item, and its text there
        # starts a paragraph. The parsers read the quote lines below as text
        # of that paragraph. "-" there is a setext underline, so "    a"
        # below it is indented code, and "b" is a paragraph of its own.
        for text in (
            "- > foo\n  > -\n  >     a\n  > b\n",
            "- > [!NOTE]\n  > -\n  >     a\n  > b\n",
            "- > - foo\n  >   -\n  >       a\n  >   b\n",
            "- > > foo\n  > > -\n  > >     a\n  > > b\n",
            "- > Key: value\n  > -\n  >     a\n  > b\n",
            "- > | foo\n  > -\n  >     a\n  > b\n",
            "- > <b>foo</b>\n  > -\n  >     a\n  > b\n",
            "- > [r]: /u junk\n  > -\n  >     a\n  > b\n",
            "- > =\n  > -\n  >     a\n  > b\n",
            # markdown-it reads "a |" above "---" as a table, whose rows
            # stay, also in a list item in the quote, and also when a
            # non-breaking space, which it removes, ends the header row.
            "- > a |\n  > ---\n  > " + LONG + "\n",
            "- > - a |\n  >     ---\n  >     b c\n",
            "- > - a | \n  >     ---\n  >     b c\n",
            "- > - - | foo\n  >     ---\n  >     b c\n",
            # "- --" is a thematic break, so "    a" is indented code.
            "- > - --\n  >     a\n  > b\n",
            # A tab after the quote marker can stand for another number of
            # columns.
            "- >\tfoo\n  > -\n  >     a\n  > b\n",
            # A line indented 4 columns below paragraph text is text, also
            # when it starts with ">".
            "- > foo\n  >     > a\n  > -\n  >     a\n  > b\n",
            # The lines below can be in a list item or a quote in the quote,
            # as a lazy line or a block of it.
            "- > - foo\n  > a\n  >     :-\n",
            "- > - > <span>\n  > a\n  > -\n  >     b\n  > c\n",
            "- > > foo\n  > a|b\n  > -|-\n",
            "- > > <div>\n  > =\n  > -\n  >     b\n  > c\n",
            # The lines below an HTML block of both parsers are HTML text.
            "- > <div>\n  > > a\n  > > b\n",
            # The parsers read no list item with a digit that is not ASCII.
            "- > ١.\n  > -\n  >     a\n  > b\n",
        ):
            for width in (80, 10):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # Below paragraph text, "---" makes a heading of it, and a thematic
        # break is read in the same way: the paragraph below it wraps. A
        # paragraph line wraps too.
        for text, expected in (
            ("- > <b>foo</b>\n  > ---\n  > a b c d e f\n", "- > <b>foo</b>\n  > ---\n  > a b c\n  > d e f\n"),
            ("- > | foo\n  > a b c d e f\n", "- > | foo\n  > a b c\n  > d e f\n"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 10), expected)

    def test_line_below_a_quote_with_no_paragraph_on_an_item_line_ends_the_item(self) -> None:
        # The quote on the line of the list item holds no paragraph, so "a"
        # below it is no lazy continuation line. It ends the quote and the
        # list, and "-" below it is a setext underline. So "    b" is
        # indented code, and "c" is a paragraph of its own.
        tail = "\na\n-\n    b\nc\n"
        for head in (
            "- > ***",
            "- > <span>",
            "- > ~~~",
            "- > # h",
            "- >",
            "- > -",
            "- >     code",
            "- >\t***",
            "- > > ***",
            # A thematic break goes before a list item.
            "- > - --",
            "- > * **",
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + tail, 80), head + tail)
        # Below a paragraph in the quote, "a" is a lazy continuation line, and
        # "-" starts the next item of the list.
        self.assertEqual(reflow("- > foo" + tail, 80), "- > foo\na\n-\n    b c\n")
        # A paragraph below the list wraps.
        self.assertEqual(reflow("- > ***\na b c d e f\n", 5), "- > ***\na b c\nd e f\n")

    def test_end_of_a_quote_that_the_parsers_read_in_two_ways_keeps_the_lines_below(self) -> None:
        # Below the lazy line "a", both parsers read "+" as an empty list
        # item, "2. # h", "2. ~~~", "2. ***", and "2. >" as a list item with
        # a heading, a fence, a thematic break, or a quote, and "2.     x" as
        # a list item with indented code, so no paragraph is open at the end
        # of the quote. markdown-it reads "-|" above "--" as a table with the
        # row "a", and GitHub reads a heading and the paragraph "a". So "="
        # is a paragraph or lazy text, "-" is a setext underline or a list
        # item, and "    b" is indented code or text. The lines stay as they
        # are.
        for text in (
            "> > b\n> a\n> +\n=\n-\n    b\nc\n",
            "> > b\n> a\n> 2.\n=\n-\n    b\nc\n",
            "> > b\n> a\n> 2. # h\n=\n-\n    b\nc\n",
            "> > b\n> a\n> 2. ~~~\n=\n-\n    b\nc\n",
            "> > b\n> a\n> 2. ***\n=\n-\n    b\nc\n",
            "> > b\n> a\n> 2. >\n=\n-\n    b\nc\n",
            "> > b\n> a\n> 2.     x\n=\n-\n    b\nc\n",
            "> b\na\n2.\n=\n-\n    b\nc\n",
            "> b\na\n2.     x\n=\n-\n    b\nc\n",
            "> b\na\n2. # h\n=\n-\n    b\nc\n",
            "> -|\n> --\n> a\n=\n-\n    b\nc\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # With 2 ">" fewer than the quotes of the paragraph, markdown-it
        # reads "    +" as indented code, and GitHub as lazy text of "a". Below
        # lazy text "|b|" of a quote in a list item, GitHub starts an HTML
        # block at "    <span>" in the item, and markdown-it reads lazy text.
        # Below "   - d" in a quote, markdown-it reads "    ---" as indented
        # code and GitHub as lazy text of "d", so "===" below "|-|" makes a
        # heading only for GitHub, and "a|b" is lazy text for markdown-it.
        for text in (
            "> > > a\n    x\n>     +\n=\n-\n    b\nc\n",
            "> - > a\n> |b|\n>     <span>\n=\n-\n    b\nc\n",
            ">    - d\n>     ---\n> |-|\n>      ===\na|b\n-|-\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # The text of the list item wraps, and the lines below stay.
        self.assertEqual(reflow("> - b\n> a\n> +\n=\n-\n    b\nc\n", 80), "> - b a\n> +\n=\n-\n    b\nc\n")
        # Text below the quote wraps above a list item that starts a list
        # below lazy text and is text below a new paragraph. The text of
        # "2. z" and the plain text below it are paragraph text in both
        # readings, so they wrap too. Below "+", the lines from the item
        # stay.
        for quote in ("> > b\n> a\n> +\n", "> -|\n> --\n> a\n"):
            with self.subTest(quote=quote):
                self.assertEqual(reflow(quote + "x\ny\n2. z\nw\n", 80), quote + "x y\n2. z w\n")
                self.assertEqual(reflow(quote + "x\ny\n+\n    w\n", 80), quote + "x y\n+\n    w\n")
        # "2. x" is a list item below the lazy line "a", and text of the
        # paragraph below a paragraph of its block. Both readings have a
        # paragraph open at the end of the quote.
        self.assertEqual(reflow("> > b\n> a\n> 2. x\n=\n-\n    b\nc\n", 80), "> > b\n> a\n> 2. x\n=\n-\n    b c\n")
        # Both parsers end a heading and a table at the end of the quote, so
        # the lines below are a paragraph, and "2. z" is text of it.
        self.assertEqual(reflow("> -|\n> --\nx\ny\n2. z\n", 80), "> -|\n> --\nx y\n2. z\n")
        # The quote "> > ~~~" ends the list item "- a", so both readings
        # have a paragraph open at the end of the quote.
        self.assertEqual(
            reflow("> - a\nb\n> > ~~~\n> > x\n> =\nx\ny\n2. z\n", 80), "> - a\nb\n> > ~~~\n> > x\n> =\nx y\n2. z\n"
        )

    def test_list_item_with_no_paragraph_below_lazy_text_of_a_quote(self) -> None:
        # Below the lazy line "a", both parsers read "2.", "2. # h", and
        # "2.     x" as a list item with no paragraph open in it. A blank
        # line ends the item or the block in it, so the lines below the
        # blank line are one paragraph in all readings, and they wrap.
        for head in ("> b\na\n2.\n", "> b\na\n2. # h\n", "> b\na\n2.     x\n"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + "\n   x\n   y\n", 80), head + "\n   x y\n")
        self.assertEqual(
            reflow("> > b\n> a\n> 2.     x\n>\n>    x\n>    y\n", 80), "> > b\n> a\n> 2.     x\n>\n>    x y\n"
        )
        # A fence or a raw HTML block in the item goes on past the blank
        # line, also when it starts below the item line, as "    ~~~" below
        # "2.", or below "2. - y", where it is in the item "2." and not in the
        # item "- y". Its lines stay as they are.
        for text in (
            "> b\na\n2. ~~~\n\n   x\n   y\n",
            "> b\na\n2. # h\n    ~~~\n\n   x\n   y\n",
            "> b\na\n2.\n    ~~~\n   x\n   y\n",
            "> b\na\n2. - y\n    ~~~\n\n   x\n   y\n",
            "> b\na\n2. <pre>\n\n   x</pre>\n   y\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # Below its closing line, the lines wrap.
        self.assertEqual(reflow("> b\na\n2. ~~~\n   ~~~\n\n   x\n   y\n", 80), "> b\na\n2. ~~~\n   ~~~\n\n   x y\n")
        self.assertEqual(
            reflow("> b\na\n2.\n    ~~~\n    ~~~\n1. x\n   y\n", 80), "> b\na\n2.\n    ~~~\n    ~~~\n1. x y\n"
        )
        # Below a block in the item, the parsers can start another fence in
        # the item. A fence in the item ends at the end of the item, here at
        # "x", so the last "~~~" starts a fence for the parsers. The script
        # reads a fence at "   ~~~" below "    ~~~", which closes the fence
        # of the parsers. Those lines stay as they are, also below a blank
        # line.
        for text in (
            "> b\na\n2.\n    ~~~\n    ~~~\n    ~~~\n   x\n   y\n",
            "> b\na\n2.\n   ~~~\n   ~~~\n    ~~~\n   x\n   y\n",
            "> b\na\n2.\n   ~~~\nx\n~~~\ny\nz\n",
            "> b\na\n2.\n   ~~~\nx\n~~~\ny\n\nz\nw\n",
            "> b\na\n2. ~~~\n   ~~~\n   x\n   ~~~\n~~~\ny\n\nz\nw\n",
            "> b\na\n2.\n    ~~~\n   ~~~\nx\n~~~\ny\nz\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # Below a blank line, the item goes on for the parsers when the line
        # below is in it, and "    ~~~" starts a fence in the item, where
        # the script reads indented code. A blank line ends an empty item,
        # so there "   y" and "   z" are one paragraph in both readings.
        for text in ("> b\na\n2. # h\n\n    ~~~\n   y\n   z\n", "> b\na\n2.\n   x\n\n    ~~~\n   y\n   z\n"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        self.assertEqual(reflow("> b\na\n2.\n\n    ~~~\n   y\n   z\n", 80), "> b\na\n2.\n\n    ~~~\n   y z\n")
        # A line left of the text column of an item that starts a block
        # there ends the item, and a blank line directly below ends the empty
        # item "-" in "2. -". Then "~~~" starts a fence in the item "2.",
        # which goes on over "   y" and "   z".
        for text in (
            "> b\na\n2. -\n\n    ~~~\n   y\n   z\n",
            "> b\na\n2. -\n   x\n\n     ~~~\n   y\n   z\n",
            "> b\na\n2. 1.\n     x\n      ~~~\n   y\n   z\n",
            "> b\na\n2. -\n   # h\n    ~~~\n   y\n   z\n",
            "> b\na\n2.\n   ***\n    ~~~\n   y\n   z\n",
            "> b\na\n2. > - x\ny\n   ~~~\n~~~\nx\ny\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # The paragraph "   x", "   y" in the item is above the fence below
        # the blank line, so it wraps.
        for text in (
            "> b\na\n2. # h\n\n   x\n   y\n\n    ~~~\n    ~~~\n",
            "> b\na\n2. # h\n\n   x\n   y\n\n    ~~~\n    ~~~\nz\n    ---\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text.replace("   x\n   y", "   x y"))
        # "x" in ">     x" is indented code in the quote, so "y" ends the
        # item, and the paragraph "x", "y" below the fence is outside it.
        self.assertEqual(
            reflow("> b\na\n2. >     x\ny\n   ~~~\n~~~\nx\ny\n", 80), "> b\na\n2. >     x\ny\n   ~~~\n~~~\nx y\n"
        )
        # A block left of the item ends it, and both readings read the same
        # block there, so the lines below it wrap. They wrap too below a
        # block in the item that a line left of the item ends, as "-->",
        # when the parsers read the lines up to the end of the block of the
        # script as paragraph text. Text left of the empty item ends it too,
        # as "x" below "2.", so the fence below it is not in the item.
        self.assertEqual(reflow("> b\na\n2.\n<!-- -->\nx\ny\n", 80), "> b\na\n2.\n<!-- -->\nx y\n")
        self.assertEqual(reflow("> b\na\n2.\n   <!--\n-->\nx\ny\n", 80), "> b\na\n2.\n   <!--\n-->\nx y\n")
        self.assertEqual(
            reflow("> b\na\n2.\nx\n   ~~~\n   x\n~~~\ny\nz\n", 80), "> b\na\n2.\nx\n   ~~~\n   x\n~~~\ny z\n"
        )
        # An HTML block in the item ends at the blank line. The script reads
        # no list item in "   - y" in the block, so it reads "       x" as
        # indented code, as the parsers do, and "y" and "z" wrap.
        self.assertEqual(
            reflow("> b\na\n2. <div>\n   - y\n\n       x\n   y\n   z\n", 80),
            "> b\na\n2. <div>\n   - y\n\n       x\n   y z\n",
        )

    def test_list_items_with_no_paragraph_below_lazy_text_of_a_quote_take_linear_time(self) -> None:
        # Below the lazy line "a" in nested list items "-", each line "2. # h"
        # is a list item with no paragraph for the parsers, with 2 columns
        # less indent than the line above. The script reads the lines
        # "    x" below them for raw regions once, and not once for each
        # item (see keep_below_lazy_item()).
        def make(count: int) -> str:
            stack = "".join("  " * level + "-\n" for level in range(count + 2))
            top = "  " * (count + 2)
            items = "".join("  " * level + "2. # h\n" for level in range(count + 2, 1, -1))
            return stack + top + "> b\n" + top + "a\n" + items + "    x\n" * (count * count)

        self.assertEqual(linear_reflow(self, make, 120), make(120))

        # One item line with many markers above many short comments: the
        # first comment ends the items right of its indent, so the searches
        # below it look at few indents.
        def make_markers(count: int) -> str:
            return "> b\na\n2. " + "- " * count + "# h\n" + "    <!-- -->\n" * count

        self.assertEqual(linear_reflow(self, make_markers, 3200), make_markers(3200))

    def test_raw_region_in_a_list_item_below_lazy_text_of_a_quote_keeps_lines(self) -> None:
        # Both parsers read "2. x" below the lazy line "a" as a list item,
        # and "    ~~~" or "    <!--" as a fence or a comment in it, also
        # below a blank line, so "y" and "z" are code or HTML. The script
        # reads "2. x" as paragraph text and reads no item, so the lines
        # below it stay. The item line can end in the text of an item or a
        # quote in it.
        for text in (
            "> b\na\n2. x\n    ~~~\n   y\n   z\n",
            "> b\na\n2. x\n\n    ~~~\n   y\n   z\n",
            "> b\na\n2. x\n    <!--\n   y\n   z\n",
            "> b\na\n2. - x\n   y\n    ~~~\n   y\n   z\n",
            "> b\na\n2. - > x\n   y\n    ~~~\n   y\n   z\n",
            "> > b\n> a\n> 2. x\n>     ~~~\n>    y\n>    z\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # With no fence in the item, the lines wrap.
        self.assertEqual(reflow("> b\na\n2. x\nc\nd\n", 80), "> b\na\n2. x c d\n")
        # "c" is below a blank line and left of the item, so it ends the
        # item, and the fence below it is not in the item.
        text = "> b\na\n2. x\n\nc\nd\n\n   ~~~\n   y\n   ~~~\n"
        self.assertEqual(reflow(text, 80), text.replace("c\nd", "c d"))
        # A fence left of the item is not in it.
        self.assertEqual(reflow("> b\na\n2. x\n~~~\ny\n~~~\nc\nd\n", 80), "> b\na\n2. x\n~~~\ny\n~~~\nc d\n")
        # A quote or a list item in an item with no paragraph on its line,
        # as "   > y" below "2.", is in the item for the parsers only. The
        # fence below it is in the item too, and the script reads its lines
        # as lazy text, so the lines stay.
        for text in (
            "> b\na\n2.\n   > y\n    ~~~\n   y\n   z\n",
            "> b\na\n2. # h\n   - y\n    ~~~\n   y\n   z\n",
            "> b\na\n2. -\n   > y\n\n    ~~~\n   y\n   z\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # The lines stay from the block that holds the quote: the paragraph
        # above the blank line wraps.
        text = "> b\na\n2. # h\n\n   x\n   y\n\n   > q\n    ~~~\n   y\n   z\n"
        self.assertEqual(reflow(text, 80), text.replace("   x\n   y", "   x y"))
        # With no fence below the quote, the lines wrap.
        self.assertEqual(reflow("> b\na\n2.\n   > y\n   y\n   z\n", 80), "> b\na\n2.\n   > y\n   y z\n")

    def test_list_items_below_lazy_text_of_a_quote_take_linear_time(self) -> None:
        # Each line "2. x" below the lazy line "a" is paragraph text for the
        # script. The search for a fence in the item of each line (see
        # raw_region_in_lazy_item()) reads the lines of the text once.
        def make(count: int) -> str:
            return "> b\na\n" + "2. x\n" * count + "\nc\n\n    ~~~\n"

        linear_reflow(self, make, 4000)

    def test_line_below_a_quote_of_one_line_with_no_paragraph_is_no_lazy_line(self) -> None:
        # The quote holds no paragraph, so "=" below it is no lazy
        # continuation line. It is a paragraph, and "-" below it is a setext
        # underline. So "    b" is indented code, and "c" is a paragraph of
        # its own.
        tail = "\n=\n-\n    b\nc\n"
        for head in ("> ***", "> <div>", "> ~~~", "> # h", ">", "> -", "> > ***", "> - --"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + tail, 80), head + tail)
        # The same holds for the text of a quote that starts on the line of
        # a list item, which the reflow reads first.
        text = "- > > ~~~\n  > =\n  > -\n  >     b\n  > c\n"
        self.assertEqual(reflow(text, 80), text)
        # A table below the quote is aligned.
        self.assertEqual(reflow("> ***\na|b\n-|-\n", 80), "> ***\n| a   | b   |\n|-----|-----|\n")
        # Below lazy text of a quote, as "bar", the quote goes on, and the
        # text of the paragraph too: "2.", "    code", and "<span>" are no
        # blocks there, and "a|b" and "-|-" are text of the paragraph.
        for line in ("> 2.", ">     code", "> <span>"):
            text = "> foo\nbar\n" + line + "\na|b\n-|-\n"
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)

    def test_code_span_below_a_quote_in_a_list_item_wraps(self) -> None:
        # Both parsers read "`x" and "y`" as text of one paragraph, so the
        # code span joins to "`x y`". In the quote of the list item "-":
        # - ">     " is a blank line of the quote, so "`x" is no lazy text;
        # - the empty item "-" ends the quote "> a", and "    b" left of its
        #   text column is indented code;
        # - "\t> > - b" starts a new quote left of the item "- > - a" and
        #   ends that item;
        # - a quote line with less than 2 columns of indent in the quote, as
        #   "\t> - > - b" or "\t> <i>b</i>" below "  > - > - a", is in no
        #   list item of the quote, also where the script does not know
        #   those items.
        for text in (
            "-\n  > a\n  >     \n  `x\n  y`\n",
            "- > > a\n  >    -\n  >     b\n  `x\n  y`",
            "- > - >  - b\n\t> > - c\n  `x\n  y`\n",
            "- > - > - a\n\t> > - b\n  `x\n  y`\n",
            "- > - > - a\n\t> > - b\n\t>     - c\n  `x\n  y`\n",
            "- a\n  > - > - a\n\t> - > - b\n  `x\n  y`\n",
            "- a\n  > - > - a\n\t> <i>b</i>\n  `x\n  y`\n",
            "- a\n  > - > - b\n\t> 2. c\n  `x\n  y`\n",
            "- a\n  > - > - a\n\t> - > - b\n\t>   ===\n  `x\n  y`\n",
            "10. a\n    > - > - a\n\t> - > - b\n\t>     - c\n    `x\n    y`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), re.sub("`x\n *y`", "`x y`", text))

    def test_line_below_a_quote_with_no_paragraph_at_its_end_is_no_lazy_line(self) -> None:
        # A quote of more lines has no paragraph at its end when its last
        # line ends any paragraph, as "***", a blank line, an ATX heading, or
        # a fence line. So "=" below it is a paragraph, "-" is a setext
        # underline, "    b" is indented code, and "c" is a paragraph.
        tail = "=\n-\n    b\nc\n"
        for quote in (
            "> a\n>\n",
            "> ***\n> ***\n",
            "> a\n> ---\n",
            "> a\n> # h\n",
            "> a\n> ```\n> x\n> ```\n",
            "> a\n> > ***\n",
            # So does a list item with a bullet or the number 1 and a
            # thematic break, an ATX heading, or a fence line as its text.
            "> a\n> - ***\n",
            "> a\n> 1. # h\n",
            "> a\n> - ```\n",
            # So does "-" with no text: a setext underline below a paragraph
            # of its block, and an empty list item below any other line.
            "> a\n> -\n",
            "> - a\n> -\n",
            "> > a\n> -\n",
            "> foo\nbar\n> ***\n",
            # The line above the last line ends any paragraph, so "2." and
            # "<span>" start blocks, and "    x" is in a fence.
            "> ***\n> 2.\n",
            "> a\n>\n> <span>\n",
            "> ```\n>     x\n",
            # A thematic break also ends the list item above it, so "    code"
            # is indented code. "* * *" is a thematic break, not a list item.
            "> - a\n> ***\n>     code\n",
            "> a\n> * * *\n>     code\n",
            # An empty list item below a quote in the quote is no lazy line
            # of it, so it is no text of its paragraph.
            "> > a\n> +\n",
            "> > - a\n> 2.\n",
            # With no line with a quote marker above it up to a blank line,
            # the quote starts a new quote, also below a paragraph, a
            # heading, or a list item. Its last line has no paragraph at its
            # end when the script reads none there in the text of the quote:
            # "-" and "2." are empty list items as the first line of a quote,
            # "+", "*", and "2." are empty list items left of the list item
            # above them, below a quote in the quote, and in a new quote in
            # the quote, "--" is a setext underline, and "+" is text of no
            # HTML block.
            "x\n> -\n",
            "# h\n> 2.\n",
            "- x\n> -\n",
            "> - a\n> +\n",
            "> 1. a\n> *\n",
            "> a\n> > +\n",
            "> a\n> > 2.\n",
            "> a\n> --\n",
            "> <div>\n> +\n",
            # Through the lazy line "b", the quote goes on in the quote above
            # it, and "-" is a setext underline of "a b".
            "> a\nb\n> -\n",
            # The list item "- x" ends the paragraph "a b" and the quote that
            # holds it, so "> +" starts a new quote.
            "> a\nb\n- x\n> +\n",
            # "> +" has no paragraph at its end, so "[r]: /u" is no lazy text
            # of it, and "> 1." starts a new quote.
            "x\n> +\n[r]: /u\n> 1.\n",
            # A tab in the quote markers goes to the next multiple of 4
            # columns of the line: in "> -\ta" it stands for 1 column, and in
            # ">\t+" and ">\t- ***" for 3 columns, of which the quote marker
            # takes 1.
            "> -\ta\n> +\n",
            "> > a\n>\t+\n",
            "> a\n>\t- ***\n",
        ):
            with self.subTest(quote=quote):
                self.assertEqual(reflow(quote + tail, 80), quote + tail)
        # In "- >\t\tfoo", the tabs go to columns 4 and 8, so "foo" is indented
        # code in the quote in the list item. No paragraph is open, so "a" is
        # a paragraph, which "-" makes a heading.
        for item in ("- >\t\tfoo\n", "- > -\t\tfoo\n", "- > >\t\tfoo\n"):
            text = item + "a\n-\n    b\nc\n"
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # markdown-it counts the columns of a tab after a list marker past
        # the second ">" of a line from the start of the text of the first
        # quote. So in "> > -\t  y" and "1. > > -\t  y", it reads 3 spaces
        # after "-", and "y" is paragraph text, with "|a|" and "|-|" or "a"
        # as lazy text. GitHub puts the tab at the next multiple of 4
        # columns of the line, so "y" is indented code. The lines stay.
        # They stay in "- >\t~~~", "  >\t~~~" too, a quote with a tab in the
        # start of a line, and below "> - >\t[r]: /u", where markdown-it
        # reads a reference definition (see
        # test_lines_below_a_quote_whose_end_the_script_cannot_read_stay).
        for text in (
            "> > -\t  y\n|a|\n|-|\n",
            "1. > > -\t  y\n|a|\n|-|\n",
            "1. > > -\t  y\na\n-\n    b\nc\n",
            "- >\t~~~\n  >\t~~~\n  >x\n|a|\n|-|\n",
            "> - >\t[r]: /u\n=\n-\n    b\nc\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # The tab of "- >\t~~~" goes to column 4, where the quote marker takes
        # it, so "~~~" opens a fence in the quote, and "> ~~~" closes it.
        # Then "x" is a paragraph, and "|a|" and "|-|" are lazy text of it.
        # With no closing fence, "x" and "y" are lines of the fence.
        text = "- >\t~~~\n  > ~~~\n  >x\n|a|\n|-|\n"
        self.assertEqual(reflow(text, 80), text.replace(">x", "> x"))
        self.assertEqual(reflow("- >\t~~~\n  >x\n  >y\n", 80), "- >\t~~~\n  > x\n  > y\n")
        # The same holds in a list item in a list item, where the tab of
        # "- - >\t~~~" goes to column 8. "<!--" in "- >\t<!--" starts an HTML
        # comment in the quote, which stays as it is, as with a space in
        # place of the tab.
        for width in (10, 20, 80):
            with self.subTest(width=width):
                self.assertEqual(
                    reflow("- - >\t~~~\n    > ~~~\n    > x\n    > y\n", width), "- - >\t~~~\n    > ~~~\n    > x y\n"
                )
                text = "- >\t<!--\n  > a\n  > b\n  > -->\n"
                self.assertEqual(reflow(text, width), text)
        # The column of a tab at the end of a line, as in the empty list item
        # "-\t", and of a tab in the text of indented code, as "> > -\tx"
        # past ">\t\t", changes no block. Both parsers read no paragraph at
        # the end of the quote, so "a" and "b" are a paragraph below the list,
        # and "> a" and "> b" a new quote.
        for item in ("- >>-\t\n", "- >\t\t> > -\tx\n"):
            for tail, wrapped in (("a\nb\n", "a b\n"), ("> a\n> b\n", "> a b\n")):
                with self.subTest(item=item, tail=tail):
                    self.assertEqual(reflow(item + tail, 80), item + wrapped)
        # Below "> 1. a", the 5 spaces after ">" are the indent of a line in
        # the list item, so "-" starts a list in it. The quote ">\tx" is in
        # the list item "-", so "> [a" starts a new quote with a definition
        # that only markdown-it reads. markdown-it ends the list item " > -"
        # at ">     >" and reads indented code, then a definition from
        # "[a". The script reads each tab at the column where both parsers
        # put it, and the lines below the quotes stay.
        for text in (
            "> 1. a\n>     \t-\t2.\n",
            "-\n  >\tx\n> [a\nb]: /u\n",
            " > -\ta\n>     >\n> [a\nb]: /u\n",
        ):
            for width in (10, 20, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text + "=\n-\n    b\nc\n", width), text + "=\n-\n    b\nc\n")
        # "+" is left of the list item "- a" with any number of lines, so a
        # join of "- a" and "  b" gives the same result in a second run.
        text = "> - a\n>   b\n> +\n| a |\n|---|\n"
        for source in (text, reflow(text, 80)):
            with self.subTest(source=source):
                self.assertEqual(reflow(source, 80), "> - a b\n> +\n| a   |\n|-----|\n")
        # The list item "- c" ends the paragraph "a" and its quote, also when
        # "  d" is between it and "> +", so a join of "- c" and "  d" gives
        # the same result in a second run.
        text = "> a\n- c\n  d\n> +\n|a|\n|-|\n"
        for source in (text, reflow(text, 80)):
            with self.subTest(source=source):
                self.assertEqual(reflow(source, 80), "> a\n- c d\n> +\n| a   |\n|-----|\n")
        # The text above "> +" can have any indent in its quote, so a join of
        # "- a" and "    b" there gives the same result in a second run.
        text = "> > - a\n> >     b\n> +\n| a |\n|---|\n"
        for source in (text, reflow(text, 80)):
            with self.subTest(source=source):
                self.assertEqual(reflow(source, 80), "> > - a b\n> +\n| a   |\n|-----|\n")
        # A tab or 4 columns of indent in front of a quote marker of the line
        # above, or in the quote markers of the last line, make text, which
        # goes on in the paragraph above it, and so do "+" and "|".
        for text in (
            "> a\n>     > b\n> +\n| a |\n|---|\n",
            "> > a\n>     +\n| a |\n|---|\n",
            "> a\n>\t\t> b\n> +\n| a |\n|---|\n",
            # "--" is lazy text of a paragraph in a quote in the quote, and
            # text of a paragraph as the first line of a quote. cmark-gfm
            # reads "--" below a paragraph that holds only a reference
            # definition as text of that paragraph, as it reads "-".
            "> > a\n> --\n| a |\n|---|\n",
            "x\n> --\n| a |\n|---|\n",
            "> [x]: /url\n> --\na|b\n-|-\n",
            # Below "[r]: /u", cmark-gfm reads "=" as text of the paragraph,
            # and both parsers read "+" as text of it below "=".
            "> [r]: /u\n> =\n> +\na|b\n-|-\n",
            # The quote starts on the line of the list item, so "> -" goes on
            # in it, below the reference definition.
            "- > [x]: /u\n  > -\na|b\n-|-\n",
            # The parsers read "|" as paragraph text, "-" as its underline,
            # and "--" as paragraph text, where the script reads a table. They
            # read "<x>" as an HTML block in the item, and "=" and "+" as
            # paragraph text below it. They read "$$" and "+" as text of the
            # paragraph "a", where the script reads math. In each case, a
            # paragraph is open at the end of the quote.
            "> |\n> -\n> --\n|a|\n|-|\n",
            "> - <x>\n> =\n> +\n|a|\n|-|\n",
            "> - a\n> $$\n>   +\n|a|\n|-|\n",
            # The fence line is indented 4 columns, so it is lazy text of "a",
            # and "> > +" goes on in the quote of "a".
            "> > a\n>     ```\n> > +\n|a|\n|-|\n",
            # markdown-it reads "    > a" as a line of the quote above, so
            # "+" is text of the paragraph "a" there.
            ">\n    > a\n> +\n|a|\n|-|\n",
            # "y" is lazy text of "x", so "> > +" goes on in the quote of "x",
            # and "+" is text of its paragraph.
            "> > x\n> y\n> > +\n| a |\n|---|\n",
            # The tab of "-\ta" goes to column 4, so "+" is in the list item
            # "- a", where it is text of the paragraph "a".
            "> -\ta\n>   +\n| a |\n|---|\n",
            # The tab of "- >\tfoo" goes to column 4, where the quote marker
            # takes it, so "foo" is a paragraph, and "| a |" and "|---|" are
            # lazy text of it.
            "- >\tfoo\n| a |\n|---|\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # Below a list item, the last line can be text of the item: below
        # "> - ***", ">     code" is the paragraph "code" in the item, and
        # "| a |" and "|---|" are lazy text of it.
        text = "> a\n> - ***\n>     code\n| a |\n|---|\n"
        self.assertEqual(reflow(text, 80), text)
        # cmark-gfm (GitHub) makes no heading of a paragraph that holds only
        # a reference definition, and reads "-" below it as text of that
        # paragraph. "a|b" and "-|-" are lazy text of it there.
        # The paragraph can also start above the quote, and go on in it
        # through a lazy line.
        for text in (
            "> [x]: /url\n> -\na|b\n-|-\n",
            "> [x]: /url\n> 't'\n> -\na|b\n-|-\n",
            "> [x]: /url\n't'\n> -\na|b\n-|-\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # The script keeps the lines below a quote with a "[" in any line, so
        # that a second run, after a join that moves "[b]" away from the start
        # of a line, keeps them too.
        text = "> a\n> [b]\n> - a\n> -\na|b\n-|-\n"
        self.assertEqual(reflow(reflow(text, 80), 80), "> a [b]\n> - a\n> -\na|b\n-|-\n")
        # A ">" indented 4 columns starts no quote line for GitHub: "> ***"
        # is text of the paragraph "a" there, and so are "|b|" and "|-|".
        for quote in (" > a\n    > ***\n", " > a\n    > ***\n > 2.\n"):
            text = quote + "|b|\n|-|\n"
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)

    def test_lines_below_a_quote_whose_end_the_script_cannot_read_stay(self) -> None:
        # Both parsers read no paragraph at the end of these quotes, except
        # the last one: "<div>" starts an HTML block, "2." goes on in the
        # quote of "foo" or "a" through the lazy line "bar" or "b", or in the
        # quote "> > - a" through "b" and "> > x", and is an empty list item
        # left of the list item, markdown-it reads "[r]: /u" as a reference
        # definition, also in a quote on the line of a list item, as in
        # "> - > [r]: /u", the tab of ">\t+" goes to column 4, and "--" is a
        # setext underline in the list item. So "=" is a paragraph, "-"
        # makes it a heading, "    b" is indented code, and "c" is a
        # paragraph. Below an open paragraph, "=" and "    b" would be lazy
        # text. In the last quote, GitHub reads "a" above "-|" as a table,
        # and markdown-it reads a paragraph. The script reads the end of a
        # quote that starts a new quote, as "> a" above "> <div>", as the
        # parsers do. Where it cannot tell which reading is right, the lines
        # below stay.
        tail = "=\n-\n    b\nc\n"
        for quote in (
            "> a\n> <div>\n",
            "- > foo\nbar\n> 2.\n",
            "> - a\nb\n> c\n> 2.\n",
            "> > - a\nb\n> > x\n> > 2.\n",
            "> [r]: /u\n> -\n",
            "> - > [r]: /u\n",
            "> - > - [r]: /u\n",
            # The definition can go on in a line of the quote or in a lazy
            # line, as "[r" above "s]: /u", "[r]:" above "/u", and "[r]: /u"
            # above a title.
            "> [r\ns]: /u\n",
            "> > [r\n> s]: /u\n",
            "> - > [r\n>   > s]: /u\n",
            "> - > - [r\n>   > s]: /u\n",
            # Indented code on the line of the item ends above "[r", and
            # lazy text "b" of the quote on that line ends above "> > [r".
            # "> > [r" is left of the list item "- > a" in the quote, so it
            # ends that item and starts a new quote.
            "- >     x\n  > [r\n  s]: /u\n",
            "- > -     x\n  > [r\n  s]: /u\n",
            "- > a\n  b\n  > > [r\n  s]: /u\n",
            "- > - > a\n  b\n  > > [r\n  s]: /u\n",
            "> - > [r]:\n/u\n",
            '> - > [r]: /u\n>   > "t"\n',
            "> 1. > [r]:\n>      /u\n",
            # A line of the quote can start a second definition, and a lazy
            # line indented 4 columns, as "    ---", is text of the label.
            "> [a\nb]: /u\n> [c\nd]: /v\n",
            "> [r\n    ---\ns]: /u\n",
            # The definition starts a paragraph below indented code, a fence,
            # or an HTML comment in the quote.
            ">     x\n> [r\ns]: /u\n",
            ">     <div>\n> [r\ns]: /u\n",
            "> ```\n> x\n> ```\n> [r\ns]: /u\n",
            "> <!-- a -->\n> [r\ns]: /u\n",
            "> <!--\n> -->\n> [r\ns]: /u\n",
            # The fence ends with the quote "> > ```".
            "> > ```\n> [r\ns]: /u\n",
            # Below lazy text, the quote "> [r" goes on with no paragraph
            # open above it, and "> > [r" starts a quote in it. markdown-it
            # ends the quote above at the list item "2. b" or "-", so "> [r"
            # starts a new quote there.
            "> # h\nb\n> [r\ns]: /u\n",
            "> a\nb\n> > [r\ns]: /u\n",
            "> a\n2. b\n> [r\ns]: /u\n",
            "> [a\n2. b\n> [r\ns]: /u\n",
            "> [a]: /u\n2. b\n> [r\ns]: /u\n",
            "> [a\n-\n> [r\ns]: /u\n",
            "- > a\n>\t+\n",
            "> - a\n>   --\n",
            "- [a]: /u\n>\n> a\n> -|\n",
        ):
            for width in (5, 10, 20, 80):
                with self.subTest(quote=quote, width=width):
                    self.assertEqual(reflow(quote + tail, width), quote + tail)
        # No paragraph is open at the end of the quote ">     [a", or of a
        # quote that ends with "> ***" or a fence. So "b]: /u" is a
        # paragraph below the quote, and "> [c" starts a new quote with a
        # definition of its own, which the lines below can go on over.
        for quote in (
            ">     [a\nb]: /u\n> [c\nd]: /v\n",
            "> [a\n> ***\nb]: /u\n> [c\nd]: /v\n",
            "> [a\n> ```\n> ```\nb]: /u\n> [c\nd]: /v\n",
            # "> [a" is left of the list item that holds the quote "> x", also
            # below lazy text of that quote, so it ends the item and starts a
            # new quote with a definition of its own.
            "-\n  > x\n> [a\nb]: /u\n",
            "- a\n  > x\n  y\n> [a\nb]: /u\n",
            "-\n  > > x\n > [a\nb]: /u\n",
            # markdown-it ends the list item at "    >", "    # h", or
            # "    ***", reads indented code there, and a definition from
            # "[a". GitHub reads lazy text of the paragraph "a" from there,
            # which holds no definition.
            "> -    a\n>     >\n> [a\n> b]: /u\n",
            "> -    a\n>     # h\n> [a\nb]: /u\n",
            "> > -    a\n> >     # h\n> > [a\n> b]: /u\n",
            "> 1.   a\n>     ***\n> [a\nb]: /u\n",
        ):
            for width in (10, 20, 80):
                with self.subTest(quote=quote, width=width):
                    self.assertEqual(reflow(quote + tail, width), quote + tail)
        # With no "]:" below "[a", neither parser reads a definition, and
        # "=" is lazy text of the paragraph in both readings.
        text = "> -    a\n>     # h\n> [a\n" + tail
        for width in (10, 20, 80):
            with self.subTest(text=text, width=width):
                self.assertEqual(reflow(text, width), text.replace("    b\nc", "    b c"))
        # Below "> <div>", "b" and "c" are a paragraph below the quote.
        self.assertEqual(reflow("> a\n> <div>\nb\nc\n", 80), "> a\n> <div>\nb c\n")
        # "[r]: /u x" is no reference definition, so both parsers read a
        # paragraph at the end of the quote, and "b" and "c" are text of one
        # paragraph in both readings.
        text = "> - > [r]: /u x\n" + tail
        self.assertEqual(reflow(text, 80), text.replace("    b\nc", "    b c"))
        # Below the definition, "x" is a line of the quote, so both parsers
        # read a paragraph in the quote from there, and "=" is lazy text of
        # it.
        text = "> - > [r]: /u\n>   > x\n" + tail
        self.assertEqual(reflow(text, 80), text.replace("    b\nc", "    b c"))
        # Below a definition that goes on in a lazy line, a list item of any
        # kind ends the quote in both readings, and so does an HTML comment,
        # so the lines below it wrap.
        for text, expected in (
            ("> [r\ns]: /u\n- a\nb\nc\n", "> [r\ns]: /u\n- a b c\n"),
            ("- > [r]:\n  /u\n-\n    b\nc\n", "- > [r]:\n  /u\n-\n    b c\n"),
            ("> [a\nb]: /u\n<!-- x -->\nc d\ne\n", "> [a\nb]: /u\n<!-- x -->\nc d e\n"),
            ("> > [r\n> s]: /u\n<!-- x -->\nc d\ne\n", "> > [r\n> s]: /u\n<!-- x -->\nc d e\n"),
        ):
            for width in (10, 20, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), expected)
        # A definition starts a paragraph: "[r" goes on with the paragraph
        # "x" or "| x", and "[a]: /u" with the paragraph "a" in the quote
        # "> > a". So both parsers read no definition, and the lines below
        # wrap.
        for first in ("x", "| x"):
            with self.subTest(first=first):
                self.assertEqual(
                    reflow(f"> {first}\n> [r\ns]: /u\n1. a b c d e f\n   g h i j k l m n\n", 20),
                    f"> {first}\n> [r\ns]: /u\n1. a b c d e f g h i\n   j k l m n\n",
                )
        text = "> # h\n> > a\n>     [a]: /u\n" + tail
        self.assertEqual(reflow(text, 80), text.replace("    b\nc", "    b c"))
        # Below lazy text of a paragraph of the quote above, "[r" goes on
        # with that paragraph, also in a list item or a quote of that quote,
        # and in a quote on the line of a list item.
        for quote in (
            "> a\nb\n> [r\ns]: /u\n",
            "- > a\n  b\n  > [r\n  s]: /u\n",
            "> a\n    b\n> [r\ns]: /u\n",
            "> - a\nb\n> [r\ns]: /u\n",
            "> > a\nb\n> [r\ns]: /u\n",
            "> > a\n> b\n> > [r\n> s]: /u\n",
        ):
            text = quote + tail
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text.replace("    b\nc", "    b c"))
        # "x" is paragraph text of the list item "-" or "- a", and "[r" goes
        # on with it. "[r" is a line of the HTML block "<div>", which a
        # blank line ends. So both parsers read no definition.
        for quote in ("> -\n>     x\n", "> - a\n>\n>     x\n", "> <div>\n> <!-- a -->\n"):
            text = quote + "> [r\ns]: /u\ntail\n1. a b\n   c d\n"
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text.replace("b\n   c", "b c"))

        # Each such definition starts no new search for the end of the lines
        # that stay below it, so the run time stays linear.
        def make(count: int) -> str:
            items = "".join(" " * (4 * k) + "- > [a]: /u\n" + " " * (4 * k + 2) + "tail\n\n" for k in range(count))
            return items.rstrip("\n") + "\n" + "x\n" * (count * count) + "```\ncode\n```\n"

        linear_reflow(self, make, 128)

        # Above the definition, the reflow of the quote that gives the start
        # of its paragraph reads each fence of the quote once.
        def make_fences(count: int) -> str:
            return "> ```\n> x\n> ```\n" * count + "> <!--\n> -->\n> [r\ns]: /u\n" + "x\n" * count

        self.assertEqual(linear_reflow(self, make_fences, 4000), make_fences(4000))

        # The lines that a definition can go on over end above a list item
        # such as "2. b", so each line is read for one quote only.
        def make_items(count: int) -> str:
            return "> [a\n2. b\n" * count + "> [r\ns]: /u\n" + "x\n" * count

        self.assertEqual(linear_reflow(self, make_items, 2000), make_items(2000))

        # Each "> [a" goes on with the paragraph of the quote above through
        # the lazy line "b", so one search reads all the lines below the
        # first quote.
        def make_lazy(count: int) -> str:
            return "> [a\nb\n" * count

        self.assertEqual(linear_reflow(self, make_lazy, 2000), make_lazy(2000))

        # markdown-it ends the list item at each "    # h" and reads
        # indented code there. The search for a label below it reads the
        # lines of the label "[a" in the quote once.
        def make_code(count: int) -> str:
            return "> -    a\n" + ">     # h\n" * count + "> [a\n" + "> b\n" * count

        linear_reflow(self, make_code, 2000)
        # A label starts with "[", not with a non-breaking space. So both
        # parsers read "\u00a0[r]: /u" as paragraph text, and "a", "--",
        # "b", and "c" as lazy text of it.
        text = "> - > \u00a0[r]: /u\na\n--\nb\nc\n"
        self.assertEqual(reflow(text, 80), text.replace("b\nc", "b c"))
        # Both parsers read each line as text of the paragraph "a" in the
        # empty list item "-" or "1.", also "=" and the lines below it: "c"
        # goes on in that paragraph through the lazy line "b".
        for text in ("> -\n>   a\nb\n> c\n> =\na|b\n-|-\n", "> 1.\n>    a\nb\n> c\n> =\na|b\n-|-\n"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # The lines stay up to the blank line, where both readings read the
        # same blocks again. Lazy text can be the title of a reference
        # definition in the quote, so "b" and "c" stay.
        self.assertEqual(reflow("> [r]: /u\n> -\nb\nc\n\nd\ne\n", 80), "> [r]: /u\n> -\nb\nc\n\nd e\n")
        text = '> [a\n> b]: /u\n"t\nc"\n\n[a b]\n'
        self.assertEqual(reflow(text, 80), text)
        # A quote line with a heading ends a paragraph in both readings, so
        # the lines stay only up to it.
        self.assertEqual(
            reflow("> [r]: /u\n> -\nb\n> # h\nalpha beta gamma\n", 10),
            "> [r]: /u\n> -\nb\n> # h\nalpha beta\ngamma\n",
        )
        # A blank line ends the paragraph and the quote in both readings, so
        # the lines stay up to the line below it, at any indent.
        self.assertEqual(reflow("> [r]: /u\n> -\n b\nc\n\n  d\n  e\n", 80), "> [r]: /u\n> -\n b\nc\n\n  d e\n")
        # Each quote in the lines that stay starts no new search for their
        # end, also when each line below a quote has less indent than the
        # one above.
        text = "".join("> [r]: /u\n> -\n" + " " * d + "x\n" for d in range(40, 4, -1)) + "x\n" * 40
        with unittest.mock.patch.object(script, "lazy_region_end", wraps=script.lazy_region_end) as spy:
            self.assertEqual(reflow(text, 80), text)
        # The other calls are for the text of each quote, and read its 2 lines.
        self.assertEqual(sum(len(call.args[0]) > 2 for call in spy.call_args_list), 1)
        # Below a paragraph that both parsers read at the end of the quote,
        # lazy text is wrapped. A link has no "]:", and a "[" that does not
        # start the paragraph starts no reference definition, also before a
        # "]:" or in a code span.
        for text, expected in (
            ("> - a\n>   b\nc\nd\n", "> - a b\nc d\n"),
            ("> See [x](y) now\nc\nd\n", "> See [x](y) now\nc d\n"),
            ("> a [x]: y\nc\nd\n", "> a [x]: y\nc d\n"),
            ("> See `[A]: x`\n- a\n  b\n", "> See `[A]: x`\n- a b\n"),
            # A quote in the quote ends in the paragraph "a" too.
            ("> > a\nc\nd\n", "> > a\nc d\n"),
            # The quote "> c" goes on in the quote "> a" through the lazy line
            # "b". Its first line is paragraph text in both readings, and so
            # is "x" below the list item "- x", so the paragraph is open.
            ("> a\nb\n> c\nc\nd\n", "> a\nb\n> c\nc d\n"),
            ("- a\n  > q\n> - x\n  x\nb\n", "- a\n  > q\n> - x\n  x b\n"),
            # A "Key: value" line is paragraph text too.
            ("> a\n> Key: value\nc\nd\n", "> a\n> Key: value\nc d\n"),
            # A heading or a list item directly below a quote is read in the
            # same way below any quote, so the lines below it wrap.
            ("> [r]: /u\n# h\nc\nd\n", "> [r]: /u\n# h\nc d\n"),
            ("> [r]: /u\n- a\n  b\n", "> [r]: /u\n- a b\n"),
            # A first line "Key: value" is paragraph text in both readings.
            ("> a\nb\n> Key: value\nc\nd\n", "> a\nb\n> Key: value\nc d\n"),
            # With the first line "c" or "<div>", both readings end the quote
            # in a heading or an HTML block, so "c" starts a paragraph.
            ("> a\nb\n> c\n> --\nc\nd\n", "> a\nb\n> c\n> --\nc d\n"),
            ("> a\nb\n> <div>\nc\nd\n", "> a\nb\n> <div>\nc d\n"),
            # Below a list item of the quote above, paragraph text is lazy text
            # in one reading, and it starts a block in no reading. "<!-- x"
            # starts a block in both readings and ends the list.
            ("> - a\nb\n> c\nc\nd\n", "> - a\nb\n> c\nc d\n"),
            ("> - a\nb\n>   c\nc\nd\n", "> - a\nb\n>   c\nc d\n"),
            ("> - a\nb\n> c\n> # h\nc\nd\n", "> - a\nb\n> c\n> # h\nc d\n"),
            ("> - a\nb\n> <!-- x\nc\nd\n", "> - a\nb\n> <!-- x\nc d\n"),
            # The script cannot tell if "=" is lazy text of the list item, but
            # paragraph text below the quote is one paragraph in both
            # readings.
            ("> - a\nb\n> =\nc\nd\n", "> - a\nb\n> =\nc d\n"),
            # A heading or a list item with text below that text ends it in
            # both readings.
            ("> - a\nb\n> =\nc\nd\n# h\n", "> - a\nb\n> =\nc d\n# h\n"),
            ("> - a\nb\n> =\nc\nd\n- x\n", "> - a\nb\n> =\nc d\n- x\n"),
            # A thematic break or an HTML block ends it too.
            ("> =\nc\nd\n***\n", "> =\nc d\n***\n"),
            ("> =\nc\nd\n___\n", "> =\nc d\n___\n"),
            ("> =\nc\nd\n<!-- x -->\n", "> =\nc d\n<!-- x -->\n"),
            # "---" is a setext underline of "c" and "d" when they are a new
            # paragraph, and a thematic break when they are lazy text.
            ("> - a\nb\n> =\nc\nd\n---\n", "> - a\nb\n> =\nc\nd\n---\n"),
            # GitHub reads "a" above "-|" as a table, but "# h" ends it. So
            # both parsers read "c", "x", and "y" as one paragraph. Both end a
            # table of two columns at "# h" too.
            ("> a\n> -|\n> # h\n> c\nx\ny\n2. z\n", "> a\n> -|\n> # h\n> c\nx y\n2. z\n"),
            (
                "> a|b\n> -|-\n> # h\n> a\nx\ny\n2. z\n",
                "> | a   | b   |\n> |-----|-----|\n> # h\n> a\nx y\n2. z\n",
            ),
            # Both parsers start an HTML block at "<pre>", "<script>",
            # "<style>", and "<textarea>" below paragraph text.
            ("> =\nc\nd\n<pre>\nx\n</pre>\n", "> =\nc d\n<pre>\nx\n</pre>\n"),
            ("> =\nc\nd\n<script>\nx\n</script>\n", "> =\nc d\n<script>\nx\n</script>\n"),
            ("> =\nc\nd\n<style\nx\n</style>\n", "> =\nc d\n<style\nx\n</style>\n"),
            ("> =\nc\nd\n<textarea>x</textarea>\n", "> =\nc d\n<textarea>x</textarea>\n"),
            # Both parsers end a table at a fence and at an HTML block that
            # ends at a line, and read "a", "x", and "y" as one paragraph.
            (
                "> a|b\n> -|-\n> ~~~\n> ~~~\n> a\nx\ny\n2. z\n",
                "> | a   | b   |\n> |-----|-----|\n> ~~~\n> ~~~\n> a\nx y\n2. z\n",
            ),
            (
                "> a|b\n> -|-\n> <pre>\n> </pre>\n> a\nx\ny\n2. z\n",
                "> | a   | b   |\n> |-----|-----|\n> <pre>\n> </pre>\n> a\nx y\n2. z\n",
            ),
            (
                "> a|b\n> -|-\n> <!-- -->\n> a\nx\ny\n2. z\n",
                "> | a   | b   |\n> |-----|-----|\n> <!-- -->\n> a\nx y\n2. z\n",
            ),
            # "=" on the first line of the quote is paragraph text, so both
            # parsers read "=", "a", and "b" as one paragraph in the quote.
            ("> =\na\nb\n2. z\n", "> =\na b\n2. z\n"),
            ("> ==\na\nb\n2. z\n", "> ==\na b\n2. z\n"),
            # "|x|" is no table for either parser, so it is paragraph text.
            ("> |x|\na\nb\n2. x\n", "> |x|\na b\n2. x\n"),
            # The rows in the comment are no table for GitHub.
            ("> <!--\n> a|b\n> -|\n> -->\n> c\nx\ny\n2. z\n", "> <!--\n> a|b\n> -|\n> -->\n> c\nx y\n2. z\n"),
            # Nor are the lines in the pre element.
            ("> <pre>\n> a\n> -|\n> </pre>\n> a\nx\ny\n2. z\n", "> <pre>\n> a\n> -|\n> </pre>\n> a\nx y\n2. z\n"),
            # "# h", a fence, and a comment end the quote "> a" and the quote
            # in the quote above in both readings. So both parsers read "a",
            # "x", and "y" as one paragraph.
            ("> > a\nb\n> > a\n> # h\n> a\nx\ny\n2. z\n", "> > a\nb\n> > a\n> # h\n> a\nx y\n2. z\n"),
            ("> > a\nb\n> > a\n> ~~~\n> ~~~\n> a\nx\ny\n2. z\n", "> > a\nb\n> > a\n> ~~~\n> ~~~\n> a\nx y\n2. z\n"),
            ("> > a\nb\n> > a\n> <!-- -->\n> a\nx\ny\n2. z\n", "> > a\nb\n> > a\n> <!-- -->\n> a\nx y\n2. z\n"),
            # "|a|" is lazy text of the paragraph "a" in the quote in the
            # quote, and "2. z" starts a list below it.
            ("> > a\n> |a|\n2. z\nw\n", "> > a\n> |a|\n2. z w\n"),
            ("> > a\n> - |a|\n2. z\nw\n", "> > a\n> - |a|\n2. z w\n"),
            # The quote in the list item "- > b" holds the paragraph "b".
            ("> - > b\n2. z\nw\n", "> - > b\n2. z w\n"),
            # The pre element in the list item ends at "</pre>", so no
            # paragraph is open at the end of the quote.
            ("> - <pre>\n>   x\n>   </pre>\nx\ny\n2. z\nw\n", "> - <pre>\n>   x\n>   </pre>\nx y\n2. z w\n"),
            # "-|" is lazy text of the paragraph "a", which is no table header
            # in the quote in the quote, and text below the heading "h".
            ("> > a\n> -|\n2. z\nw\n", "> > a\n> -|\n2. z w\n"),
            ("> # h\n> -|\n2. z\nw\n", "> # h\n> -|\n2. z w\n"),
            # A setext underline and indented code cannot be lazy text, so
            # "--", "=", and "code" are text of the paragraph "a".
            ("> > a\n> --\n2. z\nw\n", "> > a\n> --\n2. z w\n"),
            ("> - a\n> =\n2. z\nw\n", "> - a\n> =\n2. z w\n"),
            ("> > a\n>     code\n2. z\nw\n", "> > a\n>     code\n2. z w\n"),
            # markdown-it reads "    +" below "> > a" as indented code and
            # "=" as paragraph text, GitHub reads "+" and "=" as lazy text.
            # So do the parsers below the quote, also when the quote in the
            # quote is in a list item or below a table.
            ("> > > a\n>     +\n=\n-\n    b\nc\n", "> > > a\n>     +\n=\n-\n    b\nc\n"),
            ("> > a\n    # b\n=\n-\n    b\nc\n", "> > a\n    # b\n=\n-\n    b\nc\n"),
            ("> - > a\n    # b\n=\n-\n    b\nc\n", "> - > a\n    # b\n=\n-\n    b\nc\n"),
            (
                "> a|b\n> -|-\n> > a\n    +\n=\n-\n    b\nc\n",
                "> | a   | b   |\n> |-----|-----|\n> > a\n    +\n=\n-\n    b\nc\n",
            ),
            # Both read "    x" as lazy text there, and "    # b" below one
            # quote too.
            ("> > a\n    x\n=\n-\n    b\nc\n", "> > a\n    x\n=\n-\n    b c\n"),
            ("> a\n    # b\n=\n-\n    b\nc\n", "> a\n    # b\n=\n-\n    b c\n"),
            # Paragraph text below "    +" is one paragraph in both readings,
            # so it wraps, and so does the text of "2. z" with "w".
            ("> > a\n    +\nx\ny\n2. z\nw\n", "> > a\n    +\nx y\n2. z w\n"),
            # In the quote, "<span>" and "=" are lazy text of "a" in both.
            ("> > a\n>     <span>\n2. z\nw\n", "> > a\n>     <span>\n2. z w\n"),
            # The second "=" is in the list item, a setext underline of "a =".
            ("> - a\n> =\n>     =\n=\n-\n    b\nc\n", "> - a\n> =\n>     =\n=\n-\n    b\nc\n"),
            # "+" is an empty list item in the list item. It ends the quote in
            # the item, where "Key: v" is lazy text, so no paragraph is open.
            ("> - > a\n> Key: v\n>     +\n=\n-\n    b\nc\n", "> - > a\n> Key: v\n>     +\n=\n-\n    b\nc\n"),
            # "    y" below the blank quote line is paragraph text of the list
            # item, so "a|b" and "-|-" are lazy text of "y" in both parsers.
            ("> - > a\n>\n>     y\na|b\n-|-\n", "> - > a\n>\n>     y\na|b\n-|-\n"),
            # Both parsers end a table at a list item and at a quote.
            ("> a|b\n> -|-\n> - a\n2. z\nw\n", "> | a   | b   |\n> |-----|-----|\n> - a\n2. z w\n"),
            ("> a|b\n> -|-\n> > b\n2. z\nw\n", "> | a   | b   |\n> |-----|-----|\n> > b\n2. z w\n"),
            # "|a|" is lazy text of the paragraph "a b" in the quote in the
            # quote, and paragraph text when the quote is read alone.
            ("> > a\nb\n> |a|\n2. z\nw\n", "> > a\nb\n> |a|\n2. z w\n"),
            # The rows in a comment or a pre element in a list item are no
            # table for GitHub either.
            ("> - <!--\n>   a\n>   -|\n>   -->\n>   x\n2. z\nw\n", "> - <!--\n>   a\n>   -|\n>   -->\n>   x\n2. z w\n"),
            (
                "> - <pre>\n>   a\n>   -|\n>   </pre>\n>   x\n2. z\nw\n",
                "> - <pre>\n>   a\n>   -|\n>   </pre>\n>   x\n2. z w\n",
            ),
            # The blank quote line ends the quote "> a" in both readings, so
            # both read the heading "h" and the paragraph "c", "x", "y".
            ("> > a\nb\n>\n> # h\n> c\nx\ny\n2. z\nw\n", "> > a\nb\n>\n> # h\n> c\nx y\n2. z w\n"),
            # "===" makes "|a|" a heading, and "    --" is indented code. "+"
            # is an empty list item left of the text of "- z".
            ("> |a|\n> ===\n>     --\n=\n-\n    b\nc\n", "> |a|\n> ===\n>     --\n=\n-\n    b\nc\n"),
            ("> -\n>   - z\n>   +\n=\n-\n    b\nc\n", "> -\n>   - z\n>   +\n=\n-\n    b\nc\n"),
            # The blank quote line ends the quote "> a" in both readings, so
            # "    # b" is lazy text of "c", and "d" is a paragraph below it.
            ("> > a\n>\n> c\n    # b\n2. z\nw\n", "> > a\n>\n> c\n    # b\n2. z w\n"),
            ("> > a\nb\n> > c\n>\n> d\n2. z\nw\n", "> > a\nb\n> > c\n>\n> d\n2. z w\n"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), expected)
        # At width 10, "Key: value" wraps to "Key:" and "value", and a second
        # run reads the end of the quote in the same way.
        once = reflow("> a\nb\n> Key: value\nc\nd\n", 10)
        self.assertEqual(once, "> a\nb\n> Key:\n> value\nc d\n")
        self.assertEqual(reflow(once, 10), once)

    def test_open_at_end_of_a_heading_and_of_an_empty_list_item(self) -> None:
        # "===" makes "|a|" a heading, and the script does not read the
        # block of "    --" below it, indented code. "+" is an empty list
        # item left of the text of "- z": no paragraph is open. "    b" is
        # left of the text column of the empty item "   -", so it ends the
        # item and is indented code.
        for text, expected in (("|a|\n===\n    --", [None]), ("-\n  - z\n  +", [False]), ("   -\n    b", [False])):
            with self.subTest(text=text):
                open_at_end: list[bool | None] = []
                script.reflow_lines(text.split("\n"), 80, None, None, 1, open_at_end)
                self.assertEqual(open_at_end, expected)

    def test_ends_in_item_text_reads_the_items_that_can_be_open(self) -> None:
        # A fence or a heading takes no lazy text, so "x" ends the list item,
        # and "    y" is indented code. So does a heading below the item.
        # Lazy text "x" keeps the item open, and so does a line that starts
        # no block below paragraph text, as "      *". "# y" in the item
        # holds no paragraph.
        for lines, expected in (
            (["- ```", "x", "", "    y"], False),
            (["- # a", "x", "", "    y"], False),
            (["- a", "# h", "", "    y"], False),
            (["- a", "x", "", "    y"], True),
            (["- a", "      *", "x", "", "    y"], True),
            (["- a", "", "    # y"], False),
            # "    # b" is a heading in the list item "10. a", so "c" ends the
            # item, and "     d" is indented code.
            (["10. a", "    # b", "c", "", "     d"], False),
            (["- a", "    ***", "c", "", "    d"], False),
            # "2. b" starts a list in both readings, and ends "- a". "    c"
            # is text of "2. b". Below "100. a", "    y" is indented code.
            (["- a", "2. b", "", "    c"], True),
            (["- a", "2. b", "", "   c"], True),
            (["- a", "100. a", "", "    y"], False),
            # markdown-it ends "100. a" at "    #" and reads indented code,
            # and GitHub reads lazy text of "a" and "      y" as text of the
            # item.
            (["- a", "100. a", "    #", "", "      y"], True),
            # Only the text columns at most 3 columns left of the last line
            # count, so the many columns of these lines take linear time.
            (["- " * 2000 + "a", "100. " * 2000 + "b", "", "     c"], True),
        ):
            with self.subTest(lines=lines[:2]):
                self.assertEqual(script.ends_in_item_text(lines), expected)

    def test_end_of_a_quote_with_indented_lines(self) -> None:
        # "    # b" is a heading in the list item "10. a", and "c" ends the
        # item. So "     d" is indented code at the end of the quote in both
        # readings, and the lines below wrap.
        self.assertEqual(
            reflow("> 10. a\n>     # b\n> c\n>\n>      d\nx\ny\n2. z\nw\n", 80),
            "> 10. a\n>     # b\n> c\n>\n>      d\nx y\n2. z w\n",
        )
        # markdown-it reads "    > b" as a line of the quote "> a", where
        # "b" goes on with the paragraph "a", and GitHub reads lazy text of
        # "a". So the paragraph is open at the end in both readings, and the
        # lines below are lazy text of it.
        self.assertEqual(reflow("> > a\n>     > b\n=\n-\n    b\nc\n", 80), "> > a\n>     > b\n=\n-\n    b c\n")
        # The quote goes on through the lazy line "b", and the list item
        # "- a" holds ">     y" as paragraph text. "a|b" is lazy text of that
        # paragraph, so the lines stay as they are.
        for text in (
            "> - a\nb\n>\n>     y\na|b\n-|-\n",
            "> - > a\n    x\n>\n>     y\na|b\n-|-\n",
            # ">   > b" starts a quote in the list item "- a", which stays
            # open below it.
            "> - a\n    > a\n>   > b\n>\n>     y\na|b\n-|-\n",
            # "100. a" starts a list in both readings. markdown-it ends the
            # item at "    #" and reads indented code, and GitHub reads lazy
            # text of "a", and "y" as text of the item.
            "> - a\n> 100. a\n>     #\n>\n>       y\na|b\n-|-\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # The quote above holds no list item, and the blank line ends the
        # quote "> a" in it. So ">     y" is indented code, and the table
        # below is formatted.
        self.assertEqual(
            reflow("> > a\nb\n>\n>     y\na|b\n-|-\n", 80),
            "> > a\nb\n>\n>     y\n| a   | b   |\n|-----|-----|\n",
        )
        # markdown-it reads ">" below "> a" as an empty line of the quote,
        # which ends the paragraph, and GitHub reads lazy text. So "=" is a
        # paragraph or lazy text, and the lines below stay as they are.
        text = "> > a\n>       >\n=\n-\n    b\nc\n"
        self.assertEqual(reflow(text, 80), text)
        # Indented code with no paragraph above it ends the quote with no
        # paragraph open, so "2. z" and "w" wrap.
        open_at_end: list[bool | None] = []
        script.reflow_lines(["    a", "    b"], 80, None, None, 1, open_at_end)
        self.assertEqual(open_at_end, [False])
        self.assertEqual(reflow(">     a\n>     b\n2. z\nw\n", 80), ">     a\n>     b\n2. z w\n")
        # The quote that goes on through "b" reads the same with and without
        # the quote line ">   > b", which its wrap joins to the line above.
        # So a second run changes nothing.
        text = "> > a\nb\n> > - a\n>   > b\n> - b\n-\n    b\nc\n"
        expected = "> > a\nb\n> > - a b\n> - b\n-\n    b c\n"
        self.assertEqual(reflow(text, 80), expected)
        self.assertEqual(reflow(expected, 80), expected)

    def test_lines_below_an_unsure_quote_that_both_readings_hold_wrap(self) -> None:
        # The script cannot read the end of each quote, but both parsers
        # read the lines below in the same blocks. A list item line directly
        # below a quote starts a list in both readings: markdown-it ends the
        # quote there, and GitHub reads it outside the quote. "> > a" and
        # "100. a" end the list item "- a" in both readings, so "y" is
        # indented code. A line of "--" directly below is paragraph text in
        # both readings, and so is "    z" below paragraph text.
        for text, expected in (
            ("> - a\nb\n>   > b\n>\n>     y\n2. z\nw\n", "> - a\nb\n>   > b\n>\n>     y\n2. z w\n"),
            ("> - a\n> > a\nb\n>\n>     y\n2. z\nw\n", "> - a\n> > a\nb\n>\n>     y\n2. z w\n"),
            ("> - a\n> 100. a\n>\n>     y\n2. z\nw\n", "> - a\n> 100. a\n>\n>     y\n2. z w\n"),
            ("> > a\nb\n> =\n--\nx\ny\n", "> > a\nb\n> =\n--\nx y\n"),
            ("> a\n> -|\nx\ny\n    z\n", "> a\n> -|\nx y z\n"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), expected)
                self.assertEqual(reflow(expected, 80), expected)

    def test_lines_below_a_lazy_line_of_a_list_item_that_both_readings_hold_wrap(self) -> None:
        # Both parsers read "    - b" as lazy text of "a". Below the blank
        # line, "     d" is in the item for both, and the script reads
        # indented code. "x" and "y" are lazy text of "d", or a new
        # paragraph, and "2. z" starts a list in both readings.
        self.assertEqual(
            reflow("100. a\n    - b\n\n     d\nx\ny\n2. z\nw\n", 80), "100. a\n    - b\n\n     d\nx y\n2. z w\n"
        )
        # The quote "> a" holds the paragraph, so both parsers read ":-"
        # and "===" in the item as lazy text of it.
        for line in ("     :-", "     ==="):
            text = "100. > a\n    - b\na\n" + line + "\n=\n-\n    b\nc\n"
            with self.subTest(line=line):
                self.assertEqual(reflow(text, 80), text[: -len("\nc\n")] + " c\n")
        # Each row "-|-" is lazy text of "a" for both parsers, in the item
        # or left of it, also below another row, so the second row wraps in
        # the first run, and a second run changes nothing.
        for first, wrapped in (("     -|-", "x -|-"), ("-|-", "x\n-|-")):
            text = "100. > a\n    - b\nx\n" + first + "\nK: v\ny\n     -|-\n"
            with self.subTest(first=first):
                self.assertEqual(reflow(text, 80), "100. > a\n    - b\n" + wrapped + "\nK: v\ny -|-\n")
            for width in (10, 20, 80):
                with self.subTest(first=first, width=width):
                    out = reflow(text, width)
                    self.assertEqual(reflow(out, width), out)

    def test_delimiter_rows_that_make_no_table_in_a_list_item_stay(self) -> None:
        # Each delimiter row in the item has another number of cells than
        # the line above it, so neither parser reads a table, and GitHub
        # reads no table in the rest of the paragraph either. A new wrap of
        # the lines above a row can give it a line above with the same
        # number of cells, as "a | b x" above "|-|-|", or "b" above "|:-|"
        # in 10 columns. A wrap of "-|-" into "text" would let GitHub read a
        # table at a later row that stays at the start of a line, as
        # "heading |:-|" does not fit in 10 columns. So each row and the
        # lines above it stay.
        for text in (
            "100. a\n    - b\na | b\nx\n     |-|-|\n",
            "100. a\n    - b\nx\n     -|-\na | b\n     |:-|\n",
            "100. a\n    - b\nx\n     -|-\na | b\n     |-|-|-|\n",
            "100. Start\n    - item\ntext\n     -|-\n    # b\nheading\n     :-\n",
            "100. Start\n    - item\ntext\n     -|-\nx\n     a|b\n     :-|-\n",
            "100. Start\n    - item\ntext\n     -|-\nheading\n     |:-|\n",
            "100. Start\n    - item\ntext\n     -|-\nKey: value\nheading\n     :-\n",
        ):
            for width in (10, 20, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)

    def test_lines_below_a_list_item_that_markdown_it_ends_stay(self) -> None:
        # markdown-it ends the paragraph and the list item "  1. a" at
        # "    # b", and reads indented code there. GitHub reads lazy text of
        # "a". So "=" is a paragraph, "-" makes it a heading, "    b" is
        # indented code, and "c" is a paragraph for markdown-it, and GitHub
        # reads "=" as lazy text, "-" as an empty list item, and "b c" as its
        # paragraph. The lines below stay as they are, up to a line below a
        # blank line that is not indented past "    # b".
        tail = "=\n-\n    b\nc\n"
        for head in (
            "  1. a\n    # b\n",
            "100. a\n    > b\n",
            "- a\n  100. b\n      ```\n",
            "  1. > a\n    # b\n",
            "  1. a\n    # b\n\n     x\n",
            "> 100. a\n>     # b\n",
            # markdown-it alone starts an HTML block at "<search>" and "<!a>".
            "100. a\n    <search>\n",
            "100. a\n    <!a>\n",
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + tail, 80), head + tail)
        # "       y" is indented code in the list item "- a" for both
        # parsers, so no paragraph is open at the end of the quote.
        self.assertEqual(reflow("> - a\n>\n>       y\n2. z\nw\n", 80), "> - a\n>\n>       y\n2. z w\n")
        # "# y" is a heading in the list item for both parsers.
        self.assertEqual(reflow("> - a\n>\n>     # y\n2. z\nw\n", 80), "> - a\n>\n>     # y\n2. z w\n")
        # "x" ends the list item: a fence or a heading takes no lazy text. So
        # "    y" is indented code in the quote for both parsers.
        for item in ("- ```", "- # a"):
            text = "> " + item + "\n> x\n>\n>     y\n2. z\nw\n"
            self.assertEqual(reflow(text, 80), text.replace("z\nw", "z w"))
        # "c" is lazy text, so the list item is open at ">      d": GitHub
        # reads "d" as text of the item, markdown-it as indented code.
        text = "> 100. a\n>     > b\n> c\n>\n>      d\na|b\n-|-\n"
        self.assertEqual(reflow(text, 80), text)
        # "# h" ends the list item "- a", so "    y" is indented code.
        self.assertEqual(reflow("> - a\n> # h\n>\n>     y\n2. z\nw\n", 80), "> - a\n> # h\n>\n>     y\n2. z w\n")
        # GitHub reads ":-" in the list item as the delimiter row of a table
        # with the header row "a", and markdown-it reads paragraph text. The
        # script reads indented code at ":-", so "a" stays as it is. The
        # text of "2. z" and "w" are paragraph text in both readings, so
        # they wrap.
        text = "100. a\n    - b\na\n     :-\n2. z\nw\n"
        self.assertEqual(reflow(text, 80), "100. a\n    - b\na\n     :-\n2. z w\n")
        # "+" is in the list item and not in the quote "> a", so both parsers
        # read an empty list item, and no paragraph is open at the end of the
        # quote. The script ends the item at "    - b".
        text = "> 100. > a\n>     - b\n>   a\n>      +\n" + tail
        self.assertEqual(reflow(text, 80), text)
        # Below "    ---", markdown-it reads indented code and GitHub lazy
        # text of "d". A list item or a quote line below it, a line of "="
        # with no paragraph above it for markdown-it, and paragraph text
        # below more indented code start the same blocks in both readings,
        # so the lines below wrap.
        for below, expected in (
            ("2) a\nb\n", "2) a b\n"),
            ("> a\n> b\n", "> a b\n"),
            ("  a\n    b\n", "  a b\n"),
            ("    a\n   - b\n     c\n", "    a\n   - b c\n"),
            ("  ===\n- a\n  b\n", "  ===\n- a b\n"),
            ("    ---\n  a\n  b\n", "    ---\n  a b\n"),
            ("   a\n   b\n    ```\n", "   a b\n    ```\n"),
            ("\t- a\n- - a\n    - c\n      e\n", "\t- a\n- - a\n    - c e\n"),
            (":---\n- a\n  b\n", ":---\n- a b\n"),
            ("|-|\nx\n> a\n> b\n", "|-|\nx\n> a b\n"),
        ):
            with self.subTest(below=below):
                self.assertEqual(reflow("   - d\n    ---\n" + below, 80), "   - d\n    ---\n" + expected)
        # In the list item, GitHub reads ":-" as a delimiter row, and the lazy
        # line "a" as the header row of a table. markdown-it reads paragraph
        # text. So the lines stay as they are. "    > b" is lazy text for
        # GitHub, and no quote.
        for text in (
            "   - d\n    ---\na\n     :-\nc\nd\n",
            "   - d\n    > b\na\n     :-\nc\nd\n",
            "100. > a\n\n     b\n    ---\na\n     :-\nc\nd\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # The paragraph "a" is in the quote of the list item, so GitHub reads
        # ":-" as lazy text, and so does markdown-it. "    - b" is lazy text
        # of "a" for GitHub too.
        self.assertEqual(reflow("100. > a\n    ---\na\n     :-\nc\nd\n", 80), "100. > a\n    ---\na :- c d\n")
        self.assertEqual(reflow("100. > a\n    - b\n    ---\na\n     :-\n", 80), "100. > a\n    - b\n    ---\na :-\n")
        # GitHub reads "2. z" as a list item below the lazy line "a", and
        # markdown-it as paragraph text. The text of the item is paragraph
        # text in both readings, so it wraps.
        self.assertEqual(reflow("100. a\n    # b\na\n2. z\nw\n", 80), "100. a\n    # b\na\n2. z w\n")
        words = " ".join(["word"] * 30)
        self.assertEqual(
            reflow("100. a\n    # b\na\n2. " + words + "\n", 80),
            "100. a\n    # b\na\n2. " + " ".join(["word"] * 15) + "\n   " + " ".join(["word"] * 15) + "\n",
        )
        # The paragraph "a" is in the list item, where "+" starts no list
        # below paragraph text. So both parsers read paragraph text there,
        # and "b" and "c" wrap. When the quote holds a paragraph that is no
        # plain text, the script does not know it, and the lines stay.
        self.assertEqual(reflow("100. a\n    ---\na\n     +\nb\nc\n", 80), "100. a\n    ---\na\n     +\nb c\n")
        text = "100. > a|b\n    ---\na\n     +\nb\nc\n"
        self.assertEqual(reflow(text, 80), text)
        # Below the blank line, GitHub reads "     d", "a|b", and "-|-" as
        # a paragraph in the list item, and markdown-it reads indented code
        # and a table.
        # Both parsers read "    - b" and "    <span>" as lazy text of "a",
        # so "     d", "a|b", and "-|-" are a paragraph in the list item. In
        # the item, "     # c" is a heading for both parsers, and the script
        # reads indented code. markdown-it ends the item at "    # c".
        for text in (
            "  1. a\n    # b\n\n     d\na|b\n-|-\n",
            "> 100. a\n>     > b\n>\n>      d\na|b\n-|-\n",
            "  1. a\n    - b\n\n     d\na|b\n-|-\n",
            "  1. a\n    <span>\nc\n\n     d\na|b\n-|-\n",
            "  1. a\n    - b\n     # c\n=\n-\n    b\nc\n",
            "  1. a\n    - b\nx\n    # c\n=\n-\n    b\nc\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # Paragraph text below "    # b" is one paragraph in both readings,
        # so it wraps. At the end of the quote, both readings have a
        # paragraph open, so "    b c" is lazy text of it. A list item line
        # "    - b" does not end the item.
        for text, expected in (
            ("  1. a\n    # b\nc\nd\n\ne\nf\n", "  1. a\n    # b\nc d\n\ne f\n"),
            ("> 100. a\n>     # b\n> x\n" + tail, "> 100. a\n>     # b\n> x\n=\n-\n    b c\n"),
            ("  1. a\n    - b\nc\nd\n", "  1. a\n    - b\nc d\n"),
            ("  1. a\n    - b\nc\nd\n\ne\nf\n", "  1. a\n    - b\nc d\n\ne f\n"),
            # "  2. z" ends the list item "1." in all readings, and "-" ends
            # it below "=": the lines below them wrap.
            ("  1. a\n    - b\n  2. z\n     w\n     v\n", "  1. a\n    - b\n  2. z w v\n"),
            ("  1. a\n    - b\n=\n-\n    b\nc\n", "  1. a\n    - b\n=\n-\n    b c\n"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), expected)

    def test_lines_below_a_quote_marker_indented_four_columns_stay(self) -> None:
        # markdown-it reads "    >a" below "> # h" as a line of the quote,
        # and "|a|" and "|-|" as text of the paragraph "a" there. GitHub
        # reads "    >a" as indented code, and "|a|" and "|-|" as a table.
        # So the lines below stay as they are, up to the blank line.
        for text in (
            "> # h\n    >a\n|a|\n|-|\n",
            "> ```\n> x\n> ```\n    >a\n|a|\n|-|\n",
            "- > # h\n      >a\n|a|\n|-|\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        self.assertEqual(reflow("> # h\n    >a\nb\nc\n\nd\ne\n", 80), "> # h\n    >a\nb\nc\n\nd e\n")
        # markdown-it reads "~~~" in "    > ~~~" as a fence in the quote, so
        # "> > " below it is code text "> " with its trailing space.
        # The same holds for a fence past a list marker, and for a fence on
        # a second such line.
        for text in (
            ">     x\n    > ~~~\n> > ",
            "> x\n    > ~~~\n> > \n",
            ">     x\n    > <pre>\n> > ",
            "> x\n    > - ~~~\n>   > ",
            "> x\n    > a\n    > ~~~\n> > ",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 8), text)
        # Through the lazy line "b", the quote goes on for markdown-it, so it
        # reads "    > # x" as a heading in the quote, where GitHub reads
        # text of the paragraph "a b".
        text = "> a\nb\n    > # x\n=\n-\n    b\nc\n"
        self.assertEqual(reflow(text, 80), text)
        # Below lazy text of the quote, as "|b|" for markdown-it, the quote
        # goes on too.
        for text in ("> a\n|b|\n    > # x\n=\n-\n    b\nc\n", "> a\n--\n    > # x\n=\n-\n    b\nc\n"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # Each line with less indent than the one above it stays, and the
        # script finds the end of the lines that stay once.
        text = "> # h\n" + "".join(" " * d + ">a\n" for d in range(40, 3, -1)) + "x\n" * 40
        with unittest.mock.patch.object(script, "lazy_region_end", wraps=script.lazy_region_end) as spy:
            self.assertEqual(reflow(text, 80), text)
        self.assertEqual(spy.call_count, 1)
        # Below a blank line, and with no quote above them, both parsers
        # read the lines as indented code.
        for text, expected in (
            ("> # h\n\n    >a\n|a|\n|-|\n", "> # h\n\n    >a\n| a   |\n|-----|\n"),
            ("    >a\n    >b\n|a|\n|-|\n", "    >a\n    >b\n| a   |\n|-----|\n"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), expected)

    def test_backtick_line_indented_four_columns_does_not_close_a_fence(self) -> None:
        self.assert_unchanged("```\ncode\n    ```\nmore code " + LONG + "\n```\n\nafter")

    def test_fence_in_a_quote_on_a_list_marker_line_keeps_its_code(self) -> None:
        # The quote starts on the line of the list marker and opens a fence
        # there. The quote lines below are code of that fence.
        for text in (
            "- > ~~~\n  > a b c d",
            "- > - ~~~\n  >   a b c d",
            "- > > ~~~\n  > > a b c d",
            "- > ```\n  > a\n  > b",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=6), text)
        # Below the closing fence, or below a comment that closes, the text
        # of the quote wraps, also in a list item or a quote in the quote.
        # "[!NOTE]" is not the first line of the quote, so it is no alert
        # marker line, and "-->" on it closes the comment.
        for text, expected in (
            ("- > ~~~\n  > x\n  > ~~~\n  > a b c d", "- > ~~~\n  > x\n  > ~~~\n  > a\n  > b\n  > c\n  > d"),
            ("- > - ~~~\n  >   x\n  >   ~~~\n  >   a b", "- > - ~~~\n  >   x\n  >   ~~~\n  >   a\n  >   b"),
            ("- > > <!-- -->\n  > > a b", "- > > <!-- -->\n  > > a\n  > > b"),
            ("- > <!--\n  > [!NOTE] -->\n  > a b", "- > <!--\n  > [!NOTE] -->\n  > a\n  > b"),
            # The reflow of the quote in the quote writes "> " for ">".
            ("- > ><!-- -->\n  > > a b", "- > ><!-- -->\n  > > a\n  > > b"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=6), expected)

    def test_fence_line_with_a_non_breaking_space_opens_or_closes_no_fence(self) -> None:
        # Only spaces and tabs can be in front of a closing fence and after
        # it. So the fence goes on to the end, and its code stays.
        for line in ("\u00a0~~~", "~~~\u00a0"):
            with self.subTest(line=line):
                self.assert_unchanged("~~~\n" + line + "\n" + LONG)
        # A fence with a non-breaking space in front of it opens no block.
        # It is paragraph text, and the fences below open and close as in
        # the parsers. The lines in a code block stay, and the paragraph
        # text below a closed block wraps.
        for text in (
            "\u00a0~~~\n\u00a0~~~\n~~~\na b c d\n~~~",
            "\u00a0~~~\n```\n\u00a0~~~\n```\n\u00a0```\n```\na b c d",
            "- ~~~\n  \u00a0~~~\n  a b c d",
            "- > ~~~\n  > \u00a0~~~\n  > a b c d",
            "- > \u00a0~~~\n  > ~~~\n  > a b c d",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=4), text)
        self.assertEqual(reflow("\u00a0~~~\n\u00a0~~~\n\na b c d", width=4), "\u00a0~~~\n\u00a0~~~\n\na b\nc d")
        self.assertEqual(
            reflow("~~~\n\u00a0~~~\n~~~\n\u00a0~~~\na b c d", width=4), "~~~\n\u00a0~~~\n~~~\n\u00a0~~~\na b\nc d"
        )

    def test_quote_lines_with_indents_up_to_three_columns_are_one_quote(self) -> None:
        # The fence inside the quote must stay a fence: its lines are not prose.
        self.assertEqual(reflow("> ~~~\n > a\n > b\n > ~~~"), "> ~~~\n> a\n> b\n> ~~~")

    def test_quote_with_a_tab_in_the_start_of_a_line_is_unchanged(self) -> None:
        # A tab goes to the next multiple of 4 columns of the line. In
        # "> - \tabc" that is column 8, so "abc" is indented code in the
        # list item. Read from column 0 of the quote text, the tab goes to
        # column 4, and "abc" would be prose.
        for text, width in (
            ("> - \tabc def ghi jkl", 10),
            ("> - \tabc def\n>   ghi jkl", 10),
            ("> > - \tabc def ghi jkl", 12),
            ("> - \t[X] [x]: /u", 12),
            # The line with the tab before ">" opens a fence in the quote,
            # and the line below is in the fence.
            ("- x\n\t> ~~~\n   > abc def ghi jkl", 10),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)

    def test_definition_in_a_quote_goes_on_below_the_quote(self) -> None:
        # The destination and the title of a definition in a quote can be on
        # lazy continuation lines below the quote. They stay as they are, so
        # the definition stays valid.
        for text in (
            "> [a]:\n/u\nfoo",
            '> [a]: /u\n"t\nfoo"\nbar',
            "> - [a]:\n/u\nfoo",
            "> > [a]:\n/u\nfoo",
            "> x\n\n> [a]:\n/u\nfoo",
            # The label can end below the quote, and the title can start in
            # the quote. A line with only a non-breaking space is no blank
            # line: it is text of the title.
            "> [a\nb]:\n/u\nfoo\n\n[a b]",
            '> [a]: /u "t\n> alpha\n> beta\nfoo"\nbar\n\n[a]',
            '> [a]: /u "t\n> \xa0\nfoo"\nbar\n\n[a]',
            # A line of "===" goes on in a title.
            '> [a]: /u\n"t\n===\nfoo"\nbar\n\n[a]',
            # A label of only a space starts no definition, but the line
            # stays, so the destination above stays valid.
            "> [a]:\n/u\n[ ]: /v",
            "> [ ]: u\n[ ]: u\n    a | b\n-|-\n    a",
            # markdown-it reads the definition at the end of the quote as no
            # paragraph, so "[b]:" and "2. x" are paragraph text below the
            # quote, and the lines below the blank line are code. GitHub reads
            # them as lazy text of the quote.
            "> [a]: /u\n[b]:\n2. x\n\n    a\n    b",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # A quote line below the lazy lines continues the paragraph, so the
        # title goes on past it. At width 4, a wrap of the last line would
        # end a line with "c'", and the quote would hold a valid definition.
        # The same holds for a quote that starts on the line of a list
        # marker, with a quote line below the marker line or below a lazy
        # line.
        # markdown-it reads "> ===" as a line of the title that is still
        # open.
        for text in (
            "> [a]: /u 't\n\"t\n> b\nc' more words",
            "- > [a]: /u 't\n  \"t\n  > b\n  c' more words",
            "- > [a]: /u 't\n  > x\n  \"t\n  > b\n  c' more words",
            "> [a]: /u 't\n\"t\n> ===\nc' more words",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=4), text)
        # No line of the quote starts with a label, so the quote holds no
        # definition, and it wraps. "[a]: http://x.com" is lazy text of the
        # paragraph of the quote.
        self.assertEqual(
            reflow("> " + LONG + "\n[a]: http://x.com"),
            "> " + " ".join(["word"] * 15) + "\n> " + " ".join(["word"] * 15) + "\n[a]: http://x.com",
        )
        # The quote "> a" holds no label, but its lazy lines go on to the end.
        # The quote below them holds a definition, which goes on in "/u".
        self.assertEqual(reflow("> a\nb\n> ===\n> [r]:\n/u\nfoo", width=8), "> a\nb\n> ===\n> [r]:\n/u\nfoo")
        # A quote line that starts a heading ends the paragraph, so the
        # definition ends above it, and the text below it wraps. So does a
        # quote line left of the list item, which starts another quote. A
        # heading in a list item holds no definition.
        for text, wrapped in (
            (
                "> [a]: /u\nlazy text\n> # Heading\nnormal words here should wrap well",
                "> [a]: /u\nlazy text\n> # Heading\nnormal words\nhere should\nwrap well",
            ),
            (
                "- > [a]: /u\n> normal words here should wrap well",
                "- > [a]: /u\n> normal\n> words here\n> should\n> wrap well",
            ),
            (
                "- > # [a]: /u\n  > normal words here should wrap well",
                "- > # [a]: /u\n  > normal\n  > words\n  > here\n  > should\n  > wrap\n  > well",
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=12), wrapped)
        # Below a quote with no "]:" in its last paragraph, the lazy lines
        # are reflowed.
        self.assertEqual(reflow("> See [docs].\nThis line\ngoes on."), "> See [docs].\nThis line goes on.")

    def test_quote_lines_with_different_indents_stay_separate(self) -> None:
        self.assert_unchanged("- item\n  > quoted line\n> top level quote")

    def test_tag_name_that_starts_with_pre_does_not_stop_the_reflow(self) -> None:
        self.assertEqual(reflow("<pretty> x\n\n" + LONG), "<pretty> x\n\n" + WRAPPED)

    def test_fence_in_a_list_item_ends_where_the_item_ends(self) -> None:
        # "outside" is left of the text of the item, so it ends the item and
        # its code block. The next fence line opens a block that holds LONG.
        self.assert_unchanged("- item\n\n  ```\n  code\noutside\n```\n" + LONG)

    def test_fence_below_a_paragraph_that_starts_with_a_tag_keeps_its_code(self) -> None:
        # "<b>" does not start an HTML block, so "~~~" opens a code block
        # that holds the blank line and LONG.
        self.assert_unchanged("<b>bold</b> start\n~~~\n\n" + LONG)

    def test_key_value_line_below_a_list_item_does_not_end_the_item(self) -> None:
        # "Key: value" continues the paragraph of the item, so the fence is
        # in the item, and the line with LONG is code.
        self.assert_unchanged("- item\nKey: value\n    ```\n  " + LONG + "\n    ```")

    def test_html_block_with_a_comment_inside_ends_at_a_blank_line(self) -> None:
        # The line with ">" is in the HTML block, so it is not a quote.
        self.assert_unchanged("<div>\n<!-- note -->\n> " + LONG + "\n</div>")

    def test_fence_in_an_html_block_can_go_past_a_blank_line(self) -> None:
        # "<x>" alone on a line starts an HTML block, which ends at the blank
        # line. So the fence below the blank line opens a code block, and
        # the text below it is code. In a paragraph that starts with a tag,
        # the first fence would close at that line instead.
        for text in (
            "<x>\n```\n\n```\n\n" + LONG,
            "<div>\n~~~\n\n~~~\n\n" + LONG,
            "- a\n\n  <x>\n  ```\n\n  ```\n\n  " + LONG,
            "<x>\n```\n\n```\n\n```\n\n```\n\n" + LONG,
            # Below the block, a fence with 4 spaces of indent is code, and
            # the next fence opens a code block.
            "<x>\n```\n\n    ```\n```\n\n" + LONG,
            # Below the block, the fence in the list item opens a code block.
            "<x>\n<pre>\n\n- ~~~\n  </pre>\n\n  " + LONG,
            # markdown-it reads "<x>" as text of the list item, and the
            # fence closes at the fifth line. GitHub reads an HTML block,
            # and the fence on the fifth line opens a code block.
            "- a\n<x>\n```\n\n```\n\n" + LONG,
            # Both parsers read the lines above the first fence as text, so
            # the second fence closes the first one, and the third fence
            # opens a code block. "\u0131" is no "i", and "#" with a
            # non-breaking space starts no heading.
            "<d\u0131v>\n~~~\n\n~~~\n\n~~~\n\n" + LONG + "\n~~~",
            "#\u00a0h\n<x>\n~~~\n\n~~~\n\n~~~\n\n" + LONG + "\n~~~",
            # A line with a non-breaking space is no blank line, so the HTML
            # block goes on to the next blank line, and the third fence
            # opens a code block.
            "<x>\n~~~\n\u00a0\n~~~\n\n~~~\n\n" + LONG + "\n~~~",
            # Both parsers replace NUL with U+FFFD, which a value can hold.
            # So the first line starts an HTML block.
            "<x a=\x00>\n~~~\n\n~~~\n\n" + LONG,
            # "<x>" continues the paragraph in the quote, so the second
            # fence closes the first one. The script reads the quote text
            # below the lazy line "b" or below the head of an alert apart
            # from the lines above.
            "> a\nb\n> <x>\n> ~~~\n>\n> ~~~\n> ~~~\n> " + LONG + "\n> ~~~",
            "> [!NOTE]\n> <x>\n> ~~~\n>\n> ~~~\n> ~~~\n> " + LONG + "\n> ~~~",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        for head in (
            # The fence closes inside the block, so the text wraps. Both
            # parsers read a form feed as white space.
            "<x>\n<pre>\n\n</pre>\n\n",
            "<x\f>\n<pre>\n\n</pre>\n\n",
            # Neither parser reads an HTML block: GitHub reads no
            # non-breaking space in a tag, and markdown-it no control
            # character in a value.
            "<x\u00a0a=\x01>\n<pre>\n\n</pre>\n\n",
            # These blocks are paragraphs, and the fence closes at the fourth
            # line: a tag name has no "_", a block tag has text after it, and
            # "<x>" continues the paragraph above it.
            "<x_y>\n```\n\n```\n\n",
            "<x> a\n```\n\n```\n\n",
            "a\n<x>\n```\n\n```\n\n",
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + LONG), head + reflow(LONG))
        for unit in ("<x>\n~~~\n\n~~~\n\n```\n\n```\n\n", "<x>\n```\n\n<pre>\n```\n\n"):
            with self.subTest(unit=unit):
                self.assertEqual(linear_reflow(self, unit.__mul__, 2000), unit * 2000)

    def test_block_can_start_inside_a_paragraph_that_starts_with_a_tag(self) -> None:
        # A paragraph that starts with a tag ends at a line that starts a
        # block. Below that block, "<x>" alone on a line starts an HTML
        # block, which ends at the blank line. So the fence below the blank
        # line opens a code block, and the lines below stay as they are. A
        # block tag such as "<div>" starts an HTML block in the paragraph.
        for text in (
            "<b>x</b> t\n<div>\n```\n\n```\n\n" + LONG,
            "<b>x</b>\n```\n```\n<x>\n```\n\n```\n\n" + LONG,
            "<b>x</b> t\n# h\n<x>\n```\n\n```\n\n" + LONG,
            "> <b>x</b>\n> <div>\n> ```\n>\n> ```\n>\n> " + LONG,
            "1. a\n\n   <b>x</b> t\n   <div>\n   ```\n\n   ```\n\n   " + LONG,
            # Below the rows of a table, GitHub reads "<x>" as the start of
            # an HTML block.
            "<b>x</b> t\na | b\n--- | ---\n<x>\n```\n\n```\n\n" + LONG,
            "<b>x</b> t\na | b\n|---|---|\nc | d\n<x>\n```\n\n```\n\n" + LONG,
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # "<x>" continues the paragraph, so the fence closes at the fifth
        # line, and the text below wraps. "Key: value" and ": text" are
        # paragraph text too.
        for head in (
            "<b>x</b>\n<x>\n```\n\n```\n\n",
            "<b>x</b> t\nStatus: ok\n<x>\n```\n\n```\n\n",
            "<b>x</b> t\n: text\n<x>\n```\n\n```\n\n",
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + LONG), head + reflow(LONG))

    def test_html_block_can_start_in_the_text_of_a_list_item(self) -> None:
        # "<x>" alone after a list marker starts an HTML block in the item,
        # which ends at the blank line. So the fence below the blank line
        # opens a code block, and the text below it is code.
        for text in (
            "- <x>\n  ```\n\n  ```\n\n  " + LONG,
            "1. <x>\n   ```\n\n   ```\n\n   " + LONG,
            "- - <x>\n    ```\n\n    ```\n\n    " + LONG,
            # markdown-it reads an HTML block, which ends at the blank line.
            # GitHub has no block tag "search", so it reads a paragraph, and
            # the first fence closes at the fourth line.
            "- <search> x\n  ```\n\n  ```\n\n  " + LONG,
            # A pre element goes on to its end tag, so the list item in it is
            # HTML.
            "- <pre>\n  - " + LONG + "\n  </pre>",
            # markdown-it reads a pre element when a non-breaking space
            # follows the name, and GitHub reads a paragraph. So for GitHub
            # the fence opens a code block that holds the text below.
            "- <pre\u00a0>\n  ```\n\n  </pre>\n\n  " + LONG,
            # The end of the item cuts the pre element. But the HTML of both
            # parsers holds its start tag, so the element is still open
            # below the item, and it holds the text there. The same holds
            # for an element that starts below the first line of the item.
            "- <pre>\n  <x>\na\n   - " + LONG + "\n\n    code",
            "- a\n  <pre>\n  <x>\nb\n   - " + LONG + "\n\n    code",
            # The end tag of a style element ends the HTML block of the pre
            # element too. So the fence below it opens a code block that
            # holds the text below "</pre>". The pre element is still open
            # in the HTML, up to "</pre>".
            "- <pre>\n  </style>\n  ~~~\n  </pre>\n  " + LONG,
            "<pre>\n</style>\n~~~\n</pre>\n" + LONG,
            # A pre element can start in an HTML block that a blank line
            # ends. It is still open in the HTML below the block.
            "- <div>\n  <pre>\n\n  " + LONG + "\n  </pre>",
            "<div>\n<pre>\n\n" + LONG + "\n</pre>",
            # The end of the item cuts the processing instruction. Below it,
            # GitHub tries the first row as the delimiter row of the
            # paragraph "]]>". That makes no table, so GitHub reads both
            # rows as paragraph text, and markdown-it reads a table.
            "- <?\n]]>\n  |-|-|\n  |-|-|",
            # A non-breaking space in front of a fence makes it paragraph
            # text, so the pre element below it is HTML.
            "<x> text\n\u00a0~~~\n<pre>\n~~~\n\n" + LONG + "\n\n</pre>",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # Below the end of the element, the text wraps. This also holds below
        # the end tag of an element that the end of the item cut or that is
        # still open below an HTML block.
        for head in ("- <pre>\n  </pre>\n", "- <pre>\n  a\n</pre>\n\n", "<div>\n<pre>\n\n</pre>\n\n"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + "- " + LONG), head + reflow("- " + LONG))
        # A start tag in a fenced code block, in a quoted attribute value, or
        # in a comment opens no element, and an end tag can have spaces.
        for head in (
            "<x> text\n~~~\n<pre>\n~~~\n\n",
            '<div title="<pre>"></div>\n\n',
            "<div>\n<!-- <pre> -->\n</div>\n\n",
            "<div>\n<pre>\n</pre >\n\n",
        ):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + LONG), head + reflow(LONG))
        # Neither parser reads a script element when the name has a dotless
        # i. So the blank line ends the paragraph, and the text below wraps.
        head = "- <scr\u0131pt>\n  </script>\n\n"
        self.assertEqual(reflow(head + "  " + LONG), head + "  " + reflow("- " + LONG)[2:])

    def test_tag_below_a_definition_can_start_an_html_block(self) -> None:
        # markdown-it reads the definition as a block of its own, so "<x>"
        # below it starts an HTML block, which ends at the blank line. Then
        # the second fence opens a code block for markdown-it. GitHub reads
        # "<x>" as text of the paragraph of the definition, and the two
        # fences as one code block. So the lines below stay as they are.
        for text in ("[r]: /u\n<x>\n```\n\n```\n\n" + LONG, "# h\n[r]: /u 't'\n<x>\n```\n\n```\n\n" + LONG):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # With no fence, both parsers end the block at the blank line, and
        # the text below wraps.
        head = "[r]: /u\n<x>\n\n"
        self.assertEqual(reflow(head + LONG), head + reflow(LONG))
        # markdown-it reads no definition with a "javascript:" destination,
        # so both parsers read "<x>" as paragraph text, and the text below
        # the code block wraps.
        head = "[r]: javascript:foo\n<x>\n```\n\n```\n\n"
        self.assertEqual(reflow(head + LONG), head + reflow(LONG))

    def test_html_block_that_ends_at_an_end_text_goes_past_a_blank_line(self) -> None:
        # A processing instruction, a declaration, and a CDATA section end
        # at the line with "?>", ">", or "]]>", not at a blank line. So the
        # list item below the blank line is HTML, and it stays as it is.
        # markdown-it reads a declaration with a lowercase letter too.
        for start, end in (("<?php", "?>"), ("<!DOCTYPE x", ">"), ("<!x", ">"), ("<![CDATA[", "]]>")):
            with self.subTest(start=start):
                self.assert_unchanged(start + "\n\n- " + LONG + "\n" + end)
        for text in (
            # GitHub reads "<!x" as paragraph text, which ends at the blank
            # line. So the fence below the blank line opens a code block for
            # GitHub, and the code block goes past ">", where the declaration
            # of markdown-it ends. The lines below stay as they are.
            "<!x\n\n```\n>\n\n" + LONG + "\n```\n\n" + LONG,
            # The first fence is text of the declaration for markdown-it and
            # opens a code block for GitHub. So the second fence opens a code
            # block for markdown-it and closes one for GitHub.
            "<!x\n```\n>\n```\n\n" + LONG,
            # markdown-it also reads a pre element when a non-breaking space
            # follows the name, and GitHub reads paragraph text.
            "<pre\u00a0>\n```\n\n</pre>\n\n" + LONG,
            # The same holds in a "$$" block and in a paragraph that starts
            # with a tag, which the script keeps together.
            "$$\n<!x\n$$\n\n```\n>\n```\n" + LONG,
            "<x> a\n<!x\n\n```\n>\n```\n" + LONG,
            # Below a list item, a line with 4 columns of indent can be in
            # the item. There the pre element holds the text below the blank
            # line. This also holds when the list item line is in a block
            # above, here a paragraph that starts with a tag.
            "<x> a\n- b\n    <pre>\n\n  " + LONG + "\n  </pre>",
            "$$\n- a\n    <pre>\n  $$\n\n  " + LONG + "\n  </pre>\n$$",
            "<x> a\n- b\n\n  <x> a\n    <pre>\n\n  > a\n  > b\n  </pre>",
            "<x> a\n- b\n\n  $$\n    <pre>\n  $$\n\n  > a\n  > b\n  </pre>\n$$",
            # A lazy line at column 0 does not end the item either.
            "- a\n<x> a\n     <pre>\n\n  > a\n  > b\n  </pre>",
            # GitHub reads no pre element when a non-breaking space follows
            # the name. Neither parser reads a script element when the name
            # has a letter that is not ASCII, here a dotless i. So the lines
            # below are lazy text of the list item for GitHub, and they start
            # no table.
            "- a\n  <pre\u00a0>\n  </pre>\n|a|b|\n|-|-|",
            "- a\n  <scr\u0131pt>\n  </scr\u0131pt>\n|a|b|\n|-|-|",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # Below the end, the text wraps. In a list item, the block ends with
        # the item. A line indented 4 columns below paragraph text is text
        # of the paragraph, and it starts no block.
        for head in ("<?x ?>\n\n", "- a\n  <?x\n\n", "<x> a\n    <?x\n\n", "<x> a\n    <!x\n\n"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + LONG), head + reflow(LONG))
        head = "$$\na\n    <?x\n$$\n"
        self.assertEqual(reflow(head + "- " + LONG), head + reflow("- " + LONG))

    def test_line_that_only_the_script_reads_as_a_heading_is_paragraph_text(self) -> None:
        # Both parsers read "#" and a non-breaking space as text of the
        # paragraph above. So "-" below it is a setext underline, and the
        # line below that is indented code, not text of a list item.
        self.assert_unchanged("x\n#\u00a0\n-\n    " + LONG)
        # In a list item, the lines below are lazy text of the paragraph of
        # the item, so they start no table. The item stays open, so "\t- ~~~"
        # starts a list item in it. That item ends the paragraph, and "[r]:"
        # starts a reference definition, which a wrap could make valid.
        self.assert_unchanged("- a\n#\u00a0\na | b\n| - | - |")
        text = "- a\n#\u00a0\n\t- ~~~\n  [r]:\n  a b"
        self.assertEqual(reflow(text, width=4), text)
        # The same holds for such a line as the text of a list item. The
        # lines below are lazy text of its paragraph, so they start no table.
        for text in ("+ #\u00a0\na|b\n-|-", "+ #\u3000\na|b\n-|-", "> + #\u00a0\n> a|b\n> -|-"):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        self.assertEqual(reflow(">+ #\u00a0\n>a||\n>-|-", width=2), "> + #\u00a0\n> a||\n> -|-")
        # The text of the item wraps as prose. A heading in an item has no
        # paragraph, so a table can start below it.
        self.assertEqual(reflow("+ #\u00a0 a\nb\nc"), "+ #\u00a0 a b c")
        self.assertEqual(reflow("- # h\na|b\n-|-"), "- # h\n| a   | b   |\n|-----|-----|")

    def test_list_item_with_a_tab_in_its_indent_can_end_the_paragraph_above(self) -> None:
        # "\t- ~~~" starts a list item in the item above, and the fence in
        # it is no paragraph text. So "[r]:" below starts a reference
        # definition, which a wrap could make valid.
        text = "\n\t- ~~~\n  [r]:\n  a b"
        self.assertEqual(reflow("- a\nx" + text, width=4), "- a\n  x" + text)
        # When the new item or quote holds text, "[r]:" is lazy text of its
        # paragraph. The script reads no block in the line with the tab, so
        # the lines below it stay as they are.
        for line in ("\t- x", "\t1. x", "\t> x"):
            with self.subTest(line=line):
                text = "- a\n" + line + "\n  [r]:\n  a b"
                self.assertEqual(reflow(text, width=4), text)

    def test_number_that_cannot_start_a_list_does_not_open_one(self) -> None:
        # Only the number 1 can start a list directly below a paragraph. So
        # "2024." is text, no list is open, and the indented line is code.
        self.assert_unchanged("The year was\n2024. Then it ended.\n\n    " + LONG + "\n")
        # "2) `x" is text of the paragraph "a", which starts at column 0. So
        # markdown-it keeps the 2 spaces in front of "y" in the code span, and
        # the lines are not joined.
        self.assert_unchanged("a\n2) `x\n  y`")
        # The parsers read a number only in ASCII digits. So a fullwidth "1."
        # left of the list item is lazy text of its paragraph, and the item
        # goes on. The lines below the blank line are code in the item.
        self.assert_unchanged("- a\n  2) b\n  |\n\uff11. x\n\n      x\n      y")
        # At the start of the text too: the line is text of the paragraph
        # above it, and the lines below the blank line are code, not text of
        # a list item.
        self.assertEqual(reflow("a\n\uff11. b\n\n    x\n    y"), "a \uff11. b\n\n    x\n    y")
        self.assert_unchanged("\uff11. a\n\n    b\n    c")
        self.assert_unchanged("> \u0661) a\n>\n>     b\n>     c")
        # The text of such a line wraps as paragraph text, with no hanging
        # indent. It has no box.
        self.assertEqual(reflow("a\n\uff11. [ ] x y z", width=10), "a \uff11. [ ]\nx y z")

    def test_fence_inside_a_math_block_keeps_its_code(self) -> None:
        self.assert_unchanged("$$\n```\n$$\n\n" + LONG)
        # The fence is left of the inner item that holds "$$", so it is in the
        # outer item, and its code goes on to the end.
        self.assert_unchanged("- - a\n    $$\n  ```\n  $$\n  > a\n  > b")
        # Below the region or the blank line, "<div>" ends the list item, so
        # "$$" closes no block in the item. It is text of the HTML block that
        # "<div>" starts, and so are the quote lines.
        for text in (
            "- x\n  $$\n  <pre>\n<div>\n$$\n> a\n> b\n</div>",
            "- x\n  $$\n  <pre>\n  </pre>\n<div>\n$$\n> a\n> b\n</div>",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # With no closing line in the item, "$$" and "a" are a paragraph.
        tail = "\n\n<div>\n$$\n> a\n> b\n</div>"
        self.assertEqual(reflow("- x\n\n  $$\n  a" + tail), "- x\n\n  $$ a" + tail)

    def test_block_start_left_of_a_list_item_ends_a_math_block_in_it(self) -> None:
        # "# h" and "- c" are left of the list item, and both parsers start a
        # block at them, also directly below paragraph text. That ends the
        # item, so the "$$" below closes no block of the item: it starts a
        # paragraph outside the item. The lines of the code span are right
        # of the block of that paragraph, and markdown-it keeps the indent
        # of such a line in a code span, so they stay.
        for text in (
            "- a\n  $$\n# h\n$$\n  `x\n  y`\n",
            "   - a\n     $$\n- c\n$$\n     `x\n     y`\n",
            "- a\n  > - b\n  $$\n# h\n$$\n  `x\n  y`\n",
            "> - a\n>   $$\n> # h\n> $$\n>   `x\n>   y`\n",
            "1.   a\n     $$\n   # h\n$$\n     `x\n     y`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # With no code span, the lines join the paragraph that "$$" starts.
        self.assertEqual(reflow("- a\n  $$\n# h\n$$\n  x\n  y\n", 80), "- a\n  $$\n# h\n$$ x y\n")
        # "b" starts no block, so it is lazy text of the item, and the math
        # block goes on to the "$$" below it.
        self.assertEqual(reflow("- a\n  $$\nb\n  $$\n  x\n  y\n", 80), "- a\n  $$\nb\n  $$\n  x y\n")
        # The search from each opening line ends at "# h". It reads no line
        # between them (see math_marks()), so many opening lines take linear
        # time.
        linear_reflow(self, lambda count: "- a\n" + "  $$x\n" * count + "# h\n$$\n  x\n  y\n", 2000)

    def test_lines_below_a_math_block_that_changes_the_blocks_stay(self) -> None:
        # Both parsers read the lines of a math block as Markdown, and the
        # script reads no block in them. "> q" opens a quote, so the lines
        # below the block are lazy text of it, and markdown-it keeps the
        # indent of a lazy line in a code span. So the lines below the block
        # stay as they are.
        for text in (
            "- a\n  $$\n  > q\n  $$\n  `x\n  y`\n",
            "- a\n  $$\n  > $$\n  `x\n  y`\n",
            "- a\n  $$\n  - > q\n  $$\n  `x\n  y`\n",
            "$$\n> a\n$$\n-\n  a\nb\n    --",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # A line left of the list item ends the item below a heading, a
        # setext underline, or indented code, where no paragraph is open.
        # And a parser starts a list at "2. x" or at "+" left of the item.
        # The lines below the block are then outside the item, so they stay.
        for text in (
            "- a\n  $$\n  # h\n$$\n  `x\n  y`\n",
            "- a\n  $$\n  -\n$$\n  `x\n  y`\n",
            "- a\n  $$\n  =\n$$\n  `x\n  y`\n",
            "- a\n  $$\n2. x\n  $$\n  `x\n  y`\n",
            "- a\n  $$\n+\n$$\n  `x\n  y`\n",
            "- a\n  $$\n\n      code\n$$\n  `x\n  y`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # A fence at the start of the text of a quote line or of a list
        # item line can hold each line below it as code, so all the lines
        # below stay.
        for text in (
            "$$\n> ```\n> $$\n> # h\n> x\n> y\n> ```\n",
            "- a\n  $$\n  - ~~~\n    $$\n    x\n    y\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # Below a quote, the lines stay up to the end of the paragraph.
        self.assertEqual(reflow("$$\na\n> 0\n$$\nb\nc\n\nd\ne\n", 80), "$$\na\n> 0\n$$\nb\nc\n\nd e\n")
        # The lines "- y" and "=" of a formula are a list item and a setext
        # underline for the parsers. With no line left of the list item, no
        # quote, and no fence in the block, the lines below it wrap.
        self.assertEqual(
            reflow("1. a\n   $$\n   x\n   - y\n   =\n   $$\n   b\n   c\n", 80),
            "1. a\n   $$\n   x\n   - y\n   =\n   $$\n   b c\n",
        )
        self.assertEqual(reflow("$$\na\n- 0\n$$\nb\nc\n", 80), "$$\na\n- 0\n$$\nb c\n")
        # "  - y" holds a paragraph, so "$$" left of the list item is lazy
        # text of it and ends no item. And "~~~" inside the text of a line
        # opens no fence.
        self.assertEqual(reflow("- a\n  $$\n  x\n  - y\n$$\n  b\n  c\n", 80), "- a\n  $$\n  x\n  - y\n$$\n  b c\n")
        self.assertEqual(reflow("$$\nx\n- y ~~~ z\n$$\na\nb\n", 80), "$$\nx\n- y ~~~ z\n$$\na b\n")

    def test_dash_below_a_math_block_is_a_setext_underline(self) -> None:
        # markdown-it reads "$$a$$" as paragraph text, so "-" makes it a
        # heading, not a list item. The indented line below is code.
        self.assert_unchanged("$$a$$\n-\n    code\nend")

    def test_line_below_a_math_block_with_a_list_in_it_is_not_joined(self) -> None:
        # markdown-it reads "1. - a" in the math block as a list, so "x" is
        # lazy text in its inner item, and "---" is a rule in its outer item.
        self.assert_unchanged("$$\n1. - a\n      b\n$$\n  x\n    ---\n  ```")

    def test_quote_in_an_outer_list_item_and_a_quote_at_the_margin_stay_separate(self) -> None:
        self.assert_unchanged("- item\n  - nested\n  > in the item\n> at the margin")

    def test_fence_on_a_list_marker_line_keeps_its_code(self) -> None:
        self.assert_unchanged("- ```\n  a\n\n  b\n  c\n  ```")

    def test_fence_line_indented_four_columns_does_not_close_an_indented_fence(self) -> None:
        self.assert_unchanged("   ```\n    ```\na b\nc d\n```")

    def test_thematic_break_with_tabs_is_a_rule(self) -> None:
        self.assert_unchanged("*\t*\t*\n    - deep\nplain text")

    def test_indented_code_below_a_list_item_that_it_ends_is_unchanged(self) -> None:
        # The text of the item starts at column 5, so the lines with 4
        # columns of indent are outside the item: they are indented code.
        self.assert_unchanged("-    ```\n    a\n    b")
        self.assert_unchanged("- a\n        - deep item\n\n      " + LONG)

    def test_line_indented_past_a_paragraph_is_text_of_it(self) -> None:
        # Indented 4 columns below paragraph text, "```" opens no fence, "-"
        # starts no list item, and "<pre>" starts no HTML block. The code span
        # goes on to the last line, and "c" and "d" keep the spaces in front
        # of them. The lines below the paragraph stay as they are, and so
        # does the paragraph when a code span, a link title, or a tag can go
        # on into those lines, also past "    ```", where the script reads a
        # fence. In "[x](`)", the parsers read a link, and the tag after it
        # goes on to the last line.
        for text in (
            "- a\n  ===\n    b `x\n    y\n      ``` z`\n",
            'text [ab](c "d\n e\n    ```")',
            '[x](`) <i a="`d\n e\n    # h">',
            "a `b\n    ```\n   c\n   d\n    ```\ne` f\n",
            "text\n    - not a list\n",
            "a\n    <pre>b\n    c</pre>",
            "a\n    <pre>\nb\n    </pre>",
            "a |\n--\n$$x$$\n2) text\n    # title",
            "| a\n===\n    code\n2) text\n    # title",
            "- >a\n\n  |a|\n      --\na\n    -",
            "    ---\n```\n---\na\n    # h",
            # A line with "|" that starts no table is paragraph text too.
            "| a | b |\n    ```\nx t\n2. " + LONG + "\n</pre>\n    ```",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # With no span that goes on into them, the paragraph above wraps.
        for text, expected in (
            ("- a\n  ===\n    b |\n       code\n      ```\n", "- a\n  ===\n    b | code\n      ```\n"),
            ("$$\na\n$$\n-\n  a\nb\n    --", "$$\na\n$$\n-\n  a b\n    --"),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), expected)

    def test_list_item_below_a_paragraph_of_another_block_starts_a_list(self) -> None:
        # "2)" ends the list item or the quote that holds the paragraph above,
        # so it starts a list, and "- c" is a list item in it. "b" can be lazy
        # text of the quote, or a paragraph below it. So "2) b" can be a list
        # item or text of "b", and "- c" is not joined to it.
        for text in ("1. a\n\n   para\n2) b\n    - c\n", "> a\n2) b\n    - c\n", "> a\nb\n2) b\n    - c\n"):
            with self.subTest(text=text):
                self.assert_unchanged(text)

    def test_dash_and_a_vertical_tab_is_no_setext_underline(self) -> None:
        # Only spaces and tabs can be around the "=" or "-" of a setext
        # underline. "- " and a vertical tab or a form feed is a list item, so
        # a second run changes nothing.
        for text in ("- a\na\n- \v\nc", "- a\na\n- \f\nc", "1. a\n   b\n- \v\nc", "- a\n  b\n  - \v\n  c"):
            with self.subTest(text=text):
                once = reflow(text)
                self.assertEqual(reflow(once), once)
        self.assertEqual(reflow("- a\na\n- \v\nc"), "- a a\n- \v c")
        # The list item ends the paragraph above it, which wraps.
        for space in ("\v", "\f"):
            with self.subTest(space=space):
                self.assertEqual(reflow("a\nb\n- " + space + "\nc"), "a b\n- " + space + " c")

    def test_list_item_below_text_that_is_no_table_or_underline_is_text(self) -> None:
        # "| a |" with no delimiter row, and "--" with no paragraph above it,
        # are paragraph text. "2) second" is text of that paragraph, so the
        # line below the blank line is indented code and keeps its space.
        for text in ("| a |\n2) second\n\n    code \n", "--\n2) second\n\n    code \n"):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # "b |" is indented 4 columns below paragraph text, so it starts no
        # table for markdown-it. "2) x" is text, and the lines below the
        # blank line are code.
        self.assert_unchanged("a\n    b |\n:---\n2) x\n\n    a\n    b")
        # In a list item, "2) c" below the text of the item, or below a
        # paragraph in the item, is text of that paragraph. So the lines
        # below the blank line are code in the item.
        for text in (
            "- a\n  2) c\n\n      x\n      y",
            "1. a\n   2) c\n\n       x\n       y",
            "- a\n\n  b\n  2) c\n\n      x\n      y",
            "- a\n  2) b\n  |\n  2) c\n\n      x\n      y",
            "- Key: value\n  2) c\n\n      x\n      y",
            # A quote or an HTML block in the item is no paragraph: below
            # it, "2) b" starts a list, and the code is below that list.
            "- >\na\n  $$x$$\n2) b\n\n    x\n    y",
            "- <div>\n  2) b\n  $$\na",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # Below an underline, the text above it is a heading. So "2) second"
        # starts a list, and "- deep" is a list item in it.
        text = "| a |\nSetext\n===\n2) second\n    - deep "
        words = " ".join(["word"] * 14) + "\n      " + " ".join(["word"] * 15) + "\n      word"
        self.assertEqual(reflow(text + LONG), text + words)
        # markdown-it and GitHub read "b |" above ":---" as a table, which
        # ends the paragraph "a". So "2) second" starts a list here too.
        text = "a\nb |\n:---\n2) second\n    - c "
        self.assertEqual(reflow(text + LONG), text + words)
        # markdown-it reads "$$" as a row of the table "a |" in the math
        # block. So "2) second" starts a list here too.
        text = "$$\na |\n:---\n$$\n2) second\n    - c "
        self.assertEqual(reflow(text + LONG), text + words)

    def test_lines_below_a_list_item_with_no_text(self) -> None:
        # A list item can start with at most one blank line, so the blank
        # line ends the empty item "1.", and the line below it is indented
        # code.
        self.assert_unchanged("1.  \n\n      six " + LONG)
        # "> a" is a quote in the empty item "*", and ">" is a quote below
        # the list.
        self.assertEqual(reflow("*\n  > a \n>"), "*\n  > a\n>")
        # The paragraph "b" is in another list item, so "*" starts a list.
        # Below the empty item, "===" is a paragraph, "-" makes it a
        # heading, and the last line is code.
        self.assert_unchanged("- a\n\n  b\n*\n===\n-\n    " + LONG)
        # "a" is a paragraph in the empty item "-", and "- c" is a list item
        # in that item, so its text wraps at its own text column.
        rest = "\n      word word word word word word word word word word word word word word word\n      word"
        self.assertEqual(
            reflow("-\n  a\n    - c " + LONG),
            "-\n  a\n    - c word word word word word word word word word word word word word word" + rest,
        )
        # Below the list item "- a", "-" is an empty list item, not text of the
        # paragraph "a". So the line below it is a paragraph in that item.
        text = "- a\n-\n  " + " ".join(["word"] * 15) + "\n  " + " ".join(["word"] * 15)
        self.assertEqual(reflow("- a\n-\n  " + LONG), text)
        # "b" is lazy text of the paragraph in the list item "- a", so "- c"
        # can be a list item in "- a", or indented code below the list. The
        # lines below "b" stay as they are.
        for text in ("- a\n\n  ===\nb\n    - c " + LONG, "- a\n\n  |x|\nb\n    - c " + LONG):
            with self.subTest(text=text):
                self.assert_unchanged(text)

    def test_lines_below_a_list_item_whose_text_is_no_paragraph(self) -> None:
        # A heading, indented code, or a reference definition has no lazy
        # continuation lines. So the line below it ends each item that it is
        # left of, and the lines below the blank line are indented code in
        # the outer item, or below the list.
        for text in (
            "- # h\na\n\n    b\n    c",
            "- - # h\n  a\n\n      a\n      b",
            "- -     a\n  a\n\n      a\n      b",
            "- - [x]: /u\n  a\n\n      b\n      c",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # The title of a definition in a list item can be on the lines below
        # the item. It is no paragraph text, so it is not joined to the line
        # below it.
        for text in (
            '- [a]: /u\n  "title"\n  [a]',
            '- [a]: /u\n  "title\n  more"\n  [a]',
            '- [a]:\n  /u\n  "title"\n  [a]',
            '> - [a]: /u\n>   "title"\n>   [a]',
            # The title is not closed, so the line is no definition but
            # paragraph text, and "2." below it is text too.
            '- [a]:/u "t\n  2. x\n\n      a\n      b',
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)

    def test_rule_left_of_the_text_of_a_list_item_ends_the_item(self) -> None:
        # Left of the text of the list item that holds the paragraph, "---"
        # is a rule, not a setext underline. It ends the item, so the lines
        # below it are indented code in the outer item, or below the list.
        for text in (
            "- -\n    a\n  ---\n      a\n      b",
            "- a\n\n  b\n---\n    c\n    d",
            "1. # h\n      a\n---\n    - c " + LONG,
            "- -     a\n    a\n---\n    " + LONG,
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # "-" left of the text of the inner item is an empty list item in the
        # outer list. The line below it is indented code in that item. In the
        # second text, "    -" is a setext underline of "a", so "b" is a
        # paragraph of its own, and "-" ends the inner item there too.
        for text in ("- - # h\n      b\n-\n      " + LONG, "- - a\n    -\n    b\n-\n      c\nd"):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # "x" is lazy text of the paragraph "b" in the quote, and "---" is a
        # rule for both parsers. It ends the items right of it, so "    b"
        # and "      b" are indented code below the list or in the outer
        # item. "-" in the third text is an empty list item in the outer
        # item, which the blank line ends, so "      b" is indented code in
        # the outer item there too.
        for text in (
            "- a\n  > b\n  x\n---\n    b\nc\n",
            "- - a\n    > b\n    x\n  ---\n      b\n  c\n",
            "- - a\n    > b\n    x\n  -\n\n      b\n      c\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # With no blank line, "      b" is a paragraph in the empty item, and
        # "  c" is lazy text of it. With 4 columns of indent past the item,
        # "      ---" is lazy text of "b", and "y" and "z" are a paragraph
        # in the item.
        for text, expected in (
            ("- - a\n    > b\n    x\n  -\n      b\n  c\n", "- - a\n    > b\n    x\n  -\n      b c\n"),
            ("- a\n  > b\n  x\n      ---\n  y\n  z\n", "- a\n  > b\n  x\n      ---\n  y z\n"),
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), expected)

        # The rule ends half of the items. The script reads the line once
        # to find whether it is an empty list item, so the run time stays
        # linear.
        def make(count: int) -> str:
            lazy = " " * (2 * count) + "> [r]: /u\n" + " " * (2 * count) + "x\n"
            return "- " * count + "a\n" + lazy + " " * count + "---\ny\nz\n"

        linear_reflow(self, make, 12800)

    def test_list_item_that_starts_with_another_list_item(self) -> None:
        # "- - a" starts two list items, with their text at columns 2 and 4.
        # Below the blank line, the line with 6 columns of indent is a
        # paragraph in the inner item, not indented code in the outer item.
        text = "- - a\n\n      " + " ".join(["word"] * 15) + "\n      " + " ".join(["word"] * 15)
        self.assertEqual(reflow("- - a\n\n      " + LONG), text)
        # The fence with 6 columns of indent opens a code block in the inner
        # item, and the line below the blank line is code in it.
        self.assert_unchanged("- - a\n      ```\n\n    " + LONG)
        # The fence is the text of the inner item, so the lines below it are
        # code. A space and a tab after the inner marker go to column 8, more
        # than 4 columns past it: "a" is indented code in the inner item, and
        # so are the lines below the blank line.
        for text in ("- - ```\n\n      a\n      b\n    ```", "- - \ta\n\n        a\n        b"):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # The inner item of "- -" has no text, and "a" is left of its text
        # column. So "a" is a paragraph in the outer item, the fence opens a
        # code block in that item, and "- c" is code in it.
        self.assert_unchanged("- -\n  a\n    ```\n  - c " + LONG + "\n  ```")
        # The tab after the outer marker goes to column 4, so the text columns
        # are 4 and 6. The fence with 4 columns of indent ends the inner item
        # and opens a code block in the outer item.
        self.assert_unchanged("-\t- ```\n    ```\n    a\n    b")

    def test_item_columns_gives_the_text_column_of_each_item_on_a_line(self) -> None:
        for line, expected in (
            ("- - a", ([2, 4], "a")),
            ("1. - a", ([3, 5], "a")),
            # A tab goes to the next multiple of 4 columns.
            ("-\t- a", ([4, 6], "a")),
            # The space and the tab after "*" go to column 8, more than 4
            # columns past the marker, so the text column is one past it.
            ("  * \tb", ([4], "\tb")),
            ("1.     a", ([3], "    a")),
            # An item with no text.
            ("-", ([2], "")),
            ("- -", ([2, 4], "")),
            # A thematic break after a marker is the text of the item, and a
            # line that is a thematic break starts no item.
            ("1. * * *", ([3], "* * *")),
            ("- ---", ([], "- ---")),
            ("- a * * *", ([2], "a * * *")),
            # The parsers read a list number only in ASCII digits.
            ("\u0661. a", ([], "\u0661. a")),
            ("-a", ([], "-a")),
        ):
            with self.subTest(line=line):
                self.assertEqual(script.item_columns(line), expected)

    def test_deeply_nested_lists_take_linear_time(self) -> None:
        # Each item is in the item above it. The script reads the first
        # columns of the open items once for each line, not once for each
        # column of its indent.
        def make(count: int) -> str:
            return "\n".join("  " * level + "- a" for level in range(count))

        self.assertEqual(linear_reflow(self, make, 800), make(800))

    def test_items_above_one_long_pre_element_take_linear_time(self) -> None:
        # markdown-it reads each "- a | b" line as a table header, and GitHub
        # reads a list item, so the lines below each one stay. The script
        # reads the HTML from the pre tag of each item to the one end tag at
        # the end. A scan stops at the first tag that an earlier scan read.
        def make(count: int) -> str:
            return "- a | b\n--|--\n  <pre>\n\n" * count + "</pre>\n\ntext"

        self.assertEqual(linear_reflow(self, make, 2000, width=40), make(2000))
        # A comment with no end below it in the HTML of a scan goes on to the
        # end of that HTML. The script finds the end of a comment in a table,
        # so it does not read the comment again in each scan. After the
        # comment, each scan stops at the offset where an earlier scan went
        # on, before it reads the long tag there again.
        for end in ("", "-->\n", "--><x "):

            def make_comment(count: int, end: str = end) -> str:
                tag = "a" * count + ">" if end.endswith(" ") else ""
                return "- a | b\n--|--\n  <pre><!--\n\n" * count + end + tag + "</pre>\n\ntext"

            with self.subTest(end=end):
                self.assertEqual(linear_reflow(self, make_comment, 4000, width=40), make_comment(4000))

    def test_comment_in_html_ends_at_the_first_end_after_its_start(self) -> None:
        # A comment holds no tags. The "-->" must come after "<!--", and
        # before the end of the HTML of the scan. The first "-->" ends the
        # comment, not a later one, so "<pre>" between them is a tag.
        for markup, end, expected in (
            ("<!-- --><pre>", 13, "pre"),
            ("<!-- --><pre><!-- -->", 21, "pre"),
            ("<!-- <pre> --><pre>", 19, "pre"),
            ("<!--<pre>", 9, ""),
            ("<!---><pre>", 11, ""),
            ("<pre><!--</pre>", 15, "pre"),
            ("<pre><!--", 9, "pre"),
            ("<pre><!--</pre>--></pre>", 24, ""),
            ("<!-- --><pre>", 6, ""),
            ("<!-- --><pre>", 7, ""),
        ):
            with self.subTest(markup=markup, end=end):
                self.assertEqual(script.open_element(markup[:end]), expected)

    def test_quote_or_end_tag_in_html_reads_on_in_later_lines(self) -> None:
        # A quote that a quote of the same kind closes in a later line
        # starts an attribute value, and "</pre" with a ">" in a later line
        # and no "<" before it is an end tag. Else the tag ends at the quote,
        # and "</pre" is text.
        for markup, expected in (
            ('<pre><a b="\n</pre>', ""),
            ('<pre><a b="\n</pre>"', "pre"),
            ("<pre><a b='\n</pre>\n'>", "pre"),
            ('<pre><a b=\'\n"</pre>"', ""),
            ("<pre></pre\nx", "pre"),
            ("<pre></pre\nx>", ""),
            ("<pre></pre\n<x>", "pre"),
            ("<pre></pre <a b='\n</pre>", ""),
            ("<pre></pre <a b='\n>'", "pre"),
        ):
            with self.subTest(markup=markup):
                self.assertEqual(script.open_element(markup), expected)
                lines = markup.split("\n")
                self.assertEqual(script.LineFinder(lines).open_element(0, len(lines), lines[0]), expected)

    def test_open_element_of_a_finder_gives_the_result_of_a_scan_without_it(self) -> None:
        # The finder keeps the steps of earlier reads. A read that takes a
        # step of an earlier read must give the result of a full scan. Before
        # the script tag, an earlier read can have the pre element open, or
        # no element. A read from the textarea tag reads it as a tag, and a
        # read from above it reads it as text in a comment.
        lines = [
            "<pre>",
            "<!-- </pre> -->",
            "<script a='</pre>'>",
            "</pre >",
            "<!--",
            "<textarea",
            "-->",
            "</script>",
            "<style>",
        ]
        for order in (reversed, iter):
            finder = script.LineFinder(lines)
            for i in order(range(len(lines))):
                for j in range(i + 1, len(lines) + 1):
                    markup = "\n".join(lines[i:j])
                    with self.subTest(order=order.__name__, i=i, j=j):
                        self.assertEqual(finder.open_element(i, j, lines[i]), script.open_element(markup))
        # The same holds for reads with other ends and code ranges: '<a b="'
        # opens a quote that '">' closes, and "</pre>" is in the quote.
        # Without the line of '">', the quote is never closed and ends the
        # tag, and "</pre>" closes the element.
        finder = script.LineFinder(["<pre>", '<a b="', "</pre>", '">'])
        for j, code, expected in (
            (4, (), "pre"),
            (3, (), ""),
            (4, (range(3, 4),), ""),
            (4, (range(2, 3),), "pre"),
            (4, (), "pre"),
        ):
            with self.subTest(j=j, code=code):
                self.assertEqual(finder.open_element(0, j, "<pre>", code), expected)

    def test_line_start_end_skips_the_markers_before_the_text(self) -> None:
        # A list marker counts only with a space or a tab after it, and a
        # number has at most 9 digits. A non-breaking space is text.
        for line, expected in (
            ("> - [a]: /u", 4),
            ("1. > x", 5),
            ("  >\t2) y", 7),
            ("-x", 0),
            ("", 0),
            ("123456789. x", 11),
            ("1234567890. x", 0),
            (" \t ", 3),
            (">  > x", 2),
        ):
            with self.subTest(line=line):
                self.assertEqual(script.line_start_end(line), expected)

    def test_without_quote_markers_removes_one_space_after_each_marker(self) -> None:
        # The spaces and tabs before a marker go, and so does one space
        # after it. A tab after the last marker stays.
        for text, expected in (
            ("> > a", "a"),
            (">  a", " a"),
            (" >\t> b", "b"),
            (">\tc", "\tc"),
            (">>", ""),
            ("x > d", "x > d"),
            ("", ""),
        ):
            with self.subTest(text=text):
                self.assertEqual(script.without_quote_markers(text), expected)

    def test_line_that_starts_many_list_items_takes_linear_time(self) -> None:
        # The script finds the text column of each item on the line, with
        # tabs, in one pass over the line.
        for unit in ("- ", "1. ", "-\t", " * ", "+ 1) "):

            def make(count: int, unit: str = unit) -> str:
                return unit * count + "abc def ghi\n"

            with self.subTest(unit=unit):
                self.assertEqual(linear_reflow(self, make, 4000, width=40), make(4000))

    def test_tab_after_a_list_marker_can_start_indented_code(self) -> None:
        # A tab goes to the next multiple of 4 columns of the line. In
        # "  * " and a tab, the tab goes from column 4 to column 8, so the
        # text starts 5 columns past the marker: it is indented code, and
        # its spaces stay.
        for text in (
            "- a\n  * \tb   ",
            "- a\n  * \tb c d e f",
            " 1. \tabc def ghi jkl",
            "- x\n\n  - \tabc def ghi jkl",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=8), text)
        # In "- " and a tab, the tab goes from column 2 to column 4: the text
        # is a paragraph, and it wraps.
        self.assertEqual(reflow("- \tabc def ghi jkl", width=8), "- \tabc\n   def\n   ghi\n   jkl")

    def test_lines_below_a_tab_indented_quote_or_list_item_stay(self) -> None:
        # A tab and "> b" or a tab and "- b" below "- a" starts a quote or a
        # list item in the item of "a". The script keeps a line with a tab in
        # its indent as it is and reads no block in it. The lines below can
        # be lazy text of that block: markdown-it keeps the indent of "y`" in
        # the code span, and "--" is no setext underline of "a", so no table
        # starts below it. So the lines stay. "      2. x" and two tabs and
        # "c" are lazy text of the quote too.
        for text in (
            "- a\n\t> b\n  `x\n  y`\n",
            "- a\n\t> b\n  > c\n  `x\n  y`\n",
            "- a\n\t- b\n  --\n  |x|\n  |-|\n",
            "- a\n\t- b\n\tc\n  --\n  |x|\n  |-|\n",
            "- a\n\t> b\n      2. x\n  `x\n  y`\n",
            "- a\n\t> b\n\t\tc\n  `x\n  y`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 80), text)
        # They stay up to the end of the paragraph.
        self.assertEqual(reflow("- a\n\t- b\n  c\n  d\n\ne\nf\n", 80), "- a\n\t- b\n  c\n  d\n\ne f\n")
        # A list item with text or a blank line below the tab lines ends the
        # block, so the lines below it wrap.
        self.assertEqual(reflow("- a\n\t- b\n- c\n  d\n", 80), "- a\n\t- b\n- c d\n")
        self.assertEqual(reflow("- a\n\t- b\n\t- c\n\n  d\n  e\n", 80), "- a\n\t- b\n\t- c\n\n  d e\n")
        self.assertEqual(reflow("- a\n\t> b\n\nc\nd\n", 80), "- a\n\t> b\n\nc d\n")
        # Below a quote that can be open, a tab and "> b" is a line of that
        # quote, which the script reads, so the lines below wrap.
        self.assertEqual(reflow("- > - a\n\t> b\n  `x\n  y`\n", 80), "- > - a\n\t> b\n  `x y`\n")
        # Many such tab lines do not each read the lines below them.
        linear_reflow(self, lambda count: "- a\n" + "\t- b\n  c\n" * count, 3200)

    def test_tab_indented_fence_in_a_list_item_keeps_its_code(self) -> None:
        self.assert_unchanged("- item\n\t```\n  a\n  b\n\t```")

    def test_tab_indented_fence_line_does_not_close_a_fence(self) -> None:
        self.assert_unchanged("```\n\t```\na\nb\n```")

    def test_tab_indented_text_in_a_list_item_starts_a_paragraph(self) -> None:
        # The line with a tab stays as it is, and it starts a paragraph in
        # the item. So "2." below it starts no list, and the lines with 4
        # columns of indent past the item are code.
        for head in ("- # h\n\tb", "- # h\n\tKey: v", "- # h\n\t=", "- # h\n\t--", "- a\n\n\tb", "- [a]: /u\n\t="):
            with self.subTest(head=head):
                self.assert_unchanged(head + "\n  2. x\n\n      a\n      b")
        # A line with a tab that is no paragraph text of its own keeps the
        # paragraph above it open.
        self.assert_unchanged("- x\n\t|a|\n  2. x\n\n      a\n      b")

    def test_text_below_lazy_lines_stays_in_the_list_item(self) -> None:
        # ": a", "--", and "$$" are text of the paragraph of the item, and so
        # is the line below them. So the item goes on: the fence and the
        # quote are in it.
        long = "word " * 18
        for text in (
            "- x\n: a\nb\n    ```\n  - nested word \n",
            "1. a | b\n--\nSetext\n    ```\n   continued " + long + "\n",
            # The first quote is in the item, and the second is not.
            "- task\n$$\n  > a\n > b\n",
            # A lazy line cannot be underlined, so "---" is a rule, which
            # ends the item, and the indented line is code.
            "- x\n: a\nb\n---\n    code \n",
            # The indented "$$ a $$" and ": d" lines start a paragraph in the
            # item, and "foo" continues the paragraph of the quote.
            "- x\n\n  $$ a $$\n: a\nb\n    ```\n  - nested word \n",
            "- x\n\n  : d\nKey: v\n    ```\n  - nested word \n",
            "- x\n  > a\nfoo\n    ```\n  - nested word \n",
            # "b" continues the paragraph "a" in the item, so the fence is in
            # the item too.
            "- x\n$$ a $$\n\n  a\nb\n    ```\n  x \n  ```\n",
            # The line with a tab is paragraph text of the item, so the long
            # line continues it, and "\t---" is a setext underline.
            "2) b\n\n\ta |\n" + long + "\n\t---\nplain\n",
            # A table cannot start in a lazy line when its delimiter row is
            # left of the item. So "2." is text, and the lines below the blank
            # line are code in the item.
            "- x\nfoo | b\n-|-\n  2. x\n\n      a\n      b\n",
            "- x\n[ ]: a | b\n-|-\n  2. x\n\n      a\n      b\n",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # markdown-it ends the item above "Key: a |" and reads a table there.
        # The rows of that table are left of the item.
        rows = "Key: a |\n  :---\nKey: v\nsee " + long + "\n"
        self.assertTrue(reflow("- x\nend\n" + rows).endswith("\n" + rows))

    def test_long_line_of_words_that_start_blocks_takes_linear_time(self) -> None:
        # Each break of the line would start a block: "-" makes a list item
        # or a rule. The search for an earlier break tries a bounded number
        # of breaks, so the run time grows in a linear way also when the
        # width grows with the line. No break helps, so the lines stay.
        make = lambda count: "a" + " -" * count + "\n"  # noqa: E731
        self.assertEqual(linear_reflow(self, make, 2000, lambda count: 2 * count), make(2000))
        # A break up to 32 words back still helps. One more word back, the
        # lines stay.
        self.assertEqual(reflow("a b" + " -" * 32 + " c", width=66), "a\nb" + " -" * 32 + "\nc")
        self.assertEqual(reflow("a b" + " -" * 33 + " c", width=68), "a b" + " -" * 33 + " c")

    def test_many_lazy_lines_take_linear_time(self) -> None:
        # Each line is a lazy continuation line, and the lines below it stay
        # as they are. The script finds the end of those lines once.
        self.assertEqual(linear_reflow(self, lambda count: "- x\n" + ": a\n" * count, 4000), "- x\n" + ": a\n" * 4000)

    def test_many_quotes_with_lazy_lines_take_linear_time(self) -> None:
        # Each quote line below a lazy line continues the paragraph of the
        # quote above. The script reads the lines below the first quote for
        # a reference definition once.
        self.assertEqual(linear_reflow(self, lambda count: "> alpha\nbeta\n" * count, 2000), "> alpha\nbeta\n" * 2000)

    def test_long_quote_line_above_many_lazy_lines_takes_linear_time(self) -> None:
        # inside_spans() reads the text of the quote line above each lazy
        # line. That text stays the same for all the lazy lines, so it is
        # read once.
        linear_reflow(self, lambda count: "> " + " " * count + "x\n" + "y\n" * count, 6000)

    def test_tag_with_many_non_breaking_spaces_takes_linear_time(self) -> None:
        # For markdown-it, a non-breaking space in a tag can be white space
        # or a character of an attribute value without quotes. The test for
        # a tag of type 7 reads each character once, with no search through
        # the ways to split a run of such spaces.
        linear_reflow(self, lambda count: "<x a=x" + " b" * count + "!\n\ny\n", 4000)
        tag = script.MARKDOWN_IT_HTML[1]
        for text, expected in (
            ("<x a=x !>", True),
            ("<x a= x>", True),
            ("<x a=x b a=x/>", True),
            ("<x a=x b a=x`>", False),
            ("<x a='b'c>", False),
        ):
            with self.subTest(text=text):
                self.assertEqual(tag(text), expected)

    def test_many_tag_lines_above_headings_take_linear_time(self) -> None:
        # "<span>a</span>" starts no HTML block, and the heading below it
        # ends its paragraph. The script finds the end of the lines below
        # the first tag once, and the loop reads each heading in them.
        self.assertEqual(
            linear_reflow(self, lambda count: "<span>a</span>\n# h\n" * count, 2000), "<span>a</span>\n# h\n" * 2000
        )
        # The script keeps that end for each column of a list item, so a tag
        # in a list item between such tags does not make it find the end of
        # the lines below each tag again.
        unit = "- a\n  <span>a</span>\n  # h\n<span>a</span>\n# h\n"
        self.assertEqual(linear_reflow(self, lambda count: unit * count, 1000), unit * 1000)

        # Each tag is in a list item one level deeper than the tag above
        # it. The script keeps the facts of each line that it reads to find
        # the end of the lines below a tag (see LineFinder), so it does not
        # read the lines of the deeper items again for each tag.
        def nested(count: int) -> str:
            return "".join(
                "  " * k + "<span>a</span>\n" + "  " * k + "# h\n" + "  " * k + "- a\n" for k in range(count)
            )

        self.assertEqual(linear_reflow(self, nested, 320), nested(320))

        # A fence in the deepest item holds many blank lines. For the tag of
        # each item, the script looks for the end of the fence at the column
        # of that item. It reads the lines of the fence once for all those
        # columns (see LineFinder.region_end()).
        def fence(count: int) -> str:
            return "\n".join(
                [
                    line
                    for k in range(count)
                    for line in ("  " * k + "<span>a</span>", "  " * k + "# h", "  " * k + "- a")
                ]
                + ["  " * count + "```"]
                + [""] * (count * count)
                + ["  " * count + "```", ""]
            )

        self.assertEqual(linear_reflow(self, fence, 160), fence(160))

        # A "'" in a fence makes the script read the HTML in the lines below
        # a tag without the lines of the fences (see open_element_end()).
        # With no "<pre" or other start of a pre, script, style, or textarea
        # element in the lines, it reads none of them, below one fence and
        # below many, also with a long line of tags in the deepest item.
        def quoted(count: int) -> str:
            return "<span>a</span>\n" + "```\n'\n```\n# h\n" * count + "\nx y\n"

        self.assertEqual(linear_reflow(self, quoted, 2000), quoted(2000))

        def quoted_fence(count: int) -> str:
            indent = "  " * count
            return nested(count) + indent + "```\n" + indent + "'\n" + "\n" * (count * count) + "```\n\nx y\n"

        self.assertEqual(linear_reflow(self, quoted_fence, 160), quoted_fence(160))

        # With "<pre></pre>" in the deepest item, the HTML of the tag of each
        # item holds the long line. The script reads that line once for each
        # tuple of readings at its start (see LineFinder.open_element()),
        # also when the lines of each tag end at another line below it.
        def tags(count: int, pre: str = "") -> str:
            indent = "  " * count
            return (
                nested(count)
                + indent
                + "<i></i>" * (count * count)
                + pre
                + "\n"
                + indent
                + "```\n"
                + indent
                + "'\n```\n\nx y\n"
            )

        self.assertEqual(linear_reflow(self, tags, 160), tags(160))
        self.assertEqual(linear_reflow(self, lambda count: tags(count, "<pre></pre>"), 160), tags(160, "<pre></pre>"))

        def falling(count: int, pre: str = "") -> str:
            lines = "".join(" " * (2 * count - 1 - 2 * k) + "x\n" for k in range(count))
            return nested(count) + "  " * count + "<i></i>" * (count * count) + pre + "\n" + lines + "\nx y\n"

        for pre in ("", "<pre></pre>"):
            with self.subTest(pre=pre):
                self.assertEqual(linear_reflow(self, functools.partial(falling, pre=pre), 160), falling(160, pre))

        # The lines of each tag end at another line, and all of them hold a
        # comment with many blank lines. The finder goes over those lines in
        # steps that the reads for all tags share (see
        # LineFinder.html_state()).
        def comment(count: int) -> str:
            indent = "  " * count
            lines = "".join(" " * (2 * count - 1 - 2 * k) + "x\n" for k in range(count))
            return (
                nested(count)
                + indent
                + "<pre></pre>\n"
                + indent
                + "<!--\n"
                + "\n" * (count * count)
                + indent
                + "-->\n"
                + lines
                + "\nx y\n"
            )

        self.assertEqual(linear_reflow(self, comment, 160), comment(160))

    def test_reading_of_html_does_not_change_on_a_second_run(self) -> None:
        # The table above grows on the first run. The HTML of the tags below
        # it gives the same result on both runs, and the paragraph at the
        # end wraps on the first run.
        text = (
            "|a|bbbb|\n|-|-|\n|c|d|\n\n"
            + "".join(
                " " * (2 * k) + "<span>a</span>\n" + " " * (2 * k) + "# h\n" + " " * (2 * k) + "- a\n"
                for k in range(34)
            )
            + " " * 68
            + "<span>"
            + "".join(f"{k:03d}" for k in range(100))[:299]
            + "</span><pre></pre>\n"
            + " " * 68
            + "```\n"
            + " " * 68
            + "'\n  ```\n\n"
            + "alpha beta gamma delta " * 8
            + "\n"
        )
        once = reflow(text, width=40)
        self.assertEqual(reflow(once, width=40), once)
        self.assertIn("```\n\nalpha beta gamma delta alpha beta gamma\ndelta", once)

    def test_deeply_nested_quotes_take_linear_time(self) -> None:
        # The script reads the text of each quote as a document of its own,
        # down to MAX_QUOTE_DEPTH levels. Below that, the text stays as it
        # is, so the run time stays linear and no RecursionError is raised.
        def make(count: int) -> str:
            return "> " * count + "abc"

        self.assertEqual(linear_reflow(self, make, 64000), make(64000))
        # Each level reads two lines here.
        self.assertEqual(reflow(make(2000) + "\n" + make(2000)), make(2000) + "\n" + make(2000))

    def test_text_below_the_deepest_quote_that_the_script_reads_stays(self) -> None:
        depth = script.MAX_QUOTE_DEPTH
        self.assertEqual(reflow("> " * (depth + 1) + LONG, width=20), "> " * (depth + 1) + LONG)
        # Down to that depth, the script wraps the text at 1 column.
        self.assertEqual(reflow("> " * depth + "a b", width=20), "> " * depth + "a\n" + "> " * depth + "b")
        # The indent of a line below a quote is not the depth of the quote.
        # The lazy line stays as it is, and the text above it wraps.
        quoted = "\n".join(["> " + " ".join(["word"] * 7)] * 4) + "\n> word word"
        self.assertEqual(reflow("> " + LONG + "\n" + " " * depth + "x", width=40), quoted + "\n" + " " * depth + "x")

    def test_many_indented_lines_below_paragraph_text_take_linear_time(self) -> None:
        # Each indented line is text of the paragraph above it, and the
        # lines below it stay as they are, up to the next blank line. The
        # script finds that end once.
        for unit in ("x\n    # h\n", "| a | b |\n    # h\n", "- x\n      # h\n"):
            with self.subTest(unit=unit):
                self.assertEqual(linear_reflow(self, unit.__mul__, 6000), unit * 6000)

    def test_many_table_headers_take_linear_time(self) -> None:
        # markdown-it reads each "a |" line as a table header, with the line
        # below it as the delimiter row, and the rows below each header stay
        # as they are. The script finds the end of those rows once.
        # The same holds for the headers in the title of a definition.
        for make in (
            lambda count: "a |\n:---\n" * count,
            lambda count: '[r]: /u\n"t\n' + "a |\n:---\n" * count + 'end"',
        ):
            with self.subTest(text=make(1)):
                self.assertEqual(linear_reflow(self, make, 2000), make(2000))

    def test_many_tables_in_one_paragraph_of_github_take_linear_time(self) -> None:
        # Above each table header, the script looks for a delimiter row
        # that GitHub can have tried, up to the start of the paragraph (see
        # github_paragraph_start()). No line here starts a paragraph for that
        # function, so it reads each line above once, not again for each
        # table header.
        for unit in ("- a\n  |a|\n  |-|\n  |b|\n", "- a\nx | y\n--- | ---\n"):
            with self.subTest(unit=unit):
                self.assertEqual(linear_reflow(self, unit.__mul__, 1500), unit * 1500)
        # The blank line starts a paragraph, so the table below it has no
        # tried delimiter row above it, and it is formatted.
        above = "- a\n  |a|\n  |-|\n  |b|\n" * 2
        self.assertEqual(reflow(above + "\n  |c|d|\n  |-|-|"), above + "\n  | c   | d   |\n  |-----|-----|")

    def test_many_definitions_take_linear_time(self) -> None:
        # A paragraph below a reference definition can change where the
        # definition ends. The script reads each definition once, also when
        # many paragraphs are in the lines that can continue it.
        def rows(count: int) -> str:
            return "".join(f"text {k}\nKey: v\n" for k in range(count))

        for make, count in (
            (lambda count: "".join(f"[d{k}]: /u\n" for k in range(count)) + rows(count // 4), 2000),
            (lambda count: "[a]: /u 'x\n[b]: /u \"x\n[c]: /u (x\n" + rows(count), 500),
            (lambda count: "".join(f"2. [d{k}]: /u\n   text\n" for k in range(count)), 2000),
        ):
            with self.subTest(text=make(1)[:12]):
                self.assertEqual(linear_reflow(self, make, count), make(count))

    def test_many_definitions_that_keep_the_lines_below_take_linear_time(self) -> None:
        # The parsers read each definition, or the line below it, in
        # different ways, so the lines below it stay as they are, up to the
        # end that lazy_region_end() gives. The script finds that end once
        # for each column, also when the columns of the list items change.
        for make, count in (
            (lambda count: "".join(f"- [a{k}]: http://x\ntext alpha beta gamma\n" for k in range(count)), 2000),
            (lambda count: "".join(f'[a{k}]: http://x\n> "t alpha beta gamma\n' for k in range(count)), 2000),
            (
                lambda count: "".join(
                    f"- [a{k}]: u\ntext alpha beta\n1. [b{k}]: u\ntext alpha beta\n" for k in range(count)
                ),
                1000,
            ),
            (lambda count: "[r]: /u\n<!-- -->\n" * count, 2000),
        ):
            with self.subTest(text=make(1)[:12]):
                self.assertEqual(linear_reflow(self, make, count, width=40), make(count))
        # In the main loop, a lazy line in the lines that a call for another
        # column kept makes no new call, so the paragraph at the end wraps.
        above = "- x\n: a\n1. b\n: b\nx\n      <pre>\n\n"
        self.assertEqual(
            reflow(above + "alpha beta gamma delta epsilon zeta eta theta", width=20),
            above + "alpha beta gamma\ndelta epsilon zeta\neta theta",
        )

    def test_many_indented_table_headers_below_text_take_linear_time(self) -> None:
        # Below paragraph text, each "    |a|" line is a table header for
        # markdown-it. The script finds the end of the rows below them once.
        def make(count: int) -> str:
            return "> q\nx\n" + "    |a|\n:--\n" * count

        self.assertEqual(linear_reflow(self, make, 2000), make(2000))

    def test_many_html_regions_with_no_end_take_linear_time(self) -> None:
        # Each pre element or comment has no end below it, or only the one
        # end at the end of the text, so the script looks for that end from
        # each line that opens one: in a list item, in an HTML block, in a
        # math block, and below a table header of markdown-it in a list item.
        # It reads each line once for each end text.
        for make, count in (
            (lambda count: "- <pre> alpha beta gamma\n" * count, 6000),
            (lambda count: "- <div><pre> x\n" * count, 6000),
            (lambda count: "- $$ a\n  <pre>\n  $$\n" * count, 3000),
            (lambda count: "- a | b\n--|--\n  <pre>\n\n" * count, 1500),
            (lambda count: "- a | b\n--|--\n  <!--\n\n" * count + "-->\n", 2500),
        ):
            with self.subTest(text=make(1)[:12]):
                self.assertEqual(linear_reflow(self, make, count, width=40), make(count))

    def test_many_math_lines_with_no_closing_line_take_linear_time(self) -> None:
        # Each line "$$ x" can open a math block, and no line below it closes
        # one, so the script looks for a closing line from each of them. The
        # search reads the marks of math_marks() and no line, so it takes a
        # few steps: also with a fence below each line, with a line left of
        # the list item that ends the search, and with one text column for
        # each opening line.
        def make_columns(count: int) -> str:
            items = ["  " * depth + "- a\n" + "  " * (depth + 1) + "$$ x\n" for depth in range(count)]
            return "".join(items) + "Key: v\n" * (count * count)

        for make, count in (
            (lambda count: "$$ x\n" * count, 2000),
            (lambda count: "$$ x\n" * count + "```\n$$\n```\n", 2000),
            (lambda count: "$$ x\n" * count + "```\n```\n" * count, 2000),
            (lambda count: "- a\n" + "  $$ x\n" * count, 2000),
            (lambda count: "- a\n" + "  $$ x\n\n" * count, 2000),
            (lambda count: "- a\n  $$ x\n" * count, 2000),
            (lambda count: "> $$ x\n" * count, 2000),
            (lambda count: "$$ x\n<div>\n\n" * count, 2000),
            (lambda count: "- a\n" + "  $$ x\n" * count + "\nb\n$$\n", 2000),
            (make_columns, 128),
            (lambda count: make_columns(count) + "\nx\n$$\n", 128),
        ):
            with self.subTest(text=make(2)):
                linear_reflow(self, make, count)

        # Each search reaches the same fence line. Only the first one reads
        # its long indent.
        def make_indent(count: int) -> str:
            return "- a\n" + "  $$ x\n" * count + " " * (1024 * count) + "~~~\n"

        self.assertEqual(linear_reflow(self, make_indent, 500), make_indent(500))

        # Each nested list item has an opening line, and the fences below
        # are in all the items. So the search from each opening line passes
        # each fence with another text column. The script reads the lines of
        # a fence once for all the columns. So the text takes about as long
        # as the same text with "x" in place of "$$ x", where the script
        # makes no search: at most 2 times as long, and 0.05 s more for
        # short run times. The times vary, so a failed comparison is made a
        # second time before the test fails.
        def make_fences(opening: str) -> str:
            items = ["  " * depth + "- a\n" + "  " * (depth + 1) + opening + "\n" for depth in range(100)]
            fence = "  " * 100 + "```\n"
            return "".join(items) + (fence + "\n" * 100 + fence) * 100

        for _ in range(2):
            seconds = []
            for opening in ("x", "$$ x"):
                start = time.process_time()
                reflow(make_fences(opening))
                seconds.append(time.process_time() - start)
            if seconds[1] < 2 * seconds[0] + 0.05:
                break
        else:
            self.fail(f"{seconds[1]:.2f} s with the opening lines, {seconds[0]:.2f} s without them")

    def test_html_end_tag_with_a_long_name_and_no_end_takes_linear_time(self) -> None:
        # The end tag has no ">", so it ends no element. The script reads
        # its name once.
        def make(count: int) -> str:
            return "<div>\n</" + "a" * count + "\n\n"

        self.assertEqual(linear_reflow(self, make, 20000, width=40), make(20000))

    def test_line_finder_reads_each_line_once_for_searches_in_order(self) -> None:
        lines = ["a", "x", "b", "x", "c"]
        read: list[int] = []

        def is_x(line: str) -> bool:
            read.append(len(read))
            return line == "x"

        finder = script.LineFinder(lines)
        # Each start is in the range that the searches before it read: a
        # line found before, a search past that range, and no line found.
        self.assertEqual([finder.next("x", is_x, start) for start in (0, 1, 2, 4, 0)], [1, 1, 3, 5, 1])
        self.assertEqual(len(read), len(lines))
        # Another key has its own range, so it reads the lines again.
        self.assertEqual(finder.next("y", is_x, 2), 3)
        self.assertEqual(len(read), len(lines) + 2)

    def test_line_below_an_item_without_open_paragraph_ends_the_item(self) -> None:
        # The heading, the setext underline, the blank line, and the
        # underline with a tab end the paragraph of the item. The line below
        # them ends the item, and the quote lines are text of a paragraph.
        for head in (
            "- # h\n$$\n",
            "- > # h\n$$\n",
            "- # h\nx\n$$\n",
            "- x\n  --\nb\n",
            "- x\n: a\nb\n  --\nc\n",
            "- x\n$$\n\n$$\n",
            "- x\n$$\n# h\n$$\n",
            "- x\n\t---\nKey: v\n",
        ):
            with self.subTest(head=head):
                self.assert_unchanged(head + "    > a\n    > b\n")
        # In these items, the line above "| a |" is paragraph text, so "| a |"
        # and "|---|" continue that paragraph.
        for head in ("- <b>x</b>\n", "- [r]: not a link\n", "- # h\n  --\n", "- > x\n  --\n", "- # h\n  $$\n$$\n"):
            with self.subTest(head=head):
                self.assert_unchanged(head + "| a |\n|---|\n")

    def test_list_below_a_reference_definition_is_a_list(self) -> None:
        # A reference definition is not paragraph text, so "2." starts a
        # list, and the fence is in its item.
        self.assert_unchanged("[r]: /u\n2. x\n    ```\n   a\n   b\n    ```")

    def test_reference_definition_on_more_than_one_line_stays(self) -> None:
        # The destination of a definition can be on the next line, and its
        # title on the line below the destination. A title can cross a line
        # end. The text below the definition is a paragraph.
        for text in (
            "[a]:\nhttp://x\n[b]:\n\thttp://y\n",
            '[a]: /u\n"a\nKey: value\nb\nc"\n\n[a]',
            '[a]:\n/u "a\nb\nc"\n\n[a]',
            # A "|" in a title starts no table there.
            '[r]: /u\n"a|b\nc"\n\n[r]',
            '> [r]: /u\n> "a|b\n> c"\n\n[r]',
            # markdown-it reads a table in the title, which ends the
            # definition. The rows below the title are rows of that table,
            # also left of the list item that holds the definition.
            '[a]: /u\n"t\nb |\n:---\nrow"\nrow two ' + LONG,
            '- # h\n  [r]: /u\n"a |\n  :---\nb"\nc\nd',
            # A line of "--", a line with only a non-breaking space, and a
            # line of "$$" do not end a definition.
            '[r]: /u\n"a|b\n--\nc\nd"\n\n[r]',
            '[r]: /u\n"a|b\n\xa0\nc"\n\n[r]',
            "[a]:\n$$\n[a]",
            # The destination can follow the colon with no space.
            "[a]:/u\na",
            "[a\\]: b]:/u\na",
            '- [a\\]: b]: /u\n"t"\na',
            # markdown-it reads no definition with a label of only a
            # non-breaking space, but GitHub does. Both render the same text.
            "[\xa0]: /u\na",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        for definition in ('[a]: http://x\n"title"\n', '[a]:\nhttp://x\n"a\ntitle"\n', "[a]:\n  http://x\n"):
            with self.subTest(definition=definition):
                self.assertEqual(reflow(definition + LONG), definition + WRAPPED)
        # A title with text after it, a line that is no destination, and a
        # label with no destination are paragraph text, so "2." starts no
        # list, and the lines with 4 columns of indent are code. A table can
        # start on a line below a definition.
        for text in (
            '[a]: /u\n"title" text\n2. x\n\n    alpha\n    beta',
            "[a]:\nnot a destination\n2. x\n\n    alpha\n    beta",
            "[a]:\n2. x\n\n    alpha\n    beta",
            '[a]: /u(\n"title"\n2. x\n\n    alpha\n    beta',
            # An escaped bracket can be in a label, and can be all of it.
            "[\\]]: /u\n2. x\n    ```\n   a\n   b\n    ```",
            "[a\\]: b]: /u\n2. x\n    ```\n   a\n   b\n    ```",
            # A title with a "|" on the line of the label is valid, so "2."
            # starts a list, and the fence is in its item.
            '[a]: /u "a|b"\n2. x\n    ```\n   a\n   b\n    ```',
            # A destination can end with a backslash.
            "[a]: /u\\\n2. x\n    ```\n   a\n   b\n    ```",
            "[a]:\na |\n:---\nrow",
            '[r]: /u\n"title"\na |\n---\nrow one\nrow two',
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)

    def test_label_with_only_spaces_or_a_bracket_starts_no_definition(self) -> None:
        # Such a line is paragraph text. So "2." starts no list, and the
        # lines with 4 columns of indent are code. In the list item, "a" is
        # a lazy continuation line, so the quote in the item ends at the
        # quote below the list. Below the text "x" of an item, the line is a
        # lazy line of that text, so "2)" starts no list.
        for label in ("[ ]", "[a[b]"):
            with self.subTest(label=label):
                code = "\n2. x\n\n    alpha\n    beta"
                for title in ('"title"', '"x|"'):
                    self.assertEqual(reflow(label + ": /u\n" + title + code), label + ": /u " + title + code)
                quotes = "\n  > inner\n> outer"
                self.assertEqual(reflow("- " + label + ": /u\na" + quotes), "- " + label + ": /u a" + quotes)
                code = "\n  2) b\n\n      x\n      y"
                self.assertEqual(reflow("- x\n" + label + ": /u" + code), "- x " + label + ": /u" + code)

    def test_definition_that_markdown_it_reads_in_another_way_stays(self) -> None:
        # markdown-it reads no definition with a label of only a non-breaking
        # space or with a "javascript:" link, and a table header in the title
        # ends the definition, also left of the list item. GitHub reads a
        # definition in these cases, but not with a label of more than 999
        # characters. The lines stay as they are, and so do the lines below
        # them up to a blank line. So "2." below them is text, the lines with
        # 4 columns of indent stay code, and "===" stays below the label.
        code = "\n2. x\n\n    a\n    b"
        for text in (
            '[\xa0]: /u\n"title"',
            '[\xa0]: /u\n"|"',
            "[\xa0]: /u\na\n    --",
            '- [a]: /u\n"t\na |\n    --\nb"',
            '- - [a]: /u\n"t\na |\n      --\nb"',
            '- x\n\n  [a]: /u\n"t\na |\n    --\nb"',
            "[a]:javascript:alert(1)",
            "[a]: JavaScript:alert(1)",
            "[a]: <javascript:x>",
            "[a]: &#106;avascript:x",
            "[a]: &#xA0;javascript:x",
            "[a]: file:///a",
            "[a]: vbscript:x",
            "[a]: data:text/html,a",
            # markdown-it decodes the escapes and the entities in one pass,
            # and only an entity with a ";" and a valid number.
            "[a]:data:image/png\\&semi;x",
            "[a]: data:image/png&#59x",
            "[a]: data:image/png&#0000000059;x",
            "[a]: data:image/png&#1;;x",
            "[" + "a" * 1000 + "]:/u",
            "[" + "a" * 1000 + "]: /u",
        ):
            for below in (code, "\nfoo\nbar", "\n===" + code):
                with self.subTest(text=text[:40], below=below[:5]):
                    self.assert_unchanged(text + below)
        self.assert_unchanged('- [\xa0]: /u\n  "|"\n  2. x\n\n      a\n      b')
        # Both parsers read these definitions, so the text below them is
        # joined.
        for text in ("[a]: data:image/png;base64,x", "[a]: data:image/png&#x3B;x", "[a]: /javascript:x"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text + "\nfoo\nbar"), text + "\nfoo bar")
        # When one parser ends the list item at a line left of it, the lines
        # below stay as they are.
        self.assert_unchanged('- [a]: /u\n"t\na |\n    --\nb"\n\n    a\n    b')
        self.assert_unchanged("[\xa0]: /u\na\n    ```\n   a\n   b\n    ```")
        # markdown-it reads the "pre" element as HTML in the paragraph, so
        # the line ends in it stay.
        self.assert_unchanged("[\xa0]: <pre>\na\n[ ]: </pre>")
        # The line below text that looks like a definition, or below a
        # definition with no space after the colon, is paragraph text. The
        # lines from "    --" on stay, and the paragraph above them wraps.
        self.assertEqual(reflow("a\n[ ]: /u\n    --\n2. x\n\n    a\n    b"), "a [ ]: /u\n    --\n2. x\n\n    a\n    b")
        for text in (
            "a\n[a]:\nt\n    --\n2. x\n\n    a\n    b",
            "- [a]:/u\n\t=\n  2. x\n\n      a\n      b",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)

    def test_definition_with_an_escaped_line_end_in_angle_brackets_stays(self) -> None:
        # GitHub reads a backslash at the end of a line in angle brackets as
        # text of the destination, which goes on in the next line, also over
        # more lines, in a quote, before a title, and at the end of the
        # text. markdown-it reads no definition there. The lines stay as
        # they are, and so do the lines below them up to a blank line.
        for text in (
            "[r]:<\\\nx\nx>",
            "[r]:<\\\nx>\na b c d\n\n[a][r]\n",
            "[r]: <\\\nx>\na b c d\n\n[a][r]\n",
            "[r]:\n<\\\nx>\na b c d\n\n[a][r]\n",
            "[r]: <x\\\ny\\\nz>\na b c d\n\n[a][r]\n",
            "> [r]: <\\\n> y>\n> a b c d\n\n[a][r]\n",
            "[r]: <\\\ny> 't'\na b c d\n\n[a][r]\n",
            "[r]: <\\\ny>\n't'\na b c d\n\n[a][r]\n",
            "[r]:<\\\n`>\na<code>`\n\nalpha beta gamma `c`\n",
        ):
            for width in (6, 10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width=width), text)

    def test_line_that_github_reads_as_text_below_a_definition_stays(self) -> None:
        # GitHub reads a definition as text of a paragraph that goes on in
        # the line below it. So there "2." and "---" are text, and so is
        # indented code. The lines with 4 columns of indent below the blank
        # line are code. markdown-it reads a list item, a rule, or code, and
        # then a paragraph in the list item. The lines stay as they are.
        for text in (
            "[a]: /u\n2. x\n\n    a\n    b",
            "[a]:/u\n2. x\n\n    a\n    b",
            "[a]: /u\n---\n2. x\n\n    a\n    b",
            "[a]: /u\n    code\n2. x\n\n    a\n    b",
            "[a]: /u\n[b]: /v\n2. x\n\n    a\n    b",
            "- [a]: /u\n  2. x\n\n      a\n      b",
            # GitHub ends a list item that holds only definitions at the line
            # below two blank lines, so there the lines are code. markdown-it
            # reads a paragraph in the item.
            '- [a]: /u\n"t"\n\n\n    a\n    b',
            "- [a]: /u\n  [b]: /v\n\n\n    a\n    b",
        ):
            with self.subTest(text=text):
                self.assert_unchanged(text)
        # Both parsers read paragraph text below the definition.
        self.assertEqual(reflow("[a]: /u\nfoo\nbar"), "[a]: /u\nfoo bar")
        # Below the definition, a list item with text and a bullet or the
        # number 1 starts a list for both parsers, so the item wraps.
        for marker in ("- ", "* ", "1. "):
            with self.subTest(marker=marker):
                item = reflow(marker + LONG)
                self.assertNotEqual(item, marker + LONG)
                self.assertEqual(reflow("[a]: /u\n" + marker + LONG), "[a]: /u\n" + item)

    def test_definition_with_a_label_over_two_lines_stays(self) -> None:
        # Joined, the lines would be "[a b]: /u foo", which is no definition.
        for text in (
            "[a\nb]: /u\nfoo\n\n[a b]",
            "> x\n>\n[a\nb]: /u\nfoo\n\n[a b]",
            "[x]: /y\n[a\nb]: /u\nfoo\n\n[a b] [x]",
            "- [a\n  b]: /u\n  foo\n\n  [a b]",
            "> [a\n> b]: /u\n> foo\n\n[a b]",
            "[a\\\nb]: /u\nfoo\n\n[a\\ b]",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # A link text over two lines is no label, and the lines join.
        self.assertEqual(reflow("[a\nb] c"), "[a b] c")

    def test_lines_of_a_definition_with_a_label_over_two_lines_stay(self) -> None:
        # The title of the definition goes on over a line that the script
        # reads as a block of its own, such as a "Key: value" line, and the
        # label can too. Both parsers read one definition. Joined, "text"
        # and "foo" would be 'text" foo', and the title would not be valid.
        for middle in ("Title: a", ": x", "!`ls`", "$$", "[c]: x"):
            text = '[a\nb]: /u\n"one\n' + middle + '\ntext"\nfoo\n\n[a b]\n'
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # Another definition can start below the first one, with a label of
        # one line or of more than one.
        for text in (
            '[a\nTitle: b\nc]: /u "t"\nfoo\n\n[a Title: b c]\n',
            '[a\nb]: /u\n[c\nd]: /v\n"one\nTitle: x\ntext"\nfoo\n\n[a b] [c d]\n',
            '[a\nb]: /u\n[c]: /v\n"one\nTitle: x\ntext"\nfoo\n\n[a b] [c]\n',
            '[a]: /u\n[c\nd]: /v\n"one\nTitle: x\ntext"\nfoo\n\n[a] [c d]\n',
            '[a\nb]:\n/u\n"one\nTitle: a\ntext"\nfoo\n\n[a b]\n',
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # The text below the definition is a paragraph of its own, and wraps.
        self.assertEqual(reflow("[a\nb]: /u\n" + LONG), "[a\nb]: /u\n" + WRAPPED)
        # Lines with a label that ends with no colon, or does not end, are
        # paragraph text, and they join. A label with text after the
        # destination starts no valid definition, but the lines stay.
        self.assertEqual(reflow("[a\nb] c\nd"), "[a b] c d")
        self.assertEqual(reflow("[a\nb c\nd"), "[a b c d")
        self.assertEqual(reflow("[a\nb]: /u x\nfoo"), "[a\nb]: /u x\nfoo")

    def test_many_definitions_with_labels_over_two_lines_take_linear_time(self) -> None:
        # The script reads the lines of each label once. A label that does
        # not end goes on to the end of the paragraph.
        for make in (lambda count: "[a\nb]: /u\n" * count + LONG, lambda count: "[" + "a\n" * count):
            with self.subTest(text=make(2)):
                linear_reflow(self, make, 4000)

    def test_definition_in_a_list_item_with_a_label_over_two_lines_stays(self) -> None:
        # The label starts on the line of the list marker. Joined, "b]: /u"
        # and "foo" would be "b]: /u foo", which is no definition, and the
        # link "[a : x b]" would be text.
        for text in (
            "- [a\n  : x\n  b]: /u\n  foo\n\n[a : x b]\n",
            '- [a\n  b]: /u\n  "one\n  Title: a\n  text"\n  foo\n\n[a b]\n',
            "- - [a\n    b]: /u\n    foo\n\n[a b]\n",
            "> - [a\n>   b]: /u\n>   foo\n\n[a b]\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
                self.assertEqual(reflow(text, 20), text)
        # The text below the definition is a paragraph of its own, and wraps.
        half = " ".join(["word"] * 15)
        self.assertEqual(reflow("- [a\n  b]: /u\n  " + LONG), "- [a\n  b]: /u\n  " + half + "\n  " + half)
        # A list item left of the text of the item ends the label. Lines with
        # a label that ends with no colon, or does not end, are paragraph
        # text, and they join.
        self.assertEqual(reflow("- [a\n- b]: /u\n  c"), "- [a\n- b]: /u c")
        self.assertEqual(reflow("- [a\n  b] c\n  d"), "- [a b] c d")
        self.assertEqual(reflow("- [a\n  b c\n  d"), "- [a b c d")

    def test_block_in_a_list_item_between_the_lines_of_a_label_stays(self) -> None:
        # Less than 4 columns past the text of the item, "```" opens a fence
        # and "# h" is a heading: no parser reads a definition. GitHub reads
        # "===" and "--" there as a setext underline and "|-|" as the
        # delimiter row of a table, so it reads no definition, but
        # markdown-it reads one. For GitHub the list ends at "b]: /u", and
        # "    x" is indented code below it, which "y" must not join.
        for text in (
            "- [a\n    ```\nb]: /u\n\n    x\ny\n",
            "- [a\n    # h\nb]: /u\n\n    x\ny\n",
            "- [a\n  ===\nb]: /u\n\n    x\ny\n",
            "- [a\n    ===\nb]: /u\n\n    x\ny\n",
            "- [a\n  --\nb]: /u\n\n    x\ny\n",
            "- [a\n    |-|\nb]: /u\n\n    x\ny\n",
            "- [a\n  b\n  ===\nc]: /u\n\n    x\ny\n",
            "1. [a\n   ===\nb]: /u\n\n    x\ny\n",
            # A tab goes to column 4, which is 2 columns past the item.
            "- [a\n\t```\nb]: /u\n\n    x\ny\n",
            "- [a\n\t===\nb]: /u\n\n    x\ny\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # "#" and a non-breaking space is text there, so the label goes on,
        # and "destination another" makes the definition not valid.
        text = "- [a\n    #\u00a0h\n  b]:\n destination another\n"
        self.assertEqual(reflow(text, 10), text)

    def test_marker_four_columns_past_the_block_goes_on_with_a_label(self) -> None:
        # Below "   - [a", a marker at column 4 is left of the text of the
        # item, but 4 columns past column 0, so it starts no list item: it
        # is text of the label. Joined to "b]: /u", "x" would make the
        # definition not valid. In the same way, the item that holds the
        # marker can be an item further out, as "  -" with its text at
        # column 6, or column 0.
        for text in (
            "   - [a\n    - x\nb]: /u\nx\n",
            "   10. [a\n    -\nb]: /u\nx\n",
            "   - [a\n    2) x\nb]: /u\nx\n",
            "- x\n     - [a\n      - x\n  b]: /u\n  x\n",
            "  -   - [a\n     - x\nb]: /u\nx\n",
        ):
            for width in (80, 10):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)

    def test_hash_and_a_non_breaking_space_go_on_with_a_label(self) -> None:
        # The parsers read "#" and a non-breaking space as text, not as a
        # heading, so the label goes on below it. "destination another" is
        # no destination, so no definition is valid. Wrapped to "destination"
        # and "another", it would be valid, and the parsers would show only
        # "another".
        for text in (
            "[a\n#\u00a0h\nb]:\ndestination another\n",
            "- [a\n  #\u00a0h\n  b]:\n destination another\n",
        ):
            for width in (80, 10):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # A title goes on below such a line too. Joined to the end of the
        # title, "x y z" would make the definition not valid.
        for text in ('[a]: /u\n"t\n#\u00a0h\nu"\nx y z\n', '> [a]: /u\n> "t\n> #\u00a0h\n> u"\n> x y z\n'):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_definition_that_is_not_valid_with_a_label_over_two_lines_stays(self) -> None:
        # The script reads ": x" as a block of its own, and "b]:" and the
        # lines below it as a paragraph. Wrapped, "destination another"
        # would be "destination" and "another", which makes the definition
        # valid, and the parsers would show only "another".
        for text in (
            "[a\n: x\nb]:\ndestination another\n",
            "- [a\n  : x\n  b]:\n  destination another\n",
            '[a\n: x\nb]:\n/u "t" x\n',
            '[a\n: x\nb]: /u "t\nmore words here" x\n',
        ):
            for width in (80, 20, 10, 6):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        # No parser reads a definition there, so the blocks between the
        # lines of the label keep their kinds: a fence in the list item, and
        # a setext heading above a list item.
        for text in ("- [a\n    ```\n  b]:\n  2) x\ny\n", "[a\n=\n2) x\nb]:\na|b\n-|-\n"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, 20), text)
        # A paragraph below the lines that the parsers read still wraps.
        text = "[a\n: x\nb]:\ndestination another\n\n"
        self.assertEqual(reflow(text + LONG), text + WRAPPED)
        linear_reflow(self, lambda count: text * count + LONG, 2000)

    def test_many_list_items_with_labels_over_two_lines_take_linear_time(self) -> None:
        for make in (
            lambda count: "- [a\n  b]: /u\n" * count + LONG,
            lambda count: "- [a\n  b c\n" * count + LONG,
            lambda count: "- [" + "a\n  " * count,
        ):
            with self.subTest(text=make(2)):
                linear_reflow(self, make, 2000)
        # The script looks for the end of the definition only when the label
        # ends. In nested items, the lines below each item can go on with
        # its text, and the label of each item ends at the "[" below it. The
        # length of the text grows with the square of the number of items.
        linear_reflow(self, lambda count: "".join(" " * (2 * level) + "- [a\n" for level in range(count)), 600)

    def test_nested_list_items_with_definitions_take_linear_time(self) -> None:
        # For GitHub, a line indented 4 columns continues a definition, and
        # each item is indented past the item above it. So the lines that can
        # go on with the definition of each item, and the lines that stay as
        # they are below it, go on to the end of the list. The search for the
        # lines that stay reads them about once. The scan for the end of the
        # definition of each item below the first reads them again, but it
        # takes the indent of each line from a list that the script makes
        # once, so a line takes the same time for each item, not a time that
        # grows with its indent. The length of the text grows with the square
        # of the number of items, and so does the number of lines that the
        # scans read. A fence right of the items starts a region only for the
        # last items, whose text is less than 4 columns left of it. A fence
        # at column 0 starts one for each item, and then the script reads the
        # lines once for each item, but it reads the indent of each line only
        # once.
        for make in (
            lambda count: "".join("  " * level + "- [a]: /u\n" for level in range(count)),
            lambda count: "".join("  " * level + "- [a\n" + "  " * level + "  b]: /u\n" for level in range(count)),
            lambda count: "".join("  " * level + "- [a]: /u\n" for level in range(count)) + "  " * count + "```\n",
            lambda count: "".join("  " * level + "- [a]: /u\n" for level in range(count)) + "```\n",
        ):
            with self.subTest(text=make(2)):
                self.assertEqual(linear_reflow(self, make, 400), make(400))

    def test_lazy_region_end_reads_each_quote_line_once(self) -> None:
        # Below nested list items with definitions and a fence at column 0,
        # the script searches the lines below each item for the end of the
        # lines that stay. A quote line there ends the search when it ends a
        # paragraph, and a read of it takes time in proportion to its length.
        # The script reads each line once for all items.
        quote = "> " * 50 + "a"

        def reads(count: int) -> int:
            text = "".join("  " * level + "- [a]: /u\n" for level in range(count)) + quote + "\n~~~\n"
            wrapped = script.quote_ends_with_no_paragraph
            with unittest.mock.patch.object(script, "quote_ends_with_no_paragraph", wraps=wrapped) as spy:
                self.assertEqual(reflow(text, 80), text)
            return sum(call.args[0] == quote for call in spy.call_args_list)

        self.assertEqual(reads(20), reads(10))

    def test_lines_below_quotes_in_nested_list_items_take_linear_time(self) -> None:
        # Below each quote "> a", "> -|" in nested list items, the lines below can
        # stay up to the end of the lines that lazy_region_end() gives, here
        # a long region with a fence at column 0 below it. Each list item has
        # a column of its own, and the search for each column reads the
        # region again, up to 8 times (see keep_lazy_region()).
        def head(depth: int) -> str:
            return "".join(
                "  " * level + "- a\n" + "".join("  " * (level + 1) + line + "\n" for line in ("> a", "> -|", "b"))
                for level in range(depth)
            )

        def reads(tail: str, depth: int) -> int:
            text = head(depth) + (tail + "\n") * (depth * depth) + "~~~\n"
            wrapped = script.starts_raw_region
            with unittest.mock.patch.object(script, "starts_raw_region", wraps=wrapped) as spy:
                reflow(text, 80)
            return sum(call.args[0] == tail for call in spy.call_args_list)

        for tail in ("Key: x", "<!-- -->", "    <!-- -->"):
            with self.subTest(tail=tail):
                # The input grows about 4 times from depth 16 to depth 32.
                self.assertLessEqual(reads(tail, 32), 4 * reads(tail, 16))
        # A long line below the quotes is read up to 10 times, at any depth,
        # also when blank lines below the region make the text longer.
        long_line = "x" + " " * 256

        def long_reads(depth: int) -> int:
            text = head(depth) + long_line + "\n~~~\n~~~\n\n# h\n" + "\n" * 256
            wrapped = script.starts_raw_region
            with unittest.mock.patch.object(script, "starts_raw_region", wraps=wrapped) as spy:
                reflow(text, 80)
            return sum(call.args[0] == long_line for call in spy.call_args_list)

        self.assertEqual(long_reads(32), long_reads(16))

    def test_walk_below_quotes_reads_each_fence_line_about_once(self) -> None:
        # Past the limit of searches below the quotes "> a", "> -|" in 12
        # nested list items, quote_rest_end() walks the lines below them.
        # There, fences indented 30 columns have markers of many lengths, and
        # no line closes them, or one line closes all of them. The walk reads
        # the lines below each fence from the end that it read so far.
        head = "".join(
            "  " * level + "- a\n" + "".join("  " * (level + 1) + line + "\n" for line in ("> a", "> -|", "b"))
            for level in range(12)
        )

        def reads(count: int, last: str) -> int:
            fences = "".join(" " * 30 + "`" * (k + 3) + "\n" for k in range(count))
            text = head + fences + "Key: x\n" * (count * count) + last
            with unittest.mock.patch.object(script, "closes_fence", wraps=script.closes_fence) as spy:
                self.assertEqual(reflow(text, 80), text)
            return spy.call_count

        for last in ("~~~\n", "`" * 40 + "\n" + "Key: y\n" * 100):
            with self.subTest(last=last[:8]):
                # The input grows about 3 times from 16 to 32 fences.
                self.assertLessEqual(reads(32, last), 4 * reads(16, last))

    def test_walk_below_quotes_ends_an_indented_fence_left_of_its_item(self) -> None:
        # Past the limit of searches below the quotes "> a", "> -|" in 11
        # list items, quote_rest_end() walks the lines below them. The text
        # columns of the items are at most 13, so the fence line indented 18
        # columns is no fence in any of them, and "~~~" with no indent is a
        # fence for both parsers. So "alpha" and "beta" below it wrap.
        specs = [("0" * count + "1", 1) for count in range(9)] + [("000000001", 2), ("000000001", 3)]
        text = "".join(
            number
            + "."
            + " " * spaces
            + "a\n"
            + "".join(" " * (len(number) + 1 + spaces) + line + "\n" for line in ("> a", "> -|", "b"))
            for number, spaces in specs
        )
        text += " " * 18 + "```\n~~~\n~~~\n\nalpha\nbeta\n"
        self.assertEqual(reflow(text, 80), text.replace("alpha\nbeta", "alpha beta"))

    def test_suffix_minima_gives_the_least_value_of_each_suffix(self) -> None:
        rng = random.Random(7)
        values = [rng.randrange(20) for _ in range(37)]
        self.assertEqual(script.suffix_minima(values), [min(values[p:]) for p in range(len(values))])
        self.assertEqual(script.suffix_minima([]), [])

    def test_reuse_checks_take_linear_time(self) -> None:
        # The check for a reusable end in keep_lazy_region() reads the least
        # indent of the raw regions from suffix_minima(), which gets the raw
        # regions of each search once. Here each list item checks all the
        # "<!-- -->" lines below the items.
        def work(count: int) -> int:
            text = "> a\n> -|\nx\n=\n" + "  - a\n    > a\n    > -|\n    b\n" * count + "        <!-- -->\n" * count
            with unittest.mock.patch.object(script, "suffix_minima", wraps=script.suffix_minima) as spy:
                reflow(text, 80)
            return sum(len(call.args[0]) for call in spy.call_args_list)

        self.assertGreater(work(256), 0)
        self.assertLessEqual(work(1024), 4 * work(256))

    def test_quote_searches_count_again_below_the_lines_that_stay(self) -> None:
        # Each section has a quote with a table in a list item below an
        # unsure quote, and a fence at column 0 that both searches read to.
        # Only the second search in each section starts in lines that stay,
        # so the limit of 8 such searches is not reached. Both parsers read
        # "alpha" and "beta" as one paragraph.
        section = "> | Field |\n> | --- |\n2. item\n   > | Field |\n   > | --- |\n   2. item\n~~~\n~~~\n\n"
        for count in (8, 9, 20):
            with self.subTest(count=count):
                self.assertTrue(reflow(section * count + "alpha\nbeta\n", 80).endswith("\n\nalpha beta\n"))
                quoted = "".join(
                    ("> " + line).rstrip(" ") + "\n" for line in (section * count + "alpha\nbeta").split("\n")
                )
                self.assertTrue(reflow(quoted, 80).endswith("\n>\n> alpha beta\n"))
        # Past the limit, the lines stay only up to the first line with no
        # indent below a blank line. Each list item has a column of its own.
        items = "".join(
            f"{number}.{' ' * spaces}a\n"
            + "".join(" " * (len(number) + 1 + spaces) + line + "\n" for line in ("> a", "> -|", "b"))
            for number, spaces in [("0" * zeros + "1", 1) for zeros in range(9)]
            + [("000000001", spaces) for spaces in (2, 3, 4)]
        )
        self.assertEqual(reflow(items + "~~~\n~~~\n\nalpha\nbeta\n", 80), items + "~~~\n~~~\n\nalpha beta\n")
        # A raw region goes on past the blank line, so the lines stay up to
        # its end.
        self.assertEqual(
            reflow(items + "~~~\n\nx\ny\n~~~\n\nalpha\nbeta\n", 80), items + "~~~\n\nx\ny\n~~~\n\nalpha beta\n"
        )

    def test_lines_below_nested_definitions_read_the_same_in_a_second_run(self) -> None:
        # The searches below nested reference definitions have no limit, so
        # a wrap above them changes nothing below them. Both parsers read
        # "a" and "b" as one paragraph.
        top = "This paragraph has enough words to wrap once when the formatter uses its default width.\n\n"
        nested = "".join("  " * level + "- [a]: /u\n" for level in range(8))
        text = top + nested + "x\n" * 10 + "~~~\n~~~\n\na\nb\n"
        once = reflow(text, 80)
        self.assertTrue(once.endswith("\n\na b\n"))
        self.assertEqual(reflow(once, 80), once)
        nested = "".join("  " * level + "- [a]: /u\n" for level in range(7))
        text = "".join("> " + line + "\n" for line in (top + nested + "x\n" * 22 + "~~~\n~~~\n\na\nb").split("\n"))
        once = reflow(text, 80)
        self.assertTrue(once.endswith("> a b\n"))
        self.assertEqual(reflow(once, 80), once)

    def test_lines_in_a_raw_region_that_a_search_jumped_over_get_their_own_search(self) -> None:
        # The search from "- [a]: /u" reads "<pre>" as a raw region that
        # goes on to the line with "</pre>". The search from "  1. [b]: /u"
        # reads the fence " ```" in that region, which goes on below the
        # blank line. markdown-it reads the fence there, with "</pre>" as
        # its text, so the pre element above stays open, and holds
        # "alpha beta gamma delta". The line stays as it is.
        text = "- [a]: /u\n<pre>\n</script>\n  1. [b]: /u\n ```\n  </pre>\n\n```\nalpha beta gamma delta\n"
        self.assertEqual(reflow(text, 10), text)

    def test_lazy_region_end_reads_the_text_only_of_lines_with_little_indent(self) -> None:
        # lazy_region_end() reads the text of a line, to find a heading or a
        # quote line that ends a paragraph, only when the line has less than
        # 4 columns of indent. Below nested list items with a fence at column
        # 0, as in the test above, it reads each line once for each item, so
        # a read of each whole line would take time that grows with the cube
        # of the number of items. Each line here records when it is stripped.
        stripped: list[str] = []

        class Line(str):
            def lstrip(self, chars: str | None = None, /) -> str:
                stripped.append(str(self))
                return str.lstrip(self, chars)

        texts = ["  " * level + "- [a]: /u" for level in range(8)] + ["```"]
        indents = [len(text) - len(text.lstrip(" ")) for text in texts]
        script.lazy_region_end([Line(text) for text in texts], 0, 2, None, indents)
        self.assertEqual([text for text in stripped if text.startswith("    ")], [])

    def test_nested_list_items_with_tables_take_linear_time(self) -> None:
        # markdown-it reads "- a|b" above "  |-|-|" as a table header with
        # the list marker, where GitHub reads a list item. The lines below
        # such an item that are indented past it stay as they are, and below
        # nested items they go on to the end of the list. The script takes
        # the indent of each line from a list that it makes once, so a line
        # takes the same time for each item, not a time that grows with its
        # indent.
        def nested(count: int) -> str:
            return "".join("  " * level + "- a|b\n" + "  " * level + "  |-|-|\n" for level in range(count))

        self.assertEqual(linear_reflow(self, nested, 400), nested(400))
        # The script also takes the next line that is not blank from a list
        # that it makes once, so a run of blank lines takes the same time for
        # each item, not a time that grows with its length. Below the items
        # are count * count blank lines, or one blank line with 8 * count *
        # count spaces, or below each item is a run of count blank lines.
        for make in (
            lambda count: nested(count) + "\n" * (count * count),
            lambda count: nested(count) + "\n" + " " * (8 * count * count) + "\n",
            lambda count: "".join(
                "  " * level + "- a|b\n" + "  " * level + "  |-|-|\n" + "\n" * count for level in range(count)
            ),
        ):
            with self.subTest(text=make(2)):
                self.assertEqual(linear_reflow(self, make, 160), make(160))

    def test_fullwidth_numbers_above_tables_take_linear_time(self) -> None:
        # The parsers read a number only in ASCII digits, so each line
        # below with a fullwidth "1." and "a|b" is a row of one table, not a
        # list item with a table header. The script reads no list item there
        # either, so it reads the rows of the table once, not once for each
        # such line.
        def make(count: int) -> str:
            return "\uff11. a|b\n  |-|-|\n" * count

        self.assertEqual(linear_reflow(self, make, 800), make(800))

    def test_raw_region_in_a_nested_item_keeps_the_lines_to_its_end(self) -> None:
        # The parsers read the line "x" below each definition in different
        # ways, so the lines below each one stay as they are up to an end.
        # For "[b]", with the text column 4, "<pre>" opens a raw region in
        # the item. The region ends at "z z z z", but the "pre" element is
        # open to "</pre>", so the lines stay past it. For "[a]", with the
        # text column 2, "<pre>" is indented code, and the end is at
        # "z z z z". The end for "[a]" is no end for "[b]", so "z z z z"
        # does not wrap.
        text = "- [a]: /u\nx\n  - [b]: /u\n  x\n      <pre>\n\nz z z z\n</pre>\n"
        self.assertEqual(reflow(text, 5), text)

    def test_paragraph_below_a_definition_keeps_where_the_definition_ends(self) -> None:
        # Wrapped, a line of one word below "[x]:" is a destination, and a
        # line that ends with a quote ends a title. The definition would
        # then take text of the paragraph, which no parser shows.
        url = "https://example.com/" + "a" * 30
        for text, width in (
            ("[Note]:\nsee " + url, 40),
            ("> [Note]:\n> see " + url, 40),
            ("[a]:\nmore text here", 2),
            ("[a]: /u 'ti\ntle' more words", 5),
            ("[a]: /u\n'ti\ntle' more words", 5),
            ("[a]:\n/u 'ti\ntle' more words", 5),
            # The definition can be the text of a list item, and it can go
            # on past lines that the script keeps as other blocks.
            ("- [a]: /u\n  'ti\n  tle' more words", 7),
            ("[a]: /u 'ti\nKey: v\ntle' more words", 6),
            ("[a]: /u 'ti\n[b]: /v\ntle' more words", 5),
            ("> [a]: /u 'ti\n> Key: v\n> tle' more words", 8),
            # Below paragraph text, GitHub reads "2)" as text, so the title
            # goes on there. A definition on a line with a tab stays as it
            # is, and its title goes on below it.
            ("[a]: /u 'ti\n2) tle' more words", 7),
            ("-\n\t[a]: /u 'ti\n  tle' more words", 7),
            # Both parsers read a line with a "|" that starts no table, and a
            # line indented 4 columns, as text. So the title goes on there.
            ("[a]: /u 'ti\na | b\ntle' more words", 7),
            ("[a]: /u 'ti\n    # x\ntle' more words", 7),
            # The definition ends on the same line, but takes the title "x".
            ("-\n\t[a]:\n  /u\n  'x' y z", 9),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # A paragraph that starts with no quote can hold no title.
        self.assertEqual(
            reflow("[1]: /u\nSome text below the definition", width=20),
            "[1]: /u\nSome text below the\ndefinition",
        )

    def test_title_that_github_keeps_although_text_follows_it_stays(self) -> None:
        # Text after '" t"' makes the title not valid, so the definition
        # ends at "u", and both parsers read '" t" more words' as paragraph
        # text. But GitHub still gives the definition the title " t". A
        # wrap of '" t"' to '"' and 't"' would change that title.
        for text, width in (
            ('[r]: u\n" t"" [r]:/u"', 12),
            ('1. [r]: u\n   " t"" [r]:/u"', 15),
            ("[r]: u\n' a b' c d e\n\n[r]", 4),
            ('[r]:u\n( )wordy"\n[r]:\n-', 8),
            ("[r]: u\n(a b) w\n[r]:\n-", 4),
            ('> [r]: u\n> " a b" c d e\n\n[r]', 6),
            # GitHub ends a title at the last quote that it can reach: a
            # backslash can be text. So the title is " a\" here, and " a" b"
            # in the last line.
            ('[r]: u\n" a\\" more words\n\n[r]', 4),
            ("[r]: u\n( a\\) more words\n\n[r]", 4),
            ('[r]: u\n" a\\" b\\" c d\n\n[r]', 4),
            # At width 5, '" a\"' would stay whole on a line of its own.
            # There GitHub reads it as a valid title, which takes the line
            # out of the paragraph.
            ('[r]: u\n" a\\" more\n\n[r]', 5),
            ("[r]: u\n( a\\) more\n\n[r]", 5),
            ("[r]: u\n' a\\' more\n\n[r]", 5),
            ('[r]:\nu\n" a\\" more\n\n[r]', 5),
            # The title goes on over the "<span>" line, which cannot
            # interrupt the paragraph.
            ('[r]: u\n" a b\n<span> c\nd" more\n\n[r]', 3),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)
        # A wrap that keeps the title on its line is safe.
        self.assertEqual(reflow('[r]: u\n" a b" c d e\n\n[r]', width=8), '[r]: u\n" a b" c\nd e\n\n[r]')

    def test_destination_with_an_open_parenthesis_is_valid_for_github(self) -> None:
        # GitHub takes a "(" that no ")" closes in the destination of a
        # definition, and markdown-it does not. So for GitHub "[a]: a(b" is
        # a definition, and the paragraph below it can hold its title.
        # GitHub reads a backslash as an escape only before ASCII
        # punctuation. So for GitHub, "a\" in "[a]: a\ 'ti" is the
        # destination, and "'ti" starts a title.
        for text in (
            "[a]:\n(ti\n'quoted' text here",
            "[a]: a(b\n'quoted' text here",
            "[a]: a(b 'ti\ntle' more words",
            "[a]: a\\ 'ti tle\nlast' more words",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=5), text)
        # A ")" that closes no "(" ends the destination, so no definition
        # starts, and the text wraps.
        self.assertEqual(reflow("[a]: a)b\nsome more words", width=5), "[a]: a)b\nsome\nmore\nwords")

        # The script reads each backslash and each "(" of a destination in
        # one way only, so a long destination takes linear time.
        def make(count: int) -> str:
            return "[a]: " + "(\\(" * count + " 'ti\ntle' x"

        self.assertEqual(linear_reflow(self, make, 1000), make(1000))

    def test_reference_definition_below_a_paragraph_is_text(self) -> None:
        # Directly below a paragraph, the line is text of that paragraph. So
        # "2)" starts no list, and the indented line is code.
        self.assert_unchanged("some text\n[ref]: https://example.com\n2) second\n\n    " + LONG + "\n")
        # In a list item, the line below such a definition is a lazy line of
        # the paragraph, also when it looks like a title.
        for title in ('"x"', '"x|"'):
            with self.subTest(title=title):
                self.assert_unchanged("- a\n  [r]: /u\n" + title + "\n\n  a\n  2. x\n\n      a\n      b")

    def test_line_with_only_a_list_marker_is_not_joined(self) -> None:
        for text in ("- ```\n*\na b", "+\nword", "1.\nword", "text\n*\nmore"):
            with self.subTest(text=text[:8]):
                self.assert_unchanged(text)

    def test_text_below_a_kept_line_of_a_paragraph_starts_no_underline(self) -> None:
        # An empty list item cannot interrupt a paragraph, and neither can a
        # reference definition. So "1." and "[r]:" are text of the paragraph
        # "x", and so is the line below them. A wrap of "= a" to "=" and "a"
        # would make "x" a setext heading. ": z" is paragraph text too. So
        # is "#" with a non-breaking space or an em space after it, which
        # the parsers do not read as a heading.
        for text in (
            "x\n1. \n  = a",
            "x\n1.\n= a",
            "x\n* \n  == a",
            "x\n1. \n  -- a",
            "> x\n> 1. \n>   = a",
            "- x\n  1. \n    = a",
            "x\n[r]:\n= a",
            ": z\n-- e",
            "<!A>\n: z\n-- e",
            "- # \n  1.\n  = a",
            "- # \n  2)\n  = a",
            "> - # x\n>   1.\n>   -- a",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=2), text)

    def test_fence_run_after_a_number_that_starts_no_list_is_text(self) -> None:
        # "2." cannot start a list below a paragraph, so the backticks are a
        # code span of that paragraph, not a code block.
        self.assert_unchanged("a\n2. ```\nb\n c\n2. ```")

    def test_hard_break_inside_a_quote_survives(self) -> None:
        self.assert_unchanged("> line one  \n> line two")

    def test_quote_with_a_marker_indented_4_columns_past_its_block_is_unchanged(self) -> None:
        # GitHub reads "    > b" as indented code below an empty quote, and
        # as paragraph text below a quote that holds a paragraph. markdown-it
        # reads a quote line. With the marker at the indent of the first
        # line, GitHub reads a quote line too.
        for text in (
            " >\n    > b",
            "<!A>\n >\n    >",
            " > a\n    > b",
            "   > a\n      > b c d e f g",
            "- x\n   >\n      > b",
            "- a\n  - b\n   >\n      > c",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=3), text)
        # With 3 columns of indent, both parsers read a quote line.
        self.assertEqual(reflow(" > a\n   > b c d e f", width=6), " > a b\n > c d\n > e f")

    def test_quote_inside_a_list_item_keeps_its_indent(self) -> None:
        lines = reflow("- item\n  > " + LONG).split("\n")
        self.assertEqual(lines[0], "- item")
        self.assertTrue(all(line.startswith("  > word") for line in lines[1:]))
        self.assertTrue(all(len(line) <= 80 for line in lines))

    def test_list_item_that_starts_with_a_quote_is_unchanged(self) -> None:
        self.assert_unchanged("2. > " + CJK_HELLO * 30)

    def test_html_comment_below_a_paragraph_stays_on_its_own_line(self) -> None:
        self.assert_unchanged("Some text here.\n<!-- MARK:END -->\n\nNext.")

    def test_html_blocks_are_unchanged(self) -> None:
        long_line = "a " * 60 + "b"
        for text in (
            '<div align="center">\n  <img src="x.png">\n  <b>bold</b>\n</div>',
            "<pre>\n" + long_line + "\n\n" + long_line + "\n</pre>",
            "<!--\n" + long_line + "\n\n" + long_line + "\n-->",
            # A tab in the indent: the block is in the list item, and the
            # last line is a paragraph below the list.
            "- x\n\t<div>\n  a\nb",
            "- x\n\t<pre>\n  " + long_line + "\n\n  " + long_line + "\n  </pre>",
            # A line left of the list item ends the item and the block in it.
            # Below it, the code and the fence are outside the list, and the
            # quote is text of a new HTML block.
            "- x\n  <div>\nb\n\n    a\n    b",
            "- x\n\t<div>\nb\n\n    a\n    b",
            "- x\n  <div>\n```\na\n\nb\nc",
            "- x\n  <pre>\n</pre>\n> a\n> b",
            "- x\n\n  <div>\nb\n\n    a\n    b",
            # "<x> text" starts a paragraph, not an HTML block. The lines
            # left of the list item are lazy continuation lines of that
            # paragraph, so they are no table, and the item goes on.
            "- a\n\n  <x> text\n|a|\n|-|",
            "- a\n\n  <x> text\n|a|\n|-|\n\n      x\n      y",
        ):
            with self.subTest(text=text[:8]):
                self.assert_unchanged(text)
        # A heading below "<x> text" ends that paragraph. The line left of
        # the list item below the heading starts a paragraph, which wraps.
        self.assertEqual(
            reflow("- a\n\n  <x> text\n  # Heading\nalpha beta gamma delta epsilon", width=20),
            "- a\n\n  <x> text\n  # Heading\nalpha beta gamma\ndelta epsilon",
        )

    def test_paragraph_that_starts_with_an_autolink_is_wrapped(self) -> None:
        result = reflow("<https://example.com> " + LONG)
        self.assertTrue(all(len(line) <= 80 for line in result.split("\n")))

    def test_math_blocks_are_unchanged(self) -> None:
        self.assert_unchanged("$$\na = b + c \\\\\nd = e\n$$")
        self.assert_unchanged("$$ x = y $$\n$$ z = w $$")

    def test_definition_list_lines_are_unchanged(self) -> None:
        self.assert_unchanged("Term\n: " + LONG + "\n\nNext.")

    def test_indented_code_that_looks_like_a_list_is_unchanged(self) -> None:
        self.assert_unchanged("Intro.\n\n    - name: foo\n      run: bar\n")

    def test_nested_list_item_indented_four_spaces_is_wrapped(self) -> None:
        lines = reflow("- a\n  - b\n    - " + LONG).split("\n")
        self.assertEqual(lines[:2], ["- a", "  - b"])
        self.assertTrue(lines[2].startswith("    - word"))
        self.assertTrue(all(line.startswith("      word") for line in lines[3:]))
        self.assertTrue(all(len(line) <= 80 for line in lines))

    def test_second_paragraph_of_a_list_item_keeps_its_indent(self) -> None:
        lines = reflow("1. item one\n\n   " + LONG).split("\n")
        self.assertEqual(lines[:2], ["1. item one", ""])
        self.assertTrue(all(line.startswith("   word") for line in lines[2:]))

    def test_short_key_value_lines_stay_on_their_own_lines(self) -> None:
        self.assert_unchanged("Status: draft\nSource: somewhere\nBody text follows here.")

    def test_long_key_value_line_is_wrapped_as_prose(self) -> None:
        text = "Note: " + LONG + "\nNext sentence continues."
        result = reflow(text)
        self.assertEqual(
            result.split("\n"),
            [
                "Note: " + " ".join(["word"] * 15),
                " ".join(["word"] * 15) + " Next",
                "sentence continues.",
            ],
        )
        self.assertEqual(reflow(result), result)


class TableTests(unittest.TestCase):
    def test_table_is_aligned_and_stable(self) -> None:
        text = "| left | right | center |\n| :--- | ---: | :---: |\n| longer text | 1 | x |"
        result = reflow(text)
        self.assertEqual(
            result,
            "| left        | right | center |\n| :---------- | ----: | :----: |\n| longer text |     1 |   x    |",
        )
        self.assertEqual(reflow(result), result)

    def test_delimiter_row_keeps_its_style(self) -> None:
        # A source row with a space or a tab on each side of every "|" gives
        # a row with one space there. A source row with a hyphen or a colon
        # directly next to a "|" gives a row with no spaces.
        with_spaces = "| name |  b   |\n| ---- | :--: |\n| x    | long |"
        without_spaces = "| name |  b   |\n|------|:----:|\n| x    | long |"
        for row, expected in (
            ("| - | :-: |", with_spaces),
            ("|\t-\t|\t:-:\t|", with_spaces),
            ("--- | :-:", with_spaces),
            ("|-|:-:|", without_spaces),
            ("---|:-:", without_spaces),
            ("| - |:-: |", without_spaces),
            ("|- | :-: |", without_spaces),
        ):
            with self.subTest(row=row):
                result = reflow("| name | b |\n" + row + "\n| x | long |")
                self.assertEqual(result, expected)
                self.assertEqual(reflow(result), result)
        # A column is 3 columns wide or more, so a cell with spaces holds
        # both colons and a hyphen.
        self.assertEqual(reflow("| a |\n| :-: |\n| b |"), "|  a  |\n| :-: |\n|  b  |")

    def test_list_item_below_a_paragraph_is_not_a_delimiter_row(self) -> None:
        # "- | -" is a list item, so the lines are a paragraph and a list.
        text = "a | b\n- | -\n"
        self.assertEqual(reflow(text), text)
        self.assertEqual(reflow("| a | b |\n- | -\n"), "| a | b |\n- | -\n")
        self.assertEqual(reflow("a | b\n-|-\n"), "| a   | b   |\n|-----|-----|\n")

    def test_block_that_markdown_it_reads_as_a_table_stays(self) -> None:
        # markdown-it reads each first line and the delimiter row below it as
        # a table. GitHub reads a list item, a quote, or a heading.
        long = "word " * 18
        for text in (
            "- | -\n--- | ---\n    - deep word \n",
            "> " + long + "| b\n--- | ---\n",
            "# a | b\n--- | ---\nmore text\n",
            "- a | b\n--- | ---\n\n    " + long + "\n",
            # The indented line is code, and the fence below it opens.
            "# a | b\n--- | ---\n    ```\n```\n\na\nb\n```\n",
            # "# End" ends the list, so the last line is indented code.
            "- outer\n  # a | b\n  --- | ---\n# End\n\n  # Next\n    code \n",
            # Below the code, "2. x" starts a list, and the fence in it stays.
            "# a | b\n--- | ---\n\n    code\n2. x\n    ```\n   a\n   b\n    ```\n",
            # For markdown-it, the fence goes on to its closing line.
            "- a | b\n--- | ---\n  ```\na\nb\n  ```\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_lines_that_stay_below_a_table_header_item_go_on_over_blank_lines(self) -> None:
        # Below "- a|b" and "  |-|-|", the lines that stay go on over blank
        # lines, also with spaces and tabs, to the first line that is not
        # indented past the item. A fence in the item opens for markdown-it,
        # which reads no list item, and goes on to the end, so the paragraph
        # below it stays. A paragraph left of the item ends the lines that
        # stay, and it wraps.
        text = "- a|b\n  |-|-|\n\n \t\n  ```\n\nx y z w\n"
        self.assertEqual(reflow(text, width=6), text)
        self.assertEqual(reflow("- a|b\n  |-|-|\n\n \t\nx y z w\n", width=6), "- a|b\n  |-|-|\n\n \t\nx y z\nw\n")

    def test_quote_is_not_joined_into_a_table_header(self) -> None:
        # Joined, the quote would be one line above the delimiter row, and
        # markdown-it reads such a line as a table header. The line below
        # stays too, or a second run would join the quote.
        text = "> a | b\n> c\n--- | ---\nmore text\n"
        self.assertEqual(reflow(text), text)
        # Below the kept lines, "2. x" starts a list, and the fence in it
        # stays.
        text = "> a | b\n> c\n   --- | ---\n\n    code\n2. x\n    ```\n   a\n   b\n    ```\n"
        self.assertEqual(reflow(text), text)

    def test_one_column_table_of_markdown_it_is_not_made(self) -> None:
        # markdown-it also reads a header row of one cell above a delimiter
        # row without a "|", such as "---" or ":---", as a table.
        long = "word " * 18
        for text, width in (
            ("> a\n> b |\n---\n", 80),
            ("> " + long + "|\n---\n", 80),
            # The long line is a row of the table for markdown-it.
            ("> a |\n---\n" + long + "\n", 80),
            ("a | :---\n", 4),
            ("- a | :---\n", 6),
            ("intro a | :---\n", 5),
            # markdown-it removes the non-breaking space before it counts
            # the cells of the header row.
            ("a |\u00a0 :---\n", 4),
            ("a | b |\u00a0 -|-\n", 8),
            # GitHub reads these lines as a table too.
            ("a |\n:---\n", 80),
            ("intro\na |\n:---\n", 80),
            ("- a |\n  :---\n", 80),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width), text)

    def test_one_column_table_of_github_stays(self) -> None:
        # GitHub reads a header row with no "|" above a delimiter row of one
        # cell with a colon or a "|" as a table, and the lines below it as
        # rows. markdown-it reads a paragraph.
        for text, width in (
            ("foo\n:-\nbar baz\n", 80),
            ("foo\n-|\nbar\n", 80),
            ("intro\nfoo\n :-:\nbar\n", 80),
            ("- a\n  foo\n  :-\n  bar\n", 80),
            ("> foo\n> :-\n> bar\n", 80),
            ("x\n    [ ]: /v\n:-\na\n", 80),
            # A wrap would make "foo" a header row.
            ("foo :- bar\n", 4),
            # The text of the inner list item starts at column 4, so ":-"
            # is a delimiter row, and "a" and "b" are rows.
            ("- - foo\n      :-\n      [x]:\n      a\n      b\n", 80),
            ("-\tfoo\n      :-\n      [x]:\n      a\n      b\n", 80),
            # markdown-it reads "- a |" as a header row in the first item,
            # and "a" and "b" as rows.
            ("- - a |\n    ---\n  a\n  b\n", 80),
            # The header row is above the quote text that the script reads.
            ("> [!NOTE]\n> :-\n> bar baz\n", 80),
            ("- > foo\n  > :-\n  > bar baz\n", 80),
            ("> intro\nfoo\n> :-\n> bar baz\n", 80),
            # GitHub reads a form feed or a vertical tab as a space there.
            ("foo\n:-\f\nbar baz\n", 80),
            ("foo\n:-\v\nbar baz\n", 80),
            # With a form feed or a vertical tab, a row of only "-" is no
            # setext underline, and GitHub reads it as a delimiter row. A wrap
            # must not make such a row either.
            ("foo\n\v-\nbar baz\n", 80),
            ("foo\n-\f\nbar baz\n", 80),
            ("- foo\n  \v---\n  bar baz\n", 80),
            ("a \v-", 3),
            ("a \f-", 3),
            ("a -\v", 3),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width), text)

    def test_vertical_tab_after_the_last_bar_of_a_row_is_no_cell(self) -> None:
        # Both parsers remove a form feed or a vertical tab at the end of a
        # row. So for GitHub, "-|" and a vertical tab is a delimiter row of
        # one cell below "a", and "-|-|" and one is a delimiter row of two
        # cells below "a|b". markdown-it reads no delimiter row with a
        # vertical tab in it, so the lines stay as they are.
        for text, width in (
            ("a\n-|\v", 80),
            ("a -|\v", 3),
            ("a\n-|\f\n", 80),
            ("a|b\n-|-|\v\nc d e f g h\n", 80),
            ("|a|b|\n-|-|\v", 80),
            # A header row of one cell makes no table with a delimiter row
            # of two cells.
            ("-|\v\n| - | - |", 80),
            ("a|\f\n| - | - |", 80),
        ):
            with self.subTest(text=text, width=width):
                self.assertEqual(reflow(text, width), text)
        # A row of a table has no cell after its last "|" either. With no
        # "|" after it, cmark-gfm keeps a vertical tab in the last cell.
        self.assertEqual(reflow("a|b\n-|-\nc|d|\v\n"), "| a   | b   |\n|-----|-----|\n| c   | d   |\n")
        self.assertEqual(reflow("a|b\v\n-|-"), "| a   | b\v  |\n|-----|-----|")

    def test_table_with_a_row_that_starts_with_a_vertical_tab_stays(self) -> None:
        # markdown-it removes a vertical tab or a non-breaking space at the
        # ends of a row, and cmark-gfm keeps it in the first cell, and in the
        # last cell of the header row. So the two read other cells, and no
        # aligned row has both readings.
        for text in (
            "a|b\n-|-\n\v|c\n",
            "a|b\n-|-\n\f|c\n",
            "a|b\n-|-\n |c\n",
            "a|b\n-|-\n\vc|d\n",
            "\v|a|b\n-|-|-\n",
            "a|b| \n-|-|-\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # With text after it in the cell, both keep a non-breaking space.
        self.assertEqual(reflow("a|b\n-|-\n c|d\n"), "| a   | b   |\n|-----|-----|\n|  c  | d   |\n")

    def test_quote_below_lazy_text_makes_no_setext_underline(self) -> None:
        # Below lazy text of a quote, as "b", the quote goes on, and its
        # first line continues the paragraph. A wrap of "= x" to "=" and "x"
        # would make that paragraph a heading. So the quote stays. The same
        # holds for a quote on the line of a list item. A first line such as
        # "*" is text of the paragraph there, and "-" is a setext underline.
        # As list items, they would change the reading of the lines below
        # them, as "= x", "    |x|", and "    x". The same holds for "[r"
        # above "s]: /u", which is text there and no reference definition,
        # and for "2. x", which is text there and no list item, so the lines
        # below the blank line are indented code.
        for text, width in (
            ("> a\nb\n> = x\n", 3),
            ("> a\nb\n> -- x\n", 5),
            ("> a\nb\n> = \v\n", 3),
            ("- > a\n  > = x\n", 5),
            ("> a\nb\n> *\n> = x\n", 3),
            ("> a\nb\n> *\n>     |x|\n>     |-|\n", 80),
            ("> a\nb\n> -\n>     x\n> y\n", 80),
            ("> a\nb\n> [r\n> s]: /u\n> = x\n", 3),
            ("- > a\n  > [r\n  > s]: /u\n  > = x\n", 5),
            ("> a\nb\n> 2. x\n>\n>     y z\n>     w\n", 80),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width), text)
        # The text of the quote wraps when the line above starts no lazy text:
        # "=" is the first line of a paragraph in the quote.
        self.assertEqual(reflow("a\n> = x\n", 3), "a\n> =\n> x\n")
        # A quote whose first line stays wraps.
        self.assertEqual(reflow("> a\nb\n> c d e f\n", 3), "> a\nb\n> c\n> d\n> e\n> f\n")

    def test_table_of_github_with_its_header_row_above_a_quote_stays(self) -> None:
        # GitHub reads the lazy line above the quote as the header row of a
        # table, the first line of the quote as its delimiter row, and the
        # lines below it as rows. markdown-it reads "|-|-|" above ":-|-" as
        # a table in the quote, which the script would align.
        for text in (
            "> x\na|b\n> |-|-|\n> :-|-\n",
            "> x\n:-|-\n> |-|-|\n> :-|-\n",
            "> x\n    a|b\n> |-|-|\n> :-|-\n",
            "> -->\n  :-|-\n> |-|-|\n> :-|-\n    <!-- -->\n> |b|c|\n  <pre>\n",
            # The header row can be in a quote on the line of a list marker.
            "- > a|b\n  > |-|-|\n  > :-|-\n",
            # GitHub reads the line below the marker line of an alert as
            # text of its paragraph, and markdown-it reads a table.
            "> [!NOTE]\n> |-|-|\n> :-|-\n",
            "> [!NOTE]\n> :-\n> " + LONG + "\n",
        ):
            for width in (80, 10):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)

    def test_lazy_text_of_a_quote_above_a_delimiter_row_in_the_quote_stays(self) -> None:
        # GitHub reads the last line of the lazy text as the header row of a
        # table, whose delimiter row is the quote line below it. markdown-it
        # reads paragraph text. A wrap would change the header row.
        for text, width in (
            ("> x\na|b\na|b\n> |-|-|\n", 80),
            ("> > x\na|b\na|b\n> > |-|-|\n", 80),
            ("> x\nlong text a|b\n> |-|-|\n", 8),
            ("> a\nb c\n> -\v", 1),
            # The quote can start a list item, and a tab can follow its ">".
            ("- > x\n  : y\n  a|b\n  a|b\n  > |-|-|\n", 80),
            ("> x\na|b\na|b\n>\t|-|-|\n", 80),
        ):
            with self.subTest(text=text, width=width):
                self.assertEqual(reflow(text, width), text)
        # A paragraph that is no lazy text of a quote wraps.
        self.assertEqual(reflow("x\na b\nc d\n> |-|-|\n", 3), "x a\nb c\nd\n> |-|-|\n")

    def test_join_makes_no_table_above_a_row_with_a_form_feed(self) -> None:
        # GitHub reads "|-|-|" with a form feed or a vertical tab as a
        # delimiter row, and markdown-it does not. Below "c", which has one
        # cell, the row makes no table. Joined to "a|b c", the line above it
        # would have two cells, and GitHub would read a table.
        for space in ("\f", "\v"):
            text = "a|b\nc\n|-|-|" + space + "\n"
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # A paragraph below a blank line still wraps.
        text = "1. a|b\n  |-|-|\f\n\n  one two three four\n"
        self.assertEqual(reflow(text, 10), "1. a|b\n  |-|-|\f\n\n  one two\n  three\n  four\n")

    def test_delimiter_row_that_makes_no_table_stays(self) -> None:
        # GitHub reads no table in the rest of a paragraph after a delimiter
        # row that makes no table. Its paragraph goes on past "$$" or a
        # "Key: value" line, where the script starts another block.
        for text in (
            "foo | bar\n:-\n$$\n:-",
            "a | b | c\n--|--\n$$\n:-",
            "a | b | c\n--|--\nKey: value\n:-",
            "- foo | bar\n  :-\n  $$\n  :-",
            "> foo | bar\n> :-\n> $$\n> :-",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # A wrap must not make such a row either.
        self.assertEqual(reflow("a | b | c --|--\n$$\n:-", width=9), "a | b | c --|--\n$$\n:-")
        # markdown-it reads a table below such a row, and GitHub reads the
        # rows as paragraph text, so they stay as they are. The row can be
        # the header row of that table, directly below the paragraph.
        for text in (
            "x\n| - | - |\n| - | - |",
            "text\n-|-\n-|-",
            "x\n-|-\n|a|b|\n|-|-|",
            "- x\n  | - | - |\n  | - | - |",
            # A heading with 4 columns of indent and a fence after a
            # non-breaking space are paragraph text.
            "x\n-|-\n    # h\n|a|b|\n|-|-|",
            "x\n-|-\n\u00a0~~~\n|a|b|\n|-|-|",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # An HTML block of GitHub that can end a paragraph ends the paragraph
        # of the delimiter row. GitHub reads a table below it, and the table
        # is aligned. A tag of type 7 ends no paragraph.
        for html in ("<!-- -->", "<?x?>", "<![CDATA[x]]>", "<pre>x</pre>"):
            with self.subTest(html=html):
                self.assertEqual(reflow("x\n:-|-\n" + html + "\n|b|\n|-|"), "x\n:-|-\n" + html + "\n| b   |\n|-----|")
        self.assertEqual(reflow("x\n:-|-\n<span>\n|b|\n|-|"), "x\n:-|-\n<span>\n|b|\n|-|")
        # So in a list item and in a quote. With 4 columns of indent, the
        # comment is paragraph text, and the table stays as it is.
        for first, lead in (("- x", "  "), ("> x", "> ")):
            with self.subTest(lead=lead):
                above = f"{first}\n{lead}:-|-\n{lead}<!-- -->\n"
                self.assertEqual(reflow(f"{above}{lead}|b|\n{lead}|-|"), f"{above}{lead}| b   |\n{lead}|-----|")
        self.assertEqual(reflow("x\n:-|-\n    <!-- -->\n|b|\n|-|"), "x\n:-|-\n    <!-- -->\n|b|\n|-|")
        # A heading, a thematic break, and a fence end the paragraph. So
        # GitHub reads the table below them, and the script aligns it.
        for head in ("x\n|-|-|\n# h\n", "x\n|-|-|\n***\n", "```\n|-|-|\n```\n"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + "|a|b|\n|-|-|"), head + "| a   | b   |\n|-----|-----|")

    def test_table_rows_go_on_past_text_that_looks_like_a_block(self) -> None:
        # markdown-it and GitHub read "#" and a non-breaking space, a number
        # with a fullwidth digit, and a fence after a non-breaking space as
        # text. So such a line is a row, and the rows go on below it.
        for text in (
            "foo\n:-\n#\u00a0x\none\ntwo\n",
            "foo\n:-\n\uff11. x\none\ntwo\n",
            "foo\n:-\n\u00a0~~~\none\ntwo\n",
            "a |\n---\n#\u00a0x\none\ntwo\n",
            "| a   | b   |\n|-----|-----|\n\uff11. x\none\ntwo\n",
            # The script does not format a table with rows of different
            # indents, or a table that starts on the line of a list marker.
            "|a|\n |---|\n#\u00a0x\none\ntwo\n",
            "-\n  |a|\n   |---|\n  #\u00a0x\n  one\n  two\n",
            "1. |a|\n   |---|\n   #\u00a0x\n   one\n   two\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # The script aligns the table and keeps the rows below it.
        self.assertEqual(reflow("|a|\n|---|\n#\u00a0x\none\ntwo\n"), "| a   |\n|-----|\n#\u00a0x\none\ntwo\n")
        # In a paragraph, the script reads such lines as blocks and keeps
        # them. Read as text, they could join with the lines around them,
        # where the script reads other text in the wrong way.
        for text, width in (
            ("[r]:\n\uff11. x\n", 4),
            ('[r]:u "\n\uff11.\t\n<e"\n[r]', 80),
            ("\u00a0~~~\n~~~\nx\n\uff11.\n", 80),
            ("<pre\u00a0>\n~~~\n</pre>\nx\n\uff11.\n", 80),
            ("`\n#\u00a0x\n=\n`\n2. x\n` `", 3),
            # A "|" line that is no table is paragraph text too, also above
            # a delimiter row indented 4 columns past the list item.
            ("-\n  |\n  #\u00a0\n\t- ~~~\n  [r]:\n  a b", 4),
            ("-\n  |a|\n      |---|\n  #\u00a0\n\t- ~~~\n  [r]:\n  a b", 4),
            # Below a table, the script reads the lines as blocks as it
            # does in a paragraph, and keeps the rows of each reading.
            ("| a   |\n|-----|\n\u00a0~~~\n    - x\n[r]:\na b\n", 2),
            ("- |a|\n--- | ---\n  \u00a0~~~\n    - x\n[r]:\na b\n", 2),
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text, width=width), text)

    def test_delimiter_row_left_of_the_list_item_starts_no_table(self) -> None:
        # The delimiter row is a lazy continuation line of the paragraph in
        # the list item, so no table starts, and "2)" is text of the
        # paragraph. The lines below the blank line are code in the item.
        for text in (
            "- x\n  a|b\n--|--\n  2) x\n\n      a\n      b",
            "- x\n  [ ]: a|\n-|\n  2. x\n\n      a\n      b",
            "> - x\n>   a|b\n> --|--\n>   2) x\n>\n>       a\n>       b",
            # markdown-it reads a table before a list item. Joined into the
            # marker line, "a |" would make "- a | a |" a header above the
            # delimiter row.
            "- a |\na |\n|---|---|",
            # The lines below the delimiter row are lazy continuation lines
            # of the paragraph, and the list item "- x" goes on.
            "- x\n\n  a|b\n--|--\n[r]: /u\n  2) x\n\n      a\n      b",
            "- x\n\n  a|b\n--|--\na|b\n  2) x\n\n      a\n      b",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_delimiter_row_in_a_quote_below_lazy_text_starts_no_table(self) -> None:
        # Below lazy text "a" of the paragraph in a list item or a quote of
        # the quote, the quote goes on, and "a|b" and "--|--" are lazy text
        # of that paragraph: neither parser starts a table at a delimiter
        # row left of the block of the paragraph. So the rows stay. At the
        # text column of the list item, the rows are a table in the item,
        # and below a blank line of the quote, they are a table in the quote.
        for text in (
            "> - x\na\n> a|b\n> --|--\n",
            "> > x\na\n> a|b\n> --|--\n",
            "> 1. x\na\n> a|b\n> --|--\n",
            "> - x\na\n> b\n> a|b\n> --|--\n",
            "- > - x\n  a\n  > a|b\n  > --|--\n",
            "> - <i>x</i>\na\n> a|b\n> --|--\n",
            "> - <i>x</i>\n\ta\n> a|b\n> --|--\n",
        ):
            for width in (10, 80):
                with self.subTest(text=text, width=width):
                    self.assertEqual(reflow(text, width), text)
        self.assertEqual(reflow("> - x\na\n>   a|b\n>   --|--\n"), "> - x\na\n>   | a   | b   |\n>   |-----|-----|\n")
        self.assertEqual(
            reflow("> - x\na\n>\n> b\n> c\n> a|b\n> --|--\n"), "> - x\na\n>\n> b c\n> | a   | b   |\n> |-----|-----|\n"
        )
        # "- c" below the rows starts a list item in both readings, so the
        # lines from it on wrap, and the lines above it stay.
        self.assertEqual(reflow("> - a\nb\n> b\n> :-\n> - c\n>   d\n"), "> - a\nb\n> b\n> :-\n> - c d\n")

    def test_table_with_a_row_of_only_a_pipe_stays(self) -> None:
        # markdown-it reads "|" as a row of the table, and GitHub as a
        # paragraph below it. Formatted, it would be a row for both.
        for text in ("|a|\n|-|\n|", "- x\n\n  |a|\n  |-|\n  |", "|a|\n|-|\n|\f", "|a|\n|-|\n| \v"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_lines_below_an_indented_delimiter_row_stay_in_each_run(self) -> None:
        # "     |-|-|" has 4 columns of indent or more, so it is text of the
        # paragraph for the parsers, and the lines below it stay, up to a
        # blank line. A first run joins "[" to "a | b", which then is a
        # header row directly above the row. The lines below the row stay
        # in that form too, so a second run changes nothing.
        long = "word " * 18 + "word"
        wrapped = "word " * 15 + "word\nword word word"
        first = "a | b [\n     |-|-|\n1. " + long + "\n"
        self.assertEqual(reflow("a | b\n     [\n     |-|-|\n1. " + long + "\n"), first)
        self.assertEqual(reflow(first), first)
        # The same with exactly 4 columns, with a tab, and in a quote.
        for head, row, item in (
            ("a | b", "    |-|-|", "- "),
            ("a | b", "\t|-|-|", "1. "),
            ("> a | b", ">      |-|-|", "> 1. "),
        ):
            with self.subTest(row=row):
                once = reflow(head + "\n" + row.replace("|-|-|", "[") + "\n" + row + "\n" + item + long + "\n")
                self.assertEqual(once, head + " [\n" + row + "\n" + item + long + "\n")
                self.assertEqual(reflow(once), once)
        # A blank line ends the lines that stay.
        self.assertEqual(reflow(first + "\n" + long + "\n"), first + "\n" + wrapped + "\n")
        # With less indent, the row makes a table, and the text below the
        # blank line wraps.
        table = "a | b\n   |-|-|\nc | d\n\n"
        self.assertEqual(reflow(table + long + "\n"), table + wrapped + "\n")

    def test_rows_below_a_one_column_table_of_markdown_it_stay(self) -> None:
        # GitHub reads a heading and a paragraph. markdown-it reads a table,
        # and the long line is a row of it.
        long = "word " * 18
        for text in (
            "a |\n---\n" + long + "\n",
            "intro\na |\n--\n" + long + "\n",
            "- x\n  a |\n  ---\n  " + long + "\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # A blank line or a line left of the list item ends the table, and
        # "===" is no delimiter row.
        for head, tail in (
            ("a |\n---\n\n", long),
            ("a |\n---\n\n", "  " + long),
            ("- x\n  a |\n  ---\n", long),
            ("a |\n===\n", long),
        ):
            with self.subTest(head=head, tail=tail):
                self.assertEqual(reflow(head + tail + "\n"), head + reflow(tail + "\n"))

    def test_rows_below_any_table_header_of_markdown_it_stay(self) -> None:
        # Each text has a line that markdown-it reads as a table header, and
        # the long line is a row of that table.
        long = "word " * 18 + "\n"
        for text in (
            "Key: a |\n---\n" + long,
            "- x\n\n\ta |\n\t---\n  " + long,
            "a |\n:---\nKey: v\n" + long,
            "intro\na |\n:---\nKey: v\n" + long,
            "|---|---|\na |\n---\n" + long,
            "| a\n---\n" + long,
            "$$\na | b\n--- | ---\n$$\n" + long,
            # Inside the list item, "| a |" is a header of one cell.
            "- | a |\n  ---\n  " + long,
            # The marker line of an alert is a header row too.
            "> [!NOTE] a |\n> ---\n> " + long,
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # Both parsers read this table in the list item, and it ends at the
        # blank line.
        head = "- | Name | Status |\n  | --- | --- |\n\n"
        self.assertEqual(reflow(head + "  " + long), head + reflow("  " + long))
        # The table in the quote ends with the quote.
        head = "> [!NOTE] a |\n> ---\n> row\n"
        self.assertEqual(reflow(head + long), head + reflow(long))

    def test_indented_delimiter_row_starts_no_table(self) -> None:
        # A line indented 4 columns is code, so markdown-it reads no table,
        # and the text below is reflowed.
        long = "word " * 18
        for head in ("# a | b\n    --- | ---\n", "# Pipe \\|\n    ---\n"):
            with self.subTest(head=head):
                self.assertEqual(reflow(head + long + "\n"), head + reflow(long + "\n"))

    def test_text_below_the_table_of_markdown_it_is_reflowed(self) -> None:
        # The table of markdown-it ends at the heading "# Next".
        long = "word " * 18
        head = "# a | b\n--- | ---\n# Next\n"
        self.assertEqual(reflow(head + long + "\n"), head + reflow(long + "\n"))

    def test_escaped_pipe_stays_inside_its_cell(self) -> None:
        self.assertIn(r"| a\|b | value |", reflow("| A | B |\n| --- | --- |\n| a\\|b | value |"))

    def test_table_without_leading_pipes_is_aligned(self) -> None:
        self.assertEqual(
            reflow("a | b\n--- | ---\n1 | 2"),
            "| a   | b   |\n| --- | --- |\n| 1   | 2   |",
        )

    def test_table_in_a_list_item_keeps_its_indent(self) -> None:
        self.assertEqual(
            reflow("- item\n\n  | a | b |\n  |---|---|\n  | longer | 2 |"),
            "- item\n\n  | a      | b   |\n  |--------|-----|\n  | longer | 2   |",
        )
        self.assertEqual(
            reflow("- item\n\n  | a | b |\n  | - | - |\n  | longer | 2 |"),
            "- item\n\n  | a      | b   |\n  | ------ | --- |\n  | longer | 2   |",
        )

    def test_wide_characters_are_padded_by_display_width(self) -> None:
        text = f"| {CJK_NAME} | desc |\n| --- | --- |\n| {CJK_HELLO} | x |\n| ab | y |"
        self.assertEqual(
            reflow(text),
            f"| {CJK_NAME}     | desc |\n| -------- | ---- |\n| {CJK_HELLO} | x    |\n| ab       | y    |",
        )

    def test_row_with_more_cells_than_the_header_leaves_the_table_unchanged(self) -> None:
        text = "| a | b |\n|---|---|\n| `x|y` | 2 |"
        self.assertEqual(reflow(text), text)

    def test_lines_without_pipes_below_a_table_are_unchanged(self) -> None:
        self.assertEqual(
            reflow("| a | b |\n|---|---|\n| 1 | 2 |\nbar\nbaz"),
            "| a   | b   |\n|-----|-----|\n| 1   | 2   |\nbar\nbaz",
        )

    def test_pipe_lines_without_a_delimiter_row_are_unchanged(self) -> None:
        text = "| not | a table |\n| " + LONG + " |"
        self.assertEqual(reflow(text), text)

    def test_table_directly_below_a_list_item_or_a_quote_is_unchanged(self) -> None:
        # With no blank line above, a parser reads these lines as text of the
        # paragraph in the list item or in the quote, not as a table.
        for text in (
            "- item\na | b\n--- | ---",
            "- item\n| a | b |\n|-|-|",
            "> quote\n| a | b |\n|-|-|",
            "1. item\n\n   more of the item\n| a | b |\n|-|-|",
        ):
            with self.subTest(text=text[:10]):
                self.assertEqual(reflow(text), text)

    def test_table_directly_below_a_paragraph_is_aligned(self) -> None:
        self.assertEqual(
            reflow("Intro:\n| a | b |\n|-|-|\n\n# Title\n|a|b|\n|-|-|"),
            "Intro:\n| a   | b   |\n|-----|-----|\n\n# Title\n| a   | b   |\n|-----|-----|",
        )

    def test_paragraph_that_would_become_a_table_header_is_unchanged(self) -> None:
        # Joined, the two lines have two cells, like the delimiter row below.
        text = "a | b\nplain words\n|---|---|"
        self.assertEqual(reflow(text), text)

    def test_lines_below_a_table_stay_separate_rows(self) -> None:
        # Up to a blank line, each of these lines is a row of the table.
        self.assertEqual(
            reflow("| a | b |\n|---|---|\n$$\nSetext\n--\nlast"),
            "| a   | b   |\n|-----|-----|\n$$\nSetext\n--\nlast",
        )

    def test_comment_line_ends_the_rows_of_a_table(self) -> None:
        # GitHub reads "a" and ":-" as a table. A comment starts an HTML
        # block in both parsers, so it ends the rows of that table, and the
        # paragraph below it wraps. The same holds where ":-" is lazy text
        # of a quote.
        for text in ("a\n:-\n<!-- c -->\nb\nc\n", "> a\n  :-\n<!-- c -->\nb\nc\n"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text.replace("b\nc", "b c"))

    def test_table_below_a_setext_line_under_an_indented_paragraph_is_unchanged(self) -> None:
        # "===" is text of the paragraph in the list item, and so is the table.
        text = "- item\n\n  more\n===\n|a|b|\n|-|-|"
        self.assertEqual(reflow(text), text)

    def test_indented_table_header_below_paragraph_text_keeps_its_rows(self) -> None:
        # Below paragraph text, "    a | b" is text of the paragraph, which
        # markdown-it can read as a table header with "-|-" below it. The
        # rows stay, so the delimiter row is not joined to the line below it,
        # and a second run changes nothing.
        for text in ("> y\nx\n    a | b\n-|-\n    a", "y\n    a | b\n-|-\n    a"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_table_header_with_a_tab_in_its_indent_keeps_its_rows(self) -> None:
        # The script keeps the line with a tab as it is. markdown-it reads it
        # as a table header in the list item, so the delimiter row is not
        # joined to the line below it, and a second run changes nothing.
        for text in ("- a\n\t-|-\n  -|-\nb", "[\\]]:\n    -\n- a\n\t-|-\n  -|-\nb"):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)

    def test_line_at_the_margin_is_not_a_row_of_a_table_in_a_list_item(self) -> None:
        self.assertEqual(
            reflow("- item\n\n  |a|b|\n  |-|-|\n|x|y|"),
            "- item\n\n  | a   | b   |\n  |-----|-----|\n|x|y|",
        )

    def test_table_with_rows_of_different_indents_is_unchanged(self) -> None:
        for text in ("|a|b|\n    |-|-|", "a | b\n  --- | ---\n1 | 2"):
            with self.subTest(text=text[:8]):
                self.assertEqual(reflow(text), text)

    def test_table_max_width_leaves_a_wide_table_compact(self) -> None:
        text = "|a|b|\n|-|:-:|\n|" + "x" * 30 + "|2|"
        compact = "| a | b |\n|---|:-:|\n| " + "x" * 30 + " | 2 |"
        self.assertEqual(reflow(text, table_max_width=20), compact)
        self.assertEqual(reflow(compact, table_max_width=20), compact)

    def test_table_max_width_keeps_the_style_of_the_delimiter_row(self) -> None:
        text = "|a|b|\n| - | :-: |\n|" + "x" * 30 + "|2|"
        compact = "| a | b |\n| --- | :-: |\n| " + "x" * 30 + " | 2 |"
        self.assertEqual(reflow(text, table_max_width=20), compact)
        self.assertEqual(reflow(compact, table_max_width=20), compact)

    def test_non_breaking_space_in_a_cell_is_kept(self) -> None:
        self.assertEqual(
            reflow("| a | b |\n|---|---|\n| " + NBSP + " | x |"),
            "| a   | b   |\n|-----|-----|\n| " + NBSP + "   | x   |",
        )

    def test_table_max_width_aligns_a_table_that_fits(self) -> None:
        self.assertEqual(
            reflow("|a|b|\n|-|-|\n|1|2|", table_max_width=20),
            "| a   | b   |\n|-----|-----|\n| 1   | 2   |",
        )


class BytesTests(unittest.TestCase):
    def test_crlf_line_endings_are_kept(self) -> None:
        result = reflow(LONG + "\r\n\r\nshort\r\n")
        self.assertEqual(result, WRAPPED.replace("\n", "\r\n") + "\r\n\r\nshort\r\n")

    def test_cr_line_endings_are_kept(self) -> None:
        result = reflow(LONG + "\r\rshort\r")
        self.assertEqual(result, WRAPPED.replace("\n", "\r") + "\r\rshort\r")

    def test_byte_order_mark_and_frontmatter_are_kept(self) -> None:
        head = BOM + "---\nname: x\n---\n\n"
        self.assertEqual(reflow(head + LONG + "\n"), head + WRAPPED + "\n")

    def test_text_that_markdown_it_reads_in_another_way_after_a_byte_order_mark_stays(self) -> None:
        # markdown-it reads a byte order mark as text of the first line, so
        # that line is paragraph text. GitHub removes the mark, and reads a
        # list item or a table there. Then the text stays as it is.
        for text in (
            BOM + "0.\n    a|b\n    -|-",
            BOM + "- y\n\n    - x \n",
            BOM + "| a | b |\n|-|-|\n",
            BOM + "| a | b |\r\n|-|-|\r\n",
            BOM,
        ):
            with self.subTest(text=text):
                self.assertEqual(reflow(text), text)
        # Both readings give the same lines for a heading and a paragraph.
        self.assertEqual(reflow(BOM + "# Title\n\n" + LONG), BOM + "# Title\n\n" + WRAPPED)

    def test_missing_final_newline_stays_missing(self) -> None:
        self.assertEqual(reflow(LONG), WRAPPED)
        self.assertEqual(reflow(LONG + "\n"), WRAPPED + "\n")

    def test_unchanged_lines_keep_their_own_line_ending(self) -> None:
        result = reflow("keep one\n\n" + LONG + "\r\n\r\nkeep two\r\n")
        self.assertEqual(result, "keep one\n\n" + WRAPPED.replace("\n", "\r\n") + "\r\n\r\nkeep two\r\n")


class CliCase(unittest.TestCase):
    """A temporary directory, one file in it, and a way to run the script."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "doc file.md"

    def write(self, text: str) -> None:
        self.path.write_bytes(text.encode("utf-8"))

    def read(self) -> str:
        return self.path.read_bytes().decode("utf-8")

    def run_cli(self, *argv: str) -> tuple[int, str]:
        """Run the command line. Return the exit code and stderr."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = script.main(list(argv))
        return code, err.getvalue()


class CliTests(CliCase):
    def test_file_is_reflowed_in_place(self) -> None:
        self.write(LONG + "\n")
        code, err = self.run_cli(str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), WRAPPED + "\n")
        self.assertIn("reflowed:", err)

    def test_align_tables_option_changes_nothing(self) -> None:
        # --align-tables is accepted, and the output is the same as without
        # it.
        text = LONG + "\n\n| a | bb |\n|-|-|\n| ccc | d |\n"
        self.write(text)
        self.assertEqual(self.run_cli(str(self.path))[0], 0)
        without = self.read()
        self.write(text)
        code, _ = self.run_cli("--align-tables", str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), without)
        self.assertIn("| ccc | d   |", without)

    def test_check_reports_a_change_and_writes_nothing(self) -> None:
        self.write(LONG + "\n")
        code, err = self.run_cli("--check", str(self.path))
        self.assertEqual(code, 1)
        self.assertEqual(self.read(), LONG + "\n")
        self.assertIn("would reflow:", err)

    def test_check_passes_on_a_formatted_file(self) -> None:
        self.write(WRAPPED + "\n")
        self.assertEqual(self.run_cli("--check", str(self.path))[0], 0)

    def test_width_option(self) -> None:
        self.write("alpha beta gamma\n")
        self.run_cli("--width", "11", str(self.path))
        self.assertEqual(self.read(), "alpha beta\ngamma\n")

    def test_table_max_width_option(self) -> None:
        self.write("|a|b|\n|-|-|\n|" + "x" * 30 + "|2|\n")
        self.run_cli("--table-max-width", "20", str(self.path))
        self.assertEqual(self.read(), "| a | b |\n|---|---|\n| " + "x" * 30 + " | 2 |\n")

    def test_write_error_gives_exit_code_2(self) -> None:
        self.write(LONG + "\n")
        os.chmod(self.path, stat.S_IREAD)
        self.addCleanup(os.chmod, self.path, stat.S_IREAD | stat.S_IWRITE)
        if os.access(self.path, os.W_OK):
            self.skipTest("this user can write a read-only file")
        code, err = self.run_cli(str(self.path))
        self.assertEqual(code, 2)
        self.assertIn("reflow:", err)

    def test_missing_file_gives_exit_code_2(self) -> None:
        code, err = self.run_cli(str(self.root / "absent.md"))
        self.assertEqual(code, 2)
        self.assertIn("absent.md", err)

    def test_lines_reflows_only_the_blocks_on_those_lines(self) -> None:
        self.write(LONG + "\n\n" + LONG + "\n\n|a|b|\n|-|-|\n|1|2|\n")
        self.run_cli("--lines", "3", str(self.path))
        self.assertEqual(self.read(), LONG + "\n\n" + WRAPPED + "\n\n|a|b|\n|-|-|\n|1|2|\n")

    def test_lines_on_one_table_row_aligns_the_whole_table(self) -> None:
        self.write(LONG + "\n\n|a|b|\n|-|-|\n|1|2|\n")
        self.run_cli("--lines", "5-5", str(self.path))
        self.assertEqual(self.read(), LONG + "\n\n| a   | b   |\n|-----|-----|\n| 1   | 2   |\n")

    def test_lines_accepts_several_ranges(self) -> None:
        self.write(LONG + "\n\n" + LONG + "\n\n" + LONG + "\n")
        self.run_cli("--lines", "1,5-9", str(self.path))
        self.assertEqual(self.read(), WRAPPED + "\n\n" + LONG + "\n\n" + WRAPPED + "\n")

    def test_lines_with_two_files_is_an_error(self) -> None:
        self.write(LONG + "\n")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            script.main(["--lines", "1", str(self.path), str(self.path)])


@unittest.skipUnless(GIT, "git is not installed")
class ChangedTests(CliCase):
    def git(self, *args: str, check: bool = True) -> None:
        subprocess.run(
            [
                GIT,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=self.root,
            check=check,
            capture_output=True,
        )

    def commit(self, text: str) -> None:
        self.write(text)
        self.git("init", "-q")
        self.git("add", "--", self.path.name)
        self.git("commit", "-q", "-m", "base")

    def move(self) -> None:
        """Move the file into a new directory with ``git mv``."""
        target = self.root / "sub dir" / "moved [1].md"
        target.parent.mkdir()
        self.git("mv", "--", self.path.name, target.relative_to(self.root).as_posix())
        self.path = target

    def test_changed_reflows_only_the_blocks_that_differ_from_head(self) -> None:
        self.commit(LONG + "\n\n" + LONG + "\n\n|a|b|\n|-|-|\n|1|2|\n")
        self.write(LONG + "\n\n" + LONG + " word\n\n|a|b|\n|-|-|\n|1|2|\n")
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n\n|a|b|\n|-|-|\n|1|2|\n")

    def test_changed_reflows_a_paragraph_that_lost_a_line(self) -> None:
        self.commit("alpha\nbeta\ngamma\n\nuno\ndos\ntres\n")
        self.write("alpha\ngamma\n\nuno\ndos\ntres\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), "alpha gamma\n\nuno\ndos\ntres\n")

    def test_changed_keeps_the_delimiter_row_style_of_a_changed_table(self) -> None:
        # The second table is not aligned, to show that it stays as it is.
        other = "\n| x | y |\n| - | - |\n| longer | 2 |\n"
        self.commit("| Name  | Purpose        |\n| ----- | -------------- |\n| `one` | The first row. |\n" + other)
        self.write("| Name  | Purpose        |\n| ----- | -------------- |\n| `one` | The 1st row.  |\n" + other)
        self.run_cli("--changed", str(self.path))
        self.assertEqual(
            self.read(),
            "| Name  | Purpose      |\n| ----- | ------------ |\n| `one` | The 1st row. |\n" + other,
        )

    def test_changed_leaves_a_committed_file_alone(self) -> None:
        self.commit(LONG + "\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_leaves_a_moved_file_alone(self) -> None:
        text = LONG + "\n\n" + LONG + "\n\n|a|b|\n|-|-|\n|1|2|\n"
        self.commit(text)
        self.move()
        code, err = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        self.assertIn("unchanged:", err)
        self.assertEqual(self.read(), text)

    def test_changed_reflows_only_the_changed_blocks_of_a_moved_file(self) -> None:
        self.commit(LONG + "\n\n" + LONG + "\n\n|a|b|\n|-|-|\n|1|2|\n")
        self.move()
        self.write(LONG + "\n\n" + LONG + " word\n\n|a|b|\n|-|-|\n|1|2|\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n\n|a|b|\n|-|-|\n|1|2|\n")

    def test_changed_finds_the_move_among_other_moves(self) -> None:
        text = LONG + "\n"
        for name in ("a.md", "z.md"):
            (self.root / name).write_bytes((name + " " + text).encode("utf-8"))
        self.write(text)
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        self.move()
        for name in ("a.md", "z.md"):
            self.git("mv", "--", name, "sub dir/" + name)
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), text)

    def test_changed_finds_a_move_to_the_path_of_a_directory_in_head(self) -> None:
        child = self.root / "sub dir" / "moved [1].md" / "child.md"
        child.parent.mkdir(parents=True)
        child.write_bytes(b"alpha\n")
        self.write(LONG + "\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        self.git("rm", "-q", "-r", "--", "sub dir")
        self.move()
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_finds_a_move_when_git_shows_relative_paths(self) -> None:
        # With diff.relative, Git leaves the paths outside the current
        # directory out of a diff. The old path of the file is such a path.
        self.commit(LONG + "\n")
        self.git("config", "diff.relative", "true")
        self.move()
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_finds_a_move_after_a_large_edit_in_the_work_tree(self) -> None:
        # The index has the move, with the text of the commit. Most of the
        # text in the work tree is new.
        self.commit(LONG + "\n\nalpha\n")
        self.move()
        self.write(LONG + "\n\n" + "\n\n".join([LONG + " word"] * 5) + "\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + "\n\n".join([expected] * 5) + "\n")

    def test_changed_reflows_all_of_a_moved_file_with_other_staged_text(self) -> None:
        # Git pairs two paths as a move only when most of the staged text is
        # the same. If not, the file at the new path is a new file.
        self.commit("alpha beta\n")
        self.move()
        self.write(LONG + "\n\n" + LONG + "\n")
        self.git("add", "--", self.path.relative_to(self.root).as_posix())
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), WRAPPED + "\n\n" + WRAPPED + "\n")

    def test_changed_reflows_all_of_a_new_file_that_a_filter_stores_as_empty(self) -> None:
        # ``git stripspace -s`` removes each line that starts with the
        # comment character "#", so Git stores the new file with no line.
        self.commit("alpha\n")
        self.git("config", "filter.strip.clean", "git -c core.commentChar=# stripspace -s")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        new = self.root / "new.md"
        new.write_bytes(("#release " + LONG + "\n").encode("utf-8"))
        self.git("add", "--", new.name)
        self.run_cli("--changed", str(new))
        expected = "#release " + " ".join(["word"] * 14) + "\n" + " ".join(["word"] * 16) + "\n"
        self.assertEqual(new.read_bytes().decode("utf-8"), expected)

    def test_changed_ignores_a_new_directory_at_the_old_path(self) -> None:
        # The old path of the file is now a directory with a new file.
        self.commit(LONG + "\n")
        self.move()
        old = self.root / "doc file.md" / "new.md"
        old.parent.mkdir()
        old.write_bytes(b"alpha\n")
        self.git("add", "--", old.relative_to(self.root).as_posix())
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_works_with_a_pathspec_setting_in_the_environment(self) -> None:
        self.commit(LONG + "\n")
        for variable in ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"):
            with self.subTest(variable=variable), unittest.mock.patch.dict(os.environ, {variable: "1"}):
                code, _ = self.run_cli("--changed", str(self.path))
                self.assertEqual(code, 0)
                self.assertEqual(self.read(), LONG + "\n")

    def test_changed_reflows_a_changed_block_of_a_file_that_git_reads_as_binary(self) -> None:
        self.commit(LONG + "\n\n" + LONG + "\n")
        (self.root / ".gitattributes").write_bytes(b"*.md binary\n")
        self.write(LONG + "\n\n" + LONG + " word\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    def edit_two_of_three_paragraphs(self) -> str:
        """Commit three paragraphs, then edit the first one and the last one.

        Return the text that ``--changed`` must give: the paragraph in the
        middle stays as it is.
        """
        self.commit(LONG + "\n\n" + LONG + "\n\n" + LONG + "\n")
        self.write(LONG + " word\n\n" + LONG + "\n\n" + LONG + " word\n")
        wrapped = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        return wrapped + "\n\n" + LONG + "\n\n" + wrapped + "\n"

    def test_changed_ignores_the_inter_hunk_context_setting(self) -> None:
        expected = self.edit_two_of_three_paragraphs()
        self.git("config", "diff.interHunkContext", "3")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), expected)

    def test_changed_ignores_the_diff_options_in_the_environment(self) -> None:
        expected = self.edit_two_of_three_paragraphs()
        with unittest.mock.patch.dict(os.environ, {"GIT_DIFF_OPTS": "--unified=3"}):
            self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), expected)

    def test_changed_ignores_a_text_conversion_filter(self) -> None:
        # The filter gives one line for each version of the file, the ID that
        # Git gives to its text. So a diff of the filter output shows a
        # change in line 1 only.
        expected = self.edit_two_of_three_paragraphs()
        (self.root / ".gitattributes").write_bytes(b"*.md diff=name\n")
        self.git("config", "diff.name.textconv", "git hash-object")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), expected)

    def test_changed_gives_the_lines_of_the_file_with_a_filter_that_removes_lines(self) -> None:
        # When Git stores the file, ``git stripspace`` removes the two empty
        # lines at its start. So the line numbers of the stored text are not
        # those of the file.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
        self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_gives_the_lines_of_the_file_with_a_filter_named_unset_or_unspecified(self) -> None:
        # ``git check-attr`` gives these two names also for an attribute
        # that is unset or not given.
        top = self.root
        for driver in ("unset", "unspecified"):
            with self.subTest(driver=driver):
                self.root = top / driver
                self.root.mkdir()
                self.path = self.root / "doc file.md"
                self.git("init", "-q")
                self.git("config", f"filter.{driver}.clean", "git stripspace")
                (self.root / ".gitattributes").write_bytes(f"*.md filter={driver}\n".encode("ascii"))
                self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
                self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
                self.run_cli("--changed", str(self.path))
                expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
                self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_gives_the_lines_of_a_file_with_a_required_filter_with_no_smudge(self) -> None:
        # A checkout stops with an error when a required filter has no
        # smudge command.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        self.git("config", "filter.strip.required", "true")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
        self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
        self.assertEqual(self.run_cli("--changed", str(self.path))[0], 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_stops_when_the_smudge_command_of_a_required_filter_fails(self) -> None:
        # GIT_CONFIG gives ``git config`` a file with no filter. The other
        # commands of Git do not read it.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        self.git("config", "filter.strip.smudge", "false")
        self.git("config", "filter.strip.required", "true")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        self.commit("\n\n" + LONG + "\n")
        self.write("\n\n" + LONG + " word\n")
        empty = self.root / "empty config"
        empty.write_bytes(b"")
        with unittest.mock.patch.dict(os.environ, {"GIT_CONFIG": str(empty)}):
            code, err = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 2)
        self.assertIn("Git cannot give the text of the file in HEAD", err)
        self.assertEqual(self.read(), "\n\n" + LONG + " word\n")

    def test_changed_pairs_the_lines_that_a_filter_changed_in_their_order(self) -> None:
        # The filter changes the host in each item, and it has no smudge
        # command. Only the second item changed.
        self.git("init", "-q")
        self.git("config", "filter.host.clean", "sed 's/localhost:8000/docs.example.org/g'")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=host\n")
        first = "- http://localhost:8000/a " + LONG
        self.commit(first + "\n- http://localhost:8000/b " + LONG + "\n")
        self.write(first + "\n- http://localhost:8000/c " + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        lines = self.read().split("\n")
        self.assertEqual(lines[0], first)
        self.assertEqual(lines[1], "- http://localhost:8000/c " + " ".join(["word"] * 11))

    def test_changed_gives_the_lines_of_a_git_lfs_file_when_the_smudge_step_is_skipped(self) -> None:
        # Git LFS then gives its pointer file in place of the text. It gives
        # the text only for a path that lfs.fetchinclude allows.
        if subprocess.run([GIT, "lfs", "version"], capture_output=True).returncode != 0:
            self.skipTest("Git LFS is not installed")
        self.git("init", "-q")
        self.git("lfs", "install", "--local")
        self.git("lfs", "track", "*.md")
        self.git("config", "lfs.fetchinclude", "docs/**")
        (self.root / "docs").mkdir()
        self.path = self.root / "docs" / "doc file.md"
        self.write(LONG + "\n\n" + LONG + "\n\n" + LONG + "\n")
        self.git("add", "--", ".")
        self.git("commit", "-q", "-m", "base")
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        for skip in ("variable", "configuration"):
            with self.subTest(skip=skip):
                self.write(LONG + "\n\n" + LONG + " word\n\n" + LONG + "\n")
                if skip == "configuration":
                    self.git("lfs", "install", "--local", "--skip-smudge")
                settings = {"GIT_LFS_SKIP_SMUDGE": "1"} if skip == "variable" else {}
                with unittest.mock.patch.dict(os.environ, settings):
                    self.run_cli("--changed", str(self.path))
                self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n\n" + LONG + "\n")

    def test_changed_reads_a_git_lfs_pointer_in_the_work_tree_when_the_smudge_step_is_skipped(self) -> None:
        # The file in the work tree is a pointer file, so Git LFS does not
        # need the object of the file in HEAD. The repository does not have
        # that object, and has no remote.
        if subprocess.run([GIT, "lfs", "version"], capture_output=True).returncode != 0:
            self.skipTest("Git LFS is not installed")
        self.git("init", "-q")
        self.git("lfs", "install", "--local")
        self.git("lfs", "track", "*.md")
        self.write(LONG + "\n")
        self.git("add", "--", ".")
        self.git("commit", "-q", "-m", "base")
        shutil.rmtree(self.root / ".git" / "lfs" / "objects")
        pointer = ["version https://git-lfs.github.com/spec/v1", f"oid sha256:{'0' * 64}", "size 12"]
        # Git LFS also reads a pointer file with CRLF line ends, or with no
        # line feed at the end.
        for text in ("\n".join(pointer) + "\n", "\r\n".join(pointer) + "\r\n", "\n".join(pointer)):
            with self.subTest(text=text):
                self.write(text)
                with unittest.mock.patch.dict(os.environ, {"GIT_LFS_SKIP_SMUDGE": "1"}):
                    self.assertEqual(self.run_cli("--changed", str(self.path))[0], 0)

    def test_changed_reads_text_like_a_git_lfs_pointer_as_text_for_another_filter(self) -> None:
        # The filter is not Git LFS, so the text in HEAD is the text, also
        # when it has the form of a pointer file.
        self.git("init", "-q")
        self.git("config", "filter.keep.smudge", "cat")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=keep\n")
        self.commit(f"version https://git-lfs.github.com/spec/v1\noid sha256:{'0' * 64}\nsize 12\n")
        self.write(LONG + "\n")
        self.assertEqual(self.run_cli("--changed", str(self.path))[0], 0)
        self.assertEqual(self.read(), WRAPPED + "\n")

    def test_changed_gives_the_lines_of_a_git_lfs_file_whose_text_starts_like_a_pointer(self) -> None:
        # The text starts with the first line of a pointer file, but it is
        # not a pointer file, and the smudge step is skipped.
        if subprocess.run([GIT, "lfs", "version"], capture_output=True).returncode != 0:
            self.skipTest("Git LFS is not installed")
        self.git("init", "-q")
        self.git("lfs", "install", "--local")
        self.git("lfs", "track", "*.md")
        start = "version https://git-lfs.github.com/spec/v1\n\n"
        self.write(start + LONG + "\n\n" + LONG + "\n")
        self.git("add", "--", ".")
        self.git("commit", "-q", "-m", "base")
        self.git("lfs", "install", "--local", "--skip-smudge")
        self.write(start + LONG + "\n\n" + LONG + " word\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), start + LONG + "\n\n" + expected + "\n")

    def test_changed_reads_a_git_lfs_pointer_as_the_text_without_git_lfs(self) -> None:
        # Without a configuration for the filter, Git gives the pointer file
        # in HEAD as its text, so each line of the file is new. No
        # configuration of the user applies.
        empty = self.root / "empty config"
        empty.write_bytes(b"")
        settings = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty), "XDG_CONFIG_HOME": str(empty)}
        with unittest.mock.patch.dict(os.environ, settings):
            self.git("init", "-q")
            (self.root / ".gitattributes").write_bytes(b"*.md filter=lfs\n")
            oid = "0" * 64
            self.commit(f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize 12\n")
            self.write(LONG + "\n\n" + LONG + "\n")
            self.assertEqual(self.run_cli("--changed", str(self.path))[0], 0)
        self.assertEqual(self.read(), WRAPPED + "\n\n" + WRAPPED + "\n")

    def test_changed_pairs_a_changed_line_and_not_an_indented_copy_that_a_filter_removes(self) -> None:
        # The filter removes indented lines, and the two lines differ only
        # in their indent.
        self.git("init", "-q")
        self.git("config", "filter.code.clean", "sed '/^    /d'")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=code\n")
        self.commit("- old\n")
        self.write("    - " + LONG + "\n- " + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read().split("\n")[:2], ["    - " + LONG, "- " + " ".join(["word"] * 15)])

    def test_changed_ignores_the_object_id_that_a_checkout_writes_for_ident(self) -> None:
        # With ``ident``, a checkout writes the ID of the stored text in
        # "$Id$". Here only the second paragraph changed, also of a file
        # that ``git mv`` moved.
        top = self.root
        for moved in (False, True):
            with self.subTest(moved=moved):
                self.root = top / str(moved)
                self.root.mkdir()
                self.path = self.root / "doc file.md"
                self.git("init", "-q")
                self.git("config", "filter.strip.clean", "git stripspace")
                (self.root / ".gitattributes").write_bytes(b"*.md filter=strip ident\n")
                self.commit("$Id$ " + LONG + "\n\n" + LONG + "\n")
                self.path.unlink()
                self.git("checkout", "--", self.path.name)
                if moved:
                    self.move()
                first = self.read().split("\n\n")[0]
                self.assertRegex(first, r"^\$Id: [0-9a-f]+ \$ word")
                self.write(first + "\n\n" + LONG + " word\n")
                self.run_cli("--changed", str(self.path))
                expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
                self.assertEqual(self.read(), first + "\n\n" + expected + "\n")

    def test_changed_gives_an_edit_of_an_id_that_git_does_not_write(self) -> None:
        # ``ident=set`` gives ``ident`` a value, and Git writes an ID only
        # when ``ident`` is set.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip ident=set\n")
        self.commit("$Id: old $ " + LONG + "\n")
        self.write("$Id: new $ " + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read().split("\n")[0], "$Id: new $ " + " ".join(["word"] * 14))

    def test_changed_gives_an_edit_that_puts_ident_in_place_of_the_id(self) -> None:
        # The filter stores "$Id$" as "@ID@" and writes "@ID@" as "$Id$". So
        # "$Id$" in place of the ID that a checkout wrote is a change.
        self.git("init", "-q")
        self.git("config", "filter.literal.clean", "sed 's/[$]Id[$]/@ID@/g'")
        self.git("config", "filter.literal.smudge", "sed 's/@ID@/$Id$/g'")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=literal ident\n")
        self.commit("$Id: old $ " + LONG + "\n")
        self.write("$Id$ " + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        rest = " ".join(["word"] * 15)
        self.assertEqual(self.read(), "$Id$ " + rest + "\n" + rest + "\n")

    def test_changed_pairs_the_lines_of_a_file_with_the_id_of_another_checkout(self) -> None:
        # The file has the ID of the text in the index, which is neither
        # the old nor the new text, and the filter removes the line after
        # the heading.
        self.git("init", "-q")
        self.git("config", "filter.local.clean", "sed '/^LOCAL /d'")
        (self.root / ".gitattributes").write_bytes(b"*.md ident filter=local\n")
        self.commit("# Old $Id$\n")
        self.write("# New $Id$\n\n" + LONG + "\n")
        self.git("add", "--", self.path.name)
        self.path.unlink()
        self.git("checkout", "--", self.path.name)
        heading, rest = self.read().split("\n", 1)
        self.assertRegex(heading, r"^# New \$Id: [0-9a-f]+ \$$")
        local = "LOCAL " + LONG
        self.write(heading + "\n" + local + "\n" + rest.replace(LONG, LONG + " word"))
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), heading + "\n" + local + "\n\n" + expected + "\n")

    def test_changed_pairs_a_line_with_an_id_and_not_a_line_with_ident(self) -> None:
        # The filter removes the indented line, which differs from the
        # changed line only in its indent and in "$Id$" for the ID.
        self.git("init", "-q")
        self.git("config", "filter.code.clean", "sed '/^    /d'")
        (self.root / ".gitattributes").write_bytes(b"*.md ident filter=code\n")
        self.commit("- $Id$ old\n")
        self.path.unlink()
        self.git("checkout", "--", self.path.name)
        item = self.read().rstrip("\n").replace("old", LONG)
        prefix = item[: item.index("word")]
        self.assertRegex(prefix, r"^- \$Id: [0-9a-f]+ \$ $")
        code = "    - $Id$ " + LONG
        self.write(code + "\n" + item + "\n")
        self.run_cli("--changed", str(self.path))
        lines = self.read().split("\n")
        self.assertEqual(lines[:2], [code, prefix + " ".join(["word"] * ((81 - len(prefix)) // 5))])

    def test_changed_pairs_lines_that_differ_only_in_text_like_an_id(self) -> None:
        # The filter removes the first line, and the two lines differ only
        # in the text of "$Id: ... $". Only the second line changed.
        self.git("init", "-q")
        self.git("config", "filter.public.clean", "sed '/internal/d'")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=public\n")
        internal = "- $Id: internal $ " + LONG
        self.commit(internal + "\n- $Id: public 1 $ " + LONG + "\n")
        self.write(internal + "\n- $Id: public 2 $ " + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        lines = self.read().split("\n")
        self.assertEqual(lines[0], internal)
        self.assertEqual(lines[1], "- $Id: public 2 $ " + " ".join(["word"] * 12))

    def test_changed_pairs_lines_with_text_like_a_written_id_without_ident(self) -> None:
        # Without ``ident``, a checkout writes no ID, so text in the form of
        # an ID is text of the file. The filter removes the first line, and
        # the two lines differ only in that text. Only the second line
        # changed.
        self.git("init", "-q")
        self.git("config", "filter.public.clean", "sed '/aaaaaaaa/d'")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=public\n")
        internal = "- $Id: " + "a" * 40 + " $ " + LONG
        public = "- $Id: " + "b" * 40 + " $ "
        self.commit(internal + "\n" + public + "old\n")
        self.write(internal + "\n" + public + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        lines = self.read().split("\n")
        self.assertEqual(lines[0], internal)
        self.assertEqual(lines[1], public + " ".join(["word"] * 6))

    def test_changed_ignores_the_lines_that_a_filter_changed_when_git_stored_them(self) -> None:
        # When Git stores the file, ``git stripspace`` removes the space at
        # the end of each line, makes one empty line of two lines with only
        # a space, and adds a line feed at the end. The file keeps them until
        # the next checkout, and they are not changes.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        self.commit("alpha \n \n \n" + LONG + " ")
        self.write("beta \n \n \n" + LONG + " ")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), "beta\n \n \n" + LONG + " ")

    def skip_filter(self, text: str) -> None:
        """Commit ``text`` with a filter that removes each line that starts
        with "SKIP" when Git stores the file."""
        self.git("init", "-q")
        self.git("config", "filter.skip.clean", "sed /^SKIP/d")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=skip\n")
        self.commit(text)

    def test_changed_ignores_a_line_that_a_filter_removes_next_to_a_removed_line(self) -> None:
        self.skip_filter("# Old\nSKIP " + LONG + "\n# Keep\n")
        self.write("SKIP " + LONG + "\n# Keep\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), "SKIP " + LONG + "\n# Keep\n")

    def test_changed_ignores_a_line_that_a_filter_removes_between_changed_lines(self) -> None:
        self.skip_filter("# One\nSKIP " + LONG + "\n# Two\n")
        self.write("# New one\nSKIP " + LONG + "\n# New two\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), "# New one\nSKIP " + LONG + "\n# New two\n")

    def test_changed_reads_the_attributes_of_head_in_a_folder_whose_name_has_a_path_separator(self) -> None:
        # With GIT_ATTR_SOURCE, Git 2.40 and later read the attributes from
        # the objects of the repository, also for the text of the file in
        # the temporary object store. Git reads the list of other object
        # directories with os.pathsep between them.
        self.root = self.root / ("a" + os.pathsep + "b")
        self.root.mkdir()
        self.path = self.root / "doc file.md"
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        self.git("add", ".gitattributes")
        self.commit("alpha \n\n" + LONG + " \n")
        self.write("beta \n\n" + LONG + " \n")
        with unittest.mock.patch.dict(os.environ, {"GIT_ATTR_SOURCE": "HEAD"}):
            code, err = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(), "beta\n\n" + LONG + " \n")

    def test_changed_gives_the_lines_of_a_file_whose_line_ends_git_converts(self) -> None:
        # With core.autocrlf, a checkout writes a carriage return before
        # each line feed. The file has no carriage return, and that is not
        # a change.
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "true")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip\n")
        self.commit(LONG + "\n\n" + LONG + "\n")
        self.write(LONG + "\n\n" + LONG + " word\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    def test_changed_gives_the_lines_of_the_file_with_attributes_from_a_commit(self) -> None:
        # With attr.tree, Git reads the attributes from a commit. With
        # GIT_OBJECT_DIRECTORY, Git 2.43 reads that commit also for a file
        # that is not in a repository.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"* filter=strip\n")
        self.git("add", ".gitattributes")
        self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
        tree = subprocess.run(
            [GIT, "rev-parse", "HEAD^{tree}"], cwd=self.root, capture_output=True, check=True
        ).stdout.decode("ascii")
        self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
        settings = {
            "GIT_OBJECT_DIRECTORY": str(self.root / ".git" / "objects"),
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "attr.tree",
            "GIT_CONFIG_VALUE_0": tree.strip(),
            "GIT_CONFIG_KEY_1": "filter.strip.clean",
            "GIT_CONFIG_VALUE_1": "git stripspace",
        }
        with unittest.mock.patch.dict(os.environ, settings):
            self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_gives_the_lines_of_the_file_with_a_filter_for_every_file_of_the_user(self) -> None:
        # The attribute file and the configuration of the user give the
        # filter to every file, also to a file that is not in a repository.
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "git").mkdir()
            (Path(home) / "git" / "attributes").write_bytes(b"* filter=strip\n")
            config = Path(home) / "git" / "config"
            config.write_bytes(b'[filter "strip"]\n\tclean = git stripspace\n')
            # With GIT_CONFIG_GLOBAL, Git reads no other file of the user.
            with unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": home, "GIT_CONFIG_GLOBAL": str(config)}):
                self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
                self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
                self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_gives_the_lines_of_the_file_with_a_filter_when_the_temporary_directory_is_in_the_repository(
        self,
    ) -> None:
        # The comparison of the two texts runs in a temporary directory. The
        # attributes of a repository around that directory must not apply
        # to the files there.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".gitattributes").write_bytes(b"* filter=strip\n")
        (self.root / "temporary").mkdir()
        self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
        self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
        with unittest.mock.patch.object(tempfile, "tempdir", str(self.root / "temporary")):
            self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_gives_the_lines_of_the_file_with_a_filter_and_git_dir_in_the_environment(self) -> None:
        # With GIT_DIR, Git reads the attribute file in that directory for
        # each file, also for a file that is not in the repository.
        self.git("init", "-q")
        self.git("config", "filter.strip.clean", "git stripspace")
        (self.root / ".git" / "info").mkdir(exist_ok=True)
        (self.root / ".git" / "info" / "attributes").write_bytes(b"* filter=strip\n")
        self.commit("\n\n" + LONG + "\n\n" + LONG + "\n")
        self.write("\n\n" + LONG + "\n\n" + LONG + " word\n")
        with unittest.mock.patch.dict(os.environ, {"GIT_DIR": str(self.root / ".git")}):
            self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), "\n\n" + LONG + "\n\n" + expected + "\n")

    def test_changed_reflows_all_of_a_file_when_git_reads_it_in_another_encoding(self) -> None:
        # The attribute does not fit the file, which is UTF-8. Git reads each
        # two bytes of the file as one character, so the number of bytes is
        # even here. For Git, each line of the file then differs from HEAD,
        # also the paragraph that did not change.
        self.commit(LONG + "\n\n" + LONG + "\n\n")
        (self.root / ".gitattributes").write_bytes(b"*.md working-tree-encoding=UTF-16LE\n")
        text = LONG + "\n\n" + LONG + " words\n\n"
        self.assertEqual(len(text) % 2, 0)
        self.write(text)
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 14) + " words"
        self.assertEqual(self.read(), WRAPPED + "\n\n" + expected + "\n\n")

    def test_changed_reads_a_carriage_return_as_a_line_end(self) -> None:
        # For Git, this file is one line.
        self.commit(LONG + "\r\r" + LONG + "\r")
        self.write(LONG + "\r\r" + LONG + " word\r")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\r" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\r\r" + expected + "\r")

    def test_changed_reads_a_carriage_return_as_a_line_end_with_an_attribute_source(self) -> None:
        # With GIT_ATTR_SOURCE, Git 2.40 and later read the attributes from
        # a commit, and a Git command with no repository stops.
        self.commit(LONG + "\r\r" + LONG + "\r")
        self.write(LONG + "\r\r" + LONG + " word\r")
        with unittest.mock.patch.dict(os.environ, {"GIT_ATTR_SOURCE": "HEAD"}):
            code, err = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0, err)
        expected = " ".join(["word"] * 16) + "\r" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\r\r" + expected + "\r")

    def test_changed_counts_a_changed_line_end_as_a_change(self) -> None:
        # Only the line end of the last line changed. Git counts that as a
        # change, also for a file with a carriage return as a line end.
        self.commit(LONG + "\r\r" + LONG + "\r")
        self.write(LONG + "\r\r" + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), LONG + "\r\r" + WRAPPED + "\n")

    def test_changed_reads_a_carriage_return_in_head_as_a_line_end(self) -> None:
        # For Git, the file in HEAD has one line, and each line of the new
        # file is a changed line.
        self.commit("# Old title\r\r" + LONG + "\n")
        self.write("# New title\n\n" + LONG + "\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), "# New title\n\n" + LONG + "\n")

    def test_changed_reflows_all_of_an_untracked_file(self) -> None:
        self.commit(LONG + "\n")
        other = self.root / "new.md"
        other.write_bytes((LONG + "\n").encode("utf-8"))
        self.run_cli("--changed", str(other))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_reflows_all_of_an_untracked_file_at_the_path_of_a_tracked_directory(self) -> None:
        other = self.root / "sub dir" / "note.md"
        other.mkdir(parents=True)
        (other / "inner.md").write_bytes(b"text\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        shutil.rmtree(other)
        other.write_bytes((LONG + "\n").encode("utf-8"))
        self.run_cli("--changed", str(other))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_reflows_only_the_changed_blocks_of_a_file_with_a_merge_conflict(self) -> None:
        self.path = self.root / "sub dir" / "doc.md"
        self.path.parent.mkdir()
        self.git("init", "-q")
        for branch, word in (("", "base"), ("other", "theirs"), ("-", "ours")):
            if branch:
                self.git("checkout", "-q", *(["-b"] if branch != "-" else []), branch)
            self.write(LONG + "\n\n" + word + "\n")
            self.git("add", ".")
            self.git("commit", "-q", "-m", word)
        # --no-ff overrides the setting merge.ff=only of the user, with which
        # Git stops before the merge.
        self.git("merge", "--no-ff", "other", check=False)
        conflict = subprocess.run([GIT, "ls-files", "-u"], cwd=self.root, capture_output=True, check=True)
        self.assertNotEqual(conflict.stdout, b"")
        self.write(LONG + "\n\n" + LONG + " ours\n")
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 14) + " ours"
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    def test_changed_does_not_read_the_file_name_as_a_pattern(self) -> None:
        # As a Git pattern, "[d]oc file.md" is the committed file.
        self.commit(LONG + "\n")
        other = self.root / "[d]oc file.md"
        other.write_bytes((LONG + "\n").encode("utf-8"))
        self.run_cli("--changed", str(other))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")
        self.assertEqual(self.read(), LONG + "\n")

    def capitals(self) -> Path:
        """Return the path of the file with its name in capital letters."""
        return self.path.with_name(self.path.name.upper())

    def test_changed_finds_a_file_by_a_name_with_other_capitalization(self) -> None:
        self.commit(LONG + "\n\n" + LONG + "\n")
        if not self.capitals().exists():
            self.skipTest("the file system does not ignore the case of a file name")
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        for setting in ("0", "1"):
            with self.subTest(setting=setting), unittest.mock.patch.dict(os.environ, {"GIT_ICASE_PATHSPECS": setting}):
                self.write(LONG + "\n\n" + LONG + " word\n")
                code, _ = self.run_cli("--changed", str(self.capitals()))
                self.assertEqual(code, 0)
                self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    def test_changed_finds_a_file_by_other_capitalization_of_a_letter_with_an_accent(self) -> None:
        self.path = self.root / "\u00e9t\u00e9.md"
        self.commit(LONG + "\n\n" + LONG + "\n")
        if not self.capitals().exists():
            self.skipTest("the file system does not ignore the case of a file name")
        self.write(LONG + "\n\n" + LONG + " word\n")
        code, _ = self.run_cli("--changed", str(self.capitals()))
        self.assertEqual(code, 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    def test_changed_finds_a_moved_file_by_a_name_with_other_capitalization(self) -> None:
        self.commit(LONG + "\n")
        self.move()
        if not self.capitals().exists():
            self.skipTest("the file system does not ignore the case of a file name")
        code, _ = self.run_cli("--changed", str(self.capitals()))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_reflows_all_of_an_untracked_file_with_the_name_of_a_tracked_file_in_capitals(self) -> None:
        self.commit(LONG + "\n")
        other = self.capitals()
        if other.exists():
            self.skipTest("the file system ignores the case of a file name")
        for tracked_file_exists in (True, False):
            with self.subTest(tracked_file_exists=tracked_file_exists):
                if not tracked_file_exists:
                    self.path.unlink()
                other.write_bytes((LONG + "\n").encode("utf-8"))
                self.run_cli("--changed", str(other))
                self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_finds_a_file_whose_name_changed_only_in_case_in_the_work_tree(self) -> None:
        self.commit(LONG + "\n\n" + LONG + "\n")
        if not self.capitals().exists():
            self.skipTest("the file system does not ignore the case of a file name")
        # Git does not see this change of the name.
        self.path.rename(self.capitals())
        self.path = self.capitals()
        self.write(LONG + "\n\n" + LONG + " word\n")
        code, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    def test_changed_reflows_all_of_an_untracked_hard_link_to_a_tracked_file(self) -> None:
        self.commit(LONG + "\n")
        # On a file system that ignores case, a name that differs only in
        # case cannot be a second link.
        for other in (self.root / "link.md", self.capitals()):
            with self.subTest(name=other.name):
                if other.exists():
                    self.skipTest("the file system ignores the case of a file name")
                self.write(LONG + "\n")
                try:
                    os.link(self.path, other)
                except OSError:
                    self.skipTest("the file system has no hard links")
                self.run_cli("--changed", str(other))
                self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_reflows_all_of_an_untracked_hard_link_in_a_directory_that_it_cannot_list(self) -> None:
        self.commit(LONG + "\n")
        other = self.capitals()
        if other.exists():
            self.skipTest("the file system ignores the case of a file name")
        try:
            os.link(self.path, other)
        except OSError:
            self.skipTest("the file system has no hard links")
        with unittest.mock.patch("os.listdir", side_effect=PermissionError):
            self.run_cli("--changed", str(other))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_reflows_all_of_an_untracked_hard_link_by_a_name_with_other_capitalization(self) -> None:
        self.commit(LONG + "\n")
        other = self.root / "link.md"
        try:
            os.link(self.path, other)
        except OSError:
            self.skipTest("the file system has no hard links")
        if not other.with_name("LINK.MD").exists():
            self.skipTest("the file system does not ignore the case of a file name")
        self.run_cli("--changed", str(other.with_name("LINK.MD")))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_reflows_all_of_an_untracked_hard_link_whose_name_folds_to_the_tracked_name(self) -> None:
        # Case folding gives "ss" for "\u00df", but the file system keeps
        # the two names apart, so "strasse.md" is an untracked hard link.
        self.path = self.root / "stra\u00dfe.md"
        self.commit(LONG + "\n")
        other = self.root / "strasse.md"
        try:
            os.link(self.path, other)
        except OSError:
            self.skipTest("the file system has no hard links, or it reads the two names as one")
        spelling = self.root / "STRASSE.md"
        if not spelling.exists():
            self.skipTest("the file system does not ignore the case of a file name")
        self.run_cli("--changed", str(spelling))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

    def test_changed_finds_the_tracked_file_in_the_directory_when_git_has_a_name_with_other_capitalization(
        self,
    ) -> None:
        # Git tracks "doc file.md" and "Doc file.md", and only the first one
        # is in the directory.
        self.commit(LONG + "\n\n" + LONG + "\n")
        if not self.capitals().exists():
            self.skipTest("the file system does not ignore the case of a file name")
        blob = (
            subprocess.run(
                [GIT, "hash-object", "-w", "--stdin"],
                input=(LONG + " other\n\nother\n").encode("utf-8"),
                cwd=self.root,
                capture_output=True,
                check=True,
            )
            .stdout.decode("ascii")
            .strip()
        )
        self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},Doc file.md")
        self.git("commit", "-q", "-m", "second name")
        self.write(LONG + "\n\n" + LONG + " word\n")
        code, _ = self.run_cli("--changed", str(self.capitals()))
        self.assertEqual(code, 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n")

    @unittest.skipIf(os.name == "nt", "Git for Windows has only UTF-8 file names")
    def test_changed_gives_the_lines_of_a_file_whose_name_is_not_utf_8(self) -> None:
        # The attribute eol=crlf is only for the exact name of the file.
        # Another name gets eol=lf.
        self.path = self.root / os.fsdecode(b"caf\xe9.md")
        try:
            self.write("")
        except OSError:
            self.skipTest("the file system needs UTF-8 file names")
        (self.root / ".gitattributes").write_bytes(b"*.md filter=strip eol=lf\ncaf\xe9.md eol=crlf\n")
        self.commit(LONG + "\r\n\r\n" + LONG + "\r\n")
        self.write(LONG + "\r\n\r\n" + LONG + " word\r\n")
        self.run_cli("--changed", str(self.path))
        expected = " ".join(["word"] * 16) + "\r\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\r\n\r\n" + expected + "\r\n")

    def test_changed_reflows_all_of_a_file_in_a_repository_with_no_commit(self) -> None:
        self.write(LONG + "\n")
        self.git("init", "-q")
        self.git("add", "--", self.path.name)
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), WRAPPED + "\n")

    def test_changed_needs_no_text_of_an_unchanged_file_in_head(self) -> None:
        # Git compares the IDs of the texts, so it does not read the text of
        # a file that did not change. Here that text is not in the
        # repository, as in a partial clone with no network.
        self.commit(LONG + "\n")
        blob = subprocess.run(
            [GIT, "rev-parse", "HEAD:" + self.path.name], cwd=self.root, capture_output=True, check=True
        ).stdout.decode("ascii")
        loose = self.root / ".git" / "objects" / blob[:2] / blob[2:].strip()
        loose.chmod(stat.S_IREAD | stat.S_IWRITE)
        loose.unlink()
        code, err = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_with_an_index_that_git_cannot_read_gives_exit_code_2(self) -> None:
        self.commit(LONG + "\n")
        (self.root / ".git" / "index").write_bytes(b"not an index")
        code, err = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 2)
        self.assertIn("Git cannot list the tracked files", err)
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_outside_a_git_work_tree_gives_exit_code_2(self) -> None:
        self.write(LONG + "\n")
        with tempfile.TemporaryDirectory() as outside:
            # A directory that Git cannot treat as part of a work tree.
            if (
                subprocess.run(
                    [GIT, "-C", outside, "rev-parse", "--is-inside-work-tree"],
                    capture_output=True,
                ).returncode
                == 0
            ):
                self.skipTest("the temporary directory is inside a Git work tree")
            target = Path(outside) / "doc.md"
            target.write_bytes((LONG + "\n").encode("utf-8"))
            code, err = self.run_cli("--changed", str(target))
            self.assertEqual(code, 2)
            self.assertIn("Git", err)
            self.assertEqual(target.read_bytes().decode("utf-8"), LONG + "\n")


FRONTMATTER = re.compile(r"\A(---|\+\+\+)\n.*?\n\1\n", re.S)


CODE_HTML = re.compile(r"(<pre>.*?</pre>|<code>.*?</code>)", re.S)
TAG_HTML = re.compile(r"""(<[A-Za-z/](?:"[^"]*"|'[^']*'|[^<>"'])*>)""")
QUOTED_HTML = re.compile(r"""("[^"]*"|'[^']*')""")


def squeeze(text: str) -> str:
    return re.sub(r"[ \t\n]+", " ", text)


def normalize(html: str) -> str:
    """Remove the differences that a reflow is allowed to make from HTML.

    A run of spaces, tabs, and line breaks counts as one space. Three kinds
    of text are compared exactly: a code block, a code span, and a quoted
    attribute value of an HTML tag.
    """
    parts = CODE_HTML.split(html)
    for k in range(0, len(parts), 2):
        pieces = TAG_HTML.split(parts[k])
        # Text between tags: one space for each run, and no space-only text.
        pieces[0::2] = [squeeze(piece) if piece.strip() else "" for piece in pieces[0::2]]
        # Tags: each quoted attribute value is kept as it is.
        pieces[1::2] = [
            "".join(part if n % 2 else squeeze(part) for n, part in enumerate(QUOTED_HTML.split(tag)))
            for tag in pieces[1::2]
        ]
        parts[k] = "".join(pieces)
    return "".join(parts).strip()


def render(text: str) -> str:
    """Render with markdown-it-py, and normalize the HTML."""
    body = FRONTMATTER.sub("", text, count=1)
    return normalize(MarkdownIt("commonmark").enable("table").enable("strikethrough").render(body))


def github_render(text: str) -> str:
    """Render with cmark-gfm and its GitHub extensions, and normalize the HTML.

    The unsafe option keeps raw HTML in the output, as GitHub does before it
    removes unsafe tags. Without it, cmark-gfm puts the same comment in place
    of each piece of raw HTML, and a change to raw HTML does not show.
    """
    body = FRONTMATTER.sub("", text, count=1)
    return normalize(cmarkgfm.github_flavored_markdown_to_html(body, options=CmarkOptions.CMARK_OPT_UNSAFE))


# The render functions whose package is installed.
RENDERERS = [function for function, ok in ((render, HAVE_MARKDOWN_IT), (github_render, HAVE_CMARKGFM)) if ok]


def first_difference(before: str, after: str) -> str:
    index = next(
        (k for k, (x, y) in enumerate(zip(before, after)) if x != y),
        min(len(before), len(after)),
    )
    start = max(0, index - 60)
    return f"before: {before[start : index + 100]!r}\nafter:  {after[start : index + 100]!r}"


@unittest.skipUnless(GIT, "git is not installed")
class CorpusTests(unittest.TestCase):
    """Reflow every tracked Markdown file of this repository in memory."""

    def tracked_markdown(self) -> list[Path]:
        listing = subprocess.run(
            [GIT, "ls-files", "-z", "*.md"], cwd=REPO, capture_output=True, check=True
        ).stdout.decode("utf-8")
        return [REPO / name for name in listing.split("\0") if name]

    def test_second_run_changes_nothing(self) -> None:
        for path in self.tracked_markdown():
            with self.subTest(path=path.relative_to(REPO).as_posix()):
                once = reflow(path.read_bytes().decode("utf-8"))
                self.assertEqual(reflow(once), once)

    @unittest.skipUnless(HAVE_MARKDOWN_IT, "markdown-it-py is not installed")
    def test_rendered_html_is_the_same(self) -> None:
        for path in self.tracked_markdown():
            with self.subTest(path=path.relative_to(REPO).as_posix()):
                text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
                before, after = render(text), render(reflow(text))
                if before != after:
                    self.fail(first_difference(before, after))

    @unittest.skipUnless(HAVE_CMARKGFM, "cmarkgfm is not installed")
    def test_github_html_is_the_same(self) -> None:
        for path in self.tracked_markdown():
            with self.subTest(path=path.relative_to(REPO).as_posix()):
                text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
                before, after = github_render(text), github_render(reflow(text))
                if before != after:
                    self.fail(first_difference(before, after))


# Lines for the documents of RandomDocumentTests. Each line starts, continues,
# or ends a kind of block. The last lines put a block marker at a wrap point.
WORDS = "word " * 9
PIECES = [
    "",
    "",
    "plain text line " + WORDS,
    "another line with `code span here` and [a link](<a b.md>) " + WORDS,
    "Key: value",
    "Note: " + WORDS + WORDS,
    "- item " + WORDS + WORDS,
    "- [ ] task " + WORDS,
    "* star item",
    "1. first " + WORDS + WORDS,
    "2) second",
    "  - nested " + WORDS + WORDS,
    "    - deep " + WORDS,
    "   continued " + WORDS + WORDS,
    "    indented four " + WORDS,
    "      indented six",
    "> quote " + WORDS + WORDS,
    " > quote one space",
    "> [!NOTE]",
    ">",
    "  > quote in item " + WORDS,
    "# Heading " + WORDS + WORDS,
    "Setext",
    "===",
    "---",
    "--",
    "***",
    "```",
    "```sh",
    "    ```",
    "~~~",
    "| a | b |",
    "|---|---|",
    "| 1 | 2 | ",
    "a | b",
    "--- | ---",
    "<div>",
    "</div>",
    "<!-- comment -->",
    "<b>bold</b> start " + WORDS,
    "$$",
    "[ref]: https://example.com",
    "text with trailing break  ",
    "text with backslash\\",
    "5 - 3 and a + b and x > y " + WORDS + WORDS,
    "see 1. and 2. then # and <dir> " + WORDS + WORDS,
    FILL + " - end",
    FILL + " > end",
    FILL + " 1. end",
    FILL + " # end",
    FILL + " <div> end",
    FILL + " | end",
    FILL + " === end",
    FILL + " -- " + "x" * 79,
    "- | -",
]


@unittest.skipUnless(RENDERERS, "neither markdown-it-py nor cmarkgfm is installed")
class RandomDocumentTests(unittest.TestCase):
    """Reflow documents of random lines. Most of them are not sensible Markdown.

    The test finds a case where the script and markdown-it-py or cmark-gfm read
    the lines in different ways, for example a code block that the script takes
    for prose. The random numbers have a fixed seed, so each run uses the
    same documents.
    """

    def test_random_documents_keep_their_rendering(self) -> None:
        numbers = random.Random(20261128)
        for _ in range(3000):
            document = "\n".join(numbers.choice(PIECES) for _ in range(numbers.randint(2, 7)))
            result = reflow(document)
            if reflow(result) != result:
                self.fail(f"a second run changed the text of {document!r}")
            for function in RENDERERS:
                before, after = function(document), function(result)
                if before != after:
                    self.fail(f"{function.__name__}: {document!r}\n{first_difference(before, after)}")


if __name__ == "__main__":
    unittest.main()
