"""publish.py against a small fake Open Agent Artifacts: what it publishes, for whom, and what it holds back."""
import base64
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.parse
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from paged import fake_computer, flow_page, read_page, start_page, write_json, write_pages  # noqa: E402
from test_docs_tool import FACTS, STATE, Repo, paged_repo  # noqa: E402
import docs_render  # noqa: E402
import guide_library  # noqa: E402
import workspace_page  # noqa: E402

PUBLISH = Path(__file__).resolve().parents[1] / "publish.py"
PLACES = {"p-user": {"title": "User Guides", "access": "view"}, "p-dev": {"title": "Dev Guides", "access": "none"}}


class FakeLibrary(http.server.BaseHTTPRequestHandler):
    """The endpoints that the client uses, as version 0.8.0 answers them. `server.items`: {id: item}; the published ones have
    their files."""

    def handle_request_(self):
        server, url = self.server, urllib.parse.urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        where, body = url.path.split("/")[3:], json.loads(raw or b"{}")
        if self.headers.get("Authorization") != "Bearer good":
            return self.answer(401, {"error": {"code": "unauthorized"}})
        if server.refuse_next and self.command == "POST":
            server.refuse_next = False
            return self.answer(429, {"error": {"code": "rate_limited"}})
        if where == ["me"]:
            return self.answer(200, {"user": {"name": "dina"}, "workspaces": [{"id": "w1"}]})
        if where == ["workspaces", "w1", "pages"]:
            return self.answer(200, {"pages": [self.listed(item_id) for item_id in server.items]})
        if where == ["workspaces", "w1", "artifacts"]:
            item_id = "a%d" % len(server.items)
            server.items[item_id] = {"title": body["title"], "parent": body["parent_id"], "version": 1, "files": self.files(body)}
            return self.answer(200, {"id": item_id})
        item = server.items[where[1]]
        if where[0] == "pages":
            return self.answer(200, self.listed(where[1]))
        if where[2:] == ["versions"]:
            if body["base_version"] != item["version"] or server.conflict:
                return self.answer(409, {"error": {"code": "version_conflict"}})
            assert body["mode"] == "replace"
            item.update(files=self.files(body), version=item["version"] + 1)
            return self.answer(200, {"seq": item["version"]})
        if where[2:3] == ["files"]:
            content = item["files"].get(where[3])
            return self.answer(404, {"error": {"code": "not_found"}}) if content is None else self.answer(200, json.loads(content))
        self.answer(200, {"live_version": item["version"]})

    do_GET = do_POST = handle_request_

    @staticmethod
    def files(body):
        return {file["path"]: base64.b64decode(file["content_base64"]) for file in body["files"]}

    def listed(self, item_id):
        item = self.server.items[item_id]
        return {"id": item_id, "title": item["title"], "kind": "artifact" if "files" in item else "page", "my_role": item.get("my_role", "editor"),
                "access": item.get("access") or self.server.items[item["parent"]]["access"]}

    def answer(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class PublishCase(unittest.TestCase):
    """The app `pay` in a repo with an origin, all of it merged."""

    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeLibrary)
        self.server.items, self.server.refuse_next, self.server.conflict = json.loads(json.dumps(PLACES)), False, False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        self.env = dict(fake_computer(), NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        self.root = Path(tempfile.mkdtemp(prefix="docgen-publish-"))
        repo, _ = paged_repo()
        repo.git("clean", "-fdq", "docs")          # the page of refund is not committed yet
        self.repo = self.add_repo(repo, "pay")
        self.login()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.root, ignore_errors=True)

    def add_repo(self, repo, name):
        """Move a repo to the workspace folder, and give it an origin that has its commits."""
        origin = self.root / (".%s.git" % name)
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        shutil.move(str(repo.path), str(self.root / name))
        repo.path = self.root / name
        repo.git("remote", "set-url", "origin", str(origin))
        repo.git("push", "-q", "-u", "origin", "main")
        return repo

    def script(self, *args, where=None):
        return subprocess.run([sys.executable, str(PUBLISH), *args], cwd=str(where or self.repo.path), capture_output=True, encoding="utf-8", env=self.env)

    def login(self, token="good"):
        with unittest.mock.patch.object(Path, "home", return_value=Path(self.env["HOME"])), unittest.mock.patch.dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"):
            return guide_library.log_in(self.url + "/", token)

    def publish(self, *args, where=None):
        done = self.script(*args, where=where)
        try:
            return json.loads(done.stdout)
        except ValueError:
            raise AssertionError(done.stdout + done.stderr)

    def item(self, title):
        return next(item for item in self.server.items.values() if item["title"] == title)

    def published(self):
        return [item["title"] for item in self.server.items.values() if "files" in item]

    def page(self, title, page="index"):
        return self.item(title)["files"][page + ".html"].decode()

    def edit(self, guide, page, old, new):
        text = read_page(self.repo.path, "pay", guide, page)
        self.assertIn(old, text)
        write_pages(self.repo.path, "pay", **{"user": {}, "dev": {}, guide: {page: text.replace(old, new)}})


class OneRepo(PublishCase):
    def test_the_server_is_asked_for_once_and_saved(self):
        self.assertEqual(self.publish()["action"], "ask_server")
        done = self.publish("--server", self.url + "/")
        self.assertEqual((done["action"], [Path(p).name for p in done["commit"]]), ("done", ["state.json"]))
        self.assertEqual(self.saved(), {"server": self.url})
        again = self.publish()
        self.assertEqual((again["published"], again["unchanged"], again["commit"]), ([], 2, []))

    def saved(self, **publish):
        path = self.repo.path / "docs/.docgen/state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        if publish:
            write_json(path, dict(state, publish=publish))
        return state.get("publish")

    def test_the_address_of_an_artifact_site_server_is_not_used(self):
        self.saved(server="http://127.0.0.1:1", team="t1")
        self.assertEqual(self.publish()["action"], "ask_server")

    def test_a_token_is_checked_saved_for_this_person_only_and_asked_for_again(self):
        tokens = Path(self.env["HOME"]) / ".app-docs/library-tokens.json"
        if os.name == "posix":
            self.assertEqual(tokens.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.login(" good\n"), "dina")
        with self.assertRaises(guide_library.NeedsLogin):
            self.login("bad")
        self.assertEqual(json.loads(tokens.read_text(encoding="utf-8")), {self.url: "good"}, "a wrong token replaces nothing")
        for content in ({}, {self.url: "revoked"}):
            write_json(tokens, content)
            action = self.publish("--server", self.url)
            self.assertEqual((action["action"], action["again_with"]), ("login", ["--server", self.url]))
            self.assertRegex(action["command"], r"publish\.py login http://127\.0\.0\.1:\d+$")

    def test_each_guide_goes_to_its_place(self):
        self.publish("--server", self.url)
        user, dev = self.item("pay: User Guide"), self.item("pay: Dev Guide")
        self.assertEqual((user["parent"], dev["parent"]), ("p-user", "p-dev"))
        self.assertNotIn("handler.go", " ".join(content.decode() for content in user["files"].values()))

    def test_nothing_is_published_while_a_place_is_not_ready(self):
        place = self.server.items["p-dev"]
        for change, why in (({"access": "workspace"}, 'Every member can read "Dev Guides"'), ({"access": "view"}, "Every member can read"),
                            ({"access": "none", "my_role": "viewer"}, 'can only read "Dev Guides"'), ({"title": "Other"}, 'sees no page with the title "Dev Guides"')):
            place.update(change)
            done = self.publish("--server", self.url)
            self.assertEqual(done["action"], "stop")
            self.assertIn(why, done["say"])
        self.assertEqual(self.published(), [])
        self.assertIsNone(self.saved())

    def test_a_dev_guide_that_everyone_can_read_gets_no_new_text(self):
        self.publish("--server", self.url)
        self.item("pay: Dev Guide")["access"] = "view"
        self.edit("dev", "create", "The body", "The new body")
        done = self.publish("--unmerged", "pay")
        self.assertIn("every member can read", done["failed"][0]["problems"][0])
        self.assertNotIn("The new body", self.page("pay: Dev Guide", "create"))

    def test_a_guide_that_a_person_moved_stays_there(self):
        self.publish("--server", self.url)
        self.server.items["p-pay"] = {"title": "Payments", "access": "view"}
        self.item("pay: User Guide")["parent"] = "p-pay"
        self.edit("user", "create", "Body", "Isi body")
        self.publish("--unmerged", "pay")
        self.assertEqual((self.item("pay: User Guide")["parent"], self.item("pay: User Guide")["version"], len(self.published())), ("p-pay", 2, 2))

    def test_a_colleague_who_published_at_the_same_time_wins(self):
        self.publish("--server", self.url)
        self.server.conflict = True
        self.edit("user", "create", "Body", "Isi body")
        self.assertIn("version_conflict", self.publish("--unmerged", "pay")["failed"][0]["problems"][0])

    def test_text_that_is_not_merged_waits_for_a_yes_and_carries_a_warning(self):
        self.publish("--server", self.url)
        self.repo.git("checkout", "-q", "-b", "fitur")
        self.edit("user", "create", "Body", "Isi body")
        waiting = self.publish()
        self.assertEqual((waiting["unmerged"], waiting["published"]), ([{"repo": "pay", "app": "pay", "branch": "fitur"}], []))
        self.assertNotIn("Isi body", self.page("pay: User Guide", "create"))
        self.assertEqual(len(self.publish("--unmerged", "pay")["published"]), 2)
        self.assertIn("branch fitur dan belum masuk", self.page("pay: User Guide", "create"))
        self.repo.commit("text")
        self.repo.git("push", "-q", "origin", "fitur:main")
        self.assertEqual(self.publish()["unmerged"], [], "the same text is on main now")
        self.assertNotIn("belum masuk", self.page("pay: User Guide", "create"))

    def test_a_changed_table_definition_is_unmerged_text_too(self):
        self.publish("--server", self.url)
        self.repo.git("checkout", "-q", "-b", "fitur")
        self.repo.write("db/schema.sql", "CREATE TABLE A (ID INT);")
        self.assertEqual("pay", self.publish()["unmerged"][0]["app"])

    def test_an_old_checkout_replaces_nothing(self):
        self.publish("--server", self.url)
        old = self.repo.git("rev-parse", "HEAD")
        self.edit("user", "create", "Body", "Isi body")
        self.repo.commit("text")
        self.repo.git("push", "-q")
        self.publish()
        self.repo.git("reset", "-q", "--hard", old)
        self.repo.git("update-ref", "refs/remotes/origin/main", old)        # this computer doesn't know the newer text yet
        done = self.publish("--server", self.url, "--unmerged", "pay")
        self.assertEqual((done["behind"][0]["app"], done["published"]), ("pay", []))
        self.assertIn("Isi body", self.page("pay: User Guide", "create"))

    def test_when_origin_cannot_be_reached_nothing_is_published(self):
        shutil.rmtree(self.root / ".pay.git")
        done = self.publish("--server", self.url)
        self.assertIn("cannot fetch origin", done["failed"][0]["problems"][0])
        self.assertEqual(self.published(), [])

    def test_a_guide_with_a_problem_stays_as_it_was(self):
        self.publish("--server", self.url)
        self.edit("dev", "create", "The body", "BROKEN")
        done = self.publish("--unmerged", "pay")
        self.assertEqual(done["failed"], [{"guide": "pay: Dev Guide", "problems": ["create: line 1: BROKEN"]}])
        self.assertNotIn("BROKEN", self.page("pay: Dev Guide", "create"))

    def test_a_guide_from_another_repo_with_this_title_is_replaced_only_with_a_yes(self):
        self.publish("--server", self.url)
        moved = self.root / ".moved.git"
        (self.root / ".pay.git").rename(moved)
        self.repo.git("remote", "set-url", "origin", str(moved))
        held = self.publish()
        self.assertEqual([(entry["guide"], entry["from"]) for entry in held["title_taken"]], [(name, [str(self.root / ".pay.git")]) for name in ("pay: User Guide", "pay: Dev Guide")])
        self.assertEqual((held["published"], len(self.published())), ([], 2))
        self.assertEqual([entry["new"] for entry in self.publish("--take-over", "pay")["published"]], [False, False])
        self.assertEqual((self.publish()["unchanged"], len(self.published())), (2, 2))

    def test_an_item_that_something_else_published_is_never_replaced(self):
        self.server.items["other"] = {"title": "pay: Dev Guide", "parent": "p-dev", "files": {"index.html": b"x"}, "version": 1}
        done = self.publish("--server", self.url, "--take-over", "pay")
        self.assertEqual([entry["guide"] for entry in done["title_taken"]], ["pay: Dev Guide"])
        self.assertEqual(self.server.items["other"]["files"], {"index.html": b"x"})

    def test_a_renamed_repo_folder_is_still_the_same_app(self):
        self.publish("--server", self.url)
        self.repo.path = self.repo.path.rename(self.root / "pay-2")
        self.assertEqual((self.publish()["unchanged"], len(self.published())), (2, 2))

    def test_the_server_can_ask_to_wait(self):
        self.server.refuse_next = True
        self.assertEqual(len(self.publish("--server", self.url)["published"]), 2)


class Workspace(PublishCase):
    def setUp(self):
        super().setUp()
        other = Repo()
        shutil.copytree(self.repo.path / "docs", other.path / "docs")
        (other.path / "docs/pay").rename(other.path / "docs/wallet")
        for path in (STATE, FACTS):
            (other.path / path).rename(other.path / path.replace("pay", "wallet"))
        write_json(other.path / "docs/.docgen/state.json", {"template_version": 6, "apps": {"wallet": {"root": ".", "stage": "done"}}})
        state = json.loads((other.path / STATE.replace("pay", "wallet")).read_text(encoding="utf-8"))
        write_json(other.path / STATE.replace("pay", "wallet"), dict(state, app_id="wallet", root="."))
        page = flow_page("create", "Meminta uang dari [pay](app:pay) dan [ledger](app:ledger).")
        write_pages(other.path, "wallet", {"index": start_page("user", "Wallet", "Menyimpan saldo."), "create": page},
                    {"index": start_page("dev", "Wallet", "Keeps balances."), "create": flow_page("create", "Asks [pay](app:pay) (`main.go:1`).")})
        other.write("main.go", "package main\n")
        other.write(".env.example", "PAY_URL=http://pay:80\n")
        other.commit("docs")
        self.wallet = self.add_repo(other, "wallet")

    def test_services_link_to_each_other_and_one_page_is_above_them(self):
        done = self.publish("--server", self.url, where=self.root)
        self.assertEqual([entry["guide"] for entry in done["published"]], ["pay: User Guide", "pay: Dev Guide", "wallet: User Guide", "wallet: Dev Guide",
                                                                          "All services: User Guide", "All services: Dev Guide"], "the service that is called comes first")
        address = {entry["guide"]: entry["url"] for entry in done["published"]}
        self.assertIn("dari [pay](%s) dan ledger." % address["pay: User Guide"], self.page("wallet: User Guide", "create"))
        above = self.page("All services: User Guide")
        self.assertRegex(above, r"\| \[wallet\]\(\S+\) \| Menyimpan saldo\. \| \[pay\]\(%s\) \| - \|" % re.escape(address["pay: User Guide"]))
        self.assertEqual(self.item("All services: Dev Guide")["parent"], "p-dev")
        self.assertEqual(self.publish(where=self.root)["unchanged"], 6)

    def test_the_page_above_all_waits_for_every_service_and_loses_none(self):
        self.publish("--server", self.url, where=self.root)
        self.edit("user", "create", "Body", "Isi body")
        self.assertEqual(self.publish(where=self.root)["workspace_waits_for"], ["pay"])
        self.repo.git("checkout", "-q", ".")
        shutil.move(str(self.wallet.path), str(self.root / ".away"))
        done = self.publish(where=self.root)
        self.assertEqual(done["workspace_incomplete"][0], {"guide": "All services: User Guide", "missing_here": ["wallet"]})
        self.assertIn("Menyimpan saldo.", self.page("All services: User Guide"))

    def test_tables_that_services_share_and_the_same_error_of_two(self):
        table = {"name": "FEE", "refresh": {"id": "Restart."}, "ops": {"delete": {"change": "DELETE 1"}}}
        error = {"caller_gets": "`400`", "when": {"en": "a | b", "id": "a"}, "cause": {"id": "Isi <kosong>"}}
        services = [{"service": name, "repo": self.repo.path, "calls": [], "app_state": {"flows": [{"id": "f", "label": "F"}]},
                     "facts": {"data": {"tables": [dict(table, name=owner + "FEE", ops={"delete": {"change": sql}})]}, "flow_details": {"f": {"errors": [error]}, "gone": {"errors": [error]}}}}
                    for name, owner, sql in (("pay", "", "DELETE 1"), ("wallet", "APP.", "DELETE 2"))]
        with unittest.mock.patch.object(docs_render, "start_answer", return_value=("", "", "x")):
            user, dev = (workspace_page.drafts(services, guide, {})["index"] for guide in ("user", "dev"))
        self.assertIn("| `FEE` | `pay`, `wallet` | `pay`: Restart. `wallet`: Restart. | berbeda", user)
        self.assertEqual(user.count("| `400` | Isi \\<kosong> | `pay`, `wallet` |"), 1)
        self.assertIn("| `400` | a \\| b | `pay`, `wallet` |", dev)
        self.assertNotIn("FEE", dev)

    def test_more_than_ten_responses_of_all_services_have_a_page_of_their_own(self):
        errors = [{"caller_gets": "`%d`" % n, "when": {"en": "w", "id": "w"}} for n in range(11)]
        service = {"service": "pay", "repo": self.repo.path, "calls": [], "app_state": {"flows": [{"id": "f", "label": "F"}]}, "facts": {"flow_details": {"f": {"errors": errors}}}}
        with unittest.mock.patch.object(docs_render, "start_answer", return_value=("", "", "x")):
            pages = workspace_page.drafts([service], "user", {})
        self.assertIn("](all-responses.html)", pages["index"])
        self.assertIn("| `10` | w | `pay` |", pages["all-responses"])


class WrittenFrom(PublishCase):
    def test_a_page_names_the_oldest_commit_of_its_text(self):
        state = json.loads((self.repo.path / STATE).read_text(encoding="utf-8"))
        state["sections"]["dev:app-flow/create"].update(sha="b" * 40, date="2026-12-01")
        write_json(self.repo.path / STATE, state)
        self.publish("--server", self.url, "--unmerged", "pay")
        self.assertIn("Written from the code at commit bbbbbbbb (main, 2026-12-01).", self.page("pay: Dev Guide", "create"))
        self.assertIn("ditulis dari kode aplikasi di commit", self.page("pay: User Guide"))


if __name__ == "__main__":
    unittest.main()
