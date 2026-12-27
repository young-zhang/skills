"""Tests for the read-only secondary CLI commands."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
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

        def run(args: list[str], *, cwd: Path, input: bytes, **kwargs: bool) -> subprocess.CompletedProcess[bytes]:
            self.assertTrue(kwargs["check"])
            self.assertNotIn(prompt.decode(), args)
            self.assertNotIn(cwd, folders)
            folders.append(cwd)
            result = b"answer"
            if args[0] == "agy":
                self.assertEqual((cwd / "prompt.txt").read_bytes(), prompt)
                deny = json.loads(args[args.index("--settings") + 1])["permissions"]["deny"]
                self.assertTrue({"write_file(*)", "command(*)", "mcp(*)"}.issubset(deny))
            else:
                self.assertEqual(input, prompt)
            if args[0] == "codex":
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
            return subprocess.CompletedProcess(args, 0, result)

        def agents(args: list[str], *, cwd: Path, stdin: int) -> bytes:
            config = json.loads((cwd / "opencode.json").read_text(encoding="utf8"))
            rules = config["agents"]["yz-review"]["permissions"]
            self.assertEqual(rules, [{"action": "*", "resource": "*", "effect": "deny"}])
            return json.dumps([{"id": "yz-review", "permissions": rules}]).encode()

        with patch("subprocess.check_output", agents), patch("subprocess.run", run):
            for name in consult.HARNESSES:
                self.assertEqual(consult.consult(name, prompt), b"answer")
                self.assertFalse(folders[-1].exists())

    def test_invalid_opencode_answer(self) -> None:
        for output in (
            b"not JSON",
            b'{"type":"error"}',
            b'{"type":"text","part":{"text":"partial"}}',
            b'{"type":"step_finish","part":{"reason":"length"}}',
        ):
            with self.subTest(output=output), self.assertRaises(ValueError):
                consult.opencode_answer(output)

    def test_reject_permission_override(self) -> None:
        rules = [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "shell", "resource": "*", "effect": "allow"},
        ]
        agents = json.dumps([{"id": "yz-review", "permissions": rules}]).encode()
        with patch("subprocess.check_output", return_value=agents), patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                consult.consult("opencode", b"question")
            run.assert_not_called()

    def test_empty_prompt_exits_before_starting_default_cli(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty prompt.txt"
            path.write_bytes(b" ")
            result = subprocess.run([sys.executable, consult.__file__, str(path)], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"codex:", result.stderr)
            self.assertEqual(result.stdout, b"")

    def test_no_fallback_on_failure(self) -> None:
        with patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                consult.consult("other", b"question")
            with patch("subprocess.check_output", return_value=b"[]"), self.assertRaises(ValueError):
                consult.consult("opencode", b"question")
            run.assert_not_called()
            with patch("shutil.which", return_value=None), self.assertRaises(FileNotFoundError):
                consult.consult("claude", b"question")
            run.assert_not_called()
            with self.assertRaises(FileNotFoundError):
                consult.consult("codex", b"question")
            run.return_value.stdout = b" \n"
            with self.assertRaises(ValueError):
                consult.consult("copilot", b"question")
            self.assertFalse(run.call_args.kwargs["cwd"].exists())
            run.side_effect = subprocess.CalledProcessError(1, ["claude"])
            with self.assertRaises(subprocess.CalledProcessError):
                consult.consult("claude", b"question")
            self.assertFalse(run.call_args.kwargs["cwd"].exists())
            self.assertEqual(run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
