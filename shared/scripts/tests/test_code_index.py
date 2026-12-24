"""code_index.py on the two example apps in fixtures/, and what the pipeline does with the index."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_docs_tool import Repo, documented_repo  # noqa: E402
from test_pipeline import PIPELINE, FakeAgents, drive, pipe, service_repo  # noqa: E402
import code_index  # noqa: E402
import docs_tool  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def entries(index):
    return {(e["kind"], e["label"], e["function"]) for e in index.entries()}


def functions(trace):
    return [step["function"] for step in trace["steps"]]


class LegacyJava(unittest.TestCase):
    """A jar built by Ant: socket server, message types, telnet menu, handlers named in a table and in a file."""

    @classmethod
    def setUpClass(cls):
        cls.repo = FIXTURES / "legacy-java"
        cls.index = code_index.CodeIndex(cls.repo)
        cls.overview = cls.index.overview()

    def line(self, path, text):
        lines = (self.repo / path).read_text(encoding="utf-8").splitlines()
        return next(n for n, line in enumerate(lines, 1) if text in line)

    def test_every_entry_point(self):
        self.assertEqual({(kind, function) for kind, _, function in entries(self.index)}, {
            ("main", "Main.main"), ("socket", "Gateway.listen"), ("callback", "Gateway.process"),
            ("background", "RetryQueue.run"), ("menu", "AdminMenu.reload"), ("menu", "AdminMenu.stop")})

    def test_an_accepted_socket_is_not_a_call_to_another_system(self):
        self.assertNotIn("calls out", self.overview)

    def test_message_types_are_shown_with_the_value_of_their_constant(self):
        self.assertRegex(self.overview, r"## Selection by `message\.getMTI\(\)` in MessageJob\.run")
        for line in ("- 0400, 0420 ·", "- 0200 ·", "- 0800 ·", "- default ·"):
            self.assertIn(line, self.overview)

    def test_a_branch_that_can_never_run_is_marked(self):
        self.assertEqual(len(re.findall("NEVER REACHED", self.overview)), 1)
        self.assertIn("NEVER REACHED: 31 is already handled above", self.overview)

    def test_handlers_named_in_a_table_and_in_a_config_file(self):
        line = next(l for l in self.overview.splitlines() if "loads the class named by" in l)
        self.assertIn("tables read here: MESSAGE_ROUTE", line)
        self.assertIn("classes that fit: voucher.process.BalanceHandler, voucher.process.RedeemHandler", line)
        self.assertIn("conf/reports.properties:2 `report.daily` → voucher.process.DailyReport", self.overview)

    def test_tables_in_joined_sql_text(self):
        self.assertRegex(self.overview, r"- VOUCHER_LOG · writes src/voucher/data/VoucherDb\.java")
        self.assertRegex(self.overview, r"- PARTNER_FEE · reads src/voucher/data/VoucherDb\.java")

    def test_a_trace_follows_only_the_branch_it_starts_in(self):
        path = "src/voucher/process/MessageJob.java"
        financial = self.index.trace(path, self.line(path, "case REDEEM"))
        network = self.index.trace(path, self.line(path, "case ECHO"))
        self.assertIn("HandlerLoader.find", functions(financial))
        self.assertNotIn("HandlerLoader.find", functions(network))

    def test_no_function_at_the_line(self):
        self.assertIsNone(self.index.trace("src/voucher/Main.java", 1))
        self.assertIsNone(self.index.trace("no/such/File.java", 5))


class GoService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = code_index.CodeIndex(FIXTURES / "go-service")

    def test_routes_carry_the_prefix_of_their_group(self):
        self.assertEqual({(label, function) for kind, label, function in entries(self.index) if kind == "http"}, {
            ("GET /health", "server.main"), ("GET /version", "server.version"), ("GET /count", "server.count"), ("POST /v1/vouchers", "Voucher.Create"),
            ("GET /v1/vouchers/:code", "Voucher.Get"), ("POST /admin/reload", "Voucher.Reload"),
            ("POST /v1/merchants", "Master.CreateMerchant"), ("POST /v1/products", "Master.CreateProduct"), ("POST /v1/notify", "Master.Notify")})

    def test_schedule_worker_and_handler_map(self):
        found = {(kind, function) for kind, _, function in entries(self.index)}
        self.assertIn(("background", "server.main"), found, "a loop in an inline goroutine")
        self.assertLessEqual({("schedule", "Vouchers.Expire"), ("background", "Worker.Run"), ("registered", "Worker.create")}, found)

    def test_what_an_entry_writes_and_calls(self):
        lines = {line.split(" · ")[1]: line for line in self.index.overview().splitlines() if line.startswith("- http")}
        self.assertTrue(lines["POST /v1/vouchers"].endswith(" · writes voucher"), lines["POST /v1/vouchers"])
        self.assertTrue(lines["POST /v1/notify"].endswith(" · calls out: http.Get"), lines["POST /v1/notify"])
        self.assertNotIn("writes", lines["GET /v1/vouchers/:code"])

    def test_the_same_steps_on_another_table_look_alike(self):
        self.assertEqual([[e["label"] for e in group] for group in self.index.similar()], [["POST /v1/merchants", "POST /v1/products"]])

    def test_a_trace_goes_through_an_interface_to_its_implementation(self):
        create = next(e for e in self.index.entries() if e["function"] == "Voucher.Create")
        steps = self.index.trace(create["file"], create["line"])["steps"]
        self.assertTrue(any(s["code"].startswith("internal/store/postgres.go:") for s in steps), steps)


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="docgen-index-"))

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def without_parser(self, script, *args):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update(HOME=str(self.folder), USERPROFILE=str(self.folder))
        return subprocess.run([sys.executable, str(script), *args], capture_output=True, encoding="utf-8", env=env)

    def test_an_ant_app_is_found(self):
        repo = Repo()
        try:
            shutil.copytree(FIXTURES / "legacy-java", repo.path / "gateway")
            repo.commit("code")
            found = json.loads(subprocess.run([sys.executable, str(PIPELINE.parent / "docs_tool.py"), "detect"],
                                              cwd=str(repo.path), capture_output=True, encoding="utf-8").stdout)
            self.assertIn(("gateway", ["java"]), [(c["path"], c["languages"]) for c in found["candidates"]])
        finally:
            repo.cleanup()

    def test_agents_get_the_index_and_each_flow_its_code(self):
        repo = service_repo()
        try:
            agents = FakeAgents()
            original, seen = agents.run, {}

            def run(task):
                for name, found in re.findall(r"^(Code index|Brief): (\S+)$", task["prompt"], re.M):
                    seen[task["subagent_type"], name] = (repo.path / found).read_text(encoding="utf-8")
                original(task)
            agents.run = run
            self.assertEqual(drive(repo.path, pipe(repo.path, "start", "--unattended"), agents)["action"], "done")
            self.assertIn("## Entry points", seen["app-documenter", "Code index"])
            self.assertIn("## Entry points", seen["data-documenter", "Code index"])
            self.assertIn('"code": {', seen["flow-documenter", "Brief"])
        finally:
            repo.cleanup()

    def test_without_the_parser_a_run_stops_or_goes_on_unattended(self):
        if self.without_parser("-c", "import tree_sitter").returncode == 0:
            self.skipTest("this Python has tree-sitter installed for every user")
        repo = service_repo()
        try:
            action = json.loads(self.without_parser(PIPELINE, "start", "--root", str(repo.path)).stdout)
            self.assertEqual(action["action"], "stop")
            self.assertRegex(action["say"], r"code parser: not installed.*setup_check\.py install")
            self.assertFalse((repo.path / "docs").exists())
            action = json.loads(self.without_parser(PIPELINE, "start", "--unattended", "--root", str(repo.path)).stdout)
            self.assertEqual(action["action"], "classify")
        finally:
            repo.cleanup()

    def test_a_brief_without_the_parser_has_no_code(self):
        repo, _ = documented_repo()
        try:
            with mock.patch.object(code_index, "load_parsers", side_effect=code_index.ParserMissing("x")):
                index = docs_tool._code_index(repo.path)
            self.assertIsNone(docs_tool._code_behind(index, "pay/handler.go:3-9"))
            code = docs_tool._code_behind(docs_tool._code_index(repo.path), "pay/handler.go:3-9")
            self.assertTrue(code["start"].startswith("pay/handler.go:"))
        finally:
            repo.cleanup()


if __name__ == "__main__":
    unittest.main()
