"""Which sections a code change touches: the script's part (drift), and the check by an agent in an update."""
import collections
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
from paged import flow_page, read_page, write_json, write_pages  # noqa: E402
from test_docs_tool import Repo, run  # noqa: E402
from test_pipeline import FakeAgents, drive, pipe, service_repo  # noqa: E402
import code_change  # noqa: E402
import docs_tool  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "go-service"
HANDLER, SERVICE, STORE, MAIN = ("internal/handler/voucher.go", "internal/service/vouchers.go", "internal/store/postgres.go", "cmd/server/main.go")
FILES = [HANDLER, SERVICE, STORE, "config.yaml"]


class Drift(unittest.TestCase):
    """The Go example app with two documented flows: create (HTTP POST) and get (HTTP GET)."""

    def setUp(self):
        self.repo = Repo()
        shutil.copytree(FIXTURE, self.repo.path, dirs_exist_ok=True)
        self.repo.write("config.yaml", "timeout: 30\n")
        self.sha = self.repo.commit("code")
        write_pages(self.repo.path, "shop", {}, {"index": "# shop\n", "create": flow_page("create", "Text"), "other-flows": "# Other\n\n## Get {#get}\n\nText\n"})
        section = {"sha": self.sha, "files": FILES}
        self.state = {"app_id": "shop", "root": ".", "template_version": 6,
                      "flows": [{"id": "create", "label": "POST /v1/vouchers", "entry": HANDLER + ":14", "level": "full"},
                                {"id": "get", "label": "GET /v1/vouchers/:code", "entry": HANDLER + ":20-22", "level": "short"}],
                      "sections": {"dev:index": dict(section, files=["config.yaml"]), "dev:app-flow": dict(section, files=[MAIN]),
                                   "dev:app-flow/create": section, "op:app-flow/create": section, "dev:app-flow/get": section}}
        docs_tool.pin_entries(self.repo.path, self.state, set())
        self.save()
        self.repo.write("docs/.docgen/state.json", json.dumps({"apps": {"shop": {"root": "."}}}))
        self.repo.commit("docs")

    def tearDown(self):
        self.repo.cleanup()

    def save(self):
        self.repo.write("docs/.docgen/apps/shop.json", json.dumps(self.state))

    def drift(self, commit=True, **options):
        if commit:
            self.repo.commit("change")
        proc = subprocess.run([sys.executable, str(Path(docs_tool.__file__)), "drift", "--repo", str(self.repo.path)], capture_output=True, encoding="utf-8", **options)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)["apps"]["shop"]

    def edit(self, path, old, new):
        text = (self.repo.path / path).read_text(encoding="utf-8")
        self.assertIn(old, text)
        self.repo.write(path, text.replace(old, new, 1))

    def touched(self, **options):
        found = self.drift(**options)
        self.assertEqual({k.split(":", 1)[1] for k in found["stale_sections"]} - set(found["to_check"]), set(), "nothing is certain here")
        return {sid: [c["what"] for c in changes] for sid, changes in found["to_check"].items()}

    def test_comments_formatting_and_imports_touch_nothing(self):
        self.edit(HANDLER, "import (", 'import (\n\t"fmt"')
        self.edit(HANDLER, "\tif err := h.vouchers.Create(", "\t// checks the code\n\n\tif err :=   h.vouchers.Create(")
        found = self.drift()
        self.assertTrue(found["up_to_date"], found)

    def test_only_the_flow_that_runs_the_function(self):
        self.edit(HANDLER, "c.Status(400)", "c.Status(422)")
        found = self.drift()
        self.assertEqual(set(found["stale_sections"]), {"dev:app-flow/create", "op:app-flow/create"})
        change, = found["to_check"]["app-flow/create"]
        self.assertEqual((change["path"], change["what"]), (HANDLER, "Voucher.Create"))
        self.assertIn("-\t\tc.Status(400)\n+\t\tc.Status(422)", change["diff"])

    def test_a_function_deep_below_the_flow_through_an_interface(self):
        self.edit(STORE, "INSERT INTO voucher (code)", "INSERT INTO voucher (code, status)")
        self.assertEqual(self.touched(), {"app-flow/create": ["Postgres.Save"]})

    def test_a_one_line_helper(self):
        self.edit(STORE, "row.Scan(&code)", "row.Scan(&code)\n\tcode = limit(code)")
        self.edit(STORE, "func NewPostgres()", "func limit(s string) string { return s[:9] }\n\nfunc NewPostgres()")
        sha = self.repo.commit("code")
        self.state["sections"] = {k: dict(v, sha=sha) for k, v in self.state["sections"].items()}
        self.save()
        self.edit(STORE, "s[:9]", "s[:12]")
        self.assertEqual(self.touched(), {"app-flow/get": ["store.limit"]})

    def test_code_outside_functions_touches_every_flow_with_the_file(self):
        self.edit(SERVICE, "type Vouchers struct {", "const Max = 5\n\ntype Vouchers struct {")
        self.assertEqual(self.touched(), {"app-flow/create": [code_change.OUTSIDE], "app-flow/get": [code_change.OUTSIDE]})

    def test_code_that_no_flow_runs_goes_to_the_list_of_flows(self):
        self.edit(HANDLER, "h.vouchers.Expire()", "h.vouchers.Expire()\n\th.vouchers.Expire()")
        self.assertEqual(self.touched(), {"app-flow": ["Voucher.Reload"]})

    def test_a_cited_function_counts_even_when_the_index_does_not_reach_it(self):
        write_pages(self.repo.path, "shop", {}, {"other-flows": read_page(self.repo.path, "shop", "dev", "other-flows") + "\nReload does this too (`%s:25`).\n" % HANDLER})
        self.edit(HANDLER, "h.vouchers.Expire()", "h.vouchers.Expire()\n\th.vouchers.Expire()")
        self.assertEqual(self.touched(), {"app-flow/get": ["Voucher.Reload"]})

    def test_a_config_file_is_compared_as_a_whole(self):
        self.repo.write("config.yaml", "timeout: 30\n\n")
        self.assertTrue(self.drift()["up_to_date"], "only an empty line")
        self.repo.write("config.yaml", "timeout: 10\n")
        self.assertEqual(self.touched(), {sid: ["the file"] for sid in ("index", "app-flow/create", "app-flow/get")})

    def test_the_entry_is_followed_when_the_code_moves(self):
        self.edit(HANDLER, "type Voucher struct {", "type Extra struct {\n\ta, b, c string\n}\n\n// more\n// lines\n\ntype Voucher struct {")
        self.edit(HANDLER, "c.JSON(200", "c.JSON(201")
        touched = self.touched()
        self.assertEqual(set(touched["app-flow/get"]), {"Voucher.Get", code_change.OUTSIDE})
        self.assertEqual(touched["app-flow/create"], [code_change.OUTSIDE])
        self.assertEqual(docs_tool.entries_now(self.repo.path, self.state, self.state["flows"][1]), [HANDLER + ":27-29"])

    def test_without_a_known_version_both_places_of_the_entry_count(self):
        for flow in self.state["flows"]:
            del flow["entry_at"]
        self.save()
        self.edit(HANDLER, "type Voucher struct {", "type Extra struct {\n\ta, b, c string\n}\n\n// more\n// lines\n\ntype Voucher struct {")
        self.edit(HANDLER, "c.JSON(200", "c.JSON(201")
        self.assertIn("Voucher.Get", self.touched()["app-flow/get"])

    def test_a_deleted_or_renamed_entry_is_certain_and_reaches_the_app_agent(self):
        self.edit(HANDLER, ") Get(", ") Fetch(")
        found = self.drift()
        self.assertLessEqual({"dev:app-flow", "dev:app-flow/get"}, set(found["stale_sections"]))
        self.assertEqual(list(found["to_check"]), ["app-flow/create"], "a function that is gone can matter to any flow of the file")

    def test_a_new_entry_point_in_a_new_file(self):
        self.repo.write("internal/handler/refund.go", 'package handler\n\nimport "net/http"\n\nfunc init() { http.HandleFunc("POST /refund", refund) }\n\nfunc refund(w http.ResponseWriter, r *http.Request) {}\n')
        found = self.drift()
        self.assertEqual(list(found["stale_sections"]), ["dev:app-flow"])
        self.assertIn("new entry point POST /refund", found["stale_sections"]["dev:app-flow"][0])

    def test_a_large_change_is_not_checked_first(self):
        self.edit(HANDLER, "c.Status(400)", "\n".join("c.Status(%d)" % n for n in range(code_change.BIG_CHANGE + 1)))
        found = self.drift()
        self.assertEqual((set(found["stale_sections"]), found["to_check"]), ({"dev:app-flow/create", "op:app-flow/create"}, {}))

    def test_an_uncommitted_change(self):
        self.edit(HANDLER, "c.Status(400)", "c.Status(422)")
        self.assertEqual(self.touched(commit=False), {"app-flow/create": ["Voucher.Create"]})

    def test_after_a_squash_merge_the_recorded_files_are_compared(self):
        run(self.repo.path, "stamp", "--repo", str(self.repo.path), "--app-state", "docs/.docgen/apps/shop.json", code=0)
        state = json.loads((self.repo.path / "docs/.docgen/apps/shop.json").read_text(encoding="utf-8"))
        for section in state["sections"].values():
            section["sha"] = section["blobs_at"] = "0" * 40
        self.state = state
        self.save()
        self.edit(STORE, "INSERT INTO voucher (code)", "INSERT INTO voucher (code, status)")
        self.assertEqual(self.touched(), {"app-flow/create": ["Postgres.Save"]})

    def test_without_the_parser_whole_files_are_compared(self):
        env = dict(os.environ, HOME=str(self.repo.path / "nohome"), USERPROFILE=str(self.repo.path / "nohome"))
        env.pop("PYTHONPATH", None)
        if subprocess.run([sys.executable, "-c", "import tree_sitter"], env=env, capture_output=True).returncode == 0:
            self.skipTest("this Python has tree-sitter installed for every user")
        self.edit(HANDLER, "c.Status(400)", "c.Status(422)")
        self.assertEqual(self.touched(env=env), {"app-flow/create": ["the file"], "app-flow/get": ["the file"]})

    def test_what_was_checked_is_not_checked_again(self):
        self.edit(HANDLER, "c.Status(400)", "c.Status(422)")
        self.repo.commit("change")
        for section in self.state["sections"].values():
            section["checked"] = {HANDLER: docs_tool.blob_at(self.repo.path, "HEAD", HANDLER)}
        self.save()
        self.assertTrue(self.drift()["up_to_date"])
        self.edit(HANDLER, "c.Status(422)", "c.Status(409)")
        change, = self.drift()["to_check"]["app-flow/create"]
        self.assertIn("-\t\tc.Status(422)", change["diff"], "compared with the version that was checked")


class Lines(unittest.TestCase):
    def test_moved_line(self):
        old = "a\nb\nc\nd\n"
        for new, line, expected in (("x\ny\na\nb\nc\nd\n", 2, 4), ("a\nc\nd\n", 3, 2), ("a\nB\nc\nd\n", 2, 2), ("a\nd\n", 4, 2), (old, 3, 3)):
            self.assertEqual(code_change.moved_line(old, new, line), expected, (new, line))

    def test_java_overloads_and_text_in_strings(self):
        try:
            parsers = code_change.code_index.load_parsers()
        except code_change.code_index.ParserMissing:
            self.skipTest("no parser")
        source = 'class A {\n  int f(int a) { return 1; }\n  int f(String a) { log("x"); return 2; }\n}\n'
        base = code_change._File("A.java", source, parsers).tokens
        for changed in (source.replace("return 2", "return 3"), source.replace('"x"', '"y"')):
            self.assertNotEqual(code_change._File("A.java", changed, parsers).tokens, base)
        self.assertEqual(code_change._File("A.java", source.replace("{ return 1; }", "{ /* one */\n return 1;\n }"), parsers).tokens, base)


class CheckedAgents(FakeAgents):
    """The checker answers from `verdicts`: {section id: changed}. Without verdicts it writes nothing."""

    def __init__(self, verdicts=None):
        super().__init__()
        self.verdicts, self.checked, self.prompts = verdicts, [], []

    def run(self, task):
        self.prompts.append((task["subagent_type"], task["prompt"]))
        super().run(task)

    def change_checker(self, repo, app, prompt):
        plan = json.loads((repo / prompt.split("Changes and sections: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        self.checked += [s["section"] for s in plan["sections"]]
        if self.verdicts is not None:
            results = [{"section": s["section"], "changed": self.verdicts[s["section"]], "reason": "because of " + s["section"]} for s in plan["sections"]]
            (repo / prompt.split("Write results to: ", 1)[1].splitlines()[0]).write_text(json.dumps({"results": results}), encoding="utf-8")


class Update(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="docgen-change-"))
        self.root = self.tmp / "shop"
        shutil.move(str(service_repo().path), self.root)
        self.assertEqual(self.go(FakeAgents())["action"], "done")
        self.change("payment created", "payment made")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def go(self, agents):
        return drive(self.root, pipe(self.root, "start", "--unattended"), agents)

    def change(self, old, new):
        path = self.root / "handler.go"
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")
        for args in (("add", "-A"), ("commit", "-q", "-m", "change")):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def drafts(self):
        return {p.relative_to(self.root / "docs/shop/pages").as_posix(): p.read_text(encoding="utf-8") for p in (self.root / "docs/shop/pages").glob("*/*.md")}

    def kinds(self, agents):
        return [k for k, _ in agents.calls]

    def test_a_change_that_does_not_matter_rewrites_nothing_and_is_not_checked_again(self):
        before = self.drafts()
        verdicts = collections.defaultdict(bool)
        agents = CheckedAgents(verdicts)
        action = self.go(agents)
        self.assertEqual((action["action"], self.kinds(agents)), ("done", ["change-checker"]), action)
        self.assertIn("app-flow/create", agents.checked)
        self.assertIn("`app-flow/create` stays: because of app-flow/create", action["say"])
        self.assertEqual(self.drafts(), before)
        second = CheckedAgents(verdicts)
        self.go(second)
        self.assertEqual(second.checked, [])
        self.change("invalid request", "bad request")
        self.go(second)
        self.assertIn("app-flow/create", second.checked, "a new change is checked")

    def test_only_a_flow_changed_so_the_app_agent_does_not_run(self):
        agents = CheckedAgents()
        agents.verdicts = collections.defaultdict(bool, {"app-flow/create": True})
        action = self.go(agents)
        self.assertEqual(action["action"], "done", action)
        self.assertNotIn("app-documenter", self.kinds(agents))
        self.assertIn("page-writer", self.kinds(agents))
        prompt = next(p for k, p in agents.prompts if k == "page-writer")
        plan = prompt.split("(`changes` per section): ", 1)[1].splitlines()[0]
        self.assertIn("payment made", (self.root / plan).read_text(encoding="utf-8"))
        flow = json.loads((self.root / "docs/.docgen/apps/shop.json").read_text(encoding="utf-8"))["flows"][0]
        self.assertEqual(flow["entry_at"]["entry"], flow["entry"])

    def test_a_small_change_rewrites_only_the_pages_that_it_touches(self):
        state_file = self.root / "docs/.docgen/apps/shop.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        refund = {"id": "refund", "label": "POST /refund", "effects": ["money"], "level": "full", "group": "core", "entry": "handler.go:11"}
        record = dict(state["sections"]["dev:app-flow/create"], files=["handler.go"])
        write_json(state_file, dict(state, flows=state["flows"] + [refund], sections=dict(state["sections"], **{"dev:app-flow/refund": record, "op:app-flow/refund": record})))
        page = flow_page("refund", "Pays back (`handler.go:11`).")
        write_pages(self.root, "shop", {"refund": page}, {"refund": page})
        self.change("payment made", "payment was made")
        before = self.drafts()
        agents = CheckedAgents(collections.defaultdict(bool, {"app-flow/create": True}))
        written = agents.page_writer

        def page_writer(repo, app, prompt):
            written(repo, app, prompt)
            write_pages(repo, app, {"create": flow_page("create", "Teks yang baru.")}, {"create": flow_page("create", "The new text (`handler.go:3`).")})
        agents.page_writer = page_writer
        action = self.go(agents)
        self.assertEqual(action["action"], "done", action)
        self.assertNotIn("app-flow/refund", agents.checked, "the change is in another function")
        after = self.drafts()
        self.assertEqual({page for page in after if after[page] != before.get(page)}, {"user/create.archify.md", "dev/create.archify.md"})
        now = json.loads(state_file.read_text(encoding="utf-8"))["sections"]
        self.assertEqual({key for key in now if now[key]["sha"] != record["sha"]}, {"dev:app-flow/create", "op:app-flow/create"})

    def test_no_answer_means_a_rewrite(self):
        agents = CheckedAgents()
        action = self.go(agents)
        self.assertEqual(action["action"], "done", action)
        self.assertIn("page-writer", self.kinds(agents))
        self.assertIn("the change check wrote no results", action["say"])


if __name__ == "__main__":
    unittest.main()
