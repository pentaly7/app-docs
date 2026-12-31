"""The page above all services of a workspace: which services there are, who calls whom, which tables they share, and every
response code. Made from the start pages and the facts of the services, without an agent. One for each guide. A long list of
response codes has a page of its own.
"""
import docs_render as dr
import flow_levels
from page_facts import RESPONSES_PAGE, as_page_line, response_lists

WORDS = {
    "user": {
        "title": "Semua service: mulai dari mana?", "answer": "Halaman ini berisi %d service. Cari [response code](block:rc) yang diterima, atau pilih [service](block:services).",
        "services": ("Service apa saja yang ada?", ["Service", "Fungsi", "Memanggil", "Dipanggil oleh"]),
        "data-tables": ("Tabel mana yang dipakai beberapa service?", ["Tabel", "Service", "Setelah diubah", "SQL"]),
        "rc": "Apa arti response code yang diterima?",
        "none": "Tidak ada.", "same": "sama", "different": "berbeda, ikuti halaman service masing-masing"},
    "dev": {
        "title": "All services: where do you start?", "answer": "This page covers %d services. Pick a [service](block:services), or find the service behind a [response](block:rc).",
        "services": ("Which services exist?", ["Service", "What it does", "Calls", "Called by"]),
        "rc": "Which service returns each response?",
        "none": "None."}}


def drafts(services, guide, addresses):
    """{page name: its archify draft}. `services`: [{"service", "repo", "app_state", "facts", "calls": [service]}] in the
    order of the workspace. `addresses`: {service: URL of this guide}."""
    words = WORDS[guide]

    def named(services_):
        return ", ".join("[%s](%s)" % (s, addresses[s]) if s in addresses else "`%s`" % s for s in services_)

    def section(name, rows):
        heading, header = words[name]
        return ["", "## %s {#%s}" % (heading, name), ""] + [as_page_line(line) for line in dr.table_lines(header, rows, words["none"])]
    out = ["# %s {#all-services}" % words["title"], "", words["answer"] % len(services), "", '@answer span=12 scope="%s"' % ("User Guide" if guide == "user" else "Dev Guide")]
    out += section("services", [[named([s["service"]]), dr.start_answer(s["repo"], s["service"], guide)[2], named(s["calls"]) or "-",
                                 named([o["service"] for o in services if s["service"] in o["calls"]]) or "-"] for s in services])
    if guide == "user":
        out += section("data-tables", _shared_tables(services, named, words))
    start, page = response_lists(guide, _responses(services, guide, named), "Service")
    out += ["", "## %s {#rc}" % words["rc"], "", *start]
    return {name: "\n".join(lines) + "\n" for name, lines in (("index", out), (RESPONSES_PAGE, page)) if lines}


def _responses(services, guide, named):
    found = {}
    for s in services:
        flows = {f["id"] for f in flow_levels.active(s["app_state"].get("flows", []))}
        for flow_id, detail in s["facts"].get("flow_details", {}).items():
            for error in detail.get("errors", []) if flow_id in flows else []:
                when, cause = error.get("when") or {}, error.get("cause") or {}
                key = (error.get("caller_gets") or error.get("status") or "-", when.get("en", "") if guide == "dev" else cause.get("id") or when.get("id", ""))
                found.setdefault(key, {})[s["service"]] = True
    return [(*key, named(who)) for key, who in sorted(found.items())]


def _shared_tables(services, named, words):
    tables = {}
    for s in services:
        for table in (s["facts"].get("data") or {}).get("tables", []):
            tables.setdefault(table["name"].split(".")[-1].upper(), []).append((s["service"], table))
    rows = []
    for name, uses in sorted(tables.items()):
        if len(uses) > 1:
            same = len({dr.sql_key(table.get("ops")) for _, table in uses}) == 1
            after = " ".join("`%s`: %s" % (service, dr.id_text(table.get("refresh"))) for service, table in uses)
            rows.append(["`%s`" % name, named([service for service, _ in uses]), after, words["same" if same else "different"]])
    return rows
