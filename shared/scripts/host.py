"""What differs between macOS, Linux, WSL and Windows, in one place: text encoding, line endings, where outside
programs are installed, and how to write a command for a shell. Python 3.8+ stdlib only.
"""
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
# Installers on Windows don't put these on PATH, and an app started from the macOS Dock doesn't get Homebrew's PATH.
DOT_PLACES = ("{ProgramFiles}/Graphviz/bin/dot.exe", "{ProgramFiles(x86)}/Graphviz/bin/dot.exe",
              "/opt/homebrew/bin/dot", "/usr/local/bin/dot")
DRAWIO_PLACES = ("{ProgramFiles}/draw.io/draw.io.exe", "{ProgramFiles(x86)}/draw.io/draw.io.exe",
                 "{LOCALAPPDATA}/Programs/draw.io/draw.io.exe", "/Applications/draw.io.app/Contents/MacOS/draw.io",
                 "/mnt/c/Program Files/draw.io/draw.io.exe", "/mnt/c/Program Files (x86)/draw.io/draw.io.exe")
EXPORT_TIMEOUT = 120    # seconds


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


def find_dot():
    """Graphviz's dot, or None."""
    return _find(("dot",), DOT_PLACES)


def find_drawio():
    """The draw.io desktop program, or None. Under WSL this can be the Windows one."""
    return _find(("drawio", "draw.io"), DRAWIO_PLACES)


def _find(names, places):
    for name in names:
        if shutil.which(name):
            return shutil.which(name)
    for place in places:
        if place.startswith("{"):
            variable, _, rest = place[1:].partition("}")
            if not os.environ.get(variable):
                continue
            place = os.environ[variable] + rest
        if Path(place).is_file():
            return place
    return None


def export_diagram(drawio, source, target, kind):
    """Export a .drawio file as "svg" (with the diagram inside, so it stays editable) or "png".
    Returns None, or what went wrong."""
    try:
        done = run([drawio, "-x", "-f", kind] + (["-e"] if kind == "svg" else []) +
                   ["-o", _native(drawio, target), _native(drawio, source)], timeout=EXPORT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)
    if done.returncode == 0 and Path(target).exists():
        return None
    return (done.stderr or done.stdout).strip()[-300:] or "exit code %d, no file" % done.returncode


def _native(drawio, path):
    # the Windows draw.io under WSL needs Windows paths
    if str(drawio).lower().endswith(".exe") and shutil.which("wslpath"):
        return run(["wslpath", "-w", str(path)]).stdout.strip()
    return str(path)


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
