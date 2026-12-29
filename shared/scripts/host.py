"""What differs between macOS, Linux, WSL and Windows, in one place: text encoding, line endings, and how to write a command for a shell. Python 3.8+ stdlib only.
"""
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

WINDOWS = os.name == "nt"


def print_utf8():
    """Make this process print UTF-8. Call it first in every script: Windows pipes use the old code page otherwise,
    and printing an arrow or an ellipsis stops the script."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):      # a test can replace the stream
            stream.reconfigure(encoding="utf-8")


def run(command, **options):
    """subprocess.run with the output captured as UTF-8 text, whatever the computer's locale is, and no stdin
    (unless `input` is given), so a program that asks something can't hang the run."""
    options.setdefault("env", dict(os.environ, PYTHONUTF8="1"))     # for scripts of other skills
    if "input" not in options:
        options.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", **options)


def write_text(path, text):
    """Write UTF-8 with LF line endings, so the same docs give the same file on every computer."""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def python_in_bash():
    """How Claude's shell starts Python. On Windows that shell is Git Bash, and `python3` there is often only the
    Microsoft Store placeholder."""
    return shlex.quote(Path(sys.executable).as_posix()) if WINDOWS else "python3"


def bash_command(script, *args):
    """A command line for Claude's shell. Paths get forward slashes: bash would drop the backslashes."""
    return " ".join([python_in_bash()] + [shlex.quote(Path(a).as_posix() if isinstance(a, Path) else a) for a in (Path(script),) + args])


def terminal_command(script, *args):
    """A command line for the user's own terminal: PowerShell or cmd on Windows, a POSIX shell elsewhere."""
    if WINDOWS:
        # starts with a bare word: PowerShell prints a quoted path instead of running it
        return " ".join(["py -3" if shutil.which("py") else "python"] + ['"%s"' % a if " " in str(a) else str(a) for a in (script,) + args])
    return " ".join(shlex.quote(str(a)) for a in (sys.executable, script) + args)


def python_libraries():
    """The plugin's own folder for Python packages, per user and Python version: a system Python often refuses
    `pip install`, and the packages hold compiled code for one version."""
    return Path.home() / ".app-docs" / ("python%d.%d" % sys.version_info[:2])
