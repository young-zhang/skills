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

        def run(args: list[str], cwd: Path, deadline: float) -> bytes:
            deadlines.append(deadline)
            if "debug" in args:
                return agents(cwd)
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
                self.assertEqual(args[args.index("-c") + 1], 'approval_policy="never"')
                self.assertLess(args.index("exec"), args.index("-c"))
                (cwd / args[args.index("-o") + 1]).write_bytes(result)
                result = b"progress"
            elif args[0] == "claude":
                self.assertIn("--safe-mode", args)
                self.assertEqual(args[args.index("--tools") + 1], "")
            elif args[0] == "copilot":
                self.assertEqual(args[args.index("--available-tools") + 1], "view")
            elif args[0] == "opencode":
                self.assertNotIn("--auto", args)
                self.assertEqual(args[args.index("--agent") + 1], "yz-review")
                result = b'{"type":"text","part":{"text":"partial"}}\n{"type":"step_start"}\n{"type":"text","part":{"text":"answer"}}\n{"type":"step_finish","part":{"reason":"stop"}}'
            return result

        def agents(cwd: Path) -> bytes:
            config = json.loads((cwd / "opencode.json").read_text(encoding="utf8"))
            rules = config["agents"]["yz-review"]["permissions"]
            self.assertEqual(rules, [{"action": "*", "resource": "*", "effect": "deny"}])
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

    def test_error_on_standard_output_is_shown(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            prompt = Path(folder, "prompt.txt")
            prompt.write_bytes(b"question")
            if sys.platform == "win32":
                Path(folder, "claude.cmd").write_text("@echo Not logged in\n@exit /b 1\n")
            else:
                cli = Path(folder, "claude")
                cli.write_text("#!/bin/sh\necho Not logged in\nexit 1\n")
                cli.chmod(0o755)
            result = subprocess.run(
                [sys.executable, consult.__file__, "--secondary", "claude", str(prompt)],
                capture_output=True,
                env={**os.environ, "PATH": folder + os.pathsep + os.environ["PATH"]},
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"Not logged in", result.stderr)
        self.assertEqual(result.stdout, b"")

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
            run.assert_called_once()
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
