#!/usr/bin/env python3
"""How an app goes to production, in the words of its developer. No agent writes or changes it: operators run these commands.

    docs/.docgen/deployment/<app>.json      committed; a person can edit it, and the next build uses it
    {"method": "copy",
     "release": ["Take the newest jar from the release folder", "$ ls -t /release/billing | head -1"],
     "backup": null, "steps": [...], "checks": [...], "rollback": [...]}

One line is one step, and a line that starts with "$ " is a command. null: nobody knows it yet, and the page shows a gap.
`method`: copy, pipeline, image, argocd, other words, or "none" for an app that isn't deployed on its own.

    python3 deployment.py ask --repo <repo> --app <app>                     the questions for the developer, as JSON
    python3 deployment.py save --repo <repo> --app <app> steps=@<file> …    save the answers; @<file>: the text is in this file

The page `deployment` of both guides comes from here (page_facts.py). Python 3.8+, stdlib only.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docs_tool as dt  # noqa: E402
import host  # noqa: E402

PAGE = "deployment"
PARTS = ("release", "backup", "steps", "checks", "rollback")
NOT_DEPLOYED = "none"
HOW_TO_WRITE = "One step per line, and `$ ` in front of a command. Write `<server>` for a server name or address, and no passwords. Both guides show the text as you write it."
QUESTIONS = {
    "release": ("Release", "Where does the operator get the release of %s, and how does the operator check its version?"),
    "backup": ("Backup", "What does the operator save before a deployment of %s?"),
    "steps": ("Steps", "What are the deployment steps of %s in production, in order?"),
    "checks": ("Checks", "What shows that the deployment of %s is good? For example a log text, a health URL or a test transaction."),
    "rollback": ("Rollback", "How does the operator go back to the old version of %s?")}
METHODS = {
    "copy": ("Copy a file", "A binary, JAR or WAR goes to the server", {"dev": "a released file is copied to the server", "user": "file rilis disalin ke server"}),
    "pipeline": ("CI/CD pipeline", "A pipeline job deploys it", {"dev": "a CI/CD pipeline deploys it", "user": "lewat pipeline CI/CD"}),
    "image": ("Container image", "Docker, Compose or Kubernetes", {"dev": "a container image is started", "user": "container image dijalankan"}),
    "argocd": ("ArgoCD", "ArgoCD takes the state from git", {"dev": "ArgoCD takes the state from git", "user": "ArgoCD mengambil perubahan dari git"})}
# Three numbers can't be an address, and "app-1.2.3.4.jar" is a version
ADDRESS_RE = re.compile(r"(?<![\w.-])(?!127\.0\.0\.1|0\.0\.0\.0)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w-]|\.\w)")
NUMBER_RE = re.compile(r"^(?:\d+[.)]|[-*•])\s+")
TEXT = {
    "user": {
        "title": "Bagaimana deploy ke production?", "answer": "Cara deploy: **%s**. Ikuti urutan di halaman ini, dan siapkan rollback sebelum mulai. Kembali ke [halaman awal](index.html).",
        "by": "Langkah ini dijawab oleh %s pada %s.", "uncommitted": "Langkah ini belum di-commit.", "gaps": "**Belum lengkap:** %s.", "scope": "User Guide · deploy",
        "start": "[Langkah deploy ke production](%s.html): %s.", "none": "Aplikasi ini tidak di-deploy sendiri.",
        "gap_title": "Belum diketahui", "gap": "Jawaban untuk langkah ini belum ada. Jangan mulai deploy sebelum developer aplikasi ini mengisinya.",
        "release": "Di mana mengambil rilis?", "backup": "Apa yang disimpan dulu?", "steps": "Apa langkah deploy-nya?", "checks": "Apakah deploy berhasil?", "rollback": "Bagaimana kembali ke versi lama?"},
    "dev": {
        "title": "How does it get to production?", "answer": "The way to production: **%s**. The User Guide shows the same steps to operators. Back to the [start page](index.html).",
        "by": "%s gave these steps on %s.", "uncommitted": "These steps aren't committed yet.", "gaps": "**Not complete:** %s.", "scope": "Dev Guide · deployment",
        "start": "[Steps to production](%s.html): %s.", "none": "This app isn't deployed on its own.",
        "gap_title": "Unknown", "gap": "Nobody answered this yet. Fill it in at `%(file)s`, or run `/app-docs:deployment %(app)s`.",
        "release": "Where is the release?", "backup": "What is saved first?", "steps": "What are the steps?", "checks": "Is the deployment good?", "rollback": "How do you go back to the old version?"}}


def path(repo, app_id):
    return Path(repo) / dt.DOCS_DIR / ".docgen" / "deployment" / ("%s.json" % app_id)


def load(repo, app_id):
    """The answers, or None when nobody was asked. Raises ValueError for a file that a person left broken."""
    if not path(repo, app_id).exists():
        return None
    try:
        answers = dt.load_json(path(repo, app_id))
    except ValueError as error:
        raise ValueError("%s isn't valid JSON: %s" % (path(".", app_id).as_posix(), error))
    return {part: value.splitlines() if part in PARTS and isinstance(value, str) else value for part, value in answers.items()}


def gaps(answers):
    """The parts that nobody knows yet."""
    return [] if (answers or {}).get("method") == NOT_DEPLOYED else [part for part in ("method", *PARTS) if not (answers or {}).get(part)]


# ---------------------------------------------------------------- asking and saving

def questions(repo, app_id, root="."):
    """[{"part", "header", "question", "options"}] for the developer. An option with "text" needs what the developer types; the
    value "keep" leaves the present answer, "unknown" makes a gap."""
    now, found = load(repo, app_id) or {}, _found_in_repo(Path(repo), root)
    first = sorted(METHODS, key=lambda method: method not in found)         # the sort keeps the order of the others
    out = [{"part": "method", "header": "Method", "question": "How does %s get to production?%s" % (app_id, " Now: %s." % now["method"] if now.get("method") else ""),
            "options": [{"value": method, "label": METHODS[method][0], "description": METHODS[method][1] + (". The repo has `%s`" % found[method] if method in found else "")} for method in first]}]
    for part, (header, question) in QUESTIONS.items():
        present = now.get(part)
        out.append({"part": part, "header": header, "question": "%s %s" % (question % app_id, HOW_TO_WRITE),
                    "options": [{"value": "keep", "label": "Keep the present answer", "description": " / ".join(present or [])[:200]}] * bool(present)
                    + [{"value": "text", "label": "Type the answer", "text": True}, {"value": "unknown", "label": "I don't know", "description": "Both guides show a visible gap"}]})
    return out


def _found_in_repo(repo, root):
    """{method: the file that suggests it}. A suggestion only: a Dockerfile can be for tests."""
    found = {}
    for folder in dict.fromkeys([repo / root, repo]):
        for name, method in (("Dockerfile", "image"), ("docker-compose.yml", "image"), ("compose.yaml", "image"), (".gitlab-ci.yml", "pipeline"), ("Jenkinsfile", "pipeline")):
            if (folder / name).is_file() and (method != "pipeline" or "deploy" in dt._read(folder / name).lower()):
                found.setdefault(method, name)
    return found


def save(repo, app_id, replies):
    """Save the replies to `questions`, {part: value}. Returns {part: why} for the ones that mustn't go into git; their part keeps
    what it had."""
    answers, refused = dict(dict.fromkeys(("method", *PARTS)), **(load(repo, app_id) or {})), {}
    secrets = dt._secret_values_from_env_files(repo)
    for part, value in replies.items():
        if part not in answers:
            raise ValueError("there is no question %s" % part)
        lines = [line.rstrip() for line in value.splitlines() if line.strip()]
        why = problems(lines, secrets)
        if why:
            refused[part] = "; ".join(why)
        elif value != "keep":
            answers[part] = None if value in ("unknown", "text") or not lines else value.strip() if part == "method" else lines
    if answers["method"] == NOT_DEPLOYED:
        answers = {"method": NOT_DEPLOYED}
    path(repo, app_id).parent.mkdir(parents=True, exist_ok=True)
    host.write_text(path(repo, app_id), json.dumps(answers, indent=2, ensure_ascii=False) + "\n")      # in the order of the page, for people who edit it
    return refused


def problems(lines, secrets=()):
    """What these lines of an answer mustn't show."""
    addresses = dict.fromkeys(found.group(0) for line in lines for found in ADDRESS_RE.finditer(line))
    return (["it has the address %s: write <server>" % address for address in addresses]
            + [message for line in lines for _, message in dt.leaks(line, secrets)])


# ---------------------------------------------------------------- the page

class Deployment:
    """The page of one guide ("user" or "dev"). `page`: its draft lines, or None for an app without answers."""

    def __init__(self, repo, app_id, guide):
        self._repo, self._app_id, self._words = Path(repo), app_id, TEXT[guide]
        self._answers = load(repo, app_id)
        self._method = (self._answers or {}).get("method")
        self._way = METHODS[self._method][2][guide] if self._method in METHODS else self._method or self._words["gap_title"].lower()
        self.page = self._draft() if self._answers and self._method != NOT_DEPLOYED else None

    def on_start_page(self):
        if self._method == NOT_DEPLOYED:
            return [self._words["none"]]
        return [" ".join([self._words["start"] % (PAGE, self._way), self._answered_by(), *self._missing()])] if self.page else self._gap("deployment")

    def problems(self):
        """A person can edit the file by hand, so the build checks it again."""
        answers = dict(self._answers or {}, method=[self._method or ""])
        return ["%s, %s: %s" % (self._file(), part, why) for part in ("method", *PARTS) for why in problems(answers.get(part) or [])]

    def _draft(self):
        words = self._words
        out = ["# %s {#deploy}" % words["title"], "", words["answer"] % self._way, ""]
        out += ["- %s" % line for line in [self._answered_by(), *self._missing()]] + ["", '@answer span=12 scope="%s"' % words["scope"]]
        for part in PARTS:          # full width: archify puts narrow sections side by side, and these have an order
            out += ["", "## %s {#%s span=12}" % (words[part], part), "", *(_steps(self._answers[part]) if self._answers.get(part) else self._gap(part))]
        return out

    def _missing(self):
        missing = [self._words[part].rstrip("?").lower() for part in PARTS if not self._answers.get(part)]
        return [self._words["gaps"] % ", ".join(missing)] if missing else []

    def _gap(self, name):
        text = self._words["gap"] % {"file": self._file(), "app": self._app_id}
        return ['@callout id=gap-%s level=warning title="%s"' % (name, self._words["gap_title"]), "| %s |" % text]

    def _answered_by(self):
        """Who changed the answers last: that person says that they are right."""
        if dt.git(self._repo, "status", "--porcelain", "--", self._file(), check=False).strip():
            return self._words["uncommitted"]
        who, _, date = dt.git(self._repo, "log", "-1", "--format=%an|%as", "--", self._file(), check=False).strip().rpartition("|")
        return self._words["by"] % (who, date) if who else self._words["uncommitted"]

    def _file(self):
        return path(".", self._app_id).as_posix()


def _steps(lines):
    """Numbered text, and each run of commands as a block to copy."""
    parts = []                      # [is it a command, [line]]
    for line in lines:
        goes_on = bool(parts) and parts[-1][0] and parts[-1][1][-1].endswith("\\")
        if goes_on or line.startswith("$ "):
            command = line if goes_on else line[2:]
            if parts and parts[-1][0]:
                parts[-1][1].append(command)
            else:
                parts.append([True, [command]])
        else:
            parts.append([False, [NUMBER_RE.sub("", line.strip())]])
    numbered, number, out = sum(not command for command, _ in parts) > 1, 0, []
    for command, texts in parts:
        number += not command
        out += ["```bash", *texts, "```", ""] if command else [("**%d.** %s" % (number, texts[0])) if numbered else texts[0], ""]
    return out[:-1]


# ---------------------------------------------------------------- the command

def typed(value):
    """What the developer typed: long text comes in a file, because a shell can change quotes and dollar signs."""
    source = Path(value[1:]) if value.startswith("@") and "\n" not in value else None
    return source.read_text(encoding="utf-8") if source and source.is_file() else value


def main():
    host.print_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["ask", "save"])
    parser.add_argument("replies", nargs="*", metavar="part=value")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--app", default="")
    args = parser.parse_args()
    state = Path(args.repo) / dt.DOCS_DIR / ".docgen" / "state.json"
    apps = dt.load_json(state)["apps"] if state.exists() else {}
    app_id = args.app or (next(iter(apps)) if len(apps) == 1 else "")
    if app_id not in apps:
        dt.emit({"error": "which app?" if not args.app else "there is no app %s" % args.app, "apps": sorted(apps)}, 2)
    if args.command == "ask":
        dt.emit({"app": app_id, "file": path(".", app_id).as_posix(), "questions": questions(args.repo, app_id, apps[app_id].get("root", "."))})
    replies = dict(reply.partition("=")[::2] for reply in args.replies)
    refused = save(args.repo, app_id, {part: typed(value) for part, value in replies.items()})
    dt.emit({"file": path(".", app_id).as_posix(), "refused": refused, "gaps": gaps(load(args.repo, app_id))}, 1 if refused else 0)


if __name__ == "__main__":
    main()
