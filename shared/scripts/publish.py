#!/usr/bin/env python3
"""Publish the guides of a repo, or of a workspace of repos, to Open Agent Artifacts. No model.

    python3 publish.py                                   publish every new or changed guide
    python3 publish.py --server <url>                    the first time: where (saved for later runs)
    python3 publish.py --unmerged <app>                  publish text that isn't on the main branch yet, with a warning on it
    python3 publish.py --take-over <app>                 replace the guide with this title, which another repo published
    python3 publish.py login <url>                       save the token of this computer's account; asks for it

Prints one JSON object. Its "action" is done, login, ask_server or stop; `again_with`: options for the next call.
"""
import argparse
import getpass
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify  # noqa: E402
import deployment  # noqa: E402
import docs_render  # noqa: E402
import docs_tool as dt  # noqa: E402
import erd  # noqa: E402
import guide_pages  # noqa: E402
import host  # noqa: E402
import pipeline  # noqa: E402
import setup_check  # noqa: E402
import workspace_page  # noqa: E402
from guide_library import Library, LibraryError, NeedsLogin, log_in  # noqa: E402


NAME = {"user": "User Guide", "dev": "Dev Guide"}
PLACE = {"user": "User Guides", "dev": "Dev Guides"}     # the pages that an administrator made for them (hosting.md)
INVITED_ONLY = ("dev",)         # the Dev Guide names weak places in the code
ALL_SERVICES = "All services"
UNMERGED = {"user": "Belum disetujui: isi halaman ini berasal dari branch %s dan belum masuk ke branch utama.",
            "dev": "Not merged: this text comes from branch %s and isn't on the main branch yet."}


class App(NamedTuple):
    repo: Path
    app_id: str
    state: dict
    unmerged: str       # the branch, when its text isn't on the main branch


def title(app_id, guide):
    return "%s: %s" % (app_id, NAME[guide])


# ---------------------------------------------------------------- where the text comes from

def fetch_main(repo):
    """The main branch of `origin` as it is now ("origin/main"), or None without a remote. Raises RuntimeError when
    `origin` can't be reached: the text here could then be older than the published one."""
    if not dt.git(repo, "remote", "get-url", "origin", check=False).strip():
        return None
    try:
        done = host.run(["git", "-C", str(repo), "fetch", "-q", "origin"], timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        why = (done.stderr.strip()[-200:] or "git failed") if done.returncode else ""
    except host.subprocess.TimeoutExpired:
        why = "no answer after 120 seconds"
    if why:
        raise RuntimeError("cannot fetch origin, so the newest text isn't known: %s" % why)
    head = dt.git(repo, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False).strip()
    return next((ref for ref in (head, "origin/main", "origin/master") if ref and dt.git(repo, "rev-parse", "-q", "--verify", ref, check=False).strip()), None)


def compare_with_main(repo, main, app_id, root="."):
    """"merged", "behind" (main has newer text of this app) or "unmerged"."""
    paths = ["docs/%s/pages" % app_id, "docs/.docgen/apps/%s.json" % app_id, "docs/.docgen/facts/%s.json" % app_id,
             erd.export_path(".", app_id).as_posix(), deployment.path(".", app_id).as_posix(), *erd.definitions(repo, app_id, root).files]
    if main is None:
        return "unmerged"
    if dt.git(repo, "rev-list", "-n", "1", "HEAD..%s" % main, "--", *paths, check=False).strip():
        return "behind"
    same = not dt.git(repo, "status", "--porcelain", "--", *paths).strip() and not dt.git(repo, "diff", "--name-only", main, "HEAD", "--", *paths).strip()
    return "merged" if same else "unmerged"


def read_apps(repos, allowed, report):
    """The apps to publish. What can't be published now is added to the report."""
    apps = []
    for repo in repos:
        state = pipeline.load_state(repo)
        if not state:
            report["skipped"].append({"repo": repo.name, "reason": "not documented: run /app-docs:generate first"})
            continue
        try:
            main = fetch_main(repo)
        except RuntimeError as error:
            report["failed"].append({"guide": repo.name, "problems": [str(error)]})
            continue
        for app_id, app in sorted(state["apps"].items()):
            path = pipeline.app_file(repo, app_id)
            app_state = dt.load_json(path) if path.exists() else {}
            if app.get("stage") != "done" or not dt.has_pages(app_state):
                report["skipped"].append({"repo": repo.name, "app": app_id, "reason": "its docs aren't finished" if app.get("stage") != "done" else "its guides are Markdown files: /app-docs:generate converts them"})
                continue
            compared = compare_with_main(repo, main, app_id, app_state.get("root", "."))
            branch = dt.git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
            if compared == "behind":
                report["behind"].append({"repo": repo.name, "app": app_id, "main": main})
            elif compared == "unmerged" and app_id not in allowed:
                report["unmerged"].append({"repo": repo.name, "app": app_id, "branch": branch})
            else:
                apps.append(App(repo, app_id, app_state, branch if compared == "unmerged" else ""))
    return apps


# ---------------------------------------------------------------- publishing

class Publisher:
    def __init__(self, library, places, take_over, report):
        self._library, self._places, self._report = library, places, report
        self._take_over = {title(app_id, guide) for app_id in take_over for guide in NAME}
        self._sent = {}         # {title: fingerprint} of this run, failures too: the second round would find the same

    def addresses(self, app_ids, guide):
        """{app id: URL} of the guides that are published. An id that two apps share names neither."""
        found = {app_id: self._library.titled(title(app_id, guide)) for app_id in app_ids}
        return {app_id: self._library.address(ids[0]) for app_id, ids in found.items() if len(ids) == 1}

    def publish(self, name, guide, identity, fingerprint, build, services=None):
        """`build(folder)` writes the pages and returns the problems. `services`: for the page above all services."""
        if self._sent.get(name) == fingerprint:
            return
        try:
            items = self._library.find(name)
            item = next((item for item in items if item.identity == identity), None)
            if items and not item:          # a second item with this title would confuse readers, and links to the app
                if name not in self._take_over or len(items) > 1 or not items[0].identity:
                    self._report["title_taken"].append({"guide": name, "urls": [self._library.address(other.id) for other in items], "from": [other.identity.get("repo") for other in items]})
                    self._sent[name] = fingerprint
                    return
                item = items[0]
            if item and guide in INVITED_ONLY and not item.invited_only:
                raise LibraryError("every member can read %s. Set its general access to \"Only people invited\"" % self._library.address(item.id))
            if item and services is not None:
                missing = sorted(set(item.details.get("services", [])) - set(services))
                if missing:
                    self._report["workspace_incomplete"].append({"guide": name, "missing_here": missing})
                    return
            if item and item.identity == identity and item.details.get("fingerprint") == fingerprint:
                self._report["unchanged"] += 1
                self._sent[name] = fingerprint
                return
            with tempfile.TemporaryDirectory(prefix="publish-") as folder:
                problems = build(Path(folder) / "guide")
                if problems:
                    self._report["failed"].append({"guide": name, "problems": problems[:5]})
                    self._sent[name] = fingerprint
                    return
                details = {"fingerprint": fingerprint, **({"services": services} if services is not None else {})}
                item_id = self._library.publish(Path(folder) / "guide", name, identity, details, self._places[guide], item)
        except NeedsLogin:
            raise
        except LibraryError as error:
            self._report["failed"].append({"guide": name, "problems": [str(error)]})
            self._sent[name] = fingerprint
            return
        if name not in self._sent:
            self._report["published"].append({"guide": name, "url": self._library.address(item_id), "new": not item})
        self._sent[name] = fingerprint

    def app(self, app, guide):
        edition = guide_pages.Edition(UNMERGED[guide] % app.unmerged if app.unmerged else "",
                                      self.addresses(guide_pages.linked_apps(app.repo, app.app_id, guide), guide))

        def build(folder):
            return ["%s: %s" % (page, found) for page, all_found in guide_pages.build(app.repo, app.app_id, guide, folder, edition=edition).items() for found in all_found]
        repo = dt.web_url(app.repo) or dt.git(app.repo, "remote", "get-url", "origin", check=False).strip() or app.repo.name
        identity = {"repo": repo, "app": app.app_id, "guide": guide}
        self.publish(title(app.app_id, guide), guide, identity, guide_pages.fingerprint(app.repo, app.app_id, guide, edition), build)

    def workspace(self, apps, calls, guide):
        """The page above all services."""
        in_repo = {}
        for app in apps:
            in_repo.setdefault(app.repo.name, []).append(app.app_id)
        services = [{"service": app.app_id, "repo": app.repo, "app_state": app.state, "facts": docs_render.load_facts(app.repo, app.app_id),
                     "calls": [other for called in calls.get(app.repo.name, []) for other in in_repo.get(called, [])]} for app in apps]
        texts = workspace_page.drafts(services, guide, self.addresses([app.app_id for app in apps], guide))
        waiting = ", ".join(sorted({app.unmerged for app in apps if app.unmerged}))
        warning = UNMERGED[guide] % waiting if waiting else ""

        def build(folder):
            folder.mkdir()
            problems = []
            for page, text in texts.items():
                draft = folder.parent / (page + ".archify.md")
                host.write_text(draft, text)
                problems += archify.build_page(draft, folder / (page + ".html"), guide_pages.GUIDES[guide]["ask_buttons"], warning=warning)
            return problems
        fingerprint = hashlib.sha256(json.dumps([texts, warning, archify.VERSION, archify.PAGE_PROGRAM.read_text(encoding="utf-8")]).encode()).hexdigest()
        self.publish(title(ALL_SERVICES, guide), guide, {"all_services": True, "guide": guide}, fingerprint, build, sorted(app.app_id for app in apps))


# ---------------------------------------------------------------- where to publish

def settings_files(root, kind, repos):
    """The files that keep the server; the first one that has it wins. A repo's file is committed, so colleagues publish to
    the same place."""
    shared = [root / dt.WORKSPACE_FILE] if kind == "workspace" else [folder / dt.WORKSPACE_FILE for folder, _ in [dt.find_workspace(repos[0])] if folder]
    return shared + [pipeline.state_path(repo) for repo in repos if pipeline.state_path(repo).exists()]


def choose_server(url, files):
    """The address: `url`, or the saved one, or None."""
    saved = (dt.load_json(path).get("publish") or {} for path in files)
    return url or next((place["server"] for place in saved if place and "team" not in place), None)     # with a team: artifact-site, before 7.0


def save_server(server, files):
    """Returns the files that changed and that a repo keeps."""
    changed = []
    for path in files:
        content = dt.load_json(path)
        if content.get("publish") != {"server": server}:
            dt.save_json(path, dict(content, publish={"server": server}))
            changed.append(path)
    return [str(path) for path in changed if path.name != dt.WORKSPACE_FILE]


def publish(args):
    kind, repos = pipeline.discover(args.root)
    calls = {}
    if kind == "workspace":
        repos, workspace = pipeline.sync_workspace(Path(args.root).resolve(), repos)
        calls = workspace.get("calls", {})
    documented = [repo for repo in repos if pipeline.state_path(repo).exists()]
    if not documented:
        return {"action": "stop", "say": "Nothing to publish: run /app-docs:generate first."}
    problems = setup_check.archify_problems()
    if problems:
        return {"action": "stop", "say": setup_check.explain(problems)}
    try:
        files = settings_files(Path(args.root).resolve(), kind, documented)
        url = choose_server(args.server, files)
        if not url:
            return {"action": "ask_server"}
        library = Library(url)
        try:
            places = {guide: library.place(page, guide in INVITED_ONLY) for guide, page in PLACE.items()}
        except LibraryError as error:
            return {"action": "stop", "say": "%s. Nothing was published. How an administrator sets the server up: shared/references/hosting.md." % error}
        saved_in = save_server(library.server, files)
        report = {"published": [], "unchanged": 0, "unmerged": [], "behind": [], "title_taken": [], "failed": [], "workspace_incomplete": [], "skipped": []}
        apps = read_apps(repos, set(args.unmerged), report)
        publisher = Publisher(library, places, args.take_over, report)
        for _ in range(2):      # the second round links to guides that the first one created
            for app in apps:
                for guide in NAME:
                    publisher.app(app, guide)
        waiting = [entry["app"] for entry in report["unmerged"] + report["behind"]] + [entry["guide"] for entry in report["title_taken"] + report["failed"]]
        if kind == "workspace" and apps and not waiting:
            for guide in NAME:
                publisher.workspace(apps, calls, guide)
        elif kind == "workspace":
            report["workspace_waits_for"] = waiting
    except NeedsLogin as error:
        return {"action": "login", "say": str(error), "command": host.terminal_command(Path(__file__).resolve(), "login", error.server),
                "again_with": ["--server", error.server]}
    return dict({"action": "done", "server": library.server, "commit": saved_in}, **report)


def main():
    host.print_utf8()
    if sys.argv[1:2] == ["login"]:
        parser = argparse.ArgumentParser(prog="publish.py login")
        parser.add_argument("url")
        try:
            url = parser.parse_args(sys.argv[2:]).url
            name = log_in(url, getpass.getpass("Token of your account on %s (it isn't shown): " % url))
        except (LibraryError, EOFError, KeyboardInterrupt) as error:
            sys.exit("Not logged in: %s" % (error or "stopped"))
        print("Logged in as %s. Run the publish command again." % name)
        return
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".")
    parser.add_argument("--server", help="address of the Open Agent Artifacts server")
    parser.add_argument("--unmerged", action="append", default=[], metavar="APP", help="publish this app although its text isn't on the main branch")
    parser.add_argument("--take-over", action="append", default=[], metavar="APP", help="replace the guides of this app that another repo published")
    try:
        result = publish(parser.parse_args())
    except (LibraryError, pipeline.Stop, RuntimeError, OSError, ValueError) as error:
        result = {"action": "stop", "say": str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=1))
    sys.exit(2 if result["action"] == "stop" else 0)


if __name__ == "__main__":
    main()
