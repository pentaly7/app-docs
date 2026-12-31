"""An app's facts on the pages of one guide. Each fact is written once, in the facts file; a draft only says where a table goes:

    @from-facts config

The tables are those of docs_render.py, plus five that need the pages: `erd`, `deployment`, `response-codes` (every error of every flow, with a
link to its page), `log-index` with such links, and `data-tables`. The User Guide's data pages, the ERD, the steps to
production and the page with a long list of responses have no draft: they are made here. Which table goes where: references/page-guide.md. Used by guide_pages.py.
"""
import re
from typing import NamedTuple, Optional

import deployment
import docs_render as dr
import docs_tool as dt
import erd
import flow_levels
import messages
import page_files
import review_rules

# The start page begins with these sections, in this order, whatever the order in its draft. The others follow.
START_ORDER = ["config", "flows", "data-tables", "rc", "logs"]
DATA_PAGE = "data"
RESPONSES_PAGE = "all-responses"
RESPONSES_ON_START_PAGE = 10    # a longer list has a page of its own
LINE_RE = re.compile(r"^@from-facts[ \t]+(\S+)[ \t]*$")
MARK_RE = re.compile(r'^@callout\b.*\btitle="(Unverified|Contradiction|Security finding)"')
MARKS = {"notes:unverified": "Unverified", "notes:contradictions": "Contradiction", "notes:security": "Security finding"}
KIND = {"user": "op", "dev": "dev"}
APP_LINK_RE = re.compile(r"\[([^\]]+)\]\(app:([\w.-]+)\)")
WRITTEN_FROM = {"user": "Halaman ini ditulis dari kode aplikasi di commit %s (%s).", "dev": "Written from the code at commit %s (%s)."}
# Every one of these is on some page of the guide, so no fact gets lost.
SHOWN = {"user": dr.REQUIRED["op"] + ["response-codes", "data-tables", "deployment"], "dev": dr.REQUIRED["dev"] + ["response-codes", "erd", "deployment"]}
# An operator who builds from source deploys something that nobody released
BUILD_RE = re.compile(r"(?<![\w-])(?:go (?:build|install|run)|\./mvnw|mvn|\./gradlew|gradle|(?:npm|yarn|pnpm) (?:run build|build|ci|install)|docker build|docker[ -]compose (?:build|up\b.*--build)|"
                      r"make (?:build|all|install)|ant (?:build|war|jar|dist)|composer install|dotnet (?:build|publish|run)|cargo (?:build|run)|git (?:clone|pull))\b")


class Line(NamedTuple):
    text: str
    where: str              # what a person opens to correct it: a line of the draft, or a table of the facts file
    from_facts: bool
    commit: Optional[str]   # what its code references are about; None: the files on disk


class GuideFacts:
    """The facts of one app for its "user" or "dev" guide. `drafts`: {page name: text} of the pages that people or agents wrote.
    `addresses`: {app id: URL} of the same guide of other apps. A link to an app without an address becomes plain text."""

    def __init__(self, repo, app_id, guide, drafts, addresses=None):
        path = repo / dt.DOCS_DIR / ".docgen" / "apps" / ("%s.json" % app_id)
        self.guide, self.drafts, self._addresses = guide, drafts, addresses or {}
        self.app_state = dt.load_json(path) if path.exists() else {"app_id": app_id}
        self.facts = dr.load_facts(repo, app_id)
        self.ctx = _Context(repo, self.app_state, KIND[guide], self._place)
        self._made = {_data_page(table): table for table in self._data_tables()}
        self._responses, self._responses_page = response_lists(guide, self._response_rows(), "Flow")
        self._erd = erd.Erd(self.facts, erd.definitions(repo, app_id, self.app_state.get("root", "."))) if guide == "dev" else None
        self._deployment = deployment.Deployment(repo, app_id, guide)
        self._script_pages = {name: ("facts erd", lines) for name, lines in (self._erd.pages if self._erd else {}).items()}
        if self._deployment.page:
            self._script_pages[deployment.PAGE] = (deployment.path(".", app_id).as_posix(), self._deployment.page)
        self.pages = sorted({*drafts, *self._made, *self._script_pages, *([DATA_PAGE] if self._made else []), *([RESPONSES_PAGE] if self._responses_page else [])})

    def lines(self, page):
        """The full draft of a page, tables included: ([Line], [problems])."""
        if page == RESPONSES_PAGE and self._responses_page:
            problems = ["this page is made from the facts: delete its draft"] if page in self.drafts else []
            return [Line(text, "facts flow_details", True, None) for text in self._responses_page], problems
        if page in self._script_pages:
            where, texts = self._script_pages[page]
            problems = ["a script makes this page from %s: delete its draft" % where] if page in self.drafts else []
            return _made_lines(texts, where), problems + (self._deployment.problems() if page == deployment.PAGE else [])
        if page == DATA_PAGE and self._made or page in self._made:
            texts = self._data_table_page(self._made[page]) if page in self._made else DATA_START + self._table("data-tables") + DATA_ORDER
            problems = ["this page is made from the facts: delete its draft"] if page in self.drafts else []
            return [Line(text, "facts data", True, None) for text in self._with_errors(texts, dt.DATA_SECTION, page == DATA_PAGE)], problems
        lines, problems, errors, texts = [], [], {}, self.drafts[page].splitlines()
        starts = dict(page_files.sections(page, texts, dt.flow_ids(self.app_state)))
        section, commit, in_code, by_hand = None, None, False, False
        for number, text in enumerate(texts, start=1):
            if number - 1 in starts:
                section = starts[number - 1]
                commit = dt.refs_commit(self.app_state.get("sections", {}).get("dev:%s" % section)) if self.guide == "dev" else None
                errors = [] if dt.flow_ids(self.app_state) and page_files.flow_of(page, dt.flow_ids(self.app_state)) not in (None, page) else self._errors(section)
            if dt.KEEP_START_RE.match(text.strip()) or dt.KEEP_END_RE.match(text.strip()):
                by_hand = bool(dt.KEEP_START_RE.match(text.strip()))
                continue
            where, marker = "line %d" % number, LINE_RE.match(text)
            in_code ^= text.startswith("```")
            if marker:
                block, _, flow_id = marker.group(1).partition(":")
                if block == "messages":
                    problems += ["facts flow_details.%s.messages: %s" % (flow_id, problem) for problem in messages.problems(self._messages(flow_id))]
                try:
                    lines += [Line(row, "%s, facts %s" % (where, marker.group(1)), True, None) for row in self._table(marker.group(1))]
                except KeyError:
                    problems.append("%s: there is no table %s (page-guide.md §7)" % (where, marker.group(1)))
                continue
            if text.startswith("@erd ") and not in_code:
                problems.append("%s: a script draws the ERD, with all columns. Write `@from-facts erd` instead" % where)
            if self.guide == "user" and not by_hand and BUILD_RE.search(text):
                problems.append("%s: an operator doesn't build from source. Leave `%s` out: `@from-facts deployment` shows how a release gets to production" % (where, BUILD_RE.search(text).group(0)))
            if by_hand and not in_code:         # the person doesn't know archify's rules
                text = as_page_line(text)
            text = APP_LINK_RE.sub(lambda link: "[%s](%s)" % (link.group(1), self._addresses[link.group(2)]) if link.group(2) in self._addresses else link.group(1), text)
            linked = dt._link_refs(text, self.ctx.base, commit, self.ctx.repo) if commit and self.ctx.base and not in_code else text
            lines.append(Line(linked, where, False, commit))
            if errors and page_files.HEADING_RE.match(text):
                lines += [Line(row, where, True, None) for row in errors]
                errors = []
        if page in self._flows() and self._messages(page) and "@from-facts messages:%s" % page not in map(str.strip, texts):
            problems.append("the page doesn't show its example: add the section `messages` with `@from-facts messages:%s` (page-guide.md §3)" % page)
        return _start_order(lines) if page == page_files.START_PAGE else lines, problems

    def written_from(self, page):
        """A line that says which commit a page was written from: the oldest one of its sections. "" when that isn't recorded."""
        if page in self._script_pages:
            return ""
        texts = self.drafts.get(page)
        ids = self._made_from(page) if texts is None else {section for _, section in page_files.sections(page, texts.splitlines(), dt.flow_ids(self.app_state))}
        records = [self.app_state.get("sections", {}).get("%s:%s" % (self.ctx.kind, section), {}) for section in ids]
        if not records or not all(record.get("sha") for record in records):
            return ""
        oldest = min(records, key=lambda record: record.get("date") or "")
        return WRITTEN_FROM[self.guide] % (oldest["sha"][:8], ", ".join(filter(None, [oldest.get("branch"), oldest.get("date")])))

    def _made_from(self, page):
        return ["app-flow/%s" % f["id"] for f in self._flows().values() if self._place(f)] if page == RESPONSES_PAGE else [dt.DATA_SECTION]

    def flow_problems(self, page):
        """What a flow's page must have and hasn't."""
        missing = page_files.missing_diagrams(self.drafts[page]) if page in self._flows() else []
        return ["the page has no @%s: every flow has a sequence and a workflow (page-guide.md §3)" % name for name in missing]

    def _errors(self, section):
        """A callout for each error of the section that two corrections didn't solve."""
        out = []
        for error in review_rules.errors_in(self.app_state, self.ctx.kind, section):
            text = dr.ERROR_TEXT[self.ctx.kind] % error["text"][self.ctx.lang].rstrip(".")
            out += ["", '@callout id=known-error-%s level=warning title="%s"' % (error["id"].lower(), dr.ERROR_TITLE[self.ctx.kind]), "| %s |" % text.replace("|", "\\|"), ""]
        return out

    def _with_errors(self, texts, section, shown):
        first = next(i for i, text in enumerate(texts) if page_files.HEADING_RE.match(text)) + 1
        return texts[:first] + self._errors(section) + texts[first:] if shown else texts

    def not_shown(self):
        """The tables of the facts file that no page of the guide shows."""
        shown = {found.group(1) for text in self.drafts.values() for found in map(LINE_RE.match, text.splitlines()) if found}
        return [block for block in SHOWN[self.guide] if block not in shown] if self.facts else []

    def flows_without_page(self):
        flows = self.app_state.get("flows", [])
        return [f["id"] for f in flow_levels.active(flows) if flow_levels.has_page(f, flows) and not self._place(f)]

    def _flows(self):
        return {f["id"]: f for f in flow_levels.active(self.app_state.get("flows", []))}

    def _place(self, flow, section=None):
        """The address of the text about a flow, or None while it has no page. `section`: where to go on a page of its own."""
        flow_id = flow_levels.lead_id(flow, self.app_state["flows"])
        if flow_id in self.drafts:
            return "%s.html%s" % (flow_id, "#" + section if section in _sections(self.drafts[flow_id]) else "")
        return "%s.html#%s" % (page_files.SHARED_PAGE, flow_id) if flow_id in _sections(self.drafts.get(page_files.SHARED_PAGE, "")) else None

    def _table(self, block):
        """The Markdown lines of one table. Raises KeyError when there is no such table."""
        return [line.text for line in _made_lines(self._rendered(block), "")]

    def _rendered(self, block):
        t = self.ctx.text
        none = dr.NONE[self.ctx.kind]
        flows = self._flows()
        if block == "response-codes":
            return self._responses
        if block == "log-index":
            rows = [[dr.as_code(log.get("message")), log.get("level", ""), t(log.get("when")), t(log.get("meaning")),
                     ", ".join(self.ctx.flow(flows[f], "rc") for f in log.get("_by", []) if f in flows)] for log in self.facts.get("logs", [])]
            return dr.table_lines(["Pesan", "Level", "Muncul saat", "Artinya dan yang diperiksa", "Flow"], rows, none)
        if block == "data-tables":
            rows = [["[%s](%s.html)" % (table["name"], _data_page(table)), t(table.get("purpose")), t(table.get("refresh"))] for table in self._data_tables()]
            return dr.table_lines(["Tabel", "Isi", "Setelah diubah"], rows, "Tidak ada tabel master atau config yang perlu diubah manual.")
        if block == "deployment":
            return self._deployment.on_start_page()
        if block == "erd" and self._erd:
            return self._erd.on_start_page()
        if block in MARKS:
            return self._marks(MARKS[block]) or [none]
        name, _, flow_id = block.partition(":")
        if (name in ("errors", "side-effects", "if-failed", "similar", "messages") and flow_id not in flows):
            raise KeyError(block)
        if name == "messages":
            return messages.lines(self._messages(flow_id), self.guide) or [none]
        return dr.render_block(block, self.facts, self.ctx, "app-flow/%s" % flow_id if flow_id in flows else page_files.START_PAGE)

    def _messages(self, flow_id):
        return self.facts.get("flow_details", {}).get(flow_id, {}).get("messages") or []

    def _response_rows(self):
        """[(what the caller gets, condition or cause, links to the flows)], one row per cause."""
        t, dev, flows, rows = self.ctx.text, self.guide == "dev", self._flows(), {}
        for flow_id, detail in self.facts.get("flow_details", {}).items():
            for error in detail.get("errors", []) if flow_id in flows else []:
                key = (error.get("caller_gets") or error.get("status") or "-", t(error.get("when")) if dev else t(error.get("cause")) or t(error.get("when")))
                rows.setdefault(key, []).append(self.ctx.flow(flows[flow_id], "flow" if dev else "rc"))
        more = "%s and %d more" if dev else "%s dan %d lainnya"      # an error of a shared check can come from every flow
        return [(*key, ", ".join(links) if len(links) < 5 else more % (", ".join(links[:3]), len(links) - 3)) for key, links in sorted(rows.items())]

    def _marks(self, title):
        """The callouts with this title on all pages of the guide, with a link to the section of each."""
        found = []
        for page, text in self.drafts.items():
            section, lines = None, text.splitlines()
            for number, line in enumerate(lines):
                heading, mark = page_files.HEADING_RE.match(line), MARK_RE.match(line)
                section = heading.group(1) if heading else section
                if mark and mark.group(1) == title:
                    said = next((following.strip(" |") for following in lines[number + 1:] if following.strip()), "")
                    found.append("- [%s](%s.html%s): %s" % (page, page, "#" + section if section else "", said))
        return found

    def _data_tables(self):
        return (self.facts.get("data") or {}).get("tables", []) if self.guide == "user" else []

    def _data_table_page(self, table):
        text, name = dr.id_text, table["name"]
        table = dr.without_unsafe_sql(table, [self.app_state])
        flows = {f["id"]: f for f in self.app_state.get("flows", [])}
        about = ["Setelah diubah: %s" % (text(table.get("refresh")) or self.ctx.unknown("values"))]
        if table.get("read_by"):
            about.append("Dibaca oleh flow %s." % ", ".join(self.ctx.flow(flows.get(f, {"id": f})) for f in table["read_by"]))
        if table.get("new_id"):
            about.append("ID row baru: %s%s." % (text(table["new_id"].get("how")).rstrip("."), " (asumsi)" if table["new_id"].get("assumed") else ""))
        if table.get("referenced_by"):
            about.append("Dirujuk oleh %s. Row yang sudah dirujuk sebaiknya dinonaktifkan, bukan dihapus." % ", ".join("`%s`" % r for r in table["referenced_by"]))
        purpose = text(table.get("purpose")).rstrip(".")
        changes = ", ".join("[%s](block:%s)" % (title.lower(), change) for change, title in dr.OP_TITLES)
        out = ["# Bagaimana mengubah data %s? {#data-table}" % name, "",
               " ".join([purpose + "."] * bool(purpose) + ["Pilih perubahannya: %s." % changes, "Kembali ke [daftar tabel](%s.html)." % DATA_PAGE]), ""]
        out += ["- %s" % line for line in about] + ["", '@answer span=12 scope="%s · tabel %s"' % (name, table.get("role", "master")), "", "## Kolom apa yang diisi? {#columns}", ""]
        out += dr.columns_table(table, self.facts.get("manual", {}).get("values", {}), self.ctx.unknown("values"))
        warnings = []
        if any(c.get("type_assumed") for c in table.get("columns", [])) or (table.get("new_id") or {}).get("assumed"):
            warnings.append("Yang bertanda (asumsi) diambil dari kode aplikasi dan belum pasti. Periksa di database sebelum menjalankan SQL.")
        secret = [c["name"] for c in table.get("columns", []) if c.get("secret")]
        if secret:
            warnings.append("Kolom rahasia (%s) tidak boleh diisi atau diubah lewat SQL di halaman ini. Nilainya tidak boleh disalin ke dokumen. Pakai proses resmi pengelolaan kunci."
                            % ", ".join("`%s`" % c for c in secret))
        warnings += ["Procedure `%s` ikut membaca atau mengubah data ini. Isinya tidak tersedia saat halaman ini dibuat, jadi efeknya belum diketahui." % p.get("name")
                     for p in table.get("procedures", []) if not p.get("given")]
        if text(table.get("may_be_old")):
            warnings.append("Mungkin sudah tidak sesuai: %s" % text(table["may_be_old"]))
        for number, warning in enumerate(warnings, start=1):
            out += ["", '@callout id=note-%d level=warning title="Perhatian"' % number, "| %s |" % warning.replace("|", "\\|")]
        if table.get("samples"):
            out += ["", "## Seperti apa contoh isinya? {#samples}", ""] + dr.samples_table(table)
        for change, title in dr.OP_TITLES:
            out += ["", "## %s {#%s}" % (title, change), ""] + self._change(table, change)
        in_sql, lines = False, []
        for line in out:
            in_sql ^= line.startswith("```")
            lines.append(line if in_sql or line.startswith("```") else as_page_line(line))
        return lines

    def _change(self, table, change):
        """The SQL of one change: check, change and verify in one block that ends before COMMIT, and the rollback in another."""
        sql = (table.get("ops") or {}).get(change)
        if change in table.get("unsafe_sql", {}):
            return ["@callout id=%s-hidden level=warning title=\"SQL tidak ditampilkan\"" % change,
                    "| Pemeriksaan menemukan kesalahan yang belum diperbaiki: %s. Minta developer aplikasi ini memperbaikinya dulu. |" % table["unsafe_sql"][change].replace("|", "\\|")]
        if sql is None:
            return ["Tidak bisa. %s" % dr.id_text(table.get("no_deactivate"))]
        begin, end = dr.TRANSACTION.get(((self.facts.get("data") or {}).get("dialect") or "").lower(), (["BEGIN;"], ["COMMIT;"]))
        out = ["Lanjutkan hanya jika langkah 1 tidak menemukan data yang merujuk row ini.", ""] if change == "delete" and table.get("referenced_by") else []
        return out + ['```sql title="%s"' % dict(dr.OP_TITLES)[change],
                      "-- 1. Periksa data sekarang, dan simpan nilai lama", *sql["check"].strip().splitlines(), "",
                      "-- 2. Jalankan perubahan", *begin, *sql["change"].strip().splitlines(), "",
                      "-- 3. Periksa hasilnya", *sql["verify"].strip().splitlines(),
                      "-- 4. Sesuai: jalankan COMMIT;   Tidak sesuai: jalankan ROLLBACK;", "```", "",
                      '```sql title="Kembalikan setelah COMMIT"', *begin, *sql["rollback"].strip().splitlines(), *end, "```"]


class _Context(dr.Context):
    """Names a flow with a link to its page."""

    def __init__(self, repo, app_state, kind, place):
        super().__init__(repo, app_state, kind)
        self._place = place

    def flow(self, flow, section=None):
        place = self._place(flow, section)
        return "[%s](%s)" % (flow.get("label", flow["id"]).replace("[", "(").replace("]", ")"), place) if place else super().flow(flow)


def _made_lines(texts, where):
    """The lines of a page that a script made. Diagrams and code stay as they are."""
    lines, in_code = [], False
    for text in texts:
        in_code ^= text.startswith("```")
        lines.append(Line(text if in_code or text.startswith(("```", "@")) else as_page_line(text), where, True, None))
    return lines


def _sections(draft):
    return {found.group(1) for found in map(page_files.HEADING_RE.match, draft.splitlines()) if found}


def _start_order(lines):
    sections, in_code = [[]], False
    for line in lines:
        in_code ^= line.text.startswith("```")
        if line.text.startswith("## ") and not in_code:
            sections.append([])
        sections[-1].append(line)

    def place(section):
        found = page_files.HEADING_RE.match(section[0].text)
        return START_ORDER.index(found.group(1)) if found and found.group(1) in START_ORDER else len(START_ORDER)

    # an empty line of its own: the last section of the draft may end without one
    return [line for section in [sections[0], *sorted(sections[1:], key=place)] for line in [*section, Line("", section[-1].where if section else "line 1", False, None)]]


def _data_page(table):
    return "%s-%s" % (DATA_PAGE, dt._kebab(table["name"]))


def as_page_line(line):
    """A line of a table as archify's text: it has no _italics_, and it refuses a tag, a lone star and an odd backtick."""
    for text in [*dr.NONE.values(), *dr.UNKNOWN.values()]:
        line = line.replace(text, text.strip("_"))
    line = re.sub(r"(^|\| |: )_((?:Unknown|Belum diketahui)\b.*?\.)_(?=$| \|)", r"\1\2", line)
    if line.count("`") % 2:
        line = line.replace("`", "'")
    parts = re.split(r"(`[^`]*`)", line)
    parts[::2] = [re.sub(r"(?<!\\)<(?=[A-Za-z/!])|~~|(?<![\*\\])\*(?!\*)", lambda found: "".join("\\" + c for c in found.group(0)), text) for text in parts[::2]]
    return "".join(parts)


RESPONSE_WORDS = {
    "user": {"header": ["Yang diterima", "Penyebab"], "many": "Ada %d response. Buka [daftar response, penyebab, dan %s](%s.html). Response yang bisa diterima:", "page": """# Response apa yang diterima, dan apa penyebabnya? {#responses}

Cari response yang diterima, lalu buka %s di baris itu. **Satu response bisa punya beberapa penyebab**, satu baris untuk setiap penyebab. Kembali ke [halaman awal](index.html).

@answer span=12 scope="User Guide · semua response"

## Response dan penyebabnya {#list}
"""},
    "dev": {"header": ["Response", "Condition"], "many": "There are %d responses. Open the [list of responses, conditions and %ss](%s.html). What a caller can get:", "page": """# Which code returns each response? {#responses}

Find the response, then open the %s in its row. **One response can have more than one condition**, with one row for each. Back to the [start page](index.html).

@answer span=12 scope="Dev Guide · all responses"

## Responses and their conditions {#list}
"""}}


def response_lists(guide, rows, place):
    """(lines for the start page, lines of the page RESPONSES_PAGE or None) for [(response, cause, links)]. `place`: what the
    links open, "Flow" or "Service"."""
    words = RESPONSE_WORDS[guide]
    table = [as_page_line(line) for line in dr.table_lines([*words["header"], place], rows, dr.NONE[KIND[guide]])]
    if len(rows) <= RESPONSES_ON_START_PAGE:
        return table, None
    # the search of the server that hosts the guides reads only the start page
    codes = " · ".join(dict.fromkeys(code for code, _, _ in rows))
    return [words["many"] % (len(rows), place.lower(), RESPONSES_PAGE), "", as_page_line(codes)], (words["page"] % place.lower()).splitlines() + table


DATA_START = """# Data mana yang diubah manual, dan bagaimana urutannya? {#data-guide}

Pilih tabelnya, lalu ikuti urutan di halaman ini. **Satu perubahan untuk satu transaksi, dan `COMMIT` hanya jika hasilnya sesuai.** Kembali ke [halaman awal](index.html).

- Jalankan di luar jam sibuk.
- Simpan nilai lama sebelum mengubah atau menghapus row.
- Jika ada error di tengah transaksi, jalankan `ROLLBACK;` dan berhenti.

@answer scope="User Guide · ubah data"

## Tabel mana yang diubah? {#tables}
""".splitlines()
DATA_ORDER = """
## Apa urutannya? {#order}

@workflow id=data-order title="Urutan perubahan data"
| role backend | Langkah |
| role security | Pembatalan |
| check1 | Periksa data lama | backend |
| change1 | Ubah data | backend |
| verify1 | Hasil sesuai? | backend |
| commit1 | COMMIT | backend |
| undo1 | ROLLBACK | security |
| check1 > change1 | |
| change1 > verify1 | |
| verify1 > commit1 | ya |
| verify1 > undo1 | tidak |

@details diagram=data-order
| undo1 | Data kembali seperti semula. Periksa lagi nilainya sebelum mencoba ulang. |

@steps id=order-steps
| o1 | Periksa data lama | Jalankan langkah 1. Berhenti jika hasilnya tidak seperti yang diharapkan. | data-order | check1 |
| o2 | Ubah data | Isi nilai di antara `<` dan `>`, lalu jalankan langkah 2. | data-order | change1 |
| o3 | Hasil sesuai? | Jalankan langkah 3 di sesi database yang sama, sebelum `COMMIT`. | data-order | verify1 |
| o4 | COMMIT | Jalankan `COMMIT;`, lalu ikuti kolom "Setelah diubah" supaya aplikasi membaca data baru. | data-order | commit1 |

## Sudah selesai? {#done}

- [ ] Hanya row yang dimaksud yang berubah.
- [ ] Langkah di kolom "Setelah diubah" sudah dijalankan di setiap server aplikasi.
- [ ] Satu request yang memakai data itu memberi hasil yang benar.
""".splitlines()
