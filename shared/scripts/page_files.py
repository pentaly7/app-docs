"""Which file of an app holds which part of its guides.

    docs/<app>/pages/user/     User Guide, for operators
    docs/<app>/pages/dev/      Dev Guide
        index.archify.md           the start page                      section `index`
        <flow id>.archify.md       a flow with the level `full`        section `app-flow/<flow id>`
        <flow id>-<part>.archify.md    a part of a very large flow     the same section
        other-flows.archify.md     every flow with the level `short`   one section `app-flow/<flow id>` each

A section is what drift, the review and the fixes work on. The User Guide's `data-guide` section has no file: page_facts.py
makes its pages from the facts. Python 3.8+, stdlib only.
"""
import re
from pathlib import Path

import host

ENDING = ".archify.md"
START_PAGE = "index"
SHORT_FLOWS_PAGE = "other-flows"
GUIDE = {"op": "user", "dev": "dev"}        # the kind in section keys ("op:index") → the guide's folder
HEADING_RE = re.compile(r"^## .*\{#([\w-]+)\}\s*$")
SHORT_FLOWS_HEAD = {
    "user": """# Flow lain: apa yang dilakukan, dan apa yang diperiksa? {#other-flows}

Halaman ini berisi flow pendek. Setiap bagian menjelaskan satu flow. Kembali ke [halaman awal](index.html).

@answer scope="User Guide"
""",
    "dev": """# Other flows: what do the short flows do? {#other-flows}

This page has one section for each short flow. Back to the [start page](index.html).

@answer scope="Dev Guide"
"""}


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
    if page == SHORT_FLOWS_PAGE:
        return [(i, "app-flow/%s" % found.group(1)) for i, found in enumerate(map(HEADING_RE.match, lines)) if found]
    flow = flow_of(page, flow_ids)
    return [(0, "app-flow/%s" % flow if flow else page)]


def place_short_flow(repo, app_id, guide, flow_id, text, flow_ids):
    """Put a flow's section on the page with the short flows, in the order of `flow_ids`. `text`: None takes it away."""
    path = draft(repo, app_id, guide, SHORT_FLOWS_PAGE)
    if text is None and not path.exists():
        return
    lines = (path.read_text(encoding="utf-8") if path.exists() else SHORT_FLOWS_HEAD[guide]).rstrip("\n").split("\n")
    starts = sections(SHORT_FLOWS_PAGE, lines, flow_ids)
    head = lines[:starts[0][0]] if starts else lines
    ends = [start for start, _ in starts[1:]] + [len(lines)]
    found = {sid[9:]: "\n".join(lines[start:end]) for (start, sid), end in zip(starts, ends)}
    found.pop(flow_id, None)
    if text is not None:
        found[flow_id] = text
    if not found:
        path.unlink()
        return
    order = {f: i for i, f in enumerate(flow_ids)}
    ordered = sorted(found, key=lambda f: order.get(f, len(order)))
    path.parent.mkdir(parents=True, exist_ok=True)
    host.write_text(path, "\n\n".join(["\n".join(head).strip("\n")] + [found[f].strip("\n") for f in ordered]) + "\n")


def delete_flow_pages(repo, app_id, guide, flow_id, flow_ids):
    for page, path in drafts(repo, app_id, guide).items():
        if flow_of(page, flow_ids) == flow_id:
            path.unlink()
