"""An app that starts again from zero keeps what people put into its docs, and scripts write what needs no judgement."""
import json
import subprocess
import unittest

from test_docs_tool import HANDLER, WEB, documented_repo, docs_tool, rules, run
from test_pipeline import FakeAgents, ShopRepo, drive, pipe

KEEP = "<!-- app-docs:keep -->\n%s\n<!-- /app-docs:keep -->"


class RenamingAgents(FakeAgents):
    """The new inventory calls the flow `pay` instead of `create`, with the same label."""

    def app_documenter(self, repo, app, prompt):
        super().app_documenter(repo, app, prompt)
        path = repo / ("docs/.docgen/apps/%s.json" % app)
        path.write_text(path.read_text(encoding="utf-8").replace('"create"', '"pay"'), encoding="utf-8")
        for guide in (repo / "docs" / app).glob("*.md"):
            guide.write_text(guide.read_text(encoding="utf-8").replace('docgen:flow id="create"', 'docgen:flow id="pay"'), encoding="utf-8")


class Restart(ShopRepo):
    """A documented app with hand-written text, a Docmost page and a saved flow choice."""

    def setUp(self):
        super().setUp()
        self.assertEqual(drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())["action"], "done")
        self.edit("docs/shop/dev-guide.md", "Teks tentang overview.", "Teks tentang overview.\n\n" + KEEP % "Ask Budi first.")
        self.edit("docs/shop/operator-guide.md", "Langkah 30 detik.", "Langkah 30 detik.\n\n" + KEEP % "Telepon loket dulu.")
        self.edit("docs/shop/operator-guide.md", '<!-- docgen:section id="owners" -->',
                  '<!-- docgen:section id="old-part" -->\n## Bagian lama\n\n%s\n\n<!-- docgen:section id="owners" -->' % (KEEP % "Nomor lama."))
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

    def edit(self, rel, old, new):
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def check_kept(self, flow_id, say):
        dev, op = ((self.root / "docs/shop" / name).read_text(encoding="utf-8") for name in ("dev-guide.md", "operator-guide.md"))
        self.assertIn("Ask Budi first.", dev)
        flow = op.split('id="app-flow/%s"' % flow_id, 1)[1].split("docgen:section", 1)[0]
        self.assertIn("Telepon loket dulu.", flow, "the block stays with its flow")
        self.assertIn("Catatan dari bagian lama `old-part`:\n\n<!-- app-docs:keep -->\nNomor lama.", op)
        self.assertIn("op:old-part", say)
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
        self.check_kept("create", action["say"])
        self.assertNotIn("Earlier flow ids", "".join(p for _, p in agents.prompts[1:]))

    def test_a_flow_with_another_id_is_followed_by_its_label(self):
        action = drive(self.root, pipe(self.root, "start", "--restart", "--unattended"), RenamingAgents())
        self.assertEqual(action["action"], "done", action)
        self.check_kept("pay", action["say"])

    def test_a_restart_that_was_cut_off_goes_on_and_still_keeps_everything(self):
        cut = drive(self.root, pipe(self.root, "start", "--restart", "--unattended"), FakeAgents(), stop_after=0)
        self.assertEqual(cut["launch"][0]["subagent_type"], "app-documenter")
        self.assertFalse((self.root / "docs/shop").exists(), "the agent can't read the old docs")
        # the agent stops halfway, and the next run starts without the option
        self.save("docs/.docgen/apps/shop.json", flows=[])
        pipe(self.root, "done", "--failed", cut["launch"][0]["task"], "--error", "usage limit")
        action = drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())
        self.assertEqual(action["action"], "done", action)
        self.check_kept("create", action["say"])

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


class Recorded(unittest.TestCase):
    """What scripts write about a section."""

    def setUp(self):
        self.repo, self.old = documented_repo(template_version=5)
        self.state_file = self.repo.path / "docs/.docgen/apps/pay.json"
        self.repo.write("pay/handler.go", "// a new line\n// and another\n" + HANDLER)
        self.now = self.repo.commit("moved")

    def tearDown(self):
        self.repo.cleanup()

    def record(self, *keys):
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        docs_tool.record_sections(self.repo.path, state, set(keys))
        self.state_file.write_text(json.dumps(state), encoding="utf-8")
        return state["sections"]

    def dev_guide(self):
        return (self.repo.path / "docs/pay/dev-guide.md").read_text(encoding="utf-8")

    def test_a_checked_section_gets_the_new_commit_and_links_to_where_the_code_is_now(self):
        before = self.dev_guide()
        self.assertIn("[`pay/handler.go:3-9`](%s/-/blob/%s/" % (WEB, self.old), before)
        section = self.record("dev:overview")["dev:overview"]
        self.assertEqual((section["sha"], section["branch"], section["run_by"], section["files"]), (self.now, "main", "Jane Doe", ["pay/handler.go"]))
        run(self.repo.path, "stamp", "--repo", str(self.repo.path), "--app-state", str(self.state_file), code=0)
        after = self.dev_guide()
        self.assertIn("[`pay/handler.go:5-11`](%s/-/blob/%s/pay/handler.go#L5-11)" % (WEB, self.now), after)
        self.assertEqual(after.count("> generated at `%s` on `main`" % self.now[:7]), 1, "other sections keep their own commit")
        self.assertEqual(after.count("> generated at"), before.count("> generated at"))

    def test_a_link_to_a_commit_that_is_gone_stays_as_it_is(self):
        guide = self.repo.path / "docs/pay/dev-guide.md"
        guide.write_text(self.dev_guide().replace("/-/blob/%s" % self.old, "/-/blob/%s" % ("d" * 40)), encoding="utf-8")
        self.record("dev:overview")
        self.assertIn("[`pay/handler.go:3-9`](%s/-/blob/%s/" % (WEB, "d" * 40), self.dev_guide())

    def test_a_draft_is_checked_without_what_comes_later(self):
        guide = self.repo.path / "docs/pay/dev-guide.md"
        text = self.dev_guide().split("[`pay/handler.go:3-9`]")
        guide.write_text(text[0] + "`pay/handler.go:3-900`" + text[1].split(")", 1)[1], encoding="utf-8")
        out = lambda *more: rules(run(self.repo.path, "validate", "--repo", str(self.repo.path), "--app-state", str(self.state_file), *more)[1])
        self.assertIn("code-ref-not-linked", out())
        self.assertNotIn("code-ref-not-linked", out("--draft"))
        self.assertIn("code-ref-lines", out("--draft"), "a real mistake is still found")


if __name__ == "__main__":
    unittest.main()
