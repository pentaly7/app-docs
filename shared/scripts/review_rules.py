"""Who reviews which section, and what happens to an error that stays. Only this file knows the rules.

Opus (goldfish-reviewer) reads the sections of full flows and the data guide, where an error costs money or data.
Sonnet (section-reviewer) reads the rest; a high finding of Sonnet sends that section to Opus. After the fix, Opus
checks the high findings again. An error that ROUNDS fixes didn't solve goes into the app state (`open_errors`): its
section is published with a warning, and SQL that it touches isn't published.
"""
import re

import docs_tool as dt
import flow_levels

DEEP, QUICK = "goldfish-reviewer", "section-reviewer"
MAX_SECTIONS = 20               # per reviewer: more code than this doesn't fit one context
ROUNDS = 2                      # fixes of a high finding before it is published with a warning
DATA_KEY = "op:%s" % dt.DATA_SECTION
NOT_REVIEWED = {"op:owners"}    # a script writes it from CODEOWNERS
# facts file part → the section that shows it; flow_details belong to their flow
FACT_SECTIONS = {"config": "setup", "config_loaded_at": "setup", "flows": "app-flow", "storage": "data-flow", "logs": "log-index",
                 "metrics": "alerts", "alerts": "alerts", "common_errors": "troubleshooting", "glossary": "glossary", "notes": "dev-notes",
                 "data": dt.DATA_SECTION}
UNCLEAR = {"en": "Part of this section doesn't match the code.", "id": "Ada bagian di sini yang tidak sesuai dengan kode aplikasi."}


# ---------------------------------------------------------------- who reviews what

def assignments(keys, flows):
    """[(agent, [section key])] for these sections ("dev:setup", "op:alerts"). A User Guide section whose Dev Guide
    twin is reviewed too is left out: both render from the same facts, and a script compares the two."""
    keys = [k for k in keys if k not in NOT_REVIEWED and not (k.startswith("op:") and "dev:" + k[3:] in keys)]
    full = {"app-flow/%s" % f["id"] for f in flows if flow_levels.level(f) == "full"}
    deep = [k for k in keys if k == DATA_KEY or k.split(":", 1)[1] in full]
    out = []
    for agent, mine in ((DEEP, deep), (QUICK, [k for k in keys if k not in deep])):
        out += [(agent, mine[i:i + MAX_SECTIONS]) for i in range(0, len(mine), MAX_SECTIONS)]
    return out


def section_of(finding):
    """The id of the section a finding is about, also when it names a place in the facts file."""
    place = finding.get("section") or ""
    if place.startswith("facts:"):
        parts = re.split(r"[.\[]", place[6:])
        if parts[0] == "flow_details" and len(parts) > 1:
            return "app-flow/%s" % parts[1]
        return FACT_SECTIONS.get(parts[0], "overview")
    return re.sub(r"^(dev|op|both):", "", place)


def high(findings):
    return [f for f in findings if f.get("severity") == "high"]


def doubtful(quick, keys):
    """Of these section keys, the ones where Sonnet has a high finding: Opus reviews them next."""
    sections = {section_of(f) for f in high(quick)}
    return [k for k in keys if k.split(":", 1)[1] in sections]


def merge(deep, quick, sent):
    """One findings list with ids of its own. In the sections sent to Opus (`sent`), its findings are in `deep` and
    replace Sonnet's high ones."""
    sections = {k.split(":", 1)[1] for k in sent}
    kept = [f for f in quick if f.get("severity") != "high" or section_of(f) not in sections]
    return [dict(f, id="F%d" % n) for n, f in enumerate(deep + kept, 1)]


def still_open(findings, results):
    """The findings that the second check didn't confirm as solved, with its reason and warning text."""
    told = {r.get("id"): r for r in results}
    return [dict(f, why=told.get(f["id"], {}).get("why"), warning=told.get(f["id"], {}).get("warning"))
            for f in findings if told.get(f["id"], {}).get("fixed") is not True]


# ---------------------------------------------------------------- errors that stay

def record_open(app_state, reviewed, findings, facts):
    """Replace the open errors of the reviewed sections with these findings."""
    sections = {k.split(":", 1)[1] for k in reviewed}
    errors = [e for e in app_state.get("open_errors", []) if e["section"] not in sections]
    number = max([int(e["id"][1:]) for e in errors] + [0])
    for finding in findings:
        number += 1
        errors.append(_open_error("E%d" % number, finding, facts))
    app_state["open_errors"] = errors
    if not errors:
        del app_state["open_errors"]


def _open_error(error_id, finding, facts):
    warning = finding.get("warning") or {}
    text = {"en": warning.get("en") or finding.get("problem") or UNCLEAR["en"], "id": warning.get("id") or UNCLEAR["id"]}
    if dt.CODE_REF_RE.search(text["id"]):           # the User Guide never names code
        text["id"] = UNCLEAR["id"]
    both = finding.get("target") == "facts" or finding.get("doc") not in ("dev", "op")
    error = {"id": error_id, "section": section_of(finding), "docs": ["dev", "op"] if both else [finding["doc"]], "text": text,
             "evidence": finding.get("evidence")}
    if error["section"] == dt.DATA_SECTION:
        error["no_sql"] = _touched_sql(finding, (facts.get("data") or {}).get("tables", []))
    return error


def _touched_sql(finding, tables):
    """[{"table", "ops"}] whose SQL an open error makes unsafe: one change when the finding names it, every change of a
    table when it only names the table (a wrong key or column is in all of them), and every table when it names none."""
    place = finding.get("section") or ""
    number, op = re.search(r"tables\[(\d+)\]", place), re.search(r"\.ops\.(\w+)", place)
    if number and int(number.group(1)) < len(tables):
        named = [tables[int(number.group(1))]["name"]]
    else:
        said = "%s %s" % (finding.get("problem"), finding.get("fix"))
        named = [t["name"] for t in tables if re.search(r"(?<!\w)%s(?!\w)" % re.escape(t["name"]), said, re.I)] or [t["name"] for t in tables]
    ops = [op.group(1)] if op and op.group(1) in dt.DATA_OPS else list(dt.DATA_OPS)
    return [{"table": name, "ops": ops} for name in named]


def errors_in(app_state, kind, section):
    """The open errors to show in this section of the "dev" or "op" guide."""
    return [e for e in app_state.get("open_errors", []) if e["section"] == section and kind in e["docs"]]


def unsafe_sql(app_state, table):
    """{change: open error} for the SQL of a table that must not be published."""
    return {op: e for e in app_state.get("open_errors", []) for use in e.get("no_sql", [])
            if use["table"].split(".")[-1].upper() == table.split(".")[-1].upper() for op in use["ops"]}
