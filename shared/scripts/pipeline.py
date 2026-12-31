#!/usr/bin/env python3
"""app-docs pipeline: the sequencing of a generate or update run, for one repo or a workspace of repos.

The orchestrator (a model) only launches agents, asks the user and prints the report. Everything else
happens here: which app needs what, every non-model step between agents, checking each agent's output on
disk, and resuming after an interruption. Each command prints one JSON action:

  start    begin or resume a run in the current folder (a repo, or a parent folder of repos)
  answer   record the user's answers to an "ask" action
  apps     record which detected candidates are apps (answer to a "classify" action)
  done     report finished (or failed) agent tasks
  next     the next action without reporting anything (after a restart, or when unsure)

Actions: ask, classify, agents (launch these tasks), wait (agents still running), stop, done (with the report).
Questions come at the start (once per run) and, mid-run, from steps that need the dev: which flows get a page
of their own, chunking, the review after each chunk, the data tables, and the agents' own questions.
"""
import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import code_index  # noqa: E402
import convert  # noqa: E402
import deployment  # noqa: E402
import docs_render  # noqa: E402
import docs_tool as dt  # noqa: E402
import erd  # noqa: E402
import flow_levels  # noqa: E402
import host  # noqa: E402
import page_files  # noqa: E402
import restart  # noqa: E402
import review_rules  # noqa: E402
import setup_check  # noqa: E402

SHARED = HERE.parent
TOOL = HERE / "docs_tool.py"
PARALLEL = 3          # agents at once: more only reaches a usage limit sooner, with more work cut off when it does
RUN_FILE = ".app-docs-run.json"
WORK = Path(dt.DOCS_DIR) / ".docgen" / ".work"

# Steps of each job. "app" and "flows" are agent steps; "data", "review", "fix", "check", "recheck", "devfix", "humanize"
# and "finish" have an agent part; "deployment", "pick" and "devreview" ask the dev; "assemble" is script only. In a job with chunks,
# "flows" (or "data") to "devfix" runs once per chunk (pipeline §5). A `fresh` job with `restart` replaces old docs, and an
# `update` job with `convert` writes pages from Markdown guides.
FLOW_JOB = ["app", "pick", "flows", "data", "assemble", "review", "fix", "recheck", "devreview", "devfix", "humanize", "finish"]
STEPS = {
    "fresh": ["deployment"] + FLOW_JOB,
    "update": ["deployment", "check"] + FLOW_JOB,
}
APP_MODE = {"fresh": "app", "update": "update"}
DATA_CHUNK = "data"   # the chunk that writes the data guide; always a job's last
PICK_LIMIT = 10       # an app with more flows than this lets the dev pick the full ones (conventions §9)
CHUNK_TOKENS = 1_000_000   # flow sections that cost more than this can be written in chunks


class Stop(Exception):
    """A condition the run can't get past without the user (printed as a stop action)."""


# ---------------------------------------------------------------- small helpers

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tool(repo, *args, codes=(0, 1)):
    """Run one docs_tool.py command and return its JSON. Exit 1 is a finding, not an error."""
    proc = host.run([sys.executable, str(TOOL), *args, "--repo", str(repo)], cwd=str(repo))
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        out = {"error": (proc.stderr or proc.stdout).strip()[-400:]}
    if proc.returncode not in codes or proc.returncode and "error" in out:      # Python ends with 1 too when it crashes
        raise RuntimeError("docs_tool %s: %s" % (args[0], out.get("error") or out))
    out["_code"] = proc.returncode
    return out


def own_command(run, command):
    """The start of a pipeline.py command that the orchestrator runs next."""
    return host.bash_command(HERE / "pipeline.py", command, "--root", Path(run["root"]))


def locations(repo):
    """The prompt lines that tell an agent where things are."""
    lines = ["Repo root: %s" % Path(repo).as_posix(), "Shared folder: %s" % SHARED.as_posix()]
    if host.WINDOWS:
        lines.append("Python: run %s wherever the references say python3" % host.python_in_bash())
    return lines


def state_path(repo):
    return Path(repo) / dt.DOCS_DIR / ".docgen" / "state.json"


def load_state(repo):
    path = state_path(repo)
    return dt.load_json(path) if path.exists() else None


def app_file(repo, app_id):
    return Path(repo) / dt.DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)


def rel(repo, path):
    return Path(path).relative_to(repo).as_posix()


def in_work(repo, *parts):
    path = Path(repo) / WORK / Path(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------- where the run is

def discover(folder):
    """("repo", [root]) inside a git repo, else ("workspace", [repos]): git repos one or two folders below,
    not descending into a repo once found (its nested clones and submodules belong to it), and skipping
    dependency folders such as vendor/ and node_modules/."""
    folder = Path(folder).resolve()
    top = host.run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"])
    if top.returncode == 0:
        return "repo", [Path(top.stdout.strip()).resolve()]

    def candidates(parent):
        try:
            children = sorted(p for p in parent.iterdir() if p.is_dir())
        except OSError:
            return []
        return [p for p in children if not p.name.startswith(".") and p.name not in dt.PRUNE_DIRS]

    repos = []
    for child in candidates(folder):
        if (child / ".git").exists():
            repos.append(child)
            continue
        repos += [grand for grand in candidates(child) if (grand / ".git").exists()]
    if not repos:
        raise Stop("Not inside a git repository, and no git repositories one or two folders below %s." % folder)
    return "workspace", repos


def run_file(root, kind):
    return Path(root) / RUN_FILE if kind == "workspace" else Path(root) / WORK / "run.json"


def load_run(root):
    kind, repos = discover(root)
    root = Path(root).resolve() if kind == "workspace" else repos[0]
    path = run_file(root, kind)
    if not path.exists():
        raise Stop("No run in progress here. Start one with /app-docs:generate or /app-docs:update.")
    return path, dt.load_json(path)


def save_run(path, run):
    dt.save_json(path, run)


# ---------------------------------------------------------------- calls between repos (workspace order)

CONFIG_SUFFIXES = (".env", ".env.example", ".yaml", ".yml", ".toml", ".properties", ".json", ".conf", ".ini")


def _config_text(repo, limit=400):
    """Config-like files of a repo (not code): where one service names the services it calls."""
    chunks, count = [], 0
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in dt.PRUNE_DIRS and not d.startswith(".")]
        for name in filenames:
            if name.endswith(CONFIG_SUFFIXES) or name.startswith((".env", "docker-compose", "compose")):
                if name in ("package.json", "package-lock.json", "composer.json", "composer.lock", "tsconfig.json"):
                    continue
                chunks.append(dt._read(Path(dirpath) / name, 50_000).lower())
                count += 1
                if count >= limit:
                    return "\n".join(chunks)
    return "\n".join(chunks)


def _reference_patterns(name):
    """Ways a config file points at another service, and not merely shares a word with it: a URL host
    (`http://wallet:8080`) or an address key (`WALLET_URL`, `DB_SERVICE_HOST`). A database or a path
    named like the service (`postgres://…/wallet`) doesn't count."""
    base = dt._kebab(name)
    forms = sorted({base, base.replace("-", "_"), base.replace("-", "")}, key=len, reverse=True)
    names = "|".join(re.escape(f) for f in forms)
    host = r"://(?:[^/\s@]*@)?(?:%s)(?=[:/.\"'\s]|$)" % names
    key = r"(?<![a-z0-9])(?:%s)[_-]?(?:svc[_-]|service[_-])?(?:url|uri|host|addr|address|endpoint|base[_-]?url|grpc[_-]addr|api[_-]url)(?![a-z0-9])" % names
    return re.compile("%s|%s" % (host, key), re.M)


def guess_calls(repos):
    """{repo name: [repo names it seems to call]}, from other repos' names in its config as URL hosts or
    address keys. A guess: it only orders the run, so callees are documented before their callers."""
    names = {Path(r).name: Path(r) for r in repos}
    patterns = {name: _reference_patterns(name) for name in names}
    calls = {}
    for name, path in names.items():
        text = _config_text(path)
        calls[name] = sorted(other for other in names if other != name and patterns[other].search(text))
    return calls


def callee_order(names, calls):
    """Callees before callers; a cycle is broken by name order, so the result is stable."""
    order, visiting = [], set()

    def visit(name):
        if name in order or name in visiting:
            return
        visiting.add(name)
        for callee in sorted(calls.get(name, [])):
            visit(callee)
        visiting.discard(name)
        order.append(name)
    for name in sorted(names):
        visit(name)
    return order


def workspace_file(root):
    return Path(root) / dt.WORKSPACE_FILE


def sync_workspace(root, repos):
    """Create or refresh the workspace file: repos in callee order. Calls are guessed again on every run
    unless someone set "calls_source": "manual" after editing them."""
    path = workspace_file(root)
    workspace = dt.load_json(path) if path.exists() else {}
    if workspace.get("calls_source") != "manual":
        workspace["calls"] = guess_calls(repos)
        workspace["calls_source"] = "guessed"
    by_name = {Path(r).name: Path(r) for r in repos}
    order = callee_order(by_name, workspace.get("calls", {}))
    workspace["repos"] = [{"path": by_name[n].relative_to(root).as_posix()} for n in order]
    dt.save_json(path, workspace)
    return [by_name[n] for n in order], workspace


# ---------------------------------------------------------------- environment

def find_skill(repo, name):
    home = Path.home()
    patterns = [home / ".claude" / "skills", Path(repo) / ".claude" / "skills", home / ".agents" / "skills"]
    for base in patterns:
        for folder in sorted(base.glob(name)) if base.is_dir() else []:
            if (folder / "SKILL.md").is_file():
                return folder
    plugins = home / ".claude" / "plugins"
    if plugins.is_dir():
        for skill_md in sorted(plugins.glob("**/skills/%s/SKILL.md" % name)):
            return skill_md.parent
    return None


def environment(repos, unattended):
    """What this computer has for a run, checked once. Stops when a program is missing that the run can't do without."""
    env = {"humanizer_skill": None, "notes": []}
    humanizer = find_skill(repos[0], "humanizer-indonesia")
    env["humanizer_skill"] = str(humanizer) if humanizer else None
    if not humanizer:
        env["notes"].append("humanizer-indonesia not installed: using the plugin's fallback rules. Install: "
                            "`git clone https://github.com/adhiprib/humanizer-indonesia ~/.claude/skills/humanizer-indonesia`")
    found = setup_check.archify_problems()
    if found:
        raise Stop("Nothing was started. archify writes the pages of the guides.\n%s" % setup_check.explain(found))
    found = setup_check.parser_problems() if any(code_index.has_code(r) for r in repos) else []
    if found and not unattended:
        raise Stop("Nothing was started. The code index, which saves the agents most of their searching, needs a parser.\n%s" % setup_check.explain(found))
    if found:
        env["notes"].append("no code index, so the agents searched the code themselves:\n%s" % setup_check.explain(found))
    return env


def preflight(repo, run):
    """The free, mechanical part of a run for one repo: meta, .gitignore, skill pins."""
    info = {"name": Path(repo).name, "notes": []}
    meta = tool(repo, "meta")
    meta.pop("_code", None)
    info["meta"] = meta
    if meta.get("windows_drive"):
        info["notes"].append("on a Windows drive under WSL: git runs several times slower, and line-ending noise can show every file as changed. Clone it into the Linux home folder.")
    if meta.get("web_url") is None:
        info["notes"].append("no `origin` remote: code references stay plain text, without GitLab links")
    elif meta.get("head_pushed") is False:
        info["notes"].append("HEAD isn't pushed yet: the Dev Guide's code links will 404 until you push it")
    if state_path(repo).exists():
        ensure_ignore(repo)
        if (Path(repo) / dt.DOCS_DIR / ".docgen" / "bin").exists() or (Path(repo) / dt.DOCS_DIR / ".docgen" / "gitlab-ci.app-docs.yml").exists():
            info["notes"].append("docs/.docgen/bin/ and docs/.docgen/gitlab-ci.app-docs.yml (the removed CI check) can be deleted, with their `include:` line")
        for name, key in (("humanizer-indonesia", "humanizer_skill"),):
            if run["env"].get(key):
                pin = tool(repo, "skill-pin", "--name", name, "--dir", run["env"][key])
                if pin.get("changed"):
                    info["notes"].append("%s changed since the last run (`%s` → `%s`): sections written in this run may read different from older ones. Nothing else is redone."
                                         % (name, (pin.get("previous") or {}).get("commit"), pin["pin"].get("commit")))
    return info


# ---------------------------------------------------------------- planning: which app needs what

def _job(name, **extra):
    return dict(extra, name=name)


def plan_repo(repo, run):
    """Questions to ask, candidates to classify, and the jobs of every app in one repo (after answers)."""
    key = str(repo)
    info = run["repos"][key]
    answers = run["answers"]
    state = load_state(repo)
    if state is None:
        if run["command"] == "update":
            info["notes"].append("not documented yet: run /app-docs:generate")
            info["skip"] = True
            return
        if key not in run.get("classified", {}):
            info["classify"] = dt.detect_apps(repo)
            return
        state = {"template_version": dt.TEMPLATE_VERSION, "apps": {}}
    drift = tool(repo, "drift") if state.get("apps") else {"apps": {}, "missing_app_state": [], "new_app_candidates": []}

    # new apps and apps whose state file is gone
    candidates = drift.get("new_app_candidates", [])
    if candidates and run["command"] == "generate" and key not in run.get("classified", {}):
        info["classify"] = candidates
        return
    if candidates and run["command"] == "update":
        info["notes"].append("new apps not documented: %s → run /app-docs:generate" % ", ".join(c["path"] for c in candidates))
    for app_id in drift.get("missing_app_state", []):
        if state["apps"][app_id].get("stage") != "done":
            continue                               # never documented, or its first job is still writing it
        if run["command"] == "generate":
            state["apps"][app_id].update(stage="pending")
            for k in ("job", "step", "jobs"):
                state["apps"][app_id].pop(k, None)
        else:
            info["notes"].append("%s has no app state: run /app-docs:generate" % app_id)
    for item in run.get("classified", {}).get(key, []):
        state["apps"].setdefault(item["id"], {"root": item["path"], "kind": item.get("kind"), "stage": "pending",
                                              "fsm": bool(run["options"].get("fsm"))})
    if run["options"].get("fsm"):
        for app in state["apps"].values():
            if not app.get("fsm"):
                app["fsm"] = True
                app["fsm_new"] = app.get("stage") == "done"

    legacy = [a for a, v in state["apps"].items() if v.get("stage") not in ("done", "pending") and "job" not in v]
    if legacy:
        info["legacy"] = legacy
        if answers.get("legacy") != "start-fresh":
            dt.save_json(state_path(repo), state)
            return
    info["restart"] = restart_plan(repo, run, state)
    info["convert"] = convert_plan(repo, run, state)
    for app_id, app in sorted(state["apps"].items()):
        if app_id in legacy:
            app.update(stage="pending" if not app_file(repo, app_id).exists() else "done", jobs=[], legacy=True)
            shutil.rmtree(Path(repo) / WORK / "fragments" / app_id, ignore_errors=True)
        if app.get("job"):
            if app["job"]["name"] in STEPS:
                continue                               # a run was cut off: resume where it stopped
            for k in ("job", "step", "jobs", "stage_error"):
                app.pop(k, None)
            app["stage"] = "done"
            info["notes"].append("%s: an upgrade job of an older version was cut off, and this version doesn't have it. The docs stay as they are." % app_id)
        if run["report"].get(key, {}).get(app_id, {}).get("status") == "done":
            continue                                   # finished earlier in this run
        jobs = []
        if app.get("stage") == "pending":
            jobs = [_job("fresh")]
        elif app.get("legacy") or app_id in info.get("restart", {}).get("apps", {}) and answers.get("restart") == "now":
            jobs = [_job("fresh", restart=True)]
        elif template_of(repo, app_id, state) < dt.OLDEST_TEMPLATE:
            info["notes"].append("%s: its docs are from a version that can't be updated any more. Start again with `/app-docs:generate restart %s`" % (app_id, app_id))
        else:
            stale = sorted(drift.get("apps", {}).get(app_id, {}).get("stale_sections", {}))
            app_state = dt.load_json(app_file(repo, app_id))
            if app_id in info["convert"]:
                if answers.get("convert") == "now":
                    jobs.append(_job("update", stale=stale, convert=True, fsm_new=bool(app.get("fsm_new"))))
                elif answers.get("convert"):
                    info["notes"].append("%s: its guides are still Markdown files, which this version doesn't update or publish. Run again to convert them to pages" % app_id)
            elif stale or app.get("fsm_new") or pick_waits(repo, app, app_id) or dt.missing_sections(repo, app_state):
                jobs.append(_job("update", stale=stale, fsm_new=bool(app.get("fsm_new"))))
        if jobs:
            app["jobs"] = jobs
        else:
            app.pop("jobs", None)
    dt.save_json(state_path(repo), state)
    ensure_ignore(repo)


def template_of(repo, app_id, state):
    return dt.app_template(dt.load_json(app_file(repo, app_id)), state) if app_file(repo, app_id).exists() else dt.TEMPLATE_VERSION


def restart_plan(repo, run, state):
    """{"asked": did the dev ask for it, "apps": {app id: estimated tokens}}: the apps to write again from zero, which the
    dev confirms: the ones named with `restart`, or without it the ones whose docs are too old to update."""
    wanted = run["options"].get("restart")
    done = [a for a, v in state["apps"].items() if v.get("stage") == "done" and not v.get("job") and app_file(repo, a).exists()
            and run["report"].get(str(repo), {}).get(a, {}).get("status") != "done"]
    if wanted:
        named = state["apps"] if wanted == "all" else wanted.split(",")
        chosen = [a for a in done if a in named]
        if "restart" not in run["answers"]:
            run["repos"][str(repo)]["notes"] += ["%s: not started again, because its last job isn't finished. That job goes on now" % a for a, v in sorted(state["apps"].items())
                                                 if a in named and v.get("job") and not v["job"].get("restart")]
    else:
        chosen = [a for a in done if template_of(repo, a, state) < dt.OLDEST_TEMPLATE]
    flows = {a: dt.load_json(app_file(repo, a)).get("flows", []) for a in chosen}
    return {"asked": bool(wanted), "apps": {a: dt.COST["fresh_app"] + dt.COST["data_app"] + dt.flows_cost(flows[a]) for a in chosen}}


def convert_plan(repo, run, state):
    """{app id: estimated tokens}: the finished apps whose guides are still Markdown files."""
    out = {}
    for app_id, app in state["apps"].items():
        if app.get("stage") != "done" or app.get("job") or not app_file(repo, app_id).exists() or template_of(repo, app_id, state) < dt.OLDEST_TEMPLATE:
            continue
        app_state = dt.load_json(app_file(repo, app_id))
        if convert.waits(app_state):
            missing = set(dt.missing_sections(repo, dict(app_state, template_version=dt.TEMPLATE_VERSION)))
            flows = [f for f in app_state.get("flows", []) if "app-flow/%s" % f["id"] in missing]
            out[app_id] = dt.flows_cost(flows) + dt.COST["fresh_app"] * (page_files.START_PAGE in missing)
    return out


def ensure_ignore(repo):
    ignore = Path(repo) / dt.DOCS_DIR / ".docgen" / ".gitignore"
    current = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    if ".work/" not in current:
        ignore.parent.mkdir(parents=True, exist_ok=True)
        host.write_text(ignore, current + ".work/\n")


def questions(run):
    out = []
    dirty = [(i["name"], i["meta"]["dirty_files"]) for i in run["repos"].values() if i["meta"].get("dirty") and not i.get("skip")]
    if dirty and "dirty" not in run["answers"]:
        listing = "; ".join("%s: %s" % (n, ", ".join(f[:5]) + (" …" if len(f) > 5 else "")) for n, f in dirty)
        out.append({"id": "dirty", "header": "Uncommitted", "question": "These repos have uncommitted changes (%s). Sections built on changed files get marked `+ uncommitted changes` and count as stale next time. Go on?" % listing,
                    "options": [{"value": "continue", "label": "Continue all"}, {"value": "commit-first", "label": "Commit first", "description": "Stop now; commit and run again"}],
                    "unattended": "continue"})
    restarts = [i for i in run["repos"].values() if i.get("restart", {}).get("apps")]
    if restarts and "restart" not in run["answers"]:
        asked = restarts[0]["restart"]["asked"]
        out.append({"id": "restart", "header": "Start again", "question": "%s: %s. Write their docs again from zero (at most about %dk tokens)? Kept: "
                    "hand-written blocks and facts, your answers, and your choice of flows."
                    % ("You asked to start these apps again" if asked else "The docs of these apps are too old to update",
                       "; ".join("%s: %s" % (i["name"], ", ".join(i["restart"]["apps"])) for i in restarts), sum(t for i in restarts for t in i["restart"]["apps"].values()) // 1000),
                    "options": [{"value": "now", "label": "Start again"}, {"value": "not-now", "label": "Not now", "description": "Their docs stay as they are"}],
                    "unattended": "now" if asked else "not-now"})
    waiting = [i for i in run["repos"].values() if set(i.get("convert", {})) - set(i.get("restart", {}).get("apps", {}))]
    if waiting and "convert" not in run["answers"]:
        out.append({"id": "convert", "header": "Convert", "question": "The guides of these apps are Markdown files: %s. This version writes HTML pages and doesn't update Markdown any more. "
                    "Write the pages now, from the old text and the code (at most about %dk tokens)? Pages that already exist are kept, and the Markdown files stay until you delete them."
                    % ("; ".join("%s: %s" % (i["name"], ", ".join(i["convert"])) for i in waiting), sum(t for i in waiting for t in i["convert"].values()) // 1000),
                    "options": [{"value": "now", "label": "Convert"}, {"value": "not-now", "label": "Not now", "description": "Their docs stay as they are"}],
                    "unattended": "not-now"})
    legacy = ["%s/%s" % (i["name"], a) for i in run["repos"].values() for a in i.get("legacy", [])]
    if legacy and "legacy" not in run["answers"]:
        out.append({"id": "legacy", "header": "Unfinished", "question": "These apps were left mid-run by app-docs 2.x, whose stages 3.0 doesn't continue: %s. Start them fresh (their partial work is redone), or stop and finish them with app-docs 2.10.3?" % ", ".join(legacy),
                    "options": [{"value": "start-fresh", "label": "Start fresh"}, {"value": "stop", "label": "Stop", "description": "Reinstall 2.10.3, finish, then upgrade"}],
                    "unattended": "stop"})
    return out


def plan(run):
    """Re-plan every repo until nothing is left to ask or classify; returns an ask/classify/stop action or None."""
    for key in run["order"]:
        info = run["repos"][key]
        if info.get("planned") or info.get("skip"):
            continue
        info.pop("classify", None)
        plan_repo(Path(key), run)
        if not info.get("classify") and not (info.get("legacy") and run["answers"].get("legacy") != "start-fresh"):
            info["planned"] = True
    asks = questions(run)
    if run.get("unattended"):
        for q in asks:
            run["answers"][q["id"]] = q["unattended"]
            run["notes"].append("unattended: answered %s = %s" % (q["id"], q["unattended"]))
        if asks:
            for info in run["repos"].values():
                info.pop("planned", None)
            return plan(run)
        asks = []
    if run["answers"].get("dirty") == "commit-first":
        return {"action": "stop", "say": "Stopped: commit (or stash) the changes, then run again."}
    if run["answers"].get("legacy") == "stop":
        return {"action": "stop", "say": "Stopped: apps left mid-run by app-docs 2.x. Reinstall 2.10.3 (`claude plugin install app-docs@app-docs` at that version), finish them, then upgrade."}
    if asks:
        return {"action": "ask", "questions": [{k: v for k, v in q.items() if k != "unattended"} for q in asks],
                "answer_with": "%s <id>=<value> …" % own_command(run, "answer")}
    pending = [{"repo": key, "candidates": info["classify"]} for key, info in run["repos"].items() if info.get("classify")]
    if pending:
        return {"action": "classify", "repos": pending,
                "rules": "Every candidate is an app (backends, frontends, workers, CLIs, libraries); a frontend and a backend are always separate apps. "
                         "Drop only containers with no code of their own (a package.json with `workspaces` whose packages are listed separately, a Maven `pom` aggregator) "
                         "and tooling nested inside another app (a package.json that only runs linters inside a Go service). Use suggested_id as the id. "
                         "Guess kind: backend | frontend | worker | cli | library.",
                "answer_with": "%s --json '{\"<repo>\": [{\"path\": \"…\", \"id\": \"…\", \"kind\": \"…\"}]}'" % own_command(run, "apps")}
    return None


# ---------------------------------------------------------------- the app list and the start budget

def app_order(run):
    """(repo, app id) in run order: repos callees first, apps by id."""
    out = []
    for key in run["order"]:
        state = load_state(key)
        if state:
            out += [(key, a) for a in sorted(state.get("apps", {}))]
    return out


def begin_jobs(run):
    """Move apps with planned jobs into work, up to --max-apps (apps already working count first)."""
    limit = run["options"].get("max_apps")
    started = run.setdefault("started", [])
    for key, app_id in app_order(run):
        state = load_state(key)
        app = state["apps"][app_id]
        tag = "%s::%s" % (key, app_id)
        if app.get("job") and tag not in started:
            started.append(tag)
    for key, app_id in app_order(run):
        state = load_state(key)
        app = state["apps"][app_id]
        tag = "%s::%s" % (key, app_id)
        if app.get("job") or not app.get("jobs"):
            continue
        if limit is not None and len(started) >= limit:
            if tag not in run.setdefault("deferred", []):
                run["deferred"].append(tag)
            continue
        if tag in run.get("deferred", []):
            run["deferred"].remove(tag)
        start_next_job(key, app_id, state)
        started.append(tag)


def start_next_job(repo, app_id, state=None):
    state = state or load_state(repo)
    app = state["apps"][app_id]
    job = app["jobs"].pop(0)
    if app.pop("fsm_new", False) and job["name"] == "update":
        job["fsm_new"] = True
    app.pop("legacy", None)
    app.update(job=job, step=STEPS[job["name"]][0], stage="working", stage_at=now(), job_started=now(), flows_done=[])
    for key in ("stage_error", "flows_todo", "chunks", "chunk", "chunked", "fix_round"):
        app.pop(key, None)
    if not app["jobs"]:
        app.pop("jobs")
    dt.save_json(state_path(repo), state)


def set_app(repo, app_id, **fields):
    state = load_state(repo)
    app = state["apps"][app_id]
    for k, v in fields.items():
        if v is None:
            app.pop(k, None)
        else:
            app[k] = v
    app["stage_at"] = now()
    dt.save_json(state_path(repo), state)
    return app


# ---------------------------------------------------------------- agent prompts

def reading_list(agent, fsm=False, short_only=False):
    """The reference files a writing agent reads: only what it needs. `short_only`: a flow agent without a full flow."""
    if agent == "app-documenter":
        return ["conventions.md", "state-schema.md", "facts-schema.md", "page-guide.md §1, §2, §5, §7, §8, §9", "page-examples/dev/index.archify.md",
                "page-examples/user/index.archify.md"] + (["state-machines.md"] if fsm else [])
    if short_only:
        return ["page-guide.md", "page-examples/dev/reload-config.archify.md", "page-examples/user/reload-config.archify.md", "facts-schema.md (Rules, flow_details, messages, logs)"]
    return ["page-guide.md", "page-examples/dev/inquiry.archify.md", "page-examples/user/inquiry.archify.md", "facts-schema.md (Rules, flow_details, messages, logs)"]


def header(repo, run):
    meta = dict(run["repos"][str(repo)]["meta"])
    for k in ("dirty_files", "windows_drive"):
        meta.pop(k, None)
    return "\n".join(locations(repo) + ["Meta: %s" % json.dumps(meta, ensure_ascii=False)])


def other_apps(repo, app_id, run):
    """The ids of the other documented apps, for text about calls between them."""
    return ", ".join(other for key in run["order"]
                     for other in sorted((load_state(key) or {"apps": {}})["apps"]) if (key, other) != (str(repo), app_id)) or "none"


def app_prompt(repo, app_id, job, run):
    state = load_state(repo)
    app = state["apps"][app_id]
    mode = APP_MODE[job["name"]]
    fsm = bool(app.get("fsm"))
    lines = [header(repo, run),
             "Mode: %s" % mode,
             "App: id=%s root=%s kind=%s" % (app_id, app.get("root"), app.get("kind") or "guess"),
             "FSM: %s" % ("on" if fsm else "off"),
             "Reading list (under the Shared folder's references/; nothing else from there): %s" % "; ".join(reading_list("app-documenter", fsm)),
             "Other apps (conventions §12): %s" % other_apps(repo, app_id, run)]
    if mode == "update":
        drift = tool(repo, "drift").get("apps", {}).get(app_id, {})
        drift.pop("to_check", None)
        # the check already sorted out what needs no change
        drift["stale_sections"] = {k: v for k, v in drift.get("stale_sections", {}).items() if k in job.get("stale", [])}
        lines.append("Drift: %s" % json.dumps(drift, ensure_ascii=False))
        lines += changes_line(repo, app_id, job)
        lines.append("FSM newly enabled: %s" % ("yes" if job.get("fsm_new") else "no"))
        app_state = dt.load_json(app_file(repo, app_id))
        if page_files.START_PAGE in dt.missing_sections(repo, app_state):
            lines.append("Start page: missing. Write it. Old guides in Markdown: %s" % (", ".join(app_state.get("markdown", {}).values()) or "none"))
    earlier = restart.earlier_flows(repo, app_id)
    if earlier:
        lines.append("Earlier flow ids (docs written before; give a flow with the same label the same id, everything else is new): %s" % json.dumps(earlier, ensure_ascii=False))
    lines += [index_line(repo, app_id, app.get("root")), definitions_line(repo, app_id, app.get("root"))]
    if job.get("reinventoried"):
        lines.append("Dev answers: the dev just answered your questions. Apply them: re-detect the flows if an answer "
                     "changes the inventory, and correct what they correct. Leave everything else as it is.")
    lines.append(answers_line(repo, app_id))
    lines.append("Questions for the dev: %s" % (WORK / "questions" / app_id / "app.json").as_posix())
    lines.append("Write: per your mode. Return a summary of 10 lines or fewer.")
    return "\n".join(lines)


def changes_line(repo, app_id, job):
    """The prompt line that points a writing agent at the code changes since its sections were written."""
    plan = check_file(repo, app_id, "plan")
    return ["Code changes since these sections were written (`changes` per section): %s" % rel(repo, plan)] if job["name"] == "update" and plan.exists() else []


def check_prompt(repo, app_id, plan, out):
    return "\n".join(locations(repo) + ["App: %s" % app_id, "Changes and sections: %s" % rel(repo, plan), "Write results to: %s" % rel(repo, out)])


def index_line(repo, app_id, root):
    """Write the app's code index for its agents. Returns the prompt line that points at it."""
    try:
        text = code_index.CodeIndex(repo).overview(root or ".") if code_index.has_code(repo) else ""
    except code_index.ParserMissing:
        text = ""
    if not text:
        return "Code index: none"
    path = Path(repo) / WORK / "index" / ("%s.md" % app_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    host.write_text(path, text)
    return "Code index: %s" % rel(repo, path)


def definitions_line(repo, app_id, root):
    """Write the tables that SQL files define for an app's agents. Returns the prompt line that points at them."""
    found = erd.definitions(repo, app_id, root or ".")
    if not found.schema.tables:
        return "Table definitions: none"
    path = in_work(repo, "index", "%s-tables.md" % app_id)
    host.write_text(path, erd.overview(found))
    return "Table definitions: %s (from %s)" % (rel(repo, path), ", ".join(found.files[:20]))


def answers_line(repo, app_id):
    path = answers_file(repo, app_id)
    return "Dev answers (read them before you ask anything): %s" % (rel(repo, path) if path.exists() else "none yet")


def flow_prompt(repo, made, run, fsm):
    """`made`: one item of what `docs_tool.py briefs` returns."""
    brief = made["brief"]
    questions = Path(brief.replace("/briefs/", "/questions/")).parent / ("flows-%s" % Path(brief).name)
    return "\n".join([header(repo, run), "Brief: %s" % brief, answers_line(repo, Path(brief).parent.name),
                      "Other apps (link: [text](app:<id>)): %s" % other_apps(repo, Path(brief).parent.name, run),
                      "Questions for the dev: %s" % questions.as_posix(),
                      "Reading list (under the Shared folder's references/; nothing else from there): %s" % "; ".join(reading_list("page-writer", fsm, made["short_only"]))]
                     + changes_line(repo, Path(brief).parent.name, load_state(repo)["apps"][Path(brief).parent.name]["job"]))


def review_prompt(repo, app_id, keys, out, doubts=None):
    """`keys`: the sections to review. `doubts`: findings of the first reviewer that sent these sections on."""
    app_state = dt.load_json(app_file(repo, app_id))
    plan = in_work(repo, "review", app_id, "%s-plan.json" % Path(out).stem)
    dt.save_json(plan, {"sections": dt.review_sections(repo, app_state, keys)})
    data = review_rules.DATA_KEY in keys
    reading = ["review.md", "conventions.md §1, §7–9%s" % (", §13" if data else ""), "page-guide.md §2–8"] + (["facts-schema.md (data)"] if data else [])
    lines = locations(repo) + [
        "Mode: review", "App state: %s" % rel(repo, app_file(repo, app_id)), "Facts: docs/.docgen/facts/%s.json" % app_id,
        "Reading list (under the Shared folder's references/; nothing else from there): %s" % "; ".join(reading),
        "Sections to review, each with its place and its code: %s" % rel(repo, plan)]
    if doubts:
        lines.append("Suspected errors in these sections, from a quicker reviewer (check each; report the ones that hold as your own findings): %s" % rel(repo, doubts))
    return "\n".join(lines + ["Write findings to: %s" % rel(repo, out)])


def recheck_prompt(repo, app_id, errors, out):
    return "\n".join(locations(repo) + [
        "Mode: recheck", "App state: %s" % rel(repo, app_file(repo, app_id)), "Facts: docs/.docgen/facts/%s.json" % app_id,
        "Errors to check: %s" % rel(repo, errors), "Write results to: %s" % rel(repo, out)])


def fixer_prompt(repo, app_id, findings=None, problems=None):
    """`findings`: the review file to apply; `problems`: what stops the build of the pages. Without both: the dev's review."""
    source = ("Findings: %s" % rel(repo, findings) if findings else "Build problems: %s" % rel(repo, problems) if problems else
              "Dev review: %s" % (WORK / ("devreview-%s.json" % app_id)).as_posix())
    return "\n".join(locations(repo) + ["App: %s" % app_id, "App state: %s" % rel(repo, app_file(repo, app_id)), source])


def data_prompt(repo, app_id, run, mode, tables=None, given=None, missing=None):
    state = load_state(repo)
    app = state["apps"][app_id]
    existing = dt.load_json(app_file(repo, app_id)).get("sections", {}).get("op:%s" % dt.DATA_SECTION)
    lines = [header(repo, run), "Mode: %s" % mode,
             "App: id=%s root=%s kind=%s" % (app_id, app.get("root"), app.get("kind") or "guess"),
             "App state: %s" % rel(repo, app_file(repo, app_id)), answers_line(repo, app_id), definitions_line(repo, app_id, app.get("root")),
             "Reading list (under the Shared folder's references/; nothing else from there): %s" % (
                 "conventions.md §7, §13; facts-schema.md (data)" if mode == "tables" else
                 "conventions.md §7, §13; facts-schema.md (Rules, data); voice-operator-docs.md"),
             "Questions for the dev: %s" % (WORK / "questions" / app_id / ("data-%s.json" % mode)).as_posix()]
    if mode == "tables":
        lines.append(index_line(repo, app_id, app.get("root")))
        lines.append("Write the table list to: %s" % (WORK / ("data-%s-tables.json" % app_id)).as_posix())
    else:
        lines += ["Tables (confirmed by the dev): %s" % ", ".join(tables),
                  "Procedure sources given for this run (read them, never copy them anywhere): %s" % (
                      "; ".join("%s → %s" % kv for kv in sorted(given.items())) or "none"),
                  "Procedures without a source: %s" % (", ".join(missing) or "none"),
                  "Existing data section: %s" % (json.dumps(existing, ensure_ascii=False) if existing else "none"),
                  "Write to: %s (data.json, then state.json last)" % (WORK / "data" / app_id).as_posix()]
    return "\n".join(lines)


def humanizer_prompt(repo, app_id, run, restore=None):
    lines = locations(repo) + [
             "App state: %s" % rel(repo, app_file(repo, app_id)),
             "Plan: %s" % (WORK / ("humanize-%s-plan.json" % app_id)).as_posix(),
             "humanizer-indonesia skill: %s" % (run["env"].get("humanizer_skill") or "none")]
    if restore:
        lines.append("Facts to restore: %s" % json.dumps(restore, ensure_ascii=False))
    return "\n".join(lines)


# ---------------------------------------------------------------- tasks

def add_task(run, repo, app_id, agent, prompt, step, **extra):
    n = sum(1 for t in run["tasks"].values() if t["repo"] == str(repo) and t["app"] == app_id) + 1
    task_id = "%s/%s/%s-%d" % (Path(repo).name, app_id, step, n)
    run["tasks"][task_id] = dict(extra, repo=str(repo), app=app_id, agent=agent, prompt=prompt, step=step,
                                 status="queued", created=now())
    return task_id


def step_tasks(run, repo, app_id, step):
    return [t for t in run["tasks"].values() if t["repo"] == str(repo) and t["app"] == app_id and t["step"] == step
            and t.get("job_seq") == task_seq(repo, app_id)]


def job_seq(repo, app_id):
    """Tasks belong to one job of one app; a later job of the same app starts with no tasks."""
    app = load_state(repo)["apps"][app_id]
    return "%s@%s" % ((app.get("job") or {}).get("name"), app.get("job_started"))


def task_seq(repo, app_id):
    """Tasks belong to one chunk of one job: the next chunk's steps start with no tasks."""
    return "%s#%d" % (job_seq(repo, app_id), load_state(repo)["apps"][app_id].get("chunk", 0))


def current_chunk(app):
    """The chunk the job is on ({"name": group or "flows" or "data", "flows": [...]}), or None for jobs without
    chunks (3.0 jobs resumed mid-way)."""
    return app["chunks"][app.get("chunk", 0)] if app.get("chunks") else None


def app_snapshot(repo, app_id):
    """Hash of every section's text, to find the sections a job changed (the review and humanizer scope)."""
    app_state = dt.load_json(app_file(repo, app_id))
    sections = dt._app_sections(Path(repo), app_state)
    return {"%s:%s" % (kind, sid): hashlib.sha256(text.encode()).hexdigest()[:16] for kind, secs in sections.items() for sid, text in secs.items()}


def flows_for(repo, app_id, job):
    app_state = dt.load_json(app_file(repo, app_id))
    flows = app_state.get("flows", [])
    written = [f for f in flow_levels.active(flows) if flow_levels.has_page(f, flows)]
    if job["name"] != "update":
        return [f["id"] for f in written]
    stale = {k.split("/", 1)[1] for k in job.get("stale", []) if k.split(":", 1)[1].startswith("app-flow/")}
    sections = app_state.get("sections", {})
    return [f["id"] for f in written if f["id"] in stale or flow_levels.needs_rewrite(f, flows, sections.get("dev:app-flow/%s" % f["id"]))]


def pick_waits(repo, app, app_id):
    """Did the dev change `flow_pick` (state.json) by hand, so that a flow must change its level?"""
    saved = app.get("flow_pick")
    if not saved or not app_file(repo, app_id).exists():
        return False
    full = {f["id"]: flow_levels.level(f) == "full" for f in flow_levels.active(dt.load_json(app_file(repo, app_id)).get("flows", []))}
    return any(full.get(f) is False for f in saved.get("include", [])) or any(full.get(f) for f in saved.get("exclude", []))


# ---------------------------------------------------------------- advancing one app

def report_of(run, repo, app_id):
    return run["report"].setdefault(str(repo), {}).setdefault(app_id, {"validator": [], "notes": [], "problems": []})


def add_problem(run, repo, app_id, text):
    problems = report_of(run, repo, app_id)["problems"]
    if text not in problems:
        problems.append(text)


def advance(run, repo, app_id):
    """Run script steps and create agent tasks for one app until it waits on an agent. Returns True if anything moved."""
    moved = False
    while True:
        state = load_state(repo)
        app = state["apps"][app_id]
        job = app.get("job")
        if not job or app.get("stage") == "failed":
            return moved
        step = app["step"]
        handler = STEP_HANDLERS[step]
        result = handler(run, repo, app_id, job)
        if result in ("wait", "ask"):
            return moved
        moved = True
        if result == "failed":
            return moved
        if result == "again":            # the handler moved the job to another step itself
            continue
        next_step(run, repo, app_id)


def next_step(run, repo, app_id):
    state = load_state(repo)
    app = state["apps"][app_id]
    steps = STEPS[app["job"]["name"]]
    i = steps.index(app["step"])
    if app["step"] == "devfix" and app.get("chunk", 0) + 1 < len(app.get("chunks") or []):
        first = "flows" if "flows" in steps else "data"
        set_app(repo, app_id, chunk=app.get("chunk", 0) + 1, step=first, flows_todo=None, flows_done=[])
        return
    if i + 1 < len(steps):
        set_app(repo, app_id, step=steps[i + 1])
        return
    if app.get("jobs"):
        start_next_job(repo, app_id)
        return
    set_app(repo, app_id, stage="done", job=None, step=None, flows_todo=None, flows_done=None, job_started=None)
    report_of(run, repo, app_id)["status"] = "done"


def fail_app(run, repo, app_id, why):
    set_app(repo, app_id, stage="failed", stage_error=why)
    r = report_of(run, repo, app_id)
    r["status"] = "failed"
    r["error"] = "%s (at %s)" % (why, load_state(repo)["apps"][app_id].get("step"))


def app_job(repo, app_id):
    return load_state(repo)["apps"][app_id].get("job")


def ensure_job_start(run, repo, app_id):
    """Once per job: the keep-block snapshot (once per run) and the section snapshot for the scope."""
    marker = "%s::%s" % (repo, app_id)
    if marker not in run.setdefault("kept", []) and app_file(repo, app_id).exists() and not restart.in_progress(repo, app_id) and not (app_job(repo, app_id) or {}).get("convert"):
        tool(repo, "keep-snapshot", "--app-state", rel(repo, app_file(repo, app_id)), "--out", str(in_work(repo, "keep-%s.json" % app_id)))
        run["kept"].append(marker)
    before = in_work(repo, "sections-before-%s.json" % app_id)
    if not before.exists() or dt.load_json(before).get("job") != job_seq(repo, app_id):
        known = app_file(repo, app_id).exists()
        app_state = dt.load_json(app_file(repo, app_id)) if known else {}
        dt.save_json(before, {"job": job_seq(repo, app_id), "sections": app_snapshot(repo, app_id) if known else {},
                              "levels": {f["id"]: flow_levels.level(f) for f in app_state.get("flows", [])}, "markdown": app_state.get("markdown")})


def restore_script_part(repo, app_id):
    """The scripts own `level` and `markdown`: undo what the app agent did to them, or a dropped level would rewrite its page."""
    before = dt.load_json(Path(repo) / WORK / ("sections-before-%s.json" % app_id))
    app_state = dt.load_json(app_file(repo, app_id))
    for flow in app_state.get("flows", []):
        flow.pop("important", None)
        flow.pop("level", None)
        if flow["id"] in before.get("levels", {}):
            flow["level"] = before["levels"][flow["id"]]
    app_state.pop("markdown", None)
    if before.get("markdown"):
        app_state["markdown"] = before["markdown"]
    dt.save_json(app_file(repo, app_id), app_state)


def keep_restore(run, repo, app_id, final=False):
    snap = Path(repo) / WORK / ("keep-%s.json" % app_id)
    if not snap.exists():
        return                       # documented for the first time in this run: nothing was there to keep
    out = tool(repo, "keep-restore", "--app-state", rel(repo, app_file(repo, app_id)), "--before", str(snap), *(["--final"] if final else []))
    notes = report_of(run, repo, app_id)["notes"]
    if out.get("restored"):
        notes.append("hand-written blocks put back: %s" % ", ".join(sorted(set(out["restored"]))))
    if out.get("moved"):
        notes.append("hand-written blocks of sections that don't exist any more were moved to the section around them, or to the notes: %s" % ", ".join(out["moved"]))


def ensure_chunk_start(repo, app_id):
    """Once per chunk: the section snapshot a later chunk's review scope is measured from."""
    path = in_work(repo, "sections-chunk-%s.json" % app_id)
    if not path.exists() or dt.load_json(path).get("seq") != task_seq(repo, app_id):
        dt.save_json(path, {"seq": task_seq(repo, app_id), "sections": app_snapshot(repo, app_id)})


def review_scope(repo, app_id, job):
    """The section keys to review: the job's scope for a job's first chunk (or a job without chunks), the
    sections a later chunk changed, and for the data chunk its section alone (its review has one focus). A data guide
    that the job's data chunk writes again waits for that chunk."""
    app = load_state(repo)["apps"][app_id]
    chunk = current_chunk(app)
    if chunk is not None and chunk["name"] == DATA_CHUNK:
        return ["op:%s" % dt.DATA_SECTION]
    if chunk is None or app.get("chunk", 0) == 0:
        keys = scope(repo, app_id, job)
        keys = sorted(app_snapshot(repo, app_id)) if keys is None else keys
        later = any(c["name"] == DATA_CHUNK for c in app.get("chunks") or [])
        return [k for k in keys if not (later and k == review_rules.DATA_KEY)]
    before = dt.load_json(Path(repo) / WORK / ("sections-chunk-%s.json" % app_id)).get("sections", {})
    return sorted(k for k, v in app_snapshot(repo, app_id).items() if before.get(k) != v)


def scope(repo, app_id, job):
    """None for the whole guide, else the section keys this job changed."""
    if job["name"] == "fresh":
        return None
    before = dt.load_json(Path(repo) / WORK / ("sections-before-%s.json" % app_id)).get("sections", {})
    after = app_snapshot(repo, app_id)
    return sorted(k for k, v in after.items() if before.get(k) != v)


# Each step handler returns "next" (step finished), "wait" (an agent task is queued or running) or "failed".

def check_file(repo, app_id, name):
    return in_work(repo, "check", app_id, "%s.json" % name)


def step_check(run, repo, app_id, job):
    """Before an update rewrites anything: a small agent reads the changed lines of the sections that the script can't
    decide, and says which ones are still right. Those stay as they are, also in later runs. Then only the steps that the
    rest needs: no app agent when only flow sections changed, nothing at all when no section did."""
    if job.get("convert") and convert.waits(dt.load_json(app_file(repo, app_id))):
        app_state = dt.load_json(app_file(repo, app_id))
        blocks = convert.to_pages(repo, app_state)
        dt.save_json(in_work(repo, "keep-%s.json" % app_id), blocks)        # first: a run that is cut off here converts again
        dt.save_json(app_file(repo, app_id), app_state)
    ensure_job_start(run, repo, app_id)
    plan, out = check_file(repo, app_id, "plan"), check_file(repo, app_id, "results")
    tasks = step_tasks(run, repo, app_id, "check")
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    if not tasks:
        for path in (plan, out):
            path.unlink(missing_ok=True)
        drift = tool(repo, "drift").get("apps", {}).get(app_id, {})
        missing = dt.missing_sections(repo, dt.load_json(app_file(repo, app_id)))
        to_check = {sid: found for sid, found in (drift.get("to_check") or {}).items() if sid not in missing}
        job["stale"] = sorted({k for k in drift.get("stale_sections", {}) if k.split(":", 1)[1] not in to_check}
                              | {"%s:%s" % (kind, sid) for sid in missing for kind in ("dev", "op")})
        set_app(repo, app_id, job=job)
        if to_check:
            app_state = dt.load_json(app_file(repo, app_id))
            docs = {kind: dt.guide_docs(repo, app_state, kind) for kind in ("dev", "op")}
            entries = {"app-flow/%s" % f["id"]: dt.entries_now(repo, app_state, f)[:1] for f in app_state.get("flows", [])}
            changes, sections = [], []
            for sid, found in sorted(to_check.items()):
                for change in found:
                    if change not in changes:
                        changes.append(change)
                place = dt.section_place(docs["dev"], sid) or dt.section_place(docs["op"], sid)
                sections.append(dict(place or {}, section=sid, changes=["C%d" % (changes.index(c) + 1) for c in found],
                                     **({"entry": entries[sid][0]} if entries.get(sid) else {})))
            dt.save_json(plan, {"changes": [dict(c, id="C%d" % n) for n, c in enumerate(changes, 1)], "sections": sections})
            add_task(run, repo, app_id, "change-checker", check_prompt(repo, app_id, plan, out), "check", job_seq=task_seq(repo, app_id), out=str(out),
                     description="%s: check %d changes against %d sections" % (app_id, len(changes), len(sections)))
            return "wait"
    apply_check(run, repo, app_id, job, plan, read_result(out, "results"))
    job = load_state(repo)["apps"][app_id]["job"]
    sections = {k.split(":", 1)[1] for k in job["stale"]}
    if any(not s.startswith("app-flow/") and s != dt.DATA_SECTION for s in sections) or job.get("fsm_new"):
        return "next"
    waits = pick_waits(repo, load_state(repo)["apps"][app_id], app_id)
    set_app(repo, app_id, step="pick" if sections or waits else "finish")
    return "again"


def apply_check(run, repo, app_id, job, plan, results):
    """Add the sections that need a rewrite to the job, and remember for the others up to which version of the code they
    are right. A section without a result needs a rewrite."""
    planned = dt.load_json(plan) if plan.exists() else {"changes": [], "sections": []}
    told = {r.get("section"): r for r in results or []}
    if planned["sections"] and results is None:
        add_problem(run, repo, app_id, "the change check wrote no results: every section that a change can touch is written again")
    app_state = dt.load_json(app_file(repo, app_id))
    known = app_state.get("sections", {})
    working = set(dt.changed_paths_outside_docs(repo))
    paths = {c["id"]: c["path"] for c in planned["changes"]}
    stale = {k.split(":", 1)[1] for k in job["stale"]}
    report = []
    for section in planned["sections"]:
        result = told.get(section["section"], {})
        same = result.get("changed") is False
        report.append({"section": section["section"], "changed": not same, "reason": result.get("reason") or "no answer from the check"})
        if not same:
            stale |= {section["section"]} | set(result.get("also") or [])
            continue
        for key in ("dev:" + section["section"], "op:" + section["section"]):
            for path in {paths[c] for c in section["changes"]} - working:
                if path in known.get(key, {}).get("files", []):
                    known[key].setdefault("checked", {})[path] = dt.blob_at(repo, "HEAD", path)
    job["stale"] = sorted({k for k in known if k.split(":", 1)[1] in stale and known[k].get("status") != "removed"} | {k for k in job["stale"] if k not in known})
    dt.pin_entries(repo, app_state, working)
    dt.pin_entries(repo, app_state, working, move=[s.split("/", 1)[1] for s in stale if s.startswith("app-flow/")])
    dt.save_json(app_file(repo, app_id), app_state)
    set_app(repo, app_id, job=job)
    report_of(run, repo, app_id)["check"] = report


def step_app(run, repo, app_id, job):
    tasks = step_tasks(run, repo, app_id, "app")
    if job.get("restart") and not tasks:
        dt.save_json(in_work(repo, "keep-%s.json" % app_id), restart.set_aside(repo, app_id))
    ensure_job_start(run, repo, app_id)
    if not tasks:
        move_references(repo, app_id, job, lambda sid: not sid.startswith("app-flow/"))
        add_task(run, repo, app_id, "app-documenter", app_prompt(repo, app_id, job, run), "app", job_seq=task_seq(repo, app_id),
                 description="%s: %s (%s)" % (app_id, "document app" if job["name"] == "fresh" else job["name"], Path(repo).name))
        return "wait"
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    if any(t["status"] == "failed" for t in tasks):
        fail_app(run, repo, app_id, next(t.get("error") for t in tasks if t["status"] == "failed") or "app-documenter failed")
        return "failed"
    problem = verify_app(repo, app_id)
    if problem:
        fail_app(run, repo, app_id, problem)
        return "failed"
    settle_app(run, repo, app_id, job)
    return "next"


def move_references(repo, app_id, job, wanted):
    """Before an agent writes the stale sections that `wanted` chooses: bring their code references up to date."""
    sids = {k.split(":", 1)[1] for k in job.get("stale", [])}
    if any(map(wanted, sids)):
        app_state = dt.load_json(app_file(repo, app_id))
        dt.move_references(repo, app_state, sorted(filter(wanted, sids)))
        dt.save_json(app_file(repo, app_id), app_state)


def settle_app(run, repo, app_id, job):
    """After the app agent: give the flows their levels back, fill in what needs no judgement, bring back what a
    restart kept, and record the sections that the agent wrote or checked."""
    restore_script_part(repo, app_id)
    app_state, state = dt.load_json(app_file(repo, app_id)), load_state(repo)
    app = state["apps"][app_id]
    app_state.update(app_id=app_id, root=app.get("root", "."), kind=app.get("kind"), fsm=bool(app.get("fsm")), template_version=dt.TEMPLATE_VERSION)
    if job.get("restart"):
        dt.save_json(in_work(repo, "keep-%s.json" % app_id), restart.bring_back(repo, app_id, app_state, app.get("flow_pick")))
        dt.save_json(state_path(repo), state)
    before = dt.load_json(Path(repo) / WORK / ("sections-before-%s.json" % app_id))["sections"]
    dt.save_json(app_file(repo, app_id), app_state)
    written = {k for k, text in app_snapshot(repo, app_id).items() if before.get(k) != text} | set(job.get("stale", [])) | ({"dev:app-flow"} if job["name"] == "fresh" else set())
    dt.record_sections(repo, app_state, {k for k in written if not k.split(":", 1)[1].startswith("app-flow/") and k != review_rules.DATA_KEY})
    dt.save_json(app_file(repo, app_id), app_state)
    keep_restore(run, repo, app_id)


def verify_app(repo, app_id):
    path = app_file(repo, app_id)
    try:
        app_state = dt.load_json(path)
    except (OSError, ValueError):
        return "app-documenter finished without a readable app state (%s)" % rel(repo, path)
    missing = [guide for guide in dt.GUIDES if not page_files.draft(repo, app_id, guide, page_files.START_PAGE).exists()]
    if missing or "flows" not in app_state:
        return "app-documenter finished without %s" % ("its flows" if "flows" not in app_state else "the start page of the guide: %s" % ", ".join(missing))
    return None


def step_flows(run, repo, app_id, job):
    ensure_job_start(run, repo, app_id)
    chunk = current_chunk(load_state(repo)["apps"][app_id])
    if chunk is not None and chunk["name"] == DATA_CHUNK:
        return "next"
    ensure_chunk_start(repo, app_id)
    tasks = step_tasks(run, repo, app_id, "flows")
    app = load_state(repo)["apps"][app_id]
    if app.get("flows_todo") is None:
        chunk = current_chunk(app)
        set_app(repo, app_id, flows_todo=chunk["flows"] if chunk is not None else flows_for(repo, app_id, job))
        app = load_state(repo)["apps"][app_id]
    todo = [f for f in app["flows_todo"] if f not in app.get("flows_done", [])]
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    if tasks:
        # every task of this step finished: flows without a complete fragment are reported and stay without a page
        missing = [f for f in todo]
        if missing:
            add_problem(run, repo, app_id, "flows not documented (their agent stopped early): %s" % ", ".join(missing))
            set_app(repo, app_id, stage_error="flows missing: %s" % ", ".join(missing))
        return "next"
    if not todo:
        return "next"
    move_references(repo, app_id, job, lambda sid: sid[9:] in todo)
    briefs = tool(repo, "briefs", "--app-state", rel(repo, app_file(repo, app_id)), "--flows", ",".join(todo))
    for b in briefs.get("briefs", []):
        add_task(run, repo, app_id, "page-writer", flow_prompt(repo, b, run, bool(app.get("fsm"))), "flows",
                 job_seq=task_seq(repo, app_id), flows=b["flows"],
                 description="%s: flows %s" % (app_id, ",".join(b["flows"])[:40]))
    return "wait" if briefs.get("briefs") else "next"


def step_assemble(run, repo, app_id, job):
    state_rel = rel(repo, app_file(repo, app_id))
    marker = "%s::%s" % (repo, app_id)
    refresh = marker not in run.setdefault("owners_refreshed", [])
    out = tool(repo, "assemble", "--app-state", state_rel, *(["--refresh-owners"] if refresh else []))
    for p in out.get("problems", []):
        add_problem(run, repo, app_id, "assemble %s: %s" % (p["flow"], p["error"]))
    keep_restore(run, repo, app_id)
    if refresh:
        run["owners_refreshed"].append(marker)
    tool(repo, "facts-snapshot", "--app-state", state_rel, "--out", str(in_work(repo, "facts-%s-draft.json" % app_id)))
    return "next"


def review_file(repo, app_id, name="findings"):
    """`findings`: what the review of the current chunk found, {"sections": [...], "findings": [...]}; `open-1`, …: the
    high findings that a second check found still wrong."""
    return in_work(repo, "review", app_id, "%s.json" % name)


def read_result(path, key):
    """The list a reviewer wrote, or None when it wrote nothing usable."""
    try:
        found = dt.load_json(path).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    return found if isinstance(found, list) else None


def step_review(run, repo, app_id, job):
    """Each reviewer gets its sections (review_rules.assignments); sections where Sonnet found something serious go to
    Opus once more. Ends with one findings file for the chunk."""
    first, second = step_tasks(run, repo, app_id, "review"), step_tasks(run, repo, app_id, "review-2")
    merged = review_file(repo, app_id)

    def add(agent, keys, step, number, doubts=None):
        out = review_file(repo, app_id, "%s-%d" % (step, number))
        out.unlink(missing_ok=True)                 # one from an earlier job must not count as this one
        add_task(run, repo, app_id, agent, review_prompt(repo, app_id, keys, out, doubts), step, job_seq=task_seq(repo, app_id), out=str(out),
                 sections=keys, description="%s: review %d sections" % (app_id, len(keys)))
    if not first:
        merged.unlink(missing_ok=True)
        planned = review_rules.assignments(review_scope(repo, app_id, job), dt.load_json(app_file(repo, app_id)).get("flows", []))
        for number, (agent, keys) in enumerate(planned, 1):
            add(agent, keys, "review", number)
        return "wait" if planned else "next"
    if any(t["status"] in ("queued", "running") for t in first + second):
        return "wait"
    found = {id(t): read_result(t["out"], "findings") for t in first + second}
    if None in found.values():
        fail_app(run, repo, app_id, "a review wrote no findings file; the next run reviews again")
        return "failed"
    quick = [f for t in first if t["agent"] == review_rules.QUICK for f in found[id(t)]]
    doubtful = review_rules.doubtful(quick, [k for t in first if t["agent"] == review_rules.QUICK for k in t["sections"]])
    if doubtful and not second:
        doubts = review_file(repo, app_id, "doubts")
        dt.save_json(doubts, {"findings": review_rules.high(quick)})
        add(review_rules.DEEP, doubtful, "review-2", 1, doubts)
        return "wait"
    deep = [f for t in first + second if t["agent"] == review_rules.DEEP for f in found[id(t)]]
    findings = review_rules.merge(deep, quick, doubtful)
    dt.save_json(merged, {"sections": [k for t in first for k in t["sections"]], "findings": findings})
    review = report_of(run, repo, app_id).setdefault("review", {"findings": 0, "by_severity": {}})
    review["findings"] += len(findings)
    for f in findings:
        severity = f.get("severity", "?")
        review["by_severity"][severity] = review["by_severity"].get(severity, 0) + 1
    return "next"


def fix_round(repo, app_id):
    """(number, findings file, findings) of the fix that the app is at. The first round has every finding, the next ones
    only the serious ones that are still wrong."""
    number = load_state(repo)["apps"][app_id].get("fix_round") or 1
    path = review_file(repo, app_id, "findings" if number == 1 else "open-%d" % (number - 1))
    return number, path, (read_result(path, "findings") or [])


def step_fix(run, repo, app_id, job):
    number, path, findings = fix_round(repo, app_id)
    if not findings:
        return "next"
    step = "fix" if number == 1 else "fix-%d" % number
    tasks = step_tasks(run, repo, app_id, step)
    if not tasks:
        add_task(run, repo, app_id, "doc-fixer", fixer_prompt(repo, app_id, path), step, job_seq=task_seq(repo, app_id), description="%s: apply review" % app_id)
        return "wait"
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    if any(t["status"] == "failed" for t in tasks):
        add_problem(run, repo, app_id, "doc-fixer failed: findings not applied (%s)" % rel(repo, path))
    state_rel = rel(repo, app_file(repo, app_id))
    keep_restore(run, repo, app_id)
    draft = Path(repo) / WORK / ("facts-%s-draft.json" % app_id)
    if draft.exists():
        diff = tool(repo, "facts-diff", "--app-state", state_rel, "--before", str(draft))
        if diff.get("changes"):
            report_of(run, repo, app_id)["fix_changed_facts"] = ["%s guide, page %s lost %s, added %s" % (page_files.GUIDE[c["doc"]], c["page"], c["lost"], c["added"]) for c in diff["changes"]][:10]
    return "next"


def step_recheck(run, repo, app_id, job):
    """Opus checks only the serious findings after their fix. Still wrong: fixed and checked once more, then published
    with a warning."""
    merged = review_file(repo, app_id)
    if not merged.exists():
        return "next"
    number, _, findings = fix_round(repo, app_id)
    serious = review_rules.high(findings)
    still_open = []
    if serious:
        step = "recheck" if number == 1 else "recheck-%d" % number
        tasks = step_tasks(run, repo, app_id, step)
        if not tasks:
            errors, out = review_file(repo, app_id, "errors-%d" % number), review_file(repo, app_id, step)
            dt.save_json(errors, {"errors": serious})
            out.unlink(missing_ok=True)
            add_task(run, repo, app_id, review_rules.DEEP, recheck_prompt(repo, app_id, errors, out), step, job_seq=task_seq(repo, app_id), out=str(out),
                     description="%s: check %d serious errors again" % (app_id, len(serious)))
            return "wait"
        if any(t["status"] in ("queued", "running") for t in tasks):
            return "wait"
        results = read_result(tasks[-1]["out"], "results")
        if results is None:
            fail_app(run, repo, app_id, "the second check wrote no results file; the next run checks again")
            return "failed"
        still_open = review_rules.still_open(serious, results)
        if still_open and number < review_rules.ROUNDS:
            dt.save_json(review_file(repo, app_id, "open-%d" % number), {"findings": still_open})
            set_app(repo, app_id, step="fix", fix_round=number + 1)
            return "again"
    app_state = dt.load_json(app_file(repo, app_id))
    review_rules.record_open(app_state, dt.load_json(merged)["sections"], still_open, docs_render.load_facts(repo, app_id))
    dt.save_json(app_file(repo, app_id), app_state)
    set_app(repo, app_id, fix_round=None)
    return "next"


def step_humanize(run, repo, app_id, job):
    state_rel = rel(repo, app_file(repo, app_id))
    tasks = step_tasks(run, repo, app_id, "humanize")
    if not tasks:
        sc = scope(repo, app_id, job)
        if sc is not None:
            sc = [k for k in sc if k.startswith("op:")]
            if not sc:
                return "next"
        plan_out = tool(repo, "humanize-plan", "--app-state", state_rel, "--skill", run["env"].get("humanizer_skill") or "none",
                        *(["--scope", ",".join(sc)] if sc else []))
        if not plan_out.get("paragraphs") and not plan_out.get("facts_strings"):
            return "next"
        tool(repo, "facts-snapshot", "--app-state", state_rel, "--out", str(in_work(repo, "facts-%s-prehuman.json" % app_id)))
        add_task(run, repo, app_id, "operator-humanizer", humanizer_prompt(repo, app_id, run), "humanize", job_seq=task_seq(repo, app_id),
                 pass_no=1, description="%s: humanize User Guide" % app_id)
        return "wait"
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    keep_restore(run, repo, app_id)
    diff = tool(repo, "facts-diff", "--app-state", state_rel, "--before", str(Path(repo) / WORK / ("facts-%s-prehuman.json" % app_id)), "--only", "op", "--strict")
    if diff.get("changes"):
        if len(tasks) == 1:
            add_task(run, repo, app_id, "operator-humanizer", humanizer_prompt(repo, app_id, run, restore=diff["changes"]), "humanize",
                     job_seq=task_seq(repo, app_id), pass_no=2, description="%s: humanizer, restore facts" % app_id)
            return "wait"
        report_of(run, repo, app_id)["validator"].append("humanizer-fact-changed: %s" % "; ".join(
            "%s lost %s added %s" % (c["page"], c["lost"], c["added"]) for c in diff["changes"])[:300])
    return "next"


def step_finish(run, repo, app_id, job):
    """Build the HTML pages and check the facts. The doc-fixer gets one try at what stops the build; what is left goes
    into the report, and the pages of the last good build stay."""
    state_rel = rel(repo, app_file(repo, app_id))
    tasks = step_tasks(run, repo, app_id, "finish")
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    keep_restore(run, repo, app_id, final=True)
    out = tool(repo, "validate", "--app-state", state_rel)
    broken = [f for f in out.get("failures", []) if f["rule"] == "page"]
    if broken and not tasks:
        problems = in_work(repo, "build-%s.json" % app_id)
        dt.save_json(problems, {"problems": broken})
        add_task(run, repo, app_id, "doc-fixer", fixer_prompt(repo, app_id, problems=problems), "finish", job_seq=task_seq(repo, app_id),
                 description="%s: correct %d build problems" % (app_id, len(broken)))
        return "wait"
    if job.get("restart"):
        restart.finish(repo, app_id)
    tool(repo, "stamp", "--app-state", state_rel)
    missing = deployment.gaps(deployment.load(repo, app_id)) if load_state(repo)["apps"][app_id].get("kind") != "library" else []
    if missing:
        add_problem(run, repo, app_id, "the guides don't say how to deploy to production (%s). Run `/app-docs:deployment %s`, or fill in %s"
                    % (", ".join(missing), app_id, deployment.path(".", app_id).as_posix()))
    r = report_of(run, repo, app_id)
    r["validator"] = [v for v in r["validator"] if v.startswith("humanizer-")] + ["%s: %s: %s" % (f["rule"], f["doc"], f["message"]) for f in out.get("failures", [])]
    r["warnings"] = out.get("warnings", [])[:10]
    r["open"] = out.get("open", [])
    r.setdefault("jobs", []).append("convert" if job.get("convert") else job["name"])
    return "next"


# ---------------------------------------------------------------- the dev's part: questions mid-run

def ask(run, questions):
    """Queue the questions a step waits for; the next action asks them. True while one is unanswered.
    Unattended, each takes its `unattended` value at once, and the run notes it."""
    pending = [q for q in questions if q["id"] not in run["answers"]]
    for q in pending:
        if run.get("unattended"):
            run["answers"][q["id"]] = q["unattended"]
            run["notes"].append("unattended: answered %s = %s" % (q["id"], q["unattended"]))
        else:
            run.setdefault("asks", {})[q["id"]] = q
    return bool(pending) and not run.get("unattended")


def answers_file(repo, app_id):
    """The dev's answers to agents' questions: committed, read by every later agent, written only here."""
    return Path(repo) / dt.DOCS_DIR / ".docgen" / "answers" / ("%s.json" % app_id)


def agent_questions(repo, app_id):
    """Questions the app's agents left for the dev (pipeline §5), minus those answered in an earlier run."""
    folder = Path(repo) / WORK / "questions" / app_id
    path = answers_file(repo, app_id)
    answered = {a.get("question") for a in dt.load_json(path).get("answers", [])} if path.exists() else set()
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            items = dt.load_json(path).get("questions", [])
        except (OSError, ValueError, AttributeError):
            continue          # an agent cut off mid-write: its questions are lost, the run isn't
        for q in items:
            if q.get("question") and q["question"] not in answered and q["question"] not in {o["question"] for o in out}:
                out.append(dict(q, by=path.stem))
    return out


def question_asks(base, questions):
    return [{"id": "q:%s:%d" % (base, i), "header": "Question",
             "question": "%s%s" % (q["question"], " (%s)" % q["context"] if q.get("context") else ""),
             "options": [{"value": "answer", "label": "Answer it", "description": "Type the answer", "text": True},
                         {"value": "unknown", "label": "Don't know", "description": "Saved as unknown; the docs keep it marked"},
                         {"value": "later", "label": "Ask me later", "description": "Not saved; an agent asks again when it meets it"}],
             "unattended": "later"} for i, q in enumerate(questions)]


def store_answers(run, repo, app_id, base, questions):
    """Save the dev's answers (answers_file) and clear the question files. Returns the answers that say
    something (not "unknown")."""
    path = answers_file(repo, app_id)
    saved = dt.load_json(path) if path.exists() else {"answers": []}
    real = []
    for i, q in enumerate(questions):
        value = run["answers"].get("q:%s:%d" % (base, i))
        if value in (None, "later"):
            if value == "later":
                report_of(run, repo, app_id)["notes"].append("question left for later: %s" % q["question"][:120])
            continue
        entry = {"question": q["question"], "answer": value, "by": q["by"], "date": datetime.date.today().isoformat()}
        saved["answers"].append(entry)
        if value != "unknown":
            real.append(entry)
    if saved["answers"]:
        path.parent.mkdir(parents=True, exist_ok=True)
        dt.save_json(path, saved)
    shutil.rmtree(Path(repo) / WORK / "questions" / app_id, ignore_errors=True)
    return real


def ask_base(repo, app_id, job, step):
    """Question ids are unique within a run: one job per app, one chunk or step per question."""
    return "%s/%s/%s/%s" % (Path(repo).name, app_id, job["name"], step)


def step_deployment(run, repo, app_id, job):
    """Ask the dev once how the app gets to production, before any agent starts. The build writes the answers into both guides."""
    app = load_state(repo)["apps"][app_id]
    if app.get("kind") == "library" or deployment.path(repo, app_id).exists():
        return "next"
    base = ask_base(repo, app_id, job, "deployment")
    file = deployment.path(".", app_id).as_posix()
    if ask(run, [{"id": "deploy:" + base, "header": "Deployment", "unattended": "later",
                  "question": "How does %s get to production? Both guides show operators and developers what you answer: where the release is, what to save first, the steps, the checks and the rollback." % app_id,
                  "options": [{"value": "now", "label": "Answer now", "description": "6 questions"},
                              {"value": "file", "label": "Fill in a file", "description": "I make %s, and you fill it in later" % file},
                              {"value": deployment.NOT_DEPLOYED, "label": "Not deployed on its own", "description": "For example a library"},
                              {"value": "later", "label": "Ask me next time", "description": "Both guides show that nobody answered yet"}]}]):
        return "ask"
    reply = run["answers"]["deploy:" + base]
    if reply == "later":
        return "next"
    replies = {"method": reply} if reply == deployment.NOT_DEPLOYED else {}
    if reply not in ("file", deployment.NOT_DEPLOYED):
        asks = deployment.questions(repo, app_id, app.get("root") or ".")
        if ask(run, [{"id": "deploy-%s:%s" % (q["part"], base), "header": q["header"], "question": q["question"], "options": q["options"], "unattended": "unknown"} for q in asks]):
            return "ask"
        replies = {q["part"]: run["answers"]["deploy-%s:%s" % (q["part"], base)] for q in asks}
    for part, why in deployment.save(repo, app_id, replies).items():
        add_problem(run, repo, app_id, "your answer about the deployment (%s) wasn't saved, because %s. Run `/app-docs:deployment %s` again" % (part, why, app_id))
    return "next"


def match_flows(text, flows):
    """(ids, unmatched patterns) for the dev's patterns, comma-separated. Each matches a flow's label, id or
    entry path, case-insensitive, with * and ?: `payment/*` matches entry paths under any payment/
    folder, `0200/*` an ISO 8583 MTI's flows, `POST /v1/*` routes."""
    ids, unmatched = set(), []
    for pattern in [p.strip().lower() for p in re.split(r"[,\n]", text or "") if p.strip()]:
        hit = {f["id"] for f in flows
               for x in (f.get("label", ""), f["id"], (f.get("entry") or "").split(":", 1)[0])
               if fnmatch.fnmatch(x.lower(), pattern) or fnmatch.fnmatch(x.lower(), "*/" + pattern)}
        ids |= hit
        if not hit:
            unmatched.append(pattern)
    return ids, unmatched


def _modules(flows):
    counts = {}
    for f in flows:
        folder = (f.get("entry") or "?").split(":", 1)[0].rsplit("/", 1)[0] if "/" in (f.get("entry") or "") else "."
        counts[folder] = counts.get(folder, 0) + 1
    return ", ".join("%s (%d)" % kv for kv in sorted(counts.items(), key=lambda kv: -kv[1])[:12])


def complete_erd(run, repo, app_id, root):
    """Add the tables that the app agent left out of the facts. Returns the names of the app's tables that no SQL file defines."""
    facts, found = docs_render.load_facts(repo, app_id), erd.definitions(repo, app_id, root)
    index = dt._code_index(repo)
    erd.add_used_tables(facts, found, index.tables(root) if index else [], dt._sql_corpus(repo, root))
    dt.save_json(docs_render.facts_path(repo, app_id), facts)
    for text in found.schema.unread[:10]:
        add_problem(run, repo, app_id, "this SQL about a table can't be read, so the ERD can miss something: %s" % text)
    return erd.undefined(facts, found)


def definition_asks(app_id, base, names):
    return [{"id": "ddl:" + base, "header": "Tables", "unattended": "later",
             "question": "%d tables of %s have no definition in the repo: %s. The ERD can then show only the columns that the code uses. Type the path of an export "
                         "with the structure of the tables (CREATE TABLE, no data). It is saved as %s: commit it."
                         % (len(names), app_id, ", ".join("`%s`" % name for name in names[:15]) + (" …" if len(names) > 15 else ""), erd.export_path(".", app_id).as_posix()),
             "options": [{"value": "export", "label": "Give an export", "description": "Type the path of the .sql file", "text": True},
                         {"value": "never", "label": "Continue without it", "description": "The ERD marks these tables (partial). You aren't asked again"},
                         {"value": "later", "label": "Ask me next time"}]}]


def keep_definitions(run, repo, app_id, base, app):
    """Act on the answer to definition_asks. `ddl` in the app's state says that the dev isn't asked again."""
    reply = run["answers"].get("ddl:" + base, "later")
    if app.get("ddl") or reply == "later":
        return
    problem = erd.save_export(repo, app_id, reply) if reply != "never" else None
    if problem:
        add_problem(run, repo, app_id, "the table definitions weren't saved, and the next run asks again: %s" % problem)
        return
    app["ddl"] = "never" if reply == "never" else "given"
    missing = complete_erd(run, repo, app_id, app.get("root", ".")) if reply != "never" else []
    if missing:
        add_problem(run, repo, app_id, "the export doesn't define these tables, so the ERD marks them (partial): %s. Add them to %s"
                    % (", ".join(missing), rel(repo, erd.export_path(repo, app_id))))


def step_pick(run, repo, app_id, job):
    """The dev's part before any flow is written: the app agent's questions (a real answer sends the app agent
    back once to apply it), which flows are full when there are more than PICK_LIMIT (asked on fresh and
    restart, or only for new flows when the choice was saved), and whether to work in chunks.
    Ends with the guides matching the choice (docs_tool flow-pick) and the job's chunks."""
    state = load_state(repo)
    app = state["apps"][app_id]
    app_state = dt.load_json(app_file(repo, app_id))
    flows = app_state.get("flows", [])
    active = flow_levels.active(flows)
    base = ask_base(repo, app_id, job, "pick")
    questions = agent_questions(repo, app_id)
    asks = question_asks(base, questions)
    saved = app.get("flow_pick")
    new = [f for f in active if saved and "known" in saved and f["id"] not in saved["known"]]
    by_rule = flow_levels.suggest_full(flows, keep_levels=job["name"] == "update")
    missing = complete_erd(run, repo, app_id, app.get("root", "."))
    if missing and not app.get("ddl"):
        asks += definition_asks(app_id, base, missing)
    if len(active) > PICK_LIMIT and saved and new:
        asks.append({"id": "new:" + base, "header": "New flows", "unattended": "rule",
                     "question": "%s has %d new flows since your saved choice: %s. Which get a full page? Type patterns to pick some (e.g. `0200/*`, `payment/*`)."
                                 % (app_id, len(new), ", ".join("`%s`" % f.get("label", f["id"]) for f in new[:20]) + (" …" if len(new) > 20 else "")),
                     "options": [{"value": "rule", "label": "As your saved choice says", "description": "`%s`" % saved.get("rule", "ranking")},
                                 {"value": "all-new", "label": "All new ones"}, {"value": "none", "label": "None", "description": "They get a short page"},
                                 {"value": "patterns", "label": "Some of them", "description": "Type patterns", "text": True}]})
    elif len(active) > PICK_LIMIT and not saved and job["name"] == "fresh":
        suggested = json.loads(json.dumps(flows))
        flow_levels.set_levels(suggested, by_rule)
        number = flow_levels.counts(suggested)
        listing = in_work(repo, "flows-%s.md" % app_id)
        host.write_text(listing, "\n".join("- %s · `%s` (%s) %s · %s" % (
            flow_levels.level(f), f.get("label"), f["id"], f.get("entry", ""), ", ".join(f.get("effects", [])) or "reads only") for f in flow_levels.active(suggested)) + "\n")
        asks += [{"id": "pick:" + base, "header": "Flows", "unattended": "ranking",
                  "question": "%s has %d flows (by folder: %s; full list in %s). Which are important enough for a full page with a deep review? "
                              "Every other flow gets a short page with the same two diagrams. To pick by module or pattern, type them, comma-separated: "
                              "`payment/*` (entry paths), `0200/*` (ISO 8583 MTI), `POST /v1/*` (routes)."
                              % (app_id, len(active), _modules(active), rel(repo, listing)),
                  "options": [{"value": "ranking", "label": "Plugin's pick (%d)" % number["full"], "description": "Moves money, hard to reverse, or calls another system; at most %d. Then %d short pages; %d flows are on the page of one with the same steps"
                                                                                                    % (flow_levels.FULL_LIMIT, number["short"], number["list"])},
                              {"value": "all", "label": "All %d flows" % len(active)},
                              {"value": "patterns", "label": "By module or pattern", "description": "Type them, comma-separated", "text": True}]},
                 {"id": "remember:" + base, "header": "Remember", "unattended": "no",
                  "question": "Save this choice for later runs of %s? They then ask only about new flows. To change it later, edit or delete "
                              "`apps.%s.flow_pick` in docs/.docgen/state.json." % (app_id, app_id),
                  "options": [{"value": "yes", "label": "Save it"}, {"value": "no", "label": "Ask again next time"}]}]
    if ask(run, asks):
        return "ask"
    if store_answers(run, repo, app_id, base, questions) and not job.get("reinventoried"):
        for task in step_tasks(run, repo, app_id, "app"):
            task["status"], task["job_seq"] = "retried", None
        job["reinventoried"] = True
        set_app(repo, app_id, job=job, step="app")
        return "again"
    keep_definitions(run, repo, app_id, base, app)

    answer = run["answers"].get("pick:" + base)
    if answer is not None:
        if answer == "ranking":
            picked = by_rule
        elif answer == "all":
            picked = {f["id"] for f in active}
        else:
            picked, unmatched = match_flows(answer, active)
            if unmatched:
                add_problem(run, repo, app_id, "patterns that matched no flow: %s" % ", ".join(unmatched))
        if run["answers"].get("remember:" + base) == "yes":
            saved = app["flow_pick"] = {"rule": answer, "include": [], "exclude": [], "known": sorted(f["id"] for f in active)}
    elif saved:
        rule = saved.get("rule", "ranking")
        picked = by_rule if rule == "ranking" else (
            {f["id"] for f in active} if rule == "all" else match_flows(rule, active)[0])
        reply = run["answers"].get("new:" + base)
        if reply not in (None, "rule"):
            chosen = {f["id"] for f in new} if reply == "all-new" else (set() if reply == "none" else match_flows(reply, new)[0])
            saved["include"] = sorted(set(saved.get("include", [])) | chosen)
            saved["exclude"] = sorted(set(saved.get("exclude", [])) | {f["id"] for f in new} - chosen)
        saved["known"] = sorted(f["id"] for f in active)
        picked = (picked | set(saved.get("include", []))) - set(saved.get("exclude", []))
    else:
        picked = by_rule
    dt.save_json(state_path(repo), state)
    tool(repo, "flow-pick", "--app-state", rel(repo, app_file(repo, app_id)), "--flows", ",".join(sorted(picked)))

    todo = flows_for(repo, app_id, job)
    groups = {}
    for f in dt.load_json(app_file(repo, app_id)).get("flows", []):
        if f["id"] in todo:
            groups.setdefault(f.get("group") or "all", []).append(f["id"])
    chunked = False
    tokens = dt.flows_cost([f for f in dt.load_json(app_file(repo, app_id)).get("flows", []) if f["id"] in todo])
    if tokens > CHUNK_TOKENS and len(groups) > 1:
        if ask(run, [{"id": "chunks:" + base, "header": "Chunks", "unattended": "all",
                      "question": "%d flow pages for %s are about %dk tokens: on Claude Pro this can use one or more whole 5-hour windows. "
                                  "Write them in chunks, one flow group at a time (%d groups), each reviewed by Opus and then stopped for your review?"
                                  % (len(todo), app_id, tokens // 1000, len(groups)),
                      "options": [{"value": "chunks", "label": "In chunks (%d stops)" % len(groups)}, {"value": "all", "label": "All at once"}]}]):
            return "ask"
        chunked = run["answers"].get("chunks:" + base) == "chunks"
    chunks = [{"name": g, "flows": ids} for g, ids in groups.items()] if chunked else [{"name": "flows", "flows": todo}]
    data_section = "op:%s" % dt.DATA_SECTION
    sections = dt.load_json(app_file(repo, app_id)).get("sections", {})
    if job["name"] == "fresh" or data_section in job.get("stale", []) or data_section not in sections:
        chunks.append({"name": DATA_CHUNK})
    set_app(repo, app_id, chunks=chunks, chunk=0, chunked=chunked or None)
    return "next"


def step_data(run, repo, app_id, job):
    """The data chunk: the data agent lists the master and config tables and the procedures the app calls,
    the dev confirms the tables and gives procedure sources (never kept), the agent writes, and
    data-assemble puts it in the facts and the User Guide."""
    ensure_job_start(run, repo, app_id)
    app = load_state(repo)["apps"][app_id]
    chunk = current_chunk(app)
    if chunk is None or chunk["name"] != DATA_CHUNK:
        return "next"
    found_file = Path(repo) / WORK / ("data-%s-tables.json" % app_id)
    tasks = step_tasks(run, repo, app_id, "data-tables")
    if not tasks:
        if found_file.exists():
            found_file.unlink()
        add_task(run, repo, app_id, "data-documenter", data_prompt(repo, app_id, run, "tables"), "data-tables",
                 job_seq=task_seq(repo, app_id), description="%s: find master and config tables" % app_id)
        return "wait"
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    try:
        found = dt.load_json(found_file)
    except (OSError, ValueError):
        fail_app(run, repo, app_id, "the data agent wrote no table list (%s)" % rel(repo, found_file))
        return "failed"
    candidates = [t["name"] for t in found.get("tables", []) if t.get("role") in ("master", "config")]
    procedures = found.get("procedures", [])
    base = ask_base(repo, app_id, job, "data")
    questions = agent_questions(repo, app_id)
    asks = [{"id": "tables:" + base, "header": "Tables", "unattended": "use",
             "question": "Master and config tables of %s (read by the app, written by people): %s. The User Guide gets SQL to add, change, "
                         "delete and deactivate rows of each. Use this list? To change it, type the table names, comma-separated."
                         % (app_id, ", ".join("`%s` (%s)" % (t["name"], t.get("why", "")) for t in found.get("tables", []) if t.get("role") in ("master", "config")) or "none found"),
             "options": [{"value": "use", "label": "Use this list (%d)" % len(candidates)},
                         {"value": "other", "label": "Another list", "description": "Type the table names, comma-separated", "text": True},
                         {"value": "none", "label": "No tables", "description": "The section says there is nothing to change by hand"}]}]
    asks += [{"id": "proc:%s:%d" % (base, i), "header": "Procedure", "unattended": "continue",
              "question": "%s calls the stored procedure `%s` (%s); its code is in the database, not in the repo. Give its source for this run "
                          "(a file path, or paste it: it's read once and never kept), or continue without it (the guide then says its effect is unknown)."
                          % (app_id, p.get("name"), p.get("called_at", "")),
              "options": [{"value": "continue", "label": "Continue without it"},
                          {"value": "give", "label": "Give the source", "description": "A file path, or paste it", "text": True}]}
             for i, p in enumerate(procedures)]
    asks += question_asks(base, questions)
    if ask(run, asks):
        return "ask"
    store_answers(run, repo, app_id, base, questions)
    reply = run["answers"].get("tables:" + base, "use")
    tables = candidates if reply == "use" else ([] if reply == "none" else [t.strip() for t in re.split(r"[,\n]", reply) if t.strip()])
    given, missing = {}, []
    for i, p in enumerate(procedures):
        value = run["answers"].get("proc:%s:%d" % (base, i), "continue")
        source = Path(value) if Path(value).is_absolute() else Path(repo) / value
        if value != "continue" and source.is_file():
            given[p["name"]] = str(source)
        else:
            missing.append(p["name"])
            if value != "continue":
                add_problem(run, repo, app_id, "procedure source not found: %s" % value)
    out_dir = Path(repo) / WORK / "data" / app_id
    if tables:
        writes = step_tasks(run, repo, app_id, "data-write")
        if not writes:
            shutil.rmtree(out_dir, ignore_errors=True)
            add_task(run, repo, app_id, "data-documenter", data_prompt(repo, app_id, run, "write", tables, given, missing), "data-write",
                     job_seq=task_seq(repo, app_id), description="%s: write the data guide (%d tables)" % (app_id, len(tables)))
            return "wait"
        if any(t["status"] in ("queued", "running") for t in writes):
            return "wait"
        if not (out_dir / "state.json").exists():
            fail_app(run, repo, app_id, "the data agent finished without %s" % rel(repo, out_dir / "state.json"))
            return "failed"
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        dt.save_json(out_dir / "data.json", {"dialect": None, "tables": []})
        dt.save_json(out_dir / "state.json", {"files": []})
    try:
        tool(repo, "data-assemble", "--app-state", rel(repo, app_file(repo, app_id)))
    except RuntimeError as error:
        fail_app(run, repo, app_id, str(error))
        return "failed"
    keep_restore(run, repo, app_id)
    return "next"


def pages_to_read(repo, app_id, chunk):
    """Build the pages of a chunk for the dev. Returns where to open them."""
    if chunk["name"] == DATA_CHUNK:                 # the last chunk: every page exists
        opened = tool(repo, "pages", "--app", app_id)["open"]
    else:                                           # page by page, because links to the pages of later chunks open nothing yet
        flows = dt.load_json(app_file(repo, app_id)).get("flows", [])
        pages = [p for p in page_files.drafts(repo, app_id, "dev") if page_files.flow_of(p, [f["id"] for f in flows]) in chunk["flows"]]
        opened = sorted({Path(path).parent.as_posix() for page in pages for path in tool(repo, "pages", "--app", app_id, "--only", page)["open"]})
    return ", ".join(opened) or "%s/%s/pages (drafts)" % (dt.DOCS_DIR, app_id)


def step_devreview(run, repo, app_id, job):
    """After a chunk is written, reviewed and fixed: the agents' questions, and (chunked jobs and the data
    chunk) the dev's review. Notes and answers go to devfix; nothing to ask goes straight on."""
    app = load_state(repo)["apps"][app_id]
    chunk = current_chunk(app)
    base = ask_base(repo, app_id, job, "review-%s" % (chunk or {}).get("name", "all"))
    questions = agent_questions(repo, app_id)
    asks = question_asks(base, questions)
    notes_file = Path(dt.DOCS_DIR) / ".docgen" / "review" / ("%s-%s.md" % (app_id, (chunk or {}).get("name", "all")))
    if chunk is not None and (chunk["name"] == DATA_CHUNK or app.get("chunked")):
        opened = pages_to_read(repo, app_id, chunk)
        what = ("the data guide (the User Guide's data pages, in %s)" % opened if chunk["name"] == DATA_CHUNK else
                "flow group `%s` (%s) in %s" % (chunk["name"], ", ".join(chunk.get("flows", [])), opened))
        findings = len(read_result(review_file(repo, app_id), "findings") or [])
        warned = {k.split(":", 1)[1] for k in read_result(review_file(repo, app_id), "sections") or []}
        errors = [e for e in dt.load_json(app_file(repo, app_id)).get("open_errors", []) if e["section"] in warned]
        asks.insert(0, {"id": "review:" + base, "header": "Review", "unattended": "approve",
                        "question": "%s: %s is written, and the review's %d findings are applied. %sRead it, then approve it, or give notes: type them, "
                                    "or write them in %s and choose Notes in file. Notes are applied before the next chunk."
                                    % (app_id, what, findings, "".join("Still wrong, and marked in the guides: %s " % e["text"]["en"] for e in errors), notes_file.as_posix()),
                        "options": [{"value": "approve", "label": "Approve"},
                                    {"value": "notes", "label": "Notes", "description": "Type them", "text": True},
                                    {"value": "file", "label": "Notes in file", "description": notes_file.as_posix()}]})
    if not asks:
        return "next"
    if ask(run, asks):
        return "ask"
    answers = store_answers(run, repo, app_id, base, questions)
    reply = run["answers"].get("review:" + base)
    notes = None
    if reply == "file":
        notes = dt._read(Path(repo) / notes_file).strip() or None
    elif reply not in (None, "approve"):
        notes = reply
    if reply is not None:
        report_of(run, repo, app_id).setdefault("dev_review", []).append(
            "%s: %s" % (chunk["name"], "notes applied" if notes else ("approved" if not run.get("unattended") else "not reviewed by a dev (unattended)")))
    if notes or answers:
        dt.save_json(in_work(repo, "devreview-%s.json" % app_id), {"notes": notes, "answers": answers,
                                                                   "notes_file": notes_file.as_posix() if reply == "file" else None,
                                                                   "chunk": chunk})
    return "next"


def step_devfix(run, repo, app_id, job):
    """The doc-fixer applies the dev's notes and answers to the chunk, before the next chunk starts."""
    review = Path(repo) / WORK / ("devreview-%s.json" % app_id)
    if not review.exists():
        return "next"
    tasks = step_tasks(run, repo, app_id, "devfix")
    if not tasks:
        add_task(run, repo, app_id, "doc-fixer", fixer_prompt(repo, app_id), "devfix", job_seq=task_seq(repo, app_id),
                 description="%s: apply your review" % app_id)
        return "wait"
    if any(t["status"] in ("queued", "running") for t in tasks):
        return "wait"
    if any(t["status"] == "failed" for t in tasks):
        add_problem(run, repo, app_id, "doc-fixer failed: your review notes weren't applied (%s)" % rel(repo, review))
        return "next"
    keep_restore(run, repo, app_id)
    notes_file = dt.load_json(review).get("notes_file")
    if notes_file and (Path(repo) / notes_file).exists():
        (Path(repo) / notes_file).unlink()
    review.unlink()
    return "next"


STEP_HANDLERS = {"deployment": step_deployment, "app": step_app, "pick": step_pick, "flows": step_flows, "data": step_data, 
                 "assemble": step_assemble, "review": step_review, "fix": step_fix, "recheck": step_recheck, "check": step_check, "devreview": step_devreview,
                 "devfix": step_devfix, "humanize": step_humanize, "finish": step_finish}


# ---------------------------------------------------------------- task completion

def verify_flows(repo, app_id, task):
    """Flows whose fragment is complete (its state.json is written last) or already assembled."""
    finished = []
    for flow in task.get("flows", []):
        if (Path(repo) / WORK / "fragments" / app_id / flow / "state.json").exists():
            finished.append(flow)
    return finished


def complete(run, task_id, error=None):
    task = run["tasks"].get(task_id)
    if task is None:
        raise Stop("unknown task %s" % task_id)
    if task["status"] in ("done", "failed"):
        return
    task["status"] = "failed" if error else "done"
    task["finished"] = now()
    if error:
        task["error"] = error
    repo, app_id = Path(task["repo"]), task["app"]
    if task["agent"] == "page-writer":
        finished = verify_flows(repo, app_id, task)
        if finished:
            state = load_state(repo)
            done = state["apps"][app_id].setdefault("flows_done", [])
            done += [f for f in finished if f not in done]
            dt.save_json(state_path(repo), state)


def recover(run):
    """After an interruption, a task left "running" either finished on disk or is queued again."""
    for task_id, task in run["tasks"].items():
        if task["status"] != "running":
            continue
        repo, app_id = Path(task["repo"]), task["app"]
        if task["agent"] == "page-writer":
            finished = verify_flows(repo, app_id, task)
            if set(finished) == set(task.get("flows", [])):
                complete(run, task_id)
                continue
            # rewrite the brief for the flows still missing, so the agent doesn't redo finished ones
            complete(run, task_id)
            state = load_state(repo)
            app = state["apps"][app_id]
            app["flows_done"] = sorted(set(app.get("flows_done", [])) | set(finished))
            dt.save_json(state_path(repo), state)
            missing = [f for f in task["flows"] if f not in finished]
            briefs = tool(repo, "briefs", "--app-state", rel(repo, app_file(repo, app_id)), "--flows", ",".join(missing))
            for b in briefs.get("briefs", []):
                add_task(run, repo, app_id, "page-writer", flow_prompt(repo, b, run, bool(app.get("fsm"))), task["step"],
                         job_seq=task.get("job_seq"), flows=b["flows"], description="%s: flows %s (resumed)" % (app_id, ",".join(b["flows"])[:40]))
            continue
        if task.get("out") and any(read_result(task["out"], key) is not None for key in ("findings", "results")):
            complete(run, task_id)
            continue
        task["status"] = "queued"       # app agents, the fixer and the humanizer pick up their own partial work


# ---------------------------------------------------------------- the next action

def next_action(path, run):
    pending = plan(run)
    if pending:
        save_run(path, run)
        return pending
    begin_jobs(run)
    moved = True
    while moved:
        moved = False
        for key, app_id in app_order(run):
            app = load_state(key)["apps"][app_id]
            if app.get("job") and app.get("stage") == "working":
                moved |= advance(run, Path(key), app_id)
    asks = [q for qid, q in run.get("asks", {}).items() if qid not in run["answers"]]
    run["asks"] = {q["id"]: q for q in asks}
    if asks:
        save_run(path, run)
        return {"action": "ask", "questions": [{k: v for k, v in q.items() if k != "unattended"} for q in asks],
                "answer_with": "%s <id>=<value> …" % own_command(run, "answer")}
    running = [t for t in run["tasks"].values() if t["status"] == "running"]
    launch = []
    order = {tag: i for i, tag in enumerate("%s::%s" % pair for pair in app_order(run))}
    queued = sorted((t for t in run["tasks"].items() if t[1]["status"] == "queued"),
                    key=lambda item: (order.get("%s::%s" % (item[1]["repo"], item[1]["app"]), 0), item[1]["created"]))
    for task_id, task in queued[: max(0, PARALLEL - len(running))]:
        task["status"] = "running"
        task["launched"] = now()
        launch.append({"task": task_id, "subagent_type": task["agent"], "description": task["description"], "prompt": task["prompt"]})
    save_run(path, run)
    if launch:
        return {"action": "agents", "launch": launch, "running": [t for t, v in run["tasks"].items() if v["status"] == "running" and t not in {l["task"] for l in launch}],
                "report_with": "%s --task <id> [--task <id>…] [--failed <id> --error \"<why>\"]" % own_command(run, "done")}
    if running:
        return {"action": "wait", "running": [t for t, v in run["tasks"].items() if v["status"] == "running"]}
    return finish(path, run)


def finish(path, run):
    for key in run["order"]:
        state = load_state(key)
        if not state:
            continue
        apps = state.get("apps", {})
        if apps and all(a.get("stage") == "done" for a in apps.values()):
            # the data section comes without asking, so the template can rise in any run
            versions = [dt.app_template(dt.load_json(app_file(key, a)), state) for a in apps if app_file(key, a).exists()]
            state["template_version"] = min(versions) if versions else dt.TEMPLATE_VERSION
            dt.save_json(state_path(key), state)
        converted = {a for a, app in apps.items() if app.get("stage") == "done" and not convert.waits(dt.load_json(app_file(key, a)))}
        if "docmost" in state:
            run["repos"][key]["notes"] += docmost_note(convert.old_docmost_pages(state, converted))
            dt.save_json(state_path(key), state)
    if run["kind"] == "workspace":
        workspace = dt.load_json(workspace_file(run["root"]))
        if "docmost" in workspace:
            run["notes"] += docmost_note(convert.old_docmost_pages(workspace))
            dt.save_json(workspace_file(run["root"]), workspace)
        guide = tool(Path(run["root"]), "data-guide")
        if guide.get("tables"):
            run["notes"].append("Data Guide for the whole workspace: %s (%d tables from %d services%s). It isn't in any repo: copy it where you keep it."
                                % (guide["path"], guide["tables"], guide["services"],
                                   ", %d with services that disagree" % guide["inconsistent"] if guide["inconsistent"] else ""))
    run["finished"] = now()
    spend = None
    proc = host.run([sys.executable, str(TOOL), "usage-spend", "--repo", run["root"], "--since", run["run"]])
    try:
        spend = json.loads(proc.stdout)
    except ValueError:
        pass
    report = report_text(run, spend)
    save_run(path, run)
    return {"action": "done", "say": report}


def docmost_note(addresses):
    """A list with one note, or none. The addresses are not kept, so a report says this once."""
    return ["these Docmost pages are out of date from now on. On each one, put a link to the published guide, or delete it with the pages below it. Keep this list, no later report has it: %s" % ", ".join(addresses)] if addresses else []


def report_text(run, spend):
    lines = []
    for note in run.get("notes", []) + run["env"].get("notes", []):
        lines.append("Note: %s" % note)
    for key in run["order"]:
        info = run["repos"][key]
        state = load_state(key) or {"apps": {}}
        rows = []
        for app_id, app in sorted(state["apps"].items()):
            r = run["report"].get(key, {}).get(app_id)
            if r is None and app.get("stage") == "done":
                continue
            r = r or {}
            if app.get("stage") == "failed":
                rows.insert(0, "%s  ❌ failed at %s: %s" % (app_id, app.get("step"), app.get("stage_error")))
                continue
            if app.get("stage") != "done":
                rows.append("%s  ⏸ not finished (%s at %s): run again to continue" % (app_id, (app.get("job") or {}).get("name") or "queued", app.get("step") or "start"))
                continue
            app_state = dt.load_json(app_file(key, app_id))
            flows = app_state.get("flows", [])
            row = ["%s  ✅ %s  docs/%s/pages  (%d flows: %s)" % (app_id, "+".join(r.get("jobs", [])) or "done", app_id, len(flow_levels.active(flows)),
                                                                 "%(full)d full, %(short)d short, %(list)d on the page of a similar one" % flow_levels.counts(flows))]
            row += ["  Open: %s" % page for page in r.get("open", [])]
            if any(v.startswith("page: ") for v in r.get("validator", [])):
                row.append("  A guide with a problem below was not built. Correct its drafts, then run `/app-docs:build %s`." % app_id)
            if "convert" in r.get("jobs", []):
                row.append("  Converted from its Markdown guides. The old text is in git, also after you delete the files.")
            risky = flow_levels.risky_short(flows) if r.get("jobs") else []
            if risky:
                row.append("  Short, but risky (moves money, hard to reverse, or calls another system): %s%s. To make one full, add its id to "
                           "`apps.%s.flow_pick.include` in docs/.docgen/state.json and run update."
                           % (", ".join("`%s` (%s)" % (f.get("label"), f["id"]) for f in risky[:10]), " …" if len(risky) > 10 else "", app_id))
            if r.get("validator"):
                row.append("  Validator: %d failures" % len(r["validator"]))
                row += ["    - %s" % v for v in r["validator"][:5]]
            if r.get("check"):
                same = [c for c in r["check"] if not c["changed"]]
                row.append("  Code changes: %d sections checked, %d still right%s" % (len(r["check"]), len(same), ":" if same else ""))
                row += ["  - `%s` stays: %s" % (c["section"], c["reason"]) for c in same[:15]] + (["  - … %d more" % (len(same) - 15)] if len(same) > 15 else [])
            if r.get("review"):
                row.append("  Review: %d findings %s" % (r["review"]["findings"], json.dumps(r["review"]["by_severity"])))
            errors = app_state.get("open_errors", [])
            for e in errors:
                hidden = sorted({"%s (%s)" % (use["table"], ", ".join(use["ops"])) for use in e.get("no_sql", [])})
                row.append("  ⚠️ %s, still wrong after %d fixes, published with a warning in %s: %s%s%s" % (
                    e["id"], review_rules.ROUNDS, e["section"], e["text"]["en"], " Code: `%s`." % e["evidence"] if e.get("evidence") else "",
                    " SQL not published: %s." % "; ".join(hidden) if hidden else ""))
            if errors:
                row.append("  To take a warning away after you corrected the page or the facts: `%s`" % host.terminal_command(
                    TOOL, "close-error", "--repo", key, "--app-state", app_file(key, app_id), errors[0]["id"]))
            if r.get("fix_changed_facts"):
                row.append("  Fix changed facts: %s" % "; ".join(r["fix_changed_facts"][:3]))
            if r.get("warnings"):
                row.append("  Guides disagree: %s" % "; ".join(r["warnings"][:3]))
            if r.get("dev_review"):
                row.append("  Your review: %s" % "; ".join(r["dev_review"]))
            for p in r.get("problems", []) + r.get("notes", []):
                row.append("  %s" % p)
            rows += row
        deferred = [t.split("::", 1)[1] for t in run.get("deferred", []) if t.startswith(key + "::")]
        if deferred:
            rows.append("Not started (--max-apps): %s. Run again to continue." % ", ".join(deferred))
        old = [path for app_id, app in sorted(state["apps"].items()) if app.get("stage") == "done" for path in convert.old_files(key, dt.load_json(app_file(key, app_id)))]
        if old:
            rows.append("Old Markdown guides that nothing uses any more. When you have read the new pages, delete them in the repo's root folder: `git rm -rq %s`" % " ".join(old))
        if rows or info["notes"]:
            lines.append("## %s" % info["name"])
            lines += ["Note: %s" % n for n in dict.fromkeys(info["notes"])]
            lines += rows
    if spend and spend.get("by_model"):
        lines.append("Input tokens since %s: %s. For the output tokens and the cost, type `/usage`" % (run["run"], " · ".join(
            "%s %dk cache read, %dk cache write, %dk other" % (m, v["cache_read"] // 1000, v["cache_write"] // 1000, v["input"] // 1000)
            for m, v in sorted(spend["by_model"].items()))))
        main = [a for a in spend.get("agents", []) if not a.get("subagent")]
        if main:
            lines.append("Main session model: %s" % ", ".join(sorted({a.get("model") or "?" for a in main})))
    elif spend is not None:
        lines.append("Spend: no session transcripts found (%s)" % spend.get("error", "")[:120])
    lines.append("Nothing was committed: review the diff under docs/ (and state.json) and commit. When it is merged, `/app-docs:publish` puts the guides online.")
    return "\n".join(lines)


# ---------------------------------------------------------------- commands

def retry_failed(run, repos):
    """A failed app resumes at the step that failed: its failed tasks are set aside so the step starts over."""
    for repo in repos:
        state = load_state(repo)
        for app_id, app in (state or {}).get("apps", {}).items():
            if app.get("stage") == "failed" and app.get("job"):
                app["stage"] = "working"
                steps = {"data": ("data-tables", "data-write"), "review": ("review", "review-2"),
                         "recheck": ("recheck", "recheck-2")}.get(app.get("step"), (app.get("step"),))
                for task in run["tasks"].values():
                    if task["repo"] == str(repo) and task["app"] == app_id and (task["status"] == "failed" or task["step"] in steps):
                        task["status"], task["job_seq"] = "retried", None
                run["report"].get(str(repo), {}).pop(app_id, None)
        if state:
            dt.save_json(state_path(repo), state)


def cmd_start(args):
    found = setup_check.base_problems()
    if found:
        raise Stop("This computer isn't ready. Nothing was started.\n%s" % setup_check.explain(found))
    kind, repos = discover(args.root)
    root = Path(args.root).resolve() if kind == "workspace" else repos[0]
    path = run_file(root, kind)
    old = dt.load_json(path) if path.exists() else None
    if kind == "workspace":
        repos, _ = sync_workspace(root, repos)
    options = {"fsm": args.fsm, "max_apps": args.max_apps, "restart": args.restart}
    if args.restart not in (None, "all"):
        documented = {a for r in repos for a in (load_state(r) or {"apps": {}})["apps"]}
        unknown = sorted(set(args.restart.split(",")) - documented)
        if unknown:
            raise Stop("No documented app is called %s. Documented: %s. Nothing was started." % (", ".join(unknown), ", ".join(sorted(documented)) or "none"))
    if old and not old.get("finished") and old.get("command") == args.command:
        run = old
        run["options"].update({k: v for k, v in options.items() if v})
        run["unattended"] = args.unattended
        recover(run)
        run["notes"] = [n for n in run.get("notes", []) if not n.startswith("Resumed")] + ["Resumed the run started %s" % run["run"]]
    else:
        run = {"version": 3, "run": now(), "command": args.command, "root": str(root), "kind": kind, "options": options,
               "unattended": args.unattended, "answers": {}, "tasks": {}, "report": {}, "notes": [], "repos": {}}
    run["env"] = environment(repos, args.unattended)
    retry_failed(run, repos)
    run["order"] = [str(r) for r in repos]
    for r in repos:
        notes = preflight(r, run)
        if str(r) in run["repos"]:
            run["repos"][str(r)].update(meta=notes["meta"], notes=notes["notes"], planned=False)
        else:
            run["repos"][str(r)] = notes
    print(json.dumps(next_action(path, run), ensure_ascii=False, indent=1))


def cmd_answer(args):
    path, run = load_run(args.root)
    for pair in args.pairs:
        key, _, value = pair.partition("=")
        run["answers"][key] = deployment.typed(value)
    for info in run["repos"].values():
        info["planned"] = False
    print(json.dumps(next_action(path, run), ensure_ascii=False, indent=1))


def cmd_apps(args):
    path, run = load_run(args.root)
    chosen = json.loads(args.json)
    for key, apps in chosen.items():
        wanted = key.replace("\\", "/")
        match = next((k for k in run["repos"] if Path(k).as_posix() == wanted or Path(k).name == key or Path(k).as_posix().endswith("/" + wanted)), None)
        if match is None:
            raise Stop("unknown repo %s" % key)
        run.setdefault("classified", {})[match] = apps
        run["repos"][match]["planned"] = False
    print(json.dumps(next_action(path, run), ensure_ascii=False, indent=1))


def cmd_done(args):
    path, run = load_run(args.root)
    for task_id in args.task or []:
        complete(run, task_id)
    if args.failed:
        complete(run, args.failed, error=args.error or "agent failed")
    print(json.dumps(next_action(path, run), ensure_ascii=False, indent=1))


def cmd_next(args):
    path, run = load_run(args.root)
    print(json.dumps(next_action(path, run), ensure_ascii=False, indent=1))


def main():
    host.print_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start")
    p.add_argument("--root", default=".")
    p.add_argument("--command", choices=["generate", "update"], default="generate")
    p.add_argument("--fsm", action="store_true")
    p.add_argument("--max-apps", type=int, help="start work on at most this many apps in this run (default: all)")
    p.add_argument("--restart", nargs="?", const="all", metavar="APP,APP", help="write documented apps again from zero (all of them, or the ones named)")
    p.add_argument("--unattended", action="store_true", help="nobody can answer: take the safe default for every question")
    p = sub.add_parser("answer")
    p.add_argument("--root", default=".")
    p.add_argument("pairs", nargs="+", help="<question id>=<value>")
    p = sub.add_parser("apps")
    p.add_argument("--root", default=".")
    p.add_argument("--json", required=True, help='{"<repo>": [{"path": "...", "id": "...", "kind": "..."}]}')
    p = sub.add_parser("done")
    p.add_argument("--root", default=".")
    p.add_argument("--task", action="append")
    p.add_argument("--failed")
    p.add_argument("--error")
    p = sub.add_parser("next")
    p.add_argument("--root", default=".")
    args = parser.parse_args()
    handlers = {"start": cmd_start, "answer": cmd_answer, "apps": cmd_apps, "done": cmd_done, "next": cmd_next}
    try:
        handlers[args.cmd](args)
    except Stop as stop:
        print(json.dumps({"action": "stop", "say": str(stop)}, ensure_ascii=False))
    except RuntimeError as error:
        print(json.dumps({"action": "stop", "say": "pipeline error: %s" % error}, ensure_ascii=False))
        sys.exit(2)


if __name__ == "__main__":
    main()
