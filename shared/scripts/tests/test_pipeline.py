"""pipeline.py: a whole run with fake agents, resume after an interruption, failures, budgets and workspaces."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paged import COMPUTER, flow_page, read_page, start_page, write_json, write_pages  # noqa: E402
from test_docs_tool import HANDLER, Repo  # noqa: E402
import pipeline  # noqa: E402

PIPELINE = Path(__file__).resolve().parents[1] / "pipeline.py"


def pipe(root, *args):
    proc = subprocess.run([sys.executable, str(PIPELINE), *args, "--root", str(root)], capture_output=True, encoding="utf-8",
                          env=COMPUTER)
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
        """Writes only what the real agent writes: guides without subtitles, and a state file with flows and extra files."""
        state_file = repo / ("docs/.docgen/apps/%s.json" % app)
        if self.questions:
            ask = repo / prompt.split("Questions for the dev: ", 1)[1].splitlines()[0]
            ask.parent.mkdir(parents=True, exist_ok=True)
            ask.write_text(json.dumps({"questions": [{"question": q} for q in self.questions]}), encoding="utf-8")
            self.questions = []
        flows = [{"id": "create", "label": "POST /pay", "effects": ["money"], "group": "core", "entry": "handler.go:3"}]
        flows += [{"id": "iso-%02d" % n, "label": "0200/0110%02d" % n, "effects": ["external"] if n < 10 else [], "group": "core" if n < 6 else "batch",
                   "entry": "handler.go:%d" % (3 + n)} for n in range(1, self.flows)]
        page = lambda guide: start_page(guide, app, "It starts in `cmd/main.go:3`." if guide == "dev" else "Aplikasi ini menerima pembayaran dari loket.")
        if "Mode: update" in prompt and state_file.exists():
            state = json.loads(state_file.read_text(encoding="utf-8"))
            known = {f["id"] for f in state["flows"]}
            state["flows"] += [f for f in flows if f["id"] not in known]
            write_json(state_file, state)
            if "Start page: missing" in prompt:
                write_pages(repo, app, {"index": page("user")}, {"index": page("dev")})
            return
        write_pages(repo, app, {"index": page("user")}, {"index": page("dev")})
        write_json(state_file, {"flows": flows, "sections": {"op:index": {"files": ["handler.go"]}}})
        facts = repo / ("docs/.docgen/facts/%s.json" % app)
        if not facts.exists():
            write_json(facts, {})

    def page_writer(self, repo, app, prompt):
        brief = json.loads((repo / prompt.split("Brief: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        for f in brief["flows"]:
            flow_id, frag = f["flow"]["id"], repo / f["fragment_dir"]
            user, dev = "Data diperiksa dalam 30 detik oleh aplikasi.", "The body is checked in 30 seconds (`handler.go:3-9`)."
            write_pages(repo, app, {flow_id: flow_page(flow_id, user)}, {flow_id: flow_page(flow_id, dev)})
            write_json(frag / "state.json", {"files": []})

    def data_documenter(self, repo, app, prompt):
        if "Mode: tables" in prompt:
            out = repo / prompt.split("Write the table list to: ", 1)[1].splitlines()[0]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({"tables": [{"name": "PRODUCT", "role": "master", "why": "read, never written"},
                                                  {"name": "TRX_LOG", "role": "transaction"}],
                                       "procedures": [{"name": p, "called_at": "handler.go:5"} for p in self.procedures]}), encoding="utf-8")
            return
        folder = repo / prompt.split("Write to: ", 1)[1].split(" (", 1)[0]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "data.json").write_text(json.dumps({"dialect": "postgres", "tables": [{
            "name": "PRODUCT", "role": "master", "columns": [{"name": "CODE", "type": "text", "key": True}],
            "samples": [{"CODE": "4111111111111111"}], "ops": {}}]}), encoding="utf-8")
        (folder / "state.json").write_text(json.dumps({"files": ["handler.go"]}), encoding="utf-8")

    def goldfish_reviewer(self, repo, app, prompt):
        out = repo / prompt.split("Write findings to: ", 1)[1].splitlines()[0]
        out.write_text(json.dumps({"findings": [{"severity": "low", "target": "doc", "section": "index"}]}), encoding="utf-8")

    section_reviewer = goldfish_reviewer

    def change_checker(self, repo, app, prompt):
        """Every change matters."""
        plan = json.loads((repo / prompt.split("Changes and sections: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        results = [{"section": s["section"], "changed": True, "reason": "a new check"} for s in plan["sections"]]
        (repo / prompt.split("Write results to: ", 1)[1].splitlines()[0]).write_text(json.dumps({"results": results}), encoding="utf-8")

    def doc_fixer(self, repo, app, prompt):
        for path in (repo / "docs" / app / "pages").glob("*/*.md"):
            path.write_text(path.read_text(encoding="utf-8").replace("BROKEN", "checked"), encoding="utf-8")

    def operator_humanizer(self, repo, app, prompt):
        change = ("45 detik", "30 detik") if "Facts to restore" in prompt else ("30 detik", "45 detik") if self.humanizer_breaks_facts else ("", "")
        for path in (repo / "docs" / app / "pages/user").glob("*.md"):
            path.write_text(path.read_text(encoding="utf-8").replace(*change), encoding="utf-8")


def drive(root, action, agents, stop_after=None, answers=None, asked=None):
    """Play the orchestrator: launch, 'finish' agents, report them done, until done/stop. With `answers`
    ([(question id prefix, value)], first match wins) questions are answered; without, one fails the test. The way to
    production is left for later, unless `answers` has it."""
    launched = 0
    while action["action"] in ("agents", "wait", "classify", "ask"):
        if action["action"] == "classify":
            chosen = {r["repo"]: [{"path": c["path"], "id": c["suggested_id"], "kind": "backend"} for c in r["candidates"]] for r in action["repos"]}
            action = pipe(root, "apps", "--json", json.dumps(chosen))
            continue
        if action["action"] == "ask":
            if answers is None and not all(q["id"].startswith("deploy:") for q in action["questions"]):
                raise AssertionError("unexpected question: %s" % action)
            pairs = []
            for q in action["questions"]:
                value = next((v for prefix, v in [*(answers or []), ("deploy:", "later")] if q["id"].startswith(prefix)), None)
                if value is None:
                    raise AssertionError("no answer for %s" % q["id"])
                pairs.append("%s=%s" % (q["id"], value))
                if asked is not None and (value, q["id"][:7]) != ("later", "deploy:"):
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
        self.assertEqual([k for k, _ in agents.calls], ["app-documenter", "page-writer", "goldfish-reviewer", "section-reviewer", "doc-fixer",
                                                       "data-documenter", "data-documenter", "goldfish-reviewer", "doc-fixer", "operator-humanizer"])
        app = self.state()["apps"]["shop"]
        self.assertEqual(app["stage"], "done")
        self.assertNotIn("job", app)
        built = self.root / "docs/.docgen/.work/pages/shop/user"
        self.assertEqual(sorted(p.name for p in built.glob("*")), ["create.html", "data-product.html", "data.html", "index.html"], "the data chunk ran too")
        self.assertIn("  Open: %s" % (built / "index.html").resolve().as_posix(), action["say"])
        self.assertIn("411111******1111", (self.root / "docs/.docgen/facts/shop.json").read_text(encoding="utf-8"), "sample card numbers are masked")
        self.assertIn("shop  ✅ fresh", action["say"])
        self.assertIn(".work/", (self.root / "docs/.docgen/.gitignore").read_text(encoding="utf-8"))
        # nothing changed since: a second run has nothing to do
        again = pipe(self.root, "start", "--unattended")
        self.assertEqual(again["action"], "done")
        self.assertNotIn("shop  ✅", again["say"])

    def test_code_change_runs_an_update_scoped_to_changed_sections(self):
        agents = FakeAgents()
        self.assertEqual(drive(self.root, pipe(self.root, "start", "--unattended"), agents)["action"], "done")
        git = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], check=True, capture_output=True)
        git("add", "-A")
        git("commit", "-q", "-m", "docs")
        (self.root / "handler.go").write_text(HANDLER.replace("payment created", "payment stored"), encoding="utf-8")
        git("commit", "-q", "-am", "code")
        agents = FakeAgents()
        prompts = []
        original = agents.run
        agents.run = lambda task: (prompts.append(task["prompt"]), original(task))
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual([k for k, _ in agents.calls][:3], ["change-checker", "app-documenter", "page-writer"])
        self.assertIn("Mode: update", prompts[1])
        self.assertIn('"stale_sections"', prompts[1])
        plan = next(p for p in prompts if "Sections to review" in p).split("and its code: ", 1)[1].splitlines()[0]
        self.assertEqual([s["section"] for s in json.loads((self.root / plan).read_text(encoding="utf-8"))["sections"]], ["op:data-guide"], "only what changed")
        self.assertIn("shop  ✅ update", action["say"])

    def test_prompts_carry_the_reading_list_for_their_mode(self):
        action = pipe(self.root, "start", "--unattended")
        if action["action"] == "classify":
            action = pipe(self.root, "apps", "--json", json.dumps({str(self.root): [{"path": ".", "id": "shop", "kind": "backend"}]}))
        prompt = action["launch"][0]["prompt"]
        self.assertIn("Mode: app", prompt)
        self.assertIn("page-examples/dev/index.archify.md", prompt)
        self.assertNotIn("state-machines.md", prompt, "FSM is off")

    def test_what_stops_the_build_is_corrected_once(self):
        agents = FakeAgents()
        written = agents.page_writer
        agents.page_writer = lambda repo, app, prompt: (written(repo, app, prompt), write_pages(repo, app, {}, {"create": flow_page("create", "BROKEN (`handler.go:3`)")}))
        fixed, agents.doc_fixer = agents.doc_fixer, lambda repo, app, prompt: fixed(repo, app, prompt) if "Build problems: " in prompt else None
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        problems = next(p for k, p in agents.prompts if "Build problems: " in p).split("Build problems: ", 1)[1].splitlines()[0]
        self.assertEqual([(p["doc"], p["message"]) for p in json.loads((self.root / problems).read_text(encoding="utf-8"))["problems"]], [("dev/create", "line 1: BROKEN")])
        self.assertNotIn("page: ", action["say"])
        self.assertIn("pages/shop/dev/index.html", action["say"])

    def test_a_page_that_stays_wrong_is_in_the_report(self):
        agents = FakeAgents()
        written, agents.doc_fixer = agents.page_writer, lambda *a: None
        agents.page_writer = lambda repo, app, prompt: (written(repo, app, prompt), write_pages(repo, app, {}, {"create": flow_page("create", "BROKEN (`handler.go:3`)")}))
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(sum("Build problems: " in p for _, p in agents.prompts), 1)
        self.assertIn("page: dev/create: line 1: BROKEN", action["say"])
        self.assertIn("/app-docs:build shop", action["say"])
        self.assertNotIn("pages/shop/dev/index.html", action["say"])

    def test_humanizer_gets_one_retry_when_it_changes_a_fact(self):
        agents = FakeAgents(humanizer_breaks_facts=True)
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents)
        self.assertEqual(action["action"], "done", action)
        self.assertEqual([k for k, _ in agents.calls].count("operator-humanizer"), 2)
        self.assertIn("30 detik", read_page(self.root, "shop", "user", "create"))

    def test_interrupted_flow_agent_is_recovered_from_its_fragment(self):
        agents = FakeAgents()
        action = drive(self.root, pipe(self.root, "start", "--unattended"), agents, stop_after=1)
        self.assertEqual(action["launch"][0]["subagent_type"], "page-writer")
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
        self.root.joinpath("docs/.docgen/state.json").write_text(json.dumps({"template_version": 4, "apps": {"shop": {"root": ".", "stage": "drafted"}}}), encoding="utf-8")
        action = pipe(self.root, "start")
        self.assertEqual(action["action"], "ask")
        self.assertIn("legacy", [q["id"] for q in action["questions"]])
        self.assertEqual(pipe(self.root, "answer", "legacy=stop")["action"], "stop")
        action = pipe(self.root, "answer", "legacy=start-fresh")
        action = pipe(self.root, "answer", "%s=later" % action["questions"][0]["id"])       # the deployment
        self.assertEqual(action["action"], "agents")
        self.assertEqual(action["launch"][0]["subagent_type"], "app-documenter")


class ShopRepo(unittest.TestCase):
    """The fixture for runs in one repo with one app, `shop`."""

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


class WithTheDev(ShopRepo):
    """Runs where the dev answers: the flow pick, chunks with a review stop each, agents' questions, the data tables."""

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
        self.assertEqual(kinds.count("page-writer"), 2, "one chunk per flow group")
        self.assertEqual(kinds.count("goldfish-reviewer"), 3, "Opus per chunk, the data chunk included")
        devfix = [p for k, p in agents.prompts if k == "doc-fixer" and "Dev review:" in p]
        self.assertEqual(len(devfix), 1, "the notes are applied before the next chunk")
        self.assertLess(agents.prompts.index(("doc-fixer", devfix[0])),
                        [i for i, (k, _) in enumerate(agents.prompts) if k == "page-writer"][1])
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
        self.assertEqual({f["id"]: f["level"] for f in self.app_state()["flows"]}["iso-12"], "short")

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
        self.assertFalse((self.root / "docs/.docgen/.work/pages/shop/user/data.html").exists())


class DeploymentAnswers(ShopRepo):
    def answer(self, *answers):
        self.agents, self.asked = FakeAgents(), []
        action = drive(self.root, pipe(self.root, "start"), self.agents, answers=[*answers, ("tables:", "none"), ("review:", "approve"), ("dirty", "continue")], asked=self.asked)
        self.assertEqual("done", action["action"], action)
        return action["say"]

    def saved(self):
        return json.loads((self.root / "docs/.docgen/deployment/shop.json").read_text(encoding="utf-8"))

    def test_the_dev_is_asked_before_the_first_agent_and_only_once(self):
        first = pipe(self.root, "start")
        first = pipe(self.root, "apps", "--json", json.dumps({r["repo"]: [{"path": c["path"], "id": c["suggested_id"], "kind": "backend"} for c in r["candidates"]] for r in first["repos"]}))
        self.assertEqual(["Deployment"], [q["header"] for q in first["questions"]])
        steps = self.tmp / "steps.txt"
        steps.write_text("Stop\n$ systemctl stop 'shop' && echo $HOME\n", encoding="utf-8")
        said = self.answer(("deploy:", "now"), ("deploy-method:", "copy"), ("deploy-steps:", "@%s" % steps), ("deploy-rollback:", "$ ssh 10.1.2.3"), ("deploy-", "unknown"))
        self.assertEqual(["Stop", "$ systemctl stop 'shop' && echo $HOME"], self.saved()["steps"])
        self.assertIn("(rollback) wasn't saved, because it has the address 10.1.2.3", said)
        self.assertIn("don't have all deployment answers: release, backup, checks, rollback", said)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs")
        (self.root / "handler.go").write_text(HANDLER + "\nfunc Extra() {}\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "code")
        self.answer()
        self.assertEqual([], [q for q in self.asked if q.startswith("deploy")])

    def test_a_file_to_fill_in(self):
        self.assertIn("fill in docs/.docgen/deployment/shop.json", self.answer(("deploy:", "file")))
        self.assertEqual(["method", "release", "backup", "steps", "checks", "rollback"], list(self.saved()))

    def test_later_makes_no_file(self):
        self.assertIn("don't have all deployment answers", self.answer(("deploy:", "later")))
        self.assertFalse((self.root / "docs/.docgen/deployment").exists())

    def test_an_app_that_is_not_deployed_has_no_gap(self):
        self.assertNotIn("don't have all deployment answers", self.answer(("deploy:", "none")))
        self.assertEqual({"method": "none"}, self.saved())


class TableDefinitions(ShopRepo):
    """The dev gives the structure of the tables that the repo doesn't define."""

    class Agents(FakeAgents):
        def app_documenter(self, repo, app, prompt):
            super().app_documenter(repo, app, prompt)
            write_json(repo / "docs/.docgen/facts/shop.json", {"erd": {"tables": [{"name": "PAYMENT"}]}, "storage": [{"name": "Handler", "kind": "database"}]})

    def answer(self, reply, agents=None):
        self.asked = []
        action = drive(self.root, pipe(self.root, "start"), agents or self.Agents(), asked=self.asked,
                       answers=[("ddl:", reply), ("tables:", "none"), ("restart:", "now"), ("restart", "now"), ("dirty", "continue"), ("review:", "approve")])
        self.assertEqual(action["action"], "done", action)
        self.state = json.loads((self.root / "docs/.docgen/state.json").read_text(encoding="utf-8"))["apps"]["shop"]
        return action["say"]

    def erd(self):
        import erd
        facts = json.loads((self.root / "docs/.docgen/facts/shop.json").read_text(encoding="utf-8"))
        return "\n".join(erd.Erd(facts, erd.definitions(self.root, "shop")).pages["erd"])

    def test_an_export_is_saved_and_the_erd_has_its_columns(self):
        export = self.tmp / "export.sql"
        export.write_text("CREATE TABLE PAYMENT (ID INT, NOTE TEXT);\nALTER TABLE PAYMENT FLY AWAY;\n", encoding="utf-8")
        said = self.answer(str(export))
        self.assertEqual("given", self.state["ddl"])
        self.assertEqual(export.read_text(encoding="utf-8"), (self.root / "docs/.docgen/ddl/shop.sql").read_text(encoding="utf-8"))
        self.assertIn('"NOTE"', self.erd())
        self.assertIn("doesn't define these tables, so the ERD marks them (partial): Handler", said)
        self.assertIn("can't be read, so the ERD can miss something: ALTER TABLE PAYMENT FLY AWAY", said)

    def test_an_export_with_data_is_refused_and_asked_for_again(self):
        (self.root / "dump.txt").write_text("CREATE TABLE PAYMENT (ID INT);\nINSERT INTO PAYMENT VALUES (1);\n", encoding="utf-8")
        self.assertIn("rows of data (INSERT)", self.answer("dump.txt"))
        self.assertNotIn("ddl", self.state)
        self.assertFalse((self.root / "docs/.docgen/ddl").exists())

    def test_never_is_remembered(self):
        self.answer("never")
        self.assertEqual("never", self.state["ddl"])
        self.assertIn("PAYMENT (partial)", self.erd())
        self.assertEqual(1, len([q for q in self.asked if q.startswith("ddl:")]))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs")
        (self.root / "handler.go").write_text(HANDLER + "\nfunc Extra() {}\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "code")
        self.answer("never")
        self.assertEqual([], [q for q in self.asked if q.startswith("ddl:")])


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
        file = self.root / ".app-docs-workspace.json"
        file.write_text(json.dumps({"docmost": {"root_url": "http://d", "pages": {"data-guide": {"url": "http://d/data"}}}}), encoding="utf-8")
        action = drive(self.root, pipe(self.root, "start", "--unattended"), FakeAgents())
        self.assertEqual(action["action"], "done", action)
        guide = (self.root / "data-guide.md").read_text(encoding="utf-8")
        self.assertEqual(guide.count("## `PRODUCT`"), 1, "one entry for a table three services use")
        for service in ("db-service", "wallet", "shop"):
            self.assertIn("Setelah diubah (`%s`)" % service, guide)
        self.assertIn("Data Guide for the whole workspace", action["say"])
        self.assertIn("no later report has it: http://d/data\n", action["say"])
        self.assertNotIn("docmost", file.read_text(encoding="utf-8"))

    def test_agents_get_the_names_of_the_other_apps(self):
        action = pipe(self.root, "start", "--unattended")
        chosen = {r["repo"]: [{"path": c["path"], "id": c["suggested_id"], "kind": "backend"} for c in r["candidates"]] for r in action["repos"]}
        action = pipe(self.root, "apps", "--json", json.dumps(chosen))
        prompt = action["launch"][0]["prompt"]
        self.assertIn("Other apps (conventions §12): wallet, shop", prompt)


if __name__ == "__main__":
    unittest.main()
