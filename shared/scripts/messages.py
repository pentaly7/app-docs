"""The request and response examples of a flow: what a caller and a partner send and get when everything goes well.

A flow agent writes them as facts, `flow_details.<flow>.messages` (references/facts-schema.md). This module takes every secret
and every value of a person out before they are saved, checks them, and makes the text for both guides.

    messages = clean(messages)              # before they go into the facts file
    problems(messages)                      # ["request to caller: ..."]: what the agent must correct
    lines(messages, "user")                 # the draft lines of the section `messages`

Python 3.8+, stdlib only.
"""
import json
import re
from typing import NamedTuple
from xml.etree import ElementTree

import docs_render as dr
import docs_tool as dt

CALLER = "caller"
FORMATS = ("json", "protobuf", "xml", "iso8583")
WITH_CALLER = ("http", "grpc", "iso8583")       # flows of these kinds always have a request
RULES = ("always", "when", "unchecked")


class _Side(NamedTuple):
    """One direction of a message, and what its rules mean there."""
    part: str                   # "request" or "response"
    from_caller: bool
    rules: tuple                # that an agent can use; () when the app only reads the fields

    def word(self, rule, guide):
        return WORDS[guide][self.part, self.from_caller].get(rule, "?")         # `problems` names a wrong rule


SIDES = {(True, "request"): _Side("request", True, RULES), (True, "response"): _Side("response", True, RULES[:2]),
         (False, "request"): _Side("request", False, RULES[:2]), (False, "response"): _Side("response", False, ())}
WORDS = {
    "dev": {("request", True): {"always": "Mandatory", "when": "Mandatory when %s", "unchecked": "Not checked by the app"},
            ("response", True): {"always": "Always returned", "when": "Returned when %s"},
            ("request", False): {"always": "Always sent", "when": "Sent when %s"},
            ("response", False): {None: "Read by the app"}},
    "user": {("request", True): {"always": "Wajib", "when": "Wajib jika %s", "unchecked": "Tidak diperiksa aplikasi"},
             ("response", True): {"always": "Selalu ada", "when": "Ada jika %s"},
             ("request", False): {"always": "Selalu dikirim", "when": "Dikirim jika %s"},
             ("response", False): {None: "Dibaca aplikasi"}}}
TEXT = {
    "dev": {"caller": "What the caller sends and gets when the request succeeds.", "partner": "What does the app exchange with %s?", "request": "Request", "response": "Response",
            "no_response": "There is no response.", "header": ["Field", "Type", "Rule", "Meaning"], "elements": ["Data element", "Name", "Example", "Rule", "Meaning"], "number": "No.",
            "test": "The structure comes from a test file. The values of persons are invented.", "code": "Made from the code. The real message can have more fields."},
    "user": {"caller": "Yang dikirim dan diterima caller saat request berhasil.", "partner": "Apa yang dikirim ke %s, dan apa jawabannya?", "request": "Request", "response": "Response",
             "no_response": "Tidak ada response.", "header": ["Field", "Tipe", "Aturan", "Arti"], "elements": ["Data element", "Nama", "Contoh", "Aturan", "Arti"], "number": "No.",
             "test": "Susunan field diambil dari file test. Data orang di contoh ini karangan.", "code": "Dibuat dari kode aplikasi. Message yang sebenarnya bisa punya field lain."}}


# ---------------------------------------------------------------- values that mustn't be shown

_SECRET_RE = re.compile(r"(?:password|passwd|pwd|passcode|pin|pinblock|secret|token|apikey|authorization|signature|cvv2?|cvc2?|mac|privatekey|accesskey|otp|track[12]?(?:data)?)$")
_PERSONAL = {
    "name": re.compile(r"(?:customer|cust|subscriber|holder|account|acct|acc|sender|receiver|recipient|beneficiary|benef|debtor|creditor|payer|payee|member|mother|full|first|"
                       r"middle|last|employee)name$|^nama(?:lengkap|pelanggan|nasabah|pemilik|penerima|pengirim|ibu\w*|rekening)$|^nm$"),
    "phone": re.compile(r"(?:phone|msisdn|mobile|handphone|nohp|telp|telepon|whatsapp)(?:no|number)?$"),
    "nik": re.compile(r"(?:nik|ktp|npwp|(?:idcard|identity|passport)(?:no|number)?)$"),
    "card": re.compile(r"(?:^pan|card(?:no|num|number)|primaryaccountnumber|nomorkartu)$"),
    "account": re.compile(r"(?:account|acct|acc)(?:no|num|number)?$|(?:norek|rekening|iban)$"),
    "email": re.compile(r"e?mail(?:address)?$"),
    "address": re.compile(r"(?<!ip)(?<!mac)(?<!mail)(?:address|alamat)$"),
    "birth": re.compile(r"(?:birthdate|dateofbirth|dob|tanggallahir|tgllahir)$")}
_ELEMENTS = {"2": "card", "102": "account", "103": "account", "35": "track data", "36": "track data", "45": "track data", "52": "PIN block", "55": "EMV data", "64": "MAC", "128": "MAC"}
_NAMES = ("BUDI CONTOH", "SITI CONTOH", "AGUS CONTOH")


class _Inventor:
    """Gives every person in the messages of one flow the same invented values everywhere. Doing it twice changes nothing."""

    def __init__(self, marked):
        self._marked, self._seen = marked, {}       # {field name: kind}, from the agent

    def value(self, field, value):
        if value is None or isinstance(value, bool) or value == "":
            return value
        element = re.match(r"DE\s*(\d+)$", field)
        plain = re.sub(r"[^a-z0-9]", "", re.split(r"[./]", field)[-1].lower())
        kind = self._marked.get(field) or (_ELEMENTS.get(element.group(1)) if element else None) or next((kind for kind, name in _PERSONAL.items() if name.search(plain)), None)
        if kind is None and _SECRET_RE.search(plain):
            kind = field
        text = str(value)
        if kind in ("phone", "nik", "account", "card", "birth") and len(re.findall(r"\d", text)) < 5:      # `account: SAVING` says nothing about a person
            kind = field if field in self._marked else None
        if kind is None:
            return _masked(value)
        if kind not in _PERSONAL:
            return "<%s>" % re.split(r"[./]", kind)[-1]
        seen = self._seen.setdefault(kind, [])
        if text not in seen:
            seen.append(text)
        made = _invented(kind, text, seen.index(text) + 1)
        return int(made) if isinstance(value, int) and made.isdigit() else made


def _invented(kind, old, number):
    if kind == "name":
        return _NAMES[(number - 1) % len(_NAMES)]
    if kind == "card":
        return "411111******1111"
    if kind == "email":
        return "contoh%d@example.com" % number
    if kind == "address":
        return "JL. CONTOH NO. %d" % number
    digits = re.sub(r"\D", "", old)
    if kind == "birth":
        new = iter("19900101" if digits[:2] in ("19", "20") else "01011990")
        return re.sub(r"\d", lambda _: next(new, "0"), old)
    start = {"phone": re.match(r"\+?62|0?", old).group(0) + "812", "nik": "3171", "account": "1"}[kind]
    made = start + str(number).zfill(max(len(old) - len(start), 4))
    while dt.find_pans(made):           # the build would take it for a card
        made = made[:-1] + str((int(made[-1]) + 1) % 10)
    return made


def _masked(node):
    """Without card numbers, except in a body: there, a number without quotes would break the JSON."""
    if isinstance(node, dict):
        return {key: value if key == "body" else _masked(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_masked(value) for value in node]
    text = str(node)
    return dt.mask_pans(text) if dt.find_pans(text) else node


def clean(messages):
    """These messages without secrets, card numbers and values of persons, and with each body as text. A body that can't be
    read is left out, because nobody knows what is in it."""
    inventor = _Inventor({field["name"]: field["personal"] for field in _fields(messages) if field.get("personal")})
    return _with_values(_masked(messages), inventor.value)


def is_clean(messages):
    return clean(messages) == _with_values(messages, lambda name, value: value)


def _with_values(messages, change):
    """A copy with every value replaced by change(field name, value)."""
    messages = json.loads(json.dumps(messages))
    for message in messages:
        for part in ("request", "response"):
            half = message.get(part) or {}
            if half.get("headers"):
                half["headers"] = {name: change(name, value) for name, value in half["headers"].items()}
            if half.get("body") is not None:
                half["body"] = _Body(message.get("format"), half["body"]).with_values(change)
            for field in half.get("fields", []) if message.get("format") == "iso8583" else []:
                if "value" in field:
                    field["value"] = change(field["name"], field["value"])
    return messages


def _fields(messages):
    return [field for message in messages for part in ("request", "response") for field in (message.get(part) or {}).get("fields", [])]


# ---------------------------------------------------------------- bodies

class _Body:
    """The body of a message. `values`: {field name: value} of its leaves, `data.items[].id` in JSON and `Document/Dbtr/Nm` in
    XML. `error`: why it can't be read, or None."""

    def __init__(self, form, body):
        self._xml = form == "xml"
        self.error, self.values, self._tree = None, {}, None
        try:
            if self._xml:
                if "<!" in re.sub(r"<!--.*?-->", "", body, flags=re.S):
                    raise ValueError("it has a DOCTYPE or CDATA")
                ElementTree.fromstring(body)
                self._tree = body.strip()
            else:
                self._tree = json.loads(body) if isinstance(body, str) else body
        except (ValueError, TypeError, ElementTree.ParseError) as error:
            self.error = str(error)
            return
        self.with_values(self._keep)

    def _keep(self, name, value):
        self.values.setdefault(name, value)
        return value

    def with_values(self, change):
        """The body as text with each leaf replaced by change(name, value), or None when it can't be read."""
        if self.error:
            return None
        return self._change_xml(change) if self._xml else json.dumps(self._change(self._tree, "", change), indent=2, ensure_ascii=False)

    def _change(self, node, name, change):
        if isinstance(node, dict) and node:
            return {key: self._change(value, "%s.%s" % (name, key) if name else key, change) for key, value in node.items()}
        if isinstance(node, list) and node:
            return [self._change(value, name + "[]", change) for value in node]
        return change(name, node)

    def _change_xml(self, change):
        """Only the text of the leaves changes: ElementTree would write other prefixes."""
        path, out, pieces = [], [], re.findall(r"<!--.*?-->|<\?.*?\?>|<[^>]*>|[^<]+", self._tree, re.S)
        for index, piece in enumerate(pieces):
            tag = re.match(r"<(/?)([\w:.-]+)", piece)
            if tag and tag.group(1):
                path.pop()
            elif tag and not piece.endswith("/>"):
                path.append(tag.group(2).split(":")[-1])
            elif not piece.startswith("<") and piece.strip() and index + 1 < len(pieces) and pieces[index + 1].startswith("</"):
                piece = str(change("/".join(path), piece))
            out.append(piece)
        return "".join(out)


def _is_there(name, values):
    """A field can be a whole object or list: then something in it is there."""
    return any(leaf == name or leaf.startswith((name + ".", name + "[]", name + "/")) for leaf in values)


# ---------------------------------------------------------------- checks

def problems(messages):
    """What the agent must correct."""
    out = []
    for message in messages:
        who = message.get("with") or "?"
        if message.get("format") not in FORMATS:
            out.append("the message with %s: `format` is one of %s" % (who, ", ".join(FORMATS)))
            continue
        if message.get("format") == "iso8583" and not all((message.get(part) or {"mti": 1}).get("mti") for part in ("request", "response")):
            out.append("the message with %s: every part of an ISO 8583 message has its `mti`" % who)
        if not message.get("request"):
            out.append("the message with %s has no `request`" % who)
        for part in ("request", "response"):
            if message.get(part):
                side = SIDES[who == CALLER, part]
                out += ["%s, %s: %s" % (who, part, problem) for problem in _half_problems(message["format"], message[part], side)]
    if len([m for m in messages if m.get("with") == CALLER]) > 1:
        out.append("one example with the caller is enough: the successful one")
    return out


def _half_problems(form, half, side):
    fields, out, values = half.get("fields", []), [], {}
    if form != "iso8583" and half.get("body") is not None:
        body = _Body(form, half["body"])
        if body.error:
            return ["the body isn't valid %s: %s" % ("XML" if form == "xml" else "JSON", body.error)]
        values = body.values
    headers = {name.lower() for name in half.get("headers") or {}}
    for field in fields:
        name, rule, place = field.get("name", "?"), field.get("rule"), field.get("in", "body")
        if rule not in (side.rules or (None,)):
            out.append("`%s`: `rule` is %s" % (name, " or ".join(side.rules) or "left out, because the app only reads it"))
        if rule == "when" and not all((field.get("when") or {}).get(language) for language in ("en", "id")):
            out.append("`%s`: say `when` in `en` and `id`" % name)
        if not all((field.get("meaning") or {}).get(language) for language in ("en", "id")):
            out.append("`%s`: write its `meaning` in `en` and `id`" % name)
        if side.part == "request" and side.from_caller and rule in ("always", "when") and not dt.CODE_REF_RE.fullmatch("`%s`" % field.get("ref", "")):
            out.append("`%s`: `ref` names the check in the code, as path:line. Without a check, the rule is unchecked" % name)
        there = name in headers or name.lower() in headers if place == "header" else True if place in ("query", "path") else field.get("value") not in (None, "") if form == "iso8583" else _is_there(name, values)
        if rule == "always" and not there:
            out.append("`%s` is always there, and the example doesn't have it" % name)
    if side.rules:
        named = [field.get("name", "") for field in fields]
        out += ["`%s` is in the example and has no row in `fields`" % leaf for leaf in values if leaf and not any(_is_there(name, [leaf]) for name in named)]
    return out


def field_names(messages):
    """The names that must be somewhere in the code. A data element of ISO 8583 is only a number there."""
    return list(dict.fromkeys(field["name"] for message in messages if message.get("format") != "iso8583" for field in _fields([message]) if field.get("name")))


def copied_values(messages, test_text):
    """The values in the examples that look like data of a person or a real transaction and occur in the repo's test files."""
    out = []
    for message in messages:
        for part in ("request", "response"):
            half = message.get(part) or {}
            values = {field["name"]: field.get("value") for field in half.get("fields", [])} if message.get("format") == "iso8583" else \
                _Body(message.get("format"), half["body"]).values if half.get("body") is not None else {}
            for name, value in values.items():
                text = str(value)
                risky = re.fullmatch(r"\+?\d{9,}", text) or re.search(r"name|nama|addr|alamat|mail", name, re.I) and len(text) >= 4
                if risky and text not in _NAMES and re.search(r"(?<!\w)%s(?!\w)" % re.escape(text), test_text):
                    out.append("%s, %s: the value of `%s` is in a test file and can be real. Mark the field `personal`, or invent another value" % (message.get("with"), part, name))
    return out


# ---------------------------------------------------------------- text for the guides

def lines(messages, guide):
    """The section `messages` of a flow's page. The heading of the first message is in the draft; the others get one here."""
    words, out = TEXT[guide], []
    for number, message in enumerate(clean(messages), start=1):
        caller = message.get("with") == CALLER
        if number > 1:
            out += ["", "## %s {#messages-%d span=12}" % (words["partner"] % message.get("with"), number)]
        out += ["", words["caller"] if caller else ("" if number > 1 else "**%s**" % (words["partner"] % message.get("with")))]
        for part in ("request", "response"):
            out += [""] + (_half(message.get("format"), message[part], SIDES[caller, part], guide) if message.get(part) else [words["no_response"]])
        out += ["", words["test" if message.get("source") else "code"]]
    return [line for line, following in zip(out, out[1:] + ["x"]) if line or following]


def _half(form, half, side, guide):
    words, fields = TEXT[guide], half.get("fields", [])
    if form == "iso8583":
        rows = [[dr.as_code(f.get("name")), f.get("label", ""), dr.as_code(str(f.get("value", ""))), _rule(f, side, guide), _in(f.get("meaning"), guide)] for f in fields]
        return ["**%s, MTI** `%s`" % (words[side.part], half.get("mti")), ""] + dr.table_lines(words["elements"], rows, "-")
    head = list(filter(None, [half.get("line")])) + ["%s: %s" % header for header in (half.get("headers") or {}).items()]
    body = (half.get("body") or "").splitlines()
    out = ['```%s title="%s"' % ("json" if form == "protobuf" else "http" if head else form, words[side.part]), *head, *[""] * bool(head and body), *body, "```"] if head or body else []
    numbers = form == "protobuf"
    rows = [["`%s`%s" % (f.get("name"), " (%s)" % f["in"] if f.get("in", "body") != "body" else "")] + [str(f.get("number", "-"))] * numbers
            + [f.get("type", ""), _rule(f, side, guide), _in(f.get("meaning"), guide)] for f in fields]
    header = words["header"][:1] + [words["number"]] * numbers + words["header"][1:]
    return out + ([""] + dr.table_lines(header, rows, "") if rows else [])


def _rule(field, side, guide):
    text = side.word(field.get("rule") if side.rules else None, guide)
    return text % _in(field.get("when"), guide).rstrip(".") if "%s" in text else text


def _in(text, guide):
    return ((text or {}).get("en" if guide == "dev" else "id") or "").strip()
