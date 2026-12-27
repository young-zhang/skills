"""Tests for the read-only secondary CLI commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/coding/duel-consult/scripts"))

import consult


@patch("shutil.which", lambda name: name)
class ConsultTest(unittest.TestCase):
    def test_commands_and_cleanup(self) -> None:
        prompt = b"Review this diff: $(echo hello)\n"
        folders: list[Path] = []
        deadlines: list[float] = []
        # The first answer of OpenCode does not have the agent yet.
        checks = iter([lambda _: b'[{"id":"build","permissions":[]}]', lambda cwd: agents(cwd)])

        def run(args: list[str], cwd: Path, deadline: float) -> bytes:
            deadlines.append(deadline)
            if "debug" in args:
                return next(checks)(cwd)
            self.assertEqual((cwd / "prompt.txt").read_bytes(), prompt)
            self.assertNotIn(prompt.decode(), args)
            self.assertNotIn(cwd, folders)
            folders.append(cwd)
            result = b"answer"
            if args[0] == "agy":
                deny = json.loads(args[args.index("--settings") + 1])["permissions"]["deny"]
                self.assertTrue({"write_file(*)", "command(*)", "mcp(*)"}.issubset(deny))
            elif args[0] == "codex":
                self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
                self.assertEqual(args[args.index("--disable") + 1], "apps")
                self.assertIn('approval_policy="never"', args[args.index("exec") :])
                (cwd / args[args.index("-o") + 1]).write_bytes(result)
                result = b"progress"
            elif args[0] == "claude":
                self.assertIn("--safe-mode", args)
                self.assertEqual(args[args.index("--tools") + 1], "Read,Grep,Glob")
                self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
            elif args[0] == "copilot":
                tools = args[args.index("--available-tools") + 1 : args.index("--disallow-temp-dir")]
                self.assertEqual(tools, ["view", "grep", "glob"])
            elif args[0] == "opencode":
                self.assertNotIn("--auto", args)
                self.assertEqual(args[args.index("--agent") + 1], "yz-review")
                result = b'{"type":"text","part":{"text":"partial"}}\n{"type":"step_start"}\n{"type":"text","part":{"text":"answer"}}\n{"type":"step_finish","part":{"reason":"stop"}}'
            return result

        def agents(cwd: Path) -> bytes:
            config = json.loads((cwd / "opencode.json").read_text(encoding="utf8"))
            rules = config["agents"]["yz-review"]["permissions"]
            self.assertEqual(rules[0], {"action": "*", "resource": "*", "effect": "deny"})
            self.assertEqual([rule["action"] for rule in rules[1:]], ["read", "grep", "glob"])
            return json.dumps([{"id": "yz-review", "permissions": rules}]).encode()

        with patch("consult.run_cli", run):
            for name in consult.HARNESSES:
                self.assertEqual(consult.consult(name, prompt), b"answer")
                self.assertFalse(folders[-1].exists())
        # OpenCode is the last harness. Its permission check and its answer share one time limit.
        self.assertEqual(deadlines[-2], deadlines[-1])

    def test_invalid_opencode_answer(self) -> None:
        for output in (
            b"not JSON",
            b'{"type":"error"}',
            b'{"type":"text","part":{"text":"partial"}}',
            b'{"type":"step_finish","part":{"reason":"length"}}',
        ):
            with self.subTest(output=output), self.assertRaises(ValueError):
                consult.opencode_answer(output)

    def test_opencode_error_text_is_reported(self) -> None:
        with self.assertRaisesRegex(ValueError, "No API key"):
            consult.opencode_answer(b'{"type":"error","error":{"message":"No API key"}}')

    def fake_claude(self, folder: str) -> dict[str, str]:
        """Write a `claude` that fails, and return an environment that finds it first."""
        if sys.platform == "win32":
            Path(folder, "claude.cmd").write_text("@echo Not logged in\n@exit /b 1\n")
        else:
            cli = Path(folder, "claude")
            cli.write_text("#!/bin/sh\necho Not logged in\nexit 1\n")
            cli.chmod(0o755)
        return {**os.environ, "PATH": folder + os.pathsep + os.environ["PATH"]}

    def test_error_on_standard_output_is_shown(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            prompt = Path(folder, "prompt.txt")
            prompt.write_bytes(b"question")
            result = subprocess.run(
                [sys.executable, consult.__file__, "--secondary", "claude", str(prompt)],
                capture_output=True,
                env=self.fake_claude(folder),
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"Not logged in", result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_git_error_is_shown(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            prompt = Path(folder, "prompt.txt")
            prompt.write_bytes(b"question")
            result = subprocess.run(
                [sys.executable, consult.__file__, "--secondary", "claude", "--repo", folder, str(prompt)],
                capture_output=True,
                env=self.fake_claude(folder),
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"not a git repository", result.stderr)

    def test_reject_permission_override(self) -> None:
        rules = [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "shell", "resource": "*", "effect": "allow"},
        ]
        agents = json.dumps([{"id": "yz-review", "permissions": rules}]).encode()
        with patch("consult.run_cli", return_value=agents) as run:
            with self.assertRaises(ValueError):
                consult.consult("opencode", b"question")
            run.assert_called_once()

    def test_copy_repository(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            # Git splits some of its path settings at this separator.
            repo = Path(directory, f"source{os.pathsep}\u00e9")
            (repo / "sub").mkdir(parents=True)

            def git(*args: str, data: str = "") -> str:
                command = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
                return subprocess.run(command, input=data, capture_output=True, check=True, encoding="utf-8").stdout

            git("init", "--quiet")
            for name in ("changed.txt", "deleted.txt", "sub/staged.txt"):
                (repo / name).write_text("old")
            (repo / ".gitignore").write_text(".env")
            (repo / ".env").write_text("old")
            # The filter `crypt` changes a word, and the filter `lfs` fails if Git runs it.
            (repo / ".gitattributes").write_text("*.key filter=crypt\n*.bin filter=lfs\n")
            git("config", "filter.crypt.clean", "sed s/plain/cipher/")
            git("config", "filter.crypt.smudge", "sed s/cipher/plain/")
            for name in ("crypt", "lfs"):
                git("config", f"filter.{name}.required", "true")
            git("config", "filter.lfs.process", "false")
            (repo / "secret.key").write_text("plain old")
            git("add", "--all")
            git("add", "--force", ".env")
            target = git("hash-object", "-w", "--stdin", data="../../outside.txt").strip()
            git("update-index", "--add", "--cacheinfo", f"120000,{target},link")
            git("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "first")
            (repo / "sub/staged.txt").write_text("staged")
            git("add", "sub/staged.txt")
            (repo / "sub/staged.txt").write_text("not staged")
            (repo / "changed.txt").write_text("new")
            (repo / "secret.key").write_text("plain new")
            (repo / "large.bin").write_text("new")
            (repo / "deleted.txt").unlink()
            (repo / "added \u00e9.txt").write_text("new")
            # Git had this file before, and ignores it now.
            git("rm", "--cached", "--quiet", ".env")
            (repo / ".env").write_text("secret")
            staged = git("write-tree").strip()
            status = git("status", "--porcelain")
            objects = git("count-objects")

            def copy(rev: str | None) -> dict[str, str]:
                with tempfile.TemporaryDirectory() as folder:
                    # A path below the root of the repository also copies the whole repository.
                    Path(folder, "prompt.txt").touch()
                    consult.copy_repository(repo / "sub", rev, Path(folder), time.monotonic() + 60)
                    root = Path(folder, "repo")
                    self.assertFalse(any(path.is_symlink() for path in root.rglob("*")))
                    return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*") if p.is_file()}

            current = copy(None)
            self.assertEqual(current["changed.txt"], "new")
            self.assertEqual(current["sub/staged.txt"], "not staged")
            self.assertIn("added \u00e9.txt", current)
            self.assertNotIn("deleted.txt", current)
            self.assertNotIn(".env", current)
            self.assertEqual(current["secret.key"], "cipher new")
            self.assertEqual(current["large.bin"], "new")
            self.assertEqual(copy(staged)["sub/staged.txt"], "staged")
            head = copy("HEAD")
            self.assertEqual(head["changed.txt"], "old")
            self.assertEqual(head["secret.key"], "cipher old")
            self.assertEqual(head["link"], "../../outside.txt")
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(subprocess.TimeoutExpired):
                Path(folder, "prompt.txt").touch()
                consult.copy_repository(repo, None, Path(folder), time.monotonic())
            self.assertEqual(git("status", "--porcelain"), status)
            self.assertEqual(git("count-objects"), objects)

    def test_codex_reads_only_with_a_network_block(self) -> None:
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"CODEX_HOME": home}):
            config = Path(home, "config.toml")
            with patch("sys.platform", "linux"):
                self.assertTrue(consult.codex_can_read())
            with patch("sys.platform", "win32"):
                self.assertFalse(consult.codex_can_read())
                for text, expected in (
                    ('[windows]\nsandbox = "elevated"\n', True),
                    ('model = "m"\r\n\r\n[windows]\r\nallow_mxc = false\r\nsandbox = "elevated"\r\n', True),
                    ('[windows]\nsandbox = "unelevated"\n', False),
                    ('[windows]\n# sandbox = "elevated"\n', False),
                    ('[windows]\n[other]\nsandbox = "elevated"\n', False),
                    ("sandbox =\n", False),
                    ("windows = false\n", False),
                    ('note = """\n[windows]\nsandbox = "elevated"\n"""\n', False),
                ):
                    with self.subTest(text=text):
                        config.write_bytes(text.encode())
                        # Older Python versions have no TOML parser.
                        self.assertEqual(consult.codex_can_read(), expected and sys.version_info >= (3, 11))

    def test_repository_is_offered_only_to_a_secondary_that_can_read(self) -> None:
        prompts: list[bytes] = []

        def answer(args: list[str], cwd: Path, deadline: float) -> bytes:
            (cwd / "answer.txt").write_bytes(b"answer")
            prompts.append((cwd / "prompt.txt").read_bytes())
            return b"answer"

        for name, can_read, copied in (("claude", False, True), ("codex", True, True), ("codex", False, False)):
            with (
                self.subTest(name=name, can_read=can_read),
                patch("consult.run_cli", answer),
                patch("consult.codex_can_read", return_value=can_read),
                patch("consult.copy_repository") as copy,
            ):
                consult.consult(name, b"question", Path("checkout"), "HEAD")
                self.assertEqual(copy.called, copied)
                self.assertEqual(b"`repo`" in prompts[-1], copied)

    def test_time_limit_stops_child_processes(self) -> None:
        grandchild = "import time; print('started', flush=True); time.sleep(60)"
        child = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {grandchild!r}])"
        start = time.monotonic()
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(subprocess.TimeoutExpired) as caught:
            # No process reads the prompt, and it is larger than a pipe can hold.
            Path(folder, "prompt.txt").write_bytes(b"x" * 2**20)
            consult.run_cli([sys.executable, "-c", child], Path(folder), start + 5)
        self.assertLess(time.monotonic() - start, 14)
        self.assertIn(b"started", caught.exception.stdout or b"")

    def test_failed_command_keeps_its_output(self) -> None:
        code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(subprocess.CalledProcessError) as caught:
            Path(folder, "prompt.txt").touch()
            consult.run_cli([sys.executable, "-c", code], Path(folder), time.monotonic() + 60)
        self.assertEqual(caught.exception.returncode, 3)
        self.assertIn(b"out", caught.exception.stdout)
        self.assertIn(b"err", caught.exception.stderr)

    def test_empty_prompt_exits_before_starting_default_cli(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty prompt.txt"
            path.write_bytes(b" ")
            result = subprocess.run([sys.executable, consult.__file__, str(path)], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"codex:", result.stderr)
            self.assertEqual(result.stdout, b"")

    def test_no_fallback_on_failure(self) -> None:
        with patch("consult.run_cli", return_value=b"[]") as run:
            with self.assertRaises(ValueError):
                consult.consult("other", b"question")
            run.assert_not_called()
            with self.assertRaises(ValueError):
                consult.consult("opencode", b"question")
            self.assertTrue(all("debug" in call.args[0] for call in run.call_args_list))
            run.reset_mock()
            with patch("shutil.which", return_value=None), self.assertRaises(FileNotFoundError):
                consult.consult("claude", b"question")
            run.assert_not_called()
            with self.assertRaises(FileNotFoundError):
                consult.consult("codex", b"question")
            run.return_value = b" \n"
            with self.assertRaises(ValueError):
                consult.consult("copilot", b"question")
            self.assertFalse(run.call_args.args[1].exists())
            run.side_effect = subprocess.CalledProcessError(1, ["claude"])
            with self.assertRaises(subprocess.CalledProcessError):
                consult.consult("claude", b"question")
            self.assertFalse(run.call_args.args[1].exists())
            self.assertEqual(run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
