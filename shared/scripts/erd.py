"""The ERD of an app: every table that the app uses and every table that those point to, with all columns.

A script makes it, because an agent leaves out columns and tables to get a drawing that archify accepts. The columns come from
the SQL files of the repo or from an export that the developer gave (ddl.py). The facts file adds what only the code tells:

    "erd": {"tables": [{"name": "TXN_LOG", "group": "Transaction"},
                       {"name": "RC_MAP", "group": "Master", "columns": [{"name": "RC", "type": "CHAR(2)", "key": "pk"}]}],
            "joins": [{"from": "TXN_LOG.RC", "to": "RC_MAP.RC"}]}

`columns` is for a table without a definition, `joins` for a relation without a foreign key. page_facts.py puts the pages into the
Dev Guide. Python 3.8+, stdlib only.
"""
import json
import re
from pathlib import Path
from typing import List, NamedTuple, Tuple

import ddl
import docs_render as dr
import docs_tool as dt
import host

PAGE = "erd"
TABLES_PER_DRAWING = 12         # with all columns, archify still finds room for the lines and the text stays readable
TYPE_LENGTH = 28                # an enum can list a hundred values
TEST_FOLDERS = {"test", "tests", "testdata", "fixtures", "evals"}
WAY_BACK_RE = re.compile(r"(?:[._-](?:down|undo|rollback)\.sql|^U\d[\w.]*__.*|^(?:undo|rollback)\b.*)$", re.I)
DEFINES_RE = re.compile(r"\b(?:CREATE|ALTER)\b[\w\s]{0,40}\bTABLE\b", re.I)
IDENTIFIER_RE = re.compile(r"[\w$#.]+$")


# ---------------------------------------------------------------- where the definitions are

class Definitions(NamedTuple):
    schema: ddl.Schema
    files: List[str]            # that define tables, from the root of the repo


def export_path(repo, app_id):
    return dt.ddl_exports(repo) / ("%s.sql" % app_id)


def definitions(repo, app_id, root="."):
    """The tables that the repo's SQL files define. A file in the app's folder wins over one elsewhere, and the export of the
    developer wins over both."""
    repo = Path(repo).resolve()
    inside = (repo / root).resolve()

    def order(path):
        return inside in path.parents, [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", path.relative_to(repo).as_posix())]
    found = [path for path in dt._walk_files(repo, ".sql", 5000)
             if not TEST_FOLDERS & set(path.relative_to(repo).parts[:-1]) and not WAY_BACK_RE.search(path.name)]
    texts = {path: dt._read(path, 20_000_000) for path in [*sorted(found, key=order), export_path(repo, app_id)]}
    texts = {path: text for path, text in texts.items() if DEFINES_RE.search(text)}
    return Definitions(ddl.read_ddl(texts.values()), [path.relative_to(repo).as_posix() for path in texts])


def save_export(repo, app_id, source):
    """Keep the developer's export in the repo. Returns why it can't be kept, or None."""
    source = Path(str(source).strip(" '\"")).expanduser()
    source = source if source.is_absolute() else Path(repo) / source
    if not source.is_file():
        return "there is no file %s" % source
    text = dt._read(source, 20_000_000)
    why = ddl.why_not_only_structure(text) or ("it has a card number" if dt.find_pans(text) else None) or (None if ddl.read_ddl([text]).tables else "it defines no table")
    if why:
        return "%s: %s. Export only the structure of the tables" % (source, why)
    export_path(repo, app_id).parent.mkdir(parents=True, exist_ok=True)
    host.write_text(export_path(repo, app_id), text)
    return None


def overview(found):
    """The defined tables as text for an agent."""
    return "\n".join("- %s · %d columns%s%s" % (table.name, len(table.columns), " · key " + ", ".join(table.primary_key) if table.primary_key else "",
                                                " · points to " + ", ".join(sorted({key.table for key in table.foreign_keys})) if table.foreign_keys else "")
                     for _, table in sorted(found.schema.tables.items())) + "\n"


# ---------------------------------------------------------------- which tables the app uses

def add_used_tables(facts, found, in_code, corpus):
    """Add the tables that the agent left out to facts["erd"]. `in_code`: the names in the app's SQL text; one without a definition
    can be an alias or a subquery, so it only counts when the facts store something in it. `corpus`: the app's code."""
    erd = facts.setdefault("erd", {})
    listed = {ddl.table_key(table["name"]) for table in erd.setdefault("tables", [])}
    stored = [entry["name"] for entry in facts.get("storage", []) if entry.get("kind") == "database" and IDENTIFIER_RE.match(entry.get("name", ""))]
    for name in [name for name in in_code if ddl.table_key(name) in found.schema.tables] + [name for name in stored if dt.is_in_code(name, corpus)]:
        if ddl.table_key(name) not in listed:
            listed.add(ddl.table_key(name))
            erd["tables"].append({"name": name})


def undefined(facts, found):
    """The names of the app's tables that no SQL file defines."""
    return [table["name"] for table in facts.get("erd", {}).get("tables", []) if ddl.table_key(table["name"]) not in found.schema.tables]


# ---------------------------------------------------------------- the pages

class _Box(NamedTuple):
    table: ddl.Table
    group: str
    partial: bool


class _Relation(NamedTuple):
    source: str                 # table keys
    columns: Tuple[str, ...]
    target: str
    references: Tuple[str, ...]
    in_code: bool


class Erd:
    """The ERD pages of one app. `pages`: {page name: its draft lines}, {} for an app without tables."""

    def __init__(self, facts, found):
        self._found, self._facts = found, facts.get("erd", {})
        self._boxes = self._used_tables()
        self._relations = self._all_relations()
        self._groups = self._split()                # {name: [table key]}
        self._page_of = self._place()
        self.pages = self._drafts() if self._boxes else {}

    def on_start_page(self):
        """The lines that lead to the ERD. They name every table, because the server's search reads only the start page."""
        if not self._boxes:
            return [dr.NONE["dev"]]
        names = ", ".join("[%s](%s.html)" % (box.table.name, self._page_of[key]) for key, box in self._boxes.items())
        return ["The [ERD](%s.html) shows every table with its columns, keys and relations: %s." % (PAGE, names)]

    def problems(self):
        """Joins of the facts that name a table or column that isn't there."""
        return ["facts erd: the join %s → %s names an unknown table or column" % (join.get("from"), join.get("to"))
                for join in self._facts.get("joins", []) if not all(self._column(join.get(end)) for end in ("from", "to"))]

    # ------------------------------------------------------------ tables and relations

    def _used_tables(self):
        boxes = {}
        for listed in self._facts.get("tables", []):
            key = ddl.table_key(listed["name"])
            boxes[key] = _Box(self._found.schema.tables.get(key) or _from_code(listed), listed.get("group") or "Other", key not in self._found.schema.tables)
        for box in list(boxes.values()):
            for foreign in box.table.foreign_keys:
                key = ddl.table_key(foreign.table)
                if key not in boxes:
                    unknown = ddl.Table(foreign.table.split(".")[-1], tuple(ddl.Column(name, "") for name in foreign.references))
                    boxes[key] = _Box(self._found.schema.tables.get(key, unknown), box.group, key not in self._found.schema.tables)
        return boxes

    def _all_relations(self):
        relations = {}
        for key, box in self._boxes.items():
            for foreign in box.table.foreign_keys:
                target = ddl.table_key(foreign.table)
                references = foreign.references or (self._boxes[target].table.primary_key if target in self._boxes else ())
                columns = self._as_defined(key, foreign.columns)
                relations[key, columns, target] = _Relation(key, columns, target, self._as_defined(target, references), False)
        for join in self._facts.get("joins", []):
            source, target = self._column(join.get("from")), self._column(join.get("to"))
            if source and target:
                relations.setdefault((source[0], (source[1],), target[0]), _Relation(source[0], (source[1],), target[0], (target[1],), True))
        return list(relations.values())

    def _as_defined(self, key, names):
        """A foreign key can spell a column in another way than its table does."""
        spelling = {c.name.upper(): c.name for c in self._boxes[key].table.columns} if key in self._boxes else {}
        return tuple(spelling.get(name.upper(), name) for name in names)

    def _column(self, name):
        """(table key, column name) for `TABLE.COLUMN` of the facts, or None."""
        table, _, column = (name or "").rpartition(".")
        box = self._boxes.get(ddl.table_key(table))
        return next(((ddl.table_key(table), c.name) for c in box.table.columns if c.name.upper() == column.upper()), None) if box else None

    def _split(self):
        if len(self._boxes) <= TABLES_PER_DRAWING:
            return {"": list(self._boxes)}
        groups, parts = {}, {}
        for key, box in self._boxes.items():
            groups.setdefault(dt._kebab(box.group), (box.group, []))[1].append(key)
        for name, keys in groups.values():
            chunks = [keys[i:i + TABLES_PER_DRAWING] for i in range(0, len(keys), TABLES_PER_DRAWING)]
            parts.update({"%s %d" % (name, number) if len(chunks) > 1 else name: chunk for number, chunk in enumerate(chunks, start=1)})
        return parts

    def _place(self):
        """{table key: the page with all its columns}"""
        pages = {}
        for name, keys in self._groups.items():
            page = "%s-%s" % (PAGE, dt._kebab(name)) if len(self._groups) > 1 else PAGE
            while page in pages.values():
                page += "-more"
            pages.update(dict.fromkeys(keys, page))
        return pages

    # ------------------------------------------------------------ drafts

    def _drafts(self):
        if len(self._groups) == 1:
            keys = list(self._boxes)
            return {PAGE: self._head("Which tables does the app use?", "Every table is in this drawing, with all its columns.", "[start page](index.html)", keys) + self._group(keys)}
        pages = {PAGE: self._head("Which tables does the app use?", "The app uses %d tables in %d groups. **Open a group to see every column.**" % (len(self._boxes), len(self._groups)),
                                  "[start page](index.html)", list(self._boxes)) + self._overview()}
        for name, keys in self._groups.items():
            pages[self._page_of[keys[0]]] = self._head("Which columns do the %s tables have?" % name, "Every table of the group is in this drawing, with all its columns.",
                                                       "[all groups](%s.html)" % PAGE, keys) + self._group(keys)
        return pages

    def _head(self, title, answer, back, keys):
        partial = [self._boxes[key].table.name for key in keys if self._boxes[key].partial]
        files = ", ".join("`%s`" % path for path in self._found.files[:5]) + (" and %d more" % (len(self._found.files) - 5) if len(self._found.files) > 5 else "")
        lines = ["# %s {#tables}" % title, "", "%s Back to the %s." % (answer, back), ""]
        lines += ["- The columns come from %s." % files] if len(partial) < len(keys) else []
        lines += ["- Without a definition in the repo, and marked `(partial)`: %s." % ", ".join("`%s`" % name for name in partial)] if partial else []
        return lines + ["", '@answer span=12 scope="Dev Guide · tables"', ""]

    def _overview(self):
        numbers = {key: number for number, keys in enumerate(self._groups.values()) for key in keys}
        entities = [{"id": "g%d" % number, "label": name, "attributes": [{"name": self._title(key), "type": ", ".join(self._boxes[key].table.primary_key)} for key in keys]}
                    for number, (name, keys) in enumerate(self._groups.items())]
        pairs = {(numbers[r.source], numbers[r.target]) for r in self._relations if r.target in numbers}
        lines = [{"from": "g%d" % a, "to": "g%d" % b, "fromCardinality": "many", "toCardinality": "many" if (b, a) in pairs else "one"}
                 for a, b in sorted(pairs) if a != b and not ((b, a) in pairs and b < a)]
        names = list(self._groups)
        rows = [["[%s](%s.html)" % (name, self._page_of[keys[0]]), ", ".join("`%s`" % self._boxes[key].table.name for key in keys),
                 ", ".join(names[b] for a, b in sorted(pairs) if a == number and a != b)] for number, (name, keys) in enumerate(self._groups.items())]
        return ["## How do the groups connect? {#overview}", "", "Each box is a group. It lists the tables with their key.", "",
                _drawing("overview-erd", "Groups of tables", entities, lines), "", "## Which group has which tables? {#groups}", "",
                *dr.table_lines(["Group", "Tables", "Points to tables of"], rows, "")]

    def _group(self, keys):
        partial = [self._boxes[key].table.name for key in keys if self._boxes[key].partial]
        note = ["", '@callout id=partial level=warning title="Columns from code only"',
                "| The code shows only the columns that its queries use. %s can have more. |" % ", ".join("`%s`" % name for name in partial)] if partial else []
        rows = [[_columns(self._boxes[r.source].table.name, r.columns), _columns(self._target(r, keys), r.references), "Join in the code" if r.in_code else "Foreign key"]
                for r in self._relations if r.source in keys]
        return ["## Which columns does each table have? {#columns}", "", self._drawing(keys), *note, "", "## Which columns point to another table? {#relations}", "",
                *dr.table_lines(["Column", "Points to", "Source"], rows, "None.")]

    def _target(self, relation, here):
        name = self._title(relation.target) if relation.target in self._boxes else relation.target
        return name if relation.target in here or relation.target not in self._boxes else "[%s](%s.html)" % (name, self._page_of[relation.target])

    def _title(self, key):
        return self._boxes[key].table.name + (" (partial)" if self._boxes[key].partial else "")

    def _drawing(self, keys):
        """These tables with all columns, and the tables of other groups that they point to with the key alone."""
        relations = [r for r in self._relations if r.source in keys and r.target in self._boxes]
        shown = [r for r in relations if r.source != r.target]          # archify has no line from a table to itself
        outside = {r.target: [] for r in shown if r.target not in keys}
        for r in shown:
            if r.target in outside:
                outside[r.target] += [name for name in r.references if name not in outside[r.target]]
        ids = {key: "t%d" % number for number, key in enumerate([*keys, *outside])}
        entities = [self._entity(key, ids, [r for r in relations if r.source == key]) for key in keys]
        entities += [{"id": ids[key], "label": "%s (other group)" % self._boxes[key].table.name, "attributes": [{"name": name, "type": "", "key": "pk"} for name in names]}
                     for key, names in outside.items()]
        lines = {(r.source, r.target): self._line(r, ids) for r in reversed(shown)}
        return _drawing("columns-erd", "Tables with all columns", entities, list(lines.values()))

    def _entity(self, key, ids, relations):
        table, attributes = self._boxes[key].table, []
        points = {column.upper(): "%s.%s" % (ids[r.target], name) for r in reversed(relations) for column, name in zip(r.columns, r.references)
                  if name in {c.name for c in self._boxes[r.target].table.columns}}
        for column in {c.name.upper(): c for c in table.columns}.values():
            roles = ["pk"] * (column.name.upper() in {name.upper() for name in table.primary_key}) + ["fk"] * (column.name.upper() in points)
            attributes.append({"name": column.name, "type": column.type if len(column.type) <= TYPE_LENGTH else column.type[:TYPE_LENGTH - 1] + "…",
                               **({"key": roles} if roles else {}), **({"references": points[column.name.upper()]} if "fk" in roles else {})})
        return {"id": ids[key], "label": self._title(key), "attributes": attributes}

    def _line(self, relation, ids):
        table = self._boxes[relation.source].table
        columns = {name.upper() for name in relation.columns}
        return {"from": ids[relation.source], "to": ids[relation.target], "toCardinality": "one", "fromOptional": True,
                "fromCardinality": "one" if columns == {name.upper() for name in table.primary_key} else "many",
                "toOptional": any(c.nullable for c in table.columns if c.name.upper() in columns)}


def _from_code(listed):
    columns = tuple(ddl.Column(c["name"], c.get("type") or "") for c in listed.get("columns", []))
    return ddl.Table(listed["name"].split(".")[-1], columns, tuple(c["name"] for c in listed.get("columns", []) if c.get("key") == "pk"))


def _columns(table, names):
    return "%s: %s" % (table, ", ".join("`%s`" % name for name in names)) if names else table


def _drawing(name, title, entities, lines):
    """archify's JSON form: its short form has room for 13 tables, and puts them in one row."""
    spec = {"schema_version": 1, "diagram_type": "erd", "meta": {"title": title}, "entities": entities, "relationships": lines}
    return "@diagram erd id=%s title=\"%s\" spec='%s'" % (name, title, json.dumps(spec, ensure_ascii=False).replace("'", "\\u0027"))
