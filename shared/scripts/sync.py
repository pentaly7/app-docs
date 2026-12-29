#!/usr/bin/env python3
"""One-way sync of the User Guides under docs/ to Docmost, for a repo or a workspace of repos. No browser, no model.

    python3 sync.py                      publish every new or changed page (run in a repo or in a workspace folder)
    python3 sync.py --root-url <url>     the first time: the Docmost space or parent page (saved for later runs)
    python3 sync.py --dry-run            list what would be published; needs no login
    python3 sync.py login <url>          ask for email and password in the terminal and save the session

Prints one JSON object. Its "action" is done, login, ask_root_url or stop. Two things are never done without
the page's URL on the command line: replacing a page written from something this checkout doesn't have (--overwrite), and
moving a page without a document to the trash (--trash).
"""
import argparse
import getpass
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docs_tool as dt  # noqa: E402
import host  # noqa: E402
import pipeline  # noqa: E402
from docmost import Docmost, DocmostError, NeedsLogin, log_in  # noqa: E402

GENERATED_RE = re.compile(r"generated at\s+`?([0-9a-f]{7,40})\b")
SERVICE_RE = re.compile(r"([\w.-]+)`?\s+\([^)\n]*\): generated at")       # one line per service in the Data Guide


def find_sources(folder):
    """(sources in publishing order, repos left out with the reason). Callees come before their callers."""
    kind, repos = pipeline.discover(folder)
    sources, skipped = [], []
    if kind == "workspace":
        root = Path(folder).resolve()
        repos, _ = pipeline.sync_workspace(root, repos)
        if (root / "data-guide.md").is_file():
            sources.append(dt.SyncSource(root))
    for repo in repos:
        if not pipeline.state_path(repo).exists():
            skipped.append({"repo": str(repo), "reason": "not documented: run /app-docs:generate first"})
            continue
        pipeline.tool(repo, "migrate")
        source = dt.SyncSource(repo)
        try:
            source.pages()
        except ValueError as error:
            skipped.append({"repo": str(repo), "reason": str(error)})
            continue
        sources.append(source)
    return sources, skipped


def missing_here(folder, published, markdown):
    """What the published text was written from and this checkout doesn't have, so that replacing it would lose
    something: commits of newer code or another branch, or, for the Data Guide, whole services. A commit that the
    local text names too is no difference."""
    if not dt.git(folder, "rev-parse", "HEAD", check=False).strip():       # a workspace folder isn't a repo
        return ["service %s" % name for name in sorted(set(SERVICE_RE.findall(published)) - set(SERVICE_RE.findall(markdown)))]
    unknown = set(GENERATED_RE.findall(published)) - set(GENERATED_RE.findall(markdown))
    return ["commit %s" % sha for sha in sorted(unknown) if host.run(
        ["git", "-C", str(folder), "merge-base", "--is-ancestor", sha, "HEAD"]).returncode != 0]


class Publisher:
    """Publishes pages and remembers what it did and what it held back, for the report."""

    def __init__(self, docmost, overwrite):
        self._docmost = docmost
        self._overwrite = set(overwrite)
        self._held_back = set()
        self.report = {"created": [], "updated": [], "newer_in_docmost": [], "title_taken": [], "failed": []}

    def publish(self, source):
        for key in [p["key"] for p in source.pages()]:
            # planned again for each page: a page published just now can be the target of a link in this one
            page = next(p for p in source.pages() if p["key"] == key)
            if not page["changed"] or (source, key) in self._held_back:
                continue
            try:
                done = self._publish_page(source, page)
            except NeedsLogin:
                raise
            except DocmostError as error:
                self.report["failed"].append({"title": page["title"], "repo": source.name, "reason": str(error)})
                done = False
            if not done:
                self._held_back.add((source, key))

    def _publish_page(self, source, page):
        if page["missing_diagrams"]:
            raise DocmostError("diagram file missing: %s" % ", ".join(page["missing_diagrams"]))
        if page["parent"] and not page["parent_url"]:
            raise DocmostError("its parent page isn't published")
        url, published = page["url"], None
        if url:
            published = self._docmost.read(url)     # None: someone deleted the page, so make a new one
        if published is None:
            url, published = self._unrecorded_page(page)
        entry = {"title": page["title"], "repo": source.name, "url": url}
        if url and url not in self._overwrite:
            if published and not page["url"] and not GENERATED_RE.search(published):
                self.report["title_taken"].append(entry)
                return False
            missing = missing_here(source.path, published, page["markdown"])
            if missing:
                self.report["newer_in_docmost"].append(dict(entry, missing_here=missing))
                return False
        created = not url
        if created:
            url = entry["url"] = self._docmost.create(page["parent_url"], page["title"])
            source.record(page, url, {}, published=False)       # a failure below must not lead to a second page
        uploads = {digest: address for digest, address in page["uploads"].items() if digest in page["diagrams"]} if not created else {}
        for digest, path in page["diagrams"].items():
            if digest not in uploads:
                uploads[digest] = self._docmost.upload(url, path)
        markdown = page["markdown"]
        for digest, address in uploads.items():
            markdown = markdown.replace("(%s)" % digest, "(%s)" % address)
        self._docmost.write(url, page["title"], markdown)
        source.record(page, url, uploads)
        name = "created" if created else "updated"
        if entry not in self.report["created"] + self.report["updated"]:
            self.report[name].append(entry)
        return True

    def _unrecorded_page(self, page):
        """(url, text) of a page with this title under the same parent, which another developer published
        without its state.json reaching this branch; (None, "") when there is none."""
        for url, title in self._docmost.children(page["parent_url"]).items():
            if title == page["title"]:
                return url, self._docmost.read(url) or ""
        return None, ""


def handle_orphans(docmost, sources, trash):
    """Trash the pages that the user chose. Returns (trashed, still waiting for a decision)."""
    trashed, waiting = [], []
    for source in sources:
        orphans = source.orphans()
        for key, url in orphans.items():
            if url in trash:
                docmost.trash(url)
                source.forget(key)
                trashed.append(url)
            elif docmost.read(url) is None:
                source.forget(key)
            else:
                others = [title for child, title in docmost.children(url).items() if child not in orphans.values()]
                waiting.append({"page": key, "repo": source.name, "url": url, "other_pages_below": others})
    return trashed, waiting


def sync(args):
    sources, skipped = find_sources(args.root)
    if args.root_url:
        for source in sources:
            source.set_root_url(args.root_url)
    root_url = next((s.root_url for s in sources if s.root_url), None)
    if args.dry_run:
        changed = [{"title": p["title"], "repo": s.name, "url": p["url"]} for s in sources for p in s.pages() if p["changed"]]
        return {"action": "done", "dry_run": True, "root_url": root_url, "to_publish": changed,
                "orphans": [url for s in sources for url in s.orphans().values()], "skipped": skipped}
    if not sources:
        return {"action": "stop", "say": "Nothing to publish.", "skipped": skipped}
    if not root_url:
        return {"action": "ask_root_url"}
    try:
        docmost = Docmost(root_url)
        publisher = Publisher(docmost, args.overwrite)
        for _ in range(2):      # the second pass turns links to pages that the first pass created into real links
            for source in sources:
                publisher.publish(source)
        trashed, orphans = handle_orphans(docmost, sources, set(args.trash))
    except NeedsLogin as error:
        return {"action": "login", "say": str(error),
                "command": host.terminal_command(Path(__file__).resolve(), "login", root_url)}
    pages = [p for s in sources for p in s.pages()]
    return dict({"action": "done", "root_url": root_url}, **publisher.report, **{
        "unchanged": sum(1 for p in pages if not p["changed"]) - len(publisher.report["created"]) - len(publisher.report["updated"]),
        "links_pending": sum(len(p["links_pending"]) for p in pages), "trashed": trashed, "orphans": orphans,
        "skipped": skipped + [{"repo": s.name, "reason": "app not finished: %s" % a} for s in sources for a in s.unfinished_apps()]
        + [{"repo": s.name, "reason": "%s: its guides are HTML pages now, so its Docmost pages stay as they are" % a} for s in sources for a in s.converted_apps()],
        "commit": [str(s.file) for s in sources if s.recorded and s.in_git]})


def login(args):
    if args.url.startswith("http://"):
        print("Note: http:// doesn't encrypt your password on the network. The browser login is the same.")
    log_in(args.url, input("Docmost email: ").strip(), getpass.getpass("Docmost password: "))
    print("Logged in. The session is saved on this computer; the password isn't. Run the sync again.")


def main():
    host.print_utf8()
    if sys.argv[1:2] == ["login"]:
        parser = argparse.ArgumentParser(prog="sync.py login")
        parser.add_argument("url")
        try:
            login(parser.parse_args(sys.argv[2:]))
        except (DocmostError, EOFError, KeyboardInterrupt) as error:
            sys.exit("Not logged in: %s" % (error or "stopped"))
        return
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".")
    parser.add_argument("--root-url", help="Docmost space or parent page")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--overwrite", action="append", default=[], metavar="URL", help="replace this page although its text is newer, or not from sync")
    parser.add_argument("--trash", action="append", default=[], metavar="URL", help="move this page, which has no document any more, to the trash")
    try:
        result = sync(parser.parse_args())
    except (DocmostError, pipeline.Stop, RuntimeError, OSError) as error:
        result = {"action": "stop", "say": str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=1))
    sys.exit(2 if result["action"] == "stop" else 0)


if __name__ == "__main__":
    main()
