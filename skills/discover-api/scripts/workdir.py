"""Create and delete the private run directory of the discover-api skill.

Usage:
    python scripts/workdir.py start
    python scripts/workdir.py clean

``start`` creates ``.discover-api/`` in the current directory. Only the
user can read the directory. It gets a marker file, a ``.gitignore`` that
makes Git ignore every file in it, and a copy of the JavaScript assets of the
skill. A browser tool that reads files only below the workspace can then load
the assets. ``start`` first deletes a run directory that is already there,
with the files of the earlier run. It refuses when that directory holds a
file that the skill did not make, for example a HAR file of the user.
``clean`` deletes the directory with each file in it.

The rows file and the request file of a run are in this directory. The
request file holds the login values of a browser session. The other scripts
of the skill write and read such a file only in a directory that has the
marker file, and ``clean`` deletes only such a directory.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

NAME = ".discover-api"
MARKER = ".discover-api-run"
ASSETS = Path(__file__).resolve().parent.parent / "assets"
# The entries of a run directory that the skill makes.
OWN_FILES = {MARKER, ".gitignore", "assets", "rows.json", "request.json"}


class RefusalError(ValueError):
    """A problem with a fixed message. The message has no value from a
    captured request, so a script can print it."""


def is_run_dir(folder: Path) -> bool:
    """Whether ``folder`` is a directory that ``start`` created."""
    marker = folder / MARKER
    return folder.is_dir() and marker.is_file() and not marker.is_symlink()


def run_file(path: Path) -> Path:
    """The real location of ``path``, if it is directly in a run directory.

    Links are followed first, so a link that leads out of a run directory
    is refused.
    """
    resolved = path.resolve()
    if not is_run_dir(resolved.parent):
        raise RefusalError(f"{path} is not in a {NAME}/ directory that workdir.py created")
    return resolved


def load_object(text: str) -> Any:
    """The JSON object in ``text``. A browser tool can wrap a saved result in
    other text, so this reads from the first ``{`` to the last ``}``.

    >>> load_object('Result:\\n{"method": "GET"}\\n')
    {'method': 'GET'}
    >>> try:
    ...     load_object("no object")
    ... except RefusalError as error:
    ...     print(error)
    no JSON object in the file
    """
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise RefusalError("no JSON object in the file")
    return json.loads(text[start : end + 1])


def own_folder(root: Path) -> Path:
    """``root/.discover-api``. Raises RefusalError when something is there that
    ``start`` did not create, or when it is a link to another place."""
    folder = root / NAME
    if not folder.exists() and not folder.is_symlink():
        return folder
    if folder.resolve() != root.resolve() / NAME or not is_run_dir(folder):
        raise RefusalError(f"{NAME} exists and workdir.py did not create it; move it away first")
    return folder


def start(root: Path) -> Path:
    """Create the run directory in ``root`` and copy the assets into it. A
    run directory that is already there is deleted first, so no file or link
    of an earlier run stays. It is not deleted when it holds a file that the
    skill did not make, for example a HAR file of the user."""
    folder = own_folder(root)
    if folder.exists():
        others = [entry for entry in folder.iterdir() if entry.name not in OWN_FILES]
        if others:
            raise RefusalError(
                f"{NAME} holds {len(others)} other file(s), for example a HAR file. "
                "Use the directory as it is, move the files away, or delete all with 'workdir.py clean'."
            )
        shutil.rmtree(folder)
    folder.mkdir(mode=0o700)
    (folder / MARKER).write_text("", encoding="utf-8")
    (folder / ".gitignore").write_text("*\n", encoding="utf-8")
    assets = folder / "assets"
    assets.mkdir()
    for source in sorted(ASSETS.glob("*.js")):
        shutil.copyfile(source, assets / source.name)
    return folder


def clean(root: Path) -> bool:
    """Delete the run directory in ``root``. False when there is none."""
    folder = own_folder(root)
    if not folder.exists():
        return False
    shutil.rmtree(folder)
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=["start", "clean"])
    args = parser.parse_args(argv)
    try:
        if args.command == "clean":
            print(f"deleted {NAME}/" if clean(Path.cwd()) else f"no {NAME}/ here")
            return 0
        folder = start(Path.cwd())
    except RefusalError as error:
        print(f"workdir: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"workdir: failed with {type(error).__name__}", file=sys.stderr)
        return 2
    print(f"run directory: {NAME}")
    for asset in sorted((folder / "assets").glob("*.js")):
        print(f"asset: {NAME}/assets/{asset.name}")
    print(f"rows file: {NAME}/rows.json")
    print(f"request file: {NAME}/request.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
