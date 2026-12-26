"""The review: who reads what, the second check of serious errors, and what happens to one that stays."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_data_guide import PRODUCT  # noqa: E402
from test_docs_tool import run  # noqa: E402
from test_pipeline import FakeAgents, drive, pipe, service_repo  # noqa: E402
import docs_render  # noqa: E402
import docs_tool  # noqa: E402
import review_rules  # noqa: E402

FLOWS = [{"id": "pay", "level": "full"}, {"id": "edit", "level": "short"}]
WRONG = {"id": "F1", "severity": "high", "doc": "dev", "target": "doc", "section": "app-flow/create", "problem": "Step 1 is wrong",
         "evidence": "handler.go:3-9", "fix": "Say what the code does"}


class Rules(unittest.TestCase):
    def test_opus_reads_full_flows_and_the_data_guide_sonnet_the_rest(self):
        keys = ["dev:setup", "op:setup", "dev:app-flow/pay", "op:app-flow/pay", "dev:app-flow/edit", "op:alerts", "op:owners", "op:data-guide"]
        self.assertEqual(review_rules.assignments(keys, FLOWS), [
            ("goldfish-reviewer", ["dev:app-flow/pay", "op:data-guide"]),
            ("section-reviewer", ["dev:setup", "dev:app-flow/edit", "op:alerts"])])

    def test_many_sections_are_shared_between_reviewers(self):
        sizes = [len(keys) for _, keys in review_rules.assignments(["dev:app-flow/f%d" % n for n in range(45)], [])]
        self.assertEqual(sizes, [20, 20, 5])

    def test_a_user_guide_section_is_reviewed_when_only_that_one_changed(self):
        self.assertEqual(review_rules.assignments(["op:app-flow/pay"], FLOWS), [("goldfish-reviewer", ["op:app-flow/pay"])])

    def test_the_section_of_a_finding(self):
        for place, section in (("app-flow/pay", "app-flow/pay"), ("dev:setup", "setup"), ("facts:flow_details.pay.errors[1]", "app-flow/pay"),
                               ("facts:config[2].meaning", "setup"), ("facts:data.tables[0].ops.delete", "data-guide")):
            self.assertEqual(review_rules.section_of({"section": place}), section)

    def test_opus_has_the_last_word_in_the_sections_it_got(self):
        quick = [dict(WRONG, section="setup"), {"severity": "low", "section": "setup", "problem": "gap"}, dict(WRONG, section="nowhere")]
        merged = review_rules.merge([], quick, ["dev:setup"])
        self.assertEqual([(f["id"], f["section"], f["severity"]) for f in merged], [("F1", "setup", "low"), ("F2", "nowhere", "high")])

    def test_an_error_without_a_result_counts_as_open(self):
        found = review_rules.still_open([dict(WRONG, id="F1"), dict(WRONG, id="F2"), dict(WRONG, id="F3")], [{"id": "F1", "fixed": True}, {"id": "F2", "fixed": False, "why": "x"}])
        self.assertEqual([(f["id"], f["why"]) for f in found], [("F2", "x"), ("F3", None)])

    def test_sql_that_an_open_error_makes_unsafe(self):
        tables = [{"name": "PRODUCT"}, {"name": "FEE"}]
        every = list(docs_tool.DATA_OPS)
        for section, problem, expected in (
                ("facts:data.tables[1].ops.delete.change", "no WHERE", [{"table": "FEE", "ops": ["delete"]}]),
                ("facts:data.tables[0].columns[1]", "the key is wrong", [{"table": "PRODUCT", "ops": every}]),
                ("data-guide", "FEE has another key", [{"table": "FEE", "ops": every}]),
                ("data-guide", "all of it is wrong", [{"table": "PRODUCT", "ops": every}, {"table": "FEE", "ops": every}])):
            state = {}
            review_rules.record_open(state, ["op:data-guide"], [{"section": section, "problem": problem, "target": "facts"}], {"data": {"tables": tables}})
            self.assertEqual(state["open_errors"][0]["no_sql"], expected, section)

    def test_open_errors_of_other_sections_stay_and_the_user_guide_never_names_code(self):
        state = {"open_errors": [{"id": "E4", "section": "setup", "docs": ["dev"], "text": {}}]}
        review_rules.record_open(state, ["dev:app-flow/create"], [dict(WRONG, warning={"en": "Wrong", "id": "Salah di `handler.go:3`"})], {})
        self.assertEqual([e["id"] for e in state["open_errors"]], ["E4", "E5"])
        self.assertEqual(state["open_errors"][1]["text"]["id"], review_rules.UNCLEAR["id"])
        review_rules.record_open(state, ["dev:app-flow/create", "op:setup"], [], {})
        self.assertNotIn("open_errors", state)


class DataGuide(unittest.TestCase):
    def test_unsafe_sql_is_in_neither_the_guide_nor_the_page_for_all_services(self):
        table = copy.deepcopy(PRODUCT)
        facts = {"data": {"dialect": "oracle", "tables": [table]}}
        bad, good = {"flows": [], "sections": {}}, {"flows": [], "sections": {}}
        review_rules.record_open(bad, ["op:data-guide"], [{"section": "facts:data.tables[0].ops.delete", "target": "facts", "problem": "x",
                                                          "warning": {"en": "Deletes too much", "id": "Menghapus terlalu banyak"}}], facts)
        services = [{"service": name, "repo": name, "app_state": state, "facts": facts} for name, state in (("a", good), ("b", bad))]
        page, _ = docs_render.workspace_data_guide(services)
        own = "\n".join(docs_render.data_table_lines(docs_render._without_unsafe_sql(table, [bad]), "oracle", [], {}, "?"))
        for text in (page, own):
            self.assertNotIn("Hapus hanya jika", text)
            self.assertNotIn(table["ops"]["delete"]["rollback"], text)
            self.assertIn(table["ops"]["modify"]["change"], text)
            self.assertIn("tidak ditampilkan karena pemeriksaan menemukan kesalahan yang belum diperbaiki: Menghapus terlalu banyak.", text)
        self.assertIn("**Bagian ini belum benar:** Menghapus terlalu banyak.", page)


class ReviewedAgents(FakeAgents):
    """Reviewers that find `planted` errors, and a fixer that solves them at the `solved_after`-th fix (0: never)."""

    def __init__(self, planted, solved_after=0):
        super().__init__()
        self.planted, self.solved_after = planted, solved_after
        self.fixes, self.checked, self.plans = [], [], []

    def _review(self, repo, prompt):
        plan = json.loads((repo / prompt.split("diagram specs: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        sections = {s["section"].split(":", 1)[1] for s in plan["sections"]}
        self.plans.append(plan["sections"])
        found = [f for f in self.planted if review_rules.section_of(f) in sections]
        (repo / prompt.split("Write findings to: ", 1)[1].splitlines()[0]).write_text(json.dumps({"findings": found}), encoding="utf-8")

    def section_reviewer(self, repo, app, prompt):
        self._review(repo, prompt)

    def goldfish_reviewer(self, repo, app, prompt):
        if "Mode: recheck" not in prompt:
            return self._review(repo, prompt)
        errors = json.loads((repo / prompt.split("Errors to check: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))["errors"]
        self.checked.append([e["id"] for e in errors])
        solved = self.solved_after and len(self.fixes) >= self.solved_after
        results = [{"id": e["id"], "fixed": bool(solved), "why": "still wrong", "warning": {"en": "Step 1 is wrong", "id": "Langkah 1 salah"}} for e in errors]
        (repo / prompt.split("Write results to: ", 1)[1].splitlines()[0]).write_text(json.dumps({"results": results}), encoding="utf-8")

    def doc_fixer(self, repo, app, prompt):
        self.fixes.append(json.loads((repo / prompt.split("Findings: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))["findings"])


class WholeRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="docgen-review-"))
        self.root = self.tmp / "shop"
        shutil.move(str(service_repo().path), self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def generate(self, agents):
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        return action["say"]

    def guides(self):
        return [(self.root / "docs/shop" / name).read_text(encoding="utf-8") for name in ("dev-guide.md", "operator-guide.md")]

    def app_state(self):
        return json.loads((self.root / "docs/.docgen/apps/shop.json").read_text(encoding="utf-8"))

    def test_a_planted_error_is_found_fixed_and_checked_again(self):
        agents = ReviewedAgents([WRONG, {"id": "F2", "severity": "low", "section": "app-flow/create", "problem": "gap"}], solved_after=2)
        say = self.generate(agents)
        self.assertEqual([[f.get("why") for f in fix] for fix in agents.fixes], [[None, None], ["still wrong"]], "the second fix gets only what is still wrong")
        self.assertEqual(agents.checked, [["F1"], ["F1"]], "only serious errors are checked again")
        self.assertNotIn("open_errors", self.app_state())
        self.assertNotIn("still wrong", say)

    def test_an_error_that_stays_is_published_with_a_warning_until_a_person_closes_it(self):
        agents = ReviewedAgents([dict(WRONG, doc="both")])
        say = self.generate(agents)
        self.assertEqual(len(agents.fixes), 2, "two rounds, never a loop")
        dev, op = self.guides()
        self.assertRegex(dev, r"id=.app-flow/create. -->\n### 5.1 create\n> generated at .*\n\n<!-- docgen:render .*\n> ⚠️ \*\*Known error:\*\* Step 1 is wrong\. ")
        self.assertIn("> ⚠️ **Bagian ini belum benar:** Langkah 1 salah. ", op)
        self.assertIn("E1, still wrong after 2 fixes, published with a warning in app-flow/create: Step 1 is wrong Code: `handler.go:3-9`.", say)
        self.assertIn("close-error", say)
        docs_render.place_error_blocks(self.root, self.app_state())
        self.assertEqual(self.guides(), [dev, op], "placing the warnings again changes nothing")
        state = str(self.root / "docs/.docgen/apps/shop.json")
        self.assertEqual(run(self.root, "close-error", "--repo", str(self.root), "--app-state", state, "E9")[0], 2)
        run(self.root, "close-error", "--repo", str(self.root), "--app-state", state, "E1", code=0)
        for guide in self.guides():
            self.assertNotIn("⚠️", guide)
            self.assertNotIn("open-errors", guide)

    def test_a_serious_finding_of_sonnet_goes_to_opus_which_decides(self):
        agents = ReviewedAgents([dict(WRONG, section="setup")], solved_after=1)
        opus = []

        def goldfish(repo, app, prompt):
            opus.append(prompt)
            (repo / prompt.split("Write findings to: ", 1)[1].splitlines()[0]).write_text('{"findings": []}', encoding="utf-8")
        agents.goldfish_reviewer = goldfish
        self.generate(agents)
        sent = next(p for p in opus if "Suspected errors" in p)
        plan = json.loads((self.root / sent.split("diagram specs: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        self.assertEqual([s["section"] for s in plan["sections"]], ["op:setup"])
        self.assertEqual(agents.fixes, [], "Opus didn't confirm it")

    def test_a_reviewer_gets_the_lines_the_code_and_the_spec_of_a_section(self):
        old = self.root / "docs/.docgen/.work/specs/shop"

        class Drawing(ReviewedAgents):
            def flow_documenter(self, repo, app, prompt):
                super().flow_documenter(repo, app, prompt)
                brief = json.loads((repo / prompt.split("Brief: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
                spec = repo / brief["spec_dir"] / "create.flow.json"
                spec.parent.mkdir(parents=True, exist_ok=True)
                spec.write_text("{}", encoding="utf-8")
                fragment = repo / brief["flows"][0]["fragment_dir"] / "dev.md"
                fragment.write_text(fragment.read_text(encoding="utf-8") + "\n![x](diagrams/create.flow.drawio.svg)\n", encoding="utf-8")
        agents = Drawing([])
        self.generate(agents)
        section = next(s for plan in agents.plans for s in plan if s["section"] == "dev:app-flow/create")
        start, end = map(int, section["lines"].split("-"))
        lines = (self.root / section["file"]).read_text(encoding="utf-8").splitlines()[start - 1:end]
        self.assertIn('id="app-flow/create"', lines[0])
        self.assertEqual(section["specs"], ["docs/.docgen/specs/shop/create.flow.json"])
        self.assertTrue(section["code"]["start"].startswith("handler.go:3-"))
        self.assertFalse(old.exists())

    def test_specs_of_an_older_version_move_to_the_committed_folder(self):
        self.generate(FakeAgents())
        old = self.root / "docs/.docgen/.work/specs/shop/startup.json"
        old.parent.mkdir(parents=True)
        old.write_text("{}", encoding="utf-8")
        say = pipe(self.root, "start", "--unattended")["say"]
        self.assertTrue((self.root / "docs/.docgen/specs/shop/startup.json").exists())
        self.assertIn("1 specs", say)

    def test_a_review_that_finished_before_an_interruption_is_not_done_again(self):
        agents = ReviewedAgents([])
        action = pipe(self.root, "start", "--unattended")
        while not any(t["subagent_type"] == "goldfish-reviewer" for t in action.get("launch", [])):
            if action["action"] == "classify":
                chosen = {r["repo"]: [{"path": c["path"], "id": c["suggested_id"], "kind": "backend"} for c in r["candidates"]] for r in action["repos"]}
                action = pipe(self.root, "apps", "--json", json.dumps(chosen))
                continue
            for task in action["launch"]:
                agents.run(task)
            action = pipe(self.root, "done", *sum((["--task", t["task"]] for t in action["launch"]), []))
        agents.run(next(t for t in action["launch"] if t["subagent_type"] == "goldfish-reviewer"))
        resumed = pipe(self.root, "start", "--unattended")
        self.assertEqual([t["subagent_type"] for t in resumed["launch"]], ["section-reviewer"], "Opus found nothing, and that counts")


if __name__ == "__main__":
    unittest.main()
