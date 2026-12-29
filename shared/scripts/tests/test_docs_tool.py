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
sys.path[:0] = [str(HERE.parent), str(HERE)]
import docs_tool  # noqa: E402
import page_facts  # noqa: E402
from paged import COMPUTER, flow_page, read_page, start_page, write_json, write_pages  # noqa: E402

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


def run(repo, *args, code=None, env=None):
    proc = subprocess.run([sys.executable, str(TOOL), *args], cwd=repo, capture_output=True, encoding="utf-8", env=env)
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


def documented_repo():
    """A repo with one app, `pay`, whose guides are the Markdown files of version 4."""
    repo = Repo()
    repo.write("pay/handler.go", HANDLER)
    sha = repo.commit("code")
    link = "[`pay/handler.go:3-9`](%s/-/blob/%s/pay/handler.go#L3-9)" % (WEB, sha)
    sub = "> generated at `%s` on `main`, 2026-11-15, run by Jane Doe" % sha[:7]

    def doc(title, bodies):
        return "\n".join(["# Pay: %s" % title, ""] + ['<!-- docgen:section id="%s" -->\n## %s\n%s\n\n%s\n' % (sid, sid, sub, body) for sid, body in bodies.items()])
    dev = {"overview": "`CreatePayment` handler (%s) validates the body." % link, "setup": "Text.", "app-flow": "Text.",
           "app-flow/create": "1. The body is checked (%s)." % link, "app-flow/refund": "1. Nothing happens."}
    op = {"setup": "Teks.", "app-flow": "Teks.", "app-flow/create": "1. Body diperiksa.", "app-flow/refund": "1. Tidak ada.", "troubleshooting": "Teks.", "owners": "Teks."}
    repo.write("docs/pay/dev-guide.md", doc("Dev Guide", dev))
    repo.write("docs/pay/operator-guide.md", doc("User Guide", op))
    write_json(repo.path / "docs/.docgen/apps/pay.json", {
        "app_id": "pay", "root": "pay", "fsm": False, "split": False, "template_version": 5, "docs": {"dev": "docs/pay/dev-guide.md", "operator": "docs/pay/operator-guide.md"},
        "flows": [{"id": "create", "label": "POST /pay", "effects": ["money"], "level": "full", "entry": "pay/handler.go:3"},
                  {"id": "refund", "label": "POST /refund", "effects": ["write"], "level": "short", "entry": "pay/handler.go:11"}],
        "sections": {"%s:%s" % (kind, sid): {"sha": sha, "dirty": False, "files": ["pay/handler.go"], "status": "active"} for kind, ids in (("dev", dev), ("op", op)) for sid in ids}})
    write_json(repo.path / "docs/.docgen/facts/pay.json", {})
    write_json(repo.path / "docs/.docgen/state.json", {"template_version": 5, "apps": {"pay": {"root": "pay", "stage": "done"}}, "docmost": {}})
    repo.commit("docs")
    return repo, sha


STATE = "docs/.docgen/apps/pay.json"
FACTS = "docs/.docgen/facts/pay.json"


def paged_repo():
    """A repo with one app, `pay`, whose guides are pages: a full flow (create) with its pages, and a short one (refund)
    whose agent just finished."""
    repo = Repo()
    repo.write("pay/handler.go", HANDLER)
    sha = repo.commit("code")
    dev = start_page("dev", "Pay", "Pay takes payments. It calls the wallet.", 'Run it (`pay/handler.go:3-9`):\n\n```bash title="Run"\ngo run ./cmd/server\n```')
    write_pages(repo.path, "pay",
                user={"index": start_page("user", "Pay", "Selain itu, aplikasi ini merupakan layanan pembayaran."), "create": flow_page("create", "Body diperiksa dalam 30 detik oleh aplikasi.")},
                dev={"index": dev, "create": flow_page("create", "The body is checked in 30 seconds (`pay/handler.go:3-9`).")})
    write_json(repo.path / FACTS, {
        "config": [{"key": "WALLET_URL", "required": True, "example": "<https://wallet.example.com>",
                    "meaning": {"en": "Wallet base URL", "id": "Alamat wallet"}, "if_wrong": {"id": "Redeem gagal 502"}}],
        "flows": {"create": {"purpose": {"en": "Create a payment", "id": "Membuat pembayaran"}}},
        "logs": [{"message": "payment created", "level": "INFO"}],
        "glossary": [{"term": "Voucher", "en": "A code worth money", "id": "Kode bernilai uang"}]})
    record = {"sha": sha, "date": "2026-11-15", "branch": "main", "files": ["pay/handler.go"]}
    flow = dict(record, level="full", similar=[])
    write_json(repo.path / STATE, {
        "app_id": "pay", "root": "pay", "fsm": False, "template_version": 6,
        "flows": [{"id": "create", "label": "POST /pay", "effects": ["money"], "level": "full", "entry": "pay/handler.go:3"},
                  {"id": "refund", "label": "POST /refund", "effects": ["write"], "level": "short", "entry": "pay/handler.go:11"}],
        "sections": {"dev:index": record, "op:index": record, "dev:app-flow": record, "dev:app-flow/create": flow, "op:app-flow/create": flow}})
    write_json(repo.path / "docs/.docgen/state.json", {"template_version": 6, "apps": {"pay": {"root": "pay", "stage": "done"}}, "docmost": {}})
    repo.commit("docs")
    write_fragment(repo.path, "Tidak ada yang disimpan untuk request ini.")
    return repo, sha


def write_fragment(repo, text):
    fragment = repo / "docs/.docgen/.work/fragments/pay/refund"
    fragment.mkdir(parents=True)
    (fragment / "user.md").write_text("## POST /refund: mengembalikan uang {#refund}\n\n1. %s\n\n@from-facts if-failed:refund\n" % text, encoding="utf-8")
    (fragment / "dev.md").write_text("## POST /refund: pays back {#refund}\n\n1. Nothing is stored (`pay/handler.go:11`).\n\n@from-facts errors:refund\n", encoding="utf-8")
    write_json(fragment / "facts.json", {
        "flow_details": {"refund": {"errors": [{"when": {"en": "body missing", "id": "body kosong"}, "caller_gets": "`400`", "ref": "pay/handler.go:4-6",
                                                "cause": {"id": "Caller tidak mengirim body."}, "check": {"id": "Periksa request."}}], "side_effects": []}},
        "logs": [{"message": "invalid request", "level": "WARN"}]})
    write_json(fragment / "state.json", {"files": []})


class PagedApp(unittest.TestCase):
    """Tests with the app of paged_repo."""

    def setUp(self):
        self.repo, self.sha = paged_repo()

    def tearDown(self):
        self.repo.cleanup()

    def tool(self, command, *args, code=None):
        app = [] if command in ("drift", "readme", "readme-plan", "migrate", "pages") else ["--app-state", STATE]
        return run(self.repo.path, command, "--repo", str(self.repo.path), *app, *args, code=code, env=COMPUTER)[1]

    def assemble(self):
        return self.tool("assemble", "--refresh-owners", code=0)

    def load(self, path):
        return json.loads((self.repo.path / path).read_text(encoding="utf-8"))

    def change(self, path, **content):
        write_json(self.repo.path / path, dict(self.load(path), **content))

    def page(self, guide, page="index"):
        return read_page(self.repo.path, "pay", guide, page)

    def edit(self, guide, page, old, new):
        text = self.page(guide, page)
        self.assertIn(old, text)
        write_pages(self.repo.path, "pay", **{"user": {}, "dev": {}, guide: {page: text.replace(old, new, 1)}})

    def shown(self, guide, page="index"):
        """The page with its tables, as a reader gets it."""
        folder = self.repo.path / "docs"
        app_facts = page_facts.GuideFacts(self.repo.path, "pay", guide, {p.name[:-11]: p.read_text(encoding="utf-8") for p in folder.glob("pay/pages/%s/*.md" % guide)})
        return "\n".join(line.text for line in app_facts.lines(page)[0])

    def validate(self, *args):
        return self.tool("validate", *args)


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


class FactsOfPages(PagedApp):
    def test_facts_diff_strict_fails_on_change(self):
        snap = str(self.repo.path / "snap.json")
        self.tool("facts-snapshot", "--out", snap, code=0)
        self.edit("user", "create", "30 detik", "setengah menit")
        out = self.tool("facts-diff", "--before", snap, "--only", "op", "--strict", code=1)
        self.assertEqual((out["changes"][0]["page"], out["changes"][0]["lost"]), ("create", ["30s"]))


class Validate(PagedApp):
    def test_a_complete_app_passes_and_its_start_pages_are_built(self):
        self.assertEqual({f["rule"] for f in self.validate()["failures"]}, {"flow-without-page"}, "refund isn't assembled yet")
        self.assemble()
        result = self.validate()
        self.assertEqual((result["failures"], result["warnings"]), ([], []))
        self.assertEqual([Path(page).parts[-2:] for page in result["open"]], [("user", "index.html"), ("dev", "index.html")])
        self.assertTrue(all(Path(page).is_file() for page in result["open"]))

    def test_a_draft_run_looks_only_at_the_start_page(self):
        self.edit("dev", "create", "30 seconds", "BROKEN")
        self.assertEqual(self.validate("--draft")["failures"], [])
        self.assertIn(("page", "dev/create"), {(f["rule"], f["doc"]) for f in self.validate()["failures"]})

    def test_guides_disagreeing_on_a_fact_warn(self):
        self.edit("user", "create", "30 detik", "30 detik, status 504, key `WALLET_TIMEOUT_MS`")
        self.edit("dev", "index", "It calls the wallet.", "It calls the wallet (`WALLET_TIMEOUT_MS`).")
        self.assertEqual(self.validate()["warnings"], ["fact-mismatch app-flow/create: only in the User Guide: 504"])

    def test_invented_log_message_fails(self):
        self.change(FACTS, logs=[{"message": "payment exploded <id>", "level": "ERROR"}])
        self.assertIn("log-message-unknown", {f["rule"] for f in self.validate()["failures"]})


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


class Written(PagedApp):
    """From what the agents wrote to the pages, the facts file and the app state."""

    def test_assemble_puts_the_short_flow_on_its_page_and_merges_its_facts(self):
        self.assertEqual(self.assemble(), {"assembled": ["refund"], "problems": []})
        head = self.repo.git("rev-parse", "HEAD")
        self.assertIn("`pay/handler.go:11`", self.page("dev", "other-flows"), "the draft has plain references")
        self.assertIn("[`pay/handler.go:11`](%s/-/blob/%s/pay/handler.go#L11)" % (WEB, head), self.shown("dev", "other-flows"))
        self.assertIn("Caller tidak mengirim body. Periksa request.", self.shown("user", "other-flows"))
        start = self.shown("user")
        self.assertIn("| `invalid request` | WARN |", start, "the flow's log message is in the table")
        self.assertIn("| `payment created` | INFO |", start, "the other messages stay")
        self.assertIn("| Pemilik | Jane Doe \\<jane@example.com> |", start)
        section = self.load(STATE)["sections"]["op:app-flow/refund"]
        self.assertEqual((section["sha"], section["level"], section["files"]), (head, "short", ["pay/handler.go"]))
        self.assertFalse((self.repo.path / "docs/.docgen/.work/fragments/pay/refund").exists())

    def test_a_second_text_replaces_the_first(self):
        self.assemble()
        write_fragment(self.repo.path, "Teks yang baru untuk flow ini.")
        self.assemble()
        page = self.page("user", "other-flows")
        self.assertEqual(page.count("{#refund}"), 1)
        self.assertIn("Teks yang baru", page)

    def test_a_text_that_is_not_complete_stays_out_and_is_reported(self):
        (self.repo.path / "docs/.docgen/.work/fragments/pay/refund/dev.md").write_text("Nothing is stored.\n", encoding="utf-8")
        out = self.tool("assemble", code=1)
        self.assertIn("{#refund}", out["problems"][0]["error"])
        self.assertFalse((self.repo.path / "docs/pay/pages/user/other-flows.archify.md").exists())

    def test_a_flow_that_becomes_full_or_short_has_one_text_only(self):
        self.assemble()
        self.tool("flow-pick", "--flows", "refund", code=0)
        self.assertIn("{#refund}", self.page("dev", "other-flows"), "the old text stays until the new one is written")
        write_pages(self.repo.path, "pay", {"refund": flow_page("refund", "Teks.")}, {"refund": flow_page("refund", "Text.")})
        write_json(self.repo.path / "docs/.docgen/.work/fragments/pay/refund/state.json", {})
        self.assemble()
        self.assertFalse((self.repo.path / "docs/pay/pages/dev/other-flows.archify.md").exists(), "it was the only short flow")
        write_fragment(self.repo.path, "Pendek lagi.")
        self.tool("flow-pick", "--flows", "create", code=0)
        self.assemble()
        self.assertFalse((self.repo.path / "docs/pay/pages/dev/refund.archify.md").exists())

    def test_flow_pick_deletes_the_text_of_flows_that_have_none_any_more(self):
        self.assemble()
        flows = self.load(STATE)["flows"]
        flows[1].update(status="removed")
        self.change(STATE, flows=flows + [{"id": "list", "label": "GET /list", "effects": []}])
        out = self.tool("flow-pick", "--flows", "create,list", code=0)
        self.assertEqual(out["levels"], {"full": 2, "short": 0, "list": 0})
        self.assertEqual(out["removed_sections"], ["dev:app-flow/refund", "op:app-flow/refund"])
        self.assertFalse((self.repo.path / "docs/pay/pages/user/other-flows.archify.md").exists())

    def test_briefs_say_what_to_write_and_where_the_old_text_is(self):
        brief = self.load(self.tool("briefs", code=0)["briefs"][0]["brief"])
        create, refund = brief["flows"]
        self.assertEqual(brief["terms"], ["Voucher"])
        self.assertEqual(create["pages"], {"user": "docs/pay/pages/user/create.archify.md", "dev": "docs/pay/pages/dev/create.archify.md"})
        self.assertEqual((create["written"]["dev"]["file"], create["written"]["dev"]["lines"].split("-")[0]), (create["pages"]["dev"], "1"))
        self.assertEqual((refund["pages"], refund["written"]), (None, {"dev": None, "op": None}))

    def test_briefs_group_flows(self):
        flows = self.load(STATE)["flows"]
        self.change(STATE, flows=[dict(f, group="core") for f in flows] + [{"id": "report", "label": "GET /report", "level": "full", "group": "reports"}])
        self.assertEqual([(b["brief"].split("/")[-1], b["flows"], b["short_only"]) for b in self.tool("briefs", code=0)["briefs"]],
                         [("core.json", ["create", "refund"], False), ("reports.json", ["report"], False)])

    def test_humanize_plan_covers_the_prose_and_the_text_of_the_tables(self):
        self.assemble()
        out = self.tool("humanize-plan", "--skill", "none", code=0)
        plan = self.load(out["plan"])
        texts = {p["text"]: p for p in plan["paragraphs"]}
        intro = texts["Selain itu, aplikasi ini merupakan layanan pembayaran."]
        self.assertEqual((intro["section"], intro["line"]), ("index", 3))
        self.assertLessEqual({"merupakan", "stiff connector"}, set(intro["hints"]))
        self.assertIn("Tidak ada yang disimpan untuk request ini.", texts, "a list item, without its number")
        self.assertFalse([t for t in texts if t.startswith(("#", "@"))])
        strings = {s["facts_path"]: s["text"] for s in plan["facts_strings"]}
        self.assertEqual(strings["config[0].meaning.id"], "Alamat wallet")
        self.assertEqual(strings["flow_details.refund.errors[0].cause.id"], "Caller tidak mengirim body.")
        self.assertIn("glossary[0].id", strings)
        scoped = self.tool("humanize-plan", "--skill", "none", "--scope", "op:app-flow/refund", code=0)
        self.assertEqual((scoped["paragraphs"], scoped["facts_strings"]), (1, 3))

    def test_facts_set_changes_indonesian_text_only(self):
        edits = self.repo.path / "edits.json"
        write_json(edits, [{"facts_path": "config[0].meaning.id", "text": "Alamat layanan wallet"}, {"facts_path": "manual.escalation", "text": "x"}])
        out = self.tool("facts-set", "--edits", str(edits))
        self.assertEqual((out["applied"], len(out["refused"])), (1, 1))
        self.assertIn("Alamat layanan wallet", self.shown("user"))

    def test_the_readme_comes_from_the_start_page_and_the_facts(self):
        self.assemble()
        out = self.tool("readme", code=0)
        self.assertIn("pay/README.md", out["written"])
        readme = (self.repo.path / "pay/README.md").read_text(encoding="utf-8")
        self.assertTrue(readme.startswith("# Pay\n\nPay takes payments. It calls the wallet.\n"), readme)
        self.assertIn("```bash\ngo run ./cmd/server\n```", readme)
        self.assertNotIn("handler.go", readme)
        self.assertIn("| `POST /pay` | Create a payment |", readme)
        self.assertIn("(../docs/pay/pages/dev/index.archify.md)", readme)


class Refactored(PagedApp):
    """What happens to code references and commits when code moves."""

    def test_before_a_rewrite_the_references_follow_the_code(self):
        self.repo.write("pay/handler.go", "// a new line\n// and another\n" + HANDLER)
        self.repo.commit("moved")
        self.assertIn("/-/blob/%s/pay/handler.go#L3-9" % self.sha, self.shown("dev", "create"), "the text is about the old commit")
        state = self.load(STATE)
        docs_tool.move_references(self.repo.path, state, ["app-flow/create"])
        write_json(self.repo.path / STATE, state)
        self.assertIn("`pay/handler.go:5-11`", self.page("dev", "create"))
        self.assertIn("/-/blob/%s/pay/handler.go#L5-11" % self.repo.git("rev-parse", "HEAD"), self.shown("dev", "create"))
        self.assertIn("`pay/handler.go:3-9`", self.page("dev"), "no other section changes")

    def test_a_written_section_gets_the_new_commit(self):
        self.repo.write("pay/other.go", "package handler\n")
        now = self.repo.commit("more")
        state = self.load(STATE)
        docs_tool.record_sections(self.repo.path, state, {"dev:index"})
        self.assertEqual([state["sections"]["dev:index"][k] for k in ("sha", "branch", "run_by")], [now, "main", "Jane Doe"])
        self.assertEqual(state["sections"]["dev:app-flow/create"]["sha"], self.sha)


if __name__ == "__main__":
    unittest.main()
