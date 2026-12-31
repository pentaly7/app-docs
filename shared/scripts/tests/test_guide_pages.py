"""Tests for guide_pages.py and archify_page.mjs, with the real archify: every box explains itself in the interactive view,
a guide is only replaced by a complete one, and a problem names the line of the draft.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import html
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import archify  # noqa: E402
import guide_pages  # noqa: E402
import page_files  # noqa: E402
from test_docs_tool import documented_repo, run  # noqa: E402

EXAMPLES = HERE.parent.parent / "references" / "page-examples"
INSTALLED = shutil.which("node") and (archify.folder() / "bin" / "archify.mjs").is_file()
PAGE = """# Pay {#pay}

Pay works.

## How? {#how}

@workflow id=pay-flow title="Pay"
| ask | Ask the bank | backend |
| ok | Paid | backend |
| ask > ok | |

@steps id=pay-steps
| s1 | Ask the bank | Sends the `amount`, see [start](index.html). | pay-flow | ask |

@details diagram=pay-flow
| ok | The caller gets `200`. |
"""
START = "# Start {#start}\n\nHello.\n\n## Which flows? {#flows}\n\nOpen [pay](pay.html#how).\n"


def gateway(folder):
    """The example guides of page-examples, with the facts and the code files they need, as the app "gateway"."""
    for name in ("app", "facts"):
        target = folder / "docs/.docgen" / {"app": "apps", "facts": "facts"}[name] / "gateway.json"
        target.parent.mkdir(parents=True)
        shutil.copy(str(HERE / "fixtures/gateway" / (name + ".json")), str(target))
    for code in ("internal/server/auth.go", "internal/server/middleware/logger.go", "internal/rcstore/store.go"):
        (folder / code).parent.mkdir(parents=True, exist_ok=True)
        (folder / code).write_text("package server\n" * 70, encoding="utf-8")
    shutil.copytree(str(EXAMPLES), str(folder / "docs/gateway/pages"))


def popup_texts(page):
    boxes = re.findall(r'data-node-id="([^"]*)" data-node-detail="([^"]*)"', page.read_text(encoding="utf-8"))
    return {box: html.unescape(text) for box, text in boxes}


class Folder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="docgen-pages-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.out = self.folder / "out/user"

    def build(self, guide="user", only=None, **pages):
        drafts = page_files.folder(self.folder, "pay", guide)
        shutil.rmtree(drafts, ignore_errors=True)
        drafts.mkdir(parents=True)
        for name, text in dict({"index": START, "pay": PAGE}, **pages).items():
            if text is not None:
                (drafts / (name + ".archify.md")).write_text(text, encoding="utf-8")
        (self.folder / "pay.go").write_text("package pay\n" * 9, encoding="utf-8")
        return guide_pages.build(self.folder, "pay", guide, self.out, only)


@unittest.skipUnless(INSTALLED, "needs archify: setup_check.py install archify")
class Pages(Folder):
    def test_the_example_guides_build(self):
        gateway(self.folder)
        for guide in guide_pages.GUIDES:
            out = self.folder / guide
            problems = guide_pages.build(self.folder, "gateway", guide, out)
            self.assertEqual({page: [] for page in problems}, problems)
            self.assertEqual(sorted(problems), sorted(path.stem for path in out.iterdir()))

    def test_a_box_shows_its_step_or_its_details(self):
        self.assertEqual({"index": [], "pay": []}, self.build())
        texts = popup_texts(self.out / "pay.html")
        self.assertEqual({"ask": "Sends the amount, see start.", "ok": "The caller gets 200."}, texts)

    def test_details_are_not_on_the_page_itself(self):
        self.build()
        self.assertNotIn("@details", (self.out / "pay.html").read_text(encoding="utf-8"))

    def test_only_the_dev_guide_has_ask_buttons(self):
        for guide, shown in (("user", False), ("dev", True)):
            self.build(guide, pay=PAGE if guide == "user" else PAGE.replace("`amount`", "`amount` (`pay.go:3`)"))
            self.assertEqual(shown, 'class="ask-button' in (self.out / "pay.html").read_text(encoding="utf-8"), guide)

    def test_a_box_without_a_text_is_a_problem(self):
        problem, = self.build(pay=PAGE[:PAGE.index("@details")])["pay"]
        self.assertIn("box ok has no text", problem)

    def test_rows_that_break_the_layout_are_problems(self):
        plain_rows = PAGE[PAGE.index("@workflow"):PAGE.index("\n@steps")]
        rows = """@workflow id=pay-flow title="Pay"
| lane first | A long name is fine in the first row |
| lane last | %s |
| ask | Ask the bank | backend | first |
| no | Refused | security | first |
| ok | Paid | backend | last |
| ask > no | no |
| ask > ok | yes |
"""
        page = PAGE.replace(plain_rows, rows) + "| no | The caller gets `402`. |\n"
        self.assertEqual([], self.build(pay=page % "End")["pay"])
        problem, = self.build(pay=page % "Crossed")["pay"]
        self.assertIn('the name of row last, "Crossed", is crossed by an arrow. Use at most 3 characters', problem)
        more = "".join("| b%d | Box | backend | last |\n| ok > b%d | |\n" % (n, n) for n in range(3))
        page = PAGE.replace(plain_rows, rows % "End" + more) + "| no | x |\n" + "".join("| b%d | x |\n" % n for n in range(3))
        problem, = self.build(pay=page)["pay"]
        self.assertIn("row last has 4 boxes", problem)

    ARCHITECTURE = """# T {#t}

Parts.

## Parts? {#parts}

@architecture id=parts-map title="Parts"
| caller | Caller | external |
| app | App | backend |
| store | Store | backend |
| db | Orders | database |
| caller > app | request |
| app > caller | callback |
| app > store | lookup |
| store > db | select |

@details diagram=parts-map
| caller | A. |
| app | B. |
| store | C. |
| db | D. |
"""

    def frames(self, draft):
        self.assertEqual([], self.build(index=draft, pay=None)["index"])
        page = (self.out / "index.html").read_text(encoding="utf-8")
        frames = re.findall(r'data-composition-frame-label="([^"]*)" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', page)
        return {name: tuple(map(float, place)) for name, *place in frames}

    def test_an_architecture_has_a_frame_for_each_server_or_system(self):
        by_type = self.frames(self.ARCHITECTURE)
        self.assertEqual({"Aplikasi", "Database", "Sistem lain"}, set(by_type), "drafts from before 7.1 name no groups")
        named = self.frames(self.ARCHITECTURE + "\n@groups diagram=parts-map\n| Loket | caller |\n| App server | app, store |\n| DB server | db |\n")
        self.assertEqual({"Loket", "App server", "DB server"}, set(named))

    def test_a_group_with_a_wrong_box_or_a_box_without_a_group_is_a_problem(self):
        groups = "\n@groups diagram=parts-map\n| A | caller, app, nothing |\n| B | store, app |\n"
        found = " ".join(self.build(index=self.ARCHITECTURE + groups, pay=None)["index"])
        for text in ("group A has no box nothing", "box app is in 2 groups", "box db is in 0 groups"):
            self.assertIn(text, found)
        self.assertIn("there is no @architecture other", " ".join(self.build(index=self.ARCHITECTURE + "\n@groups diagram=other\n| A | app |\n", pay=None)["index"]))

    def test_details_of_something_that_does_not_exist_are_problems(self):
        found = self.build(pay=PAGE + "| nobody | x |\n\n@details diagram=nowhere\n| a | x |\n")["pay"]
        self.assertEqual(["diagram pay-flow: there is no box nobody", "@details: there is no diagram nowhere"], found)

    def test_a_problem_below_details_names_its_line_in_the_draft(self):
        draft = PAGE + "\n## Next {#next}\n\n@nonsense id=x\n"
        problem, = self.build(pay=draft)["pay"]
        self.assertTrue(problem.startswith("line %d: " % (draft[:draft.index("@nonsense")].count("\n") + 1)), problem)

    def test_a_badly_written_details_row_names_its_line(self):
        problem, = self.build(pay=PAGE + "| only one cell |\n")["pay"]
        self.assertTrue(problem.startswith("line %d: " % (PAGE.count("\n") + 1)), problem)

    def test_links_to_a_page_or_section_that_does_not_exist(self):
        found = self.build(index=START + "\nSee [a](gone.html) and [b](pay.html#gone).\n")["index"]
        self.assertEqual(["a link opens gone.html, and there is no such page", "a link opens pay.html#gone, and that page has no such section"], sorted(found))

    def test_a_guide_with_a_problem_leaves_the_last_good_one(self):
        self.build()
        good = {path.name: path.read_bytes() for path in self.out.iterdir()}
        self.assertTrue(any(self.build(pay=PAGE + "\n@nonsense\n").values()))
        self.assertEqual(good, {path.name: path.read_bytes() for path in self.out.iterdir()})
        self.assertEqual(["user"], [path.name for path in self.out.parent.iterdir()])

    def test_one_page_can_be_tried_before_the_others_exist(self):
        self.assertEqual({"pay": []}, self.build(only="pay", index=None, pay=PAGE + "\nBack to [start](index.html).\n"))
        self.assertEqual({"pay": []}, self.build(only="pay"))
        self.assertEqual(["pay.html"], [path.name for path in self.out.iterdir()])

    def test_the_dev_guide_cites_code_that_exists(self):
        for cited, problem in (("`pay.go:3-9`", None), ("`pay.go:3-12`", "`pay.go:3-12`: the file has 9 lines"),
                               ("`lib/gone.go:3`", "lib/gone.go not found"), ("nothing", "the page cites no code")):
            found = self.build("dev", pay=PAGE.replace("`amount`", cited))["pay"]
            self.assertEqual(1 if problem else 0, len(found), found)
            self.assertIn(problem or "", "".join(found))

    def test_the_user_guide_has_no_code_no_secrets_and_the_right_voice(self):
        for text, problem in (("`pay.go:3`", "must not cite code"), ("Periksa config Anda.", "addresses no one"),
                              ("Kartu 4111111111111111.", "not masked"), ("Tunggu — lalu ulangi.", "dash")):
            found = self.build(pay=PAGE.replace("Pay works.", text))["pay"]
            self.assertEqual(1, len(found), found)
            self.assertTrue(found[0].startswith("line 3: ") and problem in found[0], found)

    def test_panels_can_grow_and_long_pages_stay_below_the_row_limit_of_firefox(self):
        self.build(only="pay", pay=PAGE)
        page = (self.out / "pay.html").read_text(encoding="utf-8")
        self.assertIn("grid-auto-rows:minmax(8px,auto)", page)
        self.assertNotIn("grid-auto-rows:1px", page)

    def test_the_interactive_view_has_no_blur_behind_it_and_no_box_shadows(self):
        self.build()
        page = (self.out / "pay.html").read_text(encoding="utf-8")
        self.assertRegex(page, r"\.viewer-dialog::backdrop\{[^}]*backdrop-filter:none\}")
        self.assertIn("[data-node-id]>rect{filter:none!important}", page)

    def test_the_erd_has_its_own_page_and_no_agent_draws_it(self):
        gateway(self.folder)
        problems = guide_pages.build(self.folder, "gateway", "dev", self.out)
        self.assertEqual([], problems["erd"])
        self.assertIn('href="erd.html"', (self.out / "index.html").read_text(encoding="utf-8"))
        self.assertIn("TXN_LOG (partial)", (self.out / "erd.html").read_text(encoding="utf-8"))
        found = self.build("dev", pay=PAGE + "\n@erd id=mine title=\"Mine\"\n| entity a | A |\n| a.ID | INT | pk |\n")["pay"]
        self.assertTrue(any("a script draws the ERD" in problem for problem in found), found)

    def test_a_guide_shows_every_table_of_the_facts(self):
        gateway(self.folder)
        start = page_files.folder(self.folder, "gateway", "user") / "index.archify.md"
        start.write_text(start.read_text(encoding="utf-8").replace("@from-facts alerts\n", ""), encoding="utf-8")
        problems = guide_pages.build(self.folder, "gateway", "user", self.out)
        self.assertEqual(["no page shows the table: add `@from-facts alerts`"], problems.pop("index"))
        self.assertFalse(any(problems.values()), problems)

    def test_text_in_the_facts_that_archify_refuses(self):
        gateway(self.folder)
        path = self.folder / "docs/.docgen/facts/gateway.json"
        facts = json.loads(path.read_text(encoding="utf-8"))
        difficult = {"id": "Isi <jenis> a|b * 2 ~~ dan `satu"}
        facts["flows"]["inquiry"]["purpose"] = facts["logs"][0]["when"] = facts["data"]["tables"][0]["purpose"] = difficult
        path.write_text(json.dumps(facts), encoding="utf-8")
        problems = guide_pages.build(self.folder, "gateway", "user", self.out)
        self.assertFalse(any(problems.values()), problems)

    def test_a_problem_in_a_table_names_the_facts(self):
        gateway(self.folder)
        path = self.folder / "docs/.docgen/facts/gateway.json"
        path.write_text(path.read_text(encoding="utf-8").replace("Nomor referensi", "Kartu 4111111111111111"), encoding="utf-8")
        problem, = guide_pages.build(self.folder, "gateway", "user", self.out)["index"]
        self.assertRegex(problem, r"^line \d+, facts glossary: card number 411111")

    def test_a_page_whose_draft_is_gone_is_gone(self):
        self.build()
        self.build(index=START.replace("[pay](pay.html#how)", "nothing"), pay=None)
        self.assertEqual(["index.html"], [path.name for path in self.out.iterdir()])


class WithoutArchify(Folder):
    def test_a_guide_needs_a_start_page(self):
        with self.assertRaisesRegex(ValueError, "no draft .*index.archify.md"):
            self.build(index=None)

    def test_a_missing_archify_is_reported_before_anything_changes(self):
        self.out.mkdir(parents=True)
        (self.out / "old.html").write_text("x", encoding="utf-8")
        with mock.patch.object(archify, "folder", return_value=self.folder / "nothing"), self.assertRaises(archify.ArchifyMissing):
            self.build()
        self.assertEqual(["old.html"], [path.name for path in self.out.iterdir()])


@unittest.skipUnless(INSTALLED, "needs archify: setup_check.py install archify")
class Command(unittest.TestCase):
    def test_pages_builds_both_guides_outside_git(self):
        repo, _ = documented_repo()
        self.addCleanup(repo.cleanup)
        for guide in guide_pages.GUIDES:
            repo.write("docs/pay/pages/%s/index.archify.md" % guide, START.replace("[pay](pay.html#how)", "nothing"))
        code, result = run(repo.path, "pages", "--app", "pay")
        self.assertEqual((0, {}), (code, result["problems"]), json.dumps(result))
        self.assertTrue((repo.path / "docs/.docgen/.work/pages/pay/user/index.html").is_file())


if __name__ == "__main__":
    unittest.main()
