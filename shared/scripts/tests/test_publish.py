"""publish.py against a small fake artifact-site: what it publishes, for whom, and what it holds back."""
import http.server
import json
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
import workspace_page  # noqa: E402

PUBLISH = Path(__file__).resolve().parents[1] / "publish.py"
TEAM = {"id": "t1", "name": "Developers"}


class FakeSite(http.server.BaseHTTPRequestHandler):
    """The endpoints that the client uses, as version 0.6.1 answers them. `server.sites`: {slug: {title, files, version, ...}}."""

    def handle_request_(self):
        server, url = self.server, urllib.parse.urlsplit(self.path)
        query, raw = urllib.parse.parse_qs(url.query), self.rfile.read(int(self.headers.get("Content-Length") or 0))
        where, call = url.path.split("/")[2:], "%s %s" % (self.command, url.path)
        server.calls.append(call)
        if call == "POST /api/device/start":
            return self.answer(200, {"user_message": "open the link", "device_code": "d", "interval": 0})
        if call == "POST /api/device/poll":
            return self.answer(200, {"status": "approved", "token": "good"})
        if self.headers.get("Authorization") != "Bearer good":
            return self.answer(401, {"error": "Token unknown"})
        if server.refuse_next and self.command == "POST":
            server.refuse_next = False
            return self.answer(429, {"error": "Too many requests"})
        if call == "GET /api/tenants":
            return self.answer(200, {"tenants": [{"id": "init", "name": "init"}] + server.teams})
        if call == "GET /api/me/sites":
            return self.answer(200, {"owned": [{"slug": slug, "title": site["title"]} for slug, site in server.sites.items()], "collaborating": []})
        if where[0] == "uploads":
            return self.upload(where, query, raw)
        if call == "POST /api/authorization/bindings":
            body = json.loads(raw)
            server.sites[body["resource"]["id"]]["roles"] = [{"subject": body["subject"], "roleId": body["roleId"]}]
            return self.answer(200, {})
        if where[0] == "authorization":
            return self.answer(200, {"bindings": server.sites[query["resourceId"][0]]["roles"]})
        site = server.sites[where[1]]
        if where[2:] == ["text"]:
            text = site["files"].get(query["file"][0])
            return self.answer(200, {"text": text.decode(), "versionId": site["version"]}) if text else self.answer(404, {"error": "file not found"})
        if where[2:] == ["main-sharing"]:
            site["readers"] = json.loads(raw)["policy"]["audience"]
            return self.answer(200, {})
        self.answer(200, {"site": {"id": where[1]}})

    do_GET = do_POST = do_PUT = handle_request_

    def upload(self, where, query, raw):
        server = self.server
        if len(where) == 1:
            server.uploads.append(dict(json.loads(raw), files={}, team=self.headers.get("X-Artifact-Tenant")))
            return self.answer(201, {"versionId": str(len(server.uploads) - 1)})
        upload = server.uploads[int(where[1])]
        if self.command == "PUT":
            upload["files"][urllib.parse.unquote("/".join(where[3:]))] = raw
            return self.answer(200, {})
        if self.command == "POST":
            slug = upload.get("slug") or "s%d" % len(server.sites)
            site = server.sites.setdefault(slug, {"title": upload.get("title"), "roles": [], "readers": None, "version": None, "team": upload["team"]})
            expected = query.get("expected_version", [None])[0]
            upload["done"] = {"status": "failed", "error": "Version conflict"} if expected != site["version"] else {"status": "completed", "result": {"slug": slug}}
            if expected == site["version"]:
                site.update(files=upload["files"], version="v" + where[1])
            return self.answer(202, {"status": "queued"})
        self.answer(200, upload["done"])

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
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
        self.server.sites, self.server.uploads, self.server.calls, self.server.teams, self.server.refuse_next = {}, [], [], [TEAM], False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        self.env = dict(fake_computer(), NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        self.env.pop("XDG_CONFIG_HOME", None)
        self.root = Path(tempfile.mkdtemp(prefix="docgen-publish-"))
        self.repo = self.add_repo(paged_repo()[0], "pay")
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

    def login(self):
        self.assertIn("Logged in", self.script("login", self.url).stdout)

    def publish(self, *args, where=None):
        done = self.script(*args, where=where)
        try:
            return json.loads(done.stdout)
        except ValueError:
            raise AssertionError(done.stdout + done.stderr)

    def site(self, title):
        return next(site for site in self.server.sites.values() if site["title"] == title)

    def page(self, title, page="index"):
        return self.site(title)["files"][page + ".html"].decode()

    def edit(self, guide, page, old, new):
        text = read_page(self.repo.path, "pay", guide, page)
        self.assertIn(old, text)
        write_pages(self.repo.path, "pay", **{"user": {}, "dev": {}, guide: {page: text.replace(old, new)}})


class OneRepo(PublishCase):
    def test_questions_come_one_after_the_other_and_the_answers_are_saved(self):
        self.server.teams.append({"id": "t2", "name": "Operators"})
        self.assertEqual(self.publish()["action"], "ask_server")
        asked = self.publish("--server", self.url + "/")
        self.assertEqual((asked["action"], asked["teams"], asked["again_with"]), ("ask_team", ["Developers", "Operators"], ["--server", self.url]))
        done = self.publish(*asked["again_with"], "--team", "Developers")
        self.assertEqual((done["action"], [Path(p).name for p in done["commit"]]), ("done", ["state.json"]))
        self.assertEqual(json.loads((self.repo.path / "docs/.docgen/state.json").read_text(encoding="utf-8"))["publish"], {"server": self.url, "team": "t1"})
        again = self.publish()
        self.assertEqual((again["published"], again["unchanged"], again["commit"]), ([], 2, []))

    def test_without_a_login_or_a_team(self):
        shutil.rmtree(Path(self.env["HOME"]) / ".config")
        action = self.publish("--server", self.url)
        self.assertEqual((action["action"], action["again_with"]), ("login", ["--server", self.url]))
        self.assertRegex(action["command"], r"publish\.py login http://127\.0\.0\.1:\d+$")
        self.login()
        del self.server.teams[:]
        self.assertIn("in no team", self.publish("--server", self.url)["say"])

    def test_only_the_team_gets_the_dev_guide(self):
        self.publish("--server", self.url)
        user, dev = self.site("pay: User Guide"), self.site("pay: Dev Guide")
        self.assertEqual((user["readers"], dev["readers"]), ("login", "private"))
        for site in (user, dev):
            self.assertEqual((site["team"], site["roles"]), ("t1", [{"subject": {"type": "tenant", "id": "t1"}, "roleId": "editor"}]))
        self.assertNotIn("handler.go", " ".join(content.decode() for content in user["files"].values()))

    def test_access_that_a_person_changed_stays(self):
        self.publish("--server", self.url)
        self.site("pay: User Guide")["readers"] = "tenant"
        self.edit("user", "create", "Body", "Isi body")
        self.publish("--unmerged", "pay")
        self.assertEqual(self.site("pay: User Guide")["readers"], "tenant")

    def test_a_site_that_an_interrupted_run_left_closed_is_opened(self):
        self.publish("--server", self.url)
        self.site("pay: User Guide").update(roles=[], readers="private")
        self.edit("user", "create", "Body", "Isi body")
        self.publish("--unmerged", "pay")
        self.assertEqual(self.site("pay: User Guide")["readers"], "login")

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
        self.assertEqual(self.server.sites, {})

    def test_a_guide_with_a_problem_stays_as_it_was(self):
        self.publish("--server", self.url)
        self.edit("dev", "create", "The body", "BROKEN")
        done = self.publish("--unmerged", "pay")
        self.assertEqual(done["failed"], [{"guide": "pay: Dev Guide", "problems": ["create: line 1: BROKEN"]}])
        self.assertNotIn("BROKEN", self.page("pay: Dev Guide", "create"))

    def test_a_site_from_another_repo_with_this_title_is_replaced_only_with_a_yes(self):
        self.publish("--server", self.url)
        moved = self.root / ".moved.git"
        (self.root / ".pay.git").rename(moved)
        self.repo.git("remote", "set-url", "origin", str(moved))
        held = self.publish()
        self.assertEqual([(entry["guide"], entry["from"]) for entry in held["title_taken"]], [(name, [str(self.root / ".pay.git")]) for name in ("pay: User Guide", "pay: Dev Guide")])
        self.assertEqual((held["published"], len(self.server.sites)), ([], 2))
        self.assertEqual([entry["new"] for entry in self.publish("--take-over", "pay")["published"]], [False, False])
        self.assertEqual((self.publish()["unchanged"], len(self.server.sites)), (2, 2))

    def test_a_site_that_something_else_published_is_never_replaced(self):
        self.server.sites["other"] = {"title": "pay: Dev Guide", "files": {"index.html": b"x"}, "version": "v", "roles": []}
        done = self.publish("--server", self.url, "--take-over", "pay")
        self.assertEqual([entry["guide"] for entry in done["title_taken"]], ["pay: Dev Guide"])
        self.assertEqual(self.server.sites["other"]["files"], {"index.html": b"x"})

    def test_a_renamed_repo_folder_is_still_the_same_app(self):
        self.publish("--server", self.url)
        self.repo.path = self.repo.path.rename(self.root / "pay-2")
        self.assertEqual((self.publish()["unchanged"], len(self.server.sites)), (2, 2))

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
        self.assertEqual(self.site("All services: Dev Guide")["readers"], "private")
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
            user, dev = (workspace_page.draft(services, guide, {}) for guide in ("user", "dev"))
        self.assertIn("| `FEE` | `pay`, `wallet` | `pay`: Restart. `wallet`: Restart. | berbeda", user)
        self.assertEqual(user.count("| `400` | Isi \\<kosong> | `pay`, `wallet` |"), 1)
        self.assertIn("| `400` | a \\| b | `pay`, `wallet` |", dev)
        self.assertNotIn("FEE", dev)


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
