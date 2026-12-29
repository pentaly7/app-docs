"""Regression tests for the v2.10.0 review (bugs 2-14)."""
import json
import subprocess
import unittest

from test_docs_tool import FACTS, HANDLER, STATE, PagedApp, docs_tool


class ReviewFixes(PagedApp):
    def test_fact_guard_sees_counts_limits_and_codes(self):
        before = docs_tool.section_facts("1. Mencoba ulang 3 kali, membalas 502, maksimal 100 transaksi.")
        for changed in ("1. Mencoba ulang 5 kali, membalas 502, maksimal 100 transaksi.",
                        "1. Mencoba ulang 3 kali, membalas 504, maksimal 100 transaksi.",
                        "1. Mencoba ulang 3 kali, membalas 502, maksimal 200 transaksi."):
            self.assertNotEqual(before, docs_tool.section_facts(changed), changed)
        self.assertEqual(docs_tool.section_facts("Dicoba ulang tiga kali."), docs_tool.section_facts("Dicoba ulang 3 kali."))
        self.assertNotIn("#1", before, "list numbers are structure, not facts")
        self.assertEqual(docs_tool.section_facts("### 5.1 Create\n> generated at `abc1234` on `main`, 2026-11-15, run by X"), set())

    def test_shared_facts_drop_when_no_flow_claims_them(self):
        import docs_render
        base = {"logs": [{"message": "app start", "level": "INFO"}]}
        one = docs_render.merge_facts(base, {"logs": [{"message": "gone soon", "level": "WARN"}]}, "f1")
        self.assertEqual({l["message"] for l in one["logs"]}, {"app start", "gone soon"})
        two = docs_render.merge_facts(one, {"logs": []}, "f1")
        self.assertEqual({l["message"] for l in two["logs"]}, {"app start"})
        both = docs_render.merge_facts(one, {"logs": [{"message": "gone soon"}]}, "f2")
        self.assertEqual({l["message"] for l in docs_render.merge_facts(both, {"logs": []}, "f1")["logs"]},
                         {"app start", "gone soon"}, "still claimed by f2")
        app_written = docs_render.merge_facts(base, {"logs": [{"message": "app start"}]}, "f1")
        self.assertEqual({l["message"] for l in docs_render.merge_facts(app_written, {"logs": []}, "f1")["logs"]},
                         {"app start"}, "the app agent's entry stays")

    def test_what_people_fill_in_is_shown_and_named_where_it_is_missing(self):
        self.assemble()
        self.assertIn("Isi di `docs/.docgen/facts/pay.json` → `manual.alerts`", self.shown("user"))
        self.change(FACTS, manual={"escalation": ["@oncall-pay"], "alerts": [{"name": "PayDown", "severity": "page", "when": {"id": "Semua gagal"}}]})
        start = self.shown("user")
        self.assertIn("| Eskalasi | @oncall-pay | diisi manual |", start)
        self.assertIn("| `PayDown` |", start)

    def test_owners_snapshot_is_used_until_refreshed(self):
        self.assemble()
        self.repo.write("CODEOWNERS", "* @someone-new\n")
        self.repo.commit("owners")
        self.assertNotIn("@someone-new", self.shown("user"), "no change from time or new owners alone")
        self.assemble()
        self.assertIn("@someone-new", self.shown("user"))

    def test_keep_blocks_survive_a_rewrite(self):
        self.assemble()
        kept = "<!-- app-docs:keep -->\nDeploy lewat ArgoCD, app `pay-prod`.\n<!-- /app-docs:keep -->"
        self.edit("user", "other-flows", "1. Tidak ada", kept + "\n\n1. Tidak ada")
        snap = str(self.repo.path / "keep.json")
        self.assertEqual(self.tool("keep-snapshot", "--out", snap, code=0)["blocks"], 1)
        self.assertEqual(self.tool("keep-restore", "--before", snap, code=0)["restored"], [])
        self.edit("user", "other-flows", kept, "Deploy lewat ArgoCD, app `pay-prod`.")
        self.assertEqual(self.tool("keep-restore", "--before", snap, code=0)["restored"], [], "only its marker lines are gone")
        self.edit("user", "other-flows", "Deploy lewat ArgoCD, app `pay-prod`.", "")
        self.assertEqual(self.tool("keep-restore", "--before", snap, code=0)["restored"], ["op:app-flow/refund"])
        self.assertIn(kept, self.page("user", "other-flows"))
        plan = self.load(self.tool("humanize-plan", "--skill", "none")["plan"])
        self.assertFalse(any("ArgoCD" in p["text"] for p in plan["paragraphs"]), "the humanizer never sees keep blocks")
        self.assertIn("ArgoCD", self.shown("user", "other-flows"))
        self.assertNotIn("app-docs:keep", self.shown("user", "other-flows"))

    def test_a_keep_block_whose_section_is_gone_moves_to_the_start_page(self):
        snap = self.repo.path / "keep.json"
        snap.write_text(json.dumps({"op": {"owners": ["<!-- app-docs:keep -->\nTelepon loket.\n<!-- /app-docs:keep -->"]}}), encoding="utf-8")
        self.assertEqual(self.tool("keep-restore", "--before", str(snap), code=0)["moved"], [], "not before the last step")
        for _ in range(2):
            out = self.tool("keep-restore", "--before", str(snap), "--final", code=0)
        self.assertEqual(out["moved"], [], "the second time it is there")
        self.assertIn("{#kept-notes}\n\nCatatan dari bagian lama `owners`:\n\n<!-- app-docs:keep -->\nTelepon loket.", self.page("user"))

    def test_a_keep_block_can_hold_any_text(self):
        self.edit("user", "index", "Selain itu", "<!-- app-docs:keep -->\nPakai <b>ini</b>, bukan \\<itu>.\n<!-- /app-docs:keep -->\n\nSelain itu")
        self.assertIn("Pakai \\<b>ini\\</b>, bukan \\<itu>.", self.shown("user"))

    def test_readme_keeps_its_keep_block(self):
        (self.repo.path / "pay/README.md").write_text("old\n<!-- app-docs:keep -->\nLicence: internal.\n<!-- /app-docs:keep -->\n", encoding="utf-8")
        self.tool("readme", code=0)
        readme = (self.repo.path / "pay/README.md").read_text(encoding="utf-8")
        self.assertIn("Licence: internal.", readme)
        self.assertNotEqual(readme.split("\n")[0], "old")

    def test_drift_survives_a_squash_merge(self):
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.write("pay/handler.go", HANDLER + "\n// tweak\n")
        feature_sha = self.repo.commit("feature work")
        self.change(STATE, sections={key: dict(section, sha=feature_sha) for key, section in self.load(STATE)["sections"].items()})
        self.tool("stamp", code=0)
        self.repo.commit("docs on feature")
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--squash", "feature")
        self.repo.git("commit", "-q", "-m", "squashed")
        self.repo.git("branch", "-q", "-D", "feature")
        self.repo.git("reflog", "expire", "--expire=now", "--all")
        self.repo.git("gc", "-q", "--prune=now")
        gone = subprocess.run(["git", "-C", str(self.repo.path), "cat-file", "-t", feature_sha], capture_output=True)
        self.assertNotEqual(gone.returncode, 0, "the squashed commit is really gone, so drift must use the blobs")
        drift = self.tool("drift", code=0)
        self.assertTrue(drift["apps"]["pay"]["up_to_date"], drift["apps"]["pay"])


if __name__ == "__main__":
    unittest.main()
