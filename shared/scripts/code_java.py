"""Reads Java source files into SourceFacts (code_model.py). Knows Java's syntax, and the annotations and base types
that make a method an entry point."""
import re

from code_model import (Branch, Call, ClassByName, Function, FunctionRef, Selection, Type, TypeRef,
                        descendants, first_line, last_line, short, sql_uses, text_of)

EXTENSION = ".java"
TYPE_NODES = ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration", "annotation_type_declaration")
HTTP = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "DeleteMapping": "DELETE", "PatchMapping": "PATCH",
        "RequestMapping": "", "GET": "GET", "POST": "POST", "PUT": "PUT", "DELETE": "DELETE", "PATCH": "PATCH"}
MESSAGES = {"KafkaListener", "RabbitListener", "JmsListener", "SqsListener", "StreamListener", "Incoming"}
SERVLET_METHODS = {"doGet": "GET", "doPost": "POST", "doPut": "PUT", "doDelete": "DELETE", "service": "ANY"}
# a package that starts like this is a public library; anything else without source is probably the company's own
JAVA_LANG = {"String", "Object", "Integer", "Long", "Short", "Byte", "Double", "Float", "Boolean", "Character", "Number", "Math", "System",
             "Class", "Thread", "Runnable", "Iterable", "Comparable", "Exception", "RuntimeException", "Error", "Throwable", "Void", "Enum",
             "StringBuilder", "StringBuffer", "Process", "Runtime", "AutoCloseable", "Cloneable", "CharSequence", "Record", "Override"}
PUBLIC_RE = re.compile(r"^(javax?|jakarta|jdk|sun|kotlin|scala|lombok|junit|groovy|oracle|android|[a-z]{2,3}|info|biz|edu)\.")


def read(files, facts, parse):
    """`files`: {path in the repo: source bytes}. `parse`: bytes → syntax tree root."""
    units = [_Unit(path, parse(source)) for path, source in files.items()]
    for unit in units:
        unit.declare(facts)
    constants = {}
    for unit in units:
        constants.update(unit.constants)
    for unit in units:
        unit.read_types(facts, constants)


def _name(node):
    return text_of(node.child_by_field_name("name"))


def _string(node):
    """The value of a string literal."""
    return "".join(text_of(c) for c in node.named_children if c.type in ("string_fragment", "escape_sequence", "multiline_string_fragment"))


class _Unit:
    """One source file."""

    def __init__(self, path, root):
        self.path = path
        self._root = root
        self._package = ""
        self._imports, self._wildcards = {}, []
        self._declared = []         # (node, qualified name, name of the type around it)
        self.constants = {}         # constant name → text
        for node in root.named_children:
            if node.type == "package_declaration":
                self._package = text_of(node.named_children[-1])
            elif node.type == "import_declaration":
                target = text_of(next(c for c in node.named_children if c.type in ("scoped_identifier", "identifier")))
                static = any(c.type == "static" for c in node.children)
                if any(c.type == "asterisk" for c in node.named_children):
                    self._wildcards.append(target)
                else:
                    target = target.rsplit(".", 1)[0] if static else target
                    self._imports[target.rsplit(".", 1)[-1]] = target

    def declare(self, facts):
        def visit(node, around):
            for child in node.named_children:
                if child.type in TYPE_NODES:
                    name = ".".join(filter(None, [around or self._package, _name(child)]))
                    self._declared.append((child, name, around))
                    facts.add_type(Type(name, self.path, first_line(child), last_line(child), around=around,
                                        interface=child.type == "interface_declaration"))
                    visit(child.child_by_field_name("body"), name)
                elif child.type == "enum_body_declarations":
                    visit(child, around)
                elif child.type in ("field_declaration", "constant_declaration"):
                    for item in child.named_children:
                        value = item.child_by_field_name("value") if item.type == "variable_declarator" else None
                        if value is not None and value.type in ("string_literal", "decimal_integer_literal", "character_literal"):
                            self.constants[_name(item)] = _string(value) if value.type == "string_literal" else text_of(value)
        visit(self._root, None)

    def read_types(self, facts, constants):
        for target in list(self._imports.values()) + self._wildcards:
            package = target if target in self._wildcards else target.rsplit(".", 1)[0]
            if not PUBLIC_RE.match(target) and target not in facts.types and not any(t.startswith(package + ".") for t in facts.types):
                facts.unknown_packages.setdefault(package.split(".")[0], set()).add(self.path)
        for node, name, around in self._declared:
            item = next(t for t in facts.types[name] if t.file == self.path)
            _TypeReader(self, facts, constants, node, item).read()

    def type_name(self, simple, inside, facts):
        """Qualified name for a type name used in this file, inside the type `inside`."""
        first, _, rest = simple.partition(".")
        around = inside
        while around:
            if around + "." + simple in facts.types:
                return around + "." + simple
            around = around.rpartition(".")[0]
        if first in self._imports:
            return self._imports[first] + ("." + rest if rest else "")
        for package in [self._package] + self._wildcards:
            if "%s.%s" % (package, simple) in facts.types:
                return "%s.%s" % (package, simple)
        # from a library, then: with `import org.jpos.iso.*` and `import java.util.*`, more likely the less common one
        libraries = sorted((w for w in self._wildcards if not any(t.startswith(w + ".") for t in facts.types)), key=lambda w: w.startswith("java."))
        return "%s.%s" % (libraries[0], simple) if libraries and simple[0].isupper() and first not in JAVA_LANG else simple


class _TypeReader:
    def __init__(self, unit, facts, constants, node, item):
        self._unit, self._facts, self._constants, self._node, self._type = unit, facts, constants, node, item

    def read(self):
        body = self._node.child_by_field_name("body")
        for part in ("superclass", "interfaces", "extends_interfaces"):
            node = self._node.child_by_field_name(part) or next((c for c in self._node.named_children if c.type == part), None)
            if node is not None:
                items = node.named_children[0].named_children if node.named_children[0].type == "type_list" else node.named_children
                self._type.parents += [self._ref(i).name for i in items]
        members = list(body.named_children)
        members += [m for c in body.named_children if c.type == "enum_body_declarations" for m in c.named_children]
        for member in members:
            if member.type in ("field_declaration", "constant_declaration"):
                ref = self._ref(member.child_by_field_name("type"))
                for item in member.named_children:
                    if item.type == "variable_declarator":
                        self._type.fields[_name(item)] = ("type", ref)
        path = self._annotation_text(self._node, ("RequestMapping", "Path")) or ""
        for member in members:
            if member.type in ("method_declaration", "constructor_declaration", "compact_constructor_declaration"):
                self._read_function(member, path)
            elif member.type in ("static_initializer", "block"):
                self._read_body(member, Function(self._type.name, "<static>", self._unit.path, first_line(member), last_line(member)), {})

    # ------------------------------------------------------------ functions

    def _read_function(self, node, class_path):
        name = "<init>" if "constructor" in node.type else _name(node)
        function = Function(self._type.name, name, self._unit.path, first_line(node), last_line(node))
        names = {}
        parameters = node.child_by_field_name("parameters")
        for item in parameters.named_children if parameters is not None else ():
            if item.type in ("formal_parameter", "spread_parameter"):
                kind = item.child_by_field_name("type") or item.named_children[0]
                declared = item.child_by_field_name("name") or item.named_children[-1].child_by_field_name("name")
                names[text_of(declared)] = ("type", self._ref(kind))
                function.parameters += 1
        result = node.child_by_field_name("type")
        if result is not None and result.type != "void_type":
            function.results = [("type", self._ref(result))]
        function.overrides = self._annotation(node, ("Override",)) is not None
        self._mark(node, function, class_path)
        if self._type.interface:
            self._type.methods.append(name)
        body = node.child_by_field_name("body")
        if body is not None:
            self._read_body(body, function, names)
        else:
            self._facts.add_function(function)      # abstract: it still tells what a call on it returns

    def _mark(self, node, function, class_path):
        for annotation in self._annotations(node):
            kind = _name(annotation).rsplit(".", 1)[-1]
            if kind in HTTP:
                own = self._annotation_text(node, (kind,)) or self._annotation_text(node, ("Path",)) or ""
                verb = HTTP[kind] or (re.findall(r"RequestMethod\.(\w+)", text_of(annotation)) or ["ANY"])[0]
                route = "/" + "/".join(p.strip("/") for p in (class_path, own) if p.strip("/"))
                function.marks.append(("http", "%s %s" % (verb, route)))
            elif kind in MESSAGES:
                function.marks.append(("message", "%s %s" % (kind, self._annotation_text(node, (kind,)) or "")))
            elif kind == "Scheduled":
                function.marks.append(("schedule", short(annotation)))
        if function.name == "main" and function.parameters == 1 and "static" in text_of(node).split("(")[0]:
            function.marks.append(("main", "program start"))
        if function.name in SERVLET_METHODS and any(p.endswith("HttpServlet") for p in self._type.parents):
            route = self._annotation_text(self._node, ("WebServlet",)) or self._type.name
            function.marks.append(("http", "%s %s" % (SERVLET_METHODS[function.name], route)))

    @staticmethod
    def _annotations(node):
        modifiers = next((c for c in node.named_children if c.type == "modifiers"), None)
        return [c for c in modifiers.named_children if c.type in ("annotation", "marker_annotation")] if modifiers is not None else []

    def _annotation(self, node, names):
        return next((a for a in self._annotations(node) if _name(a).rsplit(".", 1)[-1] in names), None)

    def _annotation_text(self, node, names):
        """The first text in an annotation's arguments, constants included."""
        annotation = self._annotation(node, names)
        for item in descendants(annotation) if annotation is not None else ():
            if item.type == "string_literal":
                return _string(item)
            if item.type == "identifier" and text_of(item) in self._constants:
                return self._constants[text_of(item)]
        return None

    def _read_body(self, body, function, names):
        nodes = list(descendants(body, skip=TYPE_NODES))
        for node in nodes:
            self._declare_local(node, names)
        scope = _Scope(self, names)
        sql = {}
        for node in nodes:
            if node.type in ("method_invocation", "object_creation_expression", "explicit_constructor_invocation"):
                call = self._read_call(node, scope)
                function.calls.append(call)
                if call.name == "forName" and call.on == ("static", "Class"):
                    self._class_by_name(node, function)
            elif node.type in ("switch_expression", "switch_statement"):
                function.selections.append(self._read_switch(node))
            elif node.type == "if_statement" and not (node.parent.type == "if_statement" and node.parent.child_by_field_name("alternative") == node):
                chain = self._read_if_chain(node)
                if chain:
                    function.selections.append(chain)
            elif node.type == "string_literal":
                sql.setdefault(self._sql_group(node), []).append(_string(node))
        function.sql = sql_uses(sql.values())
        self._facts.add_function(function)

    def _declare_local(self, node, names):
        if node.type == "local_variable_declaration":
            kind = node.child_by_field_name("type")
            for item in node.named_children:
                if item.type == "variable_declarator":
                    value = item.child_by_field_name("value")
                    known = text_of(kind) != "var" or value is None
                    names[_name(item)] = ("type", self._ref(kind)) if known else _Scope(self, names).expression(value)
        elif node.type in ("enhanced_for_statement", "resource") and node.child_by_field_name("name") is not None:
            names[_name(node)] = ("type", self._ref(node.child_by_field_name("type")))

    @staticmethod
    def _sql_group(node):
        """Strings joined by + belong together, and so do the append() calls on one builder."""
        while node.parent.type in ("binary_expression", "parenthesized_expression"):
            node = node.parent
        call = node.parent.parent
        if call.type == "method_invocation" and _name(call) == "append" and call.child_by_field_name("object") is not None:
            target = call.child_by_field_name("object")
            while target.type == "method_invocation" and target.child_by_field_name("object") is not None:
                target = target.child_by_field_name("object")
            return text_of(target)
        if call.type == "object_creation_expression" and call.parent.type == "variable_declarator":
            return _name(call.parent)       # new StringBuilder("SELECT ...")
        return node.id

    def _read_call(self, node, scope):
        arguments = node.child_by_field_name("arguments")
        items = [a for a in arguments.named_children if "comment" not in a.type] if arguments is not None else []
        if node.type == "method_invocation":
            on = node.child_by_field_name("object")
            call = Call(_name(node), first_line(node.child_by_field_name("name")), scope.expression(on) if on is not None else ("self",))
        elif node.type == "object_creation_expression":
            call = Call("<init>", first_line(node), ("type", self._ref(node.child_by_field_name("type"))))
        else:
            call = Call("<init>", first_line(node), ("super",) if text_of(node).startswith("super") else ("self",))
        for item in items:
            call.arguments.append(scope.expression(item))
            if item.type == "string_literal":
                call.strings.append(_string(item))
            elif item.type in ("identifier", "field_access"):
                constant = text_of(item).rsplit(".", 1)[-1]
                if constant in self._constants and constant not in scope.names:
                    call.strings.append(self._constants[constant])
            elif item.type == "method_reference":
                call.functions.append(FunctionRef(scope.expression(item.named_children[0]) if text_of(item)[:4] != "this" else ("self",),
                                                  text_of(item).rsplit("::", 1)[-1], None, None))
            elif item.type == "lambda_expression":
                call.functions.append(FunctionRef(None, None, first_line(item), last_line(item)))
        return call

    def _class_by_name(self, node, function):
        name = node.child_by_field_name("arguments").named_children[0]
        if name.type == "string_literal":
            function.calls.append(Call("<init>", first_line(node), ("type", TypeRef(_string(name)))))
            return
        outer = node
        while outer.parent is not None and outer.type not in ("cast_expression", "local_variable_declaration") and "statement" not in outer.type:
            outer = outer.parent
        kind = outer.child_by_field_name("type") if outer.type in ("cast_expression", "local_variable_declaration") else None
        function.classes_by_name.append(ClassByName(first_line(node), short(name), self._ref(kind).name if kind is not None else None))

    # ------------------------------------------------------------ selections

    def _read_switch(self, node):
        branches, values, start = [], [], None
        for group in node.child_by_field_name("body").named_children:
            labels = [c for c in group.named_children if c.type == "switch_label"]
            for label in labels:
                values += [self._constant(v) for v in label.named_children] or ["default"]
            start = start or first_line(group)
            if len(group.named_children) > len(labels):     # labels without statements share the next group's
                branches.append(Branch(values, start, last_line(group)))
                values, start = [], None
        return Selection(short(node.child_by_field_name("condition").named_children[0]), first_line(node), branches)

    def _read_if_chain(self, node):
        """An if-chain of three or more branches that all compare the same value with constants, or None."""
        line, branches, subjects = first_line(node), [], set()
        while node is not None and node.type == "if_statement":
            compared = self._comparison(node.child_by_field_name("condition"))
            if not compared:
                return None
            subjects.add(compared[0])
            body = node.child_by_field_name("consequence")
            branches.append(Branch(compared[1], first_line(node), last_line(body)))
            node = node.child_by_field_name("alternative")
        if len(branches) < 3 or len(subjects) != 1:
            return None
        if node is not None:
            branches.append(Branch(["default"], first_line(node), last_line(node)))
        return Selection(subjects.pop(), line, branches)

    def _comparison(self, node):
        """(compared value's text, [constants]) of a condition, or None."""
        while node.type == "parenthesized_expression":
            node = node.named_children[0]
        if node.type == "binary_expression":
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            operator = text_of(node.child_by_field_name("operator"))
            if operator == "||":
                sides = self._comparison(left), self._comparison(right)
                return (sides[0][0], sides[0][1] + sides[1][1]) if all(sides) and sides[0][0] == sides[1][0] else None
            if operator != "==":
                return None
        elif node.type == "method_invocation" and _name(node) in ("equals", "equalsIgnoreCase") and node.child_by_field_name("object") is not None:
            left, right = node.child_by_field_name("object"), node.child_by_field_name("arguments").named_children[0]
        else:
            return None
        for value, constant in ((left, right), (right, left)):
            if self._is_constant(constant) and not self._is_constant(value):
                return short(value), [self._constant(constant)]
        return None

    @staticmethod
    def _is_constant(node):
        return node.type.endswith("_literal") and node.type != "null_literal" or bool(re.match(r"^(\w+\.)*[A-Z][A-Z0-9_]+$", text_of(node)))

    def _constant(self, node):
        if node.type == "string_literal":
            return _string(node)
        return self._constants.get(text_of(node).rsplit(".", 1)[-1], text_of(node))

    def _ref(self, node):
        """TypeRef of a type node."""
        if node.type == "annotated_type":
            node = node.named_children[-1]
        if node.type == "array_type":
            return TypeRef("[]", self._ref(node.child_by_field_name("element")).name)
        element = None
        if node.type == "generic_type":
            inner = next((c for c in node.named_children if c.type == "type_arguments"), None)
            if inner is not None and inner.named_children and inner.named_children[-1].type != "wildcard":
                element = self._ref(inner.named_children[-1]).name
            node = node.named_children[0]
        return TypeRef(self.type_name(text_of(node)), element)

    def type_name(self, simple):
        return self._unit.type_name(simple, self._type.name, self._facts)

    def is_type(self, text):
        return self.type_name(text) in self._facts.types or bool(re.match(r"^[A-Z]\w*[a-z]\w*$|^[A-Z]$", text))


class _Scope:
    """Turns syntax into expressions, with a function's local names."""

    def __init__(self, reader, names):
        self._reader, self.names = reader, names

    def expression(self, node):
        kind, part = node.type, node.child_by_field_name
        if kind == "identifier":
            text = text_of(node)
            if text in self.names:
                return self.names[text]
            return ("static", self._reader.type_name(text)) if self._reader.is_type(text) else ("member", text)
        if kind == "this":
            return ("self",)
        if kind == "super":
            return ("super",)
        if kind == "parenthesized_expression":
            return self.expression(node.named_children[0])
        if kind in ("object_creation_expression", "cast_expression"):
            return ("new" if kind.startswith("object") else "type", self._reader._ref(part("type")))
        if kind == "class_literal":
            return ("new", TypeRef(self._reader.type_name(text_of(node.named_children[0]))))
        if kind == "method_invocation":
            return ("call", self.expression(part("object")) if part("object") is not None else ("self",), _name(node))
        if kind == "field_access":
            return ("field", self.expression(part("object")), text_of(part("field")))
        if kind == "array_access":
            return ("element", self.expression(part("array")))
        return None
