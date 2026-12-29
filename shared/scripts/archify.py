"""Everything app-docs does with archify (github.com/tt-a1i/archify, Apache-2.0): guide pages from drafts, and diagram
specs drawn as an interactive HTML page and a static SVG.

`docs_tool.py pages` and `docs_tool.py diagrams --mode archify` use it. Install archify once per computer: `setup_check.py install archify`.
Needs Node 18+ and Chrome, Chromium or Edge. Python 3.8+, stdlib only.
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify_spec  # noqa: E402
import host  # noqa: E402
from diagram_layout import SpecError  # noqa: E402

# Pinned: archify changes every day, and a new version can move every box of a committed diagram.
# To update: change both, then look at the spec examples again. The npm package "archify" is another project.
VERSION = "3.5.0"
SHA256 = "beaf5f36a6d929fcc8bde223c71ead1480236e4d7345e633d905bf366fa7d1cc"
URL = "https://github.com/tt-a1i/archify/releases/download/v%s/archify.zip" % VERSION
DRAW_TIMEOUT = 180      # seconds, for one program: archify checks its drawing in a real browser
SVG_ENDING = ".archify.svg"
PAGE_PROGRAM = Path(__file__).resolve().parent / "archify_page.mjs"
TOO_SMALL = "viewer/projected-text-readability"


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


def build_page(draft, page, ask_buttons):
    """Write one guide page (HTML) from a draft in archify's one-page format. Returns what to correct in the draft, [] when
    the page is good; the page can be missing otherwise.

    ask_buttons: show archify's "Ask" buttons, which collect questions for an AI tool. The draft can hold `@details`
    lists, the popup texts of boxes that no step explains (archify_page.mjs). Raises ArchifyMissing when archify or Node
    isn't installed.
    """
    node, page = _node(), Path(page)
    written = _run([node, str(PAGE_PROGRAM), str(folder()), str(draft), str(page)] + (["--ask-buttons"] if ask_buttons else []), page.parent)
    try:
        problems = json.loads(written.stdout)
    except ValueError:
        return [_last_words(written)]
    if problems:
        return problems
    checked = _run(_program(node, "archify.mjs", "check", str(page), "--json"), page.parent)
    return [] if checked.returncode == 0 else ["archify refuses the page: %s" % _last_words(checked)]


def draw(names, specs, svg_dir, html_dir):
    """Draw these diagrams: {diagram id: {"images": [its SVG files, in reading order], "problems": [what to fix in its spec]}}.

    specs: {diagram id: spec} of the whole app, for the links between diagrams. A split flow has several files,
    `<id>.1.archify.svg` and so on; files of a part that no longer exists are deleted. A diagram with a problem is still
    written when archify could draw it. Raises ArchifyMissing when archify or Node isn't installed.
    """
    node = _node()
    svg_dir, html_dir = Path(svg_dir), Path(html_dir)
    for out_dir in (svg_dir, html_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
    result, pages = {}, {}
    for name in names:
        result[name] = {"images": [], "problems": []}
        try:
            pages[name] = archify_spec.convert(name, specs)
        except SpecError as error:
            result[name]["problems"].append(str(error))
        except (KeyError, TypeError, AttributeError) as error:
            result[name]["problems"].append("%s: the spec isn't in the format of diagrams §13 (%s: %s)" % (name, type(error).__name__, error))
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:       # each drawing starts a browser of its own
        drawn = {name: [pool.submit(_draw_one, node, page, diagram, html_dir, svg_dir) for page, diagram in diagrams.items()]
                 for name, diagrams in pages.items()}
    for name, parts in drawn.items():
        images = [svg_dir / (Path(page).stem + SVG_ENDING) for page in pages[name]]
        result[name] = {"images": [image for image in images if image.is_file()], "problems": [p for part in parts for p in part.result()]}
        _delete_old_parts(name, set(images), svg_dir)
        _delete_old_parts(name, {html_dir / page for page in pages[name]}, html_dir)
    return result


def _node():
    node = shutil.which("node")
    if not node or not (folder() / "bin" / "archify.mjs").is_file():
        raise ArchifyMissing("Node.js not found" if not node else "archify %s not installed" % VERSION)
    return node


def _delete_old_parts(name, current, out_dir):
    own = re.compile(re.escape(name) + r"(\.\d+)?(\.html|%s)" % re.escape(SVG_ENDING))
    for path in out_dir.iterdir():
        if own.fullmatch(path.name) and path not in current:
            path.unlink()


def _draw_one(node, name, diagram, html_dir, svg_dir):
    """Write one page and its SVG. Returns the problems, each starting with the file's name."""
    # a new folder each time: archify refuses to replace its own reports of an earlier run
    with tempfile.TemporaryDirectory(prefix="archify-") as temporary:
        page, svg = Path(temporary) / name, Path(temporary) / "diagram.svg"
        host.write_text(Path(temporary) / "diagram.json", json.dumps(diagram, ensure_ascii=False))
        done = _run(_program(node, "archify.mjs", "finalize", diagram["diagram_type"], "diagram.json", name, "--quality", "standard", "--json"), temporary)
        try:
            report = json.loads(done.stdout)
            problems = [] if report.get("ok") else _problems(report, diagram["diagram_type"])
        except ValueError:
            problems = [_last_words(done)]
        if page.is_file():
            exported = _run(_program(node, "export-svg.mjs", name, svg.name, "auto"), temporary)
            if svg.is_file():
                shutil.move(str(svg), str(svg_dir / (page.stem + SVG_ENDING)))
            else:
                problems.append("no SVG: %s" % _last_words(exported))
            shutil.move(str(page), str(html_dir / name))
        return ["%s: %s" % (page.stem, problem) for problem in problems]


def _program(node, name, *args):
    return [node, str(folder() / "bin" / name)] + list(args)


def _last_words(done):
    return (done.stderr or done.stdout).strip()[-300:] or "exit code %d" % done.returncode


def _run(command, cwd):
    try:
        return host.run(command, cwd=cwd, env=dict(os.environ, ARCHIFY_UPDATE_CHECK_DISABLED="1"), timeout=DRAW_TIMEOUT)
    except host.subprocess.TimeoutExpired:
        return host.subprocess.CompletedProcess(command, 1, "", "no result after %d seconds" % DRAW_TIMEOUT)


def _problems(report, diagram_type):
    messages = []
    for diagnostic in report.get("diagnostics", []):
        text = diagnostic.get("message", diagnostic.get("code", ""))
        if diagnostic.get("code") == TOO_SMALL:
            text = "the text is too small to read: %s" % (
                "split the flow with `phase` (diagrams §13), or shorten the labels" if diagram_type == "workflow" else "shorten the labels, or move the detail into notes")
        if text not in messages:
            messages.append(text)
    return messages or ["archify stopped at %s" % report.get("failedStage", "an unknown step")]
