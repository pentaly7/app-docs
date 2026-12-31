"""Tests for page_facts.py: the tables and data pages that the script makes from the facts file."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from test_guide_pages import gateway
import page_facts


class Facts(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="docgen-facts-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        gateway(self.folder)

    def change(self, kind, edit):
        path = self.folder / "docs/.docgen" / kind / "gateway.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        edit(content)
        path.write_text(json.dumps(content), encoding="utf-8")

    def page(self, name, guide="user", **drafts):
        lines, problems = page_facts.GuideFacts(self.folder, "gateway", guide, drafts).lines(name)
        self.assertEqual([], problems)
        return "\n".join(line.text for line in lines)

    def table(self, block, guide="user", **drafts):
        return self.page("index", guide, index="@from-facts %s" % block, **drafts).strip()


class Tables(Facts):
    def test_a_flow_links_to_its_page_once_it_has_one(self):
        self.assertIn("| `POST /inquiry` |", self.table("flow-index"))
        self.assertIn("| [POST /inquiry](inquiry.html) |", self.table("flow-index", inquiry="# x"))
        self.assertIn("| [GET /reload-config](other-flows.html#reload-config) |", self.table("flow-index", **{"other-flows": "## x {#reload-config}"}))

    def test_a_flow_documented_with_another_one_links_there(self):
        self.change("apps", lambda app: app["flows"].append(dict(app["flows"][0], id="inquiry-v2", label="POST /v2/inquiry", level="list", same_as="inquiry")))
        self.assertIn("| [POST /v2/inquiry](inquiry.html) |", self.table("flow-index", inquiry="# x"))

    def test_response_codes_have_one_row_per_cause(self):
        rows = self.table("response-codes", inquiry="## Codes {#rc}").splitlines()[2:]
        self.assertEqual(sorted(rows), rows)
        self.assertEqual(2, sum("`68`" in row for row in rows))
        shared, = [row for row in rows if "`401`" in row]
        self.assertTrue(shared.endswith("| [POST /inquiry](inquiry.html#rc), `GET /reload-config` |"), shared)

    def test_an_error_of_many_flows_names_the_first_three(self):
        def many(count):
            return lambda facts: facts["flow_details"].update({"f%d" % n: facts["flow_details"]["reload-config"] for n in range(count)})
        self.change("apps", lambda app: app["flows"].extend({"id": "f%d" % n, "label": "F%d" % n, "level": "short"} for n in range(3)))
        self.change("facts", many(3))
        self.assertIn("| `POST /inquiry`, `GET /reload-config`, `F0` dan 2 lainnya |", self.table("response-codes"))

    def test_more_than_ten_responses_have_a_page_of_their_own(self):
        def errors(count):
            return lambda facts: facts.update(flow_details={"inquiry": {"errors": [{"caller_gets": "`%02d`" % (n // 2), "when": {"en": "c%d" % n, "id": "c%d" % n}} for n in range(count)]}})
        self.change("facts", errors(10))
        self.assertEqual(12, len(self.table("response-codes").splitlines()))
        self.assertNotIn("all-responses", page_facts.GuideFacts(self.folder, "gateway", "user", {"index": "# x"}).pages)
        self.change("facts", errors(11))
        for guide in ("user", "dev"):
            start = self.table("response-codes", guide, inquiry="# x")
            self.assertIn("](all-responses.html)", start)
            self.assertIn("`00` · `01` · `02` · `03` · `04` · `05`", start, "the search of the server reads only this page")
            page = self.page("all-responses", guide, index="# x", inquiry="# x")
            self.assertEqual(11, sum(line.startswith("| `") for line in page.splitlines()))
            self.assertIn("| [POST /inquiry](inquiry.html) |", page)

    def test_removed_flows_are_in_no_table(self):
        self.change("apps", lambda app: app["flows"][0].update(status="removed"))
        for block in ("flow-index", "response-codes", "log-index"):
            self.assertNotIn("POST /inquiry", self.table(block))

    def test_marks_are_collected_from_all_pages(self):
        flow = '## A {#calls}\n\n@callout id=a level=warning title="Unverified"\n| No source. |\n\n@callout id=b title="Note"\n| Not a mark. |\n'
        self.assertEqual("- [inquiry](inquiry.html#calls): No source.", self.table("notes:unverified", "dev", inquiry=flow))
        self.assertEqual("None.", self.table("notes:security", "dev", inquiry=flow))

    def test_the_start_page_begins_with_config_flows_data_errors_and_logs(self):
        ids = ["run", "logs", "rc", "alerts", "flows", "config", "data-tables"]
        draft = "# T\n\nAnswer.\n\n" + "\n".join('## S {#%s}\n\n```bash\n## not a section\n```\nAbout {#%s}' % (i, i) for i in ids)
        lines, _ = page_facts.GuideFacts(self.folder, "gateway", "user", {"index": draft, "inquiry": draft}).lines("index")
        texts = [line.text for line in lines]
        found = [text.split("#")[-1][:-1] for text in texts if text.startswith("## S")]
        self.assertEqual(["config", "flows", "data-tables", "rc", "logs", "run", "alerts"], found)
        self.assertEqual(found, [text.split("#")[-1][:-1] for text in texts if text.startswith("About")])
        self.assertEqual("line %d" % (draft.splitlines().index("About {#logs}") + 1), lines[texts.index("About {#logs}")].where)
        self.assertTrue(self.page("inquiry", inquiry=draft + "\n## Example {#messages}\n\n@from-facts messages:inquiry\n").startswith(draft), "only the start page has a fixed order")

    def test_an_unknown_table_names_its_line(self):
        for block in ("nothing", "if-failed:nothing", "data-guide", "open-errors:setup"):
            _, problems = page_facts.GuideFacts(self.folder, "gateway", "user", {"index": "# x\n\n@from-facts %s" % block}).lines("index")
            self.assertEqual(["line 3: there is no table %s (page-guide.md §7)" % block], problems)

    def test_flows_without_a_page(self):
        def missing(**drafts):
            return page_facts.GuideFacts(self.folder, "gateway", "user", drafts).flows_without_page()
        self.assertEqual(["inquiry", "reload-config", "health"], missing())
        self.assertEqual([], missing(inquiry="# x", health="# x", **{"reload-config": "# x"}))
        self.assertEqual(["health"], missing(inquiry="# x", **{"other-flows": "## x {#reload-config}"}), "the section that docs from before 7.1 have counts")


class DataPages(Facts):
    def test_only_the_user_guide_has_data_pages(self):
        self.assertEqual(["data", "data-partner-rc-map"], page_facts.GuideFacts(self.folder, "gateway", "user", {}).pages)
        self.assertEqual(["erd"], page_facts.GuideFacts(self.folder, "gateway", "dev", {}).pages)

    def test_no_change_commits_before_a_person_checked_it(self):
        for dialect in ("oracle", "postgres"):
            self.change("facts", lambda facts: facts["data"].update(dialect=dialect))
            blocks = re.findall(r'```sql title="([^"]*)"\n(.*?)```', self.page("data-partner-rc-map"), re.S)
            self.assertEqual(6, len(blocks))
            for title, sql in blocks:
                commits = [line for line in sql.splitlines() if "COMMIT" in line and not line.startswith("--")]
                self.assertEqual(["COMMIT;"] if title.startswith("Kembalikan") else [], commits, title)
                self.assertEqual(dialect == "postgres", "BEGIN;" in sql)

    def test_a_change_that_is_not_possible_or_not_safe_shows_no_sql(self):
        self.change("apps", lambda app: app.update(open_errors=[{"section": "data-guide", "docs": ["op"], "text": {"id": "Kolom salah."},
                                                                 "no_sql": [{"table": "PARTNER_RC_MAP", "ops": ["delete"]}]}]))
        text = self.page("data-partner-rc-map")
        self.assertNotIn("DELETE FROM PARTNER_RC_MAP WHERE PARTNER_STATUS = '<status partner>';\n\n-- 3.", text)
        self.assertIn("kesalahan yang belum diperbaiki: Kolom salah.", text)
        self.assertIn("Tidak bisa. Tabel ini tidak punya kolom status aktif.", text)

    def test_the_value_of_a_secret_column_is_never_shown(self):
        def edit(facts):
            table = facts["data"]["tables"][0]
            table["columns"].append({"name": "ZPK", "type": "RAW(16)", "secret": True, "meaning": {"id": "Kunci"}})
            table["samples"][0]["ZPK"] = "0123ABCD"
        self.change("facts", edit)
        text = self.page("data-partner-rc-map")
        self.assertNotIn("0123ABCD", text)
        self.assertIn("Kolom rahasia (`ZPK`) tidak boleh diisi", text)

    def test_a_draft_with_the_name_of_a_data_page_is_a_problem(self):
        _, problems = page_facts.GuideFacts(self.folder, "gateway", "user", {"data": "# old"}).lines("data")
        self.assertEqual(["this page is made from the facts: delete its draft"], problems)


if __name__ == "__main__":
    unittest.main()
