"""Find references to skills and resources that a copied skill cannot use.

Usage:
    python .agents/skills/import-skill/scripts/check_refs.py [--checkout KEY=PATH ...] [SKILL_DIR ...]
    python .agents/skills/import-skill/scripts/check_refs.py --repo PATH --url URL --ref REF UPSTREAM_DIR ...

The first form checks the local copies, for example
``skills/coding/arena``. With no SKILL_DIR, it checks each skill that has an
``UPSTREAM.md`` file. It reads the path of each upstream checkout from the
``UPSTREAM_*`` keys in ``.env``. ``--checkout`` gives or replaces one path, for
example the path of a temporary clone.

The second form checks skills as they are in the upstream repository at REF.
URL is the ``Repository:`` value of ``UPSTREAM.md``. The skills that the call
gives together count as present for each other. This form reports each path that
leads out of the skill directory, because the import can put the other skill in
another group folder. For a skill at the root of the repository, UPSTREAM_DIR is
``.``.

The script runs only Git commands that read, and it changes no file.

A copy with a `Source kind` of `reference-only` has no upstream `SKILL.md`.
The script then checks each file listed in its `## References` section
against the upstream repository at the recorded commit, including its
content, and checks that every file in `references/` is listed, instead
of looking for a `SKILL.md`.

Kinds of references:
    skill, agent, command
             A skill, an agent file, or a slash command that this repository
             does not have, or has under another name. The names come from the
             upstream repository. ``/prefix:name`` is a reference for each
             prefix, because the prefix here is ``yz``.
    plugin   A skill of another plugin, such as ``other-plugin:some-skill``.
    hook     A hook event. This plugin has no hooks.
    file     A path that does not resolve from its file, from the skill
             directory, or from the directory that holds the skill. A Markdown
             link must resolve from its file.
    harness  Text for a harness that this repository does not support.

The script does not understand sentences. It does not find a skill that the
text mentions as an ordinary word, or a skill that is in no upstream file.

A reference that stays on purpose has a record in ``UPSTREAM.md``, in the
section ``## Missing references``. The number is the number of lines of the
file that have the reference:

    - `SessionStart` in `SKILL.md` (3), `references/a.md` (1): the reason.

States of a reference:
    NEW      It has no record.
    CHANGED  The number of lines is not the number in the record.
    STALE    The record has no matching reference. The script does not report
             this state for a skill whose upstream names it could not read.

Exit codes. When more than one applies, the script exits with the highest:
    0  Each reference has a record.
    1  At least one reference or record needs work.
    2  The arguments are not valid. The script then checks nothing.
    3  A skill could not be checked completely.
"""

from __future__ import annotations

import argparse
import functools
import posixpath
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECORD_HEADING = "## Missing references"
# These files of the skill directory hold records and license texts, not instructions.
NOT_SEARCHED = re.compile(r"(?:UPSTREAM\.md|MCP\.md|(?:LICENSE|COPYING|NOTICE)[^/]*)\Z")

URL = re.compile(r"(?<![a-z])[a-z]+://\S+")
# Letters are ASCII only, because Chinese and Japanese text has no space
# between a name and the next word.
WORD = r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*"
HYPHENATED = re.compile(r"(?<![A-Za-z0-9_/.-])([A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)+)(?![A-Za-z0-9_/-]|\.[a-z])")
SLASH = re.compile(rf"(?<![A-Za-z0-9_./*<>-])/({WORD})(?![A-Za-z0-9_/:-]|\.[A-Za-z0-9])")
MARKED = re.compile(rf"`({WORD})`|\*\*({WORD})\*\*|(?<![A-Za-z0-9_/.-])({WORD}) skill\b")
SLASH_WITH_PREFIX = re.compile(rf"(?<![A-Za-z0-9_./<-])/([a-z][a-z0-9-]*):({WORD})(?![A-Za-z0-9_/-])")
OTHER_PLUGIN = re.compile(r"`\$?([a-z][a-z0-9-]*):([a-z0-9]+(?:-[a-z0-9]+)*)`")
# `key:value` text with one of these keys is not a skill of a plugin.
NOT_A_PLUGIN = {"file", "group", "role", "tag", "type", "user"}
HOOK = re.compile(
    r"\b(PreCompact|SessionStart|SessionEnd|SubagentStop|PreToolUse|PostToolUse|UserPromptSubmit|Stop hook)\b"
)
HARNESS = re.compile(
    r"((?<![A-Za-z0-9_.-])(?:~/)?\.(?:cursor|windsurf|cline|kiro|trae)/[A-Za-z0-9_./-]*[A-Za-z0-9_/-]"
    r"|\bgeneralPurpose\b|\breadonly: true)"
)
PATH = re.compile(
    r"(?<![A-Za-z0-9_./~*$<>{}-])((?:\*\*|\.{1,2}|[A-Za-z0-9_.-]+)(?:/[A-Za-z0-9_.-]+)+)(?![A-Za-z0-9_/<{*-])"
)
FILE_NAME = re.compile(r"`([A-Za-z0-9_-]+\.(?:md|mdc|py|sh|js|mjs|json|toml|ya?ml|ps1|html))`")
# The target in `[text](target "title")` and in `[label]: target`. A target in
# angle brackets needs a dot or a slash, because `[text](<url>)` is a placeholder.
LINK = re.compile(
    r"(?:\]\( *|^ {0,3}\[[^\]]+\]: *)(?:<(?=[^>\s]*[./]))?([A-Za-z0-9_.][A-Za-z0-9_./-]*)(?:#[^)>\s]*)?>?"
    r"(?= *\)| +[\"']|\s*$)"
)
# The directories of a plugin or a skill. A path that starts with one of them,
# or with the name of a skill, is a path in the plugin and not in the project of
# the user.
PLUGIN_DIRS = {"agents", "assets", "commands", "evals", "hooks", "references", "scripts", "skills"}
# Text that stands for a file name, as in `scripts/NAME.py`.
PLACEHOLDERS = {"FILE", "FILENAME", "NAME", "SCRIPT"}
# Files that most projects have, so a bare name says nothing about the plugin.
COMMON_FILES = {"config.json", "package.json", "plugin.json", "settings.json"}
RECORD = re.compile(r"- `([^`]+)` in ((?:`[^`]+` \(\d+\)(?:, and |, | and )?)+): \S")
RECORD_FILE = re.compile(r"`([^`]+)` \((\d+)\)")
CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class CheckError(Exception):
    """A skill, a checkout, or a commit cannot be read."""


@dataclass
class Copy:
    """A skill in this repository that has an UPSTREAM.md file."""

    directory: str
    record: str
    url: str
    source: str
    commit: str
    key: str
    # `reference-only` when the upstream repository has no SKILL.md for this
    # skill and only reference files were copied. `references` then lists
    # each pair as (local path, upstream path), in the order of UPSTREAM.md.
    kind: str = "skill"
    references: tuple[tuple[str, str], ...] = ()
    # True when a `- ` line in `## References` does not match the expected
    # form. Such a line is not silently ignored.
    references_malformed: bool = False

    @property
    def name(self) -> str:
        return posixpath.basename(self.directory)


@dataclass
class Upstream:
    """What the upstream repository has, and which of its skills are here."""

    files: frozenset[str] = frozenset()
    # The directory of each upstream skill that is here, with its local name.
    installed: dict[str, str] = field(default_factory=dict)
    # True when the text of the skill is the upstream text, so that each name in
    # it is an upstream name. The text of a local copy can use local names.
    before_import: bool = False


@dataclass
class Skill:
    """The skill that is checked."""

    directory: str
    texts: dict[str, str]
    # Each file that a relative path in the skill can reach, from the root.
    reachable: set[str]
    # The upstream directory of the skill.
    source: str
    # The names of the skills that this repository packages.
    local_names: set[str]


@dataclass
class Reference:
    kind: str
    text: str
    file: str
    lines: list[int]
    note: str = ""


def git(repo: str, *args: str) -> bytes:
    """Run a Git command that reads, and return its output."""
    try:
        result = subprocess.run(["git", "-C", repo, *args], capture_output=True, check=False)
    except OSError as error:
        raise CheckError(f"cannot run git: {error}") from error
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise CheckError(f"git {args[0]} failed in {repo}: {message}")
    return result.stdout


@functools.cache
def list_files(repo: str, ref: str) -> frozenset[str]:
    """Return the path of each regular file at ref. A symbolic link has a mode that starts with 12."""
    files = set()
    for entry in git(repo, "ls-tree", "-r", "-z", ref, "--").decode("utf-8", "replace").split("\0"):
        details, _, path = entry.partition("\t")
        if details.startswith("100"):
            files.add(path)
    return frozenset(files)


def skill_directory(source: str) -> str:
    """Return the directory of a ``Source path:`` value, which can be the path of a SKILL.md file.

    >>> skill_directory("./a/b/SKILL.md"), skill_directory("a/b/"), skill_directory("SKILL.md"), skill_directory("")
    ('a/b', 'a/b', '.', '')
    """
    if posixpath.basename(source) == "SKILL.md":
        source = posixpath.dirname(source) or "."
    return posixpath.normpath(source) if source else ""


def path_prefix(directory: str) -> str:
    """Return the text that the path of each file in the directory starts with. ``.`` is the root."""
    return "" if directory == "." else directory + "/"


def read_copies(root: Path) -> list[Copy]:
    """Read the UPSTREAM.md file of each copied skill."""

    def value(text: str, label: str, pattern: str) -> str:
        match = re.search(rf"^- {label}:\s*{pattern}", text, re.MULTILINE)
        return match.group(1) if match else ""

    copies = []
    for path in sorted(root.glob("skills/*/*/UPSTREAM.md")):
        text = path.read_text(encoding="utf-8")
        kind = value(text, "Source kind", "`([^`]+)`") or "skill"
        references: list[tuple[str, str]] = []
        references_malformed = False
        if kind == "reference-only":
            in_references = False
            for line in text.splitlines():
                if line.startswith("## "):
                    in_references = line.strip() == "## References"
                elif in_references and line.startswith("- "):
                    match = re.match(r"- `([^`]+)` from `([^`]+)`\s*$", line)
                    if match:
                        references.append((match.group(1), match.group(2)))
                    else:
                        references_malformed = True
        copies.append(
            Copy(
                directory=path.parent.relative_to(root).as_posix(),
                record=text,
                url=value(text, "Repository", "<([^>]+)>"),
                source="" if kind == "reference-only" else skill_directory(value(text, "Source path", "`([^`]+)`")),
                commit=value(text, "Commit", "`([0-9a-f]+)`"),
                key=value(text, "Checkout key", "`([^`]+)`"),
                kind=kind,
                references=tuple(references),
                references_malformed=references_malformed,
            )
        )
    return copies


def read_checkouts(env_file: Path) -> dict[str, str]:
    """Return the UPSTREAM_* keys of the .env file that have a value."""
    if not env_file.is_file():
        return {}
    checkouts = {}
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, equals, path = line.strip().partition("=")
        if key.startswith("UPSTREAM_") and equals and path.strip():
            checkouts[key] = path.strip().strip("\"'")
    return checkouts


def decode(data: bytes) -> str:
    """Return the text of a file. A binary file has no text."""
    return "" if b"\0" in data else data.decode("utf-8", "replace")


def upstream_names(files: Iterable[str]) -> dict[str, list[tuple[str, str]]]:
    """Return the skills, agents, and commands by name, each as (kind, path).

    >>> upstream_names(["a/skills/arena/SKILL.md", "agents/cto.md", "agents/README"])
    {'arena': [('skill', 'a/skills/arena')], 'cto': [('agent', 'agents/cto.md')]}
    """
    names: dict[str, list[tuple[str, str]]] = {}
    for path in sorted(files):
        parent, base = posixpath.split(path)
        stem, extension = posixpath.splitext(base)
        folder = posixpath.basename(parent)
        if base == "SKILL.md" and parent:
            names.setdefault(folder, []).append(("skill", parent))
        elif folder in ("agents", "commands") and extension in (".md", ".toml") and stem != "README":
            names.setdefault(stem, []).append((folder[:-1], path))
    return names


def closest(candidates: list[tuple[str, str]], source: str) -> list[tuple[str, str]]:
    """Return the candidates whose path has the most leading directories in common with source.

    >>> closest([("skill", "a/skills/x"), ("skill", "b/skills/x")], "b/skills/y")
    [('skill', 'b/skills/x')]
    """

    def common(path: str) -> int:
        count = 0
        for left, right in zip(path.split("/"), source.split("/")):
            if left != right:
                break
            count += 1
        return count

    best = max(common(path) for _, path in candidates)
    return [candidate for candidate in candidates if common(candidate[1]) == best]


class Checker:
    """Collect the references of one skill."""

    def __init__(self, skill: Skill, upstream: Upstream) -> None:
        self.skill = skill
        self.upstream = upstream
        self.found: dict[tuple[str, str], Reference] = {}
        self.names = upstream_names(upstream.files)
        self.missing = self.missing_names()
        # The last part of `principle-prove-it-works` is `prove-it-works`.
        real_names = self.names.keys() | skill.local_names
        self.short = {
            name.split("-", 1)[1]: name
            for name, (kind, _) in self.missing.items()
            if kind == "skill" and name.count("-") > 1 and name.split("-", 1)[1] not in real_names
        }
        prefix = path_prefix(skill.directory)
        # Before an import, a directory above the skill is not reachable.
        inside = prefix if upstream.before_import else ""
        parents = {".", *(directory for path in skill.reachable for directory in self.parents(path))}
        self.reachable_dirs = {directory for directory in parents if f"{directory}/".startswith(inside)}
        self.own_names = {posixpath.basename(path) for path in skill.reachable if path.startswith(prefix)}
        self.upstream_paths = {"/" + path for path in upstream.files}
        self.upstream_base_names = {posixpath.basename(path) for path in upstream.files}

    @staticmethod
    def parents(path: str) -> list[str]:
        parts = path.split("/")
        return ["/".join(parts[:end]) for end in range(1, len(parts))]

    def missing_names(self) -> dict[str, tuple[str, str]]:
        """Return each upstream name that does not work here, as (kind, note)."""
        installed = self.upstream.installed
        # The local names of the copies that have another name than upstream.
        renamed = {name for path, name in installed.items() if name != posixpath.basename(path)}
        if self.upstream.before_import:
            renamed = set()
        own = posixpath.basename(self.skill.directory)
        missing = {}
        for name, candidates in self.names.items():
            if name == own or name in renamed:
                continue
            best = closest(candidates, self.skill.source)
            here = [installed[path] for _, path in best if path in installed]
            # The user decides which of several equally close skills the text means.
            unclear = self.upstream.before_import and len(here) < len(best)
            if name in here and not unclear:
                continue
            kind = "skill" if any(kind == "skill" for kind, _ in best) else best[0][0]
            notes = [f"here: {', '.join(here)}"] if here else []
            notes += [f"upstream: {', '.join(path for _, path in best)}"] if unclear or not here else []
            missing[name] = (kind, "; ".join(notes))
        return missing

    def add(self, kind: str, text: str, file: str, line: int, note: str = "") -> None:
        reference = self.found.setdefault((text, file), Reference(kind, text, file, [], note))
        if line not in reference.lines:
            reference.lines.append(line)

    def add_name(self, name: str, file: str, number: int) -> None:
        kind, note = self.missing[name]
        self.add(kind, name, file, number, note)

    def check_names(self, line: str, file: str, number: int) -> None:
        for match in SLASH.finditer(line):
            if match.group(1) in self.missing:
                self.add_name(match.group(1), file, number)
        for match in HYPHENATED.finditer(line):
            if match.group(1) in self.missing:
                self.add_name(match.group(1), file, number)
        for match in MARKED.finditer(line):
            name = match.group(1) or match.group(2) or match.group(3)
            name = self.short.get(name, name)
            # A single word such as `on` is a command or an agent only after a slash.
            if name in self.missing and self.missing[name][0] == "skill":
                self.add_name(name, file, number)

    def leads_to_file(self, base: str, path: str) -> bool:
        """Say if the path leads to a file or a directory from the directory base."""
        target = posixpath.normpath(posixpath.join(base, path))
        return target in self.skill.reachable or target in self.reachable_dirs

    def resolves(self, path: str, file: str) -> bool:
        """Say if the path leads to a file or directory from the file, the skill directory, or its parent.

        The parent is for text such as "`<skill>/SKILL.md`, in the same folder as this skill".
        """
        directory = self.skill.directory
        bases = (posixpath.dirname(posixpath.join(directory, file)), directory, posixpath.dirname(directory))
        return any(self.leads_to_file(base, path) for base in bases)

    def is_upstream(self, path: str) -> bool:
        """Say if the upstream repository has a file with this path or with the end of this path."""
        return any(known.endswith("/" + path) for known in self.upstream_paths)

    def check_paths(self, line: str, file: str, number: int) -> None:
        for match in LINK.finditer(line):
            if not self.leads_to_file(posixpath.dirname(posixpath.join(self.skill.directory, file)), match.group(1)):
                self.add("file", match.group(1), file, number)
        for match in PATH.finditer(line):
            path = match.group(1).rstrip(".")
            if path.startswith("**/"):
                # An agent searches the project of the user, where no file of the plugin is.
                if not PLUGIN_DIRS.isdisjoint(path.split("/")):
                    self.add("file", path, file, number)
                continue
            if self.resolves(path, file):
                continue
            tail = re.sub(r"^(\.{1,2}/)+", "", path)
            stem, extension = posixpath.splitext(posixpath.basename(tail))
            folder = tail.split("/")[0]
            in_plugin = folder in PLUGIN_DIRS or folder in self.skill.local_names
            in_plugin = in_plugin and bool(extension) and stem not in PLACEHOLDERS
            if in_plugin or tail.endswith("/SKILL.md") or ("/" in tail and self.is_upstream(tail)):
                self.add("file", path, file, number)
        for match in FILE_NAME.finditer(line):
            name = match.group(1)
            # An uppercase name such as `PLAN.md` is often a file in the project of the user.
            if name in self.own_names or name in COMMON_FILES or posixpath.splitext(name)[0].isupper():
                continue
            if name in self.upstream_base_names:
                self.add("file", name, file, number)

    def check_line(self, line: str, file: str, number: int) -> None:
        line = URL.sub(" ", line)
        for match in HARNESS.finditer(line):
            self.add("harness", match.group(1), file, number)
        for match in HOOK.finditer(line):
            self.add("hook", match.group(1), file, number)
        for match in SLASH_WITH_PREFIX.finditer(line):
            prefix, name = match.groups()
            if prefix != "yz" or name not in self.skill.local_names:
                self.add("command", f"/{prefix}:{name}", file, number)
        for match in OTHER_PLUGIN.finditer(line):
            prefix, name = match.groups()
            if prefix in NOT_A_PLUGIN or (prefix == "yz" and name in self.skill.local_names):
                continue
            # A single word is a skill only when upstream has one with that name: `key:value` is no skill.
            if prefix == "yz" or "-" in name or name in self.names:
                self.add("plugin", f"{prefix}:{name}", file, number)
        self.check_paths(line, file, number)
        self.check_names(SLASH_WITH_PREFIX.sub(" ", line), file, number)

    def check(self) -> list[Reference]:
        for file, text in sorted(self.skill.texts.items()):
            for number, line in enumerate(text.splitlines(), 1):
                self.check_line(line, file, number)
        return sorted(self.found.values(), key=lambda found: (found.kind, found.text, found.file))


def read_records(text: str) -> tuple[dict[tuple[str, str], int], list[str]]:
    """Return the records of an UPSTREAM.md file, and the items that have another form.

    >>> read_records("## Missing references\\n\\n- `x` in `SKILL.md` (2),\\n  `a.md` (1): only a mention.\\n- y\\n")
    ({('x', 'SKILL.md'): 2, ('x', 'a.md'): 1}, ['- y'])
    """
    items: list[str] = []
    in_section = False
    for line in text.splitlines():
        if line.startswith("#"):
            in_section = line.strip() == RECORD_HEADING
        elif in_section and line.startswith("- "):
            items.append(line.strip())
        elif in_section and line.startswith("  ") and items:
            items[-1] += " " + line.strip()
    records: dict[tuple[str, str], int] = {}
    unreadable = []
    for item in items:
        match = RECORD.match(item)
        if not match:
            unreadable.append(item)
            continue
        for file, count in RECORD_FILE.findall(match.group(2)):
            records[match.group(1), file] = int(count)
    return records, unreadable


def compare(references: list[Reference], record: str, complete: bool) -> list[str]:
    """Return one line of output for each reference and record that needs work."""
    records, unreadable = read_records(record)
    output = []
    for reference in references:
        recorded = records.pop((reference.text, reference.file), None)
        if recorded == len(reference.lines):
            continue
        state = "NEW" if recorded is None else "CHANGED"
        notes = [f"recorded: {recorded}"] if recorded is not None else []
        notes += [reference.note] if reference.note else []
        lines = ", ".join(map(str, reference.lines[:10])) + (", ..." if len(reference.lines) > 10 else "")
        output.append(
            f"{state:8} {reference.kind:8} `{reference.text}` in `{reference.file}` ({len(reference.lines)}): "
            f"line {lines}{'; ' if notes else ''}{'; '.join(notes)}"
        )
    if complete:
        output += [f"{'STALE':8} {'record':8} `{text}` in `{file}`" for text, file in records]
    output += [f"{'STALE':8} {'record':8} cannot read this item: {item}" for item in unreadable]
    return output


def local_files(root: Path) -> set[str]:
    """Return the path of each file that the plugin packages in skills/.

    A file that Git ignores is never committed, so the plugin does not have it.
    """
    listed = git(str(root), "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", "skills")
    files = {path.relative_to(root).as_posix() for path in (root / "skills").rglob("*") if not path.is_symlink()}
    files -= set(listed.decode("utf-8", "replace").split("\0"))
    return {path for path in files if (root / path).is_file()}


def installed_from(url: str, copies: list[Copy]) -> dict[str, str]:
    # A reference-only copy has no upstream skill directory, so it does not
    # count as an installed upstream skill.
    return {copy.source: copy.name for copy in copies if copy.url == url and copy.source}


def check_copy(root: Path, copy: Copy, copies: list[Copy], files: set[str], checkouts: dict[str, str]) -> Checked:
    """Check one local copy against its records."""
    error = ""
    upstream = Upstream()
    try:
        if f"{copy.directory}/SKILL.md" not in files:
            raise CheckError("the copy has no SKILL.md")
        if copy.kind == "reference-only":
            if copy.references_malformed:
                raise CheckError("UPSTREAM.md has a malformed line in `## References`")
            if len({local for local, _ in copy.references}) != len(copy.references):
                raise CheckError("UPSTREAM.md lists a reference file more than once")
            if not (copy.url and copy.commit and copy.references):
                raise CheckError("UPSTREAM.md has no `Repository:`, `Commit:`, or `## References` value")
            listed = {local for local, _ in copy.references}
            for path in sorted(files):
                if path.startswith(f"{copy.directory}/references/"):
                    local = path[len(copy.directory) + 1 :]
                    if local not in listed:
                        raise CheckError(f"{local} is not listed in `## References`")
        elif not (copy.url and copy.source and copy.commit):
            raise CheckError("UPSTREAM.md has no `Repository:`, `Source path:`, or `Commit:` value")
        if copy.key not in checkouts:
            raise CheckError(f"no checkout for {copy.url}: set {copy.key or 'its key'} in .env, or use --checkout")
        upstream_files = list_files(checkouts[copy.key], copy.commit)
        if copy.kind == "reference-only":
            for local, upstream_path in copy.references:
                if upstream_path not in upstream_files:
                    raise CheckError(f"{upstream_path} is not in the upstream repository at {copy.commit}")
                if f"{copy.directory}/{local}" not in files:
                    raise CheckError(f"the copy has no {local} file")

                # Line endings are normalized, because a checkout can use
                # CRLF where the upstream blob uses LF, or the reverse.
                def normalized(data: bytes) -> bytes:
                    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")

                upstream_data = normalized(
                    git(checkouts[copy.key], "cat-file", "blob", f"{copy.commit}:{upstream_path}")
                )
                local_data = normalized((root / copy.directory / local).read_bytes())
                if upstream_data != local_data:
                    raise CheckError(f"{local} does not match {upstream_path} at {copy.commit}")
        elif f"{path_prefix(copy.source)}SKILL.md" not in upstream_files:
            raise CheckError(f"{copy.source} has no SKILL.md at {copy.commit}")
        present = [other for other in copies if f"{other.directory}/SKILL.md" in files]
        upstream = Upstream(upstream_files, installed_from(copy.url, present))
    except CheckError as problem:
        error = f"{problem}. The names of the upstream skills, agents, and commands were not checked."
    prefix = copy.directory + "/"
    texts = {
        path[len(prefix) :]: decode((root / path).read_bytes())
        for path in files
        if path.startswith(prefix) and not NOT_SEARCHED.match(path[len(prefix) :])
    }
    names = {posixpath.basename(posixpath.dirname(path)) for path in files if path.endswith("/SKILL.md")}
    references = Checker(Skill(copy.directory, texts, files, copy.source, names), upstream).check()
    return Checked(copy.directory, compare(references, copy.record, complete=not error), len(references), error)


def check_upstream_skill(repo: str, ref: str, directory: str, upstream: Upstream, local_names: set[str]) -> Checked:
    """Check one skill as it is in the upstream repository."""
    prefix = path_prefix(directory)
    own = {path for path in upstream.files if path.startswith(prefix)}
    texts = {
        path[len(prefix) :]: decode(git(repo, "cat-file", "blob", f"{ref}:{path}"))
        for path in own
        if not NOT_SEARCHED.match(path[len(prefix) :])
    }
    references = Checker(Skill(directory, texts, own, directory, local_names), upstream).check()
    return Checked(directory, compare(references, "", complete=True), len(references), "")


@dataclass
class Checked:
    """The result for one skill."""

    directory: str
    output: list[str]
    references: int
    error: str


def run_upstream(root: Path, repo: str, url: str, ref: str, directories: list[str]) -> list[Checked]:
    """Check skills in the upstream repository. Raise CheckError when the repository or a skill is not there."""
    files = list_files(repo, ref)
    directories = [skill_directory(directory.replace("\\", "/")) for directory in directories]
    for directory in directories:
        if f"{path_prefix(directory)}SKILL.md" not in files:
            raise CheckError(f"{directory}/SKILL.md does not exist at {ref}")
    installed = {directory: posixpath.basename(directory) for directory in directories}
    installed.update(installed_from(url, read_copies(root)))
    names = {path.parent.name for path in root.glob("skills/*/*/SKILL.md")}
    upstream = Upstream(files, installed, before_import=True)
    return [check_upstream_skill(repo, ref, item, upstream, names) for item in directories]


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Find references that a copied skill cannot use.")
    parser.add_argument("directories", nargs="*", metavar="DIR", help="skill directories; default: each local copy")
    parser.add_argument("--checkout", action="append", default=[], metavar="KEY=PATH", help="path of a checkout")
    parser.add_argument("--repo", help="path of the upstream repository, to check skills before an import")
    parser.add_argument("--url", help="URL of the upstream repository, as in UPSTREAM.md")
    parser.add_argument("--ref", help="commit or branch in the upstream repository")
    args = parser.parse_args(argv)
    given = [bool(args.repo), bool(args.url), bool(args.ref)]
    if any(given) and not (all(given) and args.directories):
        parser.error("--repo, --url, and --ref go together, with at least one upstream directory")
    if args.repo and args.checkout:
        parser.error("--checkout is for the check of the local copies")
    if not all("=" in item for item in args.checkout):
        parser.error("--checkout needs KEY=PATH")
    return args


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    args = parse_args(argv)
    results = []
    if args.repo:
        try:
            results = run_upstream(root, args.repo, args.url, args.ref, args.directories)
        except CheckError as error:
            print(f"error: {error}", file=sys.stderr)
            return 3
    else:
        copies = read_copies(root)
        wanted = {(root / item).resolve() for item in args.directories}
        known = {(root / copy.directory).resolve() for copy in copies}
        if wanted - known:
            unknown = ", ".join(sorted(map(str, wanted - known)))
            print(f"error: no UPSTREAM.md in skills/<group>/<name>/ for: {unknown}", file=sys.stderr)
            return 2
        checkouts = {**read_checkouts(root / ".env"), **dict(item.split("=", 1) for item in args.checkout)}
        try:
            files = local_files(root)
        except CheckError as error:
            print(f"error: {error}", file=sys.stderr)
            return 3
        results = [
            check_copy(root, copy, copies, files, checkouts)
            for copy in copies
            if not wanted or (root / copy.directory).resolve() in wanted
        ]
    for result in results:
        if result.output or result.error:
            print(result.directory)
            for line in result.output + ([f"ERROR    {result.error}"] if result.error else []):
                # A file name from upstream can hold a line break or a terminal control character.
                print(f"  {re.sub(CONTROL_CHARACTER, '?', line)}")
            print()
    work = sum(len(result.output) for result in results)
    print(f"{len(results)} skills, {sum(r.references for r in results)} references, {work} need work")
    if any(result.error for result in results):
        return 3
    return 1 if work else 0


if __name__ == "__main__":
    # The output has names in other alphabets, which a Windows console encoding cannot always write.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
