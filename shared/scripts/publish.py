#!/usr/bin/env python3
"""Publish the guides of a repo, or of a workspace of repos, to artifact-site. No model.

    python3 publish.py                                   publish every new or changed guide
    python3 publish.py --server <url> [--team <name>]    the first time: where (saved for later runs)
    python3 publish.py --unmerged <app>                  publish text that isn't on the main branch yet, with a warning on it
    python3 publish.py --take-over <app>                 replace the site with this title, which another repo published
    python3 publish.py login <url>                       allow this computer to publish: opens nothing, prints a link

Prints one JSON object. Its "action" is done, login, ask_server, ask_team or stop; `again_with`: options for the next call.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify  # noqa: E402
import docs_render  # noqa: E402
import docs_tool as dt  # noqa: E402
import guide_pages  # noqa: E402
import host  # noqa: E402
import pipeline  # noqa: E402
import setup_check  # noqa: E402
import workspace_page  # noqa: E402
from artifact_site import EDITORS_ONLY, EVERYONE_SIGNED_IN, ArtifactSite, NeedsLogin, SiteError, log_in  # noqa: E402

NAME = {"user": "User Guide", "dev": "Dev Guide"}
READERS = {"user": EVERYONE_SIGNED_IN, "dev": EDITORS_ONLY}      # the Dev Guide names weak places in the code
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


def compare_with_main(repo, main, app_id):
    """"merged", "behind" (main has newer text of this app) or "unmerged"."""
    paths = ["docs/%s/pages" % app_id, "docs/.docgen/apps/%s.json" % app_id, "docs/.docgen/facts/%s.json" % app_id]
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
            compared = compare_with_main(repo, main, app_id)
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
    def __init__(self, server, team, take_over, report):
        self._server, self._team, self._report = server, team, report
        self._take_over = {title(app_id, guide) for app_id in take_over for guide in NAME}
        self._sent = {}         # {title: fingerprint} of this run, failures too: the second round would find the same

    def addresses(self, app_ids, guide):
        """{app id: URL} of the guides that are published. An id that two apps of the team share names neither."""
        found = {app_id: self._server.titled(title(app_id, guide)) for app_id in app_ids}
        return {app_id: self._server.address(slugs[0]) for app_id, slugs in found.items() if len(slugs) == 1}

    def publish(self, name, guide, identity, fingerprint, build, services=None):
        """`build(folder)` writes the pages and returns the problems. `services`: for the page above all services."""
        if self._sent.get(name) == fingerprint:
            return
        try:
            sites = self._server.find(name)
            site = next((site for site in sites if site.identity == identity), None)
            if sites and not site:          # a second site with this title would confuse readers, and links to the app
                if name not in self._take_over or len(sites) > 1 or not sites[0].identity:
                    self._report["title_taken"].append({"guide": name, "urls": [self._server.address(other.slug) for other in sites], "from": [other.identity.get("repo") for other in sites]})
                    self._sent[name] = fingerprint
                    return
                site = sites[0]
            if site and services is not None:
                missing = sorted(set(site.details.get("services", [])) - set(services))
                if missing:
                    self._report["workspace_incomplete"].append({"guide": name, "missing_here": missing})
                    return
            if site and site.identity == identity and site.details.get("fingerprint") == fingerprint:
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
                slug = self._server.publish(Path(folder) / "guide", name, identity, details, self._team, READERS[guide], site)
        except NeedsLogin:
            raise
        except SiteError as error:
            self._report["failed"].append({"guide": name, "problems": [str(error)]})
            self._sent[name] = fingerprint
            return
        if name not in self._sent:
            self._report["published"].append({"guide": name, "url": self._server.address(slug), "new": not site})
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
        text = workspace_page.draft(services, guide, self.addresses([app.app_id for app in apps], guide))
        waiting = ", ".join(sorted({app.unmerged for app in apps if app.unmerged}))
        warning = UNMERGED[guide] % waiting if waiting else ""

        def build(folder):
            folder.mkdir()
            host.write_text(folder.parent / "index.archify.md", text)
            return archify.build_page(folder.parent / "index.archify.md", folder / "index.html", guide_pages.GUIDES[guide]["ask_buttons"], warning=warning)
        fingerprint = hashlib.sha256(json.dumps([text, warning, archify.VERSION, archify.PAGE_PROGRAM.read_text(encoding="utf-8")]).encode()).hexdigest()
        self.publish(title(ALL_SERVICES, guide), guide, {"all_services": True, "guide": guide}, fingerprint, build, sorted(app.app_id for app in apps))


# ---------------------------------------------------------------- where to publish

def settings_files(root, kind, repos):
    """The files that keep the server and the team; the first one that has them wins. A repo's file is committed, so
    colleagues publish to the same place."""
    shared = [root / dt.WORKSPACE_FILE] if kind == "workspace" else [folder / dt.WORKSPACE_FILE for folder, _ in [dt.find_workspace(repos[0])] if folder]
    return shared + [pipeline.state_path(repo) for repo in repos if pipeline.state_path(repo).exists()]


def choose_place(args, files):
    """({"server", "team"}, None), or (None, the question for the user). Raises NeedsLogin."""
    saved = next((found for found in (dt.load_json(path).get("publish") for path in files) if found), {})
    url = args.server or saved.get("server")
    if not url:
        return None, {"action": "ask_server"}
    server = ArtifactSite(url)
    teams = server.teams()
    if args.team:
        team = teams.get(args.team)
    else:
        team = saved.get("team") if saved.get("server") == server.server else next(iter(teams.values())) if len(teams) == 1 else None
    if team not in teams.values():
        if not teams:
            return None, {"action": "stop", "say": "Your account on %s is in no team. An administrator must create a team for the developers and add you (shared/references/hosting.md)." % server.server}
        return None, {"action": "ask_team", "teams": sorted(teams), "again_with": ["--server", server.server]}
    place = {"server": server.server, "team": team}
    changed = []
    for path in files:
        content = dt.load_json(path)
        if content.get("publish") != place:
            dt.save_json(path, dict(content, publish=place))
            changed.append(path)
    return dict(place, connection=server, saved_in=[str(path) for path in changed if path.name != dt.WORKSPACE_FILE]), None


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
        place, question = choose_place(args, settings_files(Path(args.root).resolve(), kind, documented))
        if question:
            return question
        report = {"published": [], "unchanged": 0, "unmerged": [], "behind": [], "title_taken": [], "failed": [], "workspace_incomplete": [], "skipped": []}
        apps = read_apps(repos, set(args.unmerged), report)
        publisher = Publisher(place["connection"], place["team"], args.take_over, report)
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
    return dict({"action": "done", "server": place["server"], "commit": place["saved_in"]}, **report)


def main():
    host.print_utf8()
    if sys.argv[1:2] == ["login"]:
        parser = argparse.ArgumentParser(prog="publish.py login")
        parser.add_argument("url")
        try:
            log_in(parser.parse_args(sys.argv[2:]).url, print)
        except (SiteError, KeyboardInterrupt) as error:
            sys.exit("Not logged in: %s" % (error or "stopped"))
        print("Logged in. Run the publish command again.")
        return
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".")
    parser.add_argument("--server", help="address of the artifact-site server")
    parser.add_argument("--team", help="name of the developers' team on that server")
    parser.add_argument("--unmerged", action="append", default=[], metavar="APP", help="publish this app although its text isn't on the main branch")
    parser.add_argument("--take-over", action="append", default=[], metavar="APP", help="replace the site of this app that another repo published")
    try:
        result = publish(parser.parse_args())
    except (SiteError, pipeline.Stop, RuntimeError, OSError, ValueError) as error:
        result = {"action": "stop", "say": str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=1))
    sys.exit(2 if result["action"] == "stop" else 0)


if __name__ == "__main__":
    main()
