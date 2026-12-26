"""pipeline.py: a whole run with fake agents, resume after an interruption, failures, budgets and workspaces."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_docs_tool import HANDLER, Repo  # noqa: E402
import pipeline  # noqa: E402

PIPELINE = Path(__file__).resolve().parents[1] / "pipeline.py"


def pipe(root, *args):
    proc = subprocess.run([sys.executable, str(PIPELINE), *args, "--root", str(root)], capture_output=True, encoding="utf-8",
                          env=dict(os.environ, HOME=str(root)))    # no humanizer or draw.io skill from the real home
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise AssertionError("not JSON (exit %d):\n%s\n%s" % (proc.returncode, proc.stdout, proc.stderr))


def service_repo(name="shop", remote=None):
    repo = Repo(remote or "git@gitlab.example.com:team/%s.git" % name)
    repo.write("go.mod", "module example.com/%s\n\ngo 1.22\n" % name)
    repo.write("cmd/main.go", "package main\n\nfunc main() {}\n")
    repo.write("handler.go", HANDLER)
    repo.commit("code")
    return repo


class FakeAgents:
    """Writes what each real agent would write, just enough for the scripts after it."""

    def __init__(self, humanizer_breaks_facts=False, flows=1, questions=(), procedures=()):
        self.humanizer_breaks_facts = humanizer_breaks_facts
        self.flows = flows                 # flows beyond the first are ISO 8583 ones, in two groups
        self.questions = list(questions)   # the app agent asks these once
        self.procedures = list(procedures)
        self.calls = []
        self.prompts = []

    def run(self, task):
        repo = Path(self.repo_of(task))
        app = task["description"].split(":", 1)[0]
        kind = task["subagent_type"]
        self.calls.append((kind, task["task"]))
        self.prompts.append((kind, task["prompt"]))
        getattr(self, kind.replace("-", "_"))(repo, app, task["prompt"])

    @staticmethod
    def repo_of(task):
        return next(l.split(": ", 1)[1] for l in task["prompt"].splitlines() if l.startswith("Repo root: "))

    def app_documenter(self, repo, app, prompt):
        if "Mode: app" not in prompt and "Mode: update" not in prompt:
            return
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, encoding="utf-8").stdout.strip()
        sub = "> generated at `%s` on `main`, 2026-11-25, run by Jane Doe" % sha[:7]

        def doc(title, ids):
            out = ["# %s: %s" % (app, title), ""]
            for sid in ids:
                out += ['<!-- docgen:section id="%s" -->' % sid, "## %s" % sid, sub, "", "Teks tentang %s." % sid, ""]
                if sid == "app-flow":
                    out += ['<!-- docgen:flow id="create" -->', ""]
            return "\n".join(out) + "\n"
        dev_ids = ["overview", "app-flow", "glossary"]
        op_ids = ["setup", "app-flow", "owners", "glossary"]
        (repo / "docs" / app).mkdir(parents=True, exist_ok=True)
        (repo / "docs" / app / "dev-guide.md").write_text(doc("Dev Guide", dev_ids), encoding="utf-8")
        (repo / "docs" / app / "operator-guide.md").write_text(doc("User Guide", op_ids), encoding="utf-8")
        sections = {"%s:%s" % (k, s): {"sha": sha, "files": ["handler.go"], "status": "active"} for k, ids in (("dev", dev_ids), ("op", op_ids)) for s in ids}
        flows = [{"id": "create", "label": "POST /pay", "effects": ["money"], "group": "core", "entry": "handler.go:3"}]
        flows += [{"id": "iso-%02d" % n, "label": "0200/0110%02d" % n, "effects": ["external"] if n < 10 else [], "group": "core" if n < 6 else "batch",
                   "entry": "handler.go:%d" % (3 + n)} for n in range(1, self.flows)]
        if self.questions:
            ask = repo / prompt.split("Questions for the dev: ", 1)[1].splitlines()[0]
            ask.parent.mkdir(parents=True, exist_ok=True)
            ask.write_text(json.dumps({"questions": [{"question": q} for q in self.questions]}), encoding="utf-8")
            self.questions = []
        state = {"app_id": app, "root": ".", "template_version": pipeline.dt.TEMPLATE_VERSION, "flows": flows,
            "docs": {"dev": "docs/%s/dev-guide.md" % app, "operator": "docs/%s/operator-guide.md" % app}, "sections": sections}
        (repo / "docs/.docgen/apps").mkdir(parents=True, exist_ok=True)
        (repo / ("docs/.docgen/apps/%s.json" % app)).write_text(json.dumps(state), encoding="utf-8")
        (repo / "docs/.docgen/facts").mkdir(parents=True, exist_ok=True)
        if not (repo / ("docs/.docgen/facts/%s.json" % app)).exists():
            (repo / ("docs/.docgen/facts/%s.json" % app)).write_text("{}", encoding="utf-8")

    def flow_documenter(self, repo, app, prompt):
        brief = json.loads((repo / prompt.split("Brief: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, encoding="utf-8").stdout.strip()
        for f in brief["flows"]:
            frag = repo / f["fragment_dir"]
            frag.mkdir(parents=True, exist_ok=True)
            flow_id = f["flow"]["id"]
            for kind in ("dev", "op"):
                (frag / ("%s.md" % kind)).write_text('<!-- docgen:section id="app-flow/%s" -->\n### %s %s\n\nLangkah 30 detik.\n' % (flow_id, f["numbers"][kind], flow_id), encoding="utf-8")
            (frag / "state.json").write_text(json.dumps({"sections": {"dev:app-flow/%s" % flow_id: {"sha": sha, "files": ["handler.go"]},
                                                                      "op:app-flow/%s" % flow_id: {"sha": sha, "files": ["handler.go"]}}}), encoding="utf-8")

    def data_documenter(self, repo, app, prompt):
        if "Mode: tables" in prompt:
            out = repo / prompt.split("Write the table list to: ", 1)[1].splitlines()[0]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({"tables": [{"name": "PRODUCT", "role": "master", "why": "read, never written"},
                                                  {"name": "TRX_LOG", "role": "transaction"}],
                                       "procedures": [{"name": p, "called_at": "handler.go:5"} for p in self.procedures]}), encoding="utf-8")
            return
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, encoding="utf-8").stdout.strip()
        folder = repo / prompt.split("Write to: ", 1)[1].split(" (", 1)[0]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "data.json").write_text(json.dumps({"dialect": "postgres", "tables": [{
            "name": "PRODUCT", "role": "master", "columns": [{"name": "CODE", "type": "text", "key": True}],
            "samples": [{"CODE": "4111111111111111"}], "ops": {}}]}), encoding="utf-8")
        (folder / "state.json").write_text(json.dumps({"sections": {"op:data-guide": {
            "sha": sha, "branch": "main", "date": "2026-12-15", "run_by": "Jane Doe", "files": ["handler.go"]}}}), encoding="utf-8")

    def goldfish_reviewer(self, repo, app, prompt):
        out = repo / prompt.split("Write findings to: ", 1)[1].splitlines()[0]
        out.write_text(json.dumps({"findings": [{"severity": "low", "target": "doc", "section": "overview"}]}), encoding="utf-8")

    section_reviewer = goldfish_reviewer

    def change_checker(self, repo, app, prompt):
        """Every change matters."""
        plan = json.loads((repo / prompt.split("Changes and sections: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        results = [{"section": s["section"], "changed": True, "reason": "a new check"} for s in plan["sections"]]
        (repo / prompt.split("Write results to: ", 1)[1].splitlines()[0]).write_text(json.dumps({"results": results}), encoding="utf-8")

    def doc_fixer(self, repo, app, prompt):
        pass

    def operator_humanizer(self, repo, app, prompt):
        if self.humanizer_breaks_facts and "Facts to restore" not in prompt:
            guide = repo / "docs" / app / "operator-guide.md"
            guide.write_text(guide.read_text(encoding="utf-8").replace("30 detik", "45 detik"), encoding="utf-8")
        elif "Facts to restore" in prompt:
            guide = repo / "docs" / app / "operator-guide.md"
            guide.write_text(guide.read_text(encoding="utf-8").replace("45 detik", "30 detik"), encoding="utf-8")


def drive(root, action, agents, stop_after=None, answers=None, asked=None):
    """Play the orchestrator: launch, 'finish' agents, report them done, until done/stop. With `answers`
    ([(question id prefix, value)], first match wins) questions are answered; without, one fails the test."""
    launched = 0
    while action["action"] in ("agents", "wait", "classify", "ask"):
        if action["action"] == "classify":
            chosen = {r["repo"]: [{"path": c["path"], "id": c["suggested_id"], "kind": "backend"} for c in r["candidates"]] for r in action["repos"]}
            action = pipe(root, "apps", "--json", json.dumps(chosen))
            continue
        if action["action"] == "ask":
            if answers is None:
                raise AssertionError("unexpected question: %s" % action)
            pairs = []
            for q in action["questions"]:
                value = next((v for prefix, v in answers if q["id"].startswith(prefix)), None)
                if value is None:
                    raise AssertionError("no answer for %s" % q["id"])
                pairs.append("%s=%s" % (q["id"], value))
                if asked is not None:
                    asked.append(q["id"])
            action = pipe(root, "answer", *pairs)
            continue
        if action["action"] == "wait":
            raise AssertionError("waiting with nothing to report: %s" % action)
        for task in action["launch"]:
            launched += 1
            if stop_after is not None and launched > stop_after:
                return action
            agents.run(task)
        action = pipe(root, "done", *sum((["--task", t["task"]] for t in action["launch"]), []))
    return action


class WholeRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="docgen-pipe-"))
        repo = service_repo()
        self.root = self.tmp / "shop"
        shutil.move(str(repo.path), self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def state(self):
        return json.loads((self.root / "docs/.docgen/state.json").read_text(encoding="utf-8"))

    def test_fresh_run_goes_through_every_step(self):
        agents = FakeAgents()
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual([k for k, _ in agents.calls], ["app-documenter", "flow-documenter", "goldfish-reviewer", "section-reviewer", "doc-fixer",
                                                       "data-documenter", "data-documenter", "goldfish-reviewer", "doc-fixer", "operator-humanizer"])
        app = self.state()["apps"]["shop"]
        self.assertEqual(app["stage"], "done")
        self.assertNotIn("job", app)
        guide = (self.root / "docs/shop/operator-guide.md").read_text(encoding="utf-8")
        self.assertIn("app-flow/create", guide, "assembled")
        self.assertIn('id="data-guide"', guide, "the data chunk ran")
        self.assertIn("411111******1111", (self.root / "docs/.docgen/facts/shop.json").read_text(encoding="utf-8"), "sample card numbers are masked")
        self.assertIn("shop  ✅ fresh", action["say"])
        self.assertIn("/app-docs:sync", action["say"])
        self.assertIn(".work/", (self.root / "docs/.docgen/.gitignore").read_text(encoding="utf-8"))
        # nothing changed since: a second run has nothing to do
        again = pipe(self.root, "start", "--unattended")
        self.assertEqual(again["action"], "done")
        self.assertNotIn("/app-docs:sync", again["say"])

    def test_code_change_runs_an_update_scoped_to_changed_sections(self):
        agents = FakeAgents()
        self.assertEqual(drive(self.root, pipe(self.root, "start", "--unattended"), agents)["action"], "done")
        git = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], check=True, capture_output=True)
        git("add", "-A")
        git("commit", "-q", "-m", "docs")
        (self.root / "handler.go").write_text(HANDLER + "\nfunc Extra() {}\n", encoding="utf-8")
        git("commit", "-q", "-am", "code")
        agents = FakeAgents()
        prompts = []
        original = agents.run
        agents.run = lambda task: (prompts.append(task["prompt"]), original(task))
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual([k for k, _ in agents.calls][:3], ["change-checker", "app-documenter", "flow-documenter"])
        self.assertIn("Mode: update", prompts[1])
        self.assertIn('"stale_sections"', prompts[1])
        plan = next(p for p in prompts if "Sections to review" in p).split("diagram specs: ", 1)[1].splitlines()[0]
        self.assertEqual([s["section"] for s in json.loads((self.root / plan).read_text(encoding="utf-8"))["sections"]], ["op:data-guide"], "only what changed")
        self.assertIn("shop  ✅ update", action["say"])

    def test_prompts_carry_the_reading_list_for_their_mode(self):
        action = pipe(self.root, "start", "--unattended")
        if action["action"] == "classify":
            action = pipe(self.root, "apps", "--json", json.dumps({str(self.root): [{"path": ".", "id": "shop", "kind": "backend"}]}))
        prompt = action["launch"][0]["prompt"]
        self.assertIn("Mode: app", prompt)
        self.assertIn("diagrams-style.md", prompt, "Mermaid mode reads the style rules")
        self.assertNotIn("diagrams-spec.md", prompt)
        self.assertNotIn("state-machines.md", prompt, "FSM is off")

    def test_humanizer_gets_one_retry_when_it_changes_a_fact(self):
        agents = FakeAgents(humanizer_breaks_facts=True)
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual([k for k, _ in agents.calls].count("operator-humanizer"), 2)
        self.assertIn("30 detik", (self.root / "docs/shop/operator-guide.md").read_text(encoding="utf-8"))

    def test_interrupted_flow_agent_is_recovered_from_its_fragment(self):
        agents = FakeAgents()
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents, stop_after=1)
        self.assertEqual(action["launch"][0]["subagent_type"], "flow-documenter")
        agents.run(action["launch"][0])            # it finished, but the session ended before `done`
        resumed = pipe(self.root, "start", "--unattended")
        self.assertEqual(resumed["launch"][0]["subagent_type"], "goldfish-reviewer", "the flow isn't redone")
        self.assertEqual(drive(self.root, resumed, agents)["action"], "done")

    def test_a_failed_agent_fails_its_app_and_the_next_run_retries_the_step(self):
        action = pipe(self.root, "start", "--unattended")
        action = drive(self.root, action, FakeAgents(), stop_after=0)
        task = action["launch"][0]["task"]
        out = pipe(self.root, "done", "--failed", task, "--error", "context limit")
        self.assertEqual(out["action"], "done")
        self.assertIn("failed at app: context limit", out["say"])
        retry = pipe(self.root, "start", "--unattended")
        self.assertEqual(retry["launch"][0]["subagent_type"], "app-documenter")
        self.assertEqual(drive(self.root, retry, FakeAgents())["action"], "done")
        self.assertEqual(self.state()["apps"]["shop"]["stage"], "done")

    def test_a_review_without_findings_file_fails_the_app(self):
        agents = FakeAgents()
        agents.goldfish_reviewer = lambda *a: None
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertIn("failed at review", action["say"])

    def test_questions_are_asked_once_for_the_whole_run(self):
        (self.root / "handler.go").write_text(HANDLER + "\n// wip\n", encoding="utf-8")
        action = pipe(self.root, "start")
        if action["action"] == "classify":
            action = pipe(self.root, "apps", "--json", json.dumps({str(self.root): [{"path": ".", "id": "shop", "kind": "backend"}]}))
        self.assertEqual(action["action"], "ask")
        self.assertEqual([q["id"] for q in action["questions"]], ["dirty"])
        self.assertEqual(pipe(self.root, "answer", "dirty=commit-first")["action"], "stop")

    def test_legacy_mid_run_apps_are_refused_until_confirmed(self):
        self.root.joinpath("docs/.docgen").mkdir(parents=True)
        self.root.joinpath("docs/.docgen/state.json").write_text(json.dumps({"template_version": 4, "humanizer_version": pipeline.dt.HUMANIZER_VERSION, "diagram_version": pipeline.dt.DIAGRAM_VERSION,
                                                                                "story_version": pipeline.dt.STORY_VERSION, "apps": {"shop": {"root": ".", "stage": "drafted"}}, "docmost": {}}), encoding="utf-8")
        action = pipe(self.root, "start")
        self.assertEqual(action["action"], "ask")
        self.assertIn("legacy", [q["id"] for q in action["questions"]])
        self.assertEqual(pipe(self.root, "answer", "legacy=stop")["action"], "stop")
        action = pipe(self.root, "answer", "legacy=start-fresh")
        self.assertEqual(action["action"], "agents")
        self.assertEqual(action["launch"][0]["subagent_type"], "app-documenter")


class WithTheDev(unittest.TestCase):
    """Runs where the dev answers: the flow pick, chunks with a review stop each, agents' questions, the data tables."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="docgen-pipe-dev-"))
        repo = service_repo()
        self.root = self.tmp / "shop"
        shutil.move(str(repo.path), self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def app_state(self):
        return json.loads((self.root / "docs/.docgen/apps/shop.json").read_text(encoding="utf-8"))

    def test_pick_by_pattern_chunks_and_review_notes(self):
        agents = FakeAgents(flows=12, procedures=["PKG_PRODUCT.SYNC"])
        asked = []
        answers = [("pick:", "0200/*"), ("remember:", "yes"), ("chunks:", "chunks"),
                   ("review:shop/shop/fresh/review-core", "Step 2 of 0200/011001 is in the wrong order"),
                   ("review:", "approve"), ("tables:", "use"), ("proc:", "continue")]
        action = drive(self.root, pipe(self.root, "start"), agents, answers=answers, asked=asked)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual([q.split(":", 1)[0] for q in asked],
                         ["pick", "remember", "chunks", "review", "review", "tables", "proc", "review"])
        flows = {f["id"]: f["level"] for f in self.app_state()["flows"]}
        self.assertEqual(flows.pop("create"), "short", "POST /pay doesn't match 0200/*")
        self.assertEqual(set(flows.values()), {"full"})
        saved = json.loads((self.root / "docs/.docgen/state.json").read_text(encoding="utf-8"))["apps"]["shop"]["flow_pick"]
        self.assertEqual((saved["rule"], len(saved["known"])), ("0200/*", 12))
        kinds = [k for k, _ in agents.calls]
        self.assertEqual(kinds.count("flow-documenter"), 2, "one chunk per flow group")
        self.assertEqual(kinds.count("goldfish-reviewer"), 3, "Opus per chunk, the data chunk included")
        devfix = [p for k, p in agents.prompts if k == "doc-fixer" and "Dev review:" in p]
        self.assertEqual(len(devfix), 1, "the notes are applied before the next chunk")
        self.assertLess(agents.prompts.index(("doc-fixer", devfix[0])),
                        [i for i, (k, _) in enumerate(agents.prompts) if k == "flow-documenter"][1])
        write = next(p for k, p in agents.prompts if k == "data-documenter" and "Mode: write" in p)
        self.assertIn("Tables (confirmed by the dev): PRODUCT", write)
        self.assertIn("Procedures without a source: PKG_PRODUCT.SYNC", write)
        self.assertIn("Your review: core: notes applied; batch: approved; data: approved", action["say"])

        # later run: the saved choice stands, and only the new flow is asked about
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs")
        (self.root / "handler.go").write_text(HANDLER + "\nfunc Extra() {}\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "code")
        agents.flows = 13
        asked = []
        action = drive(self.root, pipe(self.root, "start"), agents, answers=[("new:", "none"), ("chunks:", "all"), ("tables:", "use"), ("proc:", "continue"), ("review:", "approve")], asked=asked)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual(asked[0].split(":", 1)[0], "new")
        self.assertNotIn("pick", [q.split(":", 1)[0] for q in asked])
        self.assertEqual({f["id"]: f["level"] for f in self.app_state()["flows"]}["iso-12"], "list")

    def test_an_answered_question_sends_the_app_agent_back_once(self):
        agents = FakeAgents(questions=["Routing for 0200 is read from a table: can you give an export of it?"])
        action = drive(self.root, pipe(self.root, "start"), agents,
                       answers=[("q:", "Export is in docs/routing.csv"), ("tables:", "none"), ("review:", "approve")])
        self.assertEqual(action["action"], "done", action)
        app_runs = [p for k, p in agents.prompts if k == "app-documenter"]
        self.assertEqual(len(app_runs), 2)
        self.assertIn("Dev answers:", app_runs[1])
        saved = json.loads((self.root / "docs/.docgen/answers/shop.json").read_text(encoding="utf-8"))["answers"]
        self.assertEqual(saved[0]["answer"], "Export is in docs/routing.csv")
        self.assertIn("docs/.docgen/answers/shop.json", app_runs[1], "later agents are pointed at the answers")
        self.assertNotIn("data-documenter", [k for k, p in agents.prompts if "Mode: write" in p], "no tables: no writer")
        self.assertIn("Tidak ada tabel master atau config", (self.root / "docs/shop/operator-guide.md").read_text(encoding="utf-8"))

    def test_a_documented_app_gets_the_data_section_without_an_upgrade_question(self):
        self.assertEqual(drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())["action"], "done")
        app_file = self.root / "docs/.docgen/apps/shop.json"
        app = self.app_state()
        app["template_version"] = 4
        app["sections"].pop("op:data-guide")
        app_file.write_text(json.dumps(app), encoding="utf-8")
        state_file = self.root / "docs/.docgen/state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        state["template_version"] = 4
        state_file.write_text(json.dumps(state), encoding="utf-8")
        action = pipe(self.root, "start")
        self.assertEqual(action["action"], "agents", action)
        self.assertIn("Mode: tables", action["launch"][0]["prompt"])
        action = drive(self.root, action, FakeAgents(), answers=[("tables:", "use"), ("review:", "approve")])
        self.assertEqual(action["action"], "done", action)
        self.assertEqual(self.app_state()["template_version"], 5)
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["template_version"], 5)


class Workspace(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="docgen-pipe-ws-"))
        self.made = []
        for name, where in (("db-service", "db-service"), ("wallet", "group/wallet"), ("shop", "shop")):
            repo = service_repo(name)
            target = self.root / where
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(repo.path), target)
        (self.root / "shop/.env.example").write_text("WALLET_URL=http://wallet:8080\n", encoding="utf-8")
        (self.root / "group/wallet/.env.example").write_text("DB_SERVICE_URL=http://db-service\n", encoding="utf-8")
        (self.root / "db-service/.env.example").write_text("DB_DSN=postgres://u:p@localhost/wallet\n", encoding="utf-8")   # a database, not a call
        nested = self.root / "shop/third_party/lib"
        nested.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(nested)], check=True)
        vendored = self.root / "vendor/somelib"
        vendored.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(vendored)], check=True)
        deep = self.root / "a/b/too-deep"
        deep.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(deep)], check=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_discovery_two_levels_skips_vendor_and_nested(self):
        kind, repos = pipeline.discover(self.root)
        self.assertEqual(kind, "workspace")
        self.assertEqual(sorted(p.relative_to(self.root).as_posix() for p in repos), ["db-service", "group/wallet", "shop"])
        kind, repos = pipeline.discover(self.root / "shop")
        self.assertEqual((kind, repos), ("repo", [(self.root / "shop").resolve()]), "inside a repo it's a single-repo run")

    def test_callees_first_and_one_run_for_all_repos(self):
        agents = FakeAgents()
        action = pipe(self.root, "start", "--unattended", "--max-apps", "2")
        workspace = json.loads((self.root / ".app-docs-workspace.json").read_text(encoding="utf-8"))
        self.assertEqual([r["path"] for r in workspace["repos"]], ["db-service", "group/wallet", "shop"])
        self.assertEqual(workspace["calls"], {"shop": ["wallet"], "wallet": ["db-service"], "db-service": []})
        action = drive(self.root, action, agents)
        self.assertEqual(action["action"], "done", action)
        self.assertIn("Not started (--max-apps): shop", action["say"])
        first_app_prompt = next(t for k, t in agents.calls if k == "app-documenter")
        self.assertTrue(first_app_prompt.startswith("db-service/"), first_app_prompt)
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done")
        shop_state = json.loads((self.root / "shop/docs/.docgen/state.json").read_text(encoding="utf-8"))
        self.assertEqual(shop_state["apps"]["shop"]["stage"], "done")

    def test_a_workspace_run_builds_one_data_guide(self):
        action = drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())
        self.assertEqual(action["action"], "done", action)
        guide = (self.root / "data-guide.md").read_text(encoding="utf-8")
        self.assertEqual(guide.count("## `PRODUCT`"), 1, "one entry for a table three services use")
        for service in ("db-service", "wallet", "shop"):
            self.assertIn("Setelah diubah (`%s`)" % service, guide)
        self.assertIn("Data Guide for the whole workspace", action["say"])
        shop_guide = (self.root / "shop/docs/shop/operator-guide.md").read_text(encoding="utf-8")
        self.assertIn("**Data Guide**", shop_guide, "a service's own section points at the shared page")

    def test_other_repos_are_given_as_gitlab_links(self):
        action = pipe(self.root, "start", "--unattended")
        chosen = {r["repo"]: [{"path": c["path"], "id": c["suggested_id"], "kind": "backend"} for c in r["candidates"]] for r in action["repos"]}
        action = pipe(self.root, "apps", "--json", json.dumps(chosen))
        prompt = action["launch"][0]["prompt"]
        self.assertIn("wallet/wallet (another repo): Dev Guide https://gitlab.example.com/team/wallet/-/blob/HEAD/docs/wallet/dev-guide.md", prompt)


if __name__ == "__main__":
    unittest.main()
