#!/usr/bin/env python3
"""Checks what this computer needs for app-docs, by trying each program, and says how to install what is missing.

    python3 setup_check.py            what every run needs
    python3 setup_check.py drawio     also what `drawio` runs need
    python3 setup_check.py archify    also what `archify` runs need
    python3 setup_check.py install    install the code parser (tree-sitter) for the current user
    python3 setup_check.py install archify

`generate` and `update` run the same checks before they start any agent, so a missing program costs no tokens.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify  # noqa: E402
import code_index  # noqa: E402
import host  # noqa: E402

SAMPLE = ('<mxfile><diagram name="t"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
          '<mxCell id="2" value="ok" vertex="1" parent="1"><mxGeometry width="80" height="40" as="geometry"/></mxCell>'
          '</root></mxGraphModel></diagram></mxfile>')
ARCHIFY_SAMPLE = {"type": "sequence", "title": "Check", "participants": [{"id": "a"}, {"id": "b"}], "steps": [{"from": "a", "to": "b", "label": "ok"}]}
PARSER_PACKAGES = ["tree-sitter>=0.23,<1", "tree-sitter-go>=0.23,<1", "tree-sitter-java>=0.23,<1"]
FIX = {
    "code parser": "run in a terminal: `%s`" % host.terminal_command(Path(__file__).resolve(), "install"),
    "git": "`brew install git` (macOS), `sudo apt install git` (WSL, Ubuntu), `winget install Git.Git` (Windows)",
    "Python": "install Python 3.8 or later: python.org, or `winget install Python.Python.3.13` (Windows)",
    "Graphviz": "`brew install graphviz` (macOS), `sudo apt install graphviz` (WSL, Ubuntu), `winget install Graphviz.Graphviz` (Windows)",
    "draw.io": "`brew install --cask drawio` (macOS), `winget install JGraph.Draw` (Windows; WSL uses the Windows one)",
    "draw.io skill": "`npx skills add Agents365-ai/drawio-skill -g`",
    "Node.js": "install version 18 or later: `brew install node` (macOS), `sudo pacman -S nodejs` (Arch), `winget install OpenJS.NodeJS` (Windows)",
    "archify": "run in a terminal: `%s`" % host.terminal_command(Path(__file__).resolve(), "install", "archify"),
    "archify drawing": "archify checks each diagram in a browser. Install Chrome or Chromium where this script runs (`sudo pacman -S chromium` on Arch), "
                       "or set ARCHIFY_CHROME to its path",
}


def base_problems():
    """[(name, what is wrong)] for each thing that every run needs and this computer doesn't have."""
    found = []
    if sys.version_info < (3, 8):
        found.append(("Python", "this is %d.%d" % sys.version_info[:2]))
    if not _works(["git", "--version"]):
        found.append(("git", "not found"))
    return found


def parser_problems():
    """The same for repos with Go or Java code, whose code index needs tree-sitter."""
    try:
        code_index.load_parsers()
    except code_index.ParserMissing as error:
        return [("code parser", "not installed for Python %d.%d (%s)" % (sys.version_info[0], sys.version_info[1], error))]
    return []


def install_parser():
    """Put tree-sitter in the plugin's own folder. Returns pip's exit code."""
    target = host.python_libraries()
    target.mkdir(parents=True, exist_ok=True)
    code = host.subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "--target", str(target)] + PARSER_PACKAGES).returncode
    if code:
        print("\nThe installation failed. The parser needs Python 3.9 or later. If Python has no pip: `sudo apt install python3-pip` (WSL, Ubuntu). "
              "Behind a company proxy, set HTTPS_PROXY or pip's index-url first.")
    return code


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


def archify_problems():
    """The same for `archify` runs."""
    node = host.shutil.which("node")
    version = host.run([node, "--version"], timeout=30).stdout.strip() if node else ""
    if not node or int(version.lstrip("v").split(".")[0] or 0) < 18:
        return [("Node.js", "this is %s" % version if version else "not found")]
    with tempfile.TemporaryDirectory() as folder:
        try:
            wrong = archify.draw(["check"], {"check": ARCHIFY_SAMPLE}, folder, folder)["check"]["problems"]
        except archify.ArchifyMissing as error:
            return [("archify", str(error))]
    return [("archify drawing", "; ".join(wrong))] if wrong else []


def install_archify():
    """Returns an exit code, like install_parser."""
    try:
        archify.install()
    except OSError as error:
        print("The installation failed: %s\nBehind a company proxy, set HTTPS_PROXY first." % error)
        return 1
    return 0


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
    if sys.argv[1:] not in ([], ["drawio"], ["archify"], ["install"], ["install", "archify"]):
        sys.exit(__doc__)
    if sys.argv[1:] == ["install"] and install_parser() or sys.argv[1:] == ["install", "archify"] and install_archify():
        sys.exit(1)
    import pipeline     # here, because pipeline imports this module
    names, found = ["Python", "git", "code parser"], base_problems() + parser_problems()
    if sys.argv[1:] == ["drawio"]:
        names += ["draw.io skill", "Graphviz", "draw.io"]
        found += drawio_problems(pipeline.find_skill(Path.cwd(), "*drawio*"))
    if "archify" in sys.argv[1:]:
        wrong = archify_problems()
        names += [wrong[0][0]] if wrong else ["Node.js", "archify", "archify drawing"]
        found += wrong
    for name in names:
        print("%-14s %s" % (name, "PROBLEM" if name in dict(found) else "ok"))
    if not pipeline.find_skill(Path.cwd(), "humanizer-indonesia"):
        print("humanizer      not installed (optional): the plugin uses its own shorter rules")
    if found:
        print("\n" + explain(found))
        sys.exit(1)


if __name__ == "__main__":
    main()
