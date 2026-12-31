"""Tests for erd.py: every table and column of the definitions reaches the pages, and archify accepts drawings of any size.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import archify  # noqa: E402
import erd  # noqa: E402
from page_facts import as_page_line  # noqa: E402
from test_guide_pages import INSTALLED  # noqa: E402

COLUMNS = 25


def schema_sql(tables):
    """`tables` tables with 25 columns; each points to one of the first three, and to the one before it."""
    out = []
    for n in range(tables):
        points = sorted({n % 3, n - 1} - {n, -1})
        keys = ["REF_%d NUMBER(10) REFERENCES T%d (ID)" % (to, to) for to in points]
        plain = ["COL_%d_%d VARCHAR2(30)" % (n, c) for c in range(COLUMNS - 1 - len(keys))]
        out.append("CREATE TABLE T%d (ID NUMBER(10) PRIMARY KEY, %s);" % (n, ", ".join(keys + plain)))
    return "\n".join(out)


def drawing(lines):
    found = next(line for line in lines if line.startswith("@diagram erd"))
    return json.loads(re.search(r"spec='(.*)'$", found).group(1))


def boxes(lines):
    return {entity["label"]: [a["name"] for a in entity["attributes"]] for entity in drawing(lines)["entities"]}


class Repo(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="docgen-erd-"))
        self.addCleanup(shutil.rmtree, self.repo, True)

    def write(self, name, text):
        (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / name).write_text(text, encoding="utf-8")

    def definitions(self):
        return erd.definitions(self.repo, "pay")

    def pages(self, tables, joins=()):
        self.erd = erd.Erd({"erd": {"tables": tables, "joins": list(joins)}}, self.definitions())
        return self.erd.pages


class Pages(Repo):
    def test_no_table_and_no_column_is_lost(self):
        for count in (1, 5, 12, 13, 30):
            self.write("db/schema.sql", schema_sql(count))
            pages = self.pages([{"name": "t%d" % n, "group": "Log" if n % 5 else "Master"} for n in range(count)])
            shown = {}
            for name, lines in pages.items():
                if name != "erd" or len(pages) == 1:
                    shown.update({label: names for label, names in boxes(lines).items() if "other group" not in label})
            self.assertEqual({"T%d" % n for n in range(count)}, set(shown))
            self.assertEqual({COLUMNS}, {len(names) for names in shown.values()})
            self.assertTrue(all("[T%d](" % n in self.erd.on_start_page()[0] for n in range(count)))

    def test_a_large_group_gets_more_than_one_page(self):
        self.write("schema.sql", schema_sql(30))
        pages = self.pages([{"name": "T%d" % n, "group": "Log"} for n in range(30)])
        self.assertEqual({"erd", "erd-log-1", "erd-log-2", "erd-log-3"}, set(pages))
        self.assertEqual(["Log 1", "Log 2", "Log 3"], list(boxes(pages["erd"])))

    def test_two_spellings_of_a_group_are_one_group(self):
        self.write("schema.sql", schema_sql(14))
        pages = self.pages([{"name": "T%d" % n, "group": ("Master Data", "master-data", "Log")[n % 3]} for n in range(14)])
        self.assertEqual({"erd", "erd-master-data", "erd-log"}, set(pages))

    def test_a_table_that_a_foreign_key_points_to_is_there_too(self):
        self.write("schema.sql", "CREATE TABLE A (ID INT PRIMARY KEY, B_ID INT REFERENCES B, X INT REFERENCES GONE (CODE));\n"
                                 "CREATE TABLE B (ID INT PRIMARY KEY, C_ID INT REFERENCES C);\nCREATE TABLE C (ID INT);")
        lines = self.pages([{"name": "A"}])["erd"]
        self.assertEqual({"A": ["ID", "B_ID", "X"], "B": ["ID", "C_ID"], "GONE (partial)": ["CODE"]}, boxes(lines))
        self.assertIn("| A: `B_ID` | B: `ID` | Foreign key |", lines)
        self.assertIn("| B: `C_ID` | C | Foreign key |", lines)

    def test_columns_from_the_code_are_marked_and_joins_are_relations(self):
        lines = self.pages([{"name": "LOG", "columns": [{"name": "RC", "type": "CHAR(2)"}]}, {"name": "RC_MAP", "columns": [{"name": "RC", "key": "pk"}]}],
                           [{"from": "LOG.RC", "to": "rc_map.rc"}, {"from": "LOG.NO", "to": "RC_MAP.RC"}])["erd"]
        self.assertEqual({"LOG (partial)": ["RC"], "RC_MAP (partial)": ["RC"]}, boxes(lines))
        self.assertIn("| LOG: `RC` | RC_MAP (partial): `RC` | Join in the code |", lines)
        self.assertTrue(any("Columns from code only" in line for line in lines))
        self.assertEqual(1, len(self.erd.problems()))
        self.write("schema.sql", "CREATE TABLE LOG (ID INT, RC CHAR(2), NOTE TEXT);")
        self.assertEqual(["ID", "RC", "NOTE"], boxes(self.pages([{"name": "LOG", "columns": [{"name": "RC"}]}])["erd"])["LOG"])

    def test_an_app_without_tables_has_no_page(self):
        self.assertEqual({}, self.pages([]))
        self.assertEqual(1, len(self.erd.on_start_page()))


class WhereDefinitionsAre(Repo):
    def test_migrations_run_in_the_order_of_their_numbers_and_test_files_do_not_count(self):
        self.write("db/V1__a.sql", "CREATE TABLE A (ID INT);")
        self.write("db/V10__b.sql", "ALTER TABLE A DROP COLUMN X;")
        self.write("db/V2__c.sql", "ALTER TABLE A ADD X INT, ADD Y INT;")
        self.write("db/003_x.down.sql", "DROP TABLE A;")
        self.write("test/schema.sql", "CREATE TABLE A (WRONG INT);")
        self.write("queries/a.sql", "SELECT * FROM A;")
        found = self.definitions()
        self.assertEqual(["ID", "Y"], [c.name for c in found.schema.tables["A"].columns])
        self.assertEqual(["db/V1__a.sql", "db/V2__c.sql", "db/V10__b.sql"], found.files)

    def test_the_file_of_the_app_wins(self):
        self.write("pay/schema.sql", "CREATE TABLE A (MINE INT);")
        self.write("shop/schema.sql", "CREATE TABLE A (OTHER INT);\nCREATE TABLE B (ID INT);")
        found = erd.definitions(self.repo, "pay", "pay")
        self.assertEqual({"A": "MINE", "B": "ID"}, {key: table.columns[0].name for key, table in found.schema.tables.items()})

    def test_an_export_is_kept_only_without_data(self):
        self.write("a.sql.txt", "CREATE TABLE A (ID INT);\nINSERT INTO A VALUES (1);")
        self.assertIn("INSERT", erd.save_export(self.repo, "pay", "a.sql.txt"))
        self.assertIn("no file", erd.save_export(self.repo, "pay", "nowhere.sql"))
        self.assertIn("defines no table", erd.save_export(self.repo, "pay", str(HERE / "test_erd.py")) or "")
        self.assertEqual([], self.definitions().files)
        self.write("b.txt", "CREATE TABLE A (ID INT);")
        self.assertIsNone(erd.save_export(self.repo, "pay", str(self.repo / "b.txt")))
        self.assertEqual(["docs/.docgen/ddl/pay.sql"], self.definitions().files)


class UsedTables(Repo):
    def test_a_table_that_the_agent_left_out_is_added(self):
        self.write("schema.sql", "CREATE TABLE TXN_LOG (ID INT);\nCREATE TABLE NOT_USED (ID INT);")
        facts = {"erd": {"tables": [{"name": "FEE", "group": "Master"}]},
                 "storage": [{"name": "rc_map", "kind": "database"}, {"name": "PostgreSQL 14", "kind": "database"}, {"name": "nowhere", "kind": "database"}, {"name": "SAF", "kind": "file"}]}
        erd.add_used_tables(facts, self.definitions(), ["txn_log", "alias"], "select * from rc_map")
        self.assertEqual(["FEE", "txn_log", "rc_map"], [table["name"] for table in facts["erd"]["tables"]])
        self.assertEqual(["FEE", "rc_map"], erd.undefined(facts, self.definitions()))


@unittest.skipUnless(INSTALLED, "needs archify: setup_check.py install archify")
class Drawings(Repo):
    def test_archify_draws_every_page(self):
        self.write("schema.sql", schema_sql(30))
        many = self.pages([{"name": "T%d" % n, "group": "Group %d" % (n % 7)} for n in range(30)])
        few = self.pages([{"name": "T%d" % n, "group": "G"} for n in range(12)])
        for name, lines in [*many.items(), *few.items()]:
            draft, page = self.repo / (name + ".archify.md"), self.repo / (name + ".html")
            draft.write_text("\n".join(line if line.startswith("@") else as_page_line(line) for line in lines) + "\n", encoding="utf-8")
            self.assertEqual([], archify.build_page(draft, page, ask_buttons=True), name)


if __name__ == "__main__":
    unittest.main()
