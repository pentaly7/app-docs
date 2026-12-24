"""What the code index knows about a repo, whatever the language: types, functions, and the raw facts about each
function that code_java.py and code_go.py read from its syntax tree. code_index.py connects them.

An *expression* here is a small tuple that says where a value comes from, so that its type can be worked out once
every file is read:
    ("type", TypeRef)               a value of a known type
    ("new", TypeRef)                an object made right here, or a class named right here
    ("self",) / ("super",)          the current object
    ("member", name)                a field of the current object, or of the types around it
    ("field", expression, name)     a field of another value
    ("call", expression, name)      the result of a method
    ("function", package, name, n)  the n-th result of a package function (Go)
    ("element", expression)         one item of a list, map or channel
    ("static", type name)           a type used directly: Type.method()
    ("package", package)            a package used directly: pkg.Function() (Go)
    None                            unknown
"""
import re
from collections import namedtuple
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# element: for a list, map or channel, the type name of what it holds
TypeRef = namedtuple("TypeRef", "name element", defaults=[None])
Branch = namedtuple("Branch", "values start end")           # one branch of a switch or if-chain; lines are inclusive
FunctionRef = namedtuple("FunctionRef", "owner name start end")     # owner: expression; name None: inline code at start-end
SqlUse = namedtuple("SqlUse", "table writes")

SQL_START_RE = re.compile(r"^\s*(select|insert|update|delete|merge|with)\b", re.I)
SQL_NOT_TABLES = {"DUAL", "SET", "SELECT", "THE", "A", "AN", "THIS", "THAT", "YOUR", "ALL", "ANY", "WHERE"}     # the last ones: log sentences
SQL_TABLE_RE = re.compile(r"\b(from|join|insert\s+into|merge\s+into|update|delete\s+from)\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)?)", re.I)


@dataclass
class Type:
    name: str                       # qualified: package and type
    file: str
    start: int
    end: int
    parents: List[str] = field(default_factory=list)        # extended, implemented or embedded types
    fields: Dict[str, tuple] = field(default_factory=dict)  # name → expression
    around: Optional[str] = None                            # the type this one is nested in
    interface: bool = False
    methods: List[str] = field(default_factory=list)        # an interface's methods


@dataclass
class Call:
    name: str
    line: int
    on: Optional[tuple]             # expression
    arguments: List[Optional[tuple]] = field(default_factory=list)
    strings: List[str] = field(default_factory=list)        # literal and constant text arguments, in order
    functions: List[FunctionRef] = field(default_factory=list)
    prefix: str = ""                # the path of the route group the call is made on
    background: bool = False        # started beside the caller (Go: `go f()`)


@dataclass
class Selection:
    """A switch, or an if-chain that compares one value with constants."""
    subject: str
    line: int
    branches: List[Branch]


@dataclass
class ClassByName:
    """A class loaded by a name that isn't in the code."""
    line: int
    name_from: str                  # source text of the name
    as_type: Optional[str]          # the type the object is cast to


@dataclass
class Function:
    owner: str                      # type name, or package for a Go function
    name: str
    file: str
    start: int
    end: int
    parameters: int = 0
    results: List[Optional[tuple]] = field(default_factory=list)    # expressions
    calls: List[Call] = field(default_factory=list)
    selections: List[Selection] = field(default_factory=list)
    classes_by_name: List[ClassByName] = field(default_factory=list)
    sql: List[SqlUse] = field(default_factory=list)
    marks: List[tuple] = field(default_factory=list)        # (kind, label): entry points stated on the function itself
    overrides: bool = False
    endless: bool = False           # contains a loop without an end condition

    @property
    def title(self):
        return "%s.%s" % (re.split(r"[.:/]", self.owner)[-1], self.name)


class SourceFacts:
    """Everything read from a repo's files."""

    def __init__(self):
        self.types = {}             # name → [Type]: two apps in one repo can have the same class
        self.functions = {}         # (owner, name) → [Function]
        self.unknown_packages = {}  # imported package without source here and without a public-looking name → files

    def add_type(self, declared):
        self.types.setdefault(declared.name, []).append(declared)

    def add_function(self, declared):
        self.functions.setdefault((declared.owner, declared.name), []).append(declared)

    def all_functions(self):
        return [f for found in self.functions.values() for f in found]


def sql_uses(groups):
    """Tables in SQL text. Each group holds the string pieces that the code puts together, in order."""
    uses = {}
    for pieces in groups:
        text = "".join(pieces)
        if not SQL_START_RE.match(text):
            continue
        for word, table in SQL_TABLE_RE.findall(text):
            if table.upper() in SQL_NOT_TABLES:
                continue
            writes = word.lower().split()[0] in ("insert", "update", "merge", "delete")
            uses[table] = uses.get(table, False) or writes
    return [SqlUse(table, writes) for table, writes in sorted(uses.items())]


def text_of(node):
    return node.text.decode("utf-8", "replace")


def first_line(node):
    return node.start_point[0] + 1


def last_line(node):
    return node.end_point[0] + 1


def short(node, limit=60):
    text = " ".join(text_of(node).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def descendants(node, skip=()):
    """The named nodes under `node`, in source order; doesn't go into the node types in `skip`."""
    stack = list(reversed(node.named_children))
    while stack:
        item = stack.pop()
        yield item
        if item.type not in skip:
            stack.extend(reversed(item.named_children))
