"""Flow pick, the data guide (facts, checks, rendering, the workspace page) and card-number masking."""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_docs_tool import Repo, docs_tool, run, v4_repo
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
            (folder / "seed.sql").write_text("INSERT INTO CARD VALUES ('5555555555554444');\n")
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


class FlowPick(unittest.TestCase):
    def test_placeholders_and_sections_follow_the_pick(self):
        repo, sha = v4_repo()
        try:
            state_file = repo.path / "docs/.docgen/apps/pay.json"
            state = json.loads(state_file.read_text())
            state["flows"] += [{"id": "refund", "label": "POST /refund", "important": False},
                               {"id": "list", "label": "GET /list", "important": False}]
            state_file.write_text(json.dumps(state))
            run(repo.path, "assemble", "--repo", str(repo.path), "--app-state", str(state_file), code=0)
            out = run(repo.path, "flow-pick", "--repo", str(repo.path), "--app-state", str(state_file), "--flows", "list,refund", code=0)[1]
            self.assertEqual(out["important"], 2)
            self.assertIn("op:app-flow/create", out["removed_sections"], "a section of a flow no longer picked goes")
            guide = (repo.path / "docs/pay/operator-guide.md").read_text()
            self.assertNotIn('id="app-flow/create"', guide)
            self.assertLess(guide.index('docgen:flow id="refund"'), guide.index('docgen:flow id="list"'), "index order")
            self.assertLess(guide.index('docgen:flow id="list"'), guide.index('docgen:section id="data-flow"'), "inside app-flow")
            flows = {f["id"]: f["important"] for f in json.loads(state_file.read_text())["flows"]}
            self.assertEqual(flows, {"create": False, "refund": True, "list": True})
        finally:
            repo.cleanup()


class DataSection(unittest.TestCase):
    def setUp(self):
        self.repo, self.sha = v4_repo()
        self.repo.write("db/schema.sql", DDL)
        self.repo.commit("ddl")
        self.state = self.repo.path / "docs/.docgen/apps/pay.json"
        run(self.repo.path, "assemble", "--repo", str(self.repo.path), "--app-state", str(self.state), code=0)
        work = self.repo.path / "docs/.docgen/.work/data/pay"
        work.mkdir(parents=True)
        table = copy.deepcopy(PRODUCT)
        table["samples"][0]["NOTE"] = "kartu uji 4111111111111111"
        (work / "data.json").write_text(json.dumps({"dialect": "oracle", "tables": [table]}))
        (work / "state.json").write_text(json.dumps({"sections": {"op:data-guide": {
            "sha": self.sha, "branch": "main", "date": "2026-12-15", "run_by": "Jane Doe", "files": ["db/schema.sql"]}}}))
        procedures = self.repo.path / "docs/.docgen/.work/procedures/pay"
        procedures.mkdir(parents=True)
        (procedures / "SYNC.sql").write_text("CREATE PROCEDURE SYNC …")

    def tearDown(self):
        self.repo.cleanup()

    def test_assemble_places_masks_and_renders(self):
        run(self.repo.path, "data-assemble", "--repo", str(self.repo.path), "--app-state", str(self.state), code=0)
        guide = (self.repo.path / "docs/pay/operator-guide.md").read_text()
        self.assertLess(guide.index('id="data-guide"'), guide.index('docgen:section id="glossary"'), "before the glossary")
        self.assertIn("### `PRODUCT` (master)", guide)
        self.assertIn("UPDATE PRODUCT SET STATUS = 'I' WHERE PRODUCT_CODE = '<kode>';\nCOMMIT;", guide, "Oracle: COMMIT added by the renderer")
        self.assertIn("`CHAR(1)` (asumsi)", guide)
        self.assertIn("Kolom rahasia (`ZPK`)", guide)
        facts = (self.repo.path / "docs/.docgen/facts/pay.json").read_text()
        self.assertIn("411111******1111", facts)
        self.assertNotIn("4111111111111111", facts)
        self.assertEqual(json.loads(self.state.read_text())["template_version"], 5)
        self.assertFalse((self.repo.path / "docs/.docgen/.work/procedures/pay").exists(), "procedure sources are never kept")
        result = run(self.repo.path, "validate", "--repo", str(self.repo.path), "--app-state", str(self.state))[1]
        ours = [f for f in result["failures"] if f["rule"] in ("render-stale", "render-missing", "pan-unmasked")
                or f["rule"].startswith("data-") or "data-guide" in f["message"]]
        self.assertEqual(ours, [], "the fixture's other gaps aren't this test's business")

    def test_validator_finds_an_unmasked_card_in_a_guide(self):
        run(self.repo.path, "data-assemble", "--repo", str(self.repo.path), "--app-state", str(self.state), code=0)
        guide = self.repo.path / "docs/pay/operator-guide.md"
        guide.write_text(guide.read_text() + "\nContoh kartu 5555555555554444.\n")
        result = run(self.repo.path, "validate", "--repo", str(self.repo.path), "--app-state", str(self.state))[1]
        self.assertIn("pan-unmasked", {f["rule"] for f in result["failures"]})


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

    def test_sync_plans_and_records_the_workspace_page(self):
        root = Path(tempfile.mkdtemp())
        try:
            (root / docs_tool.WORKSPACE_FILE).write_text(json.dumps({"repos": [], "docmost": {"root_url": "https://docmost.example.com/s/x"}}))
            (root / "data-guide.md").write_text("# Data Guide\n\nIsi.\n")
            plan = run(root, "sync-plan", "--repo", str(root), code=0)[1]
            self.assertEqual([(p["key"], p["title"], p["changed"]) for p in plan["pages"]], [("data-guide", "Data Guide", True)])
            run(root, "sync-record", "--repo", str(root), "--key", "data-guide", "--url", "https://docmost.example.com/p/1",
                "--content-hash", plan["pages"][0]["content_hash"], code=0)
            page = json.loads((root / docs_tool.WORKSPACE_FILE).read_text())["docmost"]["pages"]["data-guide"]
            self.assertEqual(page["url"], "https://docmost.example.com/p/1")
            self.assertFalse(run(root, "sync-plan", "--repo", str(root), code=0)[1]["pages"][0]["changed"])
        finally:
            shutil.rmtree(root)


if __name__ == "__main__":
    unittest.main()
