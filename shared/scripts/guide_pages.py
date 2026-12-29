"""Builds an app's guides as HTML pages: one flat folder per guide, which opens from disk and from any web server.

The drafts are docs/<app>/pages/user/*.archify.md (User Guide) and docs/<app>/pages/dev/*.archify.md (Dev Guide), one per
page; `index` is the start page. How to write one: references/page-guide.md. `docs_tool.py pages` uses this.
Python 3.8+, stdlib only.
"""
import html
import os
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify  # noqa: E402
import docs_tool as dt  # noqa: E402

# Operators would take archify's "Ask" buttons for a way to reach a person; developers can use them with an AI tool.
GUIDES = {"user": {"ask_buttons": False}, "dev": {"ask_buttons": True}}
DRAFT_ENDING = ".archify.md"
START_PAGE = "index"
LINK_RE = re.compile(r'<a class="local-page-link" href="([^"#]+)(?:#([^"]*))?"')


def folder(repo, app_id, guide):
    """Where the drafts of a guide are. Not docs/<app>/dev: that folder means that the Markdown guide is split."""
    return Path(repo) / dt.DOCS_DIR / app_id / "pages" / guide


def build(repo, app_id, guide, out, only=None):
    """Build one guide ("user" or "dev") into the folder `out`: {page name: [what to correct in its draft]}.

    `out` is replaced only when every page is good, so it always holds a complete guide whose links work. `only`: the
    name of one page to try while the others don't exist yet; the rest of `out` stays, and links aren't checked.
    Raises archify.ArchifyMissing when archify or Node isn't installed, and ValueError when the start page, or the page
    `only`, has no draft.
    """
    drafts, out = folder(repo, app_id, guide), Path(out)
    sources = {path.name[:-len(DRAFT_ENDING)]: path for path in sorted(drafts.glob((only or "*") + DRAFT_ENDING))}
    if (only or START_PAGE) not in sources:
        raise ValueError("no draft %s" % (drafts / ((only or START_PAGE) + DRAFT_ENDING)).as_posix())
    secrets = dt._secret_values_from_env_files(repo)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pages-", dir=str(out.parent)) as temporary:
        built = Path(temporary) / "guide"
        built.mkdir()
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            running = {name: pool.submit(archify.build_page, draft, built / (name + ".html"), **GUIDES[guide]) for name, draft in sources.items()}
            problems = {name: _text_problems(repo, sources[name], guide, secrets) + page.result() for name, page in running.items()}
        if not only:
            for name, broken in _broken_links(built, sources).items():
                problems[name] += broken
        if any(problems.values()):
            return problems
        if only:
            out.mkdir(exist_ok=True)
            (built / (only + ".html")).replace(out / (only + ".html"))
        else:
            shutil.rmtree(out, ignore_errors=True)
            built.rename(out)
    return problems


def _text_problems(repo, draft, guide, secrets):
    files, problems, cited = dt.FileAtCommit(repo), [], False
    for number, line in enumerate(draft.read_text(encoding="utf-8").splitlines(), start=1):
        found = [message for _, message in dt.leaks(line, secrets)]
        if guide == "user":
            found += dt.voice_problems(line)
        for match in dt.CODE_REF_RE.finditer(line):
            path, first, last = match.group(1), int(match.group(3)), int(match.group(4) or match.group(3))
            if not dt._is_code_ref(path, match.group(2), repo):
                continue
            cited = True
            count = files.line_count(None, path)
            if guide == "user":
                found.append("the User Guide must not cite code (%s)" % match.group(0))
            elif count is None:
                found.append("%s not found: write the path from the root of the repo" % path)
            elif not 1 <= first <= last <= count:
                found.append("%s: the file has %d lines" % (match.group(0), count))
        problems += ["line %d: %s" % (number, problem) for problem in found]
    if guide == "dev" and not cited and not draft.name.startswith(START_PAGE + "."):
        problems.append("the page cites no code: add `path:line` to the steps")
    return problems


def _broken_links(built, names):
    # a page that couldn't be built has problems of its own: a link to it is fine
    texts = {path.stem: path.read_text(encoding="utf-8") for path in built.glob("*.html")}
    broken = {}
    for name, text in texts.items():
        for href, section in LINK_RE.findall(text):
            href, section = html.unescape(href), html.unescape(section)
            page = href[:-len(".html")] if href.endswith(".html") else href
            if page not in names:
                broken.setdefault(name, []).append("a link opens %s, and there is no such page" % href)
            elif section and page in texts and 'id="%s"' % section not in texts[page]:
                broken.setdefault(name, []).append("a link opens %s#%s, and that page has no such section" % (href, section))
    return broken
