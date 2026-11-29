---
name: find-python
description: Finds uv or a Python interpreter on macOS, Linux, or Windows, and gives the command that runs a Python script with it. Use when you must run a Python script and `uv`, `python3`, `python`, or `py` is not found or does not work, when another skill tells you to find Python, or when the user asks where uv or Python is installed.
---

# Find Python

Use this skill to run a Python script when the usual command is not found or
does not work. Find a program that works, then run the script with it.

`SCRIPT` is the path of the script, and `ARGS` are its arguments. Quote each
path that has a space.

## Commands to try

Try the commands for the system in this order, and use the first one that starts
the script:

1. Any system, when uv is installed: `uv run --no-project --script SCRIPT ARGS`
2. Windows: `py -3 SCRIPT ARGS`, then `python SCRIPT ARGS`
3. macOS and Linux: `python3 SCRIPT ARGS`, then `python SCRIPT ARGS`

A command can be on the `PATH` and still not work. On Windows, `python` and
`python3` can be Microsoft Store stubs that print "Python was not found". When a
command fails before the script starts, try the next one.

The two uv options make the command correct for every script:

- `--script` runs the file as a Python script, with or without a `.py`
  extension. Without it, uv tries to start a file that has no extension as a
  program.
- `--no-project` stops uv from the setup of a project. Without it, uv 0.13.10
  creates `.venv` and `uv.lock` in a project when the script is inside that
  project and has no inline metadata. uv can print a warning that it found no
  project. The script still runs.

Inline metadata is a comment block near the top of the script that starts with
`# /// script`. When the script has it, uv also uses a Python version that the
script accepts, and it installs the packages that the script lists.

A system Python has only the packages that are installed for it. If the script
needs a package or a minimum Python version, check that first, for example with
`python3 --version`.

## Find the program

The shell of an agent can have a shorter `PATH` than the terminal of the user.
When a command is not found, look for the program and run it by its full path.
To list what the `PATH` has, run `which -a uv python3` on macOS and Linux. On
Windows, run `where.exe uv py python`, and `py -0p` lists the installed Python
versions. These are the default locations:

- **macOS**
  - uv: `~/.local/bin/uv` (the uv installer, or pipx), `/opt/homebrew/bin/uv`
    (Homebrew on Apple silicon), `/usr/local/bin/uv` (Homebrew on Intel),
    `/opt/local/bin/uv` (MacPorts).
  - Python: `/opt/homebrew/bin/python3` or `/usr/local/bin/python3` (Homebrew or
    the python.org installer), `/opt/local/bin/python3.X` (MacPorts; `X` is the
    minor version, and `python3` is there only after `port select`),
    `~/.pyenv/shims/python3` (pyenv), and `/usr/bin/python3`. The last one works
    only when Xcode or its Command Line Tools are installed.
- **Linux**
  - uv: `~/.local/bin/uv` (the uv installer, or pipx), `/usr/bin/uv` (a package
    of the system: pacman, dnf, apk, or apt on Debian 14 and Ubuntu 26.10 or
    later), `/usr/local/bin/uv`, and `/snap/bin/uv` or `/snap/bin/astral-uv.uv`
    (the snap `astral-uv`).
  - Python: `/usr/bin/python3` (a package of the system),
    `/usr/local/bin/python3` (built from source), `~/.pyenv/shims/python3`
    (pyenv). Many systems have `python3` and no `python`.
- **Windows**
  - uv: `%USERPROFILE%\.local\bin\uv.exe` (the uv installer, or pipx),
    `%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe` (WinGet),
    `%USERPROFILE%\scoop\shims\uv.exe` (Scoop),
    `C:\ProgramData\chocolatey\bin\uv.exe` (Chocolatey).
  - Python launcher: `C:\Windows\py.exe`,
    `%LOCALAPPDATA%\Programs\Python\Launcher\py.exe`, or
    `%LOCALAPPDATA%\Microsoft\WindowsApps\py.exe`.
  - Python: `%LOCALAPPDATA%\Programs\Python\Python3XX\python.exe` or
    `C:\Program Files\Python3XX\python.exe` (the python.org installer, also
    through WinGet), `C:\Python3XX\python.exe` (Chocolatey), or
    `%USERPROFILE%\scoop\shims\python.exe` (Scoop). `3XX` is the version, for
    example `Python312`.
  - `%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe` can be a real Python, or a
    stub that only prints a message. Run it to find out.
  - These paths have the `cmd.exe` form. In PowerShell, write `$env:USERPROFILE`
    for `%USERPROFILE%`, and put `&` before a path in quotes. In Git Bash, write
    `$USERPROFILE` and forward slashes.
- **Any system**
  - uv from Cargo, or from the uv installer before uv 0.5, is in `~/.cargo/bin`.
    uv from `pip install uv` is in the `bin` directory of that Python or virtual
    environment (`Scripts` on Windows). uv from `pip install --user uv` is in
    the scripts directory of the user: `~/.local/bin` on Linux,
    `~/Library/Python/3.X/bin` on macOS, and
    `%APPDATA%\Python\Python3XX\Scripts` on Windows. The variable
    `UV_INSTALL_DIR` changes the directory of the uv installer.
  - Python from conda is in the `bin` directory of the conda installation, for
    example `~/miniconda3/bin/python3` (the installation directory itself on
    Windows).

Look for uv first. uv finds a Python by itself, and by default it downloads one
when none is installed.

## When nothing works

Tell the user which commands you tried and what each one printed. A command can
fail for a reason other than a missing program. For example, uv cannot download
a Python, or the Python that is installed is older than the script needs.

Say that uv and Python were not found only when you looked in the locations
above and found neither. The uv installer is at
<https://docs.astral.sh/uv/getting-started/installation/>. Do not install uv or
Python without a request from the user.
