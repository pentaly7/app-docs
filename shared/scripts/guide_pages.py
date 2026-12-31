"""Builds an app's guides as HTML pages: one flat folder per guide, which opens from disk and from any web server.

The drafts are docs/<app>/pages/user/*.archify.md (User Guide) and docs/<app>/pages/dev/*.archify.md (Dev Guide), one per
page; `index` is the start page. page_facts.py adds the tables and the data pages. How to write a draft:
references/page-guide.md. `docs_tool.py pages` uses this.
Python 3.8+, stdlib only.
"""
import hashlib
import html
import json
import os
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify  # noqa: E402
import docs_tool as dt  # noqa: E402
import host  # noqa: E402
import page_facts  # noqa: E402
import page_files  # noqa: E402

# Operators would take archify's "Ask" buttons for a way to reach a person; developers can use them with an AI tool.
GUIDES = {
    "user": {"ask_buttons": False, "group_names": {"backend": "Aplikasi", "database": "Database", "cloud": "File", "messagebus": "Message broker", "external": "Sistem lain"}},
    "dev": {"ask_buttons": True, "group_names": {"backend": "Application", "database": "Database", "cloud": "Files", "messagebus": "Message broker", "external": "Other systems"}}}
LINK_RE = re.compile(r'<a class="local-page-link" href="([^"#]+)(?:#([^"]*))?"')


class Edition(NamedTuple):
    """What a published guide shows and a local one doesn't."""
    warning: str = ""                   # a text at the top of every page
    addresses: Dict[str, str] = {}      # {app id: URL} of the same guide of other apps


LOCAL = Edition()


def build(repo, app_id, guide, out, only=None, edition=LOCAL):
    """Build one guide ("user" or "dev") into the folder `out`: {page name: [what to correct in its draft]}.

    `out` is replaced only when every page is good, so it always holds a complete guide whose links work. `only`: the
    name of one page to try while the others don't exist yet; the rest of `out` stays, and links aren't checked. Only then a
    flow without its two diagrams is a problem: docs from before 7.1 can be published until an update adds them.
    Raises archify.ArchifyMissing when archify or Node isn't installed, and ValueError when the start page, or the page
    `only`, has no draft.
    """
    out, facts = Path(out), _facts(repo, app_id, guide, edition)
    if (only or page_files.START_PAGE) not in facts.pages:
        raise ValueError("no draft %s" % page_files.draft(repo, app_id, guide, only or page_files.START_PAGE).as_posix())
    wanted = [only] if only else facts.pages
    secrets = dt._secret_values_from_env_files(repo)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pages-", dir=str(out.parent)) as temporary:
        built, filled = Path(temporary) / "guide", Path(temporary) / "drafts"
        built.mkdir()
        filled.mkdir()

        def build_one(name):
            lines, problems = facts.lines(name)
            draft = filled / (name + page_files.ENDING)
            host.write_text(draft, "\n".join(line.text for line in lines) + "\n")
            found = archify.build_page(draft, built / (name + ".html"), note=facts.written_from(name), warning=edition.warning, **GUIDES[guide])
            return problems + (facts.flow_problems(name) if only else []) + _text_problems(repo, name, lines, guide, secrets) + [_at_draft_line(problem, lines) for problem in found]

        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            problems = dict(zip(wanted, pool.map(build_one, wanted)))
        if not only:
            for name, broken in _broken_links(built, facts.pages).items():
                problems[name] += broken
            problems[page_files.START_PAGE] += ["no page shows the table: add `@from-facts %s`" % block for block in facts.not_shown()]
        if any(problems.values()):
            return problems
        if only:
            out.mkdir(exist_ok=True)
            (built / (only + ".html")).replace(out / (only + ".html"))
        else:
            shutil.rmtree(out, ignore_errors=True)
            built.rename(out)
    return problems


def flows_without_page(repo, app_id, guide):
    """The ids of the flows that should have a page in the guide and don't."""
    return _facts(repo, app_id, guide).flows_without_page()


def fingerprint(repo, app_id, guide, edition):
    """Changes when `build` would write other pages."""
    facts = _facts(repo, app_id, guide, edition)
    pages = {page: [facts.written_from(page)] + [line.text for line in facts.lines(page)[0]] for page in facts.pages}
    program = archify.PAGE_PROGRAM.read_text(encoding="utf-8")
    return hashlib.sha256(json.dumps([pages, edition.warning, GUIDES[guide], archify.VERSION, program], sort_keys=True).encode()).hexdigest()


def _facts(repo, app_id, guide, edition=LOCAL):
    texts = {page: path.read_text(encoding="utf-8") for page, path in page_files.drafts(repo, app_id, guide).items()}
    return page_facts.GuideFacts(Path(repo), app_id, guide, texts, edition.addresses)


def texts(repo, app_id, guide):
    """{page name: its full text}, with the tables from the facts, before archify draws it."""
    facts = _facts(repo, app_id, guide)
    return {page: "\n".join(line.text for line in facts.lines(page)[0]) for page in facts.pages}


def linked_apps(repo, app_id, guide):
    """The ids of the other apps that the pages of a guide link to."""
    texts = [path.read_text(encoding="utf-8") for path in page_files.drafts(repo, app_id, guide).values()]
    return sorted({link.group(2) for text in texts for link in page_facts.APP_LINK_RE.finditer(text)})


def _at_draft_line(problem, lines):
    """archify counts the lines of the filled draft: name the line, or the table, that a person can correct."""
    found = re.match(r"line (\d+): ", problem)
    return "%s: %s" % (lines[int(found.group(1)) - 1].where, problem[found.end():]) if found and int(found.group(1)) <= len(lines) else problem


def _text_problems(repo, page, lines, guide, secrets):
    files, problems, cited = dt.FileAtCommit(repo), [], False
    for line, where, from_facts, commit in lines:
        found = [message for _, message in dt.leaks(line, secrets)]
        if not from_facts:       # the facts file has its own checks for the voice and the code references
            found += dt.voice_problems(line) if guide == "user" else []
            if guide == "user" and page_facts.MARK_RE.match(line):
                found.append("this mark is for the Dev Guide: leave the unsure part out")
            for match in dt.CODE_REF_RE.finditer(line):
                path, first, last = match.group(1), int(match.group(3)), int(match.group(4) or match.group(3))
                if not dt._is_code_ref(path, match.group(2), repo):
                    continue
                cited = True
                # a page that is being written again can already name lines of the files on disk
                count = max((files.line_count(at, path) or 0 for at in {commit, None}))
                if guide == "user":
                    found.append("the User Guide must not cite code (%s)" % match.group(0))
                elif not count:
                    found.append("%s not found: write the path from the root of the repo" % path)
                elif not 1 <= first <= last <= count:
                    found.append("%s: the file has %d lines" % (match.group(0), count))
        problems += ["%s: %s" % (where, problem) for problem in found]
    if guide == "dev" and not cited and page not in (page_files.START_PAGE, page_files.SHARED_PAGE) and not all(line.from_facts for line in lines):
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
