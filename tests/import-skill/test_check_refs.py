"""Tests for .agents/skills/import-skill/scripts/check_refs.py.

The tests use made-up skills in a temporary directory and a temporary Git
repository as the upstream. They use no network. The last test checks the
records of the skills in this repository, with no upstream repository.

Run from the repository root:

    make test

or, without Make:

    uv run tests/import-skill/test_check_refs.py
"""

from __future__ import annotations

import contextlib
import doctest
import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / ".agents" / "skills" / "import-skill" / "scripts"))

import check_refs

URL = "https://example.com/owner/project"
KEY = "UPSTREAM_OWNER_PROJECT"

# The upstream repository. `first` is copied, and `renamed` is copied with
# another name.
UPSTREAM = {
    "plugin/skills/first/SKILL.md": "First.\n",
    "plugin/skills/first/references/guide.md": "Guide.\n",
    "plugin/skills/renamed/SKILL.md": "Renamed.\n",
    "plugin/skills/absent/SKILL.md": "Absent.\n",
    "plugin/skills/absent-helper/SKILL.md": "Use the first skill.\n",
    "plugin/skills/rule-check-each-result/SKILL.md": "Rule.\n",
    "plugin/skills/other-check-first-thing/SKILL.md": "The end is the name of another skill.\n",
    "plugin/skills/check-first-thing/SKILL.md": "Check.\n",
    "plugin/skills/twice/SKILL.md": "Closest copy.\n",
    "other/skills/twice/SKILL.md": "Other copy.\n",
    "plugin/agents/reviewer-one.md": "Agent.\n",
    "plugin/agents/README.md": "About the agents.\n",
    "plugin/commands/stop.md": "Command.\n",
    "plugin/hooks/save-state.sh": "exit 0\n",
    "docs/\u6307\u5357.md": "Name with other letters.\n",
    "SKILL.md": "Use `absent`. Read docs/more.md, `more.md`, and [all](./).\n",
    "docs/more.md": "More.\n",
    "docs/crlf.md": "More.\r\n",
    "tie/one/same/SKILL.md": "Same.\n",
    "tie/two/same/SKILL.md": "Same.\n",
    "tie/above/SKILL.md": "See [a](../), [b](../../), and [c](./).\n",
    "tie/user/SKILL.md": "Use the `same` skill, `new-name`, and references/link.md.\n",
    "plugin/skills/new-name/SKILL.md": "Not the copy with this name.\n",
}


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())


def git(repo: Path, *args: str) -> str:
    identity = [
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.autocrlf=false",
    ]
    result = subprocess.run(["git", "-C", str(repo), *identity, *args], capture_output=True, check=True)
    return result.stdout.decode().strip()


class CheckRefsTest(unittest.TestCase):
    upstream_directory: tempfile.TemporaryDirectory[str]
    upstream: Path
    commit: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.upstream_directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.upstream_directory.cleanup)
        cls.upstream = Path(cls.upstream_directory.name)
        write(cls.upstream, UPSTREAM)
        git(cls.upstream, "init", "--quiet")
        git(cls.upstream, "add", ".")
        link = subprocess.run(
            ["git", "-C", str(cls.upstream), "hash-object", "-w", "--stdin"], input=b"none.md", capture_output=True
        )
        entry = f"120000,{link.stdout.decode().strip()},tie/user/references/link.md"
        git(cls.upstream, "update-index", "--add", "--cacheinfo", entry)
        git(cls.upstream, "commit", "--quiet", "-m", "Add the files")
        cls.commit = git(cls.upstream, "rev-parse", "HEAD")

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        write(self.root, {".env": f"SECRET=value\n{KEY}={self.upstream.as_posix()}\n", ".gitignore": "*.log\n"})
        # These files are an empty Git repository. `git init` for each test is slow on Windows.
        write(self.root, {".git/HEAD": "ref: refs/heads/main\n", ".git/objects/README": "", ".git/refs/README": ""})
        self.add_copy("group/first", "plugin/skills/first/SKILL.md", {"references/guide.md": "Guide.\n"})
        self.add_copy("group/new-name", "plugin/skills/renamed")

    def add_copy(self, name: str, source: str, files: dict[str, str] | None = None, url: str = URL) -> None:
        self.write_record(name, source, url=url)
        write(self.root / "skills" / name, {"SKILL.md": "Text.\n", "LICENSE": "See `absent`.\n", **(files or {})})

    def write_record(self, name: str, source: str, more: str = "", url: str = URL, commit: str = "") -> None:
        text = (
            f"# Upstream\n\n- Repository: <{url}>\n- Source path: `{source}`\n"
            f"- Commit: `{commit or self.commit}` (2026-01-01)\n- Checkout key: `{KEY}`. Set it in `.env`.\n\n{more}"
        )
        write(self.root / "skills" / name, {"UPSTREAM.md": text})

    def run_script(self, *args: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = check_refs.main(list(args), root=self.root)
        return code, output.getvalue()

    def references(self, text: str, file: str = "SKILL.md") -> list[tuple[str, str]]:
        """Return the kind and the text of each reference that the script finds in one file of the skill `first`."""
        write(self.root / "skills/group/first", {file: text})
        _, output = self.run_script("skills/group/first")
        found = []
        for line in output.splitlines():
            if line.startswith("  NEW"):
                found.append((line.split()[1], line.split("`")[1]))
        return found

    # Names

    def test_finds_a_missing_skill_in_each_marked_form(self) -> None:
        for text in ("Run `absent`.", "Run **absent**.", "Run the absent skill.", "Run /absent now."):
            with self.subTest(text):
                self.assertEqual(self.references(text), [("skill", "absent")])

    def test_ignores_an_ordinary_word(self) -> None:
        self.assertEqual(self.references("The file is absent. Do not stop. Use `stop` and a/absent/b."), [])

    def test_finds_a_name_with_hyphens_as_a_plain_word(self) -> None:
        self.assertEqual(
            self.references("Ask reviewer-one, then absent-helper."),
            [("agent", "reviewer-one"), ("skill", "absent-helper")],
        )

    def test_finds_a_name_next_to_chinese_text(self) -> None:
        self.assertEqual(self.references("\u4f7f\u7528absent-helper\u5b8c\u6210"), [("skill", "absent-helper")])

    def test_finds_a_marked_name_without_its_first_part(self) -> None:
        self.assertEqual(self.references("Per the **check-each-result** rule."), [("skill", "rule-check-each-result")])
        self.assertEqual(self.references("You must check-each-result here."), [])
        self.add_copy("group/check-first-thing", "plugin/skills/check-first-thing/SKILL.md")
        self.assertEqual(self.references("Use `check-first-thing`."), [])

    def test_the_exact_name_of_a_missing_skill_comes_first(self) -> None:
        self.assertEqual(self.references("Use `check-first-thing`."), [("skill", "check-first-thing")])
        self.add_copy("group/check-each-result", "plugin/skills/renamed", url="https://example.com/owner/other")
        self.assertEqual(self.references("Use `check-each-result`."), [])

    def test_finds_a_command_only_after_a_slash(self) -> None:
        for text in ("Run /stop to end.", "Run /stop.", "(/stop)"):
            with self.subTest(text):
                self.assertEqual(self.references(text), [("command", "stop")])
        self.assertEqual(self.references("Read /stop.md, /stop/a, </stop>, and </svg:rect>."), [])

    def test_ignores_the_skill_itself_and_present_skills(self) -> None:
        self.assertEqual(self.references("Use `first`, `new-name`, and the new-name skill."), [])

    def test_reports_the_local_name_of_a_renamed_skill(self) -> None:
        write(self.root / "skills/group/first", {"SKILL.md": "Use the `renamed` skill.\n"})
        _, output = self.run_script("skills/group/first")
        self.assertIn("`renamed` in `SKILL.md` (1): line 1; here: new-name", output)

    def test_reports_the_upstream_name_of_a_renamed_skill_in_the_skill_itself(self) -> None:
        write(self.root / "skills/group/new-name", {"SKILL.md": "Run /renamed or /new-name.\n"})
        _, output = self.run_script("skills/group/new-name")
        self.assertIn("`renamed` in `SKILL.md` (1): line 1; here: new-name", output)
        self.assertIn(" 1 references", output)

    def test_a_copy_from_another_repository_does_not_count(self) -> None:
        self.add_copy("group/absent", "plugin/skills/absent/SKILL.md", url="https://example.com/owner/fork")
        self.assertEqual(self.references("Use the `absent` skill."), [("skill", "absent")])

    def test_uses_the_closest_upstream_skill_of_a_name(self) -> None:
        self.add_copy("group/twice", "other/skills/twice/SKILL.md")
        self.assertEqual(self.references("Use `twice`."), [("skill", "twice")])
        self.write_record("group/twice", "plugin/skills/twice/SKILL.md")
        self.assertEqual(self.references("Use `twice`."), [])

    def test_checks_the_prefix_and_the_name_of_a_command(self) -> None:
        text = "Run /project:first, `/project:unknown`, /yz:first, and /yz:unknown."
        self.assertEqual(
            self.references(text),
            [("command", "/project:first"), ("command", "/project:unknown"), ("command", "/yz:unknown")],
        )

    # Other kinds

    def test_finds_a_skill_of_another_plugin(self) -> None:
        self.assertEqual(self.references("Use `other:some-skill`."), [("plugin", "other:some-skill")])
        self.assertEqual(self.references("Use `project:first`."), [("plugin", "project:first")])

    def test_ignores_key_and_value_text(self) -> None:
        text = "Use `tag:prod-app`, `yz:new-name`, `yz:first`, `width:full`, and `http://host:some-port`."
        self.assertEqual(self.references(text), [])
        text = "Use `yz:some-skill` and `yz:unknown`."
        self.assertEqual(self.references(text), [("plugin", "yz:some-skill"), ("plugin", "yz:unknown")])

    def test_finds_hooks_and_text_for_other_harnesses(self) -> None:
        text = (
            "The PreCompact hook reads ~/.cursor/rules/a.mdc and .cursor/b.md for `generalPurpose`, `readonly: true`."
        )
        self.assertEqual(
            self.references(text),
            [
                ("harness", ".cursor/b.md"),
                ("harness", "generalPurpose"),
                ("harness", "readonly: true"),
                ("harness", "~/.cursor/rules/a.mdc"),
                ("hook", "PreCompact"),
            ],
        )

    # Paths

    def test_resolves_paths(self) -> None:
        good = "`references/guide.md`, `guide.md`, ./references/guide.md, [a](references/guide.md#part), references/"
        self.assertEqual(self.references(good + ", ../new-name/SKILL.md, new-name/SKILL.md"), [])
        self.assertEqual(self.references("See SKILL.md, ../SKILL.md, and guide.md.", "references/b.md"), [])

    def test_finds_paths_that_do_not_resolve(self) -> None:
        for path in (
            "references/none.md",
            "references/FAQ.md",
            "../new-name/none.md",
            "../none/SKILL.md",
            "skills/group/first/references/guide.md",
            "skills/first/SKILL.md",
            "hooks/save-state.sh",
            "**/project/skills/first/references/guide.md",
        ):
            with self.subTest(path):
                self.assertEqual(self.references(f"Read `{path}` first."), [("file", path)])

    def test_finds_a_link_that_does_not_resolve(self) -> None:
        for path in ("FORMAT.md", "../new-name/none.md"):
            for link in (
                f"See [the format]({path}).",
                f'See [a]({path}#part "Title").',
                f"[a]: {path}",
                f"See [a]( {path} ).",
                f"See [a](<{path}#part>).",
            ):
                with self.subTest(link):
                    self.assertEqual(self.references(link), [("file", path)])
        self.assertEqual(self.references("See [a](https://example.com/a.md), [b](#part), and [c](<url>)."), [])
        self.assertEqual(self.references("[a]: references/guide.md\n[b]: https://example.com/a.md\n"), [])

    def test_a_link_must_resolve_from_its_file(self) -> None:
        for link, file in (("[a](new-name/SKILL.md)", "SKILL.md"), ("[a](references/guide.md)", "references/b.md")):
            with self.subTest(link):
                self.assertEqual(self.references(link, file), [("file", link[4:-1])])
                write(self.root / "skills/group/first", {file: "Text.\n"})
        self.assertEqual(self.references("[a](guide.md), [b](../SKILL.md), and [c](./)", "references/b.md"), [])

    def test_a_file_that_git_ignores_is_not_packaged(self) -> None:
        write(self.root / "skills/group/first", {"assets/debug.log": "Text.\n", "assets/debug.txt": "Text.\n"})
        text = "See [a](assets/debug.log) and [b](assets/debug.txt)."
        self.assertEqual(self.references(text), [("file", "assets/debug.log")])

    def test_searches_a_script_with_a_name_like_a_license(self) -> None:
        self.assertEqual(self.references("Use `absent`.\n", "LICENSE.txt"), [])
        self.assertEqual(self.references("# Use `absent`.\n", "scripts/LICENSE-check.py"), [("skill", "absent")])

    def test_a_long_line_is_fast(self) -> None:
        start = time.monotonic()
        for text in (
            "a" * 50_000,
            "a-" * 25_000,
            "a/" * 25_000,
            "[" * 50_000,
            "`" * 50_000,
            "[a]: " + " " * 50_000 + "x",
        ):
            self.references(text)
        self.assertLess(time.monotonic() - start, 10)

    def test_finds_the_name_of_an_upstream_file(self) -> None:
        self.assertEqual(self.references("The `save-state.sh` script saves."), [("file", "save-state.sh")])

    def test_ignores_paths_in_the_project_of_the_user(self) -> None:
        text = "Write `PLAN.md`, `src/app.py`, `notes.md`, `package.json`, `scripts/NAME.py`, **/tests/a.py, and ~/.config/a.json."
        self.assertEqual(self.references(text), [])

    # Records

    def test_a_record_covers_one_reference_in_one_file(self) -> None:
        source = "plugin/skills/first"
        write(self.root / "skills/group/first", {"SKILL.md": "Use `absent`.\n\nUse `absent`.\n"})
        record = "## Missing references\n\n- `absent` in\n  `SKILL.md` (2): only a mention.\n\n## Other\n"
        self.write_record("group/first", source, record)
        self.assertEqual(self.run_script()[0], 0)

        write(self.root / "skills/group/first", {"references/guide.md": "Use `absent`.\n"})
        code, output = self.run_script()
        self.assertEqual(code, 1)
        self.assertIn("NEW      skill    `absent` in `references/guide.md` (1)", output)

    def test_a_reference_that_comes_back_is_new(self) -> None:
        changes = "## Changes\n\n- `SKILL.md`: removed the reference to `absent` in `SKILL.md` (1): not here.\n"
        self.write_record("group/first", "plugin/skills/first", changes)
        self.assertEqual(self.references("Use `absent`."), [("skill", "absent")])

    def test_reports_a_changed_count_and_a_stale_record(self) -> None:
        record = "## Missing references\n\n- `absent` in `SKILL.md` (1), `a.md` (1): a reason.\n- no form\n"
        self.write_record("group/first", "plugin/skills/first", record)
        write(self.root / "skills/group/first", {"SKILL.md": "Use `absent`.\nUse `absent`.\n"})
        code, output = self.run_script()
        self.assertEqual(code, 1)
        self.assertIn("CHANGED  skill    `absent` in `SKILL.md` (2): line 1, 2; recorded: 1", output)
        self.assertIn("STALE    record   `absent` in `a.md`", output)
        self.assertIn("cannot read this item: - no form", output)

    # Checkouts and arguments

    def test_a_missing_checkout_or_commit_is_an_error_for_that_skill_only(self) -> None:
        record = "## Missing references\n\n- `absent` in `SKILL.md` (1): a reason.\n"
        self.write_record("group/first", "plugin/skills/first", record, commit="0" * 40)
        write(self.root / "skills/group/first", {"SKILL.md": "Use `absent`. Read `references/none.md`.\n"})
        write(self.root / "skills/group/new-name", {"SKILL.md": "Use `absent`.\n"})
        code, output = self.run_script()
        self.assertEqual(code, 3)
        self.assertIn("`references/none.md`", output)
        self.assertIn("ERROR    git ls-tree failed", output)
        self.assertIn("NEW      skill    `absent`", output)
        self.assertNotIn("STALE", output)

        (self.root / ".env").unlink()
        code, output = self.run_script("skills/group/new-name")
        self.assertEqual(code, 3)
        self.assertIn(f"set {KEY} in .env, or use --checkout", output)
        code, _ = self.run_script("--checkout", f"{KEY}={self.upstream}", "skills/group/new-name")
        self.assertEqual(code, 1)

    def test_a_reference_only_copy_checks_its_reference_files(self) -> None:
        record = (
            f"# Upstream\n\n- Repository: <{URL}>\n- Source kind: `reference-only`\n"
            f"- Commit: `{self.commit}` (2026-01-01)\n- Checkout key: `{KEY}`.\n\n"
            "## References\n\n- `references/guide.md` from `docs/more.md`\n"
        )
        write(
            self.root / "skills/group/ref-only",
            {"UPSTREAM.md": record, "SKILL.md": "Text.\n", "references/guide.md": "More.\n"},
        )
        self.assertEqual(self.run_script("skills/group/ref-only")[0], 0)
        write(self.root / "skills/group/ref-only", {"UPSTREAM.md": record.replace("docs/more.md", "docs/none.md")})
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("docs/none.md is not in the upstream repository at", output)

    def test_a_reference_only_copy_rejects_bad_references(self) -> None:
        record = (
            f"# Upstream\n\n- Repository: <{URL}>\n- Source kind: `reference-only`\n"
            f"- Commit: `{self.commit}` (2026-01-01)\n- Checkout key: `{KEY}`.\n\n"
            "## References\n\n- `references/guide.md` from `docs/more.md`\n"
        )
        write(
            self.root / "skills/group/ref-only",
            {"UPSTREAM.md": record, "SKILL.md": "Text.\n", "references/guide.md": "More.\n"},
        )
        self.assertEqual(self.run_script("skills/group/ref-only")[0], 0)
        # Wrong content.
        write(self.root / "skills/group/ref-only", {"references/guide.md": "Other.\n"})
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("does not match docs/more.md", output)
        write(self.root / "skills/group/ref-only", {"references/guide.md": "More.\n"})
        # Unlisted local file.
        write(self.root / "skills/group/ref-only", {"references/extra.md": "Extra.\n"})
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("not listed in `## References`", output)
        (self.root / "skills/group/ref-only/references/extra.md").unlink()
        # Duplicate local name.
        write(
            self.root / "skills/group/ref-only",
            {"UPSTREAM.md": record + "- `references/guide.md` from `docs/more.md`\n"},
        )
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("more than once", output)
        # Malformed line.
        write(self.root / "skills/group/ref-only", {"UPSTREAM.md": record + "- not a reference\n"})
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("malformed line", output)
        # CRLF in the upstream blob and CR in the local file both match LF.
        crlf_record = record.replace("docs/more.md", "docs/crlf.md")
        write(self.root / "skills/group/ref-only", {"UPSTREAM.md": crlf_record, "references/guide.md": "More.\n"})
        self.assertEqual(self.run_script("skills/group/ref-only")[0], 0)
        write(self.root / "skills/group/ref-only", {"references/guide.md": "More.\r"})
        self.assertEqual(self.run_script("skills/group/ref-only")[0], 0)
        # CRLF in the local file also matches LF in the upstream blob.
        write(self.root / "skills/group/ref-only", {"references/guide.md": "More.\r\n"})
        self.assertEqual(self.run_script("skills/group/ref-only")[0], 0)
        # A listed file that does not exist locally is an error.
        write(self.root / "skills/group/ref-only", {"UPSTREAM.md": record, "references/guide.md": "More.\n"})
        (self.root / "skills/group/ref-only/references/guide.md").unlink()
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("the copy has no references/guide.md", output)
        # A missing `## References` section is an error.
        write(self.root / "skills/group/ref-only", {"UPSTREAM.md": record.split("## References")[0]})
        code, output = self.run_script("skills/group/ref-only")
        self.assertEqual(code, 3)
        self.assertIn("## References", output)

    def test_a_copy_without_its_skill_file_or_source_is_an_error(self) -> None:
        self.write_record("group/first", "plugin/skills/none/SKILL.md")
        code, output = self.run_script("skills/group/first")
        self.assertEqual(code, 3)
        self.assertIn("plugin/skills/none has no SKILL.md at", output)
        (self.root / "skills/group/new-name/SKILL.md").unlink()
        code, output = self.run_script("skills/group/new-name")
        self.assertEqual(code, 3)
        self.assertIn("the copy has no SKILL.md", output)

    def test_a_copy_without_its_skill_file_does_not_count(self) -> None:
        self.add_copy("group/absent", "plugin/skills/absent")
        self.assertEqual(self.references("Use `absent`."), [])
        (self.root / "skills/group/absent/SKILL.md").unlink()
        self.assertEqual(self.references("Use `absent`."), [("skill", "absent")])

    def test_an_unknown_skill_directory_is_an_error(self) -> None:
        self.assertEqual(self.run_script("skills/group/none")[0], 2)
        self.assertEqual(self.run_script("skills/group/first")[0], 0)

    def test_the_arguments_that_go_together(self) -> None:
        for args in (["--repo", "a"], ["--repo", "a", "--url", "b", "--ref", "c"], ["--checkout", "KEY"]):
            with self.subTest(args), self.assertRaises(SystemExit) as raised:
                self.run_script(*args)
            self.assertEqual(raised.exception.code, 2)

    # Skills in the upstream repository

    def run_upstream(self, *directories: str) -> tuple[int, str]:
        return self.run_script("--repo", str(self.upstream), "--url", URL, "--ref", "HEAD", *directories)

    def test_checks_skills_before_an_import(self) -> None:
        self.assertEqual(self.run_upstream("plugin/skills/absent-helper")[0], 0)
        code, output = self.run_script(
            "--repo",
            str(self.upstream),
            "--url",
            "https://example.com/x",
            "--ref",
            "HEAD",
            "plugin/skills/absent-helper",
        )
        self.assertEqual(code, 1)
        self.assertIn("`first` in `SKILL.md` (1): line 1; upstream: plugin/skills/first", output)

    def test_upstream_skills_in_one_call_count_as_present(self) -> None:
        arguments = ["--repo", str(self.upstream), "--url", "https://example.com/x", "--ref", self.commit]
        code, _ = self.run_script(*arguments, "plugin/skills/absent-helper/SKILL.md", "plugin/skills/first")
        self.assertEqual(code, 0)

    def test_upstream_names_and_links_before_an_import(self) -> None:
        self.add_copy("group/same", "tie/one/same/SKILL.md")
        code, output = self.run_upstream("tie/user")
        self.assertEqual(code, 1)
        self.assertIn("`same` in `SKILL.md` (1): line 1; here: same; upstream: tie/one/same, tie/two/same", output)
        self.assertIn("`new-name` in `SKILL.md` (1): line 1; upstream: plugin/skills/new-name", output)
        self.assertIn("`references/link.md`", output)

    def test_a_directory_above_the_skill_is_not_reachable_before_an_import(self) -> None:
        _, output = self.run_upstream("tie/above")
        for path in ("../", "../../"):
            self.assertIn(f"`{path}` in `SKILL.md` (1): line 1", output)
        self.assertNotIn("`./`", output)

    def test_a_skill_at_the_root_of_the_upstream_repository(self) -> None:
        for directory in (".", "SKILL.md"):
            with self.subTest(directory):
                code, output = self.run_upstream(directory)
                self.assertEqual(code, 1)
                self.assertIn("`absent` in `SKILL.md` (1): line 1", output)
                self.assertNotIn("more.md", output)
                self.assertNotIn("`./`", output)
        self.add_copy("group/root", "SKILL.md", {"docs/more.md": "More.\n"})
        self.assertEqual(self.run_script("skills/group/root")[0], 0)

    def test_the_output_has_no_control_characters(self) -> None:
        reference = check_refs.Reference("file", "a\n  ERROR    b\x1b[0m", "SKILL.md", [1])
        result = check_refs.Checked("skills/a/b", check_refs.compare([reference], "", complete=True), 1, "")
        with mock.patch.object(check_refs, "run_upstream", return_value=[result]):
            _, output = self.run_script("--repo", "a", "--url", "b", "--ref", "c", "d")
        self.assertIn("`a?  ERROR    b?[0m`", output)

    def test_an_unknown_upstream_directory_or_ref_is_an_error(self) -> None:
        self.assertEqual(self.run_upstream("plugin/skills/none")[0], 3)
        code, _ = self.run_script("--repo", str(self.upstream), "--url", URL, "--ref", "none", "plugin/skills/first")
        self.assertEqual(code, 3)


class RepositoryTest(unittest.TestCase):
    def test_each_record_of_this_repository_has_the_right_form(self) -> None:
        for copy in check_refs.read_copies(REPO):
            with self.subTest(copy.directory):
                self.assertEqual(check_refs.read_records(copy.record)[1], [])
                self.assertTrue(copy.url and copy.commit and copy.key)
                if copy.kind == "reference-only":
                    self.assertTrue(copy.references)
                    self.assertFalse(copy.references_malformed)
                    self.assertEqual(len({local for local, _ in copy.references}), len(copy.references))
                else:
                    self.assertTrue(copy.source)


def load_tests(loader: unittest.TestLoader, tests: unittest.TestSuite, pattern: str | None) -> unittest.TestSuite:
    tests.addTests(doctest.DocTestSuite(check_refs))
    return tests


if __name__ == "__main__":
    unittest.main()
