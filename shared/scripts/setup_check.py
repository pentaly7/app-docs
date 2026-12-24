#!/usr/bin/env python3
"""Checks what this computer needs for app-docs, by trying each program, and says how to install what is missing.

    python3 setup_check.py            what every run needs
    python3 setup_check.py drawio     also what `drawio` runs need

`generate` and `update` run the same checks before they start any agent, so a missing program costs no tokens.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host  # noqa: E402

SAMPLE = ('<mxfile><diagram name="t"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
          '<mxCell id="2" value="ok" vertex="1" parent="1"><mxGeometry width="80" height="40" as="geometry"/></mxCell>'
          '</root></mxGraphModel></diagram></mxfile>')
FIX = {
    "git": "`brew install git` (macOS), `sudo apt install git` (WSL, Ubuntu), `winget install Git.Git` (Windows)",
    "Python": "install Python 3.8 or later: python.org, or `winget install Python.Python.3.13` (Windows)",
    "Graphviz": "`brew install graphviz` (macOS), `sudo apt install graphviz` (WSL, Ubuntu), `winget install Graphviz.Graphviz` (Windows)",
    "draw.io": "`brew install --cask drawio` (macOS), `winget install JGraph.Draw` (Windows; WSL uses the Windows one)",
    "draw.io skill": "`npx skills add Agents365-ai/drawio-skill -g`",
}


def base_problems():
    """[(name, what is wrong)] for each thing that every run needs and this computer doesn't have."""
    found = []
    if sys.version_info < (3, 8):
        found.append(("Python", "this is %d.%d" % sys.version_info[:2]))
    if not _works(["git", "--version"]):
        found.append(("git", "not found"))
    return found


def drawio_problems(skill):
    """The same for `drawio` runs. `skill` is the folder of the draw.io skill, or None when it isn't installed."""
    found = [] if skill else [("draw.io skill", "not found")]
    dot = host.find_dot()
    if not dot:
        found.append(("Graphviz", "not found"))
    elif not _works([dot, "-Tjson"], input="digraph { a -> b }"):
        found.append(("Graphviz", "%s doesn't draw a graph" % dot))
    drawio = host.find_drawio()
    if not drawio:
        found.append(("draw.io", "not found"))
    else:
        with tempfile.TemporaryDirectory() as folder:       # installed isn't enough: it can fail without a display
            source = Path(folder) / "check.drawio"
            host.write_text(source, SAMPLE)
            error = host.export_diagram(drawio, source, Path(folder) / "check.svg", "svg")
        if error:
            found.append(("draw.io", "%s can't export a diagram: %s" % (drawio, error)))
    return found


def explain(found):
    """The problems as lines for the user, each with its fix."""
    return "\n".join("- %s: %s. Fix: %s" % (name, wrong, FIX[name]) for name, wrong in found)


def _works(command, **options):
    try:
        return host.run(command, timeout=30, **options).returncode == 0
    except (OSError, host.subprocess.TimeoutExpired):
        return False


def main():
    host.print_utf8()
    if sys.argv[1:] not in ([], ["drawio"]):
        sys.exit(__doc__)
    import pipeline     # here, because pipeline imports this module
    names, found = ["Python", "git"], base_problems()
    if sys.argv[1:]:
        names += ["draw.io skill", "Graphviz", "draw.io"]
        found += drawio_problems(pipeline.find_skill(Path.cwd(), "*drawio*"))
    for name in names:
        print("%-14s %s" % (name, "PROBLEM" if name in dict(found) else "ok"))
    if not pipeline.find_skill(Path.cwd(), "humanizer-indonesia"):
        print("humanizer      not installed (optional): the plugin uses its own shorter rules")
    if found:
        print("\n" + explain(found))
        sys.exit(1)


if __name__ == "__main__":
    main()
