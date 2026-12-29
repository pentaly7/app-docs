#!/usr/bin/env python3
"""Deterministic helpers for the app-docs plugin. Python 3.8+ stdlib only.

Subcommands (all print JSON to stdout):
  meta        HEAD sha, branch, dirty flag (ignoring docs/), date, git user
  detect      candidate app roots in a repo, with language and hints
  author      original author of a line range (oldest commit touching it)
  drift       which documented sections are stale since their commit
  validate    build one app's pages and check the facts that they show
  migrate     Docmost page keys of older versions (idempotent)
  readme-plan what /app-docs:readme needs per app: guides, verified commit vs HEAD, owners, links
  facts-snapshot / facts-diff   facts a rewrite must keep (numbers, names) before vs after
  keep-snapshot / keep-restore  hand-written <!-- app-docs:keep --> blocks survive every rewrite
  humanize-plan  every User Guide paragraph and table string in scope for the humanizer, with hints
  facts-set   apply the humanizer's edits to the facts file's Indonesian text in one call
  briefs      one brief per group of flows for the flow agents
  flow-pick   give every flow its level (full, short, list), and delete the pages of flows that lost theirs
  data-assemble  merge the data agent's tables into the facts
  data-guide  the workspace's one Data Guide page, merged from every service's data facts
  pan-check   card numbers (PAN) that aren't masked, in any files
  pages       build an app's guides as HTML pages from their drafts (docs/<app>/pages), or try one page
  assemble    merge what the flow agents found into the pages, facts and app state
  readme      rewrite the READMEs from the Dev Guides' start pages and the facts (no model)
  usage-spend input tokens of a run, from Claude Code's transcripts
  stamp       per-section dirty flag, and file contents so drift survives squash merges
  close-error take an open error off the pages, after a person corrected it
  owners      owners and escalation target for one app (CODEOWNERS, else git history)
  skill-pin   record the version of an outside skill (humanizer) and report changes

Exit codes: 0 ok, 1 validation failures found, 2 usage/environment error.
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
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_levels  # noqa: E402
import host  # noqa: E402
import page_files  # noqa: E402

TEMPLATE_VERSION = 6    # 6: the guides are page drafts; before, they were Markdown files
DOCS_DIR = "docs"

PRUNE_DIRS = {
    ".git", "node_modules", "vendor", "dist", "build", "target", "out", ".next",
    ".nuxt", ".svelte-kit", "coverage", ".idea", ".vscode", "__pycache__",
    ".gradle", ".mvn", "bower_components", ".turbo", ".cache", DOCS_DIR,
}
MARKERS = {
    "go.mod": "go",
    "pom.xml": "java",
    "build.gradle": "java",
    "build.gradle.kts": "java",
    "build.xml": "java",        # Ant
    "composer.json": "php",
    "package.json": "js",
}
FRONTEND_DEPS = {"react", "vue", "@angular/core", "next", "nuxt", "svelte",
                 "@sveltejs/kit", "vite", "react-scripts", "solid-js", "preact"}
BACKEND_DEPS = {"express", "@nestjs/core", "fastify", "koa", "hapi", "@hapi/hapi",
                "restify", "socket.io", "amqplib", "kafkajs", "bull", "bullmq"}
CODE_EXTS = {
    "go", "java", "kt", "kts", "groovy", "gradle", "php", "js", "jsx", "ts", "tsx",
    "mjs", "cjs", "vue", "svelte", "py", "rb", "sql", "sh", "xml", "yml", "yaml",
    "json", "properties", "toml", "ini", "conf", "env", "proto", "graphql", "gql",
    "tf", "html", "twig", "css", "scss", "md", "mod", "sum", "lock",
}

ANCHOR_RE = re.compile(r'^<!--\s*docgen:section\s+id="([^"]+)"\s*-->\s*$')
HEADING_RE = re.compile(r"^#{2,6}\s+\S")
SUBTITLE_RE = re.compile(
    r"^> generated at `[0-9a-f]{7,40}`( \+ uncommitted changes)? on `[^`]+`, \d{4}-\d{2}-\d{2}, run by \S.*$"
)
CODE_REF_RE = re.compile(r"`([A-Za-z0-9_.@+/-]+\.([A-Za-z0-9]+)):(\d+)(?:-(\d+))?`")
LINKED_REF_RE = re.compile(r"\[`([A-Za-z0-9_.@+/-]+\.[A-Za-z0-9]+):(\d+)(?:-(\d+))?`\]\(([^)\s]+)\)")
FACT_UNIT_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:ms|s|sec|seconds?|detik|min|minutes?|menit|h|hours?|jam|d|days?|hari|KB|MB|GB|%)(?![\w])", re.I)
FACT_KEY_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:[._][A-Z0-9]+)+$")
STATUS_RE = re.compile(r"^[1-5]\d\d$")
# The two guides use different languages, so "5 menit" and "5 minutes" must compare equal.
UNIT_ALIASES = {"sec": "s", "second": "s", "seconds": "s", "detik": "s",
                "min": "min", "minute": "min", "minutes": "min", "menit": "min",
                "hour": "h", "hours": "h", "jam": "h", "day": "d", "days": "d", "hari": "d",
                "kb": "kb", "mb": "mb", "gb": "gb"}
SYMBOL_RE = re.compile(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)(?:\(.*\))?$")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+\.(?:drawio|archify)\.svg)\)")
PRONOUN_RE = re.compile(r"\b(Anda|kamu)\b", re.I)
SLANG_RE = re.compile(r"\b(nggak|ngga|gak|enggak|udah|aja|banget|bikin|kalo|gimana|nyimpen|ngecek|nandain)\b", re.I)
DASH_RE = re.compile(r"[\u2013\u2014]")
OLDEST_TEMPLATE = 4     # docs written with an older one can't be updated: the app starts again (restart.py)
DATA_SINCE = 5          # docs of an older template have no data guide


def app_template(app_state, state):
    """The template an app's docs follow. Apps can differ: one with drift is converted before the rest."""
    return app_state.get("template_version") or state.get("template_version") or TEMPLATE_VERSION


SECRET_PATTERNS = [
    ("aws access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("slack token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("github token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("gitlab token", re.compile(r"glpat-[A-Za-z0-9_-]{20,}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("credential assignment", re.compile(
        r"(?i)(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)\s*[=:]\s*[\"']?([^\s\"'`<>{}$|]{6,})")),
    ("credential in URL", re.compile(r"://[^/\s:@<>`]+:([^@\s<>`/]+)@")),
]
PLACEHOLDER_SECRETS = {"password", "pass", "secret", "changeme", "example", "xxxxxx", "******", "redacted"}

PAN_RE = re.compile(r"(?<![\d])\d{13,19}(?![\d])")


def _luhn(digits):
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def find_pans(text):
    """Card numbers (PAN) in text that aren't masked: 13 to 19 digits passing the Luhn check.
    Numbers that start with 0 or 1, or with 2 outside the 2221-2720 card range, are skipped:
    they are timestamps (yyyymmdd…, epoch ms) far more often than cards. A masked PAN
    (`123456******1234`) is never matched."""
    out = []
    for m in PAN_RE.finditer(text):
        digits = m.group(0)
        if digits[0] in "01" or (digits[0] == "2" and not 2221 <= int(digits[:4]) <= 2720):
            continue
        if _luhn(digits):
            out.append(digits)
    return out


def mask_pans(text):
    """Every PAN that find_pans reports, masked as PCI DSS allows: first 6 and last 4 digits shown."""
    for pan in set(find_pans(text)):
        text = text.replace(pan, pan[:6] + "*" * (len(pan) - 10) + pan[-4:])
    return text


# ---------------------------------------------------------------- git helpers

def git(repo, *args, check=True):
    proc = host.run(["git", "-C", str(repo), *args])
    if check and proc.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), proc.stderr.strip()))
    return proc.stdout


def changed_paths_outside_docs(repo):
    """Uncommitted changes (tracked + untracked), ignoring the plugin's own docs/ output."""
    paths = []
    for line in git(repo, "status", "--porcelain", "--untracked-files=all").splitlines():
        path = line[3:].split(" -> ")[-1].strip('"')
        if not (path == DOCS_DIR or path.startswith(DOCS_DIR + "/")):
            paths.append(path)
    return paths


class FileAtCommit:
    """Cached line counts of files at a commit, or in the working tree when sha is None."""

    def __init__(self, repo):
        self.repo = repo
        self._cache = {}

    def lines(self, sha, path):
        if sha is None:
            full = Path(self.repo) / path
            return full.read_text(encoding="utf-8", errors="replace").splitlines() if full.is_file() else None
        proc = host.run(["git", "-C", str(self.repo), "show", "%s:%s" % (sha, path)])
        return proc.stdout.splitlines() if proc.returncode == 0 else None

    def line_count(self, sha, path):
        key = (sha, path)
        if key not in self._cache:
            if sha is None:
                full = Path(self.repo) / path
                text = full.read_text(encoding="utf-8", errors="replace") if full.is_file() else None
            else:
                proc = host.run(["git", "-C", str(self.repo), "show", "%s:%s" % (sha, path)])
                text = proc.stdout if proc.returncode == 0 else None
            self._cache[key] = None if text is None else len(text.splitlines())
        return self._cache[key]


def web_url(repo):
    """https://host/group/project for the 'origin' remote (SSH or HTTPS forms), or None."""
    url = git(repo, "remote", "get-url", "origin", check=False).strip()
    if not url:
        return None
    match = (re.match(r"^[\w.-]+@([^:/]+):(.+?)(?:\.git)?/?$", url) or
             re.match(r"^ssh://(?:[^@/]+@)?([^:/]+)(?::\d+)?/(.+?)(?:\.git)?/?$", url) or
             re.match(r"^https?://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?/?$", url))
    return "https://%s/%s" % (match.group(1), match.group(2)) if match else None


def is_pushed(repo, sha):
    return bool(git(repo, "branch", "-r", "--contains", sha, check=False).strip())


def permalink(base, sha, path, start, end=None):
    lines = "L%d" % start if not end or end == start else "L%d-%d" % (start, end)
    return "%s/-/blob/%s/%s#%s" % (base, sha, path, lines)


def emit(payload, code=0):
    json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    sys.exit(code)


def _file_hash(path):
    """Hash of a text file's content, the same whether git checked it out with LF or CRLF line endings."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
        fh.write("\n")


# ---------------------------------------------------------------- meta

def cmd_meta(args):
    repo = args.repo
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    emit({
        "sha": git(repo, "rev-parse", "HEAD").strip(),
        "short_sha": git(repo, "rev-parse", "--short=7", "HEAD").strip(),
        "branch": "detached" if branch == "HEAD" else branch,
        "dirty": bool(changed_paths_outside_docs(repo)),
        "dirty_files": changed_paths_outside_docs(repo)[:50],
        "windows_drive": bool(re.match(r"^/mnt/[a-z]/", str(Path(repo).resolve()))),
        "date": datetime.date.today().isoformat(),
        "user": git(repo, "config", "user.name", check=False).strip() or "unknown",
        "web_url": web_url(repo),
        "head_pushed": is_pushed(repo, "HEAD"),
    })


# ---------------------------------------------------------------- detect

def _read(path, limit=200_000):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def _hints(directory, markers):
    hints = {}
    if "package.json" in markers:
        try:
            pkg = json.loads(_read(directory / "package.json"))
        except ValueError:
            pkg = {}
        deps = set(pkg.get("dependencies", {})) | set(pkg.get("devDependencies", {}))
        hints["name"] = pkg.get("name")
        hints["workspace_root"] = bool(pkg.get("workspaces"))
        hints["frontend_deps"] = sorted(deps & FRONTEND_DEPS)
        hints["backend_deps"] = sorted(deps & BACKEND_DEPS)
        hints["scripts"] = sorted(pkg.get("scripts", {}))
    if "go.mod" in markers:
        first = _read(directory / "go.mod", 2000).splitlines()
        hints["module"] = first[0].replace("module", "").strip() if first else None
        hints["main_packages"] = sorted({
            p.parent.relative_to(directory).as_posix() for p in _walk_files(directory, ".go", 3000)
            if re.search(r"^package main\b", _read(p, 4000), re.M)
        })[:20]
    if "composer.json" in markers:
        try:
            req = set(json.loads(_read(directory / "composer.json")).get("require", {}))
        except ValueError:
            req = set()
        hints["frameworks"] = sorted(r for r in req if r.startswith(("laravel/", "symfony/", "slim/", "codeigniter")))
        hints["has_artisan"] = (directory / "artisan").exists()
    if "pom.xml" in markers:
        pom = _read(directory / "pom.xml")
        hints["aggregator"] = "<packaging>pom</packaging>" in pom
        hints["spring_boot"] = "spring-boot" in pom
    for gradle in ("build.gradle", "build.gradle.kts"):
        if gradle in markers:
            text = _read(directory / gradle)
            hints["spring_boot"] = hints.get("spring_boot") or "spring-boot" in text or "org.springframework.boot" in text
            hints["application_plugin"] = "application" in text
    return hints


def _walk_files(root, suffix, limit):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in PRUNE_DIRS and not d.startswith(".")]
        for name in filenames:
            if name.endswith(suffix):
                yield Path(dirpath) / name
                count += 1
                if count >= limit:
                    return


def detect_apps(repo):
    repo = Path(repo).resolve()
    found = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS and not d.startswith("."))
        markers = sorted(m for m in MARKERS if m in filenames)
        if markers:
            directory = Path(dirpath)
            rel = directory.relative_to(repo).as_posix()
            found.append({
                "path": "." if rel == "." else rel,
                "languages": sorted({MARKERS[m] for m in markers}),
                "markers": markers,
                "hints": _hints(directory, markers),
            })
    paths = [f["path"] for f in found]
    for item in found:
        parents = [p for p in paths if p != item["path"] and (p == "." or item["path"].startswith(p + "/"))]
        item["nested_in"] = max(parents, key=len) if parents else None
    _assign_ids(found, repo.name)
    return found


def _kebab(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "app"


def _assign_ids(found, repo_name):
    base = [_kebab(repo_name if f["path"] == "." else f["path"].split("/")[-1]) for f in found]
    for item, short in zip(found, base):
        item["suggested_id"] = short if base.count(short) == 1 else _kebab(item["path"])


def cmd_detect(args):
    apps = detect_apps(args.repo)
    emit({"count": len(apps), "candidates": apps})


# ---------------------------------------------------------------- author

def cmd_author(args):
    proc = host.run(
        ["git", "-C", args.repo, "log", "-L", "%d,%d:%s" % (args.start, args.end, args.file),
         "--format=DOCGEN%x09%H%x09%an%x09%ad", "--date=short"])
    commits = [line.split("\t")[1:] for line in proc.stdout.splitlines() if line.startswith("DOCGEN\t")]
    if proc.returncode != 0 or not commits:
        emit({"name": None, "reason": (proc.stderr.strip() or "no commits touch these lines (uncommitted?)")})
    sha, name, date = commits[-1]
    emit({"name": name, "sha": sha, "short_sha": sha[:7], "date": date, "commits_touching": len(commits)})


# ---------------------------------------------------------------- drift

def _diff_since(repo, sha):
    """Map of path -> (status, new_path) for committed changes sha..HEAD, docs/ excluded."""
    out = {}
    for line in git(repo, "diff", "--name-status", "-M", sha, "HEAD").splitlines():
        parts = line.split("\t")
        status = parts[0][0]
        old, new = parts[1], parts[-1]
        if old.startswith(DOCS_DIR + "/"):
            continue
        out[old] = (status, new)
        if status == "R":
            out.setdefault(new, ("M", new))
    return out


def _blob_ids(repo, sha, paths):
    """{path: blob id} at a commit (None for a path that doesn't exist there)."""
    out = {p: None for p in paths}
    if not paths:
        return out
    listing = git(repo, "ls-tree", "-r", sha or "HEAD", "--", *paths, check=False)
    for line in listing.splitlines():
        meta, _, path = line.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and path in out:
            out[path] = parts[2]
    return out


def blob_at(repo, sha, path):
    """The blob id of a file at a commit, or None."""
    return _blob_ids(repo, sha, [path])[path] if sha else None


def file_text(repo, path, blob):
    """The text of a blob, or with None of the file as it is now. None when it doesn't exist (in this clone)."""
    if blob is None:
        file = Path(repo) / path
        return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else None
    proc = host.run(["git", "-C", str(repo), "cat-file", "blob", blob])
    return proc.stdout if proc.returncode == 0 else None


# ---------------------------------------------------------------- a flow's entry after the code moved

ENTRY_RE = re.compile(r"^(.+?):(\d+)(?:-(\d+))?$")


def entry_blob(repo, app_state, flow, path):
    """The version of the file that the line in a flow's `entry` is about, as a blob id, or None."""
    known = flow.get("entry_at") or {}
    if known.get("entry") == flow.get("entry"):
        return known.get("blob")
    sections = app_state.get("sections", {})
    section = sections.get("dev:app-flow/%s" % flow["id"]) or sections.get("dev:app-flow") or {}
    return (section.get("blobs") or {}).get(path) or blob_at(repo, section.get("sha"), path)


def entries_now(repo, app_state, flow):
    """A flow's `entry` as lines of the code as it is now, best guess first. Two when docs from before 3.7.0 don't tell
    which version of the file the line is about."""
    import code_change
    found = ENTRY_RE.match(flow.get("entry") or "")
    if not found:
        return []
    path, start, end = found.group(1), int(found.group(2)), found.group(3)
    old, new = file_text(repo, path, entry_blob(repo, app_state, flow, path) or "-"), file_text(repo, path, None)
    if old is None or new is None or old == new:
        return [flow["entry"]]
    line = code_change.moved_line(old, new, start)
    moved = "%s:%d%s" % (path, line, "-%d" % max(line, code_change.moved_line(old, new, int(end))) if end else "")
    return [moved] if flow.get("entry_at", {}).get("entry") == flow["entry"] or moved == flow["entry"] else [moved, flow["entry"]]


def pin_entries(repo, app_state, working, move=()):
    """Record which version of its file each flow's `entry` is about (`entry_at`), so the line can be found again after
    the code moves. `move`: ids of flows whose entry is changed to where the line is now."""
    head = git(repo, "rev-parse", "HEAD").strip()
    for flow in flow_levels.active(app_state.get("flows", [])):
        found = ENTRY_RE.match(flow.get("entry") or "")
        if not found:
            continue
        path, known = found.group(1), flow.get("entry_at")
        if flow["id"] in move:
            flow["entry"], blob = entries_now(repo, app_state, flow)[0], blob_at(repo, head, path)
        elif known is None:
            blob = entry_blob(repo, app_state, flow, path) or blob_at(repo, head, path)
        elif known.get("entry") != flow["entry"]:           # an agent wrote it, from the code as it is now
            blob = blob_at(repo, head, path)
        else:
            continue
        if path in working or blob is None:
            flow.pop("entry_at", None)
        else:
            flow["entry_at"] = {"entry": flow["entry"], "blob": blob}


# ---------------------------------------------------------------- what a section was written from


def _provenance(repo):
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return {"sha": git(repo, "rev-parse", "HEAD").strip(), "branch": "detached" if branch == "HEAD" else branch,
            "date": datetime.date.today().isoformat(), "run_by": git(repo, "config", "user.name", check=False).strip() or "unknown"}


def cmd_stamp(args):
    """The last step of a job: mark sections whose files have uncommitted changes, and record
    each section's file contents (git blob ids) at its commit. Drift compares these with HEAD, so a squash merge or
    rebase that drops the commit doesn't make every section look stale."""
    app_state = load_json(args.app_state)
    stamped = _stamp(args.repo, app_state)
    save_json(args.app_state, app_state)
    emit({"stamped": stamped})


def record_sections(repo, app_state, keys, files=None):
    """Record that these sections ("dev:index") were just written or checked against the code as it is now: commit,
    branch, date and author, and the files each depends on: what the agent listed (`files` of the section), what the
    section cites, and `files` ({key: [path]})."""
    repo = Path(repo).resolve()
    now, sections, texts = _provenance(repo), app_state.setdefault("sections", {}), _app_sections(repo, app_state)
    for key in keys:
        kind, sid = key.split(":", 1)
        cited = {m.group(1) for m in CODE_REF_RE.finditer(texts[kind].get(sid, "")) if (repo / m.group(1)).is_file()}
        entry = sections.setdefault(key, {})
        for known in ("blobs", "blobs_at", "checked", "refs_at"):
            entry.pop(known, None)
        entry.update(now, status=entry.get("status", "active"), files=sorted(set(entry.get("files", [])) | cited | set((files or {}).get(key, []))))


def refs_commit(section):
    """The commit that the line numbers in a section's code references are about, or None: the files on disk."""
    return None if not section or section.get("dirty") else section.get("refs_at") or section.get("sha")


def move_references(repo, app_state, section_ids):
    """Before these sections are written again: change the code references in their pages and facts to the lines where
    that code is now, so an agent that keeps a sentence keeps a right reference. Doing it twice changes nothing."""
    import code_change
    import docs_render
    repo = Path(repo).resolve()
    head = git(repo, "rev-parse", "HEAD").strip()
    facts_file = docs_render.facts_path(repo, app_state["app_id"])
    facts = docs_render.load_facts(repo, app_state["app_id"])
    for sid in section_ids:
        section = app_state.get("sections", {}).get("dev:%s" % sid)
        written = refs_commit(section)
        if written in (None, head):
            continue

        def moved(match, blobs=section.get("blobs") or {}, written=written, own=not section.get("refs_at")):
            path, start, end = match.group("path"), int(match.group("start")), match.group("end")
            blob = blobs.get(path) if own and path in blobs else blob_at(repo, written, path)
            old, new = file_text(repo, path, blob) if blob else None, file_text(repo, path, None)
            if old is None or new is None or old == new:
                return match.group(0)
            start = code_change.moved_line(old, new, start)
            return "%s:%d%s" % (path, start, "-%d" % max(start, code_change.moved_line(old, new, int(end))) if end else "")
        for doc in guide_docs(repo, app_state, "dev"):
            lines = [MOVING_REF_RE.sub(moved, line) if doc.section_at(i) == sid else line for i, line in enumerate(doc.lines)]
            if lines != doc.lines:
                host.write_text(doc.path, "\n".join(lines) + "\n")
        docs_render.change_refs(facts, sid, lambda ref: MOVING_REF_RE.sub(moved, ref))
        section["refs_at"] = head
    if facts:
        save_json(facts_file, facts)


MOVING_REF_RE = re.compile(r"(?P<path>[A-Za-z0-9_.@+/-]+\.[A-Za-z0-9]+):(?P<start>\d+)(?:-(?P<end>\d+))?(?=`|$)")


def _stamp(repo, app_state):
    """Per section: dirty when one of its own files has uncommitted changes (not when anything in the tree does), and the
    blob ids of its files for drift."""
    working, stamped = set(changed_paths_outside_docs(repo)), 0
    for section in app_state.get("sections", {}).values():
        section["dirty"] = any(p in working for p in section.get("files", []))
        sha = section.get("sha")
        if not sha or section["dirty"] or section.get("blobs_at") == sha or not git(repo, "cat-file", "-t", sha, check=False).strip():
            continue
        section.update(blobs=_blob_ids(repo, sha, section.get("files", [])), blobs_at=sha)
        section.pop("checked", None)            # it was about the version before this one
        stamped += 1
    pin_entries(repo, app_state, working)
    return stamped


def _changes_to_check(repo, app_state, stale, direct, modified, file_reasons, added):
    """Sort the sections whose files were modified: nothing that they use changed → they stay out of `stale`; the change
    is certain to matter → `stale`; else `stale` too, and returned as {section id: [{path, what, diff}]}, for an agent
    that reads the change. `direct`: section ids that are stale for another reason."""
    import code_change
    if not (modified or direct or added):
        return {}
    sections = app_state.get("sections", {})
    found = code_change.SectionChanges(repo, app_state)

    def mark(sid, reasons):
        for key in ("dev:" + sid, "op:" + sid):
            if key in sections and sections[key].get("status") != "removed":
                stale[key] = sorted(set(stale.get(key, []) + reasons + file_reasons.get(key, [])))
    entries = found.new_entries(added)
    if entries:
        direct.add("app-flow")
        mark("app-flow", ["new entry point %s" % e for e in entries])
    for flow in flow_levels.active(app_state.get("flows", [])):
        if found.is_gone(flow):                 # the app agent marks it as removed, or finds its new name
            direct |= {"app-flow", "app-flow/%s" % flow["id"]}
            mark("app-flow", ["the entry of flow %s is gone (%s)" % (flow["id"], flow["entry"])])
            mark("app-flow/%s" % flow["id"], ["its entry is gone (%s)" % flow["entry"]])
    out = {}
    changes = found.of(modified)
    for sid in direct:
        mark(sid, [])
    for sid, changed in changes.items():
        if sid in direct or not any(k + sid in sections for k in ("dev:", "op:")):
            continue
        mark(sid, ["%s: %s" % (c.path, c.what) for c in changed])
        if sum(c.diff.count("\n") + 1 for c in changed) <= code_change.BIG_CHANGE and not any(c.diff == code_change.NO_OLD_VERSION for c in changed):
            out[sid] = [c._asdict() for c in changed]
    return out


def cmd_drift(args):
    repo = args.repo
    state_path = Path(repo) / DOCS_DIR / ".docgen" / "state.json"
    if not state_path.exists():
        emit({"error": "no state.json — run generate first"}, 2)
    state = load_json(state_path)
    working = set(changed_paths_outside_docs(repo))
    diff_cache = {}
    result = {
        "apps": {},
        "missing_app_state": [],
        "new_app_candidates": [],
    }
    for app_id, app in sorted(state.get("apps", {}).items()):
        app_file = Path(repo) / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)
        if not app_file.exists():
            result["missing_app_state"].append(app_id)
            continue
        app_state = load_json(app_file)
        stale, renamed, deleted, added = {}, {}, set(), set()
        direct, modified, checked_reasons = set(), {}, {}
        for key, section in sorted(app_state.get("sections", {}).items()):
            if section.get("status") == "removed":
                continue
            sha = section.get("sha", "")
            if sha not in diff_cache:
                try:
                    diff_cache[sha] = _diff_since(repo, sha)
                except RuntimeError:
                    diff_cache[sha] = None
            diff = diff_cache[sha]
            reasons, changed_files = [], {}
            known = dict(section.get("blobs") or {}, **section.get("checked", {}))
            if section.get("dirty"):
                reasons.append("generated from uncommitted changes")
            if diff is None and section.get("blobs"):
                head = _blob_ids(repo, "HEAD", list(section["blobs"]))
                for path in sorted(section["blobs"]):
                    if head.get(path) is None and known[path] is not None:
                        reasons.append("deleted %s" % path)
                        deleted.add(path)
                    elif head.get(path) != known[path]:
                        changed_files[path] = "modified %s" % path
            elif diff is None:
                reasons.append("commit %s not found (rebased or squashed)" % sha[:7])
            else:
                for path in section.get("files", []):
                    if path in diff and diff[path][0] == "M":
                        if path not in section.get("checked", {}) or section["checked"][path] != blob_at(repo, "HEAD", path):
                            changed_files[path] = "modified %s" % path
                    elif path in diff:
                        status, new = diff[path]
                        reasons.append("%s %s" % ({"D": "deleted", "R": "renamed", "A": "added"}.get(status, status), path))
                        if status == "R":
                            renamed[path] = new
                        if status == "D":
                            deleted.add(path)
                root = app_state.get("root", ".").rstrip("/")
                for path, (status, new) in diff.items():
                    if status == "A" and (root == "." or new.startswith(root + "/")):
                        added.add(new)
            changed_files.update({p: "uncommitted change in %s" % p for p in section.get("files", []) if p in working})
            sid = key.split(":", 1)[1]
            if reasons:
                direct.add(sid)
                stale[key] = sorted(set(reasons))
            if changed_files:
                checked_reasons[key] = sorted(changed_files.values())
                for path in changed_files:
                    modified.setdefault(sid, {}).setdefault(path, known.get(path) or blob_at(repo, sha, path) or "-")
        to_check = _changes_to_check(repo, app_state, stale, direct, modified, checked_reasons, added)
        result["apps"][app_id] = {
            "up_to_date": not stale,
            "stale_sections": stale,
            "to_check": to_check,
            "renamed": renamed,
            "deleted": sorted(deleted),
            "added_files": sorted(added)[:200],
        }
    known_roots = {app.get("root") for app in state.get("apps", {}).values()}
    result["new_app_candidates"] = [c for c in detect_apps(repo) if c["path"] not in known_roots]
    emit(result)


# ---------------------------------------------------------------- validate

class Doc:
    def __init__(self, path, repo):
        self.path = Path(path)
        self.rel = self.path.relative_to(repo).as_posix()
        self.lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        self.anchors = []  # (line_index, section_id)
        for i, line in enumerate(self.lines):
            match = ANCHOR_RE.match(line.strip())
            if match:
                self.anchors.append((i, match.group(1)))

    def section_at(self, index):
        current = None
        for line_index, section_id in self.anchors:
            if line_index > index:
                break
            current = section_id
        return current

    def section_text(self, section_id):
        for pos, (line_index, sid) in enumerate(self.anchors):
            if sid == section_id:
                end = self.anchors[pos + 1][0] if pos + 1 < len(self.anchors) else len(self.lines)
                return "\n".join(self.lines[line_index:end])
        return None


NUMBER_WORDS = {"dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9, "sepuluh": 10,
                "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
# "satu"/"one" are left out: they're mostly articles ("satu row", "one of"), not counts.
NUMBER_WORD_RE = re.compile(r"\b(%s)\b" % "|".join(NUMBER_WORDS), re.I)
LIST_MARKER_RE = re.compile(r"^\s*(?:\d+\.|[-*])\s+|^\s*\*\*(?:[A-Z]|\d+)\.\*\*\s*")
BARE_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")


def section_facts(text):
    """Facts a rewrite must not lose and two copies must agree on: backtick names (not code refs or
    links), numbers with units, and bare numbers such as retry counts, limits and status codes
    ("#3", "#502"). Number words count as their digits. Headings, subtitles, list numbers and arrow
    numbers are structure, not facts."""
    facts = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "<!--", "![")) or SUBTITLE_RE.match(stripped):
            continue
        line = LIST_MARKER_RE.sub("", LINKED_REF_RE.sub("", line))
        for span in re.findall(r"`([^`\n]+)`", line):
            if not CODE_REF_RE.match("`%s`" % span):
                facts.add(span.strip())
        prose = re.sub(r"`[^`\n]*`", " ", line)
        for number in FACT_UNIT_RE.findall(prose):
            value, unit = re.match(r"([\d.,]+)\s?(\S+)", number).groups()
            facts.add(value.replace(",", ".") + UNIT_ALIASES.get(unit.lower(), unit.lower()))
        prose = FACT_UNIT_RE.sub(" ", prose)
        for number in BARE_NUMBER_RE.findall(prose):
            facts.add("#" + number.replace(",", "."))
        for word in NUMBER_WORD_RE.findall(prose):
            facts.add("#%d" % NUMBER_WORDS[word.lower()])
    return facts


CODE_SKIP_DIRS = {".git", "node_modules", "vendor", "docs", "dist", "build", "target", ".idea", ".venv", "__pycache__"}


def _code_corpus(root):
    """All text under an app's folder as one string, for "does this literal exist" checks."""
    chunks = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in CODE_SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                if path.stat().st_size <= 1_000_000:
                    chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                pass
    return "\n".join(chunks)


def _doc_files(repo, target):
    path = Path(repo) / target
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(path.rglob("*.md"))
    return []


def _secret_values_from_env_files(repo):
    values = set()
    skip = ("example", "sample", "dist", "template", "defaults")
    for env in Path(repo).rglob(".env*"):
        if any(part in PRUNE_DIRS for part in env.parts) or any(s in env.name.lower() for s in skip) or not env.is_file():
            continue
        for line in _read(env).splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                value = line.split("=", 1)[1].strip().strip("\"'")
                if len(value) >= 8 and not value.isdigit() and value.lower() not in ("true", "false", "localhost"):
                    values.add(value)
    return values


def leaks(line, env_secrets):
    """What a line of documentation must not show, as [(rule, message)]: values from .env files, other secrets, and card numbers."""
    found = [("secret-leak", "value from a .env file appears (%s…)" % value[:3]) for value in env_secrets if value in line]
    for name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(line):
            secret = match.group(match.lastindex) if match.lastindex else match.group(0)
            if secret.lower().strip("*") not in PLACEHOLDER_SECRETS and not secret.startswith(("<", "$", "{", "%")):
                found.append(("secret-pattern", "possible %s (%s…)" % (name, secret[:3])))
    return found + [("pan-unmasked", "card number %s… not masked (first 6 and last 4 only)" % pan[:6]) for pan in find_pans(line)]


def voice_problems(line):
    """What doesn't fit the voice of the User Guide in a line of Indonesian text."""
    prose = re.sub(r"`[^`]*`", "", line)
    return (["uses '%s' (operator guide addresses no one)" % word for word in PRONOUN_RE.findall(prose)]
            + ["slang '%s' (semiformal, no slang)" % word for word in SLANG_RE.findall(prose)]
            + (["em/en dash in operator prose"] if DASH_RE.search(prose) else []))


def _is_code_ref(path, ext, repo):
    return "/" in path or ext.lower() in CODE_EXTS or (Path(repo) / path).exists()


DATA_OPS = ("insert", "modify", "delete", "deactivate")
DATA_OP_PARTS = ("check", "change", "verify", "rollback")
SQL_TABLE_RE = re.compile(r"\b(?:INTO|UPDATE|FROM|JOIN)\s+([A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*)?)", re.I)
SQL_INSERT_COLS_RE = re.compile(r"\bINTO\s+[\w$#.]+\s*\(([^)]*)\)", re.I)
SQL_COMPARED_RE = re.compile(r"(?:\b[A-Za-z_]\w*\.)?\b([A-Za-z_][\w$#]*)\s*(?:=|<>|!=|<=|>=|\bIN\b|\bIS\b|\bLIKE\b)", re.I)
SQL_TRANSACTION_RE = re.compile(r"^\s*(?:BEGIN|COMMIT|ROLLBACK|START\s+TRANSACTION)\b", re.I | re.M)
# Oracle pseudo-columns and the like: compared in SQL, never declared in a schema
SQL_BUILTINS = {"rownum", "rowid", "sysdate", "systimestamp", "level", "current_date", "current_timestamp", "now", "null",
                "not", "and", "or", "where", "set", "when", "then", "else", "exists", "select", "on", "having"}


def _sql_code(sql):
    """SQL without comments, string literals and <placeholders>, so only identifiers are left to check."""
    sql = re.sub(r"--[^\n]*", " ", sql or "")
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    return re.sub(r"<[^>\n]*>", "0", sql)


def _sql_corpus(repo, app_root):
    """The app's code plus every .sql file of the repo (DDL often lives outside the app folder), lower-cased."""
    chunks = [_code_corpus(Path(repo) / app_root)]
    for path in Path(repo).rglob("*.sql"):
        if not any(part in CODE_SKIP_DIRS or part in PRUNE_DIRS for part in path.relative_to(repo).parts):
            chunks.append(_read(path, 2_000_000))
    return "\n".join(chunks).lower()


def data_problems(repo, app_state, facts):
    """(rule, message) for the data-guide facts (facts-schema.md, data): every operation has its check,
    change, verify and rollback SQL; a change to an existing row targets it by its key; the renderer
    alone writes transactions; secret columns show no sample value; and every table and column the
    SQL names exists in the code or the repo's .sql files, so a made-up name is caught."""
    tables = (facts.get("data") or {}).get("tables", [])
    if not tables:
        return []
    problems = []
    corpus = _sql_corpus(repo, app_state.get("root", "."))

    def known(name):
        return re.search(r"(?<![\w$#])%s(?![\w$#])" % re.escape(name.split(".")[-1].lower()), corpus) is not None

    declared_tables = {t.get("name", "").split(".")[-1].lower() for t in tables}
    declared_columns = {c.get("name", "").lower() for t in tables for c in t.get("columns", [])}
    for table in tables:
        name = table.get("name", "?")
        if not known(name):
            problems.append(("data-sql-unknown", "table `%s` isn't in the code or any .sql file" % name))
        for column in table.get("columns", []):
            if not known(column.get("name", "")):
                problems.append(("data-sql-unknown", "column `%s.%s` isn't in the code or any .sql file" % (name, column.get("name"))))
        keys = [c["name"].lower() for c in table.get("columns", []) if c.get("key")]
        if not keys:
            problems.append(("data-no-key", "`%s` has no key column: a change can't be aimed at one row" % name))
        secret = {c["name"] for c in table.get("columns", []) if c.get("secret")}
        for row in table.get("samples", []):
            for column in secret & set(row):
                if str(row[column]).strip() not in ("", "<rahasia>"):
                    problems.append(("data-secret-sample", "`%s.%s` is secret but has a sample value" % (name, column)))
        ops = table.get("ops") or {}
        for op in DATA_OPS:
            body = ops.get(op)
            if body is None:
                if op != "deactivate" or not table.get("no_deactivate"):
                    problems.append(("data-op-missing", "`%s` has no %s steps%s" % (name, op, " and no `no_deactivate` reason" if op == "deactivate" else "")))
                continue
            for part in DATA_OP_PARTS:
                if not (body.get(part) or "").strip():
                    problems.append(("data-op-incomplete", "`%s` %s has no %s SQL" % (name, op, part)))
            for part in ("change", "rollback"):
                if SQL_TRANSACTION_RE.search(_sql_code(body.get(part))):
                    problems.append(("data-sql-transaction", "`%s` %s %s writes its own BEGIN/COMMIT/ROLLBACK: the renderer adds the transaction" % (name, op, part)))
            if op != "insert" and keys:
                where = re.split(r"\bWHERE\b", _sql_code(body.get("change")), maxsplit=1, flags=re.I)
                if len(where) < 2 or not any(re.search(r"\b%s\b" % re.escape(k), where[1], re.I) for k in keys):
                    problems.append(("data-where-no-key", "`%s` %s doesn't target the row by its key (%s)" % (name, op, ", ".join(keys))))
            for part in DATA_OP_PARTS:
                sql = _sql_code(body.get(part))
                for ref in SQL_TABLE_RE.findall(sql):
                    if ref.split(".")[-1].lower() not in declared_tables and ref.lower() != "dual" and not known(ref):
                        problems.append(("data-sql-unknown", "`%s` %s %s uses table `%s`, found nowhere in the code" % (name, op, part, ref)))
                columns = SQL_COMPARED_RE.findall(sql)
                for cols in SQL_INSERT_COLS_RE.findall(sql):
                    columns += [c.strip() for c in cols.split(",") if c.strip()]
                for column in columns:
                    low = column.lower()
                    if low not in declared_columns and low not in SQL_BUILTINS and low not in declared_tables and not known(column):
                        problems.append(("data-sql-unknown", "`%s` %s %s uses column `%s`, found nowhere in the code" % (name, op, part, column)))
    return sorted(set(problems))


def cmd_pan_check(args):
    """Unmasked card numbers in the given files."""
    found = []
    for name in args.paths:
        path = Path(name)
        for file in (sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]):
            for i, line in enumerate(_read(file, 20_000_000).splitlines(), start=1):
                found += [{"file": str(file), "line": i, "pan": pan[:6] + "…"} for pan in find_pans(line)]
    emit({"ok": not found, "found": found}, 1 if found else 0)


def _guide_pages(repo, app_id, only=None, out=None):
    """Build the pages of both guides: {"open": [start pages], "problems": {"user/<page>": [what to correct]},
    "flows_without_page": {guide: [flow id]}}."""
    import archify
    import guide_pages
    guides = [guide for guide in guide_pages.GUIDES if page_files.folder(repo, app_id, guide).is_dir()]
    if not guides:
        raise ValueError("%s has no page drafts: %s doesn't exist" % (app_id, page_files.folder(repo, app_id, "user").parent.as_posix()))
    out = Path(out).resolve() if out else _work(repo, "pages", app_id, *(["preview"] if only else []))
    try:
        problems = {guide: guide_pages.build(repo, app_id, guide, out / guide, only) for guide in guides}
    except archify.ArchifyMissing as error:
        raise RuntimeError("%s: run setup_check.py" % error)
    without = {} if only else {guide: guide_pages.flows_without_page(repo, app_id, guide) for guide in guides}
    return {"open": [(out / guide / ("%s.html" % (only or page_files.START_PAGE))).as_posix() for guide, pages in problems.items() if not any(pages.values())],
            "problems": {"%s/%s" % (guide, page): found for guide, pages in problems.items() for page, found in pages.items() if found},
            "flows_without_page": {guide: flows for guide, flows in without.items() if flows}}


def cmd_pages(args):
    result = _guide_pages(Path(args.repo).resolve(), args.app, args.only, args.out)
    emit(result, 1 if result["problems"] else 0)


def _facts_problems(repo, app_state, facts_file):
    """(rule, message) for what the pages show from the facts file and the app state."""
    problems = []
    for i, line in enumerate(_read(facts_file, 20_000_000).splitlines(), start=1):
        problems += [("pan-unmasked", "line %d: card number %s… not masked (first 6 and last 4 only)" % (i, pan[:6])) for pan in find_pans(line)]
    facts = load_json(facts_file)
    problems += data_problems(repo, app_state, facts)
    if facts.get("logs"):               # an operator greps for them
        corpus = _code_corpus(repo / app_state.get("root", "."))
        for log in facts["logs"]:
            missing = [part.strip() for part in re.split(r"<[^>]*>", log.get("message") or "") if len(part.strip()) >= 4 and part.strip() not in corpus]
            if missing:
                problems.append(("log-message-unknown", "the log message `%s` isn't in the app's code (`%s`)" % (log["message"], missing[0])))
    for machine in app_state.get("state_machines", []) if app_state.get("fsm") else []:
        values, transitions = {str(st.get("value")) for st in machine.get("states", [])}, machine.get("transitions", [])
        if len(values) < 3 or len(transitions) < 3:
            problems.append(("fsm-threshold", "state machine %s has %d states and %d transitions (needs 3 and 3)" % (machine.get("id"), len(values), len(transitions))))
        problems += [("fsm-transition", "state machine %s: %s → %s uses an unknown state" % (machine.get("id"), t.get("from"), t.get("to")))
                     for t in transitions if str(t.get("from")) not in values or str(t.get("to")) not in values]
    return problems


def _only_in_user_guide(repo, app_state, facts_file):
    """One warning per section of the User Guide with numbers, config keys or status codes that neither the Dev Guide nor
    the facts file has: one of them is wrong."""
    sections = _app_sections(repo, app_state)
    raw = facts_file.read_text(encoding="utf-8")
    known = section_facts(raw) | set(re.findall(r'"(?:key|name|message|symptom)":\s*"([^"]+)"', raw)) | section_facts("\n".join(sections["dev"].values()))
    warnings = []
    for sid, text in sorted(sections["op"].items()):
        odd = sorted(f for f in section_facts(text) - known if FACT_UNIT_RE.fullmatch(f) or FACT_KEY_RE.match(f) or STATUS_RE.match(f.lstrip("#"))) if sid != DATA_SECTION else []
        if odd:
            warnings.append("fact-mismatch %s: only in the User Guide: %s" % (sid, ", ".join(f.lstrip("#") for f in odd[:6])))
    return warnings


def cmd_validate(args):
    """Build an app's guides and check the facts that they show. --draft: only the start page, for the app agent, whose
    app has no flow pages yet."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    app_id = app_state["app_id"]
    built = _guide_pages(repo, app_id, page_files.START_PAGE if args.draft else None)
    failures = [{"rule": "page", "doc": page, "message": message} for page, found in built["problems"].items() for message in found]
    failures += [{"rule": "flow-without-page", "doc": guide, "message": "no page and no section for: %s" % ", ".join(flows)} for guide, flows in built["flows_without_page"].items()]
    facts_file, warnings = docs_render.facts_path(repo, app_id), []
    if facts_file.exists():
        failures += [{"rule": rule, "doc": "facts", "message": message} for rule, message in _facts_problems(repo, app_state, facts_file)]
        warnings = _only_in_user_guide(repo, app_state, facts_file)
    emit({"ok": not failures, "failures": failures, "warnings": warnings, "open": built["open"]}, 1 if failures else 0)


# ---------------------------------------------------------------- the sections of the guides

class PageDoc(Doc):
    """A page draft; its sections are those of page_files.sections."""

    def __init__(self, path, repo, flow_ids):
        super().__init__(path, repo)
        self.anchors = page_files.sections(self.path.name[:-len(page_files.ENDING)], self.lines, flow_ids)


def has_pages(app_state):
    return (app_state.get("template_version") or 0) >= 6


def flow_ids(app_state):
    return [f["id"] for f in app_state.get("flows", [])]


def markdown_docs(repo, app_state, kind):
    """The Markdown files of the "dev" or "op" guide that a version before 5.0 wrote, if they are still there."""
    repo = Path(repo).resolve()
    target = (app_state.get("markdown") or app_state.get("docs") or {}).get("dev" if kind == "dev" else "operator")
    return [Doc(path, repo) for path in _doc_files(repo, target)] if target else []


def guide_docs(repo, app_state, kind):
    """The files of the "dev" or "op" guide: its page drafts, or its Markdown files while the app isn't converted."""
    if not has_pages(app_state):
        return markdown_docs(repo, app_state, kind)
    repo = Path(repo).resolve()
    return [PageDoc(path, repo, flow_ids(app_state)) for path in page_files.drafts(repo, app_state["app_id"], page_files.GUIDE[kind]).values()]


def _sections_of(docs):
    out = {}
    for doc in docs:
        for _, sid in doc.anchors:          # a very large flow is one section on several pages
            out[sid] = "\n".join(filter(None, [out.get(sid), doc.section_text(sid)]))
    return out


def _app_sections(repo, app_state):
    """{"dev" or "op": {section id: text}}, as people and agents wrote it; the data guide's text is its facts."""
    import docs_render
    out = {kind: _sections_of(guide_docs(repo, app_state, kind)) for kind in ("dev", "op")}
    data = docs_render.load_facts(repo, app_state["app_id"]).get("data")
    if data and has_pages(app_state):
        out["op"][DATA_SECTION] = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return out


def section_place(docs, sid):
    """{"file", "lines"} of a section in these guide files, with `more_files` when it goes on there, or None."""
    found = [(doc, start) for doc in docs for start, known in doc.anchors if known == sid]
    if not found:
        return None
    doc, start = found[0]
    place = {"file": doc.rel, "lines": "%d-%d" % (start + 1, start + 1 + doc.section_text(sid).count("\n"))}
    return dict(place, more_files=[d.rel for d, _ in found[1:]]) if len(found) > 1 else place


def missing_sections(repo, app_state):
    """The sections that an app should have and that aren't written yet in both guides."""
    there = _app_sections(repo, app_state)
    wanted = [page_files.START_PAGE] + ["app-flow/%s" % f["id"] for f in flow_levels.active(app_state.get("flows", [])) if flow_levels.has_section(f)]
    return [sid for sid in wanted if not (sid in there["dev"] and sid in there["op"])]


# ---------------------------------------------------------------- facts
# ---------------------------------------------------------------- facts


def _filled_pages(repo, app_state):
    """{"dev" or "op": {page name: its text}}, with the tables from the facts, as a reader sees them."""
    import guide_pages
    return {kind: guide_pages.texts(repo, app_state["app_id"], guide) for kind, guide in page_files.GUIDE.items()}


def cmd_facts_snapshot(args):
    pages = _filled_pages(Path(args.repo).resolve(), load_json(args.app_state))
    snap = {kind: {page: sorted(section_facts(text)) for page, text in texts.items()} for kind, texts in pages.items()}
    save_json(args.out, snap)
    emit({"ok": True, "pages": sum(len(v) for v in snap.values())})


def cmd_facts_diff(args):
    """Facts lost or introduced since a snapshot. With --strict (after the humanizer) any change fails."""
    repo = Path(args.repo).resolve()
    before = load_json(args.before)
    now = _filled_pages(repo, load_json(args.app_state))
    changes = []
    for kind in ("dev", "op"):
        if args.only and kind != args.only:
            continue
        for sid, old in before.get(kind, {}).items():
            new = section_facts(now[kind].get(sid, ""))
            lost, added = sorted(set(old) - new), sorted(new - set(old))
            if lost or added:
                changes.append({"doc": kind, "page": sid, "lost": lost, "added": added})
    emit({"ok": not changes, "changes": changes}, 1 if (changes and args.strict) else 0)


# ---------------------------------------------------------------- keep blocks

KEEP_START_RE = re.compile(r"^<!--\s*app-docs:keep\s*-->\s*$")
KEEP_END_RE = re.compile(r"^<!--\s*/app-docs:keep\s*-->\s*$")


def _keep_blocks(lines):
    """[(start, end)] line ranges of <!-- app-docs:keep --> … <!-- /app-docs:keep --> blocks, markers included."""
    out, start = [], None
    for i, line in enumerate(lines):
        if KEEP_START_RE.match(line.strip()):
            start = i
        elif KEEP_END_RE.match(line.strip()) and start is not None:
            out.append((start, i))
            start = None
    return out


def _as_page_text(block):
    """A block from a Markdown guide, without the two forms that a page doesn't have: small headings and quotes."""
    out, in_code = [], False
    for line in block:
        in_code ^= line.startswith("```")
        out.append(line if in_code else re.sub(r"^#{1,6} +(.+)$", r"**\1**", re.sub(r"^> ?", "", line)))
    return out


def _is_in(block, text):
    """An agent can have copied a hand-written block without its two marker lines."""
    return "\n".join(block.split("\n")[1:-1]) in text


def keep_blocks(repo, app_state):
    """Every hand-written block of an app's guides, as it can stand on a page: {"dev" or "op": {section id: [text]}}."""
    found = {}
    for kind in ("dev", "op"):
        for doc in guide_docs(repo, app_state, kind):
            for start, end in _keep_blocks(doc.lines):
                found.setdefault(kind, {}).setdefault(doc.section_at(start) or "", []).append("\n".join(_as_page_text(doc.lines[start:end + 1])))
    return found


def cmd_keep_snapshot(args):
    """Save every hand-written keep block per section, before any agent touches the app."""
    snap = keep_blocks(args.repo, load_json(args.app_state))
    save_json(args.out, snap)
    emit({"blocks": sum(len(b) for k in snap.values() for b in k.values())})


def cmd_keep_restore(args):
    """Put back any keep block an agent dropped, at the end of its section. Deterministic, so a rewrite
    can never lose what a person filled in."""
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    snap = load_json(args.before) if Path(args.before).exists() else {}
    restored = []
    for kind in ("dev", "op"):
        for sid, blocks in snap.get(kind, {}).items():
            for doc in guide_docs(repo, app_state, kind):
                text = doc.section_text(sid) if sid else "\n".join(doc.lines)
                if text is None:
                    continue
                missing = [b for b in blocks if not _is_in(b, text)]
                if missing:
                    pos = next((i for i, (line_index, s_id) in enumerate(doc.anchors) if s_id == sid), None)
                    end = doc.anchors[pos + 1][0] if pos is not None and pos + 1 < len(doc.anchors) else len(doc.lines)
                    lines = doc.lines[:end] + [""] + "\n\n".join(missing).split("\n") + [""] + doc.lines[end:]
                    host.write_text(doc.path, "\n".join(lines) + "\n")
                    restored += ["%s:%s" % (kind, sid)] * len(missing)
                break
    homeless = _place_homeless(repo, app_state, snap) if args.final else []
    emit({"restored": restored, "moved": homeless})


HOMELESS = {"dev": ("## Notes from earlier docs {#kept-notes}", "From the earlier section `%s`:"),
            "op": ("## Catatan dari dokumen lama {#kept-notes}", "Catatan dari bagian lama `%s`:")}


def _place_homeless(repo, app_state, snap):
    """Keep blocks whose section doesn't exist any more: in a section of their own at the end of the start page, with the
    old section's name above. Returns those section keys."""
    moved = []
    for kind, blocks_of in snap.items():
        heading, lead = HOMELESS[kind]
        for sid, blocks in blocks_of.items():
            text = "\n".join("\n".join(doc.lines) for doc in guide_docs(repo, app_state, kind))
            lost = [b for b in blocks if not _is_in(b, text)]
            start = page_files.draft(repo, app_state["app_id"], page_files.GUIDE[kind], page_files.START_PAGE)
            if lost and start.exists():
                before = start.read_text(encoding="utf-8").rstrip("\n")
                host.write_text(start, "\n\n".join([before] + ([] if heading in before else [heading]) + [lead % sid] + lost) + "\n")
                moved.append("%s:%s" % (kind, sid))
    return moved


# ---------------------------------------------------------------- humanize plan

# Tells the humanizer fixes (humanizer.md §5), as cheap regexes. They pick paragraphs; the skill does the edit.
TELL_RES = [
    ("stiff connector", re.compile(r"(?:^|[.!?]\s+)(Selain itu|Adapun|Dengan demikian|Oleh karena itu|Oleh sebab itu|Di samping itu|Lebih lanjut|Sementara itu),", re.I)),
    ("significance inflation", re.compile(r"\b(memainkan peran (penting|krusial)|sangat (krusial|penting)|peran vital)\b", re.I)),
    ("throat-clearing", re.compile(r"\b(Penting untuk dicatat|Perlu diketahui|Berikut (adalah|ini)|Perlu dicatat)\b", re.I)),
    ("officialese", re.compile(r"\b(dalam rangka|guna|yang bersangkutan|terkait dengan hal tersebut)\b", re.I)),
    ("light verb", re.compile(r"\b(melakukan|mengadakan) (pengecekan|pemeriksaan|penyimpanan|pengiriman|pemanggilan|pembaruan|validasi)\b", re.I)),
    ("relative-pronoun calque", re.compile(r"\b(yang mana|di mana)\b(?![^.]*\?)", re.I)),
    ("merupakan", re.compile(r"\bmerupakan\b", re.I)),
    ("not only … but also", re.compile(r"\bTidak hanya\b.*\btetapi juga\b", re.I)),
    ("empty closing", re.compile(r"\bSemoga (bermanfaat|membantu)\b", re.I)),
]


ROW_TEXT = {"@steps": 2, "@details": 1, "@callout": 0}      # which cell of a row holds prose


def _prose(doc):
    """The Indonesian prose of a page draft: [{"doc", "section", "line", "text"}], each text exactly as in the file. Leaves
    out what must not change: headings, diagrams, code, short table cells and hand-written blocks."""
    out, block, in_code, in_keep = [], None, False, False
    for number, line in enumerate(doc.lines, start=1):
        in_code ^= line.startswith("```")
        in_keep = bool(KEEP_START_RE.match(line.strip())) or in_keep and not KEEP_END_RE.match(line.strip())
        if not line.startswith("|"):
            block = line.split(" ", 1)[0] if line.startswith("@") else None
        if in_code or in_keep or not line.strip() or line.startswith(("#", "@", "```", "<!--")):
            continue
        texts = [re.sub(r"^\s*(?:\d+\.|[-*](?: \[[ x]\])?)\s+", "", line)]
        if line.startswith("|"):
            cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]]
            texts = cells if block is None else cells[ROW_TEXT[block]:ROW_TEXT[block] + 1] if block in ROW_TEXT else []
            texts = [text for text in texts if len(text.split()) >= 4]
        out += [{"doc": doc.rel, "section": doc.section_at(number - 1), "line": number, "text": text} for text in texts]
    return out


# Which facts fields each User Guide block shows (Indonesian `id` text only; `manual` is people's text).
BLOCK_FACT_FIELDS = {
    "config": [("config", ["meaning"])],
    "config-effects": [("config", ["if_changed", "if_wrong"])],
    "storage": [("storage", ["data", "retention"])],
    "common-errors": [("common_errors", ["symptom", "meaning", "check"])],
    "log-index": [("logs", ["when", "meaning"])],
    "metrics": [("metrics", ["meaning"])],
    "alerts": [("alerts", ["when", "first_step"])],
}


def _table_strings(facts, block_id):
    """[(path, text)] of the Indonesian facts strings a User Guide block renders. Paths look like
    `config[2].meaning.id` or `flows.create.purpose.id`."""
    out = []
    name, _, flow = block_id.partition(":")
    for key, fields in BLOCK_FACT_FIELDS.get(block_id, []):
        for i, item in enumerate(facts.get(key, [])):
            for field in fields:
                if isinstance(item.get(field), dict) and item[field].get("id"):
                    out.append(("%s[%d].%s.id" % (key, i, field), item[field]["id"]))
    if block_id == "flow-index":
        for fid, item in sorted(facts.get("flows", {}).items()):
            for field in ("purpose", "check"):
                if isinstance(item.get(field), dict) and item[field].get("id"):
                    out.append(("flows.%s.%s.id" % (fid, field), item[field]["id"]))
    if block_id == "glossary":
        out += [("glossary[%d].id" % i, g["id"]) for i, g in enumerate(facts.get("glossary", [])) if g.get("id")]
    if block_id == DATA_SECTION:
        for i, table in enumerate((facts.get("data") or {}).get("tables", [])):
            base = "data.tables[%d]" % i
            for field in ("purpose", "refresh", "no_deactivate", "may_be_old"):
                if isinstance(table.get(field), dict) and table[field].get("id"):
                    out.append(("%s.%s.id" % (base, field), table[field]["id"]))
            for j, column in enumerate(table.get("columns", [])):
                if isinstance(column.get("meaning"), dict) and column["meaning"].get("id"):
                    out.append(("%s.columns[%d].meaning.id" % (base, j), column["meaning"]["id"]))
                for k, value in enumerate(column.get("values", [])):
                    if isinstance(value.get("meaning"), dict) and value["meaning"].get("id"):
                        out.append(("%s.columns[%d].values[%d].meaning.id" % (base, j, k), value["meaning"]["id"]))
    if name == "similar" and flow:
        for i, item in enumerate(facts.get("flow_details", {}).get(flow, {}).get("similar", [])):
            if isinstance(item.get("difference"), dict) and item["difference"].get("id"):
                out.append(("flow_details.%s.similar[%d].difference.id" % (flow, i), item["difference"]["id"]))
    if name == "if-failed" and flow:
        for i, e in enumerate(facts.get("flow_details", {}).get(flow, {}).get("errors", [])):
            for field in ("when", "cause", "check"):
                if isinstance(e.get(field), dict) and e[field].get("id"):
                    out.append(("flow_details.%s.errors[%d].%s.id" % (flow, i, field), e[field]["id"]))
    return out


_PATH_PART_RE = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def cmd_facts_set(args):
    """Apply a batch of text edits to the facts file in one call: a JSON list of {facts_path, text}, as
    the humanizer writes them. Only existing Indonesian `id` strings can change; `manual` never."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    path = docs_render.facts_path(repo, app_state["app_id"])
    facts = load_json(path)
    applied, refused = 0, []
    for edit in load_json(args.edits):
        parts = [m.group(1) if m.group(1) is not None else int(m.group(2)) for m in _PATH_PART_RE.finditer(edit["facts_path"])]
        if not parts or parts[0] == "manual" or parts[-1] != "id":
            refused.append({"facts_path": edit["facts_path"], "why": "only Indonesian id text outside manual can change"})
            continue
        node = facts
        try:
            for part in parts[:-1]:
                node = node[part]
            if not isinstance(node.get("id"), str):
                raise KeyError("id")
        except (KeyError, IndexError, TypeError, AttributeError):
            refused.append({"facts_path": edit["facts_path"], "why": "no such field"})
            continue
        node["id"] = edit["text"]
        applied += 1
    save_json(path, facts)
    emit({"applied": applied, "refused": refused}, 1 if refused else 0)


def cmd_humanize_plan(args):
    """Everything the humanizer should polish in the User Guide sections in scope (default: all): the prose of the pages,
    and the Indonesian facts text of the tables that these sections bring. Each text lists the AI tells found in it, as
    hints. Keep blocks and `manual` facts are people's text and never included."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    facts = docs_render.load_facts(repo, app_state["app_id"])
    docs = guide_docs(repo, app_state, "op")
    scope = [s.split(":", 1)[1] for s in args.scope.split(",")] if args.scope else [DATA_SECTION] + [sid for doc in docs for _, sid in doc.anchors]
    texts = [text for doc in docs for text in _prose(doc) if text["section"] in scope]
    for text in texts:
        prose = re.sub(r"`[^`]*`", "", text["text"])
        text["hints"] = [name for name, rx in TELL_RES + [("pronoun", PRONOUN_RE), ("slang", SLANG_RE), ("dash", DASH_RE)] if rx.search(prose)]
    flows = {sid[9:] for sid in scope if sid.startswith("app-flow/")}
    blocks = [DATA_SECTION] * (DATA_SECTION in scope) + ["%s:%s" % (name, flow) for flow in sorted(flows) for name in ("if-failed", "similar")]
    if page_files.START_PAGE in scope:
        blocks += [block for block in docs_render.REQUIRED["op"] if block != "log-index"]
    strings = {path: text for block in blocks for path, text in _table_strings(facts, block)}
    for path, text in _table_strings(facts, "log-index"):
        owners = facts["logs"][int(re.search(r"\d+", path).group(0))].get("_by")
        if flows & set(owners) if owners else page_files.START_PAGE in scope:
            strings[path] = text
    plan = _work(repo, "humanize-%s-plan.json" % app_state["app_id"])
    save_json(plan, {"paragraphs": texts, "facts_strings": [{"facts_path": path, "text": text} for path, text in strings.items()]})
    emit({"plan": plan.relative_to(repo).as_posix(), "paragraphs": len(texts), "facts_strings": len(strings), "with_hints": sum(1 for t in texts if t["hints"])})


# ---------------------------------------------------------------- per-flow work: briefs, assemble

def _work(repo, *parts):
    return Path(repo) / DOCS_DIR / ".docgen" / ".work" / Path(*parts)


def _specs(repo, app_id):
    """The specs that an app's diagrams are drawn from: committed, so any computer can change one box of a diagram."""
    return Path(repo) / DOCS_DIR / ".docgen" / "specs" / app_id


def _code_index(repo):
    """The code index, or None for a repo without Go or Java code and on a computer without the parser."""
    import code_index
    try:
        return code_index.CodeIndex(repo) if code_index.has_code(repo) else None
    except code_index.ParserMissing:
        return None


def _code_behind(index, entry):
    """The line ranges that run for a flow's entry (path:line), or None when the index can't tell."""
    match = re.match(r"^(.+?):(\d+)", entry or "")
    return index.trace(match.group(1), int(match.group(2))) if index and match else None


def _files_behind(index, entry):
    """The files with code that can run from an entry, its own file included."""
    match = ENTRY_RE.match(entry or "")
    if not match:
        return set()
    reached = index.reached(match.group(1), int(match.group(2))) if index else None
    return {match.group(1)} | {path for path, _ in reached or ()}


def code_of(repo, index, app_state, flow):
    """The same for a flow, also when its code moved since its entry was written."""
    return _code_behind(index, next(iter(entries_now(repo, app_state, flow)), None))


GUIDES = tuple(page_files.GUIDE.values())


def cmd_briefs(args):
    """One brief per flow group (the app agent groups flows that share most of their code), so one agent
    reads a shared core once. A flow's brief also holds the similar flows its section covers. Derived from the app state and facts; the orchestrator never writes them."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    app_id = app_state["app_id"]
    written_before = markdown_docs if not has_pages(app_state) or app_state.get("markdown") else None
    known = [f["id"] for f in app_state.get("flows", []) if flow_levels.has_section(f)]
    wanted = set(args.flows.split(",")) if args.flows else set(known)
    facts = docs_render.load_facts(repo, app_id)
    terms = sorted(g.get("term", "") for g in facts.get("glossary", []))
    owned = {sub: f["id"] for f in app_state.get("flows", []) for sub in f.get("subflows_owned", [])}
    out_dir = _work(repo, "briefs", app_id)
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = {}
    for flow in app_state.get("flows", []):
        if flow["id"] in wanted and flow["id"] in known and flow.get("status", "active") == "active":
            groups.setdefault(flow.get("group") or "all", []).append(flow)
    index = _code_index(repo)
    written = []
    for group, flows in groups.items():
        brief = {"app_id": app_id, "group": group, "terms": terms,
                 "spec_dir": _specs(repo, app_id).relative_to(repo).as_posix(),
                 "flows": [{"flow": f, "level": flow_levels.level(f),
                            "pages": {guide: page_files.draft(repo, app_id, guide, f["id"]).relative_to(repo).as_posix() for guide in GUIDES} if flow_levels.level(f) == "full" else None,
                            "written": {kind: section_place(guide_docs(repo, app_state, kind), "app-flow/%s" % f["id"])
                                        or (section_place(written_before(repo, app_state, kind), "app-flow/%s" % f["id"]) if written_before else None) for kind in ("dev", "op")},
                            "code": code_of(repo, index, app_state, f),
                            "similar": [{"flow": s["id"], "label": s.get("label"), "code": code_of(repo, index, app_state, s)}
                                        for s in flow_levels.similar(f, app_state["flows"])],
                            "subflows_owned": f.get("subflows_owned", []),
                            "subflows_used": {sub: owned.get(sub) for sub in f.get("subflows_used", [])},
                            "fragment_dir": _work(repo, "fragments", app_id, f["id"]).relative_to(repo).as_posix()}
                           for f in flows]}
        path = out_dir / ("%s.json" % group)
        save_json(path, brief)
        written.append({"brief": path.relative_to(repo).as_posix(), "flows": [f["id"] for f in flows],
                        "short_only": all(flow_levels.level(f) == "short" for f in flows)})
    emit({"briefs": written})


def cmd_flow_pick(args):
    """Give every active flow its level: full for the given ids, short or list for the others by the rule (flow_levels.py).
    Pages and sections of flows that are now only a row of the index, or that the code doesn't have any more, are deleted;
    a flow that changes between full and short keeps its text until the new one is written."""
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    flows, sections, removed = app_state.get("flows", []), app_state.get("sections", {}), []
    flow_levels.set_levels(flows, {f for f in args.flows.split(",") if f})
    active = flow_levels.active(flows)
    for flow in flows:
        if flow in active and flow_levels.has_section(flow):
            continue
        for guide in GUIDES:
            page_files.delete_flow_pages(repo, app_state["app_id"], guide, flow["id"], flow_ids(app_state))
            page_files.place_short_flow(repo, app_state["app_id"], guide, flow["id"], None, flow_ids(app_state))
        removed += [key for key in ("dev:app-flow/%s" % flow["id"], "op:app-flow/%s" % flow["id"]) if sections.pop(key, None) is not None]
    save_json(args.app_state, app_state)
    emit({"levels": flow_levels.counts(active), "removed_sections": removed})


def _record_flows(repo, app_state, index, flow_ids, files):
    """Record the sections of these flows. They depend on every file with code that can run in the flow or in a flow
    documented with it, also when the agent didn't list it (`files`: {section key: [path]})."""
    sections = app_state.setdefault("sections", {})
    flows = {f["id"]: f for f in app_state.get("flows", [])}
    for flow_id in flow_ids:
        flow = flows.get(flow_id, {"id": flow_id})
        found = {p for one in [flow] + flow_levels.similar(flow, app_state.get("flows", [])) for entry in entries_now(repo, app_state, one) for p in _files_behind(index, entry)}
        for key in ("dev:app-flow/" + flow_id, "op:app-flow/" + flow_id):
            sections[key] = {"files": []}               # the old list was about the old text
            files[key] = sorted(found | set(files.get(key, [])))
    record_sections(repo, app_state, set(files), files)
    for flow_id in flow_ids:
        for key in ("dev:app-flow/" + flow_id, "op:app-flow/" + flow_id):
            sections[key].update(flow_levels.section_record(flows.get(flow_id, {"id": flow_id}), app_state.get("flows", [])))


def cmd_assemble(args):
    """After the flow agents: put the sections of short flows on their page, merge what the agents found into the facts
    and the app state, and record what each section was written from. An agent wrote the page of a full flow itself.
    Work of an agent that isn't complete is reported and stays out."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    app_id, ids = app_state["app_id"], flow_ids(app_state)
    flows = {f["id"]: f for f in app_state.get("flows", [])}
    facts = docs_render.load_facts(repo, app_id)
    done, problems, files = [], [], {}
    fragments = _work(repo, "fragments", app_id)
    for fragment in sorted(fragments.glob("*")) if fragments.exists() else []:
        flow_id = fragment.name
        try:
            part = load_json(fragment / "state.json")
            flow = flows[flow_id]
            if flow_levels.level(flow) == "short":
                texts = {guide: (fragment / ("%s.md" % guide)).read_text(encoding="utf-8").strip() for guide in GUIDES}
                for guide, text in texts.items():
                    heading = page_files.HEADING_RE.match(text.split("\n", 1)[0])
                    if not heading or heading.group(1) != flow_id:
                        raise ValueError("%s.md doesn't start with a heading `## … {#%s}`" % (guide, flow_id))
                for guide, text in texts.items():
                    page_files.place_short_flow(repo, app_id, guide, flow_id, text, ids)
                    page_files.delete_flow_pages(repo, app_id, guide, flow_id, ids)
            else:
                missing = [guide for guide in GUIDES if not page_files.draft(repo, app_id, guide, flow_id).exists()]
                if missing:
                    raise ValueError("no page in the guide: %s" % ", ".join(missing))
                for guide in GUIDES:
                    page_files.place_short_flow(repo, app_id, guide, flow_id, None, ids)
            if (fragment / "facts.json").exists():
                facts = docs_render.merge_facts(facts, load_json(fragment / "facts.json"), flow_id)
            flow.update({k: v for k, v in part.get("flow", {}).items() if k != "level"})
            files.update({"%s:app-flow/%s" % (kind, flow_id): part.get("files", []) for kind in ("dev", "op")})
            done.append(flow_id)
            shutil.rmtree(fragment)
        except (OSError, ValueError, KeyError) as error:
            problems.append({"flow": flow_id, "error": str(error)})
    if args.refresh_owners:
        facts["owners_snapshot"] = docs_render.Context(repo, app_state, "op").live_owners()
    _record_flows(repo, app_state, _code_index(repo), done, files)
    _stamp(repo, app_state)
    save_json(docs_render.facts_path(repo, app_id), facts)
    save_json(args.app_state, app_state)
    emit({"assembled": done, "problems": problems}, 1 if problems else 0)


DATA_SECTION = "data-guide"


def cmd_data_assemble(args):
    """Merge the data agent's output (docs/.docgen/.work/data/<app>/data.json and state.json) into the
    facts file (`data`, card numbers masked first) and the app state: page_facts.py makes the User Guide's data pages
    from them. The work folder is removed after, procedure sources given for this run included: they are never kept."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state_path = Path(args.app_state)
    app_state = load_json(app_state_path)
    app_id = app_state["app_id"]
    work = _work(repo, "data", app_id)
    data = json.loads(mask_pans(json.dumps(load_json(work / "data.json"), ensure_ascii=False)))
    files = load_json(work / "state.json")["files"]
    facts = docs_render.load_facts(repo, app_id)
    facts["data"] = data
    facts_file = docs_render.facts_path(repo, app_id)
    facts_file.parent.mkdir(parents=True, exist_ok=True)
    save_json(facts_file, facts)
    key = "op:%s" % DATA_SECTION
    app_state.setdefault("sections", {})[key] = {"files": []}
    record_sections(repo, app_state, {key}, {key: files})
    _stamp(repo, app_state)
    save_json(app_state_path, app_state)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(_work(repo, "procedures", app_id), ignore_errors=True)
    emit({"tables": len(data.get("tables", []))})


def cmd_data_guide(args):
    """The workspace's Data Guide (`<workspace>/data-guide.md`): every master and config table of every
    service, one entry per table. A table several services use shows every service that reads it and
    what each needs after a change; where services disagree (a column's type, a value's meaning, the
    SQL) both versions are shown with an "Tidak konsisten" note. No model: it's built from the facts
    each service's run already reviewed."""
    import docs_render
    root = Path(args.repo).resolve()
    workspace = load_json(root / WORKSPACE_FILE)
    services = []
    for entry in workspace.get("repos", []):
        repo = root / entry["path"]
        state_file = repo / DOCS_DIR / ".docgen" / "state.json"
        if not state_file.exists():
            continue
        for app_id in sorted(load_json(state_file).get("apps", {})):
            app_file = repo / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)
            facts = docs_render.load_facts(repo, app_id)
            if app_file.exists() and (facts.get("data") or {}).get("tables"):
                services.append({"service": app_id, "repo": entry["path"], "app_state": load_json(app_file), "facts": facts})
    text, stats = docs_render.workspace_data_guide(services)
    host.write_text(root / "data-guide.md", text)
    emit(dict(stats, path=str(root / "data-guide.md")))


def cmd_close_error(args):
    """A person corrected the text or the facts: take the warning, and the hidden SQL, of these open errors away."""
    app_state = load_json(args.app_state)
    known = app_state.get("open_errors", [])
    unknown = set(args.ids) - {e["id"] for e in known}
    if unknown:
        emit({"error": "no open error %s; open: %s" % (", ".join(sorted(unknown)), ", ".join(e["id"] for e in known) or "none")}, 2)
    app_state["open_errors"] = [e for e in known if e["id"] not in args.ids]
    save_json(args.app_state, app_state)
    emit({"closed": args.ids, "open": [e["id"] for e in app_state["open_errors"]]})


def review_sections(repo, app_state, keys):
    """What a reviewer needs to find these sections and their code without searching: [{section, file, lines, files}], and
    for a flow its level, its similar flows and the code behind its entry."""
    import docs_render
    repo = Path(repo).resolve()
    index = _code_index(repo)
    flows = {f["id"]: f for f in app_state.get("flows", [])}
    docs = {kind: guide_docs(repo, app_state, kind) for kind in ("dev", "op")}
    out = []
    for key in keys:
        kind, sid = key.split(":", 1)
        place = section_place(docs[kind], sid)
        if sid == DATA_SECTION:
            place = {"file": docs_render.facts_path(repo, app_state["app_id"]).relative_to(repo).as_posix(), "facts": "data"}
        if place is None:
            continue
        item = dict(place, section=key, files=app_state.get("sections", {}).get(key, {}).get("files", []))
        flow = flows.get(sid.split("/", 1)[1]) if sid.startswith("app-flow/") else None
        if flow and not any(other["section"].split(":", 1)[1] == sid for other in out):     # once for both guides
            item.update(level=flow_levels.level(flow), effects=flow.get("effects"), code=code_of(repo, index, app_state, flow),
                        similar=[{"flow": s["id"], "code": code_of(repo, index, app_state, s)} for s in flow_levels.similar(flow, app_state["flows"])])
        out.append(item)
    return out


# ---------------------------------------------------------------- usage

def _transcript_dirs():
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "projects"
    return [base] if base.is_dir() else []


def cmd_usage_spend(args):
    """Input tokens of a run, from Claude Code's session transcripts (~/.claude/projects/**.jsonl): every assistant
    message's usage, deduplicated by message id, since the run started, for sessions whose working directory is this
    repo. Split by transcript (the main session and each subagent). Transcripts don't hold the output tokens, only the
    count from when a response began; `/usage` in the session shows them."""
    repo = Path(args.repo).resolve()
    since = args.since
    seen, per_file = set(), {}
    for base in _transcript_dirs():
        for path in base.rglob("*.jsonl"):
            try:
                modified = datetime.datetime.fromtimestamp(path.stat().st_mtime, datetime.timezone.utc)
                if modified.strftime("%Y-%m-%dT%H:%M:%SZ") < since:
                    continue
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
                usage = message.get("usage")
                if not usage or (entry.get("timestamp") or "") < since:
                    continue
                if entry.get("cwd") and repo not in (Path(entry["cwd"]), *Path(entry["cwd"]).parents):
                    continue
                key = message.get("id") or entry.get("requestId") or entry.get("uuid")
                if key in seen:
                    continue
                seen.add(key)
                row = per_file.setdefault(str(path), {"model": message.get("model"), "messages": 0, "input": 0,
                                                      "cache_write": 0, "cache_read": 0,
                                                      "subagent": bool(entry.get("isSidechain")) or "subagent" in str(path)})
                row["messages"] += 1
                row["input"] += usage.get("input_tokens") or 0
                row["cache_write"] += usage.get("cache_creation_input_tokens") or 0
                row["cache_read"] += usage.get("cache_read_input_tokens") or 0
    if not per_file:
        emit({"error": "no transcript entries since %s for %s (looked in %s)" % (since, repo, [str(d) for d in _transcript_dirs()]),
              "note": "token figures from agent completion notices are final context size, not spend"}, 2)
    keys = ("input", "cache_write", "cache_read")
    totals = {k: sum(r[k] for r in per_file.values()) for k in keys}
    by_model = {}
    for r in per_file.values():
        m = by_model.setdefault(r["model"] or "?", dict.fromkeys(keys, 0))
        for k in keys:
            m[k] += r[k]
    emit({"since": since, "transcripts": len(per_file), "totals": totals, "by_model": by_model,
          "agents": sorted(({"file": Path(f).name, **r} for f, r in per_file.items()), key=lambda r: -r["cache_write"])})


# ---------------------------------------------------------------- estimates and skills

# Rough tokens per unit of work (without cache reads), review and humanizer included, for questions only. Measured on
# a run of 2 apps with 30 full flows.
COST = {"data_app": 80_000, "fresh_app": 150_000, "full_flow": 140_000, "short_flow": 35_000}


def flows_cost(flows):
    """Estimated tokens to write these flows' sections."""
    return sum(COST.get("%s_flow" % flow_levels.level(f), 0) for f in flow_levels.active(flows))


def cmd_skill_pin(args):
    """Record which version of an outside skill was used; report when it changed since the last run."""
    repo = Path(args.repo).resolve()
    skill_dir = Path(args.dir).expanduser().resolve()
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        emit({"error": "no SKILL.md in %s" % skill_dir}, 2)
    pin = {"sha256": _file_hash(skill_md)[:16],
           "commit": git(skill_dir, "rev-parse", "--short=10", "HEAD", check=False).strip() or None}
    state_path = repo / DOCS_DIR / ".docgen" / "state.json"
    state = load_json(state_path)
    previous = state.setdefault("skills", {}).get(args.name)
    state["skills"][args.name] = pin
    save_json(state_path, state)
    emit({"name": args.name, "pin": pin, "previous": previous, "changed": previous is not None and previous != pin})


# ---------------------------------------------------------------- migrate


def _link_refs(line, base, sha, repo):
    """Wrap plain `path:line` references in GitLab permalinks pinned to `sha`."""
    def wrap(m):
        path, ext, start, end = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        if not _is_code_ref(path, ext, repo):
            return m.group(0)
        return "[%s](%s)" % (m.group(0), permalink(base, sha, path, start, int(end) if end else None))
    out, pos = [], 0
    for linked in LINKED_REF_RE.finditer(line):           # leave existing links alone
        out.append(CODE_REF_RE.sub(wrap, line[pos:linked.start()]))
        out.append(linked.group(0))
        pos = linked.end()
    out.append(CODE_REF_RE.sub(wrap, line[pos:]))
    return "".join(out)


def page_key(app_id, kind, md=None, single=True):
    """Docmost page keys follow the doc structure, not file paths, so a split or a renamed file keeps its page."""
    short = "dev" if kind == "dev" else "op"
    if md is None or single:
        return "%s/%s" % (app_id, short)
    for line in Path(md).read_text(encoding="utf-8").splitlines():
        m = ANCHOR_RE.match(line.strip())
        if m:
            return "%s/%s/%s" % (app_id, short, m.group(1))
    return "%s/%s/file:%s" % (app_id, short, Path(md).stem)


def cmd_migrate(args):
    """Bring the state files of older plugin versions up to date, so Docmost pages keep their addresses. Idempotent, no
    LLM: page keys based on doc structure instead of file paths."""
    repo = Path(args.repo).resolve()
    state_path = repo / DOCS_DIR / ".docgen" / "state.json"
    report = {"page_keys": {}}
    if not state_path.exists():
        emit(report)
    state = load_json(state_path)
    for app_id in sorted(state.get("apps", {})):
        app_file = repo / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)
        if not app_file.exists():
            continue
        app_state = load_json(app_file)
        # Docmost page keys: file paths → structure keys (keeps each page's URL)
        pages = state.get("docmost", {}).get("pages", {})
        for old in [k for k in list(pages) if k.startswith(app_id + "/")]:
            new = None
            if old == "%s/operator" % app_id:
                new = "%s/op" % app_id
            elif old.endswith(".md") and (repo / DOCS_DIR / old).is_file():
                md = repo / DOCS_DIR / old
                for kind in ("dev", "operator"):
                    target = repo / _markdown_paths(app_state).get(kind, "-")
                    if md == target or (target.is_dir() and target in md.parents):
                        new = page_key(app_id, kind, md, single=target.is_file())
            if new and new != old and new not in pages:
                pages[new] = pages.pop(old)
                report["page_keys"][old] = new
        # 3.0: the Dev Guide lives in GitLab only. Forget its pages without asking; nothing in Docmost is touched.
        for key in [k for k in list(pages) if k == "%s/dev" % app_id or k.startswith("%s/dev/" % app_id)]:
            pages.pop(key)
            report["dev_pages_dropped"] = report.get("dev_pages_dropped", 0) + 1
    # 3.2: sync uses Docmost's HTTP endpoints; what the browser sync had calibrated means nothing now
    stale = [k for k in ("method", "image_method", "diagram_theme", "list_numbers", "image_reuse", "images") if k in state.get("docmost", {})]
    for key in stale:
        state["docmost"].pop(key)
    rules = [k for k in ("humanizer_version", "diagram_version", "story_version") if state.pop(k, None) is not None]     # before 4.0
    if report["page_keys"] or report.get("dev_pages_dropped") or stale or rules:
        save_json(state_path, state)
    emit(report)


# ---------------------------------------------------------------- readme

def _codeowner_match(pattern, target):
    if pattern in ("*", "/*", "/**", "**"):
        return True
    anchored = pattern.startswith("/")
    p = pattern.strip("/")
    if any(ch in p for ch in "*?["):
        candidates = [target.strip("/")] if anchored else [target.strip("/")] + ["/".join(target.strip("/").split("/")[i:]) for i in range(1, target.count("/"))]
        return any(fnmatch.fnmatch(c, p) or fnmatch.fnmatch(c, p + "/*") for c in candidates)
    # a directory pattern owns everything under it, so "/services/pay" must not own "/services/pay-v2"
    if anchored:
        return target == "/%s/" % p or target.startswith("/%s/" % p)
    return ("/%s/" % p) in target


def _codeowners(repo, root):
    """Owners for the app root from the first CODEOWNERS GitLab would use (root, docs/, .gitlab/).
    Within each [section] the last matching rule wins; sections add up, as in GitLab."""
    for candidate in ("CODEOWNERS", "docs/CODEOWNERS", ".gitlab/CODEOWNERS"):
        path = Path(repo) / candidate
        if not path.is_file():
            continue
        target = "/" + root.strip("/") + "/" if root not in (".", "") else "/"
        per_section, section, defaults = {}, "", []
        for line in _read(path).splitlines():
            line = line.split(" #", 1)[0].strip()
            if not line or line.startswith("#"):
                continue
            header = re.match(r"^\^?\[([^\]]+)\](?:\[\d+\])?\s*(.*)$", line)
            if header:
                section, defaults = header.group(1).lower(), header.group(2).split()
                continue
            parts = line.split()
            if _codeowner_match(parts[0], target):
                per_section[section] = parts[1:] or defaults
        owners = []
        for names in per_section.values():
            owners += [n for n in names if n not in owners]
        # GitLab stops at the first CODEOWNERS file it finds, even when no rule matches
        return {"source": candidate, "owners": owners} if owners else None
    return None


def _top_committers(repo, root, limit=3):
    out = git(repo, "shortlog", "-sne", "--since=6.months", "HEAD", "--", root if root not in ("", ".") else ".", check=False)
    people = []
    for line in out.splitlines()[:limit]:
        count, _, who = line.strip().partition("\t")
        people.append({"who": who.strip(), "commits": int(count or 0)})
    return {"source": "git history, last 6 months", "owners": people} if people else None


def cmd_owners(args):
    """Owners and escalation target for one app (conventions §11): CODEOWNERS is both; otherwise
    recent committers own it and escalation is unknown."""
    repo = Path(args.repo).resolve()
    found = _codeowners(repo, args.root)
    if found:
        emit({"owners": found["owners"], "escalation": found["owners"], "source": found["source"]})
    committers = _top_committers(repo, args.root)
    emit({"owners": [c["who"] for c in committers["owners"]] if committers else [],
          "escalation": None, "source": committers["source"] if committers else None})


def cmd_readme_plan(args):
    emit(_readme_plan(Path(args.repo).resolve()))


def cmd_readme(args):
    """Rewrite every app README (and a monorepo root index) from the Dev Guides and facts. No model."""
    import docs_render
    repo = Path(args.repo).resolve()
    plan = _readme_plan(repo)
    if plan["missing_dev_guide"]:
        emit({"error": "no finished pages for: %s. Run /app-docs:generate" % ", ".join(plan["missing_dev_guide"])}, 2)
    written, corrected, infos = [], {}, {}
    for entry in plan["apps"]:
        app_state = load_json(repo / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % entry["app_id"]))
        text, fixes, infos[entry["app_id"]] = docs_render.app_readme(repo, entry, app_state)
        host.write_text(repo / entry["readme"], text)
        written.append(entry["readme"])
        if fixes:
            corrected[entry["app_id"]] = fixes
    if plan["root_index"] and not any(e["readme"] == "README.md" for e in plan["apps"]):
        host.write_text(repo / "README.md", docs_render.root_readme(repo, plan, infos))
        written.append("README.md")
    emit({"written": written, "old_readme_claims_corrected": corrected,
          "no_docmost_link": [e["app_id"] for e in plan["apps"] if not e.get("docmost_url")]})


def _readme_plan(repo):
    state_path = repo / DOCS_DIR / ".docgen" / "state.json"
    if not state_path.exists():
        emit({"error": "no docs/.docgen/state.json: run /app-docs:generate first"}, 2)
    state = load_json(state_path)
    head = git(repo, "rev-parse", "HEAD").strip()
    pages = state.get("docmost", {}).get("pages", {})
    apps, missing = [], []
    for app_id, app in sorted(state.get("apps", {}).items()):
        app_file = repo / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)
        app_state = load_json(app_file) if app_file.exists() else {}
        guides = {guide: page_files.draft(repo, app_id, guide, page_files.START_PAGE) for guide in GUIDES}
        if app.get("stage") != "done" or not has_pages(app_state) or not guides["dev"].exists():
            missing.append(app_id)
            continue
        sections = [sec for sec in app_state.get("sections", {}).values() if sec.get("status") != "removed"]
        # the oldest section decides how current the README can claim to be
        latest = min(sections, key=lambda sec: (sec.get("date", ""), sec.get("sha", "")), default={})
        verified = latest.get("sha", "")
        behind = git(repo, "rev-list", "--count", "%s..HEAD" % verified, check=False).strip() if verified else ""
        root = app_state.get("root", app.get("root", "."))
        readme = (repo / root / "README.md") if root not in ("", ".") else repo / "README.md"

        def rel(target):
            return os.path.relpath(repo / target, readme.parent).replace(os.sep, "/")
        apps.append({
            "app_id": app_id, "root": root, "readme": readme.relative_to(repo).as_posix(),
            "dev_guide": rel(guides["dev"].relative_to(repo)), "user_guide": rel(guides["user"].relative_to(repo)),
            "docmost_url": pages.get(app_id, {}).get("url"),
            "verified_sha": verified, "verified_date": latest.get("date"), "verified_branch": latest.get("branch"),
            "head_sha": head, "commits_since_verified": int(behind) if behind.isdigit() else None,
            "sections_not_at_head": sum(1 for sec in sections if sec.get("sha") != head or sec.get("dirty")),
            "owners": _codeowners(repo, root) or _top_committers(repo, root),
        })
    monorepo = len(state.get("apps", {})) > 1 or any(a["root"] not in ("", ".") for a in apps)
    return ({
        "head_sha": head, "dirty": bool(changed_paths_outside_docs(repo)),
        "apps": apps, "missing_dev_guide": missing,
        "root_index": {"readme": "README.md", "owners": _codeowners(repo, ".") or _top_committers(repo, ".")} if monorepo else None,
        "docs_behind_head": [a["app_id"] for a in apps if a["verified_sha"] != head],
    })


# ---------------------------------------------------------------- sync

MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)")


PAGE_FORMAT = 2         # raise it when sync sends the same text in another form: every page is then published once more

# A line that is a block of its own: heading, quote, table row, list item, image, HTML, fence, rule.
BLOCK_LINE_RE = re.compile(r"\s*(#{1,6}\s|>|\||[-*+]\s|\d+[.)]\s|!\[|<|```|~~~|(-{3,}|={3,}|\*{3,}|_{3,})\s*$)")
LIST_ITEM_RE = re.compile(r"\s*([-*+]|\d+[.)])\s")
IMAGE_LINE_RE = re.compile(r"\s*!\[[^\]]*\]\([^)]*\)\s*$")
HARD_BREAK_RE = re.compile(r"( {2,}|\\|<br\s*/?>)$")


def _add_line(out, line):
    """Add a line to markdown for Docmost, which shows every line break, while GitLab shows one inside a paragraph as a
    space. So a wrapped line goes back on the line before it, unless that one ends with a break on purpose."""
    before = out[-1] if out else ""
    if not line.strip():
        if before.strip():
            out.append("")
    elif before.strip() and (IMAGE_LINE_RE.match(before) or IMAGE_LINE_RE.match(line)):
        out.extend(["", line])              # a diagram is a block in Docmost: a break next to it would stay visible
    elif not before.strip() or BLOCK_LINE_RE.match(line) or HARD_BREAK_RE.search(before):
        out.append(line)
    elif before.lstrip().startswith(">"):
        out.extend(["", line])              # text right under a quote, such as the subtitle, isn't part of it
    elif (BLOCK_LINE_RE.match(before) or before.startswith(("    ", "\t"))) and not LIST_ITEM_RE.match(before):
        out.append(line)
    else:
        out[-1] = before + " " + line.lstrip()


def _prepare_markdown(path, links):
    """A guide file as Docmost should get it: without docgen markers and the H1 (Docmost shows the page title
    separately), and with each paragraph on one line. A diagram's target becomes the file's content hash, so the text changes when the diagram does.
    `links(target, source)` turns a markdown link target into a Docmost URL, "" for plain text, or None to leave it.
    Returns (text, {hash: diagram file}, [missing diagram files], [links left as text])."""
    diagrams, missing, pending, out = {}, [], [], []
    title_dropped = in_fence = False

    def swap(match):
        svg = (Path(path).parent / match.group(1)).resolve()
        if not svg.is_file():
            missing.append(match.group(1))
            return match.group(0)
        digest = "sha256:" + _file_hash(svg)
        diagrams[digest] = svg
        return "%s(%s)" % (match.group(0)[:-len(match.group(1)) - 2], digest)

    def link(match):
        url = links(match.group(2), Path(path))
        if url is None:
            return match.group(0)
        if url == "":
            pending.append(match.group(2))
            return match.group(1)
        return "[%s](%s)" % (match.group(1), url)

    for line in Path(path).read_text(encoding="utf-8").splitlines():
        fence = line.lstrip().startswith("```")
        if fence:
            in_fence = not in_fence
        if in_fence or fence:
            out.append(line)
        elif ANCHOR_RE.match(line.strip()) or re.match(r"^<!--\s*/?(docgen:(render|flow)|app-docs:keep)\b", line.strip()):
            _add_line(out, "")
        elif not title_dropped and line.startswith("# "):
            title_dropped = True
        else:
            _add_line(out, MD_LINK_RE.sub(link, IMAGE_RE.sub(swap, line)))
    return "\n".join(out).strip() + "\n", diagrams, missing, pending


def _markdown_paths(app_state):
    """{"dev", "operator"}: where the Markdown guides of an app are or were, or {} when it never had them."""
    return app_state.get("markdown") or app_state.get("docs") or {}


def _title(path, fallback):
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


TITLE_SEPARATORS = (": ", " — ", " – ", " - ")


def _app_name(repo, app_state, app_id):
    """Display name from the dev doc's H1 ("Payment API — Dev Guide" → "Payment API"), else the app id."""
    target = repo / _markdown_paths(app_state)["dev"]
    first = target if target.is_file() else next(iter(sorted(target.rglob("*.md"))), None) if target.is_dir() else None
    heading = _title(first, "") if first else ""
    for sep in TITLE_SEPARATORS:
        if sep in heading:
            return heading.split(sep, 1)[0].strip() or app_id
    return app_id


def _subpage_title(title, app_name):
    """Only the app's own page carries the app name in Docmost; sub-pages drop an "<app name><sep>" prefix."""
    for sep in TITLE_SEPARATORS:
        prefix = app_name + sep
        if title.lower().startswith(prefix.lower()) and title[len(prefix):].strip():
            return title[len(prefix):].strip()
    return title


# ---------------------------------------------------------------- workspace (several repos in one parent folder)

WORKSPACE_FILE = ".app-docs-workspace.json"


def find_workspace(repo):
    """The workspace folder and file that list this repo (one or two levels up), else (None, None)."""
    repo = Path(repo).resolve()
    for folder in (repo.parent, repo.parent.parent):
        path = folder / WORKSPACE_FILE
        if path.is_file():
            workspace = load_json(path)
            if any((folder / r["path"]).resolve() == repo for r in workspace.get("repos", [])):
                return folder, workspace
    return None, None


def _op_pages(repo, state):
    """Every Docmost page of a repo's User Guides, in parent-before-child order: (key, parent, title, source md or None).
    The app's own page is the User Guide (single mode) or the top index of a split one."""
    out = []
    for app_id, app in sorted(state.get("apps", {}).items()):
        if app.get("stage") != "done":
            continue
        app_state = load_json(repo / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id))
        if not (repo / _markdown_paths(app_state).get("operator", "-")).exists():
            continue
        app_name = _app_name(repo, app_state, app_id)
        target = repo / _markdown_paths(app_state)["operator"]
        if target.is_file():
            out.append((app_id, None, app_name, target))
            continue
        top_index = target / "00-index.md"
        out.append((app_id, None, app_name, top_index if top_index.exists() else None))

        def folder_page(folder):
            # A sub-folder's 00-index.md is that folder's page; its other files hang under it.
            if folder == target:
                return app_id
            index = folder / "00-index.md"
            return page_key(app_id, "operator", index, single=False) if index.exists() else folder_page(folder.parent)

        for md in sorted(target.rglob("*.md")):
            if md == top_index:
                continue
            is_index = md.name == "00-index.md" and md.parent != target
            parent = folder_page(md.parent.parent if is_index else md.parent)
            out.append((page_key(app_id, "operator", md, single=False), parent, _subpage_title(_title(md, md.stem), app_name), md))
    return out


def _link_resolver(repo):
    """links(target, source) for _prepare_markdown: a link to any User Guide file in this repo or its workspace
    becomes that page's Docmost URL, or plain text ("") while that page isn't synced yet. Docs keep ordinary
    relative or GitLab links, so they work in GitLab; only the Docmost copy is rewritten."""
    folder, workspace = find_workspace(repo)
    roots = [Path(repo).resolve()]
    if workspace:
        roots += [(folder / r["path"]).resolve() for r in workspace.get("repos", []) if (folder / r["path"]).resolve() != roots[0]]
    by_file, bases = {}, []
    for root in roots:
        state_path = root / DOCS_DIR / ".docgen" / "state.json"
        if not state_path.is_file():
            continue
        state = load_json(state_path)
        urls = {k: v.get("url") for k, v in state.get("docmost", {}).get("pages", {}).items()}
        for key, _, _, md in _op_pages(root, state):
            if md is not None:
                by_file[md.resolve()] = urls.get(key) or ""
        base = web_url(root)
        if base:
            bases.append((base.rstrip("/") + "/-/blob/", root))

    def resolve(target, source):
        target = target.split("#", 1)[0]
        if not target.endswith(".md"):
            return None
        if target.startswith(("http://", "https://")):
            for prefix, root in bases:
                if target.startswith(prefix):
                    parts = target[len(prefix):].split("/")
                    for i in range(1, len(parts)):  # the ref (branch, tag or sha) may contain slashes
                        found = by_file.get((root / "/".join(parts[i:])).resolve())
                        if found is not None:
                            return found
            return None
        return by_file.get((source.parent / urllib.parse.unquote(target)).resolve())
    return resolve


class SyncSource:
    """What sync publishes from one folder, and what it remembers about it. The folder is a repo (its User Guides;
    state.json) or a workspace folder (its one Data Guide page; the workspace file, since the folder isn't a repo)."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        self.name = self.path.name
        self.file = self.path / DOCS_DIR / ".docgen" / "state.json"
        self.in_git = self.file.exists()
        if not self.in_git:
            self.file = self.path / WORKSPACE_FILE
        self.recorded = False       # did this run record a page?

    @property
    def root_url(self):
        """The Docmost space or parent page. In a workspace, the workspace's value wins: it's the latest one."""
        shared = (find_workspace(self.path)[1] or {}).get("docmost", {}).get("root_url")
        return shared or self._docmost().get("root_url")

    def set_root_url(self, url):
        def change(docmost):
            docmost["root_url"] = url
        self._update(self.file, change)
        folder, _ = find_workspace(self.path)
        if folder:
            self._update(folder / WORKSPACE_FILE, change)

    def pages(self):
        """Every page, parents first. `changed`: its title, text, links or diagrams differ from what was published.
        Raises ValueError when two files map to the same page."""
        known = self._docmost().get("pages", {})
        links = _link_resolver(self.path)
        out = []
        for key, parent, title, guide in self._guides():
            text, diagrams, missing, pending = _prepare_markdown(guide, links) if guide else ("", {}, [], [])
            page = known.get(key, {})
            digest = "sha256:" + hashlib.sha256(("%s\n%s\n%s" % (PAGE_FORMAT, title, text)).encode()).hexdigest()
            out.append({"key": key, "title": title, "url": page.get("url"), "parent": parent,
                        "parent_url": known.get(parent, {}).get("url") if parent else None,
                        "markdown": text, "diagrams": diagrams, "missing_diagrams": missing, "uploads": page.get("uploads", {}),
                        "links_pending": pending, "content_hash": digest, "changed": page.get("content_hash") != digest})
        keys = [p["key"] for p in out]
        duplicates = sorted({k for k in keys if keys.count(k) > 1})
        if duplicates:
            raise ValueError("two files map to the same Docmost page (same first section anchor): %s. Fix the docs "
                             "(validate reports anchor-duplicate) before syncing" % ", ".join(duplicates))
        return out

    def orphans(self):
        """{key: URL} of published pages that have no document any more."""
        planned = {key for key, _, _, _ in self._guides()}
        converted = self.converted_apps()
        return {k: v["url"] for k, v in sorted(self._docmost().get("pages", {}).items())
                if k not in planned and v.get("url") and k.split("/", 1)[0] not in converted}

    def record(self, page, url, uploads, published=True):
        """Remember a page's URL and its uploaded diagrams ({hash: address}); `published` also marks its text as sent."""
        def change(docmost):
            entry = docmost.setdefault("pages", {}).setdefault(page["key"], {})
            entry.update(url=url, uploads=uploads)
            if published:
                entry["content_hash"] = page["content_hash"]
                entry["synced_sha"] = git(self.path, "rev-parse", "HEAD", check=False).strip() or None   # none for the workspace page
                entry["synced_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        self._update(self.file, change)
        self.recorded = True

    def forget(self, key):
        self._update(self.file, lambda docmost: docmost.get("pages", {}).pop(key, None))
        self.recorded = True

    def unfinished_apps(self):
        """Apps whose docs aren't done: their pages aren't published."""
        return sorted(a for a, v in load_json(self.file).get("apps", {}).items() if v.get("stage") != "done")

    def converted_apps(self):
        """Apps whose guides are HTML pages now: their Docmost pages stay as they were published."""
        files = {a: self.path / DOCS_DIR / ".docgen" / "apps" / ("%s.json" % a) for a in load_json(self.file).get("apps", {})} if self.in_git else {}
        return sorted(a for a, file in files.items() if file.exists() and has_pages(load_json(file)))

    def _guides(self):
        if self.in_git:
            converted = self.converted_apps()
            return [page for page in _op_pages(self.path, load_json(self.file)) if page[0].split("/", 1)[0] not in converted]
        guide = self.path / "data-guide.md"
        return [("data-guide", None, "Data Guide", guide)] if guide.is_file() else []

    def _docmost(self):
        return load_json(self.file).get("docmost", {})

    @staticmethod
    def _update(path, change):
        state = load_json(path)     # read again: a workspace file is shared by several sources
        change(state.setdefault("docmost", {}))
        save_json(path, state)


# ---------------------------------------------------------------- main

def main():
    host.print_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("meta", "detect", "drift", "migrate", "readme-plan", "data-guide"):
        p = sub.add_parser(name)
        p.add_argument("--repo", default=".")
    p = sub.add_parser("author")
    p.add_argument("--repo", default=".")
    p.add_argument("file")
    p.add_argument("start", type=int)
    p.add_argument("end", type=int)
    p = sub.add_parser("validate")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--draft", action="store_true", help="an app agent's own check: only the start page and the facts")
    p = sub.add_parser("facts-snapshot")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("facts-diff")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--before", required=True)
    p.add_argument("--only", choices=["dev", "op"])
    p.add_argument("--strict", action="store_true", help="any change fails (use after the humanizer)")
    p = sub.add_parser("readme")
    p.add_argument("--repo", default=".")
    p = sub.add_parser("keep-snapshot")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("keep-restore")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--before", required=True)
    p.add_argument("--final", action="store_true", help="also place blocks whose section doesn't exist any more")
    p = sub.add_parser("humanize-plan")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--scope", help="comma-separated op: section keys (default: all)")
    p.add_argument("--skill", help="humanizer-indonesia folder, or none")
    p = sub.add_parser("facts-set")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--edits", required=True, help="JSON file: [{\"facts_path\": \"config[0].meaning.id\", \"text\": \"…\"}]")
    p = sub.add_parser("briefs")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--flows", help="comma-separated flow ids (default: every flow with a section)")
    p = sub.add_parser("flow-pick")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--flows", required=True, help="comma-separated ids of the flows for the full level")
    p = sub.add_parser("close-error")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("ids", nargs="+", help="ids of `open_errors` in the app state, such as E1")
    p = sub.add_parser("data-assemble")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p = sub.add_parser("pan-check")
    p.add_argument("paths", nargs="+", help="files or folders")
    p = sub.add_parser("pages")
    p.add_argument("--repo", default=".")
    p.add_argument("--app", required=True)
    p.add_argument("--only", help="try one page, e.g. a flow id, before the other pages exist: its links aren't checked")
    p.add_argument("--out", help="where the folders `user` and `dev` go (default: docs/.docgen/.work/pages/<app>, not committed)")
    p = sub.add_parser("assemble")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--refresh-owners", action="store_true", help="take a new owners snapshot (once per run)")
    p = sub.add_parser("usage-spend")
    p.add_argument("--repo", default=".")
    p.add_argument("--since", required=True, help="the run's start time, UTC, e.g. 2026-11-23T04:30:00Z")
    p = sub.add_parser("stamp")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p = sub.add_parser("owners")
    p.add_argument("--repo", default=".")
    p.add_argument("--root", required=True, help="the app's folder, repo-relative ('.' for the repo root)")
    p = sub.add_parser("skill-pin")
    p.add_argument("--repo", default=".")
    p.add_argument("--name", required=True)
    p.add_argument("--dir", required=True)
    args = parser.parse_args()
    handlers = {"meta": cmd_meta, "detect": cmd_detect, "author": cmd_author, "drift": cmd_drift,
                "validate": cmd_validate, "migrate": cmd_migrate, "readme-plan": cmd_readme_plan,
                "facts-snapshot": cmd_facts_snapshot, "facts-diff": cmd_facts_diff, "owners": cmd_owners,
                "keep-snapshot": cmd_keep_snapshot, "keep-restore": cmd_keep_restore, "stamp": cmd_stamp,
                "usage-spend": cmd_usage_spend, "readme": cmd_readme, "humanize-plan": cmd_humanize_plan, "facts-set": cmd_facts_set, "briefs": cmd_briefs, "pages": cmd_pages, "assemble": cmd_assemble,
                "skill-pin": cmd_skill_pin,
                "flow-pick": cmd_flow_pick, "close-error": cmd_close_error, "data-assemble": cmd_data_assemble, "data-guide": cmd_data_guide, "pan-check": cmd_pan_check}
    try:
        handlers[args.cmd](args)
    except (RuntimeError, OSError, KeyError, ValueError) as exc:
        emit({"error": str(exc)}, 2)


if __name__ == "__main__":
    main()
