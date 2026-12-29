#!/usr/bin/env python3
"""Deterministic helpers for the app-docs plugin. Python 3.8+ stdlib only.

Subcommands (all print JSON to stdout):
  meta        HEAD sha, branch, dirty flag (ignoring docs/), date, git user
  detect      candidate app roots in a repo, with language and hints
  author      original author of a line range (oldest commit touching it)
  drift       which documented sections are stale since their commit
  validate    non-LLM checks of one app's docs against conventions.md
  svg-theme   apply the light/dark diagram palette to every .drawio.svg
  migrate     bring existing docs up to the current conventions (idempotent)
  readme-plan what /app-docs:readme needs per app: guides, verified commit vs HEAD, owners, links
  facts-snapshot / facts-diff   facts a rewrite must keep (numbers, names) before vs after
  keep-snapshot / keep-restore  hand-written <!-- app-docs:keep --> blocks survive every rewrite
  humanize-plan  every User Guide paragraph and table string in scope for the humanizer, with hints
  facts-set   apply the humanizer's edits to the facts file's Indonesian text in one call
  briefs      one brief per group of flows for the flow agents
  flow-pick   give every flow its level (full, short, list), with placeholders and sections to match
  data-assemble  merge the data agent's tables into the facts and the User Guide's data-guide section
  data-guide  the workspace's one Data Guide page, merged from every service's data facts
  pan-check   card numbers (PAN) that aren't masked, in any files
  diagrams    lay out, export and check an app's diagrams in one call; PNGs only for flagged ones
  pages       build an app's guides as HTML pages from their drafts (docs/<app>/pages), or try one page
  redraw      switch documented apps from draw.io to archify, from their specs (no model)
  assemble    merge flow agents' fragments into the guides, facts and app state, then render
  readme      rewrite the READMEs from the Dev Guides and facts (no model)
  check-fragment  a flow agent's self-check of its fragment before it finishes
  usage-spend input tokens of a run, from Claude Code's transcripts
  stamp       per-section dirty flag and subtitle, and file contents so drift survives squash merges
  close-error take an open error out of the guides, after a person corrected it
  render      fill the tables and lists in both guides from docs/.docgen/facts/<app>.json
  owners      owners and escalation target for one app (CODEOWNERS, else git history)
  skill-pin   record the version of an outside skill (humanizer, draw.io) and report changes

Exit codes: 0 ok, 1 validation failures found, 2 usage/environment error.
"""
import argparse
import base64
import datetime
import fnmatch
import hashlib
import html
import json
import os
import re
import shutil
import sys
import urllib.parse
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_levels  # noqa: E402
import host  # noqa: E402

TEMPLATE_VERSION = 5
# Light colors used by diagrams-style.md §8 → their dark-palette counterparts (same section, dark column).
DARK_FILL = {
    "#333333": "#B0B0B0", "#DAE8FC": "#1F3A5F", "#E1D5E7": "#3B2A4F", "#FFF2CC": "#4A3F12",
    "#D5E8D4": "#1E4024", "#FFE6CC": "#4A3215", "#B0E3E6": "#0F3D40", "#F5F5F5": "#2B2B2B",
    "#A9DFBF": "#1B4D2E", "#F8CECC": "#5C2323", "#FFF9DB": "#3D3820", "#E8F5E9": "#1B3A24",
    "#FDECEA": "#4A2020", "#FFFFFF": "#1E1E1E", "#1E8449": "#4CAF6E", "#B85450": "#E57373",
    "#000000": "#B0B0B0",
    "#2F2F2F": "#5A5A5A", "#F0E2C8": "#3D3220", "#F2D7E9": "#4A2440", "#E2EFDA": "#263A1C", "#EEF3EE": "#2B332B",
}
DARK_STROKE = {
    "#333333": "#B0B0B0", "#6C8EBF": "#6C9BD2", "#9673A6": "#B39DDB", "#D6B656": "#E0C35A",
    "#82B366": "#7BC47F", "#D79B00": "#F0A040", "#0E8088": "#4FC3C9", "#666666": "#9E9E9E",
    "#1E8449": "#4CAF6E", "#B85450": "#E57373", "#000000": "#B0B0B0",
    "#2F2F2F": "#8A8A8A", "#A0844F": "#C9A86A", "#A65C8C": "#D58BBF", "#548235": "#8FC26A", "#7A8C7A": "#A3B5A3",
}
DARK_TEXT = {"#1A1A1A": "#E8E8E8", "#000000": "#E8E8E8", "#FFFFFF": "#F0F0F0"}
DARK_BACKGROUND = "#1E1E1E"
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
# a long flow drawn by archify has several files: pay.flow.1.archify.svg, pay.flow.2.archify.svg
IMAGE_NAME_RE = re.compile(r"(?P<id>.*?)(?:(?:\.(?P<part>\d+))?\.archify|\.drawio)\.svg$")
MERMAID_BLOCK_RE = re.compile(r"^```mermaid[ \t]*\n(.*?)^```", re.M | re.S)
PRONOUN_RE = re.compile(r"\b(Anda|kamu)\b", re.I)
SLANG_RE = re.compile(r"\b(nggak|ngga|gak|enggak|udah|aja|banget|bikin|kalo|gimana|nyimpen|ngecek|nandain)\b", re.I)
DASH_RE = re.compile(r"[\u2013\u2014]")
# Sections that must carry diagrams, with the minimum count (diagrams.md §1).
DIAGRAM_SECTIONS = {
    "dev": {"structure": 1, "startup": 1, "data-flow": 1},
    "op": {"how-it-works": 2, "data-flow": 1},
}
STORY_LINE_RE = re.compile(r"^\s*(\d+)\.\s")   # story items: "5. …", the number is the arrow number
DEV_ONLY_MARKS = ("**Unverified:**", "**Contradiction:**", "**Security finding:**")
REQUIRED_SECTIONS = {
    "dev": ["overview", "structure", "setup", "startup", "app-flow", "data-flow", "dev-notes", "glossary"],
    "op": ["setup", "how-it-works", "app-flow", "data-flow", "troubleshooting", "log-index", "alerts", "owners", "data-guide", "glossary"],
}
OLDEST_TEMPLATE = 4     # docs written with an older one can't be updated: the app starts again (restart.py)
SECTIONS_SINCE = {"data-guide": 5}      # from template 4 to 5 a `data` job adds this section, without asking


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
    emit({"count": len(apps), "split_all": len(apps) > 10, "candidates": apps})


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

SUBTITLE_START = "> generated at `"
LINK_SHA_RE = re.compile(r"/-/blob/([0-9a-f]{7,40})/")


def _provenance(repo):
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return {"sha": git(repo, "rev-parse", "HEAD").strip(), "branch": "detached" if branch == "HEAD" else branch,
            "date": datetime.date.today().isoformat(), "run_by": git(repo, "config", "user.name", check=False).strip() or "unknown"}


def _subtitle(section):
    return "> generated at `%s` on `%s`, %s, run by %s" % (section["sha"][:7], section["branch"], section["date"], section["run_by"])


def record_sections(repo, app_state, keys, files=None):
    """Record that these sections ("dev:setup") were just written or checked against the code as it is now: commit,
    branch, date and author in the app state and in the section's subtitle, the diagram kind, and the files it depends
    on: what the agent listed (`files` of the section), what the section cites, and `files` ({key: [path]}).
    Links to older lines become plain references to where those lines are now; `link_references` links them again."""
    repo = Path(repo).resolve()
    now, sections = _provenance(repo), app_state.setdefault("sections", {})
    for kind in ("dev", "op"):
        for doc in guide_docs(repo, app_state, kind):
            lines, changed = list(doc.lines), False
            for index in range(len(doc.anchors) - 1, -1, -1):           # from the end: line numbers before it stay right
                start, sid = doc.anchors[index]
                key = "%s:%s" % (kind, sid)
                if key not in keys:
                    continue
                end = doc.anchors[index + 1][0] if index + 1 < len(doc.anchors) else len(lines)
                body = [_unlink_old(line, repo, now["sha"]) if kind == "dev" else line for line in lines[start:end]]
                text = "\n".join(body)
                cited = {m.group(1) for m in CODE_REF_RE.finditer(text) if (repo / m.group(1)).is_file()}
                entry = sections.setdefault(key, {})
                entry.update(now, status=entry.get("status", "active"),
                             files=sorted(set(entry.get("files", [])) | cited | set((files or {}).get(key, []))),
                             diagram=_diagram_program(text))
                for known in ("blobs", "blobs_at", "checked"):
                    entry.pop(known, None)
                heading = next((i for i, line in enumerate(body[1:4], 1) if HEADING_RE.match(line)), None)
                if heading is not None:
                    has = heading + 1 < len(body) and body[heading + 1].startswith(SUBTITLE_START)
                    body[heading + 1:heading + (2 if has else 1)] = [_subtitle(entry)] + ([] if has or not "".join(body[heading + 1:heading + 2]).strip() else [""])
                lines[start:end] = body
                changed = True
            if changed:
                host.write_text(doc.path, "\n".join(lines) + "\n")


def _diagram_program(text):
    return "archify" if ".archify.svg)" in text else "drawio" if ".drawio.svg)" in text else "mermaid" if "```mermaid" in text else "none"


def _unlink_old(line, repo, sha):
    """A link pinned to another commit, as a plain reference to where its lines are now."""
    import code_change

    def plain(match):
        path, start, end, target = match.groups()
        pinned = LINK_SHA_RE.search(target)
        if not pinned or sha.startswith(pinned.group(1)):
            return match.group(0)
        blob = blob_at(repo, pinned.group(1), path)
        old, new = file_text(repo, path, blob) if blob else None, file_text(repo, path, None)
        if old is None or new is None:
            return match.group(0)           # the old link may still work; a new one could show the wrong lines
        if old != new:
            start = code_change.moved_line(old, new, int(start))
            end = max(start, code_change.moved_line(old, new, int(end))) if end else None
        return "`%s:%s%s`" % (path, start, "-%s" % end if end else "")
    return LINKED_REF_RE.sub(plain, line)


def link_references(repo, app_state):
    """Turn every plain code reference in the Dev Guide into a GitLab link to the section's commit."""
    base = web_url(repo)
    if base is None:
        return
    for doc in guide_docs(repo, app_state, "dev"):
        lines = list(doc.lines)
        for i, line in enumerate(lines):
            sha = app_state.get("sections", {}).get("dev:%s" % doc.section_at(i), {}).get("sha") if CODE_REF_RE.search(line) else None
            if sha:
                lines[i] = _link_refs(line, base, sha, Path(repo))
        if lines != doc.lines:
            host.write_text(doc.path, "\n".join(lines) + "\n")


def complete_app_state(repo, app_state, app_id, app, template=None):
    """Fill in what needs no judgement after the app agent: which app this is (`app`: its entry in state.json) and where
    its guides are."""
    folder = Path(repo) / DOCS_DIR / app_id
    app_state.update(app_id=app_id, root=app.get("root", "."), kind=app.get("kind"), fsm=bool(app.get("fsm")))
    app_state["template_version"] = template or app_state.get("template_version") or TEMPLATE_VERSION
    app_state["split"] = (folder / "dev").is_dir()
    app_state["docs"] = {kind: "%s/%s/%s" % (DOCS_DIR, app_id, kind if app_state["split"] else file)
                         for kind, file in (("dev", "dev-guide.md"), ("operator", "operator-guide.md"))}


DIRTY_MARK = " + uncommitted changes"


def _stamp(repo, app_state):
    """Per section: dirty only when one of its own files has uncommitted changes (not when anything in
    the tree does), the subtitle to match, and the blob ids of its files for drift."""
    working = set(changed_paths_outside_docs(repo))
    stamped, subtitle_fixes = 0, {}
    for key, section in app_state.get("sections", {}).items():
        dirty = any(p in working for p in section.get("files", []))
        subtitle_fixes[key] = dirty
        section["dirty"] = dirty
        sha = section.get("sha")
        if not sha or dirty or section.get("blobs_at") == sha:
            continue
        if not git(repo, "cat-file", "-t", sha, check=False).strip():
            continue
        section["blobs"] = _blob_ids(repo, sha, section.get("files", []))
        section["blobs_at"] = sha
        section.pop("checked", None)            # it was about the version before this one
        stamped += 1
    pin_entries(repo, app_state, working)
    for kind, doc_key in (("dev", "dev"), ("op", "operator")):
        for path in _doc_files(Path(repo), app_state.get("docs", {}).get(doc_key, "")):
            doc = Doc(path, Path(repo))
            changed = False
            for line_index, sid in doc.anchors:
                want = subtitle_fixes.get("%s:%s" % (kind, sid))
                if want is None:
                    continue
                for j in range(line_index + 1, min(line_index + 4, len(doc.lines))):
                    line = doc.lines[j]
                    if line.startswith("> generated at `"):
                        new = line.replace(DIRTY_MARK, "") if not want else (
                            line if DIRTY_MARK in line else re.sub(r"(^> generated at `[0-9a-f]+`)", r"\1" + DIRTY_MARK, line))
                        if new != line:
                            doc.lines[j] = new
                            changed = True
                        break
            if changed:
                host.write_text(path, "\n".join(doc.lines) + "\n")
    return stamped


def cmd_stamp(args):
    """The last step of a job: link the code references, mark sections whose files have uncommitted changes, and record
    each section's file contents (git blob ids) at its commit. Drift compares these with HEAD, so a squash merge or
    rebase that drops the commit doesn't make every section look stale."""
    app_state = load_json(args.app_state)
    stamped = _stamp(args.repo, app_state)
    link_references(args.repo, app_state)
    save_json(args.app_state, app_state)
    emit({"stamped": stamped})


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


def _sections_of(docs):
    out = {}
    for doc in docs:
        for _, sid in doc.anchors:
            text = doc.section_text(sid)
            if text is not None:
                out[sid] = text
    return out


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


def _first_column_spans(text):
    """The backtick text in the first cell of each markdown table row (header and rule rows skipped)."""
    spans = []
    for line in text.splitlines():
        cells = line.strip().strip("|").split("|")
        if not line.lstrip().startswith("|") or set(cells[0].strip()) <= set("-: "):
            continue
        found = re.match(r"^\s*`([^`]+)`", cells[0])
        if found:
            spans.append(found.group(1))
    return spans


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


def _diagrams_in(text):
    """(kind, source) for every diagram in a markdown fragment; kind is flowchart, sequence, state or other.
    The parts of a split flow are one diagram."""
    found = []
    for image in IMAGE_RE.findall(text):
        name = Path(image).name
        if IMAGE_NAME_RE.match(name).group("part") not in (None, "1"):
            continue
        kind = "sequence" if ".seq." in name else "flowchart" if ".flow." in name else "state" if ".state." in name else "other"
        found.append((kind, image))
    for body in MERMAID_BLOCK_RE.findall(text):
        first = next((l.strip() for l in body.splitlines() if l.strip()), "")
        kind = ("sequence" if first.startswith("sequenceDiagram") else "flowchart" if first.startswith(("flowchart", "graph"))
                else "state" if first.startswith("stateDiagram") else "other")
        found.append((kind, body))
    return found


def _drawio_xml(svg_text):
    """Diagram XML embedded in a .drawio.svg (pages joined), and the page count; (None, 0) if not editable."""
    match = re.search(r'\scontent="([^"]*)"', svg_text)
    if not match:
        return None, 0
    pages = re.findall(r"<diagram\b[^>]*>(.*?)</diagram>", html.unescape(match.group(1)), re.S)
    xml = []
    for inner in (p.strip() for p in pages):
        if inner.startswith("<"):
            xml.append(inner)
            continue
        try:  # draw.io's compressed form: base64 of raw deflate of URL-encoded XML
            xml.append(urllib.parse.unquote(zlib.decompress(base64.b64decode(inner), -15).decode("utf-8")))
        except (ValueError, zlib.error, UnicodeDecodeError):
            xml.append("")
    return "\n".join(xml), len(pages)


def _drawio_problems(path):
    """(failures, warnings) for one .drawio.svg against diagrams.md §2, §8, §9."""
    xml, pages = _drawio_xml(_read(path, 20_000_000))
    if xml is None:
        return [("diagram-not-editable", "no embedded draw.io XML (export with -e)")], []
    failures, warnings = [], []
    if pages > 1:
        failures.append(("diagram-multi-page", "%d pages; only the first renders — split into files" % pages))
    fills = {c.upper() for c in re.findall(r"fillColor=(#[0-9A-Fa-f]{6})", xml)} - {"#FFFFFF"}
    if len(fills) < 2:
        failures.append(("diagram-no-color", "fewer than 2 fill colors"))
    if not re.search(r'value="[^"]*legend', xml, re.I):
        failures.append(("diagram-no-legend", "no Legend box"))
    if 'id="docgen-theme"' not in _read(path, 20_000_000):
        warnings.append("diagram theme not applied yet (docs_tool.py svg-theme)")
    return failures, warnings



def _searchable_text(path):
    """Everything a diagram file says, for the card number check."""
    text = _read(path, 20_000_000)
    if path.name.endswith(".archify.svg"):
        return re.sub(r"(?<=\d)\.\d+", "", text)       # coordinates such as 311.6666666666667 look like card numbers
    return text + "\n" + (_drawio_xml(text)[0] or "") if path.name.endswith(".drawio.svg") else text


def missing_parts(text, diagrams_dir):
    """Files of a split flow that the text doesn't show, although it shows another part of the same flow."""
    shown = {Path(image).name for image in IMAGE_RE.findall(text)}
    split = {m.group("id") for m in map(IMAGE_NAME_RE.match, shown) if m.group("part")}
    drawn = [(path.name, IMAGE_NAME_RE.match(path.name)) for path in sorted(Path(diagrams_dir).glob("*.archify.svg"))]
    return [name for name, m in drawn if m.group("part") and m.group("id") in split and name not in shown]


def flow_section_problems(text, prefix, flow):
    """Diagram and story rules for one flow's section (diagrams-flow.md §4–5). A sequence diagram and its
    story are required only for full flows that call another system. A short section has no diagram."""
    sid = "app-flow/%s" % flow["id"]
    if flow_levels.level(flow) == "short":
        return [] if prefix != "dev" or CODE_REF_RE.search(text) else [("flow-code-missing", "section '%s' has no file:line reference" % sid)]
    kinds = {kind for kind, _ in _diagrams_in(text)}
    needed = {"flowchart", "sequence"} if flow_levels.calls_another_system(flow) else {"flowchart"}
    missing = needed - kinds
    if missing:
        return [("diagram-missing", "section '%s' has no %s" % (sid, " or ".join(sorted(missing))))]
    if prefix != "dev" or "sequence" not in kinds:
        return []
    # every arrow line of the story carries its code reference inline (diagrams-flow.md §5)
    seq_at = max(text.rfind(".seq."), text.rfind("sequenceDiagram"))
    arrow_lines = [l for l in text[seq_at:].splitlines() if STORY_LINE_RE.match(l)]
    bare = [STORY_LINE_RE.match(l).group(1) for l in arrow_lines if not CODE_REF_RE.search(l)]
    if not arrow_lines:
        return [("story-missing", "section '%s': no numbered arrow items under the sequence diagram" % sid)]
    if bare:
        return [("story-code-missing", "section '%s': arrow lines without an inline file:line reference: %s" % (sid, " ".join(bare)))]
    return []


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
    """Unmasked card numbers in the given files, diagrams included."""
    found = []
    for name in args.paths:
        path = Path(name)
        for file in (sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]):
            for i, line in enumerate(_searchable_text(file).splitlines(), start=1):
                found += [{"file": str(file), "line": i, "pan": pan[:6] + "…"} for pan in find_pans(line)]
    emit({"ok": not found, "found": found}, 1 if found else 0)


def cmd_check_fragment(args):
    """A flow agent's self-check before it finishes: its fragment against the rules validate will apply
    after assembly (diagrams, stories, code references in range, no code in the User Guide)."""
    repo = Path(args.repo).resolve()
    frag = Path(args.fragment_dir)
    if not frag.is_absolute():
        frag = repo / frag
    app_state = load_json(args.app_state)
    flow = next((f for f in app_state.get("flows", []) if f["id"] == frag.name), {"id": frag.name})
    part = load_json(frag / "state.json") if (frag / "state.json").exists() else {}
    flow = dict(flow, **part.get("flow", {}))
    files = FileAtCommit(repo)
    problems = []
    similar = flow_levels.similar(flow, app_state.get("flows", []))
    details = load_json(frag / "facts.json").get("flow_details", {}).get(frag.name, {}) if (frag / "facts.json").exists() else {}
    told = {s.get("flow") for s in details.get("similar", []) if all((s.get("difference") or {}).get(lang) for lang in ("en", "id"))}
    if (frag / "dev.md").exists():
        for other in (s for s in similar if s["id"] not in told):
            problems.append({"file": "facts.json", "rule": "similar-missing", "message": "flow_details.%s.similar has no difference (en, id) for `%s`" % (frag.name, other["id"])})
    for kind in ("dev", "op"):
        path = frag / ("%s.md" % kind)
        if not path.exists():
            problems.append({"file": path.name, "rule": "fragment-missing", "message": "no %s.md" % kind})
            continue
        text = path.read_text(encoding="utf-8")
        for rule, message in flow_section_problems(text, kind, flow):
            problems.append({"file": path.name, "rule": rule, "message": message})
        for i, line in enumerate(text.splitlines(), start=1):
            for m in CODE_REF_RE.finditer(line):
                if not _is_code_ref(m.group(1), m.group(2), repo):
                    continue
                if kind == "op":
                    problems.append({"file": path.name, "line": i, "rule": "code-ref-in-user-guide", "message": m.group(0)})
                    continue
                start = int(m.group(3)); end = int(m.group(4) or start)
                count = files.line_count(None, m.group(1))
                if count is None:
                    problems.append({"file": path.name, "line": i, "rule": "code-ref-file", "message": "%s not found" % m.group(1)})
                elif end > count or end < start:
                    problems.append({"file": path.name, "line": i, "rule": "code-ref-lines", "message": "%s: file has %d lines" % (m.group(0), count)})
        for image in IMAGE_RE.findall(text):
            target = repo / DOCS_DIR / app_state.get("app_id", "") / image
            if not image.startswith("http") and not target.exists():
                problems.append({"file": path.name, "rule": "image-missing", "message": image})
        for name in missing_parts(text, repo / DOCS_DIR / app_state.get("app_id", "") / "diagrams"):
            problems.append({"file": path.name, "rule": "diagram-part-missing", "message": "%s isn't shown: a split flow needs all its parts" % name})
    emit({"ok": not problems, "problems": problems}, 1 if problems else 0)


# what a script or another agent adds after the app agent (validate --draft)
LATER = {"subtitle", "code-ref-not-linked", "flow-not-assembled", "flow-section-missing"}


def cmd_validate(args):
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    sections = app_state.get("sections", {})
    files = FileAtCommit(repo)
    failures, warnings = [], []
    checked_images = set()

    def fail(doc, line, rule, message):
        if not (args.draft and (rule in LATER or DATA_SECTION in message)):
            failures.append({"doc": doc, "line": line, "rule": rule, "message": message})

    docs = {kind: [Doc(p, repo) for p in _doc_files(repo, app_state.get("docs", {}).get(kind, ""))]
            for kind in ("dev", "operator")}
    env_secrets = _secret_values_from_env_files(repo)
    state_file = repo / DOCS_DIR / ".docgen" / "state.json"
    repo_template = app_template(app_state, load_json(state_file) if state_file.exists() else {})
    base_url = web_url(repo)
    if base_url is None:
        warnings.append("no 'origin' remote: code references can't be checked as GitLab permalinks")

    for kind, doc_list in docs.items():
        prefix = "dev" if kind == "dev" else "op"
        if not doc_list:
            fail(app_state.get("docs", {}).get(kind, "?"), 0, "doc-missing", "%s doc not found" % kind)
            continue
        all_ids = {sid for d in doc_list for _, sid in d.anchors}
        anchor_list = [sid for d in doc_list for _, sid in d.anchors]
        for dup in sorted({x for x in anchor_list if anchor_list.count(x) > 1}):
            fail(doc_list[0].rel, 0, "anchor-duplicate", "section '%s' appears %d times" % (dup, anchor_list.count(dup)))
        required_ids = [sid for sid in REQUIRED_SECTIONS[prefix] if SECTIONS_SINCE.get(sid, 0) <= repo_template]
        required_ids += ["state-machine"] if app_state.get("fsm") and app_state.get("state_machines") else []
        for required in required_ids:
            if required not in all_ids:
                fail(doc_list[0].rel, 0, "section-missing", "required section '%s' has no anchor" % required)
        full_text = "\n".join("\n".join(d.lines) for d in doc_list)
        for leftover in re.findall(r'<!--\s*docgen:flow id="([^"]+)"', full_text):
            fail(doc_list[0].rel, 0, "flow-not-assembled", "flow '%s' placeholder left: its fragment was never assembled" % leftover)

        for flow in app_state.get("flows", []):
            if flow.get("label") and flow["label"] not in full_text:
                fail(doc_list[0].rel, 0, "flow-missing", "flow '%s' (%s) not mentioned" % (flow["id"], flow["label"]))
            if flow_levels.has_section(flow) and flow.get("status", "active") == "active":
                sid = "app-flow/%s" % flow["id"]
                text = next((d.section_text(sid) for d in doc_list if d.section_text(sid) is not None), None)
                if text is None:
                    fail(doc_list[0].rel, 0, "flow-section-missing", "%s flow '%s' has no section" % (flow_levels.level(flow), flow["id"]))
                    continue
                for rule, message in flow_section_problems(text, prefix, flow):
                    fail(doc_list[0].rel, 0, rule, message)

        for machine in app_state.get("state_machines", []) if app_state.get("fsm") else []:
            sid = "state-machine/%s" % machine.get("id")
            text = next((d.section_text(sid) for d in doc_list if d.section_text(sid) is not None), None)
            if text is None:
                fail(doc_list[0].rel, 0, "fsm-section-missing", "state machine '%s' has no section" % machine.get("id"))
                continue
            if "state" not in {kind for kind, _ in _diagrams_in(text)}:
                fail(doc_list[0].rel, 0, "diagram-missing", "section '%s' has no state diagram" % sid)
            if prefix == "dev" and any(st.get("inferred") for st in machine.get("states", [])) and "**Unverified:**" not in text:
                fail(doc_list[0].rel, 0, "fsm-unverified", "'%s' has inferred state names but no Unverified mark" % sid)

        for sid, minimum in DIAGRAM_SECTIONS[prefix].items():
            text = next((d.section_text(sid) for d in doc_list if d.section_text(sid) is not None), None)
            if text is not None and len(_diagrams_in(text)) < minimum:
                fail(doc_list[0].rel, 0, "diagram-missing", "section '%s' needs %d diagram(s)" % (sid, minimum))

        for doc in doc_list:
            text = "\n".join(doc.lines)
            for name in missing_parts(text, repo / DOCS_DIR / app_state.get("app_id", "") / "diagrams"):
                fail(doc.rel, 0, "diagram-part-missing", "%s isn't shown: a split flow needs all its parts" % name)
            for block in MERMAID_BLOCK_RE.finditer(text):
                first = block.group(1).lstrip().split("\n", 1)[0]
                if first.startswith(("flowchart", "graph")) and "classDef" not in block.group(1):
                    fail(doc.rel, text.count("\n", 0, block.start()) + 1, "diagram-no-color", "Mermaid flowchart without classDef colors")
            for line_index, sid in doc.anchors:
                rest = [l for l in doc.lines[line_index + 1:line_index + 4] if l.strip()]
                if not rest or not HEADING_RE.match(rest[0]):
                    fail(doc.rel, line_index + 1, "anchor-heading", "anchor '%s' not followed by a ## heading" % sid)
                elif len(rest) < 2 or not SUBTITLE_RE.match(rest[1].strip()):
                    fail(doc.rel, line_index + 1, "subtitle", "section '%s' has no valid provenance subtitle" % sid)
            for i, line in enumerate(doc.lines, start=1):
                ranges = []
                for image in IMAGE_RE.findall(line):
                    target = (doc.path.parent / image).resolve()
                    if not target.is_file():
                        fail(doc.rel, i, "diagram-file", "diagram file not found: %s" % image)
                    elif target not in checked_images:
                        checked_images.add(target)
                        problems, notes = _drawio_problems(target) if image.endswith(".drawio.svg") else ([], [])  # archify checks its own
                        for rule, message in problems:
                            fail(doc.rel, i, rule, "%s: %s" % (image, message))
                        for pan in find_pans(_searchable_text(target)):
                            fail(doc.rel, i, "pan-unmasked", "%s: card number %s… not masked (first 6 and last 4 only)" % (image, pan[:6]))
                        warnings.extend("%s: %s" % (image, note) for note in notes)
                if kind == "operator" and not ANCHOR_RE.match(line.strip()) and not line.startswith(">"):
                    warnings += ["%s:%d %s" % (doc.rel, i, problem) for problem in voice_problems(line)]
                for match in CODE_REF_RE.finditer(line):
                    path, ext, start, end = match.group(1), match.group(2), int(match.group(3)), match.group(4)
                    if not _is_code_ref(path, ext, repo):
                        continue
                    if kind == "operator":
                        fail(doc.rel, i, "operator-code-ref", "operator guide must not cite file:line (%s)" % match.group(0))
                        continue
                    end = int(end) if end else start
                    section = sections.get("dev:%s" % doc.section_at(i - 1), {})
                    sha = None if section.get("dirty") else (section.get("sha") or "HEAD")
                    linked = next((m for m in LINKED_REF_RE.finditer(line) if m.start() <= match.start() < m.end()), None)
                    if base_url and linked is None:
                        fail(doc.rel, i, "code-ref-not-linked", "%s is not a GitLab permalink (conventions §5)" % match.group(0))
                    elif linked is not None and section.get("sha"):
                        expected = permalink(base_url or "", section["sha"], path, start, end if match.group(4) else None)
                        if base_url and linked.group(4) != expected:
                            warnings.append("%s:%d link for %s doesn't point at the section's commit (%s)" % (doc.rel, i, match.group(0), section["sha"][:7]))
                    count = files.line_count(sha, path)
                    where = "working tree" if sha is None else sha[:7]
                    if count is None:
                        fail(doc.rel, i, "code-ref-file", "%s not found at %s" % (path, where))
                    elif start < 1 or end < start or end > count:
                        fail(doc.rel, i, "code-ref-lines", "%s:%d-%d outside file (%d lines at %s)" % (path, start, end, count, where))
                    else:
                        ranges.append("\n".join((files.lines(sha, path) or [])[start - 1:end]))
                if kind == "dev" and ranges:
                    # a sentence that names functions should cite lines that contain at least one of them
                    symbols = []
                    for span in re.findall(r"`([^`\n]+)`", LINKED_REF_RE.sub("", line)):
                        m = SYMBOL_RE.match(span.strip())
                        if m and ("." in m.group(1) or "(" in span or re.search(r"[a-z][A-Z]", m.group(1))):
                            symbols.append(m.group(1).split(".")[-1])
                    if symbols and not any(sym in rng for sym in symbols for rng in ranges):
                        warnings.append("%s:%d none of %s appears in the cited lines" % (doc.rel, i, ", ".join("`%s`" % x for x in symbols[:3])))
                if kind == "operator" and any(mark in line for mark in DEV_ONLY_MARKS):
                    fail(doc.rel, i, "operator-mark", "dev-only mark in operator guide")
                for rule, message in leaks(line, env_secrets):
                    fail(doc.rel, i, rule, message)

    for machine in app_state.get("state_machines", []) if app_state.get("fsm") else []:
        values = {str(st.get("value")) for st in machine.get("states", [])}
        transitions = machine.get("transitions", [])
        if len(values) < 3 or len(transitions) < 3:
            fail(args.app_state, 0, "fsm-threshold", "'%s' has %d states / %d transitions (needs 3 / 3)" % (machine.get("id"), len(values), len(transitions)))
        for t in transitions:
            if str(t.get("from")) not in values or str(t.get("to")) not in values:
                fail(args.app_state, 0, "fsm-transition", "'%s' transition %s → %s uses an unknown state" % (machine.get("id"), t.get("from"), t.get("to")))

    # rendered tables and lists (template 4): present, and identical to what the facts file renders
    if repo_template >= 4:
        import docs_render
        rendered = docs_render.render_app(repo, app_state, check=True)
        for item in rendered["changed"]:
            fail(item.split(":")[0], 0, "render-stale", "%s differs from the facts file: run docs_tool.py render (don't edit rendered blocks by hand)" % item)
        for item in rendered["missing_blocks"]:
            fail(args.app_state, 0, "render-missing", "rendered block missing: %s" % item)
        warnings.extend("unknown rendered block %s" % b for b in rendered["unknown_blocks"])

    facts_file = repo / DOCS_DIR / ".docgen" / "facts" / ("%s.json" % app_state.get("app_id", ""))
    if facts_file.exists():
        facts_rel = facts_file.relative_to(repo).as_posix()
        for i, line in enumerate(_read(facts_file, 20_000_000).splitlines(), start=1):
            for pan in find_pans(line):
                fail(facts_rel, i, "pan-unmasked", "card number %s… not masked (first 6 and last 4 only)" % pan[:6])
        for rule, message in data_problems(repo, app_state, load_json(facts_file)):
            fail(facts_rel, 0, rule, message)

    # log messages and metric names in the User Guide must exist in the app's code (an operator greps for them)
    op_secs = _sections_of(docs["operator"])
    corpus = None
    for sid, rule, fatal in (("log-index", "log-message-unknown", True), ("alerts", "metric-unknown", False)):
        if sid not in op_secs:
            continue
        if corpus is None:
            corpus = _code_corpus(repo / app_state.get("root", "."))
        for cell in _first_column_spans(op_secs[sid]):
            fragments = [f.strip() for f in re.split(r"<[^>]*>", cell) if len(f.strip()) >= 4]
            missing = [f for f in fragments if f not in corpus]
            if fragments and missing:
                message = "'%s' lists `%s`, but `%s` isn't in the app's code" % (sid, cell, missing[0])
                if fatal:
                    fail(docs["operator"][0].rel, 0, rule, message)
                else:
                    warnings.append(message + " (fine if the name is built at runtime)")

    if base_url:
        unpushed = sorted({sec["sha"] for key, sec in sections.items() if key.startswith("dev:") and sec.get("sha")
                           and not is_pushed(repo, sec["sha"])})
        for sha in unpushed:
            warnings.append("commit %s isn't on any remote branch: its code links 404 until it is pushed" % sha[:7])

    # the same section in both guides must not disagree on numbers, keys or status codes
    # A User Guide fact must exist somewhere in the Dev Guide or the facts file, not necessarily in the
    # same section (the guides arrange things differently). One warning per section, with a count.
    dev_sections, op_sections = _sections_of(docs["dev"]), _sections_of(docs["operator"])
    op_sections.pop("data-guide", None)    # operator-only by design: SQL and table facts have no Dev Guide twin
    known = set()
    for text in dev_sections.values():
        known |= section_facts(text)
    if facts_file.exists():
        raw = facts_file.read_text(encoding="utf-8")
        known |= section_facts(raw)
        known |= set(re.findall(r'"(?:key|name|message|symptom)":\s*"([^"]+)"', raw))
    for sid in sorted(op_sections):
        odd = sorted(f for f in section_facts(op_sections[sid])
                     if (FACT_UNIT_RE.fullmatch(f) or FACT_KEY_RE.match(f) or STATUS_RE.match(f.lstrip("#")))
                     and f not in known and f.lstrip("#") not in {k.lstrip("#") for k in known})
        if odd:
            warnings.append("fact-mismatch in '%s': %d fact(s) only in the User Guide: %s" % (sid, len(odd), ", ".join("`%s`" % f for f in odd[:5])))

    ids = [f["id"] for f in app_state.get("flows", [])]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        fail(args.app_state, 0, "flow-id-duplicate", "duplicate flow ids: %s" % ", ".join(duplicates))
    if not app_state.get("flows"):
        warnings.append("no flows recorded in app state")

    payload = {"ok": not failures, "failures": failures, "warnings": warnings,
               "stats": {"flows": len(ids), "levels": flow_levels.counts(app_state.get("flows", [])),
                         "sections": len(sections)}}
    emit(payload, 0 if not failures else 1)


# ---------------------------------------------------------------- facts

def _app_sections(repo, app_state):
    return {kind: _sections_of(guide_docs(repo, app_state, kind)) for kind in ("dev", "op")}


def cmd_facts_snapshot(args):
    repo = Path(args.repo).resolve()
    sections = _app_sections(repo, load_json(args.app_state))
    snap = {kind: {sid: sorted(section_facts(text)) for sid, text in secs.items()} for kind, secs in sections.items()}
    save_json(args.out, snap)
    emit({"ok": True, "sections": sum(len(v) for v in snap.values())})


def cmd_facts_diff(args):
    """Facts lost or introduced since a snapshot. With --strict (after the humanizer) any change fails."""
    repo = Path(args.repo).resolve()
    before = load_json(args.before)
    now = _app_sections(repo, load_json(args.app_state))
    changes = []
    for kind in ("dev", "op"):
        if args.only and kind != args.only:
            continue
        for sid, old in before.get(kind, {}).items():
            new = section_facts(now[kind].get(sid, ""))
            lost, added = sorted(set(old) - new), sorted(new - set(old))
            if lost or added:
                changes.append({"doc": kind, "section": sid, "lost": lost, "added": added})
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


def keep_blocks(repo, app_state):
    """Every hand-written block of an app's guides: {"dev" or "op": {section id: [text]}}."""
    found = {}
    for kind in ("dev", "op"):
        for doc in guide_docs(repo, app_state, kind):
            for start, end in _keep_blocks(doc.lines):
                found.setdefault(kind, {}).setdefault(doc.section_at(start) or "", []).append("\n".join(doc.lines[start:end + 1]))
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
                missing = [b for b in blocks if b not in text]
                if missing:
                    pos = next((i for i, (line_index, s_id) in enumerate(doc.anchors) if s_id == sid), None)
                    end = doc.anchors[pos + 1][0] if pos is not None and pos + 1 < len(doc.anchors) else len(doc.lines)
                    lines = doc.lines[:end] + [""] + "\n\n".join(missing).split("\n") + [""] + doc.lines[end:]
                    host.write_text(doc.path, "\n".join(lines) + "\n")
                    restored += ["%s:%s" % (kind, sid)] * len(missing)
                break
    homeless = _place_homeless(repo, app_state, snap) if args.final else []
    emit({"restored": restored, "moved": homeless})


HOMELESS = {"dev": ("dev-notes", "From the earlier section `%s`:"), "op": ("troubleshooting", "Catatan dari bagian lama `%s`:")}


def _place_homeless(repo, app_state, snap):
    """Keep blocks whose section doesn't exist any more: at the end of the section around it, else of the notes
    (Dev Guide) or troubleshooting (User Guide), with the old section's name above. Returns those section keys."""
    moved = []
    for kind, blocks_of in snap.items():
        notes, lead = HOMELESS[kind]
        for sid, blocks in blocks_of.items():
            docs = guide_docs(repo, app_state, kind)
            text = "\n".join("\n".join(d.lines) for d in docs)
            lost = [b for b in blocks if b not in text]
            if not lost or not docs:
                continue
            place = next(((d, i) for want in (sid.rsplit("/", 1)[0], notes) for d in docs for i, (_, s) in enumerate(d.anchors) if s == want), None)
            doc, at = place or (docs[-1], len(docs[-1].anchors) - 1)
            end = doc.anchors[at + 1][0] if at + 1 < len(doc.anchors) else len(doc.lines)
            lines = doc.lines[:end] + ["", lead % sid, ""] + "\n\n".join(lost).split("\n") + [""] + doc.lines[end:]
            host.write_text(doc.path, "\n".join(lines) + "\n")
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
PROSE_SKIP_RE = re.compile(r"^(#|>|<!--|!\[|\||```)")


def _prose_paragraphs(doc, section_ids):
    """Prose paragraphs (list items count as one each) in the given sections, skipping headings,
    subtitles, marks, tables, code, images and rendered blocks: those must not change."""
    out, current, in_fence, in_render = [], [], False, False
    section_ids = set(section_ids) if section_ids else None

    def close(end):
        if current:
            # text is the paragraph exactly as in the file, so the humanizer can Edit it in place
            start, text = current[0][0], "\n".join(t for _, t in current)
            sid = doc.section_at(start)
            if section_ids is None or sid in section_ids:
                out.append({"doc": doc.rel, "section": sid, "start": start + 1, "end": end, "text": text})
            current.clear()

    for i, line in enumerate(doc.lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            close(i)
            continue
        if docs_render_marker(stripped) == "start" or KEEP_START_RE.match(stripped):
            in_render = True
        if in_fence or in_render or not stripped or PROSE_SKIP_RE.match(stripped):
            close(i)
            if docs_render_marker(stripped) == "end" or KEEP_END_RE.match(stripped):
                in_render = False
            continue
        if re.match(r"^(\d+\.|[-*])\s", stripped) or re.match(r"^\*\*[A-Z]\.", stripped):
            close(i)
        current.append((i, line))
    close(len(doc.lines))
    return out


def docs_render_marker(stripped):
    if re.match(r'^<!--\s*docgen:render\s', stripped):
        return "start"
    if re.match(r"^<!--\s*/docgen:render\s*-->", stripped):
        return "end"
    return None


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
    """Everything the humanizer should polish in the User Guide sections in scope (default: all):
    every prose paragraph, and the Indonesian facts text its tables and lists are rendered from.
    Each paragraph lists the AI tells found in it, as hints. Keep blocks and `manual` facts are
    people's text and never included."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    target = app_state.get("docs", {}).get("operator", "")
    scope = [s.split(":", 1)[1] for s in args.scope.split(",")] if args.scope else None
    facts = docs_render.load_facts(repo, app_state.get("app_id", ""))
    paragraphs, strings, seen = [], [], set()
    for path in _doc_files(repo, target):
        doc = Doc(path, repo)
        for para in _prose_paragraphs(doc, scope):
            prose = re.sub(r"`[^`]*`", "", " ".join(para["text"].split()))
            hints = [name for name, rx in TELL_RES if rx.search(prose)]
            hints += ["pronoun"] if PRONOUN_RE.search(prose) else []
            hints += ["slang"] if SLANG_RE.search(prose) else []
            hints += ["dash"] if DASH_RE.search(prose) else []
            paragraphs.append(dict(para, hints=hints))
        for i, line in enumerate(doc.lines):
            m = re.match(r'^<!--\s*docgen:render\s+id="([^"]+)"', line.strip())
            if m and (scope is None or doc.section_at(i) in scope):
                for fpath, text in _table_strings(facts, m.group(1)):
                    if fpath not in seen:
                        seen.add(fpath)
                        strings.append({"facts_path": fpath, "text": text, "block": m.group(1)})
    guide_notes = []
    metrik = Path(args.skill).expanduser() / "scripts" / "metrik.py" if args.skill and args.skill != "none" else None
    if metrik is not None and metrik.is_file():
        # sentence-length statistics only mean something for a whole guide: one note each, for the report
        for path in _doc_files(repo, target):
            proc = host.run([sys.executable, str(metrik), str(path), "--preset", "semiformal"], timeout=120)
            guide_notes += ["%s: %s" % (Path(path).name, l.strip()) for l in proc.stdout.splitlines()
                            if proc.returncode == 0 and "PERIKSA" in l]
    plan = _work(repo, "humanize-%s-plan.json" % app_state.get("app_id", "app"))
    save_json(plan, {"paragraphs": paragraphs, "facts_strings": strings, "guide_notes": guide_notes})
    emit({"plan": plan.relative_to(repo).as_posix(), "paragraphs": len(paragraphs), "facts_strings": len(strings),
          "with_hints": sum(1 for p in paragraphs if p["hints"]), "guide_notes": guide_notes})


# ---------------------------------------------------------------- per-flow work: briefs, diagrams, assemble

def _work(repo, *parts):
    return Path(repo) / DOCS_DIR / ".docgen" / ".work" / Path(*parts)


def _specs(repo, app_id):
    """The specs that an app's diagrams are drawn from: committed, so any computer can change one box of a diagram."""
    return Path(repo) / DOCS_DIR / ".docgen" / "specs" / app_id


def _flow_numbering(app_state):
    """Heading numbers and split-mode file names for the flows that have a section, in index order."""
    out, n = {}, 0
    for flow in app_state.get("flows", []):
        # removed flows keep their section (with a Removed mark), so they keep their number too
        if flow_levels.has_section(flow):
            n += 1
            out[flow["id"]] = {"dev": "5.%d" % n, "op": "3.%d" % n,
                               "file": "05-app-flow/%02d-%s.md" % (n, flow["id"]), "op_file": "03-app-flow/%02d-%s.md" % (n, flow["id"])}
    return out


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


def cmd_briefs(args):
    """One brief per flow group (the app agent groups flows that share most of their code), so one agent
    reads a shared core once. A flow's brief also holds the similar flows its section covers. Derived from the app state and facts; the orchestrator never writes them."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    app_id = app_state["app_id"]
    numbering = _flow_numbering(app_state)
    wanted = set(args.flows.split(",")) if args.flows else set(numbering)
    facts = docs_render.load_facts(repo, app_id)
    terms = sorted(g.get("term", "") for g in facts.get("glossary", []))
    owned = {sub: f["id"] for f in app_state.get("flows", []) for sub in f.get("subflows_owned", [])}
    out_dir = _work(repo, "briefs", app_id)
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = {}
    for flow in app_state.get("flows", []):
        if flow["id"] in wanted and flow["id"] in numbering and flow.get("status", "active") == "active":
            groups.setdefault(flow.get("group") or "all", []).append(flow)
    index = _code_index(repo)
    written = []
    for group, flows in groups.items():
        brief = {"app_id": app_id, "group": group, "split": bool(app_state.get("split")), "terms": terms,
                 "spec_dir": _specs(repo, app_id).relative_to(repo).as_posix(),
                 "flows": [{"flow": f, "level": flow_levels.level(f), "numbers": numbering[f["id"]],
                            "written": {kind: section_place(guide_docs(repo, app_state, kind), "app-flow/%s" % f["id"])[0] for kind in ("dev", "op")},
                            "code": code_of(repo, index, app_state, f),
                            "similar": [{"flow": s["id"], "label": s.get("label"), "code": code_of(repo, index, app_state, s)}
                                        for s in flow_levels.similar(f, app_state["flows"])],
                            "subflows_owned": f.get("subflows_owned", []),
                            "subflows_used": {sub: owned.get(sub) for sub in f.get("subflows_used", [])},
                            "fragment_dir": _work(repo, "fragments", app_id, f["id"]).relative_to(repo).as_posix(),
                            "existing": {kind: "%s:app-flow/%s" % (kind, f["id"]) in app_state.get("sections", {}) for kind in ("dev", "op")}}
                           for f in flows]}
        path = out_dir / ("%s.json" % group)
        save_json(path, brief)
        written.append({"brief": path.relative_to(repo).as_posix(), "flows": [f["id"] for f in flows],
                        "short_only": all(flow_levels.level(f) == "short" for f in flows)})
    emit({"briefs": written})


def _draw_with_archify(repo, app_id, names):
    """One result per diagram, like the draw.io results of cmd_diagrams, with `images`: the SVG files to show, in order."""
    import archify
    specs, results = {}, []
    for path in sorted(_specs(repo, app_id).glob("*.json")):
        try:
            specs[path.stem] = load_json(path)
        except ValueError as error:
            if path.stem in names:
                results.append({"name": path.stem, "ok": False, "problems": ["not valid JSON: %s" % error]})
    names = [name for name in names if name in specs]
    try:
        drawn = archify.draw(names, specs, repo / DOCS_DIR / app_id / "diagrams", _work(repo, "archify", app_id))
    except archify.ArchifyMissing as error:
        return results + [{"name": name, "ok": False, "problems": ["%s: run setup_check.py archify" % error]} for name in names]
    return results + [{"name": name, "ok": not diagram["problems"], "problems": diagram["problems"],
                       "images": [image.relative_to(repo).as_posix() for image in diagram["images"]]} for name, diagram in drawn.items()]


def cmd_pages(args):
    import archify
    import guide_pages
    repo = Path(args.repo).resolve()
    guides = [guide for guide in guide_pages.GUIDES if guide_pages.folder(repo, args.app, guide).is_dir()]
    if not guides:
        raise ValueError("%s has no page drafts: %s doesn't exist" % (args.app, guide_pages.folder(repo, args.app, "user").parent.as_posix()))
    out = Path(args.out).resolve() if args.out else _work(repo, "pages", args.app, *(["preview"] if args.only else []))
    try:
        problems = {guide: guide_pages.build(repo, args.app, guide, out / guide, args.only) for guide in guides}
    except archify.ArchifyMissing as error:
        raise RuntimeError("%s: run setup_check.py archify" % error)
    wrong = {"%s/%s" % (guide, page): found for guide, pages in problems.items() for page, found in pages.items() if found}
    built = [out / guide / ("%s.html" % (args.only or "index")) for guide, pages in problems.items() if not any(pages.values())]
    without = {} if args.only else {guide: guide_pages.flows_without_page(repo, args.app, guide) for guide in guides}
    emit({"open": [page.as_posix() for page in built], "problems": wrong,
          "flows_without_page": {guide: flows for guide, flows in without.items() if flows}}, 1 if wrong else 0)


def cmd_diagrams(args):
    """Lay out, export and check every diagram spec of an app (or those starting with --only) in one call.
    Exports a PNG only for flagged draw.io diagrams, so an agent looks at those and nothing else."""
    repo = Path(args.repo).resolve()
    specs = sorted(_specs(repo, args.app).glob("*.json"))
    if args.only:
        prefixes = tuple(args.only.split(","))
        specs = [p for p in specs if p.stem.startswith(prefixes)]
    if args.mode == "archify":
        results = _draw_with_archify(repo, args.app, [p.stem for p in specs])
        emit({"diagrams": len(results), "flagged": [r for r in results if not r["ok"]],
              "exported": sum(1 for r in results if r.get("images")),
              "split": {r["name"]: r["images"] for r in results if len(r.get("images", [])) > 1},
              "interactive": _work(repo, "archify", args.app).relative_to(repo).as_posix()})
        return
    layout = Path(__file__).resolve().parent / "diagram_layout.py"
    drawio = args.drawio or host.find_drawio()
    if drawio and not (shutil.which(drawio) or Path(drawio).is_file()):
        drawio = None
    out_dir = repo / DOCS_DIR / args.app / "diagrams"
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for spec in specs:
        name = spec.stem                       # create-payment.flow → create-payment.flow.drawio.svg
        source = _work(repo, "drawio", args.app, name + ".drawio")
        source.parent.mkdir(parents=True, exist_ok=True)
        preview = source.with_suffix(".preview.svg")
        proc = host.run([sys.executable, str(layout), str(spec), "-o", str(source), "--preview", str(preview)])
        entry = {"name": name}
        try:
            report = json.loads(proc.stdout)
        except ValueError:
            report = {"ok": False}
        if proc.returncode != 0 or not report.get("ok"):
            entry.update(ok=False, error=(proc.stderr or proc.stdout).strip()[-400:])
            results.append(entry)
            continue
        entry.update(label_overlaps=report.get("label_overlaps", 0), long_labels=report.get("long_labels", []))
        flagged = bool(entry["label_overlaps"] or entry["long_labels"])
        if drawio:
            svg = out_dir / (name + ".drawio.svg")
            error = host.export_diagram(drawio, source, svg, "svg")
            entry["svg"] = None if error else svg.relative_to(repo).as_posix()
            if error:
                entry["error"] = "draw.io export failed: %s" % error
                flagged = True
            if flagged:
                png = _work(repo, "png", args.app, name + ".png")
                png.parent.mkdir(parents=True, exist_ok=True)
                host.export_diagram(drawio, source, png, "png")
                entry["png"] = png.relative_to(repo).as_posix() if png.exists() else None
        else:
            entry["error"] = "draw.io CLI not found"
            flagged = True
        entry["ok"] = not flagged
        if flagged and not entry.get("png") and preview.exists():
            entry["preview"] = preview.relative_to(repo).as_posix()   # rough layout picture when no PNG could be made
        results.append(entry)
    emit({"diagrams": len(results), "flagged": [r for r in results if not r["ok"]],
          "exported": sum(1 for r in results if r.get("svg"))})


FLOW_PLACEHOLDER_RE = re.compile(r'^<!--\s*docgen:flow id="([^"]+)"')


def _cut_section(lines, section_id):
    """lines without the section and its sub-sections (`<id>/…` anchors), or None if it isn't there."""
    anchors = [(i, m.group(1)) for i, l in enumerate(lines) for m in [ANCHOR_RE.match(l.strip())] if m]
    start = next((i for i, sid in anchors if sid == section_id), None)
    if start is None:
        return None
    end = next((i for i, sid in anchors if i > start and not sid.startswith(section_id + "/")), len(lines))
    return lines[:start] + lines[end:]


def cmd_flow_pick(args):
    """Give every active flow its level: full for the given ids, short or list for the others by the rule
    (flow_levels.py). The guides follow, so the assembler and the validator see one consistent picture:
    in single mode one placeholder per flow that needs a section and has none, in index order, where the
    first placeholder was (else at the end of app-flow); a section of a flow that is now only a row of the
    index is removed from both guides and the app state (split mode: its file)."""
    repo = Path(args.repo).resolve()
    app_state_path = Path(args.app_state)
    app_state = load_json(app_state_path)
    flow_levels.set_levels(app_state.get("flows", []), {f for f in args.flows.split(",") if f})
    active = flow_levels.active(app_state.get("flows", []))
    dropped = [f["id"] for f in active if not flow_levels.has_section(f)]
    sections = app_state.get("sections", {})
    removed = []
    for kind, doc_key in (("dev", "dev"), ("op", "operator")):
        target = repo / app_state["docs"][doc_key]
        for flow_id in dropped:
            if sections.pop("%s:app-flow/%s" % (kind, flow_id), None) is not None:
                removed.append("%s:app-flow/%s" % (kind, flow_id))
            if target.is_dir():
                for old in target.rglob("[0-9][0-9]-%s.md" % flow_id):
                    old.unlink()
        if not target.is_file():
            continue
        lines = target.read_text(encoding="utf-8").split("\n")
        for flow_id in dropped:
            lines = _cut_section(lines, "app-flow/%s" % flow_id) or lines
        first = next((i for i, l in enumerate(lines) if FLOW_PLACEHOLDER_RE.match(l.strip())), None)
        lines = [l for l in lines if not FLOW_PLACEHOLDER_RE.match(l.strip())]
        if first is None:
            anchors = [(i, m.group(1)) for i, l in enumerate(lines) for m in [ANCHOR_RE.match(l.strip())] if m]
            flow_area = [i for i, sid in anchors if sid == "app-flow" or sid.startswith("app-flow/")]
            first = next((i for i, _ in anchors if flow_area and i > max(flow_area) and i not in flow_area), len(lines))
        present = {m.group(1) for l in lines for m in [ANCHOR_RE.match(l.strip())] if m}
        wanted = ['<!-- docgen:flow id="%s" -->' % f["id"] for f in active if flow_levels.has_section(f) and "app-flow/%s" % f["id"] not in present]
        lines[first:first] = wanted + ([""] if wanted else [])
        host.write_text(target, "\n".join(lines))
    save_json(app_state_path, app_state)
    emit({"levels": flow_levels.counts(active), "removed_sections": removed})


def _rewrite_image_paths(text, target_file, app_dir):
    """Fragments embed diagrams as `diagrams/<file>` (single-mode paths); fix them for the file they land in."""
    rel = os.path.relpath(app_dir / "diagrams", target_file.parent).replace(os.sep, "/")
    return text.replace("](diagrams/", "](%s/" % rel) if rel != "diagrams" else text


def _place_section(doc_path, section_id, fragment):
    """Put a flow section into a single-mode guide: replace it if its anchor exists, else fill its
    docgen:flow placeholder, else append it after the last app-flow section."""
    lines = doc_path.read_text(encoding="utf-8").split("\n")
    frag = fragment.rstrip("\n").split("\n")
    anchors = [(i, m.group(1)) for i, l in enumerate(lines) for m in [ANCHOR_RE.match(l.strip())] if m]
    for pos, (i, sid) in enumerate(anchors):
        if sid == section_id:
            end = anchors[pos + 1][0] if pos + 1 < len(anchors) else len(lines)
            new = lines[:i] + frag + [""] + lines[end:]
            break
    else:
        placeholder = next((i for i, l in enumerate(lines) if l.strip().startswith('<!-- docgen:flow id="%s"' % section_id.split("/", 1)[1])), None)
        if placeholder is not None:
            new = lines[:placeholder] + frag + lines[placeholder + 1:]
        else:
            after = [i for i, sid in anchors if sid == "app-flow" or sid.startswith("app-flow/")]
            if not after:
                raise ValueError("no app-flow section in %s" % doc_path)
            last = max(after)
            nxt = next((i for i, _ in anchors if i > last), len(lines))
            new = lines[:nxt] + frag + [""] + lines[nxt:]
    host.write_text(doc_path, "\n".join(new))


FLOW_HEADING_RE = re.compile(r"^(###\s+)\d+\.\d+(\s)")


def _renumber_flows(repo, app_state):
    """Give every flow section the heading number (and in split mode the file name) of its place in
    the index. Inserting or removing a flow shifts the others; this fixes them without a model."""
    numbering = _flow_numbering(app_state)
    changed = []
    for kind, doc_key, file_key in (("dev", "dev", "file"), ("op", "operator", "op_file")):
        target = Path(repo) / app_state["docs"][doc_key]
        for flow_id, num in numbering.items():
            if target.is_dir():
                want = target / num[file_key]
                found = [p for p in want.parent.glob("[0-9][0-9]-%s.md" % flow_id)] if want.parent.exists() else []
                if not found:
                    continue
                if found[0] != want:
                    found[0].rename(want)
                    changed.append(want.relative_to(repo).as_posix())
                paths = [want]
            else:
                paths = [target] if target.is_file() else []
            for path in paths:
                lines = path.read_text(encoding="utf-8").split("\n")
                for i, line in enumerate(lines):
                    if line.strip() == '<!-- docgen:section id="app-flow/%s" -->' % flow_id:
                        j = next((k for k in range(i + 1, min(i + 4, len(lines))) if lines[k].startswith("###")), None)
                        if j is not None:
                            new = FLOW_HEADING_RE.sub(lambda m: "%s%s%s" % (m.group(1), num[kind], m.group(2)), lines[j])
                            if new != lines[j]:
                                lines[j] = new
                                host.write_text(path, "\n".join(lines))
                                changed.append("%s:%s" % (kind, flow_id))
                        break
    return changed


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
    """Merge finished flow fragments into the guides, the facts file and the app state, then render.
    The orchestrator runs this once after an app's flow agents are done; fragments are removed after."""
    import docs_render
    repo = Path(args.repo).resolve()
    app_state_path = Path(args.app_state)
    app_state = load_json(app_state_path)
    app_id = app_state["app_id"]
    app_dir = repo / DOCS_DIR / app_id
    numbering = _flow_numbering(app_state)
    facts = docs_render.load_facts(repo, app_id)
    done, problems, files = [], [], {}
    index = _code_index(repo)
    for frag_dir in sorted(_work(repo, "fragments", app_id).glob("*")) if _work(repo, "fragments", app_id).exists() else []:
        flow_id = frag_dir.name
        try:
            for kind, doc_key, file_key in (("dev", "dev", "file"), ("op", "operator", "op_file")):
                text = (frag_dir / ("%s.md" % kind)).read_text(encoding="utf-8")
                if not text.lstrip().startswith('<!-- docgen:section id="app-flow/%s" -->' % flow_id):
                    raise ValueError("%s.md doesn't start with the app-flow/%s anchor" % (kind, flow_id))
                target = repo / app_state["docs"][doc_key]
                if target.is_dir():
                    dest = target / numbering.get(flow_id, {}).get(file_key, "05-app-flow/99-%s.md" % flow_id)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    for old in dest.parent.glob("[0-9][0-9]-%s.md" % flow_id):
                        if old != dest:
                            old.unlink()   # its number changed: one file per flow, or Docmost gets the stale copy
                    host.write_text(dest, _rewrite_image_paths(text, dest, app_dir).rstrip("\n") + "\n")
                else:
                    _place_section(target, "app-flow/%s" % flow_id, _rewrite_image_paths(text, target, app_dir))
            if (frag_dir / "facts.json").exists():
                facts = docs_render.merge_facts(facts, load_json(frag_dir / "facts.json"), flow_id)
            if (frag_dir / "state.json").exists():
                part = load_json(frag_dir / "state.json")
                flow = next((f for f in app_state.get("flows", []) if f["id"] == flow_id), {"id": flow_id})
                flow.update({k: v for k, v in part.get("flow", {}).items() if k != "level"})
                files.update({"%s:app-flow/%s" % (kind, flow_id): part.get("files", []) for kind in ("dev", "op")})
            done.append(flow_id)
            shutil.rmtree(frag_dir)
        except (OSError, ValueError, KeyError) as error:
            problems.append({"flow": flow_id, "error": str(error)})
    renumbered = _renumber_flows(repo, app_state)
    _record_flows(repo, app_state, index, done, files)
    _stamp(repo, app_state)
    facts_file = docs_render.facts_path(repo, app_id)
    facts_file.parent.mkdir(parents=True, exist_ok=True)
    save_json(facts_file, facts)
    save_json(app_state_path, app_state)
    rendered = docs_render.render_app(repo, app_state)
    emit({"assembled": done, "problems": problems, "renumbered": renumbered, "rendered": len(rendered["changed"]),
          "missing_blocks": rendered["missing_blocks"]}, 1 if problems else 0)


DATA_SECTION = "data-guide"
DATA_HEADING = "## Panduan Ubah Data Manual"
DATA_SPLIT_FILE = "05d-data-guide.md"   # after 05c-owners, before 06-glossary: Docmost keeps file order


def _place_data_section(guide):
    """The data-guide section in a User Guide: added before the glossary the first time (as its own file in split mode).
    Its body is one rendered block, so it doesn't change after that."""
    body = ['<!-- docgen:section id="%s" -->' % DATA_SECTION, DATA_HEADING, "",
            '<!-- docgen:render id="%s" -->' % DATA_SECTION, "<!-- /docgen:render -->", ""]
    path = guide / DATA_SPLIT_FILE if guide.is_dir() else guide
    if guide.is_dir() and not path.exists():
        host.write_text(path, "\n".join(body))
        return
    lines = path.read_text(encoding="utf-8").split("\n")
    at = next((i for i, l in enumerate(lines) if l.strip() == body[0]), None)
    if at is None:
        glossary = next((i for i, l in enumerate(lines) if l.strip() == '<!-- docgen:section id="glossary" -->'), len(lines))
        lines[glossary:glossary] = body
        host.write_text(path, "\n".join(lines))


def cmd_data_assemble(args):
    """Merge the data agent's output (docs/.docgen/.work/data/<app>/data.json and state.json) into the
    facts file (`data`, card numbers masked first) and the app state, place the User Guide's
    data-guide section, raise the app's template to 5, and render. The work folder is removed after,
    procedure sources given for this run included: they are never kept."""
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
    app_state["template_version"] = max(app_state.get("template_version") or 0, SECTIONS_SINCE[DATA_SECTION])
    _place_data_section(repo / app_state["docs"]["operator"])
    key = "op:%s" % DATA_SECTION
    app_state.setdefault("sections", {})[key] = {"files": []}
    record_sections(repo, app_state, {key}, {key: files})
    _stamp(repo, app_state)
    save_json(app_state_path, app_state)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(_work(repo, "procedures", app_id), ignore_errors=True)
    rendered = docs_render.render_app(repo, app_state)
    emit({"tables": len(data.get("tables", [])), "rendered": len(rendered["changed"])})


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
    import docs_render
    repo = Path(args.repo).resolve()
    app_state = load_json(args.app_state)
    known = app_state.get("open_errors", [])
    unknown = set(args.ids) - {e["id"] for e in known}
    if unknown:
        emit({"error": "no open error %s; open: %s" % (", ".join(sorted(unknown)), ", ".join(e["id"] for e in known) or "none")}, 2)
    app_state["open_errors"] = [e for e in known if e["id"] not in args.ids]
    save_json(args.app_state, app_state)
    docs_render.place_error_blocks(repo, app_state)
    docs_render.render_app(repo, app_state)
    emit({"closed": args.ids, "open": [e["id"] for e in app_state["open_errors"]]})


def guide_docs(repo, app_state, kind):
    """The files of the "dev" or "op" guide of an app."""
    target = app_state.get("docs", {}).get("dev" if kind == "dev" else "operator")
    return [Doc(p, Path(repo).resolve()) for p in _doc_files(Path(repo).resolve(), target)] if target else []


def section_place(docs, sid):
    """{"file", "lines"} and the text of a section in these guide files, or (None, None)."""
    for doc in docs:
        text = doc.section_text(sid)
        if text is not None:
            start = next(i for i, s in doc.anchors if s == sid) + 1
            return {"file": doc.rel, "lines": "%d-%d" % (start, start + text.count("\n"))}, text
    return None, None


def _shown_diagram(repo, app_state, sid):
    """The first diagram file of a Dev Guide section, or None."""
    images = IMAGE_RE.findall(section_place(guide_docs(repo, app_state, "dev"), sid)[1] or "")
    path = repo / DOCS_DIR / app_state["app_id"] / "diagrams" / Path(images[0]).name if images else None
    return path if path and path.exists() else None


def review_sections(repo, app_state, keys):
    """What a reviewer needs to find these sections and their code without searching: [{section, file, lines, files,
    specs}], and for a flow its level, its similar flows and the code behind its entry."""
    repo = Path(repo).resolve()
    index = _code_index(repo)
    flows = {f["id"]: f for f in app_state.get("flows", [])}
    docs = {kind: guide_docs(repo, app_state, kind) for kind in ("dev", "op")}
    out = []
    for key in keys:
        kind, sid = key.split(":", 1)
        place, text = section_place(docs[kind], sid)
        if place is None:
            continue
        item = dict(place, section=key, files=app_state.get("sections", {}).get(key, {}).get("files", []))
        images = [Path(image).name for image in IMAGE_RE.findall(text)]
        if images:
            app_id, sources = app_state["app_id"], {}
            for name in images:
                spec = _specs(repo, app_id) / (IMAGE_NAME_RE.match(name).group("id") + ".json")
                source = spec if spec.exists() else repo / DOCS_DIR / app_id / "diagrams" / name
                sources[source.relative_to(repo).as_posix()] = None
            item["specs"] = list(sources)
        flow = flows.get(sid.split("/", 1)[1]) if sid.startswith("app-flow/") else None
        if flow:
            item.update(level=flow_levels.level(flow), effects=flow.get("effects"), code=code_of(repo, index, app_state, flow),
                        similar=[{"flow": s["id"], "code": code_of(repo, index, app_state, s)} for s in flow_levels.similar(flow, app_state["flows"])])
        out.append(item)
    return out


def cmd_render(args):
    """Fill every docgen:render block in both guides from docs/.docgen/facts/<app>.json."""
    import docs_render
    repo = Path(args.repo).resolve()
    report = docs_render.render_app(repo, load_json(args.app_state), check=args.check, refresh_owners=args.refresh_owners)
    emit(dict(report, ok=not report["missing_blocks"] and not (args.check and report["changed"])),
         1 if args.check and (report["changed"] or report["missing_blocks"]) else 0)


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


# ---------------------------------------------------------------- svg-theme

LIGHT_DARK_RE = re.compile(r"light-dark\(\s*((?:[^(),]|\([^()]*\))+?)\s*,\s*((?:[^(),]|\([^()]*\))+?)\s*\)")
THEME_STYLE_RE = re.compile(r'<style id="docgen-theme"[^>]*>.*?</style>', re.S)
SVG_OPEN_RE = re.compile(r"<svg\b[^>]*>")


def _rgb(hex_color):
    value = hex_color.lstrip("#")
    return "rgb(%d, %d, %d)" % tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _theme_css(mode):
    """CSS appended to each diagram: light card always; dark palette only in adaptive mode."""
    css = [":root { background-color: #FFFFFF; color-scheme: light; }",
           # "Helvetica" alone falls back to a serif font where it isn't installed (Windows)
           "foreignObject div, text { font-family: Helvetica, Arial, 'Liberation Sans', sans-serif !important; }"]
    if mode != "adaptive":
        return "\n".join(css)
    rules = [":root { background-color: %s !important; }" % DARK_BACKGROUND,
             # every label light by default, including labels whose color draw.io left unset
             "foreignObject div { color: %s !important; }" % DARK_TEXT["#1A1A1A"],
             "text { fill: %s !important; }" % DARK_TEXT["#1A1A1A"]]
    for light, dark in DARK_FILL.items():
        rules.append('[fill="%s" i], [fill="%s"] { fill: %s !important; }' % (light, _rgb(light), dark))
        rules.append('[style*="background-color: %s" i], [style*="background-color: %s"] { background-color: %s !important; }'
                     % (light, _rgb(light), dark if light != "#FFFFFF" else DARK_BACKGROUND))
    for light, dark in DARK_STROKE.items():
        rules.append('[stroke="%s" i], [stroke="%s"] { stroke: %s !important; }' % (light, _rgb(light), dark))
    for light, dark in DARK_TEXT.items():
        # "; color:" / leading "color:" so background-color never matches
        rules.append('[style^="color: %s" i], [style*="; color: %s" i], [style^="color: %s"], [style*="; color: %s"] { color: %s !important; }'
                     % (light, light, _rgb(light), _rgb(light), dark))
    return "\n".join(css + ["@media (prefers-color-scheme: dark) {"] + ["  " + r for r in rules] + ["}"])


def apply_theme(svg_text, mode):
    """Return svg_text with draw.io's own light-dark() adaptation removed and the docgen theme style set."""
    text = LIGHT_DARK_RE.sub(lambda m: m.group(1), svg_text)
    text = text.replace("color-scheme: light dark", "color-scheme: light")
    text = THEME_STYLE_RE.sub("", text)
    opening = SVG_OPEN_RE.search(text)
    if not opening:
        raise ValueError("not an SVG")
    style = '<style id="docgen-theme" data-mode="%s">\n%s\n</style>' % (mode, _theme_css(mode))
    return text[:opening.end()] + style + text[opening.end():]


def cmd_svg_theme(args):
    repo = Path(args.repo).resolve()
    state_path = repo / DOCS_DIR / ".docgen" / "state.json"
    state = load_json(state_path) if state_path.exists() else {}
    mode = args.mode or "adaptive"
    apps = [args.app] if args.app else sorted(state.get("apps", {}))
    done = []
    for app_id in apps:
        for svg in sorted((repo / DOCS_DIR / app_id / "diagrams").glob("*.drawio.svg")):
            host.write_text(svg, apply_theme(svg.read_text(encoding="utf-8"), mode))
            done.append(svg.relative_to(repo).as_posix())
    emit({"mode": mode, "themed": len(done), "files": done})


def cmd_redraw(args):
    """Switch documented apps from draw.io to archify: draw every draw.io diagram of the guides again from its spec, and
    show the new files in the guides and the app's README. No model, and no other text changes. A diagram that can't be
    drawn well keeps its draw.io file. A replaced file is deleted when git has the same version of it."""
    import setup_check
    repo = Path(args.repo).resolve()
    state_path = repo / DOCS_DIR / ".docgen" / "state.json"
    if not state_path.exists():
        emit({"error": "no docs/.docgen/state.json: run /app-docs:generate first"}, 2)
    apps = load_json(state_path).get("apps", {})
    if args.app and args.app not in apps:
        emit({"error": "no app %s. Documented: %s" % (args.app, ", ".join(sorted(apps)))}, 2)
    found = setup_check.archify_problems()
    if found:
        emit({"error": "archify isn't ready on this computer. Nothing was changed.\n%s" % setup_check.explain(found)}, 2)
    report = {app_id: _redraw_app(repo, app_id) for app_id in ([args.app] if args.app else sorted(apps))
              if (repo / DOCS_DIR / ".docgen" / "apps" / (app_id + ".json")).exists()}
    emit({"redrawn": sum(len(app["redrawn"]) for app in report.values()), "kept_drawio": sum(len(app["kept_drawio"]) for app in report.values()), "apps": report})


def _redraw_app(repo, app_id):
    state_path = repo / DOCS_DIR / ".docgen" / "apps" / (app_id + ".json")
    app_state, folder = load_json(state_path), repo / DOCS_DIR / app_id / "diagrams"
    pages = [doc.path for kind in ("dev", "op") for doc in guide_docs(repo, app_state, kind)]
    pages += [readme for readme in [repo / app_state.get("root", ".") / "README.md"] if readme.is_file()]

    def shown():
        """The diagram files of this app that a page shows."""
        targets = {(page.parent / image).resolve() for page in pages for image in IMAGE_RE.findall(page.read_text(encoding="utf-8"))}
        return {path for path in targets if path.parent == folder.resolve()}

    before = shown()
    old = {IMAGE_NAME_RE.match(path.name).group("id"): path for path in sorted(before) if path.name.endswith(".drawio.svg")}
    drawn = {result["name"]: result for result in _draw_with_archify(repo, app_id, list(old))}
    kept, new = {}, {}
    for name, path in old.items():
        result = drawn.get(name, {"problems": ["no spec in docs/.docgen/specs/%s/" % app_id]})
        images = [repo / image for image in result.get("images", [])]
        if not result["problems"]:
            new[path] = images
            continue
        kept[name] = result["problems"]
        for image in images:
            if image.resolve() not in before:
                image.unlink()
    for page in pages:
        text = page.read_text(encoding="utf-8")
        changed = _show_instead(text, page.parent, new)
        if changed != text:
            host.write_text(page, changed)
    for kind in ("dev", "op"):
        for doc in guide_docs(repo, app_state, kind):
            for _, sid in doc.anchors:
                entry = app_state.get("sections", {}).get("%s:%s" % (kind, sid))
                if entry and "diagram" in entry:
                    entry["diagram"] = _diagram_program(doc.section_text(sid))
    save_json(state_path, app_state)
    unused = [path for path in new if path not in shown()]
    deleted = [path for path in unused if _is_committed(repo, path)]
    for path in deleted:
        path.unlink()
    return {"redrawn": sorted(name for name in old if name not in kept), "kept_drawio": kept,
            "deleted": len(deleted), "not_deleted": [path.relative_to(repo).as_posix() for path in unused if path not in deleted]}


def _show_instead(text, folder, new):
    """The text with other images: new = {diagram file: [files that replace it]}. Links are relative to `folder`."""
    def swap(match):
        indent, alt, link = match.groups()
        target = (folder / link).resolve()
        images = ["%s%s" % (link[:-len(target.name)], image.name) for image in new.get(target, [])]
        if len(images) < 2:
            return "%s![%s](%s)" % (indent, alt, images[0] if images else link)
        part = "%s**Part {0} of {1}**\n\n%s![{2}, part {0} of {1}]({3})" % (indent, indent)
        return "\n\n".join(part.format(i, len(images), alt, image) for i, image in enumerate(images, start=1))
    return re.sub(r"(?m)^([ \t]*)!\[([^\]]*)\]\(([^)\s]+\.drawio\.svg)\)", swap, text)


def _is_committed(repo, path):
    return bool(git(repo, "ls-files", "--", str(path), check=False).strip()) and not git(repo, "status", "--porcelain", "--", str(path), check=False).strip()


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
    LLM: page keys based on doc structure instead of file paths, and the committed place of the diagram specs."""
    repo = Path(args.repo).resolve()
    state_path = repo / DOCS_DIR / ".docgen" / "state.json"
    report = {"page_keys": {}, "specs": []}
    if not state_path.exists():
        emit(report)
    state = load_json(state_path)
    for app_id in sorted(state.get("apps", {})):
        old_specs = _work(repo, "specs", app_id)        # where they were before 3.6.0, not committed
        if old_specs.is_dir() and not _specs(repo, app_id).exists():
            _specs(repo, app_id).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_specs), str(_specs(repo, app_id)))
            report["specs"].append(_specs(repo, app_id).relative_to(repo).as_posix())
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
                    target = repo / app_state["docs"][kind]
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
        emit({"error": "no finished Dev Guide for: %s" % ", ".join(plan["missing_dev_guide"])}, 2)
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
        dev = repo / app_state.get("docs", {}).get("dev", "__none__")
        if app.get("stage") != "done" or not (dev.is_file() or dev.is_dir()):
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
        structure = _shown_diagram(repo, app_state, "structure")
        apps.append({
            "app_id": app_id, "root": root, "readme": readme.relative_to(repo).as_posix(),
            "dev_guide": rel(app_state["docs"]["dev"]), "user_guide": rel(app_state["docs"]["operator"]),
            "structure_diagram": rel(structure.relative_to(repo).as_posix()) if structure else None,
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


def _title(path, fallback):
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


TITLE_SEPARATORS = (": ", " — ", " – ", " - ")


def _app_name(repo, app_state, app_id):
    """Display name from the dev doc's H1 ("Payment API — Dev Guide" → "Payment API"), else the app id."""
    target = repo / app_state["docs"]["dev"]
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
        app_name = _app_name(repo, app_state, app_id)
        target = repo / app_state["docs"]["operator"]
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
        return {k: v["url"] for k, v in sorted(self._docmost().get("pages", {}).items()) if k not in planned and v.get("url")}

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

    def _guides(self):
        if self.in_git:
            return _op_pages(self.path, load_json(self.file))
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
    p.add_argument("--draft", action="store_true", help="an app agent's own check: leave out what scripts and other agents add later")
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
    p = sub.add_parser("diagrams")
    p.add_argument("--repo", default=".")
    p.add_argument("--app", required=True)
    p.add_argument("--only", help="comma-separated spec name prefixes, e.g. a flow id")
    p.add_argument("--mode", choices=["drawio", "archify"], default="drawio", help="the program that draws (default: drawio)")
    p.add_argument("--drawio", help="path to the draw.io CLI (default: found on PATH)")
    p = sub.add_parser("assemble")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p = sub.add_parser("check-fragment")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--fragment-dir", required=True)
    p = sub.add_parser("usage-spend")
    p.add_argument("--repo", default=".")
    p.add_argument("--since", required=True, help="the run's start time, UTC, e.g. 2026-11-23T04:30:00Z")
    p = sub.add_parser("stamp")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p = sub.add_parser("render")
    p.add_argument("--repo", default=".")
    p.add_argument("--app-state", required=True)
    p.add_argument("--check", action="store_true", help="write nothing; exit 1 if a block is stale or missing")
    p.add_argument("--refresh-owners", action="store_true", help="take a new owners snapshot (once per run)")
    p = sub.add_parser("owners")
    p.add_argument("--repo", default=".")
    p.add_argument("--root", required=True, help="the app's folder, repo-relative ('.' for the repo root)")
    p = sub.add_parser("skill-pin")
    p.add_argument("--repo", default=".")
    p.add_argument("--name", required=True)
    p.add_argument("--dir", required=True)
    p = sub.add_parser("svg-theme")
    p.add_argument("--repo", default=".")
    p.add_argument("--app")
    p.add_argument("--mode", choices=["adaptive", "light"])
    p = sub.add_parser("redraw", help="switch documented apps from draw.io to archify, from their specs, without a model")
    p.add_argument("--repo", default=".")
    p.add_argument("--app", help="only this app (default: all)")
    args = parser.parse_args()
    handlers = {"redraw": cmd_redraw, "meta": cmd_meta, "detect": cmd_detect, "author": cmd_author, "drift": cmd_drift,
                "validate": cmd_validate, "svg-theme": cmd_svg_theme, "migrate": cmd_migrate, "readme-plan": cmd_readme_plan,
                "facts-snapshot": cmd_facts_snapshot, "facts-diff": cmd_facts_diff, "owners": cmd_owners,
                "render": cmd_render, "keep-snapshot": cmd_keep_snapshot, "keep-restore": cmd_keep_restore, "stamp": cmd_stamp, "check-fragment": cmd_check_fragment,
                "usage-spend": cmd_usage_spend, "readme": cmd_readme, "humanize-plan": cmd_humanize_plan, "facts-set": cmd_facts_set, "briefs": cmd_briefs, "pages": cmd_pages, "diagrams": cmd_diagrams, "assemble": cmd_assemble,
                "skill-pin": cmd_skill_pin,
                "flow-pick": cmd_flow_pick, "close-error": cmd_close_error, "data-assemble": cmd_data_assemble, "data-guide": cmd_data_guide, "pan-check": cmd_pan_check}
    try:
        handlers[args.cmd](args)
    except (RuntimeError, OSError, KeyError, ValueError) as exc:
        emit({"error": str(exc)}, 2)


if __name__ == "__main__":
    main()
