"""Builds an app's guides as HTML pages: one flat folder per guide, which opens from disk and from any web server.

The drafts are docs/<app>/user/*.archify.md (User Guide) and docs/<app>/dev/*.archify.md (Dev Guide), one per page;
`index` is the start page. `docs_tool.py pages` uses this. Python 3.8+, stdlib only.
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

# Operators would take archify's "Ask" buttons for a way to reach a person; developers can use them with an AI tool.
GUIDES = {"user": {"ask_buttons": False}, "dev": {"ask_buttons": True}}
DRAFT_ENDING = ".archify.md"
START_PAGE = "index.html"
LINK_RE = re.compile(r'<a class="local-page-link" href="([^"#]+)(?:#([^"]*))?"')


def build(drafts, out, guide):
    """Build one guide ("user" or "dev") from its folder of drafts: {page name: [what to correct in its draft]}.

    `out` is replaced only when every page is good, so it always holds a complete guide whose links work. Raises
    archify.ArchifyMissing when archify or Node isn't installed, and ValueError when the folder has no start page.
    """
    drafts, out = Path(drafts), Path(out)
    sources = {path.name[:-len(DRAFT_ENDING)] + ".html": path for path in sorted(drafts.glob("*" + DRAFT_ENDING))}
    if START_PAGE not in sources:
        raise ValueError("no start page: %s" % (drafts / ("index" + DRAFT_ENDING)))
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pages-", dir=str(out.parent)) as temporary:
        built = Path(temporary) / "guide"
        built.mkdir()
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            running = {name: pool.submit(archify.build_page, draft, built / name, **GUIDES[guide]) for name, draft in sources.items()}
            problems = {name: page.result() for name, page in running.items()}
        for name, broken in _broken_links(built, set(sources)).items():
            problems[name] += broken
        if not any(problems.values()):
            shutil.rmtree(out, ignore_errors=True)
            built.rename(out)
    return problems


def _broken_links(folder, names):
    # a page that couldn't be built has problems of its own: a link to it is fine
    texts = {path.name: path.read_text(encoding="utf-8") for path in folder.glob("*.html")}
    broken = {}
    for name, text in texts.items():
        for page, section in LINK_RE.findall(text):
            page, section = html.unescape(page), html.unescape(section)
            if page not in names:
                broken.setdefault(name, []).append("a link opens %s, and there is no such page" % page)
            elif section and page in texts and 'id="%s"' % section not in texts[page]:
                broken.setdefault(name, []).append("a link opens %s#%s, and that page has no such section" % (page, section))
    return broken
