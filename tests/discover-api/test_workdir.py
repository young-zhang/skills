"""Tests for skills/utilities/discover-api/scripts/workdir.py.

Run from the repository root:

    make test

or, without Make:

    uv run tests/discover-api/test_workdir.py
"""

from __future__ import annotations

import contextlib
import doctest
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "utilities" / "discover-api" / "scripts"))

import workdir


class WorkdirTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.assets = self.root / "skill-assets"
        self.assets.mkdir()
        (self.assets / "capture-hook.js").write_text("// hook\n", encoding="utf-8")
        patch = mock.patch.object(workdir, "ASSETS", self.assets)
        patch.start()
        self.addCleanup(patch.stop)

    def test_doctests(self) -> None:
        self.assertEqual(doctest.testmod(workdir).failed, 0)

    def test_start_creates_the_directory(self) -> None:
        folder = workdir.start(self.root)
        self.assertEqual(folder, self.root / ".discover-api")
        self.assertTrue(workdir.is_run_dir(folder))
        self.assertEqual((folder / ".gitignore").read_text(encoding="utf-8"), "*\n")
        self.assertEqual((folder / "assets" / "capture-hook.js").read_text(encoding="utf-8"), "// hook\n")
        # The loader has the absolute path of the copy of the hook, with "/" on each system.
        loader = (folder / "assets" / "install-hook.js").read_text(encoding="utf-8")
        hook = (folder / "assets" / "capture-hook.js").as_posix()
        self.assertIn("await page.addInitScript({ path: " + json.dumps(hook) + " });", loader)
        self.assertNotIn("\\", hook)

    def test_start_twice_deletes_the_files_of_the_earlier_run(self) -> None:
        folder = workdir.start(self.root)
        (folder / "request.json").write_text("{}", encoding="utf-8")
        workdir.start(self.root)
        self.assertFalse((folder / "request.json").exists())
        self.assertTrue(workdir.is_run_dir(folder))

    def test_start_keeps_a_file_of_the_user(self) -> None:
        folder = workdir.start(self.root)
        (folder / "rows.json").write_text("{}", encoding="utf-8")
        (folder / "portal.har").write_text("{}", encoding="utf-8")
        with self.assertRaises(workdir.RefusalError):
            workdir.start(self.root)
        self.assertTrue((folder / "portal.har").is_file())
        self.assertTrue((folder / "rows.json").is_file())
        self.assertTrue(workdir.clean(self.root))
        self.assertFalse(folder.exists())

    @unittest.skipIf(os.name == "nt", "Windows has no permission bits for a directory")
    def test_only_the_user_can_read_the_directory(self) -> None:
        folder = workdir.start(self.root)
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)

    def test_a_marker_that_is_a_link_is_refused(self) -> None:
        theirs = self.root / ".discover-api"
        theirs.mkdir()
        target = self.root / "important.txt"
        target.write_text("keep", encoding="utf-8")
        try:
            (theirs / workdir.MARKER).symlink_to(target)
        except OSError:  # Windows without the right to create links
            self.skipTest("cannot create a link here")
        with self.assertRaises(ValueError):
            workdir.start(self.root)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_start_and_clean_refuse_a_directory_of_the_user(self) -> None:
        theirs = self.root / ".discover-api"
        theirs.mkdir()
        (theirs / "notes.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(ValueError):
            workdir.start(self.root)
        with self.assertRaises(ValueError):
            workdir.clean(self.root)
        self.assertEqual((theirs / "notes.txt").read_text(encoding="utf-8"), "keep")

    def test_clean_deletes_the_directory(self) -> None:
        self.assertFalse(workdir.clean(self.root))
        folder = workdir.start(self.root)
        (folder / "request.json").write_text("{}", encoding="utf-8")
        self.assertTrue(workdir.clean(self.root))
        self.assertFalse(folder.exists())

    def test_a_link_to_another_run_directory_is_refused(self) -> None:
        other = self.root / "other"
        other.mkdir()
        target = workdir.start(other)
        try:
            (self.root / ".discover-api").symlink_to(target, target_is_directory=True)
        except OSError:  # Windows without the right to create links
            self.skipTest("cannot create a directory link here")
        with self.assertRaises(ValueError):
            workdir.clean(self.root)
        self.assertTrue(target.is_dir())

    def test_the_note_for_windows(self) -> None:
        self.assertTrue(workdir.only_user_can_read("darwin", (3, 9, 0)))
        self.assertFalse(workdir.only_user_can_read("win32", (3, 9, 19)))
        self.assertTrue(workdir.only_user_can_read("win32", (3, 11, 10)))
        self.assertFalse(workdir.only_user_can_read("win32", (3, 12, 3)))
        self.assertTrue(workdir.only_user_can_read("win32", (3, 14, 0)))

    def test_run_file(self) -> None:
        folder = workdir.start(self.root)
        self.assertEqual(workdir.run_file(folder / "request.json"), folder / "request.json")
        for outside in (self.root / "request.json", folder / "assets" / "request.json"):
            with self.assertRaises(ValueError):
                workdir.run_file(outside)

    def test_command_line(self) -> None:
        old = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(workdir.main(["start"]), 0)
            self.assertEqual(workdir.main(["clean"]), 0)
            self.assertEqual(workdir.main(["clean"]), 0)
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "run directory: .discover-api",
                "hook loader: .discover-api/assets/install-hook.js",
                "rows file: .discover-api/rows.json",
                "request file: .discover-api/request.json",
                "deleted .discover-api/",
                "no .discover-api/ here",
            ],
        )
        (self.root / ".discover-api").mkdir()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(workdir.main(["start"]), 2)
        self.assertIn("workdir.py did not create it", err.getvalue())

    def test_the_dir_option_puts_the_run_directory_in_another_directory(self) -> None:
        old = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old)
        parent = self.root / ".temp" / "run"
        folder = parent / ".discover-api"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(workdir.main(["clean", "--dir", ".temp/run"]), 0)
            self.assertFalse((self.root / ".temp").exists())  # clean creates nothing
            self.assertEqual(workdir.main(["start", "--dir", ".temp/run"]), 0)
            self.assertTrue(workdir.is_run_dir(folder))
            self.assertFalse((self.root / ".discover-api").exists())
            # The other scripts take a file of the nested run directory.
            self.assertEqual(workdir.run_file(Path(".temp/run/.discover-api/request.json")), folder / "request.json")
            (parent / "keep.txt").write_text("keep", encoding="utf-8")
            self.assertEqual(workdir.main(["clean", "--dir", ".temp/run"]), 0)
        self.assertFalse(folder.exists())
        self.assertEqual((parent / "keep.txt").read_text(encoding="utf-8"), "keep")  # only the run directory goes
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "no .temp/run/.discover-api/ here",
                "run directory: .temp/run/.discover-api",
                "hook loader: .temp/run/.discover-api/assets/install-hook.js",
                "rows file: .temp/run/.discover-api/rows.json",
                "request file: .temp/run/.discover-api/request.json",
                "deleted .temp/run/.discover-api/",
            ],
        )

    def test_the_dir_option_refuses_a_file_and_a_directory_of_the_user(self) -> None:
        (self.root / "file.txt").write_text("keep", encoding="utf-8")
        theirs = self.root / "theirs" / ".discover-api"
        theirs.mkdir(parents=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(workdir.main(["start", "--dir", str(self.root / "file.txt")]), 2)
            self.assertEqual(workdir.main(["start", "--dir", str(self.root / "theirs")]), 2)
            self.assertEqual(workdir.main(["clean", "--dir", str(self.root / "theirs")]), 2)
        self.assertIn("workdir: failed with", err.getvalue())
        self.assertEqual(err.getvalue().count("workdir.py did not create it"), 2)
        self.assertEqual((self.root / "file.txt").read_text(encoding="utf-8"), "keep")
        self.assertTrue(theirs.is_dir())


if __name__ == "__main__":
    unittest.main()
