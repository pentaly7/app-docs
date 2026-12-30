"""An app whose guides are Markdown files becomes an app with pages: what is kept, and what a whole run writes."""
import json
import unittest

from paged import flow_page, read_page, start_page, write_json, write_pages
from test_docs_tool import STATE, documented_repo, docs_tool, run
from test_pipeline import FakeAgents, drive, pipe
import convert

KEEP = "<!-- app-docs:keep -->\n%s\n<!-- /app-docs:keep -->"
PAGES = {"index": start_page("dev", "Pay", "It starts in `pay/handler.go:3`."), "create": flow_page("create", "Checked (`pay/handler.go:3`).")}


class Convert(unittest.TestCase):
    def setUp(self):
        self.repo, self.sha = documented_repo()
        self.index = self.repo.path / "docs/.docgen/state.json"
        self.write_kept("Teks.\n\n<!-- docgen:section id=\"app-flow\"", "### Deploy\n> Lewat ArgoCD.\n\n```\n# not a heading\n```")

    def tearDown(self):
        self.repo.cleanup()

    def write_kept(self, before, text):
        guide = self.repo.path / "docs/pay/operator-guide.md"
        old = guide.read_text(encoding="utf-8")
        self.assertIn(before, old)
        guide.write_text(old.replace(before, KEEP % text + "\n\n" + before, 1), encoding="utf-8")
        self.repo.commit("a person wrote")

    def state(self):
        return json.loads((self.repo.path / STATE).read_text(encoding="utf-8"))

    def test_without_pages_everything_is_missing_and_the_flows_keep_their_record(self):
        state = self.state()
        self.assertTrue(convert.waits(state))
        blocks = convert.to_pages(self.repo.path, state)
        self.assertFalse(convert.waits(state))
        self.assertEqual(blocks, {"op": {"setup": [KEEP % "**Deploy**\nLewat ArgoCD.\n\n```\n# not a heading\n```"]}})
        self.assertEqual(state["markdown"], {"dev": "docs/pay/dev-guide.md", "operator": "docs/pay/operator-guide.md"})
        self.assertEqual({"docs", "split"} & set(state), set())
        self.assertEqual(set(state["sections"]), {"dev:app-flow", "op:app-flow", "dev:app-flow/create", "op:app-flow/create", "dev:app-flow/refund", "op:app-flow/refund"})
        self.assertEqual(state["sections"]["dev:app-flow/create"]["sha"], self.sha)
        self.assertEqual(docs_tool.missing_sections(self.repo.path, state), ["index", "app-flow/create", "app-flow/refund"])

    def test_pages_that_exist_count_as_written_now(self):
        write_pages(self.repo.path, "pay", PAGES, PAGES)
        head = self.repo.commit("pages")
        state = self.state()
        state["open_errors"] = [{"id": "E1", "section": "troubleshooting", "docs": ["op"], "text": {"en": "x", "id": "x"}}]
        convert.to_pages(self.repo.path, state)
        self.assertEqual(docs_tool.missing_sections(self.repo.path, state), ["app-flow/refund"])
        self.assertEqual({key: section["sha"] for key, section in state["sections"].items() if section["sha"] == head},
                         dict.fromkeys(["dev:index", "op:index", "dev:app-flow/create", "op:app-flow/create"], head))
        self.assertEqual(state["sections"]["op:index"]["files"], ["pay/handler.go"])
        self.assertEqual(state["sections"]["dev:app-flow/create"]["level"], "full")
        self.assertEqual(state["open_errors"][0]["section"], "index")

    def test_the_brief_of_a_flow_without_a_page_names_its_old_text(self):
        state = self.state()
        convert.to_pages(self.repo.path, state)
        write_json(self.repo.path / STATE, state)
        out = run(self.repo.path, "briefs", "--repo", str(self.repo.path), "--app-state", STATE, code=0)[1]
        written = json.loads((self.repo.path / out["briefs"][0]["brief"]).read_text(encoding="utf-8"))["flows"][0]["written"]
        self.assertEqual(written["dev"]["file"], "docs/pay/dev-guide.md")
        line = (self.repo.path / "docs/pay/dev-guide.md").read_text(encoding="utf-8").splitlines()[int(written["dev"]["lines"].split("-")[0]) - 1]
        self.assertIn("app-flow/create", line)

    def go(self, *args, **more):
        return drive(self.repo.path, pipe(self.repo.path, "start", *args), self.agents, **more)

    def test_a_run_asks_first_and_an_app_that_is_not_converted_is_left_alone(self):
        self.agents = FakeAgents()
        self.repo.write("pay/handler.go", "package handler\n")
        before = self.repo.commit("other code")
        asked = []
        action = self.go(answers=[("convert", "not-now")], asked=asked)
        self.assertEqual((action["action"], asked, self.agents.calls), ("done", ["convert"], []), action)
        self.assertIn("pay: its guides are still Markdown files", action["say"])
        self.assertIn("pay: its guides are still Markdown files", self.go("--unattended")["say"])
        self.assertEqual(self.repo.git("diff", "--name-only", before, "--", STATE, "docs/pay"), "")

    def test_a_run_writes_the_missing_pages_and_keeps_the_rest(self):
        write_pages(self.repo.path, "pay", {"create": PAGES["create"]}, {"create": PAGES["create"]})
        self.repo.write("docs/pay/diagrams/a.drawio.svg", "<svg/>")
        index = json.loads(self.index.read_text(encoding="utf-8"))
        write_json(self.index, dict(index, docmost={"root_url": "http://d", "pages": {"pay": {"url": "http://d/pay"}, "pay/op/setup": {"url": "http://d/setup"}}}))
        self.repo.commit("a page of version 4")
        markdown = (self.repo.path / "docs/pay/operator-guide.md").read_text(encoding="utf-8")
        self.agents = FakeAgents()
        action = self.go(answers=[("convert", "now"), ("tables:", "use"), ("review:", "approve")])
        self.assertEqual(action["action"], "done", action)
        app_prompt = next(p for k, p in self.agents.prompts if k == "app-documenter")
        self.assertIn("Mode: update", app_prompt)
        self.assertIn("Start page: missing. Write it. Old guides in Markdown: docs/pay/dev-guide.md, docs/pay/operator-guide.md", app_prompt)
        briefs = [json.loads((self.repo.path / p.split("Brief: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8")) for k, p in self.agents.prompts if k == "page-writer"]
        self.assertEqual([f["flow"]["id"] for b in briefs for f in b["flows"]], ["refund"], "the page of create exists")
        self.assertEqual(read_page(self.repo.path, "pay", "dev", "create"), PAGES["create"])
        self.assertIn("Lewat ArgoCD.", read_page(self.repo.path, "pay", "user"), "hand-written text has a place on the pages")
        self.assertIn("{#refund}", read_page(self.repo.path, "pay", "user", "other-flows"))
        self.assertEqual((self.repo.path / "docs/pay/operator-guide.md").read_text(encoding="utf-8"), markdown)
        self.assertIn("pay  ✅ convert", action["say"])
        self.assertIn("`git rm -rq docs/pay/dev-guide.md docs/pay/operator-guide.md docs/pay/diagrams`", action["say"])
        self.assertIn("no later report has it: http://d/pay\n", action["say"])
        self.assertNotIn("docmost", json.loads(self.index.read_text(encoding="utf-8")))
        self.repo.commit("docs")
        again = self.go("--unattended")["say"]
        self.assertNotIn("pay  ✅", again, "nothing is left to do")
        self.assertIn("git rm -rq", again, "as long as the files are there")
        self.assertNotIn("http://d/pay", again)
        self.repo.git("rm", "-rq", "docs/pay/dev-guide.md", "docs/pay/operator-guide.md", "docs/pay/diagrams")
        self.repo.commit("old guides")
        self.repo.write("pay/handler.go", (self.repo.path / "pay/handler.go").read_text(encoding="utf-8").replace("30", "31") + "\nfunc Extra() {}\n")
        self.repo.commit("code")
        last = self.go("--unattended")
        self.assertEqual(last["action"], "done", last)
        self.assertNotIn("git rm", last["say"])
        self.assertNotIn("failed", last["say"], "an update works without the old files")

    def test_old_files_stay_while_a_page_is_missing(self):
        state = self.state()
        self.assertEqual(convert.old_files(self.repo.path, state), [], "not converted")
        convert.to_pages(self.repo.path, state)
        self.assertEqual(convert.old_files(self.repo.path, state), [], "agents still read them")

    def test_docmost_pages_of_an_app_that_is_not_converted_are_kept(self):
        state = {"docmost": {"root_url": "http://d", "pages": {"pay": {"url": "http://d/pay"}, "pay/op/setup": {"url": "http://d/setup"}, "pay-web": {"url": "http://d/web"}}}}
        self.assertEqual(convert.old_docmost_pages(state, {"pay"}), ["http://d/pay"])
        self.assertEqual(list(state["docmost"]["pages"]), ["pay-web"])
        self.assertEqual((convert.old_docmost_pages(state), state), (["http://d/web"], {}))

    def test_a_conversion_that_was_cut_off_goes_on(self):
        self.agents = FakeAgents()
        cut = self.go(answers=[("convert", "now")], stop_after=0)
        self.assertEqual(cut["launch"][0]["subagent_type"], "app-documenter")
        action = self.go("--unattended")
        self.assertEqual(action["action"], "done", action)
        self.assertIn("Lewat ArgoCD.", read_page(self.repo.path, "pay", "user"))
        self.assertEqual(docs_tool.missing_sections(self.repo.path, self.state()), [])


if __name__ == "__main__":
    unittest.main()
