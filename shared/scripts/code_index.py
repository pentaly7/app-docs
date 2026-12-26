#!/usr/bin/env python3
"""Index of a repo's Go and Java code: where work enters the app, how a request is given to its handler, which code
runs for it, and which tables it uses. Agents start from it instead of searching file by file.

    code_index.py show  --repo <repo> [--root <app folder>]                  entry points, selections, tables
    code_index.py trace --repo <repo> <file>:<line>                          the code behind one entry, in call order

It is a starting point, not the truth: reflection, dependency injection and generated code hide calls. Uses
tree-sitter, which `setup_check.py install` puts in ~/.app-docs; everything else is the standard library.
"""
import argparse
import difflib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host  # noqa: E402
import code_go  # noqa: E402
import code_java  # noqa: E402
from code_model import SourceFacts  # noqa: E402

SKIP_DIRS = {".git", "node_modules", "vendor", "docs", "dist", "build", "target", "out", ".idea", ".gradle", ".venv", "testdata"}
TEST_RE = re.compile(r"(^|/)(src/test|test|tests)/|_test\.go$|Tests?\.java$")
MAX_FILE = 1_000_000            # bytes; bigger ones are generated
RUNNABLES = {"Runnable", "Callable", "Thread", "TimerTask", "RecursiveTask", "RecursiveAction"}
# base types whose methods say nothing about where work enters
PLAIN_PARENTS = RUNNABLES | {"Serializable", "Comparable", "Comparator", "Cloneable", "Iterable", "Iterator", "Exception",
                             "RuntimeException", "Error", "Throwable", "Object", "AutoCloseable", "Closeable", "Record", "Enum"}
PLAIN_METHODS = {"<init>", "run", "call", "<static>", "toString", "equals", "hashCode", "compareTo", "compare", "clone", "close", "getMessage"}
HTTP_CALLS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "Get", "Post", "Put", "Delete", "Patch", "Any", "Handle", "HandleFunc"}
JAVA_HTTP_CALLS = {"get", "post", "put", "delete", "patch"}         # Javalin, Spark: app.get("/x", handler)
SCHEDULE_CALLS = {"AddFunc", "AddJob", "Every", "schedule", "scheduleAtFixedRate", "scheduleWithFixedDelay"}
MESSAGE_CALLS = {"Subscribe", "QueueSubscribe", "Consume", "SubscribeSync", "subscribe", "basicConsume"}
# library types and calls that talk to another system. A name that isn't here only costs a hint: the agent reads the code
OUTSIDE_TYPES = {"RestTemplate", "RestClient", "WebClient", "HttpClient", "CloseableHttpClient", "HttpURLConnection", "HttpsURLConnection",
                 "URLConnection", "OkHttpClient", "ManagedChannel", "KafkaTemplate", "KafkaProducer",
                 "RabbitTemplate", "AmqpTemplate", "JmsTemplate", "MessageProducer", "JavaMailSender", "Transport", "FTPClient", "ChannelSftp",
                 "S3Client", "AmazonS3", "import net/http:Client", "import google.golang.org/grpc:ClientConn", "import github.com/segmentio/kafka-go:Writer"}
SOCKETS = {"Socket", "SSLSocket", "SocketChannel"}         # also what accept() returns: only opening one calls out
OUTSIDE_CALLS = {"import net/http": {"Get", "Post", "PostForm", "Head", "NewRequest", "NewRequestWithContext"}, "import net/smtp": {"SendMail"},
                 "import net": {"Dial", "DialTimeout", "DialTCP"}, "import google.golang.org/grpc": {"Dial", "DialContext", "NewClient"}}
SIMILAR = 0.85                  # share of equal calls, in order, that makes two entries look alike
SIMILAR_CALLS = 4               # fewer calls than this say too little to compare
HELPER_CALLERS = 8              # called from this many functions: a shared helper, not a step of one flow
MAX_IMPLEMENTATIONS = 3         # more than this behind one interface call: a selection, not a step
MAX_STEPS = 60
MAX_LINES = 300                 # per part of the overview
MAX_SELECTIONS = 40
BUILD_FILES = {"build.xml", "project.properties", "pom.xml", "build.gradle", "manifest.mf", "MANIFEST.MF"}
CONFIG_SUFFIXES = (".properties", ".xml", ".yml", ".yaml", ".json", ".conf")


class ParserMissing(Exception):
    """tree-sitter isn't installed for this Python."""


def load_parsers():
    """{file extension: bytes → syntax tree root}. Raises ParserMissing."""
    libraries = str(host.python_libraries())
    if libraries not in sys.path:
        sys.path.append(libraries)
    try:
        import tree_sitter
        import tree_sitter_go
        import tree_sitter_java
    except ImportError as error:
        raise ParserMissing(str(error))

    def parser(language):
        made = tree_sitter.Parser(tree_sitter.Language(language.language()))
        return lambda source: made.parse(source).root_node
    return {code_go.EXTENSION: parser(tree_sitter_go), code_java.EXTENSION: parser(tree_sitter_java)}


def source_files(repo):
    """Paths in the repo, with forward slashes, of everything the index reads."""
    out = []
    for folder, dirs, names in os.walk(str(repo)):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            path = Path(folder) / name
            relative = path.relative_to(repo).as_posix()
            if name.endswith((code_go.EXTENSION, code_java.EXTENSION, "go.mod", ".gradle", ".mf", ".MF") + CONFIG_SUFFIXES) and not TEST_RE.search(relative) \
                    and path.stat().st_size <= MAX_FILE:
                out.append(relative)
    return out


def has_code(repo):
    """Does the repo have Go or Java code? Needs no parser."""
    return any(p.endswith((code_go.EXTENSION, code_java.EXTENSION)) for p in source_files(repo))


class CodeIndex:
    """Where a repo's requests come in, what chooses their code, and what each one runs. It reads the whole repo,
    because an app's calls can lead into a shared module; `root` limits an answer to one app.
    Raises ParserMissing."""

    def __init__(self, repo):
        self._repo = Path(repo).resolve()
        self._files = source_files(self._repo)
        parsers = load_parsers()
        self._facts = SourceFacts()
        code = {ext: {p: (self._repo / p).read_bytes() for p in self._files if p.endswith(ext)} for ext in parsers}
        modules = {}
        for path in (p for p in self._files if p.endswith("go.mod")):
            found = re.search(r"^module\s+(\S+)", self._text(path), re.M)
            if found:
                modules[found.group(1)] = os.path.dirname(path) or "."
        code_go.read(code[code_go.EXTENSION], self._facts, parsers[code_go.EXTENSION],
                     dict(sorted(modules.items(), key=lambda m: -len(m[0]))))
        code_java.read(code[code_java.EXTENSION], self._facts, parsers[code_java.EXTENSION])
        self._functions = self._facts.all_functions()
        self._children = {}         # type name → types that extend, implement or embed it
        for item in (t for found in self._facts.types.values() for t in found):
            for parent in item.parents:
                self._children.setdefault(parent, []).append(item)
        self._go_methods = {}       # Go type name → its method names
        for function in self._functions:
            if ":" in function.owner:
                self._go_methods.setdefault(function.owner, set()).add(function.name)
        self._called = {id(f): self._find_called(f) for f in self._functions}
        self._edges = {key: [e for e in called if e[1].calls or e[1].sql or e[1].end - e[1].start > 3] for key, called in self._called.items()}
        callers = {}
        for function in self._functions:
            for _, target, _ in self._edges[id(function)]:
                callers.setdefault(id(target), set()).add(id(function))
        self._helpers = {key for key, found in callers.items() if len(found) >= HELPER_CALLERS}

    def _text(self, path):
        return (self._repo / path).read_text(encoding="utf-8", errors="replace")

    # ------------------------------------------------------------ types

    def _type(self, name, near):
        """The type with this name; when two apps in the repo both have it, the one closest to the file `near`."""
        found = self._facts.types.get(name, [])
        return max(found, key=lambda t: len(os.path.commonprefix([t.file, near])), default=None)

    def _ancestors(self, name, near):
        """The type's name and those of all types it extends, implements or embeds, also the ones outside the repo."""
        out, todo = [], [name]
        while todo:
            name = todo.pop(0)
            if name not in out:
                out.append(name)
                item = self._type(name, near)
                todo += item.parents if item else []
        return out

    def _kind_of(self, expression, function):
        """TypeRef of an expression in a function, or None."""
        if not expression:
            return None
        kind = expression[0]
        if kind in ("type", "new"):
            return expression[1]
        if kind in ("self", "super"):
            return code_java.TypeRef(function.owner)
        if kind == "static":
            return code_java.TypeRef(expression[1])
        if kind == "member":
            owner = function.owner
            while owner:
                found = self._field(owner, expression[1], function)
                if found:
                    return found
                item = self._type(owner, function.file)
                owner = item.around if item else None
            return None
        if kind == "field":
            on = self._kind_of(expression[1], function)
            return self._field(on.name, expression[2], function) if on else None
        if kind == "element":
            on = self._kind_of(expression[1], function)
            return code_java.TypeRef(on.element) if on and on.element else None
        if kind == "function":
            return self._result(self._facts.functions.get((expression[1], expression[2]), []), expression[3])
        if kind == "call":
            on = self._kind_of(expression[1], function)
            if on is None:
                return None
            if on.element and on.name not in self._facts.types:     # list.get(i), map.get(key), iterator.next()
                return code_java.TypeRef(on.element, on.element if expression[2] in ("iterator", "values", "stream") else None)
            return self._result(self._methods(on.name, expression[2], function.file), 0)
        return None

    def _field(self, type_name, name, function):
        for ancestor in self._ancestors(type_name, function.file):
            item = self._type(ancestor, function.file)
            if item and name in item.fields:
                return self._kind_of(item.fields[name], function)
        return None

    @staticmethod
    def _result(functions, number):
        for function in functions:
            if number < len(function.results):
                return function.results[number][1]
        return None

    def _methods(self, type_name, name, near, count=None):
        """The type's own or inherited method; overloads with another number of parameters only when none fits."""
        for ancestor in self._ancestors(type_name, near):
            item = self._type(ancestor, near)
            found = [f for f in self._facts.functions.get((ancestor, name), []) if item is None or f.file == item.file or ":" in ancestor]
            if found:
                return [f for f in found if count is None or ":" in ancestor or f.parameters == count] or found
        return []

    def _implementations(self, type_name, name, near):
        """Methods that can run when `name` is called on a value of this interface or base type."""
        item = self._type(type_name, near)
        if item and item.interface and ":" in type_name:
            wanted = {m for a in self._ancestors(type_name, near) for m in (self._type(a, near).methods if self._type(a, near) else [])}
            return [f for owner, methods in sorted(self._go_methods.items()) if wanted and wanted <= methods and not self._is_interface(owner, near)
                    for f in self._facts.functions.get((owner, name), [])]
        out, todo, seen = [], list(self._children.get(type_name, [])), set()
        while todo:
            child = todo.pop(0)
            if child.name not in seen:
                seen.add(child.name)
                out += [f for f in self._facts.functions.get((child.name, name), []) if f.calls or f.end > f.start]
                todo += self._children.get(child.name, [])
        return out

    def _is_interface(self, name, near):
        item = self._type(name, near)
        return bool(item and item.interface)

    def _is_kind(self, type_name, names, near):
        return any(a.rsplit(".", 1)[-1] in names for a in self._ancestors(type_name, near)[1:])

    # ------------------------------------------------------------ calls

    def _find_called(self, function):
        """[(line, called function, "" | "one of")] in source order."""
        out = []
        for call in function.calls:
            for target, how in self._targets(call, function):
                if target is not function and not self._is_abstract(target):
                    out.append((call.line, target, how))
            if call.name != "table":
                for handed in self._runs(call, function):
                    out.append((call.line, handed, ""))
        return out

    def _is_abstract(self, function):
        return self._is_interface(function.owner, function.file) and not function.calls and not function.sql

    def _targets(self, call, function):
        on = call.on
        if on and on[0] == "package":
            return [(f, "") for f in self._facts.functions.get((on[1], call.name), [])]
        kind = self._kind_of(on, function)
        if kind is None:
            return []
        if on[0] == "super":
            parents = self._ancestors(kind.name, function.file)[1:]
            return [(f, "") for p in parents[:1] for f in self._methods(p, call.name, function.file, len(call.arguments))]
        found = self._methods(kind.name, call.name, function.file, len(call.arguments))
        concrete = [f for f in found if not self._is_abstract(f)]
        if on[0] in ("static",) or call.name == "<init>" or (concrete and on[0] == "self"):
            return [(f, "") for f in concrete]
        others = [f for f in self._implementations(kind.name, call.name, function.file) if f not in concrete]
        choices = concrete + others
        return [(f, "one of" if len(choices) > 1 else "") for f in choices]

    def _runs(self, call, function):
        """Code that a call sets running: functions passed as a value, tasks given to an executor, started threads."""
        out = []
        for value in call.functions:
            if value.name:
                out += self._referred(value, function)
        names = [k.name for k in (self._kind_of(a, function) for a in call.arguments) if k]
        if call.name == "start":
            kind = self._kind_of(call.on, function)
            names += [kind.name] if kind else []
        for name in names:
            if name in self._facts.types and self._is_kind(name, RUNNABLES, function.file):
                out += self._methods(name, "run", function.file) or self._methods(name, "call", function.file)
        return out

    def _referred(self, value, function):
        if value.owner and value.owner[0] == "package":
            return self._facts.functions.get((value.owner[1], value.name), [])
        kind = self._kind_of(value.owner, function)
        return self._methods(kind.name, value.name, function.file) if kind else []

    # ------------------------------------------------------------ what enters the app

    def entries(self, root="."):
        """[{kind, label, file, line, end, function}] for the app in the folder `root`."""
        out = []

        def add(kind, label, function, start=None, end=None):
            item = {"kind": kind, "label": label, "file": function.file, "line": start or function.start, "end": end or function.end, "function": function.title}
            if item not in out:
                out.append(item)
        started = self._program_starts()
        for function in self._within(root):
            for kind, label in function.marks:
                add(kind, label + (" (%s)" % started[function.owner] if kind == "main" and function.owner in started else ""), function)
            for call in function.calls:
                self._add_registered(call, function, add)
                if call.background and call.on is None:
                    add("background", "goroutine", function, call.functions[0].start, call.functions[0].end)
                elif call.background:
                    for target, _ in self._targets(call, function):
                        if target.endless:
                            add("background", "goroutine", target)
            if any(c.name in ("accept", "Accept") and self._listens(c, function) for c in function.calls):
                add("socket", "accepts connections", function)
        for found in self._facts.types.values():
            for item in found:
                if self._in(item.file, root) and not item.interface:
                    self._add_type_entries(item, add)
        order = ["main", "http", "grpc", "socket", "message", "callback", "schedule", "background", "menu", "registered"]
        return sorted(out, key=lambda e: (order.index(e["kind"]), e["file"], e["line"]))

    def _listens(self, call, function):
        """Is this accept() on a server socket or listener? A library's own channel type counts too."""
        kind = self._kind_of(call.on, function)
        return kind is None or not kind.name.startswith("java.util") and kind.name not in self._facts.types

    def _add_type_entries(self, item, add):
        near = item.file
        if self._is_kind(item.name, {"Thread", "TimerTask"}, near):
            for function in self._methods(item.name, "run", near)[:1]:
                add("background", item.name, function)
        outside = [a for a in self._ancestors(item.name, near)[1:] if a not in self._facts.types and "." in a and not a.startswith(("java.", "javax.swing"))]
        for parent in outside:
            simple = parent.rsplit(".", 1)[-1]
            if simple in PLAIN_PARENTS or simple.endswith(("Exception", "HttpServlet")):
                continue
            for (owner, name), found in self._facts.functions.items():
                if owner == item.name and name not in PLAIN_METHODS:
                    for function in found:
                        if function.overrides and not function.marks and function.calls:
                            add("callback", "%s.%s, called by a library" % (simple, name), function)

    def _add_registered(self, call, function, add):
        """A call or table entry that ties text to code: a route, a message code, a menu item, a job."""
        kind = ("http" if call.name in HTTP_CALLS else "schedule" if call.name in SCHEDULE_CALLS else
                "message" if call.name in MESSAGE_CALLS else "registered")
        label = call.strings[0] if call.strings else None
        if call.name in JAVA_HTTP_CALLS and call.functions and label and label.startswith("/"):
            kind = "http"
        if kind == "http" and label and not re.match(r"^(\S+ )?/", label):
            return
        if kind == "http" and label is not None:
            verb = call.name.upper() if call.name not in ("Handle", "HandleFunc", "Any") else ""
            path = call.prefix + label
            label = path if " " in label else ("%s %s" % (verb, path)).strip()
        if re.match(r"^Register\w+Server$", call.name) and len(call.arguments) == 2:
            made = self._kind_of(call.arguments[1], function)
            for name in sorted(self._go_methods.get(made.name, ())) if made else ():
                if name[0].isupper():
                    add("grpc", "%s/%s" % (call.name[8:-6], name), self._facts.functions[(made.name, name)][0])
            return
        if label is None:
            return
        inline = [v for v in call.functions if not v.name]
        named = [f for v in call.functions if v.name for f in self._referred(v, function)]
        # with middleware, the handler comes last
        if inline and (kind != "registered" or call.name == "table" or not named):
            if kind != "registered" or call.name in ("table", "put", "register", "add"):
                add(kind, label, function, inline[-1].start, inline[-1].end)
        elif named:
            add(kind, label, named[-1])
        elif kind != "registered" and self._made_by(call, function):
            add(kind, label, self._made_by(call, function)[-1])
        else:
            for argument in call.arguments:
                made = self._kind_of(argument, function) if argument != ("self",) else None
                if made is None or made.name not in self._facts.types:
                    continue
                by_name = [(s, self._methods(made.name, s, function.file)) for s in call.strings]
                by_name = [(s, found) for s, found in by_name if found]
                if by_name and (len(call.strings) > 1 or "ethod" in call.name):      # new MenuItem("STOP", "stopConnection", operations): called by reflection
                    text, found = by_name[0]
                    add("menu", "%s, method called by name" % next((s for s in call.strings if s != text), text), found[0])
                    return
                if "ethod" in call.name:
                    continue
                # only an object made for this call: any other object beside a text is just a value
                if kind != "registered" or argument[0] == "new" and call.name != "<init>" or call.name == "table":
                    for method in self._handler_methods(made.name, function.file):
                        if kind != "http" or method.name == "ServeHTTP":
                            add(kind, label, method)

    def _made_by(self, call, function):
        """The repo's functions whose result is an argument of the call: mux.HandleFunc("/x", redeem(service))."""
        out = []
        for argument in call.arguments:
            if argument and argument[0] == "function":
                out += self._facts.functions.get((argument[1], argument[2]), [])
            elif argument and argument[0] == "call":
                kind = self._kind_of(argument[1], function)
                out += self._methods(kind.name, argument[2], function.file) if kind else []
        return out

    def _handler_methods(self, type_name, near):
        """The methods that a type has because of an interface or base type in the repo, or Go's ServeHTTP."""
        parents = [a for a in self._ancestors(type_name, near)[1:] if a in self._facts.types]
        wanted = {m for a in parents for m in self._type(a, near).methods} | {"ServeHTTP"}
        if ":" in type_name:
            for item in (t for found in self._facts.types.values() for t in found):
                if item.interface and item.methods and set(item.methods) <= self._go_methods.get(type_name, set()):
                    wanted |= set(item.methods)
        return [f for m in sorted(wanted - PLAIN_METHODS) for f in self._facts.functions.get((type_name, m), []) if f.calls or f.end > f.start]

    def _program_starts(self):
        """{class name: build file} of the main classes that an Ant, NetBeans, Maven or Gradle build names."""
        out = {}
        for path in self._files:
            if os.path.basename(path) in BUILD_FILES:
                for name in re.findall(r"(?:Main-Class\"?\s+value=\"|Main-Class:\s*|main\.class=|mainClass>|mainClass\s*=\s*['\"]|java[^>]*classname=\")([\w.]+)", self._text(path)):
                    out[name] = "started by " + os.path.basename(path)
        return out

    def _in(self, path, root):
        return root in (".", "", None) or path.startswith(root.rstrip("/") + "/")

    def _within(self, root):
        return [f for f in self._functions if self._in(f.file, root)]

    # ------------------------------------------------------------ how a request is given to its handler

    def selections(self, root="."):
        """Switches and if-chains whose branches lead to different code of the repo."""
        out = []
        for function in self._within(root):
            for selection in function.selections:
                lines = [line for line, target, _ in self._edges[id(function)] if id(target) not in self._helpers]
                leading = sum(1 for b in selection.branches if any(b.start <= line <= b.end for line in lines))
                big = sum(1 for b in selection.branches if b.end - b.start >= 5)
                if leading >= 2 or big >= 2:
                    out.append((function, selection))
        return out

    def classes_by_name(self, root="."):
        """[{file, line, function, name_from, tables, possible}]: handlers chosen by data, not by code."""
        out = []
        for function in self._within(root):
            for found in function.classes_by_name:
                tables = {u.table for f in self._functions if f.owner == function.owner for u in f.sql}
                possible = sorted({f.owner for m in (self._type(found.as_type, function.file).methods if found.as_type in self._facts.types else [])
                                   for f in self._implementations(found.as_type, m, function.file)})
                out.append({"file": function.file, "line": found.line, "function": function.title, "name_from": found.name_from,
                            "tables": sorted(tables), "possible": possible})
        return out

    def classes_in_config(self, root="."):
        """[(file, line, key, class name)]: config files that name a class of the repo. Never a value that isn't one."""
        names = {n for n in self._facts.types if ":" not in n}
        out = []
        for path in self._files:
            if path.endswith(CONFIG_SUFFIXES) and os.path.basename(path) not in BUILD_FILES and self._in(path, root):
                for number, line in enumerate(self._text(path).splitlines(), 1):
                    for word in re.findall(r"[A-Za-z_][\w]*(?:\.[\w]+)+", line):
                        if word in names:
                            out.append((path, number, line.split(word)[0].strip(" \t<>=:\"'")[-60:], word))
        return out

    def tables(self, root="."):
        """{table: {"reads": [place], "writes": [place]}} from SQL text in the code."""
        out, spelling = {}, {}
        for function in self._within(root):
            for use in function.sql:
                entry = out.setdefault(spelling.setdefault(use.table.upper(), use.table), {"reads": [], "writes": []})
                entry["writes" if use.writes else "reads"].append("%s:%d-%d" % (function.file, function.start, function.end))
        return dict(sorted(out.items()))

    def unknown_libraries(self, root="."):
        return {name: len([f for f in files if self._in(f, root)]) for name, files in sorted(self._facts.unknown_packages.items())
                if any(self._in(f, root) for f in files)}

    # ------------------------------------------------------------ the code behind one entry

    def _function_at(self, path, line):
        """The innermost function around a line, or None."""
        return max((f for f in self._functions if f.file == path and f.start <= line <= f.end), key=lambda f: f.start, default=None)

    @staticmethod
    def _range_at(function, line):
        """The lines that an entry stands for: the smallest branch or inline function around it, else the whole function."""
        start, end = function.start, function.end
        branches = [(b.start, b.end) for s in function.selections for b in s.branches]
        branches += [(v.start, v.end) for c in function.calls for v in c.functions if not v.name]
        for low, high in branches:
            if low <= line <= high and high - low < end - start:
                start, end = low, high
        return start, end

    def trace(self, path, line):
        """The code that runs from an entry, or None when no function is there:
        {"start": place, "steps": [{place, function, depth, how}], "helpers": [place], "choices": [...], "more": count}.
        An entry inside a branch of a switch follows only that branch."""
        function = self._function_at(path, line)
        if function is None:
            return None
        start, end = self._range_at(function, line)
        steps, helpers, choices, more = self._reach(function, start, end)

        def place(target):
            return "%s:%d-%d" % (target.file, target.start, target.end)
        return {"start": "%s:%d-%d" % (path, start, end), "in_function": "%s %s" % (place(function), function.title),
                "steps": [{"code": place(target), "function": target.title, "depth": depth, **({"how": how} if how else {})} for target, depth, how in steps],
                "helpers": ["%s %s" % (place(target), target.title) for target in helpers], "choices": choices, "more": more}

    def reached(self, path, line):
        """Every function that can run from an entry, as {(file, first line)}, or None when no function is there. Unlike
        `trace`, without limits: shared helpers and what they call, every possible target, and one-line functions."""
        function = self._function_at(path, line)
        if function is None:
            return None
        start, end = self._range_at(function, line)
        seen, todo = {id(function): function}, [t for number, t, _ in self._called[id(function)] if start <= number <= end]
        while todo:
            target = todo.pop()
            if id(target) not in seen:
                seen[id(target)] = target
                todo += [t for _, t, _ in self._called[id(target)]]
        return {(f.file, f.start) for f in seen.values()}

    def _reach(self, function, start, end):
        """What runs from these lines of a function: ([(function, depth, how)] in call order, [shared helper], [choice], count left out)."""
        steps, helpers, choices, seen, more = [], [], [], {id(function)}, 0

        def follow(current, low, high, depth):
            nonlocal more
            by_line = {}
            for number, target, how in self._edges[id(current)]:
                if low <= number <= high:
                    by_line.setdefault(number, []).append((target, how))
            for number, targets in sorted(by_line.items()):
                if len([t for t, how in targets if how]) > MAX_IMPLEMENTATIONS:
                    text = "%s:%d calls one of: %s" % (current.file, number, ", ".join(sorted(t.title for t, _ in targets)))
                    if text not in choices:
                        choices.append(text)
                    continue
                for target, how in targets:
                    if id(target) in seen:
                        continue
                    seen.add(id(target))
                    if id(target) in self._helpers:
                        helpers.append(target)
                    elif len(steps) >= MAX_STEPS:
                        more += 1
                    else:
                        steps.append((target, depth, how))
                        follow(target, target.start, target.end, depth + 1)
        follow(function, start, end, 1)
        return steps, helpers, choices, more

    # ------------------------------------------------------------ what an entry does, and which entries look alike

    def _does(self, function, start, end):
        """" · writes A, B · calls out: Socket" for the code behind these lines, or ""."""
        steps, helpers, _, _ = self._reach(function, start, end)
        whole = [target for target, _, _ in steps] + helpers + ([function] if (start, end) == (function.start, function.end) else [])
        writes = sorted({use.table for f in whole for use in f.sql if use.writes})
        calls = [(f, c) for f in whole for c in f.calls]
        calls += [(function, c) for c in function.calls if function not in whole and start <= c.line <= end]
        out = sorted({name for f, call in calls for name in [self._outside(call, f)] if name})
        return "".join(" · %s %s" % (word, ", ".join(names[:6]) + (" …" if len(names) > 6 else ""))
                       for word, names in (("writes", writes), ("calls out:", out)) if names)

    def _outside(self, call, function):
        """The name of the client when a call talks to another system."""
        if call.on and call.on[0] == "package":
            return "%s.%s" % (call.on[1].rsplit("/", 1)[-1].split(" ")[-1], call.name) if call.name in OUTSIDE_CALLS.get(call.on[1], ()) else None
        kind = self._kind_of(call.on, function)
        if kind is None or kind.name in self._facts.types:
            return None
        name = kind.name if ":" in kind.name else kind.name.rsplit(".", 1)[-1]
        opens = name in SOCKETS and call.name in ("<init>", "connect", "open")
        return re.split(r"[/:]", name)[-1] if name in OUTSIDE_TYPES or opens else None

    def _call_shape(self, function, start, end):
        """The calls behind these lines in order, each as its first word: createUser and createProduct are both "create"."""
        steps, _, _, _ = self._reach(function, start, end)
        calls = [c for c in function.calls if start <= c.line <= end] + [c for target, _, _ in steps for c in target.calls]
        return [re.match(r"[A-Z]*[a-z0-9<>_]*", c.name).group(0).lower() for c in calls]

    def similar(self, root="."):
        """[[entry]]: HTTP and gRPC entries that make the same calls in the same order, on other types or tables."""
        shapes = []
        for entry in self.entries(root):
            if entry["kind"] in ("http", "grpc"):
                shape = self._call_shape(self._function_at(entry["file"], entry["line"]), entry["line"], entry["end"])
                if len(shape) >= SIMILAR_CALLS:
                    shapes.append((entry, shape))
        groups = []                 # [(first entry, its shape, entries)]
        for entry, shape in shapes:
            verb = entry["label"].split(" ")[0]
            for first, model, members in groups:
                if first["kind"] == entry["kind"] and (entry["kind"] == "grpc" or first["label"].split(" ")[0] == verb):
                    match = difflib.SequenceMatcher(None, model, shape, autojunk=False)
                    if match.real_quick_ratio() >= SIMILAR and match.quick_ratio() >= SIMILAR and match.ratio() >= SIMILAR:
                        members.append(entry)
                        break
            else:
                groups.append((entry, shape, [entry]))
        return [members for _, _, members in groups if len(members) > 1]

    # ------------------------------------------------------------ text for agents

    def overview(self, root="."):
        """Everything above as compact text."""
        parts = []

        def part(title, lines):
            if lines:
                hidden = len(lines) - MAX_LINES
                parts.append("## %s\n%s%s" % (title, "\n".join("- " + line for line in lines[:MAX_LINES]),
                                              "\n- … and %d more: `code_index.py show`" % hidden if hidden > 0 else ""))
        part("Entry points", ["%s · %s · %s:%d-%d %s%s" % (e["kind"], e["label"], e["file"], e["line"], e["end"], e["function"],
                                                       self._does(self._function_at(e["file"], e["line"]), e["line"], e["end"])) for e in self.entries(root)])
        part("Entries that look alike", [" = ".join("`%s`" % e["label"] for e in group) for group in self.similar(root)])
        selections = self.selections(root)
        largest = sorted(selections, key=lambda s: -len(s[1].branches))[:MAX_SELECTIONS]
        for function, selection in (s for s in selections if s in largest):
            seen, lines = set(), []
            for branch in selection.branches:
                again = [v for v in branch.values if v in seen]
                seen |= set(branch.values)
                lines.append("%s · %d-%d%s%s" % (", ".join(branch.values), branch.start, branch.end, self._does(function, branch.start, branch.end),
                                               " · NEVER REACHED: %s is already handled above" % ", ".join(again) if again else ""))
            part("Selection by `%s` in %s · %s:%d" % (selection.subject, function.title, function.file, selection.line), lines)
        part("Handlers chosen by data", ["%s:%d %s loads the class named by `%s`%s%s" % (
            c["file"], c["line"], c["function"], c["name_from"], " · tables read here: %s" % ", ".join(c["tables"]) if c["tables"] else "",
            " · classes that fit: %s" % ", ".join(c["possible"]) if c["possible"] else "") for c in self.classes_by_name(root)])
        part("Config files that name classes", ["%s:%d `%s` → %s" % found for found in self.classes_in_config(root)])
        part("Tables in SQL text", ["%s · %s" % (name, " · ".join("%s %s" % (word, ", ".join(use[word][:4]) + (" …" if len(use[word]) > 4 else ""))
                                                                  for word in ("reads", "writes") if use[word]))
                                    for name, use in self.tables(root).items()])
        part("Libraries without source here", ["`%s`, imported by %d files" % item for item in self.unknown_libraries(root).items()])
        return "\n\n".join(parts) + "\n" if parts else ""


def main():
    host.print_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["show", "trace"])
    parser.add_argument("entry", nargs="?", help="trace: <file>:<line>")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--root", default=".", help="the app's folder in the repo")
    args = parser.parse_args()
    try:
        index = CodeIndex(args.repo)
    except ParserMissing:
        sys.exit("The code index needs tree-sitter: run setup_check.py install")
    if args.command == "show":
        print(index.overview(args.root) or "No Go or Java code found.")
        return
    path, _, line = (args.entry or "").rpartition(":")
    if not line.split("-")[0].isdigit():
        parser.error("trace needs <file>:<line>")
    found = index.trace(path, int(line.split("-")[0]))
    print(json.dumps(found, ensure_ascii=False, indent=1) if found else "No function at %s" % args.entry)


if __name__ == "__main__":
    main()
