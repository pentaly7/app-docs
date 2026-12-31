"""How much of the guides each flow gets, and which flows share one page. Only this file knows the rule.

The app agent states facts about a flow (apps/<app>.json): `effects`, what the flow does, and `same_as`, the id of
a flow that runs the same steps on other data. From them comes the flow's `level`:

    full    a page reviewed by Opus: flows that move money, make a change a person can't easily reverse, or call another
            system; the riskiest FULL_LIMIT of the app, unless the dev chose others
    short   a smaller page, with the same two diagrams: every other flow
    list    no page of its own: flows documented on the page of one with the same steps
"""
FULL_LIMIT = 15
RISKS = {"money": 4, "irreversible": 2, "external": 1}      # weight: which risky flows come first when they pass the limit
EFFECTS = set(RISKS) | {"write", "logic"}


def level(flow):
    """"full", "short" or "list". Flows of docs from before 3.5.0 have `important` instead."""
    return flow.get("level") or ("full" if flow.get("important") else "list")


def is_new(flow):
    """No level was given yet, now or by an older version."""
    return "level" not in flow and "important" not in flow


def active(flows):
    return [f for f in flows if f.get("status", "active") == "active"]


def _risks(flow):
    return set(flow.get("effects", [])) & set(RISKS)


def lead_id(flow, flows):
    """The id of the flow that this one is documented with: its own, unless `same_as` names an active flow that
    stands alone and has the same risks (a transfer isn't "the same steps" as an edit of a name)."""
    lead = next((f for f in active(flows) if f["id"] == flow.get("same_as") and f["id"] != flow["id"] and not f.get("same_as")), None)
    return lead["id"] if lead and _risks(lead) == _risks(flow) else flow["id"]


def has_page(flow, flows):
    return lead_id(flow, flows) == flow["id"]


def similar(flow, flows):
    """The other active flows that this flow's page documents, in index order."""
    return [f for f in active(flows) if f["id"] != flow["id"] and lead_id(f, flows) == flow["id"]]


def section_record(flow, flows):
    """What to keep with a written page, for `needs_rewrite`."""
    return {"level": level(flow), "similar": [f["id"] for f in similar(flow, flows)]}


def needs_rewrite(flow, flows, section):
    """Is the flow's page (`section`: its record in the app state, or None) missing, written for another level, or without a
    similar flow that joined later? Says nothing about code changes: drift does."""
    if section is None:
        return True
    return section.get("level", level(flow)) != level(flow) or bool({f["id"] for f in similar(flow, flows)} - set(section.get("similar", [])))


def risky_short(flows):
    """Flows that the rule would make full, but that got a short page: over the limit, or the dev's choice."""
    return [f for f in active(flows) if level(f) == "short" and _risks(f)]


def suggest_full(flows, keep_levels=False):
    """Ids of the flows for the full level by the rule. With `keep_levels`, flows that have a level keep it, and only
    new ones are added while the app is under the limit."""
    leads = [f for f in active(flows) if lead_id(f, flows) == f["id"]]
    kept = [f["id"] for f in leads if keep_levels and level(f) == "full"]
    risky = [f for f in leads if _risks(f) and (is_new(f) or not keep_levels)]
    risky.sort(key=lambda f: -sum(RISKS[r] for r in _risks(f)))
    return set(kept + [f["id"] for f in risky[:max(0, FULL_LIMIT - len(kept))]])


def set_levels(flows, full):
    """Give every active flow its level: full for these ids (for a flow on another one's page: that one), and by
    the rule for the rest."""
    full = {lead_id(f, flows) for f in active(flows) if f["id"] in full}
    for flow in active(flows):
        if flow["id"] in full:
            made = "full"
        elif not has_page(flow, flows):
            made = "list"
        else:
            made = "short"
        flow["level"] = made
        flow.pop("important", None)
    for flow in active(flows):
        if flow["level"] != "full":                 # a shared part is drawn on the page of a full flow
            for sub in flow.pop("subflows_owned", []):
                heir = next((f for f in active(flows) if f["level"] == "full" and sub in f.get("subflows_used", [])), None)
                if heir:
                    heir["subflows_used"].remove(sub)
                    heir.setdefault("subflows_owned", []).append(sub)


def counts(flows):
    """{"full": n, "short": n, "list": n} of the active flows."""
    levels = [level(f) for f in active(flows)]
    return {name: levels.count(name) for name in ("full", "short", "list")}
