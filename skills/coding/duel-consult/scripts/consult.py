"""Ask a secondary CLI for a read-only opinion on a self-contained prompt."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HARNESSES = ("codex", "claude", "agy", "copilot", "opencode")
# Seconds for one consultation. A review of a large change can take many minutes.
TIME_LIMIT = 30 * 60


def run_cli(args: list[str], folder: Path, deadline: float, env: dict[str, str] | None = None) -> bytes:
    """Give prompt.txt in the folder to a CLI as its input, and return its output.

    At the deadline, stop the CLI and its child processes.
    """
    # The input is a file, because a write to a pipe has no time limit on Windows.
    with (folder / "prompt.txt").open("rb") as prompt:
        process = subprocess.Popen(
            args,
            cwd=folder,
            env=env,
            stdin=prompt,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    output = errors = None
    try:
        output, errors = process.communicate(timeout=max(0, deadline - time.monotonic()))
    except BaseException as error:
        # The CLI can be a launcher. Its child process keeps the pipes open, so stop the whole process tree.
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        process.kill()
        try:
            output, errors = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            sys.stderr.write("A child process of the CLI did not stop.\n")
        if isinstance(error, subprocess.TimeoutExpired):
            raise subprocess.TimeoutExpired(args, TIME_LIMIT, output, errors) from None
        raise
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, args, output, errors)
    return output


def copy_repository(repo: Path, rev: str | None, folder: Path, deadline: float) -> None:
    """Copy a commit or tree of a Git repository to folder/repo. Without rev, copy the current files.

    Git leaves out ignored files. It writes a symbolic link as a text file, so no link points out of the copy.
    A file that a Git filter encrypts, for example with git-crypt, stays encrypted.
    """
    index = folder / "index"
    env = dict(os.environ)

    def git(*args: str) -> str:
        # Git can start a download or a filter that does not end, so it has the time limit too.
        command = ["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *args]
        return os.fsdecode(run_cli(command, folder, deadline, env)).rstrip("\n")

    repo = repo.absolute()
    repo = Path(git("rev-parse", "--show-toplevel"))
    # A separate index and object folder leave the repository of the user as it is.
    alternates = folder / "objects/info/alternates"
    alternates.parent.mkdir(parents=True)
    alternates.write_bytes(os.fsencode(git("rev-parse", "--path-format=absolute", "--git-path", "objects")))
    env["GIT_OBJECT_DIRECTORY"] = str(folder / "objects")
    env["GIT_INDEX_FILE"] = str(index)
    if rev is None:
        # Start from the index of the user. HEAD can have a file that the user removed from Git and ignores now.
        user_index = Path(git("rev-parse", "--absolute-git-dir"), "index")
        if user_index.exists():
            shutil.copyfile(user_index, index)
        # The Git LFS filter stores each new file in the repository of the user.
        git("-c", "filter.lfs.process=", "-c", "filter.lfs.required=false", "add", "--all")
    else:
        git("read-tree", rev)
    # Without the filters, Git writes each file as Git stores it. It decrypts no secret and downloads no LFS file.
    names = {name.rpartition(".")[0] for name in git("config", "--list", "--name-only").splitlines()}
    off = [f"{name}.{key}" for name in names if name.startswith("filter.") for key in ("process=", "required=false")]
    options = [option for setting in ["core.symlinks=false", *off] for option in ("-c", setting)]
    git(*options, "checkout-index", "--all", "--prefix", f"{(folder / 'repo').as_posix()}/")


def codex_can_read() -> bool:
    """Tell if Codex can run commands to read files with no network access.

    On Windows, only the elevated sandbox blocks the network. It needs a setup that creates Windows accounts,
    so use it only when the Codex configuration of the user selects it.
    """
    if sys.platform != "win32":
        return True
    if sys.version_info >= (3, 11):
        import tomllib

        config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex", "config.toml")
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            return bool(tomllib.loads(config.read_text(encoding="utf-8"))["windows"]["sandbox"] == "elevated")
    # The setting is missing, the file is not valid, or this Python version has no TOML parser.
    return False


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
            raise ValueError(f"OpenCode reported an error: {event.get('error')}")
    if not finished:
        raise ValueError("OpenCode did not finish its answer")
    return answer


def consult(secondary: str, prompt: bytes, repo: Path | None = None, rev: str | None = None) -> bytes:
    if secondary not in HARNESSES or not prompt.strip():
        raise ValueError("Expected a supported secondary and a nonempty prompt")
    cli = shutil.which(secondary)
    if not cli:
        raise FileNotFoundError(f"Cannot find {secondary} on PATH")
    deadline = time.monotonic() + TIME_LIMIT

    with tempfile.TemporaryDirectory(prefix="duel-") as directory:
        folder = Path(directory)
        (folder / "prompt.txt").write_bytes(prompt)
        if repo and secondary == "codex" and not codex_can_read():
            sys.stderr.write(
                "Codex cannot read the repository without the elevated sandbox and Python 3.11 or later. "
                "It gets only the prompt.\n"
            )
        elif repo:
            copy_repository(repo, rev, folder, deadline)
            hint = b"The folder `repo` in the current directory is a copy of the repository. Read it.\n\n"
            (folder / "prompt.txt").write_bytes(hint + prompt)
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
            if sys.platform == "win32" and codex_can_read():
                args[1:1] = ["-c", 'windows.sandbox="elevated"']
        elif secondary == "claude":
            # The default permission mode of the user can allow reads outside the current directory.
            args = ["-p", "--safe-mode", "--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"]
            args += ["--no-session-persistence"]
        elif secondary == "copilot":
            args = ["--available-tools", "view", "grep", "glob"]
            args += ["--disallow-temp-dir", "--disable-builtin-mcps", "--no-custom-instructions", "--silent"]
        elif secondary == "agy":
            # Print mode takes a prompt argument and ignores its input.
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
            reads = [{"action": action, "resource": "*", "effect": "allow"} for action in ("read", "grep", "glob")]
            config = {"agents": {"yz-review": {"mode": "primary", "permissions": [deny_all, *reads]}}}
            (folder / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
            rules: list[dict[str, str]] = []
            for _ in range(5):
                # On a busy computer, this command can answer before OpenCode has read opencode.json. Then ask again.
                agents = run_cli([cli, "--standalone", "debug", "agents"], folder, deadline)
                rules = next((a["permissions"] for a in json.loads(agents) if a["id"] == "yz-review"), [])
                if rules:
                    break
            if deny_all not in rules or any(
                rule["effect"] != "deny" and rule not in reads for rule in rules[rules.index(deny_all) + 1 :]
            ):
                raise ValueError("Cannot verify read-only OpenCode permissions")
            args = ["--standalone", "run", "--agent", "yz-review", "--archived", "--format", "json"]

        answer = run_cli([cli, *args], folder, deadline)
        if secondary == "codex":
            answer = (folder / "answer.txt").read_bytes()
        elif secondary == "opencode":
            answer = opencode_answer(answer)
        if not answer.strip():
            raise ValueError(f"{secondary} returned an empty answer")
        return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secondary", choices=HARNESSES, default="codex")
    parser.add_argument("--repo", type=Path, help="Git repository to copy for the secondary")
    parser.add_argument("--rev", help="commit or tree to copy (default: the current files)")
    parser.add_argument("prompt", type=Path)
    options = parser.parse_args()
    # Turn a stop request into an exception, so that run_cli also stops the CLI.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        sys.stdout.buffer.write(consult(options.secondary, options.prompt.read_bytes(), options.repo, options.rev))
    except (KeyError, TypeError, AttributeError) as error:
        parser.exit(1, f"{options.secondary}: unexpected CLI response ({error})\n")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if isinstance(error, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
            # A CLI can print the reason for a failure on either stream.
            sys.stderr.buffer.write((error.stdout or b"") + (error.stderr or b""))
        parser.exit(1, f"{options.secondary}: {error}\n")
