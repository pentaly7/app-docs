"""An app that starts again from zero keeps what people put into its docs."""
import json
import subprocess
import unittest

from paged import read_page, write_pages
from test_docs_tool import HANDLER
from test_pipeline import FakeAgents, ShopRepo, drive, pipe

KEEP = "<!-- app-docs:keep -->\n%s\n<!-- /app-docs:keep -->"


class RenamingAgents(FakeAgents):
    """The new inventory calls the flow `pay` instead of `create`, with the same label."""

    def app_documenter(self, repo, app, prompt):
        super().app_documenter(repo, app, prompt)
        path = repo / ("docs/.docgen/apps/%s.json" % app)
        path.write_text(path.read_text(encoding="utf-8").replace('"create"', '"pay"'), encoding="utf-8")


class Restart(ShopRepo):
    """A documented app with hand-written text, a Docmost page and a saved flow choice."""

    def setUp(self):
        super().setUp()
        self.assertEqual(drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())["action"], "done")
        self.edit("dev", "index", "It starts in", KEEP % "Ask Budi first." + "\n\nIt starts in")
        self.edit("user", "create", "Data diperiksa", KEEP % "Telepon loket dulu." + "\n\nData diperiksa")
        self.save("docs/.docgen/facts/shop.json", manual={"escalation": ["@oncall"]}, logs=[{"message": "old fact", "level": "INFO"}])
        state = self.load("docs/.docgen/state.json")
        state["docmost"] = {"pages": {"shop": {"url": "https://docs.example.com/p/1"}}}
        state["apps"]["shop"]["flow_pick"] = {"include": ["create"], "exclude": [], "known": ["create"]}
        self.save("docs/.docgen/state.json", **state)
        self.save("docs/.docgen/answers/shop.json", answers=[{"question": "Q", "answer": "A"}])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs")

    def load(self, rel):
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    def save(self, rel, **content):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content), encoding="utf-8")

    def edit(self, guide, page, old, new):
        text = read_page(self.root, "shop", guide, page)
        self.assertIn(old, text)
        write_pages(self.root, "shop", **{"user": {}, "dev": {}, guide: {page: text.replace(old, new, 1)}})

    def check_kept(self, flow_id):
        self.assertIn("Ask Budi first.", read_page(self.root, "shop", "dev"))
        self.assertIn("Telepon loket dulu.", read_page(self.root, "shop", "user", flow_id), "the block stays with its flow")
        facts = self.load("docs/.docgen/facts/shop.json")
        self.assertEqual(facts["manual"], {"escalation": ["@oncall"]})
        self.assertNotIn("old fact", json.dumps(facts), "facts of the old docs don't come back")
        state = self.load("docs/.docgen/state.json")
        self.assertEqual(state["docmost"]["pages"]["shop"]["url"], "https://docs.example.com/p/1")
        self.assertEqual(state["apps"]["shop"]["flow_pick"]["include"], [flow_id])
        self.assertEqual(self.load("docs/.docgen/answers/shop.json")["answers"][0]["answer"], "A")
        self.assertFalse((self.root / "docs/.docgen/.work/restart/shop").exists(), "the old files are gone when it's done")

    def test_everything_from_people_is_kept(self):
        agents = FakeAgents()
        action = pipe(self.root, "start", "--restart", "shop")
        self.assertEqual([q["id"] for q in action["questions"]], ["restart"])
        self.assertIn("k tokens", action["questions"][0]["question"])
        action = drive(self.root, action, agents, answers=[("restart", "now"), ("tables:", "use"), ("review:", "approve")])
        self.assertEqual(action["action"], "done", action)
        self.assertIn('Earlier flow ids', agents.prompts[0][1])
        self.assertIn('{"create": "POST /pay"}', agents.prompts[0][1])
        self.check_kept("create")
        self.assertNotIn("Earlier flow ids", "".join(p for _, p in agents.prompts[1:]))

    def test_a_flow_with_another_id_is_followed_by_its_label(self):
        action = drive(self.root, pipe(self.root, "start", "--restart", "--unattended"), RenamingAgents())
        self.assertEqual(action["action"], "done", action)
        self.check_kept("pay")

    def test_a_restart_that_was_cut_off_goes_on_and_still_keeps_everything(self):
        cut = drive(self.root, pipe(self.root, "start", "--restart", "--unattended"), FakeAgents(), stop_after=0)
        self.assertEqual(cut["launch"][0]["subagent_type"], "app-documenter")
        self.assertFalse((self.root / "docs/shop").exists(), "the agent can't read the old docs")
        # the agent stops halfway, and the next run starts without the option
        self.save("docs/.docgen/apps/shop.json", flows=[])
        pipe(self.root, "done", "--failed", cut["launch"][0]["task"], "--error", "usage limit")
        action = drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())
        self.assertEqual(action["action"], "done", action)
        self.check_kept("create")

    def test_not_now_changes_nothing(self):
        action = drive(self.root, pipe(self.root, "start", "--restart"), FakeAgents(), answers=[("restart", "not-now")])
        self.assertEqual(action["action"], "done", action)
        self.assertEqual(subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "docs/shop"], capture_output=True, encoding="utf-8").stdout, "")

    def test_an_unknown_name_stops_before_anything_is_written(self):
        action = pipe(self.root, "start", "--restart", "shoop")
        self.assertEqual(action["action"], "stop")
        self.assertIn("shoop", action["say"])

    def test_docs_that_are_too_old_are_asked_about_and_never_updated(self):
        app = self.load("docs/.docgen/apps/shop.json")
        self.save("docs/.docgen/apps/shop.json", **dict(app, template_version=3))
        (self.root / "handler.go").write_text(HANDLER.replace("payment created", "payment stored"), encoding="utf-8")
        self.git("commit", "-q", "-am", "old docs, new code")
        action = pipe(self.root, "start", "--unattended")
        self.assertEqual(action["action"], "done", action)
        self.assertIn("/app-docs:generate restart shop", action["say"])
        self.assertEqual(self.app_state()["template_version"], 3)
        self.assertIn("too old to update", pipe(self.root, "start")["questions"][0]["question"])

    def test_a_cut_off_job_that_no_longer_exists_is_dropped(self):
        state = self.load("docs/.docgen/state.json")
        state["apps"]["shop"].update(job={"name": "restory"}, step="flows", stage="working")
        self.save("docs/.docgen/state.json", **state)
        action = pipe(self.root, "start", "--unattended")
        self.assertEqual(action["action"], "done", action)
        self.assertIn("doesn't have it", action["say"])
        self.assertNotIn("job", self.load("docs/.docgen/state.json")["apps"]["shop"])


if __name__ == "__main__":
    unittest.main()
