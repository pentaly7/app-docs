#!/usr/bin/env python3
"""Checks what this computer needs for app-docs, by trying each program, and says how to install what is missing.

    python3 setup_check.py            check
    python3 setup_check.py install    install the code parser (tree-sitter) and archify for the current user

`generate` and `update` run the same checks before they start any agent, so a missing program costs no tokens.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify  # noqa: E402
import code_index  # noqa: E402
import host  # noqa: E402

PARSER_PACKAGES = ["tree-sitter>=0.23,<1", "tree-sitter-go>=0.23,<1", "tree-sitter-java>=0.23,<1"]
FIX = {
    "code parser": "run in a terminal: `%s`" % host.terminal_command(Path(__file__).resolve(), "install"),
    "git": "`brew install git` (macOS), `sudo apt install git` (WSL, Ubuntu), `winget install Git.Git` (Windows)",
    "Python": "install Python 3.8 or later: python.org, or `winget install Python.Python.3.13` (Windows)",
    "Node.js": "install version 18 or later: `brew install node` (macOS), `sudo pacman -S nodejs` (Arch), `winget install OpenJS.NodeJS` (Windows)",
    "archify": "run in a terminal: `%s`" % host.terminal_command(Path(__file__).resolve(), "install"),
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


def archify_problems():
    """The same for archify, which writes the guide pages."""
    node = host.shutil.which("node")
    version = host.run([node, "--version"], timeout=30).stdout.strip() if node else ""
    if not node or int(version.lstrip("v").split(".")[0] or 0) < 18:
        return [("Node.js", "this is %s" % version if version else "not found")]
    with tempfile.TemporaryDirectory() as folder:
        draft = Path(folder) / "check.archify.md"
        host.write_text(draft, "# Check {#check}\n\nIt works.\n\n## Does it work? {#works}\n\nYes.\n")
        try:
            wrong = archify.build_page(draft, Path(folder) / "check.html", ask_buttons=False)
        except archify.ArchifyMissing as error:
            return [("archify", str(error))]
    return [("archify", "it can't write a page: %s" % "; ".join(wrong))] if wrong else []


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
    if sys.argv[1:] not in ([], ["install"]):
        sys.exit(__doc__)
    if sys.argv[1:] == ["install"] and (install_parser() or install_archify()):
        sys.exit(1)
    import pipeline     # here, because pipeline imports this module
    names, found = ["Python", "git", "code parser", "Node.js", "archify"], base_problems() + parser_problems() + archify_problems()
    for name in names:
        print("%-14s %s" % (name, "PROBLEM" if name in dict(found) else "ok"))
    if not pipeline.find_skill(Path.cwd(), "humanizer-indonesia"):
        print("humanizer      not installed (optional): the plugin uses its own shorter rules")
    if found:
        print("\n" + explain(found))
        sys.exit(1)


if __name__ == "__main__":
    main()
