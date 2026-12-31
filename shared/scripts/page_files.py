"""Which file of an app holds which part of its guides.

    docs/<app>/pages/user/     User Guide, for operators
    docs/<app>/pages/dev/      Dev Guide
        index.archify.md           the start page                      section `index`
        <flow id>.archify.md       a flow                              section `app-flow/<flow id>`
        <flow id>-<part>.archify.md    a part of a very large flow     the same section
        other-flows.archify.md     only in docs from before 7.1: one section for each short flow, until that flow has its page

A section is what drift, the review and the fixes work on. The User Guide's `data-guide` section has no file: page_facts.py
makes its pages from the facts. Python 3.8+, stdlib only.
"""
import re
from pathlib import Path

import host

ENDING = ".archify.md"
START_PAGE = "index"
SHARED_PAGE = "other-flows"
GUIDE = {"op": "user", "dev": "dev"}        # the kind in section keys ("op:index") → the guide's folder
HEADING_RE = re.compile(r"^## .*\{#([\w-]+)\}\s*$")
DIAGRAMS = {"sequence": re.compile(r"^@sequence ", re.M), "workflow": re.compile(r"^@workflow ", re.M)}      # on every flow's page


def folder(repo, app_id, guide):
    """Not docs/<app>/dev: old versions wrote a split Markdown guide there."""
    return Path(repo) / "docs" / app_id / "pages" / guide


def draft(repo, app_id, guide, page):
    return folder(repo, app_id, guide) / (page + ENDING)


def drafts(repo, app_id, guide):
    """{page name: file}, sorted, so a flow's page comes before its parts."""
    found = {path.name[:-len(ENDING)]: path for path in folder(repo, app_id, guide).glob("*" + ENDING)}
    return dict(sorted(found.items()))


def flow_of(page, flow_ids):
    """The id of the flow that a page is about, or None."""
    return max((f for f in flow_ids if page == f or page.startswith(f + "-")), key=len, default=None)


def sections(page, lines, flow_ids):
    """[(index of its first line, section id)] of a page."""
    if page == SHARED_PAGE:
        return [(i, "app-flow/%s" % found.group(1)) for i, found in enumerate(map(HEADING_RE.match, lines)) if found]
    flow = flow_of(page, flow_ids)
    return [(0, "app-flow/%s" % flow if flow else page)]


def missing_diagrams(text):
    """Which of the two diagrams of a flow its text doesn't have: "sequence", "workflow"."""
    return [name for name, found in DIAGRAMS.items() if not found.search(text)]


def take_from_shared_page(repo, app_id, guide, flow_id, flow_ids):
    """Delete a flow's section of the page that older docs have for short flows, and the page with its last section."""
    path = draft(repo, app_id, guide, SHARED_PAGE)
    lines = path.read_text(encoding="utf-8").split("\n") if path.exists() else []
    starts = sections(SHARED_PAGE, lines, flow_ids)
    ends = [start for start, _ in starts[1:]] + [len(lines)]
    for (start, section), end in zip(starts, ends):
        if section == "app-flow/%s" % flow_id:
            del lines[start:end]
            path.unlink() if len(starts) == 1 else host.write_text(path, "\n".join(lines).rstrip("\n") + "\n")


def delete_flow_pages(repo, app_id, guide, flow_id, flow_ids):
    for page, path in drafts(repo, app_id, guide).items():
        if flow_of(page, flow_ids) == flow_id:
            path.unlink()
