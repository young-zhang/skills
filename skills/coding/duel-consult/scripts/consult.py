"""Ask a secondary CLI for a read-only opinion on a self-contained prompt."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESSES = ("codex", "claude", "agy", "copilot", "opencode")


def opencode_answer(output: bytes) -> bytes:
    # A retry can leave partial text before the final response.
    answer = b""
    finished = False
    for line in output.splitlines():
        event = json.loads(line)
        if event["type"] == "step_start":
            answer = b""
            finished = False
        elif event["type"] == "text":
            answer += event["part"]["text"].encode()
        elif event["type"] == "step_finish":
            finished = event["part"]["reason"] == "stop"
        elif event["type"] == "error":
            raise ValueError("OpenCode reported an error")
    if not finished:
        raise ValueError("OpenCode did not finish its answer")
    return answer


def consult(secondary: str, prompt: bytes) -> bytes:
    if secondary not in HARNESSES or not prompt.strip():
        raise ValueError("Expected a supported secondary and a nonempty prompt")
    cli = shutil.which(secondary)
    if not cli:
        raise FileNotFoundError(f"Cannot find {secondary} on PATH")

    with tempfile.TemporaryDirectory(prefix="duel-") as directory:
        folder = Path(directory)
        if secondary == "codex":
            args = [
                "exec",
                # `codex exec` ignores the `-a never` option of `codex`.
                "-c",
                'approval_policy="never"',
                "--ignore-user-config",
                # The sandbox does not limit connected apps, and some app tools write with no approval.
                "--disable",
                "apps",
                "--sandbox",
                "read-only",
                "--skip-git-repo-check",
                "--ephemeral",
                "-o",
                "answer.txt",
                "-",
            ]
        elif secondary == "claude":
            args = ["-p", "--safe-mode", "--tools", "", "--no-session-persistence"]
        elif secondary == "copilot":
            args = ["--available-tools", "view", "--disable-builtin-mcps", "--no-custom-instructions", "--silent"]
        elif secondary == "agy":
            # Print mode takes a prompt argument and ignores piped input.
            (folder / "prompt.txt").write_bytes(prompt)
            prompt = b""
            deny = ["write_file(*)", "command(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)"]
            args = [
                "--no-server",
                "--disable-slash-commands",
                "--settings",
                json.dumps({"permissions": {"deny": deny}}),
                "-p",
                "Read prompt.txt in the current directory. Answer the question in it. Do not delegate.",
            ]
        else:
            # The built-in Plan agent still allows shell commands.
            deny_all = {"action": "*", "resource": "*", "effect": "deny"}
            config = {"agents": {"yz-review": {"mode": "primary", "permissions": [deny_all]}}}
            (folder / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
            agents = subprocess.check_output(
                [cli, "--standalone", "debug", "agents"], cwd=folder, stdin=subprocess.DEVNULL
            )
            rules: list[dict[str, str]] = next(
                (a["permissions"] for a in json.loads(agents) if a["id"] == "yz-review"), []
            )
            if deny_all not in rules or any(rule["effect"] != "deny" for rule in rules[rules.index(deny_all) + 1 :]):
                raise ValueError("Cannot verify read-only OpenCode permissions")
            args = ["--standalone", "run", "--agent", "yz-review", "--archived", "--format", "json"]

        result = subprocess.run([cli, *args], cwd=folder, input=prompt, capture_output=True, check=True)
        answer = result.stdout
        if secondary == "codex":
            answer = (folder / "answer.txt").read_bytes()
        elif secondary == "opencode":
            answer = opencode_answer(result.stdout)
        if not answer.strip():
            raise ValueError(f"{secondary} returned an empty answer")
        return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secondary", choices=HARNESSES, default="codex")
    parser.add_argument("prompt", type=Path)
    options = parser.parse_args()
    try:
        sys.stdout.buffer.write(consult(options.secondary, options.prompt.read_bytes()))
    except (KeyError, TypeError, AttributeError) as error:
        parser.exit(1, f"{options.secondary}: unexpected CLI response ({error})\n")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            sys.stderr.buffer.write(error.stderr)
        parser.exit(1, f"{options.secondary}: {error}\n")
