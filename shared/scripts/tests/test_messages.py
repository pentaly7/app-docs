"""Tests for messages.py: no value of a real person or secret gets into an example, and every rule and field is checked.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import copy
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import archify  # noqa: E402
import docs_tool as dt  # noqa: E402
import messages  # noqa: E402
import page_facts  # noqa: E402
from paged import DIAGRAMS, write_json, write_pages  # noqa: E402
from test_docs_tool import Repo, run  # noqa: E402
from test_guide_pages import INSTALLED  # noqa: E402

REF = "pay/handler.go:1-3"


def text(value):
    return {"en": value, "id": value}


def field(name, rule="unchecked", **more):
    return dict({"name": name, "rule": rule, "type": "string", "meaning": text("x")}, **({"ref": REF} if rule in ("always", "when") else {}), **more)


def example(body, fields, form="json", response=None, **more):
    return dict({"with": "caller", "format": form, "source": None, "request": {"line": "POST /pay", "body": body, "fields": fields},
                 "response": response or {"line": "200 OK", "body": {"rc": "00"}, "fields": [{"name": "rc", "rule": "always", "type": "string", "meaning": text("x")}]}}, **more)


GOOD = example({"amount": 5, "note": "x"}, [field("amount", "always"), field("note")])
XML = """<?xml version="1.0"?>
<Doc xmlns="urn:iso:pacs.008">
  <Dbtr><Nm>RINA WIJAYA</Nm><Acct><Id>8830012345</Id></Acct></Dbtr>
  <Amt Ccy="IDR">1000</Amt>
</Doc>"""


class Persons(unittest.TestCase):
    def test_every_format_loses_the_values_of_people_and_secrets(self):
        body = {"customerName": "RINA WIJAYA", "msisdn": "628129998887", "nik": "3174012345678901", "accountNo": "8830012345", "accountType": "SAVING", "pan": 4111111111111111,
                "email": "rina@corp.co.id", "home_address": "JL. MAWAR 5", "ip_address": "x", "birthDate": "1988-07-21", "pin": "123456", "accessToken": "abcdef", "note": "RINA", "amount": 150000,
                "list": [{"name": "RINA WIJAYA"}]}
        real = ["RINA WIJAYA", "628129998887", "3174012345678901", "8830012345", "4111111111111111", "rina@corp", "MAWAR", "1988", "123456\"", "abcdef"]
        cleaned = messages.clean([example(body, [field("list[].name", personal="name")]), example(json.dumps(body), [field("list[].name", personal="name")], "protobuf"),
                                  example(XML, [field("Doc/Dbtr/Acct/Id", personal="account")], "xml"),
                                  {"with": "Bank", "format": "iso8583", "request": {"mti": "0200", "fields": [
                                      {"name": "DE 2", "value": "4111111111111111"}, {"name": "DE 35", "value": "4111111111111111=2512"}, {"name": "DE 48", "value": "RINA WIJAYA", "personal": "name"},
                                      {"name": "DE 52", "value": "A1B2"}, {"name": "DE 4", "value": "000000150000"}]}}])
        shown = json.dumps(cleaned, ensure_ascii=False)
        self.assertEqual([], [value for value in real if value in shown])
        first = json.loads(cleaned[0]["request"]["body"])
        self.assertEqual(("SAVING", 150000, "RINA", "x", "<pin>", "411111******1111", "1990-01-01"), tuple(first[key] for key in ("accountType", "amount", "note", "ip_address", "pin", "pan", "birthDate")))
        self.assertEqual(first["customerName"], first["list"][0]["name"], "one person has one invented name")
        self.assertEqual((12, "62"), (len(first["msisdn"]), first["msisdn"][:2]))
        self.assertEqual(list(body), list(first), "the order of the fields stays")
        self.assertIn('<Doc xmlns="urn:iso:pacs.008">\n  <Dbtr><Nm>BUDI CONTOH</Nm>', cleaned[2]["request"]["body"])
        self.assertIn('<Amt Ccy="IDR">1000</Amt>', cleaned[2]["request"]["body"])
        self.assertEqual("000000150000", cleaned[3]["request"]["fields"][4]["value"])
        self.assertEqual(cleaned, messages.clean(cleaned), "doing it twice changes nothing")
        self.assertEqual([], dt.find_pans(shown))

    def test_a_body_that_cannot_be_read_is_not_kept(self):
        for form, body in (("json", '{"name": "RINA"'), ("xml", "<a>RINA"), ("xml", '<!DOCTYPE a [<!ENTITY b "RINA">]><a>&b;</a>')):
            cleaned = messages.clean([example(body, [field("name", "always")], form)])
            self.assertNotIn("RINA", json.dumps(cleaned))
            self.assertIn("always there", "".join(messages.problems(cleaned)))

    def test_a_value_from_a_test_file_is_named(self):
        examples = [example({"name": "RINA", "rrn": "612345678901", "amount": 5000}, [])]
        self.assertEqual(2, len(messages.copied_values(examples, '{"name": "RINA", "rrn": "612345678901", "amount": 5000}')))
        self.assertEqual([], messages.copied_values(examples, '{"name": "RINANTI", "rrn": "1"}'))


class Checks(unittest.TestCase):
    def problems(self, **changes):
        changed = copy.deepcopy(GOOD)
        changed["request"].update(changes)
        return " / ".join(messages.problems([changed]))

    def test_a_good_example_has_no_problem(self):
        self.assertEqual("", self.problems())
        self.assertEqual("", self.problems(body={"data": {"items": [{"id": 1}]}}, fields=[field("data.items", "always")]))
        self.assertEqual("", self.problems(line="GET /pay?id=1", body=None, headers={"X-Key": "<x>"}, fields=[dict(field("id", "always"), **{"in": "query"}), dict(field("x-key", "always"), **{"in": "header"})]))

    def test_what_is_wrong_is_named(self):
        amount, note = field("amount", "always"), field("note")
        for changes, why in (({"body": {"note": "x"}}, "`amount` is always there"), ({"fields": [amount]}, "`note` is in the example and has no row"),
                             ({"fields": [dict(amount, ref=""), note]}, "names the check in the code"), ({"fields": [amount, dict(note, rule="optional")]}, "`rule` is always or when or unchecked"),
                             ({"fields": [dict(amount, rule="when"), note]}, "say `when`"), ({"fields": [amount, dict(note, meaning={"en": "x"})]}, "`meaning` in `en` and `id`"), ({"body": "{"}, "isn't valid JSON")):
            self.assertIn(why, self.problems(**changes))
            messages.lines([dict(GOOD, request=dict(GOOD["request"], **changes))], "user")      # still a page, so the problem is what the agent sees
        messages.lines([{"with": "Bank", "format": "xml", "request": {"body": XML, "fields": [{}]}}], "dev")

    def test_the_answer_of_a_partner_has_no_rule_and_can_have_more_fields(self):
        partner = {"with": "Bank", "format": "json", "request": {"body": {"a": 1}, "fields": [{"name": "a", "rule": "always", "meaning": text("x")}]},
                   "response": {"body": {"b": 1, "more": 2}, "fields": [{"name": "b", "meaning": text("x")}]}}
        self.assertEqual([], messages.problems([GOOD, partner]))
        partner["response"]["fields"][0]["rule"] = "always"
        self.assertIn("the app only reads it", messages.problems([partner])[0])

    def test_iso_8583_needs_its_mti_and_values(self):
        iso = {"with": "caller", "format": "iso8583", "request": {"fields": [field("DE 3", "always", label="Processing code")]}}
        self.assertEqual(2, len(messages.problems([iso])))
        iso["request"].update(mti="0200")
        iso["request"]["fields"][0]["value"] = "380000"
        self.assertEqual([], messages.problems([iso]))


class Pages(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)
        self.repo.write("pay/handler.go", "type Pay struct { Amount int; NoteText string; rc string }\n")
        self.repo.write("pay/testdata/pay.json", '{"rrn": "612345678901"}')
        self.repo.commit("code")

    def write(self, examples, kind="http", page="@from-facts messages:pay"):
        write_json(self.repo.path / "docs/.docgen/apps/pay.json", {"app_id": "pay", "root": "pay", "template_version": 6, "flows": [{"id": "pay", "label": "POST /pay", "kind": kind, "effects": ["money"], "level": "full"}]})
        write_json(self.repo.path / "docs/.docgen/facts/pay.json", {"flow_details": {"pay": {"messages": examples}}})
        draft = "# Pay {#pay}\n\nPays.\n\n## Example {#messages}\n\n%s\n\n%s" % (page, DIAGRAMS)
        write_pages(self.repo.path, "pay", {"index": "# x", "pay": draft}, {"index": "# x", "pay": draft})

    def lines(self, guide="user"):
        lines, problems = page_facts.GuideFacts(self.repo.path, "pay", guide, {"pay": (self.repo.path / "docs/pay/pages/user/pay.archify.md").read_text()}).lines("pay")
        return "\n".join(line.text for line in lines), problems

    def validated(self):
        return {rule for rule, _ in dt.message_problems(self.repo.path, dt.load_json(self.repo.path / "docs/.docgen/apps/pay.json"), dt.load_json(self.repo.path / "docs/.docgen/facts/pay.json"))}

    def test_both_guides_show_the_same_example_in_their_language(self):
        partner = {"with": "Bank", "format": "iso8583", "source": "pay/testdata/pay.json", "request": {"mti": "0200", "fields": [{"name": "DE 3", "label": "Code", "value": "380000", "rule": "when", "when": text("x < 1 | 2"), "meaning": text("y")}]}}
        self.write([example({"amount": 5, "note_text": "<b>*"}, [field("amount", "always"), field("note_text")]), partner])
        user, problems = self.lines()
        self.assertEqual([], problems)
        self.assertIn('```http title="Request"\nPOST /pay\n\n{\n  "amount": 5,\n  "note_text": "<b>*"\n}\n```', user)
        self.assertIn("| `amount` | string | Wajib | x |", user)
        self.assertIn("| `note_text` | string | Tidak diperiksa aplikasi | x |", user)
        self.assertIn("## Apa yang dikirim ke Bank, dan apa jawabannya? {#messages-2 span=12}", user)
        self.assertIn("| `DE 3` | Code | `380000` | Dikirim jika x \\< 1 \\| 2 | y |".replace("\\<", "<"), user)
        self.assertIn("Tidak ada response.", user)
        dev, _ = self.lines("dev")
        self.assertIn("| `note_text` | string | Not checked by the app | x |", dev)
        self.assertIn("The values of persons are invented.", dev)
        self.assertNotIn(REF, user + dev, "both guides show the same, without code")
        self.assertEqual(set(), self.validated())

    def test_what_the_page_and_the_facts_miss(self):
        self.write([])
        self.assertEqual({"message-missing"}, self.validated())
        self.write([], kind="cron")
        self.assertEqual(set(), self.validated())
        self.write([GOOD], page="Text.")
        self.assertIn("doesn't show its example", "".join(self.lines()[1]))
        self.write([example({"unheard": "612345678901", "name": "x", "accountNo": "8830012345"}, [field("unheard"), field("name"), field("accountNo")], source="gone.json")])
        self.assertEqual({"message-copied", "message-unknown", "message-source", "message-personal"}, self.validated())

    def test_the_agent_can_check_and_assemble_cleans(self):
        self.write([GOOD])
        folder = self.repo.path / "docs/.docgen/.work/fragments/pay/pay"
        write_json(folder / "facts.json", {"flow_details": {"pay": {"messages": [example({"amount": 5, "customerName": "RINA WIJAYA"}, [field("amount", "always")])]}}})
        code, out = run(self.repo.path, "check-messages", "--app", "pay", "--flow", "pay", str(folder / "facts.json"))
        self.assertEqual((1, 1), (code, len(out["problems"])), out)
        write_json(folder / "state.json", {"files": []})
        code, out = run(self.repo.path, "assemble", "--app-state", "docs/.docgen/apps/pay.json")
        self.assertEqual(0, code, out)
        facts = (self.repo.path / "docs/.docgen/facts/pay.json").read_text(encoding="utf-8")
        self.assertIn("BUDI CONTOH", facts)
        self.assertNotIn("RINA", facts)

    @unittest.skipUnless(INSTALLED, "needs archify: setup_check.py install archify")
    def test_archify_draws_every_format(self):
        for number, (form, body, name) in enumerate((("json", {"a": "<b>"}, "a"), ("xml", XML, "Doc"), ("protobuf", {"a": 1}, "a"))):
            out = ["# x {#x}", "", "x", "", '@answer scope="x"', "", "## Example {#messages}", ""] + [
                line.text for line in page_facts._made_lines(messages.lines([example(body, [field(name, number=1)], form)] * 2, "dev"), "")]
            draft = self.repo.path / ("%d.archify.md" % number)
            draft.write_text("\n".join(out) + "\n", encoding="utf-8")
            self.assertEqual([], archify.build_page(draft, self.repo.path / "x.html", ask_buttons=False), form)


if __name__ == "__main__":
    unittest.main()
