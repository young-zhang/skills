# /// script
# requires-python = ">=3.9"
# dependencies = ["markdown-it-py"]
# ///
"""Tests for skills/reflow/scripts/reflow.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/reflow/test_reflow.py

uv reads the inline metadata above and installs markdown-it-py. The corpus
test uses it to compare the rendered HTML of every tracked Markdown file
before and after a reflow. With plain Python
(`python3 tests/reflow/test_reflow.py`) that comparison is skipped when
markdown-it-py is not installed. The tests that need Git are skipped when
`git` is not on the PATH.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "reflow" / "scripts"))

import reflow as script
from reflow import reflow

try:
    from markdown_it import MarkdownIt

    HAVE_MARKDOWN_IT = True
except ImportError:  # plain Python without the test dependency
    HAVE_MARKDOWN_IT = False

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

    def test_wrapped_line_never_starts_a_block(self) -> None:
        for marker in ("-", "+", "*", ">", "1.", "2)", "#", "<dir>", "|", "```", "$$", ":"):
            with self.subTest(marker=marker):
                text = FILL + " " + marker + " rest of the sentence goes on for a while."
                lines = reflow(text).split("\n")
                self.assertEqual(words(" ".join(lines)), words(text))
                self.assertEqual(lines[0], FILL_PULLED)
                self.assertTrue(lines[1].startswith("bbbb " + marker + " rest"))

    def test_wrapped_line_never_starts_with_a_key_value_pair(self) -> None:
        text = FILL + " Example: the thing goes on and on for a while here."
        lines = reflow(text).split("\n")
        self.assertEqual(lines[0], FILL_PULLED)
        self.assertTrue(lines[1].startswith("bbbb Example: the"))

    def test_wrap_does_not_leave_dashes_alone_on_a_line(self) -> None:
        text = FILL + " -- " + "x" * 79
        lines = reflow(text).split("\n")
        self.assertEqual(lines, [FILL_PULLED, "bbbb --", "x" * 79])

    def test_code_span_with_spaces_stays_on_one_line(self) -> None:
        span = "`git log -1 <ref> -- <dir>`"
        text = "aaaa " * 13 + span + " and the rest of the sentence."
        result = reflow(text)
        self.assertIn(span, result)
        self.assertEqual(words(result), words(text))

    def test_wikilink_with_spaces_stays_on_one_line(self) -> None:
        link = "[[Some Page Name With Spaces|alias text]]"
        result = reflow("aaaa " * 12 + "see " + link + " for details.")
        self.assertIn(link, result)

    def test_non_ascii_spaces_are_kept(self) -> None:
        self.assertEqual(reflow("one" + NBSP + "two\nthree"), "one" + NBSP + "two three")
        pair = "a" + IDEOGRAPHIC_SPACE + "b"
        self.assertIn(pair, reflow(pair + " " + LONG))

    def test_leading_non_breaking_space_is_not_repeated(self) -> None:
        self.assertEqual(reflow(NBSP + "alpha beta"), NBSP + "alpha beta")
        result = reflow(NBSP + LONG)
        self.assertEqual(result.count(NBSP), 1)
        self.assertEqual(reflow(result), result)

    def test_wide_gap_is_narrowed_when_the_word_then_fits(self) -> None:
        # 78 columns, two spaces, one character: 81 columns with the gap, 80 with one space.
        result = reflow("aaaa " * 15 + "bb.  X")
        self.assertEqual(result, "aaaa " * 15 + "bb. X")
        self.assertEqual(reflow(result), result)

    def test_link_destination_in_angle_brackets_stays_on_one_line(self) -> None:
        link = "[doc](<my long file name.md>)"
        result = reflow("aaaa " * 12 + "see " + link + " for details.")
        self.assertIn(link, result)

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

    def test_github_alert_marker_stays_on_its_own_line(self) -> None:
        lines = reflow("> [!NOTE]\n> " + LONG).split("\n")
        row = "> " + " ".join(["word"] * 15)
        self.assertEqual(lines, ["> [!NOTE]", row, row])

    def test_obsidian_callout_title_is_not_merged_with_the_body(self) -> None:
        self.assert_unchanged("> [!tip]- Title here\n> Body of the callout.")

    def test_backtick_line_indented_four_columns_does_not_close_a_fence(self) -> None:
        self.assert_unchanged("```\ncode\n    ```\nmore code " + LONG + "\n```\n\nafter")

    def test_quote_lines_with_indents_up_to_three_columns_are_one_quote(self) -> None:
        # The fence inside the quote must stay a fence: its lines are not prose.
        self.assertEqual(reflow("> ~~~\n > a\n > b\n > ~~~"), "> ~~~\n> a\n> b\n> ~~~")

    def test_quote_lines_with_different_indents_stay_separate(self) -> None:
        self.assert_unchanged("- item\n  > quoted line\n> top level quote")

    def test_tag_name_that_starts_with_pre_does_not_stop_the_reflow(self) -> None:
        self.assertEqual(reflow("<pretty> x\n\n" + LONG), "<pretty> x\n\n" + WRAPPED)

    def test_hard_break_inside_a_quote_survives(self) -> None:
        self.assert_unchanged("> line one  \n> line two")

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
        ):
            with self.subTest(text=text[:8]):
                self.assert_unchanged(text)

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
            "| left        | right | center |\n|:------------|------:|:------:|\n| longer text |     1 |   x    |",
        )
        self.assertEqual(reflow(result), result)

    def test_escaped_pipe_stays_inside_its_cell(self) -> None:
        self.assertIn(r"| a\|b | value |", reflow("| A | B |\n| --- | --- |\n| a\\|b | value |"))

    def test_table_without_leading_pipes_is_aligned(self) -> None:
        self.assertEqual(
            reflow("a | b\n--- | ---\n1 | 2"),
            "| a   | b   |\n|-----|-----|\n| 1   | 2   |",
        )

    def test_table_in_a_list_item_keeps_its_indent(self) -> None:
        self.assertEqual(
            reflow("- item\n\n  | a | b |\n  |---|---|\n  | longer | 2 |"),
            "- item\n\n  | a      | b   |\n  |--------|-----|\n  | longer | 2   |",
        )

    def test_wide_characters_are_padded_by_display_width(self) -> None:
        text = f"| {CJK_NAME} | desc |\n| --- | --- |\n| {CJK_HELLO} | x |\n| ab | y |"
        self.assertEqual(
            reflow(text),
            f"| {CJK_NAME}     | desc |\n|----------|------|\n| {CJK_HELLO} | x    |\n| ab       | y    |",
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

    def test_table_max_width_leaves_a_wide_table_compact(self) -> None:
        text = "|a|b|\n|-|:-:|\n|" + "x" * 30 + "|2|"
        compact = "| a | b |\n|---|:-:|\n| " + "x" * 30 + " | 2 |"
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

    def run_cli(self, *argv: str, stdin: bytes = b"") -> tuple[int, bytes, str]:
        """Run the command line. Return the exit code, stdout, and stderr."""
        out, err = io.BytesIO(), io.StringIO()
        saved = sys.stdin, sys.stdout
        sys.stdin = types.SimpleNamespace(buffer=io.BytesIO(stdin))
        sys.stdout = types.SimpleNamespace(buffer=out)
        try:
            with contextlib.redirect_stderr(err):
                code = script.main(list(argv))
        finally:
            sys.stdin, sys.stdout = saved
        return code, out.getvalue(), err.getvalue()


class CliTests(CliCase):
    def test_file_is_reflowed_in_place(self) -> None:
        self.write(LONG + "\n")
        code, _, err = self.run_cli(str(self.path))
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), WRAPPED + "\n")
        self.assertIn("reflowed:", err)

    def test_check_reports_a_change_and_writes_nothing(self) -> None:
        self.write(LONG + "\n")
        code, _, err = self.run_cli("--check", str(self.path))
        self.assertEqual(code, 1)
        self.assertEqual(self.read(), LONG + "\n")
        self.assertIn("would reflow:", err)

    def test_check_passes_on_a_formatted_file(self) -> None:
        self.write(WRAPPED + "\n")
        self.assertEqual(self.run_cli("--check", str(self.path))[0], 0)

    def test_dash_reads_stdin_and_writes_stdout(self) -> None:
        code, out, _ = self.run_cli("-", stdin=(LONG + "\n").encode("utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(out, (WRAPPED + "\n").encode("utf-8"))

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
        code, _, err = self.run_cli(str(self.path))
        self.assertEqual(code, 2)
        self.assertIn("reflow:", err)

    def test_missing_file_gives_exit_code_2(self) -> None:
        code, _, err = self.run_cli(str(self.root / "absent.md"))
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
    def git(self, *args: str) -> None:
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
            check=True,
            capture_output=True,
        )

    def commit(self, text: str) -> None:
        self.write(text)
        self.git("init", "-q")
        self.git("add", "--", self.path.name)
        self.git("commit", "-q", "-m", "base")

    def test_changed_reflows_only_the_blocks_that_differ_from_head(self) -> None:
        self.commit(LONG + "\n\n" + LONG + "\n\n|a|b|\n|-|-|\n|1|2|\n")
        self.write(LONG + "\n\n" + LONG + " word\n\n|a|b|\n|-|-|\n|1|2|\n")
        code, _, _ = self.run_cli("--changed", str(self.path))
        self.assertEqual(code, 0)
        expected = " ".join(["word"] * 16) + "\n" + " ".join(["word"] * 15)
        self.assertEqual(self.read(), LONG + "\n\n" + expected + "\n\n|a|b|\n|-|-|\n|1|2|\n")

    def test_changed_reflows_a_paragraph_that_lost_a_line(self) -> None:
        self.commit("alpha\nbeta\ngamma\n\nuno\ndos\ntres\n")
        self.write("alpha\ngamma\n\nuno\ndos\ntres\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), "alpha gamma\n\nuno\ndos\ntres\n")

    def test_changed_leaves_a_committed_file_alone(self) -> None:
        self.commit(LONG + "\n")
        self.run_cli("--changed", str(self.path))
        self.assertEqual(self.read(), LONG + "\n")

    def test_changed_reflows_all_of_an_untracked_file(self) -> None:
        self.commit(LONG + "\n")
        other = self.root / "new.md"
        other.write_bytes((LONG + "\n").encode("utf-8"))
        self.run_cli("--changed", str(other))
        self.assertEqual(other.read_bytes().decode("utf-8"), WRAPPED + "\n")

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
            code, _, err = self.run_cli("--changed", str(target))
            self.assertEqual(code, 2)
            self.assertIn("Git", err)
            self.assertEqual(target.read_bytes().decode("utf-8"), LONG + "\n")


FRONTMATTER = re.compile(r"\A(---|\+\+\+)\n.*?\n\1\n", re.S)


def render(text: str) -> str:
    """Render to HTML and remove differences that a reflow is allowed to make.

    Outside code blocks, a run of spaces, tabs, and line breaks counts as one
    space. The text of a code block is compared exactly.
    """
    body = FRONTMATTER.sub("", text, count=1)
    html = MarkdownIt("commonmark").enable("table").enable("strikethrough").render(body)
    parts = re.split(r"(<pre>.*?</pre>)", html, flags=re.S)
    parts[0::2] = [re.sub(r"[ \t\n]+", " ", part).replace("> <", "><") for part in parts[0::2]]
    return "".join(parts).strip()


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


if __name__ == "__main__":
    unittest.main()
