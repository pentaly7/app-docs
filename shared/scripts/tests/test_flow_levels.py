"""Levels of flows: the rule itself, and what the guides, the briefs and a whole run do with it."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_docs_tool import HANDLER, run, v4_repo  # noqa: E402
from test_pipeline import FakeAgents, drive, pipe, service_repo  # noqa: E402
import flow_levels  # noqa: E402


def flow(flow_id, *effects, **more):
    return dict({"id": flow_id, "label": "POST /%s" % flow_id, "effects": list(effects)}, **more)


def levels(flows, full=None):
    flow_levels.set_levels(flows, flow_levels.suggest_full(flows) if full is None else full)
    return {f["id"]: f["level"] for f in flows if "level" in f}


class Rule(unittest.TestCase):
    def test_risk_is_full_another_effect_is_short_the_rest_is_a_row(self):
        self.assertEqual(levels([flow("pay", "money", "write"), flow("mail", "irreversible"), flow("rate", "external"),
                                 flow("edit", "write"), flow("login", "logic"), flow("get")]),
                         {"pay": "full", "mail": "full", "rate": "full", "edit": "short", "login": "short", "get": "list"})

    def test_over_the_limit_the_riskiest_come_first(self):
        flows = [flow("call-%d" % n, "external") for n in range(flow_levels.FULL_LIMIT)] + [flow("pay", "money")]
        found = levels(flows)
        self.assertEqual(found["pay"], "full")
        self.assertEqual(list(found.values()).count("full"), flow_levels.FULL_LIMIT)
        self.assertEqual([f["id"] for f in flow_levels.risky_short(flows)], ["call-%d" % (flow_levels.FULL_LIMIT - 1)])

    def test_similar_flows_share_one_section_unless_their_risk_differs(self):
        flows = [flow("a", "write"), flow("b", "write", same_as="a"), flow("c", "money", same_as="a"), flow("d", "write", same_as="gone")]
        self.assertEqual(levels(flows), {"a": "short", "b": "list", "c": "full", "d": "short"})
        self.assertEqual([f["id"] for f in flow_levels.similar(flows[0], flows)], ["b"])
        self.assertEqual(levels(flows, {"b"})["a"], "full", "picking a similar flow picks the section that has it")

    def test_an_update_gives_a_level_to_new_flows_only(self):
        flows = [flow("old", "money", level="short"), flow("new", "money"), flow("removed", "money", status="removed")]
        self.assertEqual(flow_levels.suggest_full(flows, keep_levels=True), {"new"})

    def test_docs_from_before_levels(self):
        flows = [{"id": "a", "important": True}, {"id": "b", "important": False}]
        self.assertEqual([flow_levels.level(f) for f in flows], ["full", "list"])
        self.assertTrue(flow_levels.calls_another_system(flows[0]))
        self.assertEqual(levels(flows, flow_levels.suggest_full(flows, keep_levels=True)), {"a": "full", "b": "list"})

    def test_a_full_flow_owns_the_sub_flow_it_shares_with_a_short_one(self):
        flows = [flow("edit", "write", subflows_owned=["log"]), flow("pay", "money", subflows_used=["log"])]
        levels(flows)
        self.assertEqual((flows[0].get("subflows_owned"), flows[1]["subflows_owned"], flows[1]["subflows_used"]), (None, ["log"], []))

    def test_a_section_is_written_again_for_a_new_level_or_a_new_similar_flow(self):
        flows = [flow("a", "write"), flow("b", "write", same_as="a")]
        levels(flows)
        record = flow_levels.section_record(flows[0], flows)
        self.assertFalse(flow_levels.needs_rewrite(flows[0], flows, record))
        self.assertFalse(flow_levels.needs_rewrite(flows[0], flows[:1], record), "a similar flow that left needs no agent")
        flows.append(flow("c", "write", same_as="a", level="list"))
        self.assertTrue(flow_levels.needs_rewrite(flows[0], flows, record))
        self.assertTrue(flow_levels.needs_rewrite(dict(flows[0], level="full"), flows[:2], record))


class Guides(unittest.TestCase):
    """A short section that also covers a similar flow, from its fragment to the guides."""

    def setUp(self):
        self.repo, self.sha = v4_repo()
        self.state_file = self.repo.path / "docs/.docgen/apps/pay.json"
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        state["flows"] = [flow("create", "write", entry="pay/handler.go:3"), flow("topup", "write", entry="pay/topup.go:3", same_as="create")]
        self.state_file.write_text(json.dumps(state), encoding="utf-8")
        self.repo.write("pay/topup.go", HANDLER)
        self.tool("flow-pick", "--flows", "")
        self.fragment = self.repo.path / "docs/.docgen/.work/fragments/pay/create"
        for name in ("dev.md", "op.md"):
            text = (self.fragment / name).read_text(encoding="utf-8").replace("![Create: flowchart](diagrams/create.flow.drawio.svg)", "1. `CreatePayment` answers (`pay/handler.go:3-9`).")
            (self.fragment / name).write_text(text + '\n<!-- docgen:render id="similar:create" -->\n<!-- /docgen:render -->\n', encoding="utf-8")

    def tearDown(self):
        self.repo.cleanup()

    def tool(self, command, *args):
        return run(self.repo.path, command, "--repo", str(self.repo.path), "--app-state", str(self.state_file), *args)[1]

    def write_facts(self, **difference):
        path = self.fragment / "facts.json"
        facts = json.loads(path.read_text(encoding="utf-8"))
        facts["flow_details"]["create"]["similar"] = [{"flow": "topup", "difference": difference}]
        path.write_text(json.dumps(facts), encoding="utf-8")

    def test_the_agent_must_say_what_is_different(self):
        rules = {p["rule"] for p in self.tool("check-fragment", "--fragment-dir", str(self.fragment))["problems"]}
        self.assertIn("similar-missing", rules)
        self.assertIn("similar-files", rules, "a change in the similar flow must make the section stale")
        self.assertNotIn("diagram-missing", rules, "a short section has no diagram")

    def test_the_difference_is_in_both_guides_and_in_the_index(self):
        self.write_facts(en="Writes `topups`", id="Menulis ke `topups`")
        self.assertEqual(self.tool("assemble")["problems"], [])
        dev = (self.repo.path / "docs/pay/dev-guide.md").read_text(encoding="utf-8")
        op = (self.repo.path / "docs/pay/operator-guide.md").read_text(encoding="utf-8")
        self.assertRegex(dev, r"\| `POST /topup` \| Writes `topups` \| \[`pay/topup\.go:3`\]")
        self.assertIn("| `POST /topup` | Menulis ke `topups` |", op)
        self.assertIn("Same steps as `POST /create`.", dev)
        self.assertNotIn("app-flow/topup", dev)
        section = json.loads(self.state_file.read_text(encoding="utf-8"))["sections"]["dev:app-flow/create"]
        self.assertEqual((section["level"], section["similar"]), ("short", ["topup"]))
        failures = [f["message"] for f in self.tool("validate")["failures"] if f["rule"].startswith(("diagram-", "flow-")) and "'data-flow'" not in f["message"]]
        self.assertEqual(failures, [])
        self.tool("humanize-plan", "--skill", "none")
        plan = json.loads((self.repo.path / "docs/.docgen/.work/humanize-pay-plan.json").read_text(encoding="utf-8"))
        self.assertIn("flow_details.create.similar[0].difference.id", {s["facts_path"] for s in plan["facts_strings"]})


class LevelledAgents(FakeAgents):
    """The app agent lists these flows, and like a careless one drops or invents levels when it writes the file."""

    def __init__(self, inventory):
        super().__init__()
        self.inventory = inventory
        self.briefs = {}

    def app_documenter(self, repo, app, prompt):
        path = repo / ("docs/.docgen/apps/%s.json" % app)
        before = json.loads(path.read_text(encoding="utf-8"))["sections"] if path.exists() else {}
        super().app_documenter(repo, app, prompt)
        state = json.loads(path.read_text(encoding="utf-8"))
        state["flows"] = [dict(f, entry="handler.go:3", level="full") for f in self.inventory]
        state["sections"] = dict(before, **state["sections"])
        path.write_text(json.dumps(state), encoding="utf-8")

    def flow_documenter(self, repo, app, prompt):
        brief = json.loads((repo / prompt.split("Brief: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        self.briefs.update({f["flow"]["id"]: dict(f, prompt=prompt) for f in brief["flows"]})
        super().flow_documenter(repo, app, prompt)


class WholeRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="docgen-levels-"))
        self.root = self.tmp / "shop"
        shutil.move(str(service_repo().path), self.root)
        self.inventory = [flow("pay", "money", group="core"), flow("edit", "write", group="admin"),
                          flow("edit-2", "write", group="admin", same_as="edit"), flow("get", group="admin")]
        self.first = LevelledAgents(self.inventory)
        self.action = drive(self.root, pipe(self.root, "start", "--unattended"), self.first)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def commit_code(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs")
        (self.root / "other.go").write_text("package handler\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "code")

    def test_only_flows_with_a_section_reach_an_agent_and_short_ones_without_diagram_rules(self):
        self.assertEqual(self.action["action"], "done", self.action)
        self.assertEqual({k: v["level"] for k, v in self.first.briefs.items()}, {"pay": "full", "edit": "short"})
        self.assertEqual([s["flow"] for s in self.first.briefs["edit"]["similar"]], ["edit-2"])
        self.assertIn("diagrams-flow.md", self.first.briefs["pay"]["prompt"])
        self.assertNotIn("diagrams", self.first.briefs["edit"]["prompt"].split("Reading list", 1)[1])
        self.assertIn("4 flows: 1 full, 1 short, 2 index only", self.action["say"])

    def test_the_dev_makes_a_flow_full_later_and_only_that_section_is_written(self):
        self.commit_code()
        self.assertNotIn("update", pipe(self.root, "start", "--unattended").get("say", ""), "nothing is stale")
        path = self.root / "docs/.docgen/state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["apps"]["shop"]["flow_pick"] = {"include": ["edit"]}
        path.write_text(json.dumps(state), encoding="utf-8")
        agents = LevelledAgents(self.inventory)
        self.assertEqual(drive(self.root, pipe(self.root, "start", "--unattended"), agents)["action"], "done")
        self.assertEqual({k: v["level"] for k, v in agents.briefs.items()}, {"edit": "full"})

    def test_an_update_writes_the_new_flow_and_the_section_that_covers_a_new_similar_one(self):
        self.commit_code()
        (self.root / "handler.go").write_text(HANDLER, encoding="utf-8")
        path = self.root / "docs/.docgen/apps/shop.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["sections"]["dev:overview"]["files"] = ["other.go"]       # only this section is stale
        path.write_text(json.dumps(state), encoding="utf-8")
        agents = LevelledAgents(self.inventory + [flow("refund", "money", group="core"), flow("edit-3", "write", group="admin", same_as="edit")])
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual({k: v["level"] for k, v in agents.briefs.items()}, {"refund": "full", "edit": "short"})


if __name__ == "__main__":
    unittest.main()
