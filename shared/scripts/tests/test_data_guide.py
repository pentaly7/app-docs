"""Flow pick, the data guide (facts, checks, rendering, the workspace page) and card-number masking."""
import copy
import shutil
import tempfile
import unittest
from pathlib import Path

from paged import write_json
from test_docs_tool import FACTS, STATE, PagedApp, Repo, docs_tool, run
import docs_render

DDL = """CREATE TABLE PRODUCT (PRODUCT_CODE VARCHAR2(10) PRIMARY KEY, STATUS CHAR(1), ZPK VARCHAR2(48));
CREATE TABLE TRX_LOG (ID NUMBER, PRODUCT_CODE VARCHAR2(10));
"""

PRODUCT = {
    "name": "PRODUCT", "role": "master", "purpose": {"id": "Daftar produk yang bisa dibeli."},
    "columns": [
        {"name": "PRODUCT_CODE", "type": "VARCHAR2(10)", "key": True, "required": True, "meaning": {"id": "Kode produk"}},
        {"name": "STATUS", "type": "CHAR(1)", "type_assumed": True, "required": True, "meaning": {"id": "Status produk"},
         "values": [{"value": "A", "meaning": {"id": "aktif"}}, {"value": "I", "meaning": {"id": "nonaktif"}}]},
        {"name": "ZPK", "type": "VARCHAR2(48)", "secret": True, "meaning": {"id": "Kunci PIN"}}],
    "new_id": {"how": {"id": "kode ditentukan oleh tim bisnis"}},
    "refresh": {"id": "aplikasi membaca tabel ini saat start: restart service."},
    "read_by": ["create"], "referenced_by": ["TRX_LOG.PRODUCT_CODE"],
    "samples": [{"PRODUCT_CODE": "P01", "STATUS": "A", "ZPK": "<rahasia>"}],
    "ops": {
        "insert": {"check": "SELECT COUNT(*) FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                   "change": "INSERT INTO PRODUCT (PRODUCT_CODE, STATUS) VALUES ('<kode>', 'A');",
                   "verify": "SELECT * FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                   "rollback": "DELETE FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';"},
        "modify": {"check": "SELECT * FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                   "change": "UPDATE PRODUCT SET STATUS = '<status baru>' WHERE PRODUCT_CODE = '<kode>';",
                   "verify": "SELECT STATUS FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                   "rollback": "UPDATE PRODUCT SET STATUS = '<status lama>' WHERE PRODUCT_CODE = '<kode>';"},
        "delete": {"check": "SELECT COUNT(*) FROM TRX_LOG WHERE PRODUCT_CODE = '<kode>';",
                   "change": "DELETE FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                   "verify": "SELECT COUNT(*) FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                   "rollback": "INSERT INTO PRODUCT (PRODUCT_CODE, STATUS) VALUES ('<kode>', '<status lama>');"},
        "deactivate": {"check": "SELECT STATUS FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                       "change": "UPDATE PRODUCT SET STATUS = 'I' WHERE PRODUCT_CODE = '<kode>';",
                       "verify": "SELECT STATUS FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';",
                       "rollback": "UPDATE PRODUCT SET STATUS = 'A' WHERE PRODUCT_CODE = '<kode>';"}}}


class CardNumbers(unittest.TestCase):
    def test_luhn_valid_numbers_are_found_and_masked(self):
        self.assertEqual(docs_tool.find_pans("kartu 4111111111111111 ditolak"), ["4111111111111111"])
        self.assertEqual(docs_tool.mask_pans("kartu 4111111111111111"), "kartu 411111******1111")
        self.assertEqual(docs_tool.find_pans("411111******1111"), [], "a masked number is fine")
        self.assertEqual(docs_tool.find_pans("4111111111111112"), [], "fails the Luhn check")

    def test_timestamps_are_not_cards(self):
        for text in ("20261215101530", "1734567890123", "0000000000000000"):
            self.assertEqual(docs_tool.find_pans(text), [], text)
        self.assertEqual(docs_tool.find_pans("2223000048400011"), ["2223000048400011"], "a 2-series Mastercard")

    def test_pan_check_reads_files(self):
        folder = Path(tempfile.mkdtemp())
        try:
            (folder / "seed.sql").write_text("INSERT INTO CARD VALUES ('5555555555554444');\n", encoding="utf-8")
            code, out = run(folder, "pan-check", str(folder))
            self.assertEqual((code, out["found"][0]["line"]), (1, 1))
        finally:
            shutil.rmtree(folder)


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.repo.write("pay/handler.go", "package pay\n")
        self.repo.write("db/schema.sql", DDL)
        self.repo.commit("code")
        self.app = {"app_id": "pay", "root": "pay"}

    def tearDown(self):
        self.repo.cleanup()

    def problems(self, table):
        return {rule for rule, _ in docs_tool.data_problems(self.repo.path, self.app, {"data": {"tables": [table]}})}

    def test_a_complete_table_passes(self):
        self.assertEqual(self.problems(PRODUCT), set())

    def test_each_rule(self):
        cases = {
            "data-op-incomplete": lambda t: t["ops"]["insert"].update(rollback=""),
            "data-where-no-key": lambda t: t["ops"]["modify"].update(change="UPDATE PRODUCT SET STATUS = 'I' WHERE STATUS = 'A';"),
            "data-sql-unknown": lambda t: t["ops"]["modify"].update(change="UPDATE PRODUCT SET PRICE = 1 WHERE PRODUCT_CODE = '<kode>';"),
            "data-sql-transaction": lambda t: t["ops"]["delete"].update(change="DELETE FROM PRODUCT WHERE PRODUCT_CODE = '<kode>';\nCOMMIT;"),
            "data-secret-sample": lambda t: t["samples"][0].update(ZPK="0123ABCD"),
            "data-op-missing": lambda t: t["ops"].pop("deactivate"),
            "data-no-key": lambda t: t["columns"][0].pop("key"),
        }
        for rule, change in cases.items():
            table = copy.deepcopy(PRODUCT)
            change(table)
            self.assertIn(rule, self.problems(table), rule)

    def test_a_table_without_status_explains_why_it_cant_be_deactivated(self):
        table = copy.deepcopy(PRODUCT)
        table["ops"]["deactivate"] = None
        self.assertIn("data-op-missing", self.problems(table))
        table["no_deactivate"] = {"id": "Tabel ini tidak punya kolom status."}
        self.assertEqual(self.problems(table), set())


class DataPages(PagedApp):
    def setUp(self):
        super().setUp()
        self.repo.write("db/schema.sql", DDL)
        self.repo.commit("ddl")
        self.assemble()
        work = self.repo.path / "docs/.docgen/.work"
        table = copy.deepcopy(PRODUCT)
        table["samples"][0]["NOTE"] = "kartu uji 4111111111111111"
        write_json(work / "data/pay/data.json", {"dialect": "oracle", "tables": [table]})
        write_json(work / "data/pay/state.json", {"files": ["db/schema.sql"]})
        self.procedures = work / "procedures/pay"
        self.procedures.mkdir(parents=True)
        (self.procedures / "SYNC.sql").write_text("CREATE PROCEDURE SYNC …", encoding="utf-8")
        self.tool("data-assemble", code=0)

    def test_assemble_masks_card_numbers_and_makes_a_page_per_table(self):
        facts = (self.repo.path / FACTS).read_text(encoding="utf-8")
        self.assertIn("411111******1111", facts)
        self.assertNotIn("4111111111111111", facts)
        self.assertFalse(self.procedures.exists(), "procedure sources are never kept")
        self.assertEqual(self.load(STATE)["sections"]["op:data-guide"]["files"], ["db/schema.sql"])
        page = self.shown("user", "data-product")
        self.assertIn("UPDATE PRODUCT SET STATUS = 'I' WHERE PRODUCT_CODE = '<kode>';\n\n-- 3.", page)
        self.assertIn("`CHAR(1)` (asumsi)", page)
        self.assertIn("Kolom rahasia (`ZPK`)", page)
        self.assertEqual(self.validate()["failures"], [])

    def test_an_unmasked_card_stops_the_page(self):
        self.edit("user", "create", "30 detik", "30 detik, contoh kartu 5555555555554444,")
        self.assertIn("555555", next(f["message"] for f in self.validate()["failures"] if f["doc"] == "user/create"))


class WorkspaceGuide(unittest.TestCase):
    def service(self, name, table):
        return {"service": name, "repo": name, "facts": {"data": {"dialect": "oracle", "tables": [table]}},
                "app_state": {"flows": [{"id": "create", "label": "0200/011000"}], "sections": {"op:data-guide": {"sha": "abcdef1234", "date": "2026-12-15"}}}}

    def test_shared_table_lists_every_service_and_flags_disagreement(self):
        other = copy.deepcopy(PRODUCT)
        other["columns"][1].update(type="NUMBER(1)", type_assumed=False)
        PRODUCT_typed = copy.deepcopy(PRODUCT)
        PRODUCT_typed["columns"][1]["type_assumed"] = False
        other["refresh"] = {"id": "panggil endpoint reload."}
        other["ops"]["deactivate"]["change"] = "UPDATE PRODUCT SET STATUS = 0 WHERE PRODUCT_CODE = '<kode>';"
        text, stats = docs_render.workspace_data_guide([self.service("svc-a", PRODUCT_typed), self.service("svc-b", other)])
        self.assertEqual((stats["tables"], stats["inconsistent"]), (1, 1))
        self.assertEqual(text.count("## `PRODUCT`"), 1)
        self.assertIn("**Tidak konsisten:**", text)
        self.assertIn("`svc-a` membacanya sebagai `CHAR(1)`", text)
        self.assertIn("Setelah diubah (`svc-b`): panggil endpoint reload.", text)
        self.assertIn("### Versi menurut `svc-b`", text)


if __name__ == "__main__":
    unittest.main()
