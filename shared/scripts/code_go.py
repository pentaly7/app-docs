"""Reads Go source files into SourceFacts (code_model.py). Knows Go's syntax. A package is named by its folder in
the repo; a type is "folder:Name"."""
import posixpath
import re

from code_model import (Branch, Call, Function, FunctionRef, Selection, Type, TypeRef, descendants, first_line,
                        last_line, short, sql_uses, text_of)

EXTENSION = ".go"
GROUPS = {"Group", "PathPrefix", "Route", "With"}       # router methods that return, or pass on, a router under a path
STRINGS = ("interpreted_string_literal", "raw_string_literal")


def read(files, facts, parse, modules):
    """`files`: {path in the repo: source bytes}. `parse`: bytes → syntax tree root. `modules`: {module path: its folder}."""
    units = [_Unit(path, parse(source), modules) for path, source in files.items() if not path.endswith("_test.go")]
    constants = {}
    for unit in units:
        unit.declare(facts, constants)
    for unit in units:
        unit.read(facts, constants)


def _name(node):
    return text_of(node.child_by_field_name("name"))


def _string(node):
    return text_of(node)[1:-1]


class _Unit:
    """One source file."""

    def __init__(self, path, root, modules):
        self.path, self._root = path, root
        self.package = posixpath.dirname(path) or "."
        self.imports = {}
        for node in descendants(root, skip=("function_declaration", "method_declaration")):
            if node.type == "import_spec":
                target = _string(node.child_by_field_name("path"))
                alias = node.child_by_field_name("name")
                name = text_of(alias) if alias is not None else re.sub(r"^v\d+$", "", target.rsplit("/", 1)[-1]) or target.split("/")[-2]
                self.imports[name] = self._folder(target, modules)

    @staticmethod
    def _folder(target, modules):
        for module, folder in modules.items():
            if target == module or target.startswith(module + "/"):
                return posixpath.normpath(posixpath.join(folder, target[len(module):].strip("/"))) or "."
        return "import " + target

    def declare(self, facts, constants):
        for node in descendants(self._root, skip=("function_declaration", "method_declaration")):
            if node.type == "type_spec":
                kind = node.child_by_field_name("type")
                item = Type("%s:%s" % (self.package, _name(node)), self.path, first_line(node), last_line(node), interface=kind.type == "interface_type")
                facts.add_type(item)
                if kind.type == "interface_type":
                    item.methods = [_name(m) for m in kind.named_children if m.type == "method_elem"]
                    item.parents = [self.ref(t).name for m in kind.named_children if m.type == "type_elem" for t in m.named_children]
                    for method in (m for m in kind.named_children if m.type == "method_elem"):
                        facts.add_function(Function(item.name, _name(method), self.path, first_line(method), last_line(method),
                                                    results=self.results(method)))
                elif kind.type == "struct_type":
                    for member in descendants(kind, skip=("field_declaration",)):
                        if member.type == "field_declaration":
                            names = member.children_by_field_name("name")
                            ref = self.ref(member.child_by_field_name("type"))
                            for name in names:
                                item.fields[text_of(name)] = ("type", ref)
                            if not names:       # embedded
                                item.parents.append(ref.name)
                                item.fields[re.split(r"[:.]", ref.name)[-1]] = ("type", ref)
            elif node.type == "const_spec" and node.child_by_field_name("value") is not None:
                value = node.child_by_field_name("value").named_children[0]
                if value.type in STRINGS or value.type == "int_literal":
                    constants[(self.package, _name(node))] = _string(value) if value.type in STRINGS else text_of(value)

    def read(self, facts, constants):
        scope = _Scope(self, {}, constants)
        for node in self._root.named_children:
            if node.type in ("function_declaration", "method_declaration"):
                self._read_function(node, facts, constants)
            elif node.type == "var_declaration":        # handler maps and command tables at package level
                function = Function(self.package, "var", self.path, first_line(node), last_line(node))
                _read_body(node, function, scope)
                if function.calls:
                    facts.add_function(function)

    def _read_function(self, node, facts, constants):
        names, owner = {}, self.package
        receiver = node.child_by_field_name("receiver")
        for group in filter(None, (receiver, node.child_by_field_name("parameters"))):
            for item in group.named_children:
                if item.child_by_field_name("type") is not None:
                    for name in item.children_by_field_name("name"):
                        names[text_of(name)] = ("type", self.ref(item.child_by_field_name("type")))
                    if group == receiver:
                        owner = self.ref(item.child_by_field_name("type")).name
        function = Function(owner, _name(node), self.path, first_line(node), last_line(node), results=self.results(node))
        if function.name == "main" and self._is_program():
            function.marks.append(("main", "program start"))
        body = node.child_by_field_name("body")
        if body is not None:
            _read_body(body, function, _Scope(self, names, constants))
        facts.add_function(function)

    def _is_program(self):
        clause = next(c for c in self._root.named_children if c.type == "package_clause")
        return text_of(clause.named_children[0]) == "main"

    def results(self, node):
        result = node.child_by_field_name("result")
        if result is None:
            return []
        if result.type != "parameter_list":
            return [("type", self.ref(result))]
        return [("type", self.ref(p.child_by_field_name("type"))) for p in result.named_children if p.child_by_field_name("type") is not None]

    def ref(self, node):
        """TypeRef of a type node."""
        if node.type in ("pointer_type", "parenthesized_type"):
            return self.ref(node.named_children[-1])
        if node.type == "generic_type":
            return self.ref(node.child_by_field_name("type"))
        if node.type in ("slice_type", "array_type", "channel_type", "map_type"):
            inner = node.child_by_field_name("value") or node.child_by_field_name("element") or node.named_children[-1]
            return TypeRef("[]", self.ref(inner).name)
        if node.type == "qualified_type":
            package = text_of(node.child_by_field_name("package"))
            return TypeRef("%s:%s" % (self.imports.get(package, "import " + package), _name(node)))
        return TypeRef("%s:%s" % (self.package, text_of(node)))


def _read_body(body, function, scope):
    nodes = list(descendants(body))
    for node in nodes:
        scope.declare_local(node)
    sql = {}
    for node in nodes:
        if node.type == "call_expression":
            call = _read_call(node, scope)
            if call is not None:
                function.calls.append(call)
        elif node.type == "composite_literal":
            function.calls += _read_table(node, scope)
        elif node.type == "expression_switch_statement" and node.child_by_field_name("value") is not None:
            function.selections.append(_read_switch(node, scope))
        elif _is_endless(node):
            function.endless = True
        elif node.type == "go_statement" and any(_is_endless(n) for n in descendants(node)):
            started = node.named_children[0].child_by_field_name("function")
            if started is not None and started.type == "func_literal":
                inline = FunctionRef(None, None, first_line(started), last_line(started))
                function.calls.append(Call("go", first_line(node), None, functions=[inline], background=True))
        elif node.type in STRINGS:
            outer = node
            while outer.parent.type in ("binary_expression", "parenthesized_expression"):
                outer = outer.parent
            sql.setdefault(outer.id, []).append(_string(node))
    function.sql = sql_uses(sql.values())


def _is_endless(node):
    return node.type == "for_statement" and len(node.named_children) == 1


def _read_call(node, scope):
    target = node.child_by_field_name("function")
    arguments = node.child_by_field_name("arguments").named_children
    if target.type == "identifier":
        call = Call(text_of(target), first_line(node), ("package", scope.package))
    elif target.type == "selector_expression":
        operand = target.child_by_field_name("operand")
        call = Call(text_of(target.child_by_field_name("field")), first_line(target.child_by_field_name("field")), scope.expression(operand))
        call.prefix = scope.prefix_at(node, operand)
    else:
        return None
    call.background = node.parent.type == "go_statement"
    for item in arguments:
        call.arguments.append(scope.expression(item))
        value = scope.constant(item)
        if value is not None:
            call.strings.append(value)
        call.functions += scope.function_values(item)
    after = node.parent         # gorilla: r.HandleFunc("/x", h).Methods("POST")
    if after.type == "selector_expression" and text_of(after.child_by_field_name("field")) == "Methods" and after.parent.type == "call_expression":
        verbs = [scope.constant(a) or text_of(a).rsplit("Method", 1)[-1].upper() for a in after.parent.child_by_field_name("arguments").named_children]
        call.strings = ["%s %s" % (",".join(verbs), call.strings[0] if call.strings else "")]
    return call


def _read_table(node, scope):
    """A map or struct literal that ties text to functions: one Call per entry, named "table"."""
    out, name = [], None
    for item in node.child_by_field_name("body").named_children:
        if item.type != "keyed_element":
            continue
        key, value = [c.named_children[0] if c.type == "literal_element" and c.named_children else c for c in item.named_children[:2]]
        label = scope.constant(key)
        if label is None:       # a struct field: {Use: "import", Run: runImport}
            name = scope.constant(value) if text_of(key) in ("Use", "Name") else name
            label = name if text_of(key) in ("Run", "RunE", "Action", "Handler") else None
        functions = scope.function_values(value)
        made = scope.expression(value)
        if label is not None and (functions or (made and made[0] in ("type", "function"))):
            out.append(Call("table", first_line(item), None, [made], [label], functions))
    return out


def _read_switch(node, scope):
    branches = []
    for case in node.named_children:
        if case.type in ("expression_case", "default_case"):
            value = case.child_by_field_name("value")
            values = [scope.constant(v) or text_of(v) for v in value.named_children] if value is not None else ["default"]
            branches.append(Branch(values, first_line(case), last_line(case)))
    return Selection(short(node.child_by_field_name("value")), first_line(node), branches)


class _Scope:
    """Turns syntax into expressions, with a function's local names."""

    def __init__(self, unit, names, constants):
        self._unit, self._names, self._constants = unit, names, constants
        self._prefixes = {}     # router variable → the path of its group
        self.package = unit.package

    def declare_local(self, node):
        if node.type == "short_var_declaration":
            left, right = (node.child_by_field_name(side).named_children for side in ("left", "right"))
            for i, name in enumerate(left):
                value = right[i] if len(right) == len(left) else right[0]
                self._names[text_of(name)] = self.expression(value, i if len(right) < len(left) else 0)
                self._prefixes[text_of(name)] = self._group_path(value)
        elif node.type == "var_spec":
            kind, value = node.child_by_field_name("type"), node.child_by_field_name("value")
            for i, name in enumerate(node.children_by_field_name("name")):
                if kind is not None:
                    self._names[text_of(name)] = ("type", self._unit.ref(kind))
                elif value is not None and i < len(value.named_children):
                    self._names[text_of(name)] = self.expression(value.named_children[i])
        elif node.type == "range_clause" and node.child_by_field_name("left") is not None:
            item = node.child_by_field_name("left").named_children[-1]
            self._names[text_of(item)] = ("element", self.expression(node.child_by_field_name("right")))
        elif node.type == "parameter_declaration":      # of a function literal
            for name in node.children_by_field_name("name"):
                self._names[text_of(name)] = ("type", self._unit.ref(node.child_by_field_name("type")))

    def expression(self, node, result=0):
        kind, part = node.type, node.child_by_field_name
        if kind == "identifier":
            text = text_of(node)
            if text in self._names:
                return self._names[text]
            return ("package", self._unit.imports[text]) if text in self._unit.imports else None
        if kind == "selector_expression":
            return ("field", self.expression(part("operand")), text_of(part("field")))
        if kind == "call_expression":
            target = part("function")
            if target.type == "identifier":
                if text_of(target) == "new":
                    return ("type", self._unit.ref(part("arguments").named_children[0]))
                return ("function", self.package, text_of(target), result)
            if target.type == "selector_expression":
                on, name = self.expression(target.child_by_field_name("operand")), text_of(target.child_by_field_name("field"))
                return ("function", on[1], name, result) if on and on[0] == "package" else ("call", on, name)
            return None
        if kind in ("composite_literal", "type_assertion_expression", "type_conversion_expression"):
            return ("new" if kind == "composite_literal" else "type", self._unit.ref(part("type")))
        if kind in ("unary_expression", "parenthesized_expression"):
            return self.expression(node.named_children[-1])
        if kind == "index_expression":
            return ("element", self.expression(part("operand")))
        return None

    def constant(self, node):
        """The text of a string or number literal or of a constant, or None."""
        if node.type in STRINGS:
            return _string(node)
        if node.type == "int_literal":
            return text_of(node)
        if node.type == "identifier" and text_of(node) not in self._names:
            return self._constants.get((self.package, text_of(node)))
        if node.type == "selector_expression":
            on = self.expression(node.child_by_field_name("operand"))
            if on and on[0] == "package":
                return self._constants.get((on[1], text_of(node.child_by_field_name("field"))))
        return None

    def function_values(self, node):
        """Functions passed as a value, also inside a wrapper: r.POST("/x", auth(h.Create))."""
        if node.type == "func_literal":
            return [FunctionRef(None, None, first_line(node), last_line(node))]
        if node.type == "identifier" and text_of(node) not in self._names:
            return [FunctionRef(("package", self.package), text_of(node), None, None)]
        if node.type == "selector_expression":
            return [FunctionRef(self.expression(node.child_by_field_name("operand")), text_of(node.child_by_field_name("field")), None, None)]
        if node.type == "call_expression":
            return [f for a in node.child_by_field_name("arguments").named_children for f in self.function_values(a)]
        return []

    def _group_path(self, node):
        """The path of the router that this expression gives: r.Group("/v1")."""
        if node.type == "identifier":
            return self._prefixes.get(text_of(node), "")
        if node.type == "call_expression" and node.child_by_field_name("function").type == "selector_expression":
            target = node.child_by_field_name("function")
            before = self._group_path(target.child_by_field_name("operand"))
            if text_of(target.child_by_field_name("field")) in GROUPS:
                arguments = node.child_by_field_name("arguments").named_children
                return before + ((self.constant(arguments[0]) or "") if arguments else "")
            return before
        return ""

    def prefix_at(self, node, router):
        """The group path a route call gets: from its router variable, and from the r.Route("/v1", func(r) {…}) around it."""
        path = self._group_path(router)
        while node.parent is not None:
            if node.type == "func_literal" and node.parent.parent is not None and node.parent.parent.type == "call_expression":
                target = node.parent.parent.child_by_field_name("function")
                if target.type == "selector_expression" and text_of(target.child_by_field_name("field")) in ("Route", "Group"):
                    path = (self.constant(node.parent.named_children[0]) or "") + path
            node = node.parent
        return path
