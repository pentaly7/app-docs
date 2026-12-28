#!/usr/bin/env python3
"""Does this version of the plugin use fewer tokens than an older one, and are its docs still right? Measured on the
small test app (skills/generate/evals/small-new-app). A person runs both versions; this script does the rest.

  prepare <new folder> [--old <commit>]   two copies of the app, both plugin versions, and what to run
  review <folder>                         the command for an Opus review of every section of the new docs
  compare <folder>                        tokens and cost of both runs, and if the goals are met

Python 3.8+ stdlib only. Needs a git clone of the plugin with its history.
"""
import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docs_tool as dt  # noqa: E402
import flow_levels  # noqa: E402
import host  # noqa: E402
import pipeline  # noqa: E402
import review_rules  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CASE = Path("skills/generate/evals/small-new-app")
APP = "voucher-api"
OLD = "2d73a3b"             # 3.2.0: the last version before the changes that save tokens
GOAL = 0.5
SIDES = ("old", "new")
KINDS = ("input", "output", "cache_read", "cache_write")
# What is known about the test app: these graders hold for any right documentation of it.
KNOWN = ("07-no-secrets", "20-no-example-leakage", "22-log-index", "23-alerts-owners", "24-contradiction", "25-stuck-pending", "28-flow-levels")
USAGE_RE = re.compile(r"([\w.\-\[\]]+):\s+([\d.,]+[kmb]?)\s+input,\s+([\d.,]+[kmb]?)\s+output,\s+([\d.,]+[kmb]?)\s+cache\s+read,"
                      r"\s+([\d.,]+[kmb]?)\s+cache\s+write(?:,[^($]*)?\s+\(\$([\d.,]+)\)", re.I)
REVIEW = Path("review") / APP / dt.DOCS_DIR / ".docgen" / ".work" / "review" / APP / "proof.json"


class Stop(Exception):
    """Something the person must change first."""


def git(folder, *args):
    done = host.run(["git", "-C", str(folder), *args])
    if done.returncode:
        raise Stop("git %s: %s" % (args[0], done.stderr.strip()[-300:]))
    return done.stdout.strip()


def version(folder, side):
    return dt.load_json(folder / ("plugin-%s" % side) / ".claude-plugin" / "plugin.json")["version"]


def prepare(folder, old):
    if folder.exists() and any(folder.iterdir()):
        raise Stop("%s isn't empty. Take a new folder for each comparison." % folder)
    if git(ROOT, "status", "--porcelain", "--untracked-files=no"):
        raise Stop("This clone has changes that aren't committed. Commit them first: the new version is taken from the last commit.")
    folder.mkdir(parents=True, exist_ok=True)
    for side, commit in zip(SIDES, (old, "HEAD")):
        archive = folder / ("%s.zip" % side)
        git(ROOT, "archive", "--format=zip", "-o", str(archive), commit)
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(folder / ("plugin-%s" % side))
        archive.unlink()
        repo = folder / side / APP
        shutil.copytree(ROOT / CASE / "files", repo)
        git(repo, "init", "-q", "-b", "main")
        for key, value in (("user.name", "Sample Author"), ("user.email", "author@example.com"), ("remote.origin.url", "git@gitlab.example.com:rewards/voucher-api.git")):
            git(repo, "config", key, value)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "voucher-api: redeem, expiry, metrics")
        (folder / side / "usage.txt").touch()
    print("Do these steps for each version. Start each one in a new terminal.\n")
    for side in SIDES:
        print('%s version (%s)\n  cd "%s"\n  claude --plugin-dir "%s"\n  /app-docs:generate\n  /usage   → copy the lines below "Usage by model" to %s\n'
              % (side.capitalize(), version(folder, side), folder / side / APP, folder / ("plugin-%s" % side), folder / side / "usage.txt"))
    print("Give the same answers in both runs: take the first option, approve each review, and answer agents' questions with \"Don't know\".\n"
          "If you use draw.io or archify, add `drawio` or `archify` to the command in both runs.\n"
          "Type /usage only when the run is finished, and before you close the session or type /clear.\n\nThen: proof.py review \"%s\"" % folder)


def read_usage(text):
    """{model: {kind: tokens, "cost": dollars}} from the text of `/usage`, added up when it holds more than one session."""
    def number(shown):
        scale = {"k": 1e3, "m": 1e6, "b": 1e9}.get(shown[-1].lower(), 1)
        return float(shown.rstrip("kKmMbB").replace(",", "")) * scale
    models = {}
    for model, *counts, cost in USAGE_RE.findall(text):
        row = models.setdefault(model, dict.fromkeys(KINDS + ("cost",), 0))
        for kind, shown in zip(KINDS + ("cost",), counts + [cost]):
            row[kind] += number(shown)
    return models


def documented(folder, side):
    """The app state of a finished run, or None."""
    repo = folder / side / APP
    state = pipeline.load_state(repo)
    if not state or state["apps"].get(APP, {}).get("stage") != "done":
        return None
    return dt.load_json(pipeline.app_file(repo, APP))


def review(folder):
    if documented(folder, "new") is None:
        raise Stop("The new version hasn't finished its docs in %s yet." % (folder / "new" / APP))
    repo, out = folder / "review" / APP, folder / REVIEW
    shutil.rmtree(repo, ignore_errors=True)
    shutil.copytree(folder / "new" / APP, repo)         # its own copy: the reviewer must not change what was measured
    keys = [k for k in dt.load_json(pipeline.app_file(repo, APP))["sections"] if k not in review_rules.NOT_REVIEWED]
    plugin = folder / "plugin-new"
    prompt = pipeline.review_prompt(repo, APP, keys, out).replace(pipeline.SHARED.as_posix(), (plugin / "shared").as_posix())
    known = [(ROOT / CASE / "graders" / (name + ".md")).read_text(encoding="utf-8").split("---", 2)[2].strip() for name in KNOWN]
    prompt += ("\n\nYou get the sections of both guides here. Review each one.\n\nThese statements about the docs must be true. Check each one. "
               "Report a statement that isn't true as a finding with severity `high`:\n" + "\n".join("- " + s for s in known))
    task = pipeline.in_work(repo, "proof-review.md")
    host.write_text(task, prompt + "\n")
    print('Run this in a new terminal (Opus reads all %d sections):\n\n  cd "%s"\n  claude --plugin-dir "%s" --add-dir "%s" --agent app-docs:goldfish-reviewer "Do the review in %s"\n\nThen: proof.py compare "%s"'
          % (len(keys), repo, plugin, plugin, task.relative_to(repo).as_posix(), folder))


def serious_errors(folder):
    """What the review found, plus errors that the run itself published with a warning. None: not reviewed yet."""
    found = pipeline.read_result(folder / REVIEW, "findings")
    if found is None:
        return None
    return (["%s: %s (%s)" % (f.get("section"), f.get("problem"), f.get("evidence")) for f in review_rules.high(found)]
            + ["%s: published with a warning: %s" % (e["section"], e["text"]["en"]) for e in documented(folder, "new").get("open_errors", [])])


def short(tokens):
    return "%.2fM" % (tokens / 1e6) if tokens >= 1e6 else "%.0fk" % (tokens / 1e3)


def compare(folder):
    usage, levels = {}, {}
    for side in SIDES:
        app_state = documented(folder, side)
        if app_state is None:
            raise Stop("The %s version hasn't finished its docs in %s yet." % (side, folder / side / APP))
        models = read_usage((folder / side / "usage.txt").read_text(encoding="utf-8"))
        if not models:
            raise Stop("No usage found in %s. It must hold the lines below \"Usage by model\" of /usage." % (folder / side / "usage.txt"))
        usage[side] = {k: sum(m[k] for m in models.values()) for k in KINDS + ("cost",)}
        usage[side]["models"] = models
        usage[side]["tokens"] = sum(usage[side][k] for k in ("input", "output", "cache_write"))
        levels[side] = "%(full)d full, %(short)d short, %(list)d index" % flow_levels.counts(app_state["flows"])

    def row(name, values, show):
        less = " %+.0f%%" % (100 * (values[1] / values[0] - 1)) if values[0] else ""
        print("%-22s %14s %14s %8s" % (name, show(values[0]), show(values[1]), less))
    print("%-22s %14s %14s" % ("", "old %s" % version(folder, "old"), "new %s" % version(folder, "new")))
    row("Tokens", [usage[s]["tokens"] for s in SIDES], short)
    for kind in ("input", "output", "cache_write"):
        row("  " + kind.replace("_", " "), [usage[s][kind] for s in SIDES], short)
    row("Cache read", [usage[s]["cache_read"] for s in SIDES], short)
    row("Cost", [usage[s]["cost"] for s in SIDES], "${:.2f}".format)
    for model in sorted({m for s in SIDES for m in usage[s]["models"]}):
        row("  " + model, [usage[s]["models"].get(model, {}).get("cost", 0) for s in SIDES], "${:.2f}".format)
    print("Flows                  old: %s · new: %s\n" % (levels["old"], levels["new"]))
    saved = 1 - usage["new"]["tokens"] / usage["old"]["tokens"]
    print("Tokens: goal %s. %.0f%% fewer (goal: %.0f%%). Cache reads aren't counted. One run each, so some percent is chance."
          % ("met" if saved >= GOAL else "NOT met", 100 * saved, 100 * GOAL))
    errors = serious_errors(folder)
    if errors is None:
        print('Errors: not known. Run proof.py review "%s" first.' % folder)
    else:
        print("Errors: goal %s. %d serious." % ("NOT met" if errors else "met", len(errors)))
        print("".join("- %s\n" % e for e in errors), end="")


def main():
    host.print_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "review", "compare"):
        p = sub.add_parser(name)
        p.add_argument("folder", type=lambda text: Path(text).expanduser().resolve())
        if name == "prepare":
            p.add_argument("--old", default=OLD, metavar="COMMIT")
    args = parser.parse_args()
    try:
        prepare(args.folder, args.old) if args.cmd == "prepare" else {"review": review, "compare": compare}[args.cmd](args.folder)
    except Stop as why:
        print(why)
        sys.exit(1)


if __name__ == "__main__":
    main()
