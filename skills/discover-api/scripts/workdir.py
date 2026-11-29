"""Create and delete the private run directory of the discover-api skill.

Usage:
    python scripts/workdir.py start [--dir PATH]
    python scripts/workdir.py clean [--dir PATH]

``start`` creates ``.discover-api/`` in the current directory, or in the
directory ``PATH``, which it creates when it is missing. Only the user can
read the directory, except on Windows with a Python release that ignores
the mode of a new directory; ``start`` then prints a note. The directory
gets a marker file, a ``.gitignore`` that makes Git ignore every file in
it, a copy of the JavaScript assets of the skill, and
``assets/install-hook.js``, a short loader with the absolute path of the
copy of the hook. A browser tool that reads files only below the workspace
can then run the loader. ``start`` first deletes a run directory that is
already there, with the files of the earlier run. It refuses when that
directory holds a file that the skill did not make, for example a HAR file
of the user. ``clean`` deletes the directory with each file in it. It never
deletes ``PATH`` itself.

``start`` prints the path of each file with ``/`` as the separator on each
system. The paths are relative to the current directory when ``PATH`` is
relative or not given, and absolute when ``PATH`` is absolute. A browser
tool resolves a relative path against its own workspace root, so run this
script with that root as the current directory, and keep ``PATH`` below it.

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
HOOK = "capture-hook.js"
LOADER = "install-hook.js"
# The code that a browser tool runs to put the hook into a tab. The reply of
# the tool repeats the code that it ran, so the loader is short: Playwright
# reads the hook file itself, from the absolute path at ``%s``.
LOADER_CODE = """async (page) => {
   await page.addInitScript({ path: %s });
   return { hook: "in each page that this tab loads from now on", inThisPage: await page.evaluate(() => Boolean(window.__apiHook)) };
}
"""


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
    """Create the run directory in ``root``, copy the assets into it, and
    write the loader of the hook. A run directory that is already there is
    deleted first, so no file or link of an earlier run stays. It is not
    deleted when it holds a file that the skill did not make, for example a
    HAR file of the user."""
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
    # A JSON string is also a JavaScript string. The path has "/" on each
    # system, so it has no backslash that JavaScript could read as an escape.
    hook = json.dumps((assets / HOOK).resolve().as_posix())
    (assets / LOADER).write_text(LOADER_CODE % hook, encoding="utf-8")
    return folder


def only_user_can_read(platform: str = sys.platform, version: tuple[int, int, int] = sys.version_info[:3]) -> bool:
    """Whether ``mkdir(mode=0o700)`` limits a new directory to the user. On
    Windows, a Python release before the fix for CVE-2024-4030 ignores the
    mode, and the directory gets the access rights of its parent.

    >>> only_user_can_read("linux", (3, 9, 0)), only_user_can_read("win32", (3, 13, 0))
    (True, True)
    >>> only_user_can_read("win32", (3, 12, 3)), only_user_can_read("win32", (3, 12, 4))
    (False, True)
    """
    first_fixed = {(3, 9): 20, (3, 10): 15, (3, 11): 10, (3, 12): 4}
    return platform != "win32" or version >= (3, 13, 0) or version[2] >= first_fixed.get(version[:2], sys.maxsize)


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
    parser.add_argument(
        "--dir", type=Path, default=Path(), metavar="PATH", help="directory that holds the run directory"
    )
    args = parser.parse_args(argv)
    # The path to print: relative to the current directory when --dir is
    # relative. An absolute --dir stays absolute; it can be on another drive.
    shown = (args.dir / NAME).as_posix()
    try:
        if args.command == "clean":
            print(f"deleted {shown}/" if clean(args.dir) else f"no {shown}/ here")
            return 0
        args.dir.mkdir(parents=True, exist_ok=True)
        start(args.dir)
    except RefusalError as error:
        print(f"workdir: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"workdir: failed with {type(error).__name__}", file=sys.stderr)
        return 2
    print(f"run directory: {shown}")
    print(f"hook loader: {shown}/assets/{LOADER}")
    print(f"rows file: {shown}/rows.json")
    print(f"request file: {shown}/request.json")
    if not only_user_can_read():
        print(
            "note: this Python version on Windows gives the directory the access rights of the workspace. "
            "Another account of this computer that can read the workspace can also read the directory."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
