"""Write an app's docs again from zero, and keep what people put into the old ones.

Kept: hand-written `app-docs:keep` blocks, the `manual` part of the facts file, the choice of full flows, and the ids of
the flows (so pages split per flow keep their Docmost address). The addresses of Docmost pages and the dev's answers
to agents are in files that a restart doesn't touch.

The old files are set aside in docs/.docgen/.work/restart/<app>/ until the new docs are finished.
"""
import shutil
from pathlib import Path

import docs_render
import docs_tool as dt


def _folder(repo, app_id):
    return dt._work(repo, "restart", app_id)


def _app_file(repo, app_id):
    return Path(repo) / dt.DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)


def set_aside(repo, app_id):
    """Take the app's old guides, diagrams, facts and state away, and remember what to keep. Does nothing when an
    interrupted restart already did, so new files are never taken for old ones. Returns the hand-written blocks,
    {"dev" or "op": {section id: [text]}}."""
    folder, state_file = _folder(repo, app_id), _app_file(repo, app_id)
    if not (folder / "kept.json").exists():
        app_state = dt.load_json(state_file)
        dt.save_json(folder / "kept.json", {
            "blocks": dt.keep_blocks(repo, app_state),
            "manual": docs_render.load_facts(repo, app_id).get("manual", {}),
            "flows": {f["id"]: f.get("label") for f in app_state.get("flows", [])}})
    docs, taken = Path(repo) / dt.DOCS_DIR, folder / "taken"
    for old in (docs / app_id, docs_render.facts_path(repo, app_id), dt._specs(repo, app_id), state_file):
        if old.exists() and not taken.exists():
            target = folder / "old" / old.relative_to(docs)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old), str(target))
    taken.touch()
    return dt.load_json(folder / "kept.json")["blocks"]


def in_progress(repo, app_id):
    return (_folder(repo, app_id) / "kept.json").exists()


def earlier_flows(repo, app_id):
    """{flow id: label} of the docs that were set aside, or {} when this isn't a restart."""
    return dt.load_json(_folder(repo, app_id) / "kept.json")["flows"] if in_progress(repo, app_id) else {}


def bring_back(repo, app_id, app_state, pick):
    """After the app agent wrote the new docs: put the manual facts back, and follow flows that got another id. `pick`
    (the app's `flow_pick` in state.json, or None) is changed in place. Returns the blocks under their new section ids."""
    kept = dt.load_json(_folder(repo, app_id) / "kept.json")
    if kept["manual"]:
        facts = docs_render.load_facts(repo, app_id)
        facts["manual"] = kept["manual"]
        dt.save_json(docs_render.facts_path(repo, app_id), facts)
    ids = {f["id"] for f in app_state.get("flows", [])}
    by_label = {f.get("label"): f["id"] for f in app_state.get("flows", [])}
    moved = {old: by_label[label] for old, label in kept["flows"].items() if old not in ids and label in by_label}
    for name in ("include", "exclude", "known"):
        if pick and pick.get(name):
            pick[name] = sorted({moved.get(f, f) for f in pick[name]})
    return {kind: {"app-flow/%s" % moved[sid[9:]] if sid.startswith("app-flow/") and sid[9:] in moved else sid: text for sid, text in blocks.items()}
            for kind, blocks in kept["blocks"].items()}


def finish(repo, app_id):
    shutil.rmtree(_folder(repo, app_id), ignore_errors=True)
