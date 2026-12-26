"""What a code change means for the sections of the guides, without a model.

A section lists the files it depends on. Most changes in such a file don't touch it: another function changed, or only
comments and formatting. For Go and Java this file compares functions, and a flow is touched only by the functions it
runs (the code index) or cites. Any other file (config, SQL, other languages) is compared as a whole. What is left goes
to an agent that reads only these differences.
"""
import collections
import difflib
import re

import code_go
import code_index
import code_java
import docs_tool as dt
import flow_levels
from code_model import SourceFacts, descendants, first_line, text_of

BIG_CHANGE = 400                # changed lines: more than this is a rewrite, not worth a check first
NOT_CODE = {"comment", "line_comment", "block_comment", "import_declaration", "package_clause", "package_declaration"}
OUTSIDE = "code outside functions"
NO_OLD_VERSION = "(the old version isn't in this clone)"
READERS = {code_go.EXTENSION: lambda files, facts, parse: code_go.read(files, facts, parse, {}), code_java.EXTENSION: code_java.read}

Change = collections.namedtuple("Change", "path what diff")


class _File:
    """One version of a Go or Java file: its functions, and the tokens of each without comments and formatting."""

    def __init__(self, path, text, parsers):
        extension = path[path.rindex("."):]
        source, facts = text.encode("utf-8"), SourceFacts()
        READERS[extension]({path: source}, facts, parsers[extension])
        self.lines = text.splitlines()
        self.at = {}                            # line → (owner, name) of the innermost function
        for f in sorted(facts.all_functions(), key=lambda f: (f.start, -f.end)):
            for line in range(f.start, f.end + 1):
                self.at[line] = (f.owner, f.name)
        self.tokens = collections.defaultdict(list)
        self._collect(parsers[extension](source))

    def _collect(self, node):
        if node.type in NOT_CODE:
            return
        if node.child_count and "string" not in node.type:      # a string's text isn't in its child nodes in every parser version
            for child in node.children:
                self._collect(child)
        elif text_of(node).strip():
            self.tokens[self.at.get(first_line(node))].append(text_of(node))

    def text(self, function):
        """The lines of a function, or with None the lines outside all functions."""
        return [line for number, line in enumerate(self.lines, 1) if self.at.get(number) == function]


def _diff(old, new):
    return "\n".join(list(difflib.unified_diff(old, new, lineterm="", n=3))[2:])


class SectionChanges:
    """The changes that matter for the sections of one app, given which of their files changed since when."""

    def __init__(self, repo, app_state):
        self._repo, self._app_state = repo, app_state
        self._flows = {f["id"]: f for f in app_state.get("flows", [])}
        try:
            self._parsers = code_index.load_parsers()
            self._index = code_index.CodeIndex(repo) if code_index.has_code(repo) else None
        except code_index.ParserMissing:
            self._parsers, self._index = {}, None
        self._files, self._compared, self._reaches = {}, {}, {}

    def of(self, modified):
        """`modified`: {section id: {path: blob id of the file that the section knows}}. Returns {section id: [Change]};
        a section that isn't in it has nothing to do with the changes. Changed code that no flow runs goes to the
        flow index (`app-flow`): it can be a new entry point."""
        out, claimed, seen = {}, collections.defaultdict(set), {}
        for sid, paths in modified.items():
            for path, old in paths.items():
                changed = self._compare(path, old)
                if sid.startswith("app-flow/") and self._readable(path, old):
                    used = self._used(sid, path)
                    changed = {what: diff for what, diff in changed.items() if used is None or what in used or what == OUTSIDE or self._is_gone(path, what)}
                    claimed[path, old] |= set(changed)
                    seen[path, old] = True
                out.setdefault(sid, []).extend(self._as_changes(path, changed))
        rest = [(path, {w: d for w, d in self._compare(path, old).items() if w not in claimed[path, old]})
                for path, old in seen if path not in modified.get("app-flow", {})]
        out.setdefault("app-flow", []).extend(c for path, changed in rest for c in self._as_changes(path, changed) if c not in out["app-flow"])
        return {sid: changes for sid, changes in out.items() if changes}

    def new_entries(self, added):
        """The entry points in files that were added: ["POST /x (path:line)"]."""
        root = self._app_state.get("root") or "."
        return ["%s (%s:%d)" % (e["label"], e["file"], e["line"]) for e in (self._index.entries(root) if self._index else []) if e["file"] in added]

    @staticmethod
    def _as_changes(path, changed):
        return [Change(path, what if isinstance(what, str) else "%s.%s" % (re.split(r"[.:/]", what[0])[-1], what[1]), diff) for what, diff in changed.items()]

    def _readable(self, path, old):
        """Can both versions be read function by function?"""
        return self._parsed(path, old) is not None and self._parsed(path, None) is not None

    def _parsed(self, path, blob):
        """The file at a blob id, or with None as it is now."""
        if (path, blob) not in self._files:
            text = dt.file_text(self._repo, path, blob)
            known = path.endswith(tuple(READERS)) and self._parsers and text is not None
            self._files[path, blob] = _File(path, text, self._parsers) if known else None
        return self._files[path, blob]

    def _compare(self, path, old):
        """{(owner, name) or OUTSIDE or "the file": diff} between a blob and the file now."""
        if (path, old) not in self._compared:
            if self._readable(path, old):
                before, now = self._parsed(path, old), self._parsed(path, None)
                changed = {what or OUTSIDE: _diff(before.text(what), now.text(what))
                           for what in sorted(set(before.tokens) | set(now.tokens), key=str) if before.tokens.get(what) != now.tokens.get(what)}
            else:
                texts = [dt.file_text(self._repo, path, blob) for blob in (old, None)]
                lines = [[line.rstrip() for line in (text or "").splitlines() if line.strip()] for text in texts]
                changed = {"the file": _diff(*lines) if texts[0] is not None else NO_OLD_VERSION} if lines[0] != lines[1] else {}
            self._compared[path, old] = changed
        return self._compared[path, old]

    def _is_gone(self, path, what):
        return what not in self._parsed(path, None).tokens

    def _used(self, sid, path):
        """The functions of a file, as (owner, name), that can run in a flow or that its section cites. None when the
        script can't tell: the flow's entry isn't in the index."""
        flow = self._flows.get(sid.split("/", 1)[1])
        now, used = self._parsed(path, None), set()
        for one in ([flow] + flow_levels.similar(flow, self._app_state["flows"])) if flow else []:
            for entry in dt.entries_now(self._repo, self._app_state, one):
                reached = self._reached(entry)
                if reached is None:
                    return None
                used |= {now.at.get(line) for file, line in reached if file == path}
        return used | self._cited(sid, path)

    def _reached(self, entry):
        if entry not in self._reaches:
            found = re.match(r"^(.+?):(\d+)", entry)
            self._reaches[entry] = self._index.reached(found.group(1), int(found.group(2))) if found and self._index else None
        return self._reaches[entry]

    def is_gone(self, flow):
        """Isn't the function of a flow's entry in the code any more (deleted, or with another name)?"""
        found = re.match(r"^(.+?):(\d+)", flow.get("entry") or "")
        if not found:
            return False
        path, blob = found.group(1), dt.entry_blob(self._repo, self._app_state, flow, found.group(1))
        if dt.file_text(self._repo, path, None) is None:
            return True
        if blob is None or not self._readable(path, blob):
            return False
        function = self._parsed(path, blob).at.get(int(found.group(2)))
        return function is not None and self._is_gone(path, function)

    def _cited(self, sid, path):
        section = self._app_state.get("sections", {}).get("dev:" + sid, {})
        written = self._parsed(path, (section.get("blobs") or {}).get(path) or dt.blob_at(self._repo, section.get("sha"), path) or "")
        if written is None:
            return set()
        text = "\n".join(filter(None, (d.section_text(sid) for d in dt.guide_docs(self._repo, self._app_state, "dev"))))
        spans = [(int(m.group(3)), int(m.group(4) or m.group(3))) for m in dt.CODE_REF_RE.finditer(text) if m.group(1) == path]
        return {written.at.get(line) for start, end in spans for line in range(start, end + 1)} - {None}


def moved_line(old, new, line):
    """Where a line (from 1) of the old text is in the new one: the same line, or for a changed line the place where the
    change starts."""
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False).get_opcodes():
        if a < line <= b:
            return c + line - a if tag == "equal" else min(c + line - a, max(d, c + 1))
    return line
