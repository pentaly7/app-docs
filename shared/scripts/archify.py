"""Everything app-docs does with archify (github.com/tt-a1i/archify, Apache-2.0): it writes the HTML of a guide page from
its draft. Install archify once per computer: `setup_check.py install archify`. Needs Node 18+. Python 3.8+, stdlib only.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host  # noqa: E402

# Pinned: archify changes every day, and a new version can move every box of a page.
# To update: change both, then build the pages of references/page-examples and look at them. The npm package "archify" is another project.
VERSION = "3.5.0"
SHA256 = "beaf5f36a6d929fcc8bde223c71ead1480236e4d7345e633d905bf366fa7d1cc"
URL = "https://github.com/tt-a1i/archify/releases/download/v%s/archify.zip" % VERSION
TIMEOUT = 180       # seconds, for one program
PAGE_PROGRAM = Path(__file__).resolve().parent / "archify_page.mjs"


class ArchifyMissing(Exception):
    pass


def folder():
    return Path.home() / ".app-docs" / ("archify-" + VERSION)


def install():
    """Download the pinned release into the plugin's own folder. Raises OSError when the download fails or isn't the pinned file."""
    target = folder()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(target.parent)) as temporary:
        archive = Path(temporary) / "archify.zip"
        with urllib.request.urlopen(URL, timeout=60) as response, open(archive, "wb") as fh:
            shutil.copyfileobj(response, fh)
        found = hashlib.sha256(archive.read_bytes()).hexdigest()
        if found != SHA256:
            raise OSError("the downloaded file isn't archify %s (SHA-256 %s)" % (VERSION, found))
        with zipfile.ZipFile(archive) as release:
            release.extractall(temporary)
        shutil.rmtree(target, ignore_errors=True)
        (Path(temporary) / "archify").rename(target)


def build_page(draft, page, ask_buttons, note="", warning="", group_names=None):
    """Write one guide page (HTML) from a draft in archify's one-page format. Returns what to correct in the draft, [] when
    the page is good; the page can be missing otherwise.

    ask_buttons: show archify's "Ask" buttons, which collect questions for an AI tool. note, warning: plain text for below
    the title. The draft can hold `@details` lists, the popup texts of boxes that no step explains, and `@groups` lists, the
    frames of an architecture (archify_page.mjs). group_names: {box type: name}, the frames of one without that list. Raises ArchifyMissing when archify or Node
    isn't installed.
    """
    node, page = _node(), Path(page)
    written = _run([node, str(PAGE_PROGRAM), str(folder()), str(draft), str(page),
                    json.dumps({"askButtons": ask_buttons, "note": note, "warning": warning, "groupNames": group_names or {}})], page.parent)
    try:
        problems = json.loads(written.stdout)
    except ValueError:
        return [_last_words(written)]
    if problems:
        return problems
    checked = _run(_program(node, "archify.mjs", "check", str(page), "--json"), page.parent)
    return [] if checked.returncode == 0 else ["archify refuses the page: %s" % _last_words(checked)]


def _node():
    node = shutil.which("node")
    if not node or not (folder() / "bin" / "archify.mjs").is_file():
        raise ArchifyMissing("Node.js not found" if not node else "archify %s not installed" % VERSION)
    return node


def _program(node, name, *args):
    return [node, str(folder() / "bin" / name)] + list(args)


def _last_words(done):
    return (done.stderr or done.stdout).strip()[-300:] or "exit code %d" % done.returncode


def _run(command, cwd):
    try:
        return host.run(command, cwd=cwd, env=dict(os.environ, ARCHIFY_UPDATE_CHECK_DISABLED="1"), timeout=TIMEOUT)
    except host.subprocess.TimeoutExpired:
        return host.subprocess.CompletedProcess(command, 1, "", "no result after %d seconds" % TIMEOUT)


