"""Tests for docs_tool.py. Each test builds a tiny git repo in a temp folder and runs the CLI.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "docs_tool.py"
sys.path.insert(0, str(HERE.parent))
import docs_tool  # noqa: E402
import host  # noqa: E402

# Many tests run the scripts with an empty home folder, where the code parser isn't installed.
os.environ["PYTHONPATH"] = str(host.python_libraries())

REMOTE = "git@gitlab.example.com:team/shop.git"
WEB = "https://gitlab.example.com/team/shop"

HANDLER = textwrap.dedent("""\
    package handler

    func CreatePayment(w http.ResponseWriter, r *http.Request) {
        if r.Body == nil {
            log.Warn("invalid request")
            return
        }
        log.Info("payment created")
    }

    func Refund() {}
    """)


def run(repo, *args, code=None):
    proc = subprocess.run([sys.executable, str(TOOL), *args], cwd=repo, capture_output=True, encoding="utf-8")
    if code is not None and proc.returncode != code:
        raise AssertionError("exit %d, wanted %d\n%s\n%s" % (proc.returncode, code, proc.stdout, proc.stderr))
    try:
        return proc.returncode, json.loads(proc.stdout)
    except ValueError:
        return proc.returncode, proc.stdout


class Repo:
    def __init__(self, remote=REMOTE):
        self.path = Path(tempfile.mkdtemp(prefix="docgen-test-"))
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Jane Doe")
        self.git("config", "user.email", "jane@example.com")
        if remote:
            self.git("remote", "add", "origin", remote)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.path), *args], check=True, capture_output=True, encoding="utf-8").stdout.strip()

    def write(self, rel, text):
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def cleanup(self):
        shutil.rmtree(self.path, ignore_errors=True)


def documented_repo(template_version=3, dev_body=None, op_body=None, extra_op_sections=True):
    """A repo with one documented app, 'pay', whose docs follow the current conventions."""
    repo = Repo()
    repo.write("pay/handler.go", HANDLER)
    sha = repo.commit("code")
    link = "[`pay/handler.go:3-9`](%s/-/blob/%s/pay/handler.go#L3-9)" % (WEB, sha)
    sub = "> generated at `%s` on `main`, 2026-11-15, run by Jane Doe" % sha[:7]
    dev_sections = ["overview", "structure", "setup", "startup", "app-flow", "data-flow", "dev-notes", "glossary"]
    op_sections = ["setup", "how-it-works", "app-flow", "data-flow", "troubleshooting"]
    op_sections += (["log-index", "alerts", "owners"] if extra_op_sections else []) + ["glossary"]

    diagram = "```mermaid\nflowchart TD\n  a --> b\n  classDef x fill:#fff\n```"
    needs = {"structure": 1, "startup": 1, "data-flow": 1, "how-it-works": 2}

    def doc(title, ids, bodies):
        out = ["# Pay: %s" % title, ""]
        for sid in ids:
            out += ['<!-- docgen:section id="%s" -->' % sid, "## %s" % sid, sub, "", bodies.get(sid, "Text."), ""]
            out += [diagram, ""] * needs.get(sid, 0)
        return "\n".join(out)

    dev = {"overview": "`CreatePayment` handler (%s) validates the body." % link}
    dev.update(dev_body or {})
    op = {"log-index": "| Pesan | Level |\n|---|---|\n| `payment created` | INFO |\n"}
    op.update(op_body or {})
    repo.write("docs/pay/dev-guide.md", doc("Dev Guide", dev_sections, dev))
    repo.write("docs/pay/operator-guide.md", doc("User Guide", op_sections, op))
    sections = {"%s:%s" % (k, sid): {"sha": sha, "dirty": False, "files": ["pay/handler.go"], "status": "active"}
                for k, ids in (("dev", dev_sections), ("op", op_sections)) for sid in ids}
    app_state = {"app_id": "pay", "root": "pay", "fsm": False, "flows": [{"id": "create", "label": "POST /pay", "important": False}],
                 "docs": {"dev": "docs/pay/dev-guide.md", "operator": "docs/pay/operator-guide.md"}, "sections": sections}
    repo.write("docs/.docgen/apps/pay.json", json.dumps(app_state))
    repo.write("docs/.docgen/state.json", json.dumps({
        "template_version": template_version,
        "apps": {"pay": {"root": "pay", "stage": "done"}}, "docmost": {}}))
    # the doc mentions the flow label so the validator's flow check passes
    with open(repo.path / "docs/pay/dev-guide.md", "a", encoding="utf-8") as f:
        f.write("\nPOST /pay\n")
    with open(repo.path / "docs/pay/operator-guide.md", "a", encoding="utf-8") as f:
        f.write("\nPOST /pay\n")
    repo.commit("docs")
    return repo, sha


def validate(repo):
    return run(repo.path, "validate", "--repo", str(repo.path), "--app-state", "docs/.docgen/apps/pay.json")[1]


def rules(result):
    return {f["rule"] for f in result["failures"]}


class RemoteAndLinks(unittest.TestCase):
    def test_web_url_forms(self):
        for remote in ("git@gitlab.example.com:team/shop.git", "ssh://git@gitlab.example.com:2222/team/shop.git",
                       "https://gitlab.example.com/team/shop.git", "https://ci:token@gitlab.example.com/team/shop"):
            repo = Repo(remote)
            try:
                self.assertEqual(docs_tool.web_url(str(repo.path)), WEB, remote)
            finally:
                repo.cleanup()

    def test_no_remote(self):
        repo = Repo(remote=None)
        try:
            self.assertIsNone(docs_tool.web_url(str(repo.path)))
        finally:
            repo.cleanup()

    def test_permalink(self):
        self.assertEqual(docs_tool.permalink(WEB, "abc", "a/b.go", 3, 9), WEB + "/-/blob/abc/a/b.go#L3-9")
        self.assertEqual(docs_tool.permalink(WEB, "abc", "a/b.go", 3), WEB + "/-/blob/abc/a/b.go#L3")

    def test_meta_reports_unpushed_head(self):
        repo = Repo()
        try:
            repo.write("a.txt", "x")
            repo.commit()
            meta = run(repo.path, "meta", "--repo", str(repo.path), code=0)[1]
            self.assertEqual(meta["web_url"], WEB)
            self.assertFalse(meta["head_pushed"])
        finally:
            repo.cleanup()


class Facts(unittest.TestCase):
    def test_units_compare_across_languages(self):
        self.assertEqual(docs_tool.section_facts("timeout 5 menit, retry after 30 detik"),
                         docs_tool.section_facts("timeout 5 minutes, retry after 30 seconds"))

    def test_code_links_are_not_facts(self):
        facts = docs_tool.section_facts("See [`a/b.go:1-2`](https://x/y) and `PAYMENT_TIMEOUT_MS`.")
        self.assertEqual(facts, {"PAYMENT_TIMEOUT_MS"})

    def test_facts_diff_strict_fails_on_change(self):
        repo, _ = documented_repo(op_body={"setup": "Timeout `PAYMENT_TIMEOUT_MS`, 30 detik."})
        try:
            snap = str(repo.path / "snap.json")
            run(repo.path, "facts-snapshot", "--repo", str(repo.path), "--app-state", "docs/.docgen/apps/pay.json", "--out", snap, code=0)
            guide = repo.path / "docs/pay/operator-guide.md"
            guide.write_text(guide.read_text(encoding="utf-8").replace("30 detik", "setengah menit"), encoding="utf-8")
            code, out = run(repo.path, "facts-diff", "--repo", str(repo.path), "--app-state", "docs/.docgen/apps/pay.json",
                            "--before", snap, "--only", "op", "--strict")
            self.assertEqual(code, 1)
            self.assertEqual(out["changes"][0]["lost"], ["30s"])
        finally:
            repo.cleanup()


class Validate(unittest.TestCase):
    def test_clean_docs_pass(self):
        repo, _ = documented_repo()
        try:
            result = validate(repo)
            self.assertEqual(result["failures"], [])
        finally:
            repo.cleanup()

    def test_plain_code_ref_must_be_a_link(self):
        repo, _ = documented_repo(dev_body={"structure": "Router at `pay/handler.go:3`."})
        try:
            self.assertIn("code-ref-not-linked", rules(validate(repo)))
        finally:
            repo.cleanup()

    def test_symbol_outside_cited_lines_warns(self):
        repo, sha = documented_repo()
        try:
            link = "[`pay/handler.go:3-9`](%s/-/blob/%s/pay/handler.go#L3-9)" % (WEB, sha)
            guide = repo.path / "docs/pay/dev-guide.md"
            guide.write_text(guide.read_text(encoding="utf-8").replace("Text.", "`Refund()` is here (%s)." % link, 1), encoding="utf-8")
            self.assertTrue(any("none of `Refund`" in w for w in validate(repo)["warnings"]))
        finally:
            repo.cleanup()

    def test_guides_disagreeing_on_a_fact_warn(self):
        repo, _ = documented_repo(dev_body={"setup": "Timeout is 5 minutes."}, op_body={"setup": "Timeout 10 menit."})
        try:
            self.assertTrue(any("fact-mismatch in 'setup'" in w and "10min" in w for w in validate(repo)["warnings"]))
        finally:
            repo.cleanup()

    def test_invented_log_message_fails(self):
        repo, _ = documented_repo(op_body={"log-index": "| Pesan | Level |\n|---|---|\n| `payment exploded <id>` | ERROR |\n"})
        try:
            self.assertIn("log-message-unknown", rules(validate(repo)))
        finally:
            repo.cleanup()

    def test_required_sections(self):
        repo, _ = documented_repo(template_version=4, extra_op_sections=False)
        try:
            self.assertIn("section-missing", rules(validate(repo)))
        finally:
            repo.cleanup()


class Migrate(unittest.TestCase):
    def test_versions_of_upgrades_that_no_longer_exist_are_dropped(self):
        repo, _ = documented_repo()
        try:
            state_file = repo.path / "docs/.docgen/state.json"
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state_file.write_text(json.dumps(dict(state, humanizer_version=2, diagram_version=8, story_version=4)), encoding="utf-8")
            run(repo.path, "migrate", "--repo", str(repo.path), code=0)
            self.assertEqual(json.loads(state_file.read_text(encoding="utf-8")), state)
        finally:
            repo.cleanup()

    def test_page_keys_move_to_structure_keys(self):
        repo, _ = documented_repo()
        try:
            state_file = repo.path / "docs/.docgen/state.json"
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["docmost"] = {"pages": {"pay": {"url": "u0"}, "pay/operator-guide.md": {"url": "u1"}, "pay/dev-guide.md": {"url": "u2"}}}
            state_file.write_text(json.dumps(state), encoding="utf-8")
            run(repo.path, "migrate", "--repo", str(repo.path), code=0)
            pages = json.loads(state_file.read_text(encoding="utf-8"))["docmost"]["pages"]
            self.assertEqual(pages, {"pay": {"url": "u0"}, "pay/op": {"url": "u1"}}, "Dev Guide pages are dropped in 3.0")
            source = docs_tool.SyncSource(repo.path)
            self.assertEqual({p["key"]: p["url"] for p in source.pages()}, {"pay": "u0"}, "the app page is the User Guide")
            self.assertEqual(source.orphans(), {"pay/op": "u1"})
        finally:
            repo.cleanup()


class Owners(unittest.TestCase):
    def test_match_rules(self):
        m = docs_tool._codeowner_match
        self.assertTrue(m("/services/pay/", "/services/pay/"))
        self.assertFalse(m("/services/pay", "/services/pay-v2/"))
        self.assertTrue(m("services/", "/apps/services/x/"))
        self.assertTrue(m("/services/*", "/services/pay/"))
        self.assertTrue(m("*", "/anything/"))

    def test_sections_add_up_and_last_match_wins(self):
        repo = Repo()
        try:
            repo.write("pay/x.go", "package x\n")
            repo.write("CODEOWNERS", "* @everyone\n/pay/ @team-pay\n[Database] @dba\n/pay/ \n")
            repo.write(".gitlab/CODEOWNERS", "* @ignored\n")
            repo.commit()
            out = run(repo.path, "owners", "--repo", str(repo.path), "--root", "pay", code=0)[1]
            self.assertEqual(out["owners"], ["@team-pay", "@dba"])
            self.assertEqual(out["escalation"], out["owners"])
            self.assertEqual(out["source"], "CODEOWNERS")
        finally:
            repo.cleanup()

    def test_committers_when_no_codeowners(self):
        repo = Repo()
        try:
            repo.write("pay/x.go", "package x\n")
            repo.commit()
            out = run(repo.path, "owners", "--repo", str(repo.path), "--root", "pay", code=0)[1]
            self.assertEqual(out["owners"], ["Jane Doe <jane@example.com>"])
            self.assertIsNone(out["escalation"])
        finally:
            repo.cleanup()


class SkillPin(unittest.TestCase):
    def test_skill_pin_reports_change(self):
        repo, _ = documented_repo()
        skill = Path(tempfile.mkdtemp())
        try:
            (skill / "SKILL.md").write_text("v1", encoding="utf-8")
            first = run(repo.path, "skill-pin", "--repo", str(repo.path), "--name", "h", "--dir", str(skill), code=0)[1]
            self.assertFalse(first["changed"])
            (skill / "SKILL.md").write_text("v2", encoding="utf-8")
            self.assertTrue(run(repo.path, "skill-pin", "--repo", str(repo.path), "--name", "h", "--dir", str(skill))[1]["changed"])
        finally:
            repo.cleanup()
            shutil.rmtree(skill, ignore_errors=True)


class Usage(unittest.TestCase):
    def test_spend_splits_transcripts_by_model_and_dedupes_messages(self):
        repo, _ = documented_repo()
        config = Path(tempfile.mkdtemp())
        try:
            project = config / "projects" / "x"
            project.mkdir(parents=True)
            def line(mid, model, out, sidechain=False):
                return json.dumps({"timestamp": "2026-11-22T02:00:00Z", "cwd": str(repo.path), "isSidechain": sidechain,
                                   "message": {"id": mid, "model": model, "usage": {"input_tokens": 1, "output_tokens": out,
                                               "cache_creation_input_tokens": 10, "cache_read_input_tokens": 100}}})
            (project / "main.jsonl").write_text("\n".join([line("m1", "sonnet", 5), line("m1", "sonnet", 5)]), encoding="utf-8")
            (project / "agent.jsonl").write_text(line("a1", "opus", 7, sidechain=True), encoding="utf-8")
            (project / "other.jsonl").write_text(line("o1", "opus", 7).replace(str(repo.path), str(repo.path) + "-copy"), encoding="utf-8")
            env = dict(os.environ, CLAUDE_CONFIG_DIR=str(config))
            out = subprocess.run([sys.executable, str(TOOL), "usage-spend", "--repo", str(repo.path), "--since", "2026-11-22T01:00:00Z"],
                                 capture_output=True, encoding="utf-8", env=env)
            report = json.loads(out.stdout)
            self.assertEqual(report["totals"], {"input": 2, "cache_write": 20, "cache_read": 200})
            self.assertEqual(report["by_model"]["opus"]["cache_write"], 10)
            self.assertEqual(sorted(r["subagent"] for r in report["agents"]), [False, True])
        finally:
            repo.cleanup()
            shutil.rmtree(config, ignore_errors=True)


def v4_repo(split=False):
    """A template-4 repo: render markers in both guides, a facts file, one important flow still as a placeholder."""
    repo = Repo()
    repo.write("pay/handler.go", HANDLER)
    sha = repo.commit("code")
    sub = "> generated at `%s` on `main`, 2026-11-15, run by Jane Doe" % sha[:7]

    def blk(i):
        return '<!-- docgen:render id="%s" -->\n<!-- /docgen:render -->' % i

    def section(sid, body):
        return '<!-- docgen:section id="%s" -->\n## %s\n%s\n\n%s\n' % (sid, sid, sub, body)
    dev = "# Pay: Dev Guide\n\n" + "\n".join([
        section("overview", "Pay takes payments ([`pay/handler.go:3-9`](%s/-/blob/%s/pay/handler.go#L3-9)). It calls the wallet.\n\n| | |\n|---|---|\n| Type | backend API |\n| Entry point | x |" % (WEB, sha)),
        section("setup", "### Configuration\n%s\n\n### Run\n```bash\ngo run ./cmd/server\n```" % blk("config")),
        section("app-flow", blk("flow-index") + '\n\n<!-- docgen:flow id="create" -->'),
        section("data-flow", blk("storage")),
        section("dev-notes", "\n\n".join(blk("notes:" + n) for n in ("gotchas", "unverified", "contradictions", "security", "tech-debt"))),
        section("glossary", blk("glossary"))])
    op = "# Pay: User Guide\n\n" + "\n".join([
        section("setup", "Selain itu, aplikasi ini merupakan layanan pembayaran.\n\n" + blk("config")),
        section("app-flow", blk("flow-index") + '\n\n<!-- docgen:flow id="create" -->'),
        section("data-flow", blk("storage")),
        section("troubleshooting", blk("common-errors") + "\n\n" + blk("config-effects")),
        section("log-index", blk("log-index")),
        section("alerts", blk("metrics") + "\n\n" + blk("alerts")),
        section("owners", blk("owners")),
        section("glossary", blk("glossary"))])
    repo.write("docs/pay/dev-guide.md", dev)
    repo.write("docs/pay/operator-guide.md", op)
    repo.write("docs/.docgen/facts/pay.json", json.dumps({
        "config": [{"key": "WALLET_URL", "required": True, "example": "<https://wallet.example.com>",
                    "meaning": {"en": "Wallet base URL", "id": "Alamat wallet"}, "if_wrong": {"id": "Redeem gagal 502"}}],
        "flows": {"create": {"purpose": {"en": "Create a payment", "id": "Membuat pembayaran"}}},
        "storage": [{"name": "vouchers.json", "kind": "file", "where": "DATA_DIR", "data": {"en": "All vouchers", "id": "Semua voucher"}}],
        "logs": [{"message": "payment created", "level": "INFO"}],
        "glossary": [{"term": "Voucher", "en": "A code worth money", "id": "Kode bernilai uang"}]}))
    app_state = {"app_id": "pay", "root": "pay", "fsm": False, "split": split,
                 "flows": [{"id": "create", "label": "POST /pay", "important": True, "entry": "pay/handler.go:3"}],
                 "docs": {"dev": "docs/pay/dev-guide.md", "operator": "docs/pay/operator-guide.md"},
                 "sections": {"dev:overview": {"sha": sha, "date": "2026-11-15", "branch": "main"}}}
    repo.write("docs/.docgen/apps/pay.json", json.dumps(app_state))
    repo.write("docs/.docgen/state.json", json.dumps({"template_version": 4, "apps": {"pay": {"root": "pay", "stage": "done"}}, "docmost": {}}))
    repo.commit("docs")
    fragment = repo.path / "docs/.docgen/.work/fragments/pay/create"
    fragment.mkdir(parents=True)
    (fragment / "dev.md").write_text('<!-- docgen:section id="app-flow/create" -->\n### 5.1 Create\n%s\n\n![Create: flowchart](diagrams/create.flow.drawio.svg)\n\n%s\n\n%s\n'
                                     % (sub, blk("errors:create"), blk("side-effects:create")), encoding="utf-8")
    (fragment / "op.md").write_text('<!-- docgen:section id="app-flow/create" -->\n### 3.1 Membuat\n%s\n\nData diperiksa. Dengan demikian, request yang mana kosong ditolak.\n\n%s\n'
                                    % (sub, blk("if-failed:create")), encoding="utf-8")
    (fragment / "facts.json").write_text(json.dumps({
        "flow_details": {"create": {"errors": [{"when": {"en": "body missing", "id": "body kosong"}, "caller_gets": "`400`", "ref": "pay/handler.go:4-6",
                                                "cause": {"id": "Caller tidak mengirim body."}, "check": {"id": "Periksa request."}}], "side_effects": []}},
        "logs": [{"message": "invalid request", "level": "WARN"}]}), encoding="utf-8")
    (fragment / "state.json").write_text(json.dumps({"files": []}), encoding="utf-8")
    return repo, sha


class Rendering(unittest.TestCase):
    def setUp(self):
        self.repo, self.sha = v4_repo()
        self.state = str(self.repo.path / "docs/.docgen/apps/pay.json")

    def tearDown(self):
        self.repo.cleanup()

    def tool(self, *args, code=None):
        return run(self.repo.path, *args, "--repo", str(self.repo.path), code=code)[1]

    def test_assemble_places_flow_merges_facts_and_renders(self):
        out = self.tool("assemble", "--app-state", self.state, code=0)
        self.assertEqual(out["assembled"], ["create"])
        dev = (self.repo.path / "docs/pay/dev-guide.md").read_text(encoding="utf-8")
        self.assertNotIn("docgen:flow", dev)
        self.assertIn("- body missing → `400` ([`pay/handler.go:4-6`](%s/-/blob/%s/pay/handler.go#L4-6))" % (WEB, self.repo.git("rev-parse", "HEAD").strip()), dev)
        op = (self.repo.path / "docs/pay/operator-guide.md").read_text(encoding="utf-8")
        self.assertIn("- body kosong: Caller tidak mengirim body. Periksa request.", op)
        self.assertIn("| `invalid request` | WARN |", op, "flow logs merged into the log index")
        self.assertIn("| `payment created` | INFO |", op, "app-level logs kept")
        self.assertIn("| Pemilik | Jane Doe <jane@example.com> |", op)
        self.assertIn("op:app-flow/create", json.loads(Path(self.state).read_text(encoding="utf-8"))["sections"])
        self.assertFalse((self.repo.path / "docs/.docgen/.work/fragments/pay/create").exists())
        self.assertTrue(self.tool("render", "--app-state", self.state, "--check", code=0)["ok"])

    def test_assemble_replaces_an_existing_section(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        fragment = self.repo.path / "docs/.docgen/.work/fragments/pay/create"
        fragment.mkdir(parents=True)
        (fragment / "dev.md").write_text('<!-- docgen:section id="app-flow/create" -->\n### 5.1 Create v2\n> x\n\nnew text\n', encoding="utf-8")
        (fragment / "op.md").write_text('<!-- docgen:section id="app-flow/create" -->\n### 3.1 Membuat v2\n> x\n\nteks baru\n', encoding="utf-8")
        self.tool("assemble", "--app-state", self.state, code=0)
        dev = (self.repo.path / "docs/pay/dev-guide.md").read_text(encoding="utf-8")
        self.assertEqual(dev.count('id="app-flow/create"'), 1)
        self.assertIn("new text", dev)
        self.assertIn('<!-- docgen:section id="data-flow" -->', dev, "the next section survives")

    def test_hand_edited_table_is_stale(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        guide = self.repo.path / "docs/pay/operator-guide.md"
        guide.write_text(guide.read_text(encoding="utf-8").replace("Alamat wallet", "Alamat wallet (diubah)"), encoding="utf-8")
        code, out = run(self.repo.path, "render", "--repo", str(self.repo.path), "--app-state", self.state, "--check")
        self.assertEqual(code, 1)
        self.assertTrue(any("config" in c for c in out["changed"]))

    def test_split_mode_writes_flow_files_with_fixed_image_paths(self):
        self.repo.cleanup()
        self.repo, self.sha = v4_repo(split=True)
        self.state = str(self.repo.path / "docs/.docgen/apps/pay.json")
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        for kind, folder in (("dev", "dev"), ("operator", "operator")):
            (self.repo.path / "docs/pay" / folder).mkdir(parents=True)
            state["docs"][kind] = "docs/pay/%s" % folder
        Path(self.state).write_text(json.dumps(state), encoding="utf-8")
        self.tool("assemble", "--app-state", self.state)
        flow_file = self.repo.path / "docs/pay/dev/05-app-flow/01-create.md"
        self.assertTrue(flow_file.is_file())
        self.assertIn("](../../diagrams/create.flow.drawio.svg)", flow_file.read_text(encoding="utf-8"))

    def test_sync_drops_render_markers(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        text = docs_tool.SyncSource(self.repo.path).pages()[0]["markdown"]
        self.assertNotIn("docgen:", text)
        self.assertIn("| `WALLET_URL` |", text)

    def test_briefs(self):
        out = self.tool("briefs", "--app-state", self.state, code=0)
        brief = json.loads((self.repo.path / out["briefs"][0]["brief"]).read_text(encoding="utf-8"))
        self.assertEqual(brief["flows"][0]["numbers"]["dev"], "5.1")
        self.assertEqual(brief["terms"], ["Voucher"])
        self.assertEqual({"dev": None, "op": None}, brief["flows"][0]["written"])

    def test_a_brief_says_where_the_written_sections_are(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        out = self.tool("briefs", "--app-state", self.state, code=0)
        written = json.loads((self.repo.path / out["briefs"][0]["brief"]).read_text(encoding="utf-8"))["flows"][0]["written"]
        first = int(written["dev"]["lines"].split("-")[0])
        line = (self.repo.path / written["dev"]["file"]).read_text(encoding="utf-8").splitlines()[first - 1]
        self.assertIn("app-flow/create", line)

    def test_humanize_plan_covers_all_prose_and_table_text(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        out = self.tool("humanize-plan", "--app-state", self.state, "--skill", "none", code=0)
        plan = json.loads((self.repo.path / out["plan"]).read_text(encoding="utf-8"))
        texts = [p["text"] for p in plan["paragraphs"]]
        self.assertEqual(len(texts), 2, "every prose paragraph, not only flagged ones")
        self.assertIn("merupakan", plan["paragraphs"][0]["hints"])
        self.assertTrue(all("docgen:render" not in t and "|" not in t for t in texts))
        strings = {s["facts_path"]: s["text"] for s in plan["facts_strings"]}
        self.assertEqual(strings["config[0].meaning.id"], "Alamat wallet")
        self.assertEqual(strings["flow_details.create.errors[0].cause.id"], "Caller tidak mengirim body.")
        self.assertIn("glossary[0].id", strings)
        scoped = self.tool("humanize-plan", "--app-state", self.state, "--skill", "none", "--scope", "op:glossary", code=0)
        self.assertEqual((scoped["paragraphs"], scoped["facts_strings"]), (0, 1))

    def test_facts_set_then_render(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        edits = self.repo.path / "edits.json"
        edits.write_text(json.dumps([{"facts_path": "config[0].meaning.id", "text": "Alamat layanan wallet"},
                                     {"facts_path": "manual.escalation", "text": "x"}]), encoding="utf-8")
        out = run(self.repo.path, "facts-set", "--repo", str(self.repo.path), "--app-state", self.state, "--edits", str(edits))[1]
        self.assertEqual(out["applied"], 1)
        self.assertEqual(len(out["refused"]), 1)
        self.tool("render", "--app-state", self.state, code=0)
        self.assertIn("| `WALLET_URL` | ya | Alamat layanan wallet |", (self.repo.path / "docs/pay/operator-guide.md").read_text(encoding="utf-8"))

    def test_readme_is_rendered_without_code_refs(self):
        self.tool("assemble", "--app-state", self.state, code=0)
        out = self.tool("readme", code=0)
        self.assertIn("pay/README.md", out["written"])
        readme = (self.repo.path / "pay/README.md").read_text(encoding="utf-8")
        self.assertIn("Pay takes payments. It calls the wallet.", readme)
        self.assertIn("go run ./cmd/server", readme)
        self.assertNotIn("handler.go", readme)
        self.assertNotIn("Entry point", readme)
        self.assertIn("| `POST /pay` | Create a payment |", readme)

    def test_diagrams_without_drawio_flags_everything(self):
        specs = self.repo.path / "docs/.docgen/specs/pay"
        specs.mkdir(parents=True)
        shutil.copy(HERE.parent.parent / "references/spec-examples/inquiry.flow.json", specs / "create.flow.json")
        out = self.tool("diagrams", "--app", "pay", "--drawio", "/nonexistent/drawio")
        self.assertEqual(out["diagrams"], 1)
        self.assertEqual(len(out["flagged"]), 1)

    def test_diagrams_with_drawio_flags_only_problems(self):
        if not shutil.which("dot"):
            self.skipTest("Graphviz not installed")
        specs = self.repo.path / "docs/.docgen/specs/pay"
        specs.mkdir(parents=True)
        shutil.copy(HERE.parent.parent / "references/spec-examples/inquiry.flow.json", specs / "create.flow.json")
        fake = self.repo.path / "fake-drawio"
        fake.write_text("#!/bin/sh\nwhile [ $# -gt 1 ]; do [ \"$1\" = -o ] && out=$2; shift; done\necho svg > \"$out\"\n", encoding="utf-8")
        fake.chmod(0o755)
        out = self.tool("diagrams", "--app", "pay", "--drawio", str(fake), code=0)
        self.assertEqual(out["flagged"], [])
        self.assertEqual(out["exported"], 1)
        self.assertTrue((self.repo.path / "docs/pay/diagrams/create.flow.drawio.svg").is_file())

    def test_archify_diagrams_without_archify_flag_everything(self):
        specs = self.repo.path / "docs/.docgen/specs/pay"
        specs.mkdir(parents=True)
        shutil.copy(HERE.parent.parent / "references/spec-examples/inquiry.flow.json", specs / "create.flow.json")
        (specs / "create.seq.json").write_text("{", encoding="utf-8")
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, USERPROFILE=home)
            done = subprocess.run([sys.executable, str(HERE.parent / "docs_tool.py"), "diagrams", "--repo", str(self.repo.path), "--mode", "archify",
                                   "--app", "pay", "--only", "create"], capture_output=True, encoding="utf-8", env=env)
        out = json.loads(done.stdout)
        self.assertEqual({f["name"] for f in out["flagged"]}, {"create.flow", "create.seq"})
        self.assertIn("not valid JSON", next(f for f in out["flagged"] if f["name"] == "create.seq")["problems"][0])

    def test_a_split_flow_is_one_diagram_and_needs_all_its_parts(self):
        folder = self.repo.path / "docs/pay/diagrams"
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("create.flow.1", "create.flow.2", "other.flow.1", "create.seq"):
            (folder / (name + ".archify.svg")).write_text('<svg><path d="M 311.66666666666663 9"/></svg>', encoding="utf-8")
        one, two = ("![x](diagrams/create.flow.%d.archify.svg)\n" % i for i in (1, 2))
        self.assertEqual(docs_tool.missing_parts(one, folder), ["create.flow.2.archify.svg"])
        self.assertEqual(docs_tool.missing_parts(one + two, folder), [])
        self.assertEqual([kind for kind, _ in docs_tool._diagrams_in(one + two)], ["flowchart"])
        guide = self.repo.path / "docs/pay/operator-guide.md"
        guide.write_text(guide.read_text(encoding="utf-8") + "\n" + one, encoding="utf-8")
        failures = self.tool("validate", "--app-state", self.state)["failures"]
        self.assertEqual([f["rule"] for f in failures if "archify" in f["message"]], ["diagram-part-missing"])

    def test_coordinates_are_not_card_numbers_but_labels_are_checked(self):
        svg = self.repo.path / "a.archify.svg"
        svg.write_text('<svg><path d="M 1.6666666666666 9"/><text x="1.5">4111111111111111</text></svg>', encoding="utf-8")
        self.assertEqual(len(run(self.repo.path, "pan-check", str(svg))[1]["found"]), 1)


if __name__ == "__main__":
    unittest.main()
