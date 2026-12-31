"""What the tests share about guides that are pages: an app with drafts, and an archify that builds any draft at once."""
import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import archify  # noqa: E402
import host  # noqa: E402
import page_facts  # noqa: E402

# Many tests run the scripts with another home folder, where the code parser isn't installed.
os.environ["PYTHONPATH"] = str(host.python_libraries())
# The page is a copy of its draft with the options at the end, and a draft with the word BROKEN has a problem. test_guide_pages.py uses the real archify.
FAKE_NODE = """#!/bin/sh
case "$1" in
--version) echo v20.0.0 ;;
*archify_page.mjs) { cat "$3"; echo "$5"; } > "$4"; if grep -q BROKEN "$3"; then echo '["line 1: BROKEN"]'; else echo '[]'; fi ;;
esac
"""


def fake_computer():
    """The environment of a computer with a fake archify and an empty home folder."""
    home = Path(tempfile.mkdtemp(prefix="docgen-home-"))
    atexit.register(shutil.rmtree, home, ignore_errors=True)
    program = home / ".app-docs" / archify.folder().name / "bin" / "archify.mjs"
    program.parent.mkdir(parents=True)
    program.write_text("", encoding="utf-8")
    (home / "bin").mkdir()
    (home / "bin/node").write_text(FAKE_NODE, encoding="utf-8")
    (home / "bin/node").chmod(0o755)
    return dict(os.environ, HOME=str(home), USERPROFILE=str(home), PATH=str(home / "bin") + os.pathsep + os.environ["PATH"])


COMPUTER = fake_computer()


def start_page(guide, title, text, setup=""):
    """The draft of a start page, with every table that the guide must have."""
    names = {"config": "config", "flow-index": "flows", "response-codes": "rc", "log-index": "logs", "data-tables": "data-tables"}
    out = ["# %s: what does it do? {#start}" % title, "", text, "", '@answer scope="%s"' % title, ""]
    for table in page_facts.SHOWN[guide]:
        out += ["## %s {#%s}" % (table, names.get(table, table.replace(":", "-"))), "", "@from-facts %s" % table, ""]
    return "\n".join(out + ["## Setup {#setup}", "", setup or "Text.", ""])


DIAGRAMS = '@sequence id=calls title="Calls"\n| caller | app | request |\n\n@workflow id=steps title="Steps"\n| start1 | Start | frontend |\n'


def flow_page(flow_id, text):
    return "# %s {#%s}\n\nWhat it does.\n\n## Flow {#flow}\n\n%s\n\n%s" % (flow_id, flow_id, text, DIAGRAMS)


def write_pages(repo, app_id, user, dev):
    """`user` and `dev`: {page name: text}."""
    for guide, pages in (("user", user), ("dev", dev)):
        for page, text in pages.items():
            path = Path(repo) / "docs" / app_id / "pages" / guide / (page + ".archify.md")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")


def read_page(repo, app_id, guide, page="index"):
    return (Path(repo) / "docs" / app_id / "pages" / guide / (page + ".archify.md")).read_text(encoding="utf-8")


def write_json(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content), encoding="utf-8")
