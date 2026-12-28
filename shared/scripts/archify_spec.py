"""Turn app-docs diagram specs into archify's JSON, so agents keep writing one small format (references/diagrams-spec.md §13).

    convert("pay.flow", {"pay.flow": {...}, "shared.log": {...}})  ->  {"pay.flow.1.html": {...}, "pay.flow.2.html": {...}}

A long flowchart becomes several diagrams, linked to each other: archify puts a flow on one row, and the text of a long
one gets too small to read. It is split by the `phase` of its steps, or evenly without phases. Python 3.8+, stdlib only.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagram_layout import SpecError  # noqa: E402

# spec kind -> (archify type, which decides the color; icon, or None for the type's own)
KINDS = {
    "start": ("frontend", "start"), "ok": ("frontend", "success"), "err": ("security", "failure"), "decision": ("cloud", "decision"),
    "subflow": ("messagebus", "doc"), "external": ("external", None), "client": ("external", "person"),
    "db": ("database", None), "store": ("database", None), "file": ("database", "doc"), "object": ("database", "bucket"),
    "cache": ("database", "cache"), "queue": ("database", "queue"),
}
LEGEND = {"frontend": "Start / success", "backend": "Step", "cloud": "Decision", "security": "Stops with an error",
          "database": "Storage or queue", "external": "Outside the app", "messagebus": "Other diagram"}
ZONE_LEGEND = {"backend": "Part of the app", "database": "Storage or queue", "external": "Outside the app"}
STATES = {"ok": "success", "err": "failure", "initial": "start", "final": "neutral"}
LANES = {"main": "Main path", "side": "Other steps and systems", "continues": "Error, the flow continues", "stop": "Stops with an error"}
VALID_ID = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]*$")
# Steps on the happy path that stay readable. A part holds fewer: it also shows a box for the next part.
MAX_STEPS, MAX_STEPS_IN_PART = 8, 6
FIRST_ARROW_Y, ARROW_GAP = 200, 50
NOTE_CHARS, NOTE_LINE = 22, 13      # what fits on one line of a note between two neighbors, and its height


def convert(name, specs):
    """archify JSON for each HTML file of the diagram `name`: {file name: JSON}. Several files link to each other.

    specs: {diagram id: spec} of the whole app. The others are only used for links: a sub-flow box opens the diagram
    whose title is its label. Raises SpecError when this diagram's spec can't be drawn.
    """
    spec = specs[name]
    kind = spec.get("type")
    if kind == "flowchart":
        return _flowchart(name, spec, _link_targets(specs))
    page = name + ".html"
    if kind == "sequence":
        return {page: _sequence(name, spec, page)}
    if kind == "state":
        return {page: _lifecycle(name, spec, page)}
    if kind in ("dataflow", "structure"):
        return {page: _architecture(name, spec, page)}
    raise SpecError("%s: unknown diagram type %r (flowchart, dataflow, structure, state, sequence)" % (name, kind))


def _pages(name, phases):
    return [name + ".html"] if len(phases) < 2 else ["%s.%d.html" % (name, i + 1) for i in range(len(phases))]


def _link_targets(specs):
    """{title: first page of that diagram}"""
    targets = {}
    for name, spec in specs.items():
        try:
            phases = _phases(name, spec)[0] if spec.get("type") == "flowchart" else []
        except SpecError:       # another agent may still be writing it, and reports it itself
            continue
        targets[_plain(spec.get("title", name))] = _pages(name, phases)[0]
    return targets


def _phases(name, spec):
    """(phase names, {spine step: index of its phase}). Without phases in the spec, a part is named after its first step."""
    spine = [n for n in spec.get("nodes", []) if n.get("spine")]
    if not any(n.get("phase") for n in spine):
        parts = 1 if len(spine) <= MAX_STEPS else -(-len(spine) // MAX_STEPS_IN_PART)
        home = {n["id"]: i * parts // len(spine) for i, n in enumerate(spine)}
        firsts = [next(n for n in spine if home[n["id"]] == part) for part in range(parts)] if spine else []
        return [_split_label(n.get("label", n["id"]))[0] for n in firsts], home
    missing = [n["id"] for n in spine if not n.get("phase")]
    if missing:
        raise SpecError("%s: give every spine step a phase, or none. Missing: %s" % (name, ", ".join(missing)))
    order = []
    for n in spine:
        if order and n["phase"] == order[-1]:
            continue
        if n["phase"] in order:
            raise SpecError("%s: the steps of phase \"%s\" don't follow each other on the spine" % (name, n["phase"]))
        order.append(n["phase"])
    return order, {n["id"]: order.index(n["phase"]) for n in spine}


def _plain(title):
    return title.replace("▶", "").split("\n")[0].strip().lower()


def _split_label(label):
    first, _, rest = label.replace("▶", "").strip().partition("\n")
    return first, rest.replace("\n", " ")


def _meta(title, page, legend):
    return {"title": title, "output": page, "locale": "en", "quality_profile": "standard", "feedback_links": False,
            "legend": {"entries": {key: {"label": label} for key, label in legend.items()}}}


def _graph(name, spec):
    """(nodes by id without the notes, their archify ids, {node id: its note}, edges)"""
    nodes = {n["id"]: n for n in spec["nodes"] if n.get("kind") != "note"}
    ids = {nid: nid if VALID_ID.match(nid) else "node-%d" % i for i, nid in enumerate(nodes)}
    notes = {}
    for n in spec["nodes"]:
        if n.get("kind") == "note" and n.get("note_for"):
            notes.setdefault(n["note_for"], []).append(" ".join(n.get("label", "").split()))
    edges = spec.get("edges", [])
    for e in edges:
        if e["from"] not in nodes or e["to"] not in nodes:
            raise SpecError("%s: edge refers to an unknown node: %s -> %s" % (name, e["from"], e["to"]))
    return nodes, ids, {nid: "; ".join(texts) for nid, texts in notes.items()}, edges


# ---------------------------------------------------------------- flowcharts

def _flowchart(name, spec, link_targets):
    nodes, ids, notes, edges = _graph(name, spec)
    phases, home_of_spine = _phases(name, spec)
    phases = phases or [""]
    pages = _pages(name, phases)
    spine = [nid for nid, n in nodes.items() if n.get("spine")]
    home = _home_parts(nodes, edges, home_of_spine)
    ends = {nid for nid, n in nodes.items() if not n.get("spine")} - {e["from"] for e in edges}
    continues = {e["from"] for e in edges if e.get("kind") == "rejoin"}

    def lane(nid):
        if nid in spine:
            return "main"
        return "stop" if nodes[nid].get("kind") == "err" else "continues" if nid in continues else "side"

    out = {}
    for part, phase in enumerate(phases):
        drawn, arrows, links = {}, [], {}

        def show(nid):
            label, detail_line = _split_label(nodes[nid].get("label", nid))
            box = _box(ids[nid], nodes[nid].get("kind", "step"), label, detail_line)
            box["lane"] = lane(nid)
            if notes.get(nid):
                box["detail"] = notes[nid]
            if nodes[nid].get("kind") == "subflow":
                target = link_targets.get(_plain(label)) or link_targets.get(_plain(label.split(":")[0]))
                if target:
                    box["href"] = target
            drawn[nid] = box
            return box["id"]

        def link(other, toward, box_lane):
            """The box that stands for a step in another part."""
            key = (other, toward)
            if key not in links:
                first = toward and toward == next(nid for nid in spine if home[nid] == other)
                label = phases[other] if first or not toward else _split_label(nodes[toward].get("label", toward))[0]
                if box_lane == "main":
                    label = "Next: " + label
                place = "in part %d of %d" % (other + 1, len(phases))
                links[key] = dict(_box("part-%d-%d" % (other + 1, len(links) + 1), "subflow", label, place), lane=box_lane, href=pages[other])
            return links[key]["id"]

        for nid in nodes:
            if home[nid] == part:
                show(nid)
        main = [ids[nid] for nid in spine if home[nid] == part]
        for e in edges:
            source, target = e["from"], e["to"]
            happy = source in spine and target in spine and spine.index(target) == spine.index(source) + 1
            if home[source] == part:
                if home[target] == part or target in ends:      # an end can be reached from several parts, and each shows it
                    to = drawn[target]["id"] if target in drawn else show(target)
                else:
                    to = link(home[target], target, "main" if happy else "continues")
                    main += [to] if happy else []
                arrows.append(_arrow(e, ids[source], to, happy, lane(target) == "stop"))
            elif home[target] == part and target not in ends and not happy:
                arrows.append(_arrow({"kind": e.get("kind")}, link(home[source], None, "continues"), ids[target], False, False))
        boxes = list(drawn.values()) + list(links.values())
        title = spec.get("title", name)
        meta = _meta(title if len(phases) == 1 else "%s, part %d of %d: %s" % (title, part + 1, len(phases), phase), pages[part],
                     {t: LEGEND[t] for t in sorted({b["type"] for b in boxes})})
        if part:
            meta["parentHref"] = pages[part - 1]
        out[pages[part]] = {
            "schema_version": 2, "diagram_type": "workflow", "meta": meta, "layout": {"mode": "auto"},
            "lanes": [dict(id=key, label=label, **({"variant": "exception"} if key == "stop" else {}))
                      for key, label in LANES.items() if key in {b["lane"] for b in boxes}],
            "nodes": boxes, "edges": _unique(arrows)}
        pairs = {(a["from"], a["to"]) for a in arrows}
        if len(main) > 1 and all(step in pairs for step in zip(main, main[1:])):    # archify refuses a main path with a gap, such as a fork
            out[pages[part]]["mainPath"] = main
    return out


def _home_parts(nodes, edges, home_of_spine):
    """{node id: index of the part that shows it}. A step beside the spine belongs to the first part that leads to it."""
    home, waiting = dict(home_of_spine), list(home_of_spine)
    while waiting:
        source = waiting.pop(0)
        for e in edges:
            if e["from"] == source and e["to"] not in home:
                home[e["to"]] = home[source]
                waiting.append(e["to"])
    return {nid: home.get(nid, 0) for nid in nodes}


def _box(box_id, kind, label, second_line):
    archify_type, icon = KINDS.get(kind, ("backend", None))
    box = {"id": box_id, "type": archify_type, "label": label}
    if second_line:
        box["sublabel"] = second_line
    if icon:
        box["icon"] = icon
    return box


def _arrow(edge, source, target, happy, stops):
    arrow = {"from": source, "to": target}
    if edge.get("label"):
        arrow["label"] = edge["label"].replace("\n", " ")
    if stops:
        arrow.update(role="error", variant="security")
    elif happy:
        arrow["variant"] = "emphasis"
    elif edge.get("kind") in ("rejoin", "async", "external"):
        arrow["variant"] = "dashed"
    return arrow


def _unique(arrows):
    return [a for i, a in enumerate(arrows) if a not in arrows[:i]]


# ---------------------------------------------------------------- structure and data flow

def _architecture(name, spec, page):
    nodes, ids, notes, edges = _graph(name, spec)
    boxes = []
    for nid, n in nodes.items():
        box = _box(ids[nid], n.get("kind", "step"), *_split_label(n.get("label", nid)))
        if notes.get(nid):
            box["detail"] = notes[nid]
        boxes.append(box)
    arrows = []
    for e in edges:
        arrow = _arrow(e, ids[e["from"]], ids[e["to"]], e.get("kind") == "success", e.get("kind") == "error")
        arrow.pop("role", None)     # only a workflow has it
        arrows.append(arrow)
        if e.get("both"):           # archify has no arrow with two heads: "inquiry / reply" becomes one arrow for each
            there, slash, back = arrow.get("label", "").rpartition(" / ")
            answer = dict(arrow, **{"from": arrow["to"], "to": arrow["from"], "label": back})
            if slash:
                arrow["label"] = there
            else:
                del answer["label"]
            arrows.append(answer)
    zones = [{"kind": "region", "label": z.get("label", z["id"]), "wraps": [ids[nid] for nid, n in nodes.items() if n.get("zone") == z["id"]]}
             for z in spec.get("zones", [])]
    legend = {t: ZONE_LEGEND.get(t, LEGEND[t]) for t in sorted({b["type"] for b in boxes})}
    return {"schema_version": 1, "diagram_type": "architecture", "meta": _meta(spec.get("title", name), page, legend), "layout": {"mode": "auto"},
            "components": boxes, "boundaries": [z for z in zones if z["wraps"]], "connections": _unique(arrows)}


# ---------------------------------------------------------------- states

def _lifecycle(name, spec, page):
    nodes, ids, notes, edges = _graph(name, spec)
    first = next((nid for nid, n in nodes.items() if n.get("kind") == "initial"), next(iter(nodes), None))
    # archify marks the first state and the end states itself, so a dot of the spec goes, unless it says more than that
    for nid in [nid for nid, n in nodes.items() if n.get("kind") in ("initial", "final")]:
        own = [e for e in edges if nid in (e["from"], e["to"])]
        if any(e.get("label") for e in own) or (nid == first and len(own) != 1):
            continue
        if nid == first:
            first = own[0]["to"]
        del nodes[nid]
        edges = [e for e in edges if e not in own]
    path = _happy_states(nodes, edges, first) if nodes else []
    if len(path) < 2:
        raise SpecError("%s: a state diagram needs a transition from its first state" % name)
    states = []
    for nid, n in nodes.items():
        label, second_line = _split_label(n.get("label") or {"initial": "Start", "final": "End"}.get(n.get("kind"), nid))
        state = {"id": ids[nid], "type": "start" if nid == first else STATES.get(n.get("kind"), "active"), "label": label}
        if second_line:
            state["sublabel"] = second_line
        if notes.get(nid):
            state["detail"] = notes[nid]
        states.append(state)
    arrows = [_arrow(e, ids[e["from"]], ids[e["to"]], (e["from"], e["to"]) in set(zip(path, path[1:])), False) for e in edges]
    return {"schema_version": 3, "diagram_type": "lifecycle", "meta": _meta(spec.get("title", name), page, {}),
            "mainPath": [ids[nid] for nid in path], "states": states, "transitions": _unique(arrows)}


def _happy_states(nodes, edges, first):
    """The way from `first` to the good end that is the most steps away: archify draws it as the main row."""
    def ways(usable):
        """{state: shortest way to it}, nearest first"""
        found, waiting = {first: [first]}, [first]
        while waiting:
            here = waiting.pop(0)
            for e in usable:
                if e["from"] == here and e["to"] not in found:
                    found[e["to"]] = found[here] + [e["to"]]
                    waiting.append(e["to"])
        return found

    own = [e for e in edges if e.get("kind") != "external" and nodes[e["to"]].get("kind") != "err"]
    found = ways(own) if any(e["from"] == first for e in own) else ways(edges)
    good = [way for nid, way in found.items() if nodes[nid].get("kind") == "ok"]
    return max(good or found.values(), key=len)


# ---------------------------------------------------------------- sequences

def _sequence(name, spec, page):
    steps, phases = [], []      # steps: (step, its condition); phases: (name, first step, step after the last)

    def walk(items, conditions):
        for step in items:
            if "phase" in step:
                start = len(steps)
                walk(step.get("steps", []), conditions)
                phases.append((step["phase"], start, len(steps)))
            elif "frame" in step:
                walk(step.get("steps", []), conditions + [_condition(step)])
                for other in step.get("else", []):
                    walk(other.get("steps", []), conditions + [_condition(other)])
            else:
                steps.append((step, ", ".join(c for c in conditions if c)))
    walk(spec.get("steps", []), [])

    # archify has no free notes, and before 3.5.0 no arrow from a system to itself: both become the note of the arrow before them
    messages, shown_at, early = [], {}, []
    number = 0      # as in the draw.io drawing: the story under the diagram refers to it, and it counts self-messages too
    for i, (step, condition) in enumerate(steps):
        number += "from" in step
        if "from" not in step or step["from"] == step["to"]:
            text = step.get("note") or step.get("label", "")
            if "from" in step:
                text = "%d. %s%s" % (number, condition + ": " if condition else "", text)
            (messages[-1]["note"] if messages else early).append(" ".join(text.split()))
            continue
        kind = step.get("kind", "sync")
        message = {"from": step["from"], "to": step["to"], "label": "%d. %s" % (number, step.get("label", "").replace("\n", " ") or kind),
                   "variant": {"reply": "return", "error": "security", "async": "dashed"}.get(kind, "emphasis"),
                   "note": early + ([condition] if condition else [])}
        early = []
        shown_at[i] = message
        messages.append(message)
    if not messages:
        raise SpecError("%s: a sequence needs an arrow between two participants" % name)
    y = FIRST_ARROW_Y
    for message in messages:
        message["note"] = "; ".join(message["note"])
        message["y"] = y
        y += ARROW_GAP + _note_height(message["note"])
        if not message["note"]:
            del message["note"]

    segments = []
    for label, start, stop in phases:
        own = [shown_at[i] for i in range(start, stop) if i in shown_at]
        if own:
            segments.append({"label": label, "from": own[0]["y"] - 24, "to": own[-1]["y"] + 14 + _note_height(own[-1].get("note", ""))})
        elif segments:      # its steps became notes of the phase before it
            segments[-1]["label"] += " + " + label
    people = []
    for p in spec["participants"]:
        label, second_line = _split_label(p.get("label", p["id"]))
        people.append(_box(p["id"], p.get("kind", "step"), label, second_line))
    ids = {p["id"]: p["id"] if VALID_ID.match(p["id"]) else "node-%d" % i for i, p in enumerate(people)}
    for person in people:
        person["id"] = ids[person["id"]]
    for message in messages:
        for end in ("from", "to"):
            if message[end] not in ids:
                raise SpecError("%s: unknown participant %s" % (name, message[end]))
            message[end] = ids[message[end]]
    legend = {"security": "error"} if any(m["variant"] == "security" for m in messages) else {}
    return {"schema_version": 1, "diagram_type": "sequence", "meta": _meta(spec.get("title", name), page, legend),
            "participants": people, "segments": segments, "messages": messages}


def _condition(block):
    text = block.get("label", "").strip().strip("[]")
    if not text or text.lower() in ("else", "otherwise"):
        return text.lower()
    return ("repeat: " if block.get("frame") == "loop" else "if ") + text


def _note_height(note):
    return NOTE_LINE * (len(note) // NOTE_CHARS + 2) if note else 0
