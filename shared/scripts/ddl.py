"""Reads table definitions from SQL text: CREATE, ALTER and DROP TABLE of Oracle, PostgreSQL, MySQL and SQL Server.

    schema = read_ddl(["CREATE TABLE TXN (ID NUMBER(10) PRIMARY KEY);", "ALTER TABLE TXN ADD NOTE VARCHAR2(20);"])
    [column.name for column in schema.tables["TXN"].columns]        # ["ID", "NOTE"]

Python 3.8+, stdlib only.
"""
import re
from typing import Dict, List, NamedTuple, Tuple


class Column(NamedTuple):
    name: str
    type: str
    nullable: bool = True


class ForeignKey(NamedTuple):
    columns: Tuple[str, ...]
    table: str                          # as it is written, with its schema
    references: Tuple[str, ...]         # () when the definition names no columns: the primary key


class Table(NamedTuple):
    name: str                           # without its schema
    columns: Tuple[Column, ...]
    primary_key: Tuple[str, ...] = ()
    foreign_keys: Tuple[ForeignKey, ...] = ()


class Schema(NamedTuple):
    tables: Dict[str, Table]            # by table_key(name)
    unread: List[str]                   # the start of each statement about a table that can't be read


def table_key(name):
    """The same for every way to write a table's name: `app.txn_log`, `"TXN_LOG"` and `[dbo].[Txn_Log]`."""
    return re.split(r"\.(?=[^.]*$)", name)[-1].strip('"`[]').upper()


def read_ddl(texts):
    """The tables that these SQL texts leave behind when they run in this order, so migrations work too. Everything that isn't
    about a table is ignored."""
    schema = Schema({}, [])
    for text in texts:
        for tokens in _statements(text):
            try:
                _apply(tokens, schema.tables)
            except _Unread:
                schema.unread.append(" ".join(tokens)[:120])
    return schema


def why_not_only_structure(text):
    """What an export holds besides table definitions and mustn't go into git, as text for a person, or None."""
    for tokens in _statements(text, copy_blocks=True):
        words = [token.upper() for token in tokens[:200]]
        if words[0] in ("INSERT", "MERGE", "REPLACE", "UPDATE", "COPY", "LOAD") and not _ROW_OF_TRIGGER & set(words):
            return "it has rows of data (%s)" % words[0]
        if any(first == "IDENTIFIED" and second == "BY" or first == "PASSWORD" and second[0] == "'" for first, second in zip(words, words[1:])):
            return "it has a password"
    return None


_ROW_OF_TRIGGER = {"NEW", "OLD", "INSERTED", "DELETED"}        # the code of a trigger, which a dump of the structure has too


class _Unread(Exception):
    pass


# ---------------------------------------------------------------- text to statements

_STRING = {False: r"'(?:[^']|'')*'", True: r"'(?:[^'\\]|''|\\.)*'"}        # MySQL alone has backslash escapes: elsewhere '\' is a whole string
_TOKEN = r"""--[^\n]*|/\*.*?\*/|%s|\$(\w*)\$.*?\$\1\$|"[^"\n]+"|`[^`\n]+`|\[[A-Za-z_][^\]\n]*\]|[^\W\d][\w$\#]*|\d[\w.]*|\S"""
_COPY_RE = re.compile(r"^COPY\s[^;]*FROM\s+stdin.*?^\\\.\s*$", re.M | re.S | re.I)
_DOWN_RE = re.compile(r"^--\s*(?:\+goose Down|\+migrate Down|migrate:down)\b.*", re.M | re.S | re.I)
_BATCH_RE = re.compile(r"^[ \t]*(?:/|GO|\\.*|\#.*)[ \t]*$", re.M | re.I)       # the ends of a batch, psql's commands, MySQL's comments


def _statements(text, copy_blocks=False):
    """The statements as lists of tokens, without comments."""
    text = _BATCH_RE.sub(";", _DOWN_RE.sub("", text if copy_blocks else _COPY_RE.sub("", text)))
    tokens, depth = [], 0
    pattern = re.compile(_TOKEN % _STRING["`" in text], re.S)
    found = [(match.group(0), match.start()) for match in pattern.finditer(text)]
    found = [(token, start) for token, start in found if not token.startswith(("--", "/*"))]
    for index, (token, _) in enumerate(found):
        following = found[index + 1][0].upper() if index + 1 < len(found) else ""
        starts = token.upper() in ("CREATE", "ALTER", "DROP") and following == "TABLE" and depth <= 0       # SQL Server needs no semicolon
        if token == ";" or starts:
            if tokens:
                yield tokens
            tokens, depth = [token] if starts else [], 0
            continue
        depth += (token == "(") - (token == ")")
        tokens.append(token)
    if tokens:
        yield tokens


class _Reader:
    """Goes through the tokens of one statement, or of a part of it."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.at = 0

    def peek(self, ahead=0):
        return self.tokens[self.at + ahead].upper() if self.at + ahead < len(self.tokens) else ""

    def skip(self, *words):
        """Go past these words when they are next."""
        there = all(self.peek(i) == word for i, word in enumerate(words))
        self.at += len(words) if there else 0
        return there

    def name(self):
        """A name with its schema, without quotes."""
        parts = [self._identifier()]
        while self.skip("."):
            parts.append(self._identifier())
        return ".".join(parts)

    def _identifier(self):
        token = self.tokens[self.at] if self.at < len(self.tokens) else ""
        if not re.match(r'[^\W\d]|["`\[]', token):
            raise _Unread
        self.at += 1
        return token.strip('"`[]')

    def group(self):
        """The parts between the next parentheses, split at commas."""
        if not self.skip("("):
            raise _Unread
        parts, depth = [[]], 1
        while depth:
            if self.at >= len(self.tokens):
                raise _Unread
            token = self.tokens[self.at]
            self.at += 1
            depth += (token == "(") - (token == ")")
            if token == "," and depth == 1:
                parts.append([])
            elif depth:
                parts[-1].append(token)
        return [part for part in parts if part]

    def names(self):
        return tuple(_Reader(part).name() for part in self.group())

    def rest(self):
        return self.tokens[self.at:]


# ---------------------------------------------------------------- statements to tables

_TEMPORARY = ("TEMPORARY", "TEMP")
_CONSTRAINT = ("CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "EXCLUDE", "FULLTEXT", "SPATIAL", "SUPPLEMENTAL")
_AFTER_TYPE = ("NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK", "CONSTRAINT", "GENERATED", "COMMENT", "COLLATE", "AUTO_INCREMENT",
               "AUTOINCREMENT", "IDENTITY", "ENABLE", "DISABLE", "ON", "CHARSET", "VISIBLE", "INVISIBLE", "AS", "ENCRYPT", "SPARSE", "ROWGUIDCOL",
               "VIRTUAL", "STORED", "KEY", "USING", "FIRST", "AFTER", "SORT", "INLINE", "KEEP")
# what ALTER TABLE can do without a change of columns or keys
_NO_CHANGE = ("OWNER", "SET", "RESET", "ENABLE", "DISABLE", "ATTACH", "DETACH", "CLUSTER", "VALIDATE", "INHERIT", "REPLICA", "ENGINE", "COMMENT", "CHECK",
              "NOCHECK", "MOVE", "PARTITION", "LOGGING", "NOLOGGING", "PARALLEL", "NOPARALLEL", "CACHE", "NOCACHE", "AUTO_INCREMENT", "CONVERT", "DEFAULT",
              "TRUNCATE", "COMPRESS", "NOCOMPRESS", "FORCE", "ROW", "SPLIT", "READ", "SHRINK", "PCTFREE", "INITRANS", "STORAGE", "ALLOCATE", "ORDER", "SWITCH")


def _apply(tokens, tables):
    reader = _Reader(tokens)
    if reader.skip("DROP", "TABLE"):
        reader.skip("IF", "EXISTS")
        tables.pop(table_key(reader.name()), None)
        while reader.skip(","):
            tables.pop(table_key(reader.name()), None)
    elif reader.skip("ALTER", "TABLE"):
        _alter(reader, tables)
    elif reader.skip("RENAME", "TABLE"):
        raise _Unread
    elif reader.skip("CREATE"):
        lasts = reader.skip("GLOBAL") or reader.peek() not in _TEMPORARY       # Oracle's global temporary tables are part of the schema
        while reader.peek() in ("UNLOGGED", *_TEMPORARY):
            reader.at += 1
        if reader.skip("TABLE") and lasts:
            _create(reader, tables)


def _create(reader, tables):
    only_new = reader.skip("IF", "NOT", "EXISTS")
    name = reader.name()
    if reader.skip("PARTITION", "OF"):
        return
    table = Table(name.split(".")[-1], ())
    for part in reader.group():
        table = _with_item(table, part)
    if not table.columns:
        raise _Unread
    if not (only_new and table_key(name) in tables):
        tables[table_key(name)] = table


def _is_constraint(tokens):
    words = [token.upper() for token in tokens]
    if words[0] in ("KEY", "INDEX", "PERIOD") and "(" in words:        # also good names for a column: KEY VARCHAR2(10)
        return re.match(r'[^\W\d]|["`\[]', words[words.index("(") + 1]) is not None
    return words[0] in _CONSTRAINT


def _with_item(table, tokens):
    """The table with one more column or constraint."""
    return _with_constraint(table, _Reader(tokens)) if _is_constraint(tokens) else _with_column(table, _Reader(tokens))


def _with_constraint(table, reader):
    if reader.skip("CONSTRAINT"):
        reader.name()
    if reader.skip("PRIMARY", "KEY"):
        while reader.peek() not in ("(", ""):       # CLUSTERED, USING BTREE
            reader.at += 1
        return _with_primary_key(table, reader.names())
    if reader.skip("FOREIGN", "KEY"):
        if reader.peek() != "(":
            reader.name()
        return _with_foreign_key(table, reader.names(), reader)
    return table


def _with_primary_key(table, names):
    keys = {name.upper() for name in names}
    return table._replace(primary_key=tuple(names), columns=tuple(c._replace(nullable=False) if c.name.upper() in keys else c for c in table.columns))


def _with_foreign_key(table, names, reader):
    if not reader.skip("REFERENCES"):
        raise _Unread
    target = reader.name()
    return table._replace(foreign_keys=table.foreign_keys + (ForeignKey(names, target, reader.names() if reader.peek() == "(" else ()),))


def _with_column(table, reader):
    name = reader.name()
    column = Column(name, _type(reader))
    words = [token.upper() for token in reader.rest()]
    column = column._replace(nullable="NOT" not in words or words[words.index("NOT") + 1:words.index("NOT") + 2] != ["NULL"])
    if name.upper() in {c.name.upper() for c in table.columns}:
        table = table._replace(columns=tuple(column if c.name.upper() == name.upper() else c for c in table.columns))
    else:
        table = table._replace(columns=table.columns + (column,))
    depth = 0
    while reader.at < len(reader.tokens):
        depth += (reader.peek() == "(") - (reader.peek() == ")")
        if not depth and reader.skip("PRIMARY", "KEY"):
            table = _with_primary_key(table, (name,))
        elif not depth and reader.peek() == "REFERENCES":
            table = _with_foreign_key(table, (name,), reader)
        else:
            reader.at += 1
    return table


def _type(reader):
    text, depth = "", 0
    while reader.at < len(reader.tokens):
        word = reader.peek()
        if not depth and (word in _AFTER_TYPE or word == "CHARACTER" and reader.peek(1) == "SET"):
            break
        token = reader.tokens[reader.at].strip('"`')
        token = token[1:-1] if re.match(r"\[.+\]$", token) else token
        depth += (token == "(") - (token == ")")
        text += (" " if text and re.match(r"[^\W]", token) and text[-1] not in "(,[." else "") + token
        reader.at += 1
    return text


def _alter(reader, tables):
    reader.skip("IF", "EXISTS")
    reader.skip("ONLY")
    key = table_key(reader.name())
    if key not in tables:
        if reader.peek() in _NO_CHANGE:         # pg_dump sets the owner of a sequence this way
            return
        raise _Unread
    parts, depth = [[]], 0
    for token in reader.rest():
        depth += (token == "(") - (token == ")")
        if token == "," and not depth:
            parts.append([])
        else:
            parts[-1].append(token)
    adding = False
    for part in filter(None, parts):
        action = _Reader(part)
        if not (action.skip("WITH", "CHECK") or action.skip("WITH", "NOCHECK")) and adding and action.peek() not in ("ADD", "DROP", "ALTER", "MODIFY", "RENAME", "CHANGE"):
            action = _Reader(["ADD"] + part)        # SQL Server: ADD a int, b int
        adding = action.peek() == "ADD"
        renamed = _changed(tables[key], action)
        if table_key(renamed.name) != key:
            del tables[key]
            key = table_key(renamed.name)
        tables[key] = renamed


def _changed(table, action):
    if action.skip("ADD"):
        if action.peek() == "PARTITION":
            return table
        action.skip("COLUMN")
        action.skip("IF", "NOT", "EXISTS")
        for item in action.group() if action.peek() == "(" else [action.rest()]:
            table = _with_item(table, item)
        return table
    if action.skip("DROP"):
        if action.peek() in ("CONSTRAINT", "FOREIGN", "INDEX", "KEY", "CHECK", "PARTITION", "UNIQUE"):
            return table
        if action.skip("PRIMARY", "KEY"):
            return table._replace(primary_key=())
        action.skip("COLUMN")
        action.skip("IF", "EXISTS")
        gone = {name.upper() for name in (action.names() if action.peek() == "(" else (action.name(),))}
        return table._replace(columns=tuple(c for c in table.columns if c.name.upper() not in gone),
                              foreign_keys=tuple(k for k in table.foreign_keys if not gone & {name.upper() for name in k.columns}))
    if action.skip("RENAME"):
        if action.peek() in ("CONSTRAINT", "INDEX", "KEY", "PARTITION"):
            return table
        if action.skip("TO") or action.skip("AS"):
            return table._replace(name=action.name().split(".")[-1])
        action.skip("COLUMN")
        old = action.name()
        if not action.skip("TO"):
            raise _Unread
        return _with_new_name(table, old, action.name())
    if action.skip("CHANGE"):
        action.skip("COLUMN")
        old = action.name()
        return _with_column(_with_new_name(table, old, _Reader(action.rest()).name()), action)
    if action.skip("MODIFY"):
        action.skip("COLUMN")
        for item in action.group() if action.peek() == "(" else [action.rest()]:
            table = _with_new_type(table, _Reader(item))
        return table
    if action.skip("ALTER"):
        if action.peek() in ("CONSTRAINT", "INDEX"):
            return table
        action.skip("COLUMN")
        column = _Reader(action.rest())
        column.name()
        if column.peek() in ("DROP", "SET", "ADD", "RESTART") and column.peek(1) != "DATA":
            return table
        column.skip("SET", "DATA")
        column.skip("TYPE")
        return _with_new_type(table, _Reader(action.rest()[:1] + column.rest()))
    if action.peek() in _NO_CHANGE:
        return table
    raise _Unread


def _with_new_name(table, old, new):
    def named(names):
        return tuple(new if name.upper() == old.upper() else name for name in names)
    return table._replace(columns=tuple(c._replace(name=new) if c.name.upper() == old.upper() else c for c in table.columns), primary_key=named(table.primary_key),
                          foreign_keys=tuple(k._replace(columns=named(k.columns)) for k in table.foreign_keys))


def _with_new_type(table, reader):
    """Oracle's MODIFY can leave the type out."""
    name = reader.name()
    new = _type(reader)
    return table._replace(columns=tuple(c._replace(type=new) if new and c.name.upper() == name.upper() else c for c in table.columns))
