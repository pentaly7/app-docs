"""sync.py against a small fake Docmost: what it publishes, what it holds back, and what it remembers."""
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_docs_tool import documented_repo  # noqa: E402
import docmost  # noqa: E402

SYNC = Path(__file__).resolve().parents[1] / "sync.py"


class FakeDocmost(http.server.BaseHTTPRequestHandler):
    """Keeps pages in memory; turns headings, images and lines of markdown into the nodes sync looks at."""

    def do_GET(self):
        self.do_POST()

    def do_POST(self):
        server, path = self.server, self.path.replace("/api", "", 1)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path != "/auth/login" and "authToken=good" not in (self.headers.get("Cookie") or ""):
            return self.answer(401, {})
        if path == "/files/upload":
            page = re.search(rb'name="pageId"\r\n\r\n(.+?)\r\n', raw).group(1).decode()
            server.uploads.append(page)
            return self.answer(200, {"id": "file%d" % len(server.uploads), "fileName": "d.svg"})
        body = json.loads(raw or b"{}")
        if path == "/auth/login":
            good = body["password"] == "right"
            cookies = ["LB=node1; Path=/", "authToken=good; Path=/; HttpOnly"] if good else []
            return self.answer(200 if good else 401, {"data": None}, cookies)
        if path == "/spaces/info":
            return self.answer(200, {"data": {"id": "space-id"}})
        if path == "/pages/create":
            page = {"id": "id%d" % len(server.pages), "slugId": "slug%d" % len(server.pages), "title": body["title"],
                    "parent": body.get("parentPageId"), "content": None, "deletedAt": None}
            server.pages.append(page)
            return self.answer(200, {"data": page})
        if path == "/pages/sidebar-pages":
            return self.answer(200, {"data": {"items": [p for p in server.pages if p["parent"] == body.get("pageId") and not p["deletedAt"]],
                                              "meta": {"nextCursor": None}}})
        page = next((p for p in server.pages if body["pageId"] in (p["id"], p["slugId"])), None)
        if page is None:
            return self.answer(404, {"message": "Page not found"})
        if path == "/pages/update":
            page.update(title=body["title"], markdown=body["content"], content={"type": "doc", "content": self.nodes(body["content"])})
        elif path == "/pages/delete":
            page["deletedAt"] = "now"
        self.answer(200, {"data": page})

    @staticmethod
    def nodes(markdown):
        out = []
        for line in markdown.splitlines():
            image = re.match(r'<img src="([^"]+)"', line)
            if image:
                out.append({"type": "image", "attrs": {"src": image.group(1)}})
            elif line and not line.startswith("<!--"):
                out.append({"type": "heading" if re.match("#{1,6} ", line) else "paragraph", "content": [{"type": "text", "text": line}]})
        return out

    def answer(self, status, payload, cookies=()):
        data = json.dumps(payload).encode()
        self.send_response(status)
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class SyncCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="docgen-home-"))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeDocmost)
        self.server.pages, self.server.uploads = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_port
        self.root_url = self.base + "/s/ops"
        self.save_session("good")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.home, ignore_errors=True)

    def save_session(self, token):
        folder = self.home / ".app-docs"
        folder.mkdir(exist_ok=True)
        (folder / "docmost-sessions.json").write_text(json.dumps({self.base: token}), encoding="utf-8")

    def sync(self, folder, *args):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), NO_PROXY="127.0.0.1")
        proc = subprocess.run([sys.executable, str(SYNC), "--root", str(folder), *args], capture_output=True, encoding="utf-8", env=env)
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise AssertionError("not JSON:\n%s\n%s" % (proc.stdout, proc.stderr))

    def published(self, title):
        return next(p for p in self.server.pages if p["title"] == title and not p["deletedAt"])


class OneRepo(SyncCase):
    def setUp(self):
        super().setUp()
        self.repo, _ = documented_repo()
        self.guide = self.repo.path / "docs/pay/operator-guide.md"
        self.state = self.repo.path / "docs/.docgen/state.json"

    def tearDown(self):
        self.repo.cleanup()
        super().tearDown()

    def run_sync(self, *args):
        return self.sync(self.repo.path, *args)

    def add(self, text):
        self.guide.write_text(self.guide.read_text(encoding="utf-8") + text, encoding="utf-8")

    def change_docmost_state(self, change):
        state = json.loads(self.state.read_text(encoding="utf-8"))
        change(state["docmost"])
        self.state.write_text(json.dumps(state), encoding="utf-8")

    def test_first_run_asks_for_the_url_then_publishes_the_user_guide_only(self):
        self.assertEqual(self.run_sync()["action"], "ask_root_url")
        out = self.run_sync("--root-url", self.root_url)
        self.assertEqual([p["title"] for p in out["created"]], ["Pay"])
        text = self.published("Pay")["markdown"]
        self.assertNotIn("CreatePayment", text, "no Dev Guide text")
        self.assertNotIn("docgen:", text)
        self.assertFalse(text.startswith("# "), "Docmost shows the title itself")
        self.assertEqual(out["commit"], [str(self.state.resolve())])
        self.assertEqual(self.run_sync()["unchanged"], 1, "nothing changed, nothing sent")

    def test_a_wrapped_paragraph_is_one_line_in_docmost(self):
        """Docmost turns every line break into a visible one; GitLab shows a single one as a space."""
        self.add("\n".join([
            "", "## Contoh", "> generated at `abc1234` on `main`, 2026-12-26, run by Jane Doe", "Dipakai oleh tim", "operasional.", "",
            "Baris satu  ", "baris dua", "", "- butir panjang", "  yang lanjut", "- butir dua", "",
            "| A |", "|---|", "| 1 |", "<!-- docgen:render id=\"x\" -->", "", "<!-- /docgen:render -->", "",
            "> `a`: generated at `abc1234`", "> `b`: generated at `abc1235`", "",
            "    kode satu", "    kode dua", "", "```bash", "make run", "", "", "make <stop>", "```", "Sesudah kode.", ""]))
        self.run_sync("--root-url", self.root_url)
        self.assertEqual(self.published("Pay")["markdown"].split("## Contoh\n")[1].splitlines(), [
            "> generated at `abc1234` on `main`, 2026-12-26, run by Jane Doe", "", "Dipakai oleh tim operasional.", "",
            "Baris satu  ", "baris dua", "", "- butir panjang yang lanjut", "- butir dua", "",
            "| A |", "|---|", "| 1 |", "",
            "> `a`: generated at `abc1234`", "> `b`: generated at `abc1235`", "",
            "    kode satu", "    kode dua", "", "<pre><code class=\"language-bash\">make run", "", "", "make &lt;stop&gt;</code></pre>", "Sesudah kode."])

    def test_text_next_to_a_diagram_gets_no_stray_break(self):
        (self.repo.path / "docs/pay/a.drawio.svg").write_text("<svg/>", encoding="utf-8")
        self.add("\nTeks:\n![Alur](a.drawio.svg)\nSesudahnya.\n")
        self.run_sync("--root-url", self.root_url)
        self.assertIn('Teks:\n\n<img src="/api/files/file1/d.svg" alt="Alur">\n\nSesudahnya.', self.published("Pay")["markdown"])

    def test_no_session_and_expired_session_give_the_login_command(self):
        for token in (None, "expired"):
            self.save_session(token)
            out = self.run_sync("--root-url", self.root_url)
            self.assertEqual(out["action"], "login")
            self.assertIn("sync.py login " + self.root_url, out["command"])
        self.assertEqual(self.server.pages, [])

    def test_dry_run_sends_nothing(self):
        self.save_session(None)
        out = self.run_sync("--root-url", self.root_url, "--dry-run")
        self.assertEqual([p["title"] for p in out["to_publish"]], ["Pay"])
        self.assertEqual(self.server.pages, [])

    def test_a_diagram_is_uploaded_when_it_changes_and_only_then(self):
        svg = self.repo.path / "docs/pay/diagrams/create.flow.drawio.svg"
        svg.parent.mkdir(parents=True)
        svg.write_text("<svg/>", encoding="utf-8")
        self.add("\n![Create: flowchart](diagrams/create.flow.drawio.svg)\n")
        self.run_sync("--root-url", self.root_url)
        self.assertIn('<img src="/api/files/file1/d.svg" alt="Create: flowchart">', self.published("Pay")["markdown"])
        self.add("\nTambahan.\n")
        self.assertEqual(len(self.run_sync()["updated"]), 1)
        self.assertEqual(len(self.server.uploads), 1, "text changed, diagram didn't")
        svg.write_text("<svg><g/></svg>", encoding="utf-8")
        self.assertEqual(len(self.run_sync()["updated"]), 1, "a changed diagram changes the page")
        self.assertIn("file2", self.published("Pay")["markdown"])

    def test_a_missing_diagram_file_fails_the_page_before_anything_is_sent(self):
        self.add("\n![x](diagrams/gone.drawio.svg)\n")
        out = self.run_sync("--root-url", self.root_url)
        self.assertIn("diagrams/gone.drawio.svg", out["failed"][0]["reason"])
        self.assertEqual(self.server.pages, [])

    def test_a_page_whose_address_never_reached_this_branch_is_found_by_title(self):
        self.run_sync("--root-url", self.root_url)
        self.change_docmost_state(lambda d: d.pop("pages"))
        out = self.run_sync()
        self.assertEqual((len(out["created"]), len(out["updated"])), (0, 1))
        self.assertEqual(len(self.server.pages), 1)

    def test_a_page_someone_made_with_the_same_title_is_left_alone(self):
        self.server.pages.append({"id": "mine", "slugId": "mine", "title": "Pay", "parent": None, "deletedAt": None,
                                  "content": {"type": "doc", "content": [{"type": "text", "text": "Catatan pribadi"}]}})
        out = self.run_sync("--root-url", self.root_url)
        self.assertEqual(len(out["title_taken"]), 1)
        self.assertNotIn("markdown", self.server.pages[0])

    def test_newer_text_in_docmost_is_only_replaced_when_told_to(self):
        self.run_sync("--root-url", self.root_url)
        self.published("Pay")["content"] = {"type": "doc", "content": [{"type": "text", "text": "generated at "}, {"type": "text", "text": "deadbee"}]}
        self.add("\nTeks lama.\n")
        out = self.run_sync()
        self.assertEqual(out["newer_in_docmost"][0]["missing_here"], ["commit deadbee"])
        self.assertNotIn("Teks lama.", self.published("Pay")["markdown"])
        self.assertEqual(len(self.run_sync("--overwrite", out["newer_in_docmost"][0]["url"])["updated"]), 1)
        self.assertIn("Teks lama.", self.published("Pay")["markdown"])

    def test_orphans_are_listed_and_trashed_only_when_told_to(self):
        self.run_sync("--root-url", self.root_url)
        self.server.pages.append({"id": "old", "slugId": "old", "title": "Gone", "parent": None, "deletedAt": None, "content": None})
        url = self.root_url + "/p/gone-old"
        self.change_docmost_state(lambda d: d["pages"].update({"gone-app": {"url": url}}))
        self.assertEqual([o["url"] for o in self.run_sync()["orphans"]], [url])
        self.assertIsNone(self.server.pages[1]["deletedAt"])
        self.assertEqual(self.run_sync("--trash", url)["trashed"], [url])
        self.assertEqual(self.server.pages[1]["deletedAt"], "now")
        self.assertEqual(self.run_sync()["orphans"], [])

    def test_a_split_guide_hangs_under_the_app_page(self):
        folder = self.repo.path / "docs/pay/operator"
        folder.mkdir()
        (folder / "00-index.md").write_text("# Pay: User Guide\n\nDaftar isi.\n", encoding="utf-8")
        (folder / "01-setup.md").write_text('# Setup\n\n<!-- docgen:section id="setup" -->\n## Setup\n\nTeks.\n', encoding="utf-8")
        app_file = self.repo.path / "docs/.docgen/apps/pay.json"
        app = json.loads(app_file.read_text(encoding="utf-8"))
        app["docs"]["operator"] = "docs/pay/operator"
        app_file.write_text(json.dumps(app), encoding="utf-8")
        self.run_sync("--root-url", self.root_url)
        self.assertEqual(self.published("Setup")["parent"], self.published("Pay")["id"])
        self.assertIn("Daftar isi.", self.published("Pay")["markdown"])


class Workspace(SyncCase):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="docgen-ws-"))
        for name in ("shop", "wallet"):
            repo, _ = documented_repo()
            repo.git("remote", "set-url", "origin", "git@gitlab.example.com:team/%s.git" % name)
            shutil.move(str(repo.path), self.root / name)
            for guide in ("dev-guide.md", "operator-guide.md"):
                path = self.root / name / "docs/pay" / guide
                path.write_text(path.read_text(encoding="utf-8").replace("# Pay:", "# %s:" % name.title(), 1), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)
        super().tearDown()

    def test_one_run_publishes_every_repo_with_links_in_both_directions(self):
        for name, other in (("shop", "wallet"), ("wallet", "shop")):
            guide = self.root / name / "docs/pay/operator-guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\nLihat [%s](https://gitlab.example.com/team/%s/-/blob/main/docs/pay/operator-guide.md#setup).\n"
                             "Kode: [handler](https://gitlab.example.com/team/shop/-/blob/main/pay/handler.go).\n" % (other, other), encoding="utf-8")
        (self.root / "data-guide.md").write_text("# Data Guide\n\nIsi.\n", encoding="utf-8")
        out = self.sync(self.root, "--root-url", self.root_url)
        self.assertEqual([p["title"] for p in out["created"]], ["Data Guide", "Shop", "Wallet"])
        self.assertEqual(out["links_pending"], 0)
        for title, other in (("Shop", "Wallet"), ("Wallet", "Shop")):
            text = self.published(title)["markdown"]
            self.assertIn("[%s](%s/p/%s-%s)" % (other.lower(), self.root_url, other.lower(), self.published(other)["slugId"]), text)
            self.assertIn("[handler](https://gitlab.example.com/team/shop/-/blob/main/pay/handler.go)", text, "code links untouched")
        self.assertIn("gitlab.example.com/team/wallet", (self.root / "shop/docs/pay/operator-guide.md").read_text(encoding="utf-8"), "the markdown keeps its link")
        saved = json.loads((self.root / ".app-docs-workspace.json").read_text(encoding="utf-8"))["docmost"]
        self.assertEqual((saved["root_url"], list(saved["pages"])), (self.root_url, ["data-guide"]))
        self.assertEqual(len(out["commit"]), 2, "the workspace folder isn't a repo")


    def test_a_data_guide_with_more_services_is_not_replaced_by_a_smaller_one(self):
        line = "- `%s` (%s): generated at `abc1234`, 2026-12-24\n"
        guide = self.root / "data-guide.md"
        guide.write_text("# Data Guide\n\n" + line % ("shop", "shop") + line % ("wallet", "group/wallet"), encoding="utf-8")
        self.sync(self.root, "--root-url", self.root_url)
        guide.write_text("# Data Guide\n\n" + line % ("shop", "shop"), encoding="utf-8")
        self.assertEqual(self.sync(self.root)["newer_in_docmost"][0]["missing_here"], ["service wallet"])
        self.assertIn("wallet", self.published("Data Guide")["markdown"])


class Login(SyncCase):
    def log_in(self, password):
        old = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
        os.environ.update(HOME=str(self.home), USERPROFILE=str(self.home))
        try:
            docmost.log_in(self.root_url, "jane@example.com", password)
        finally:
            for key, value in old.items():
                os.environ.pop(key) if value is None else os.environ.__setitem__(key, value)

    def test_the_session_is_saved_and_the_password_is_not(self):
        self.save_session(None)
        self.log_in("right")
        text = (self.home / ".app-docs/docmost-sessions.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(text), {self.base: "good"}, "Docmost's cookie, not the load balancer's")
        self.assertNotIn("right", text)

    def test_a_wrong_password_is_refused(self):
        with self.assertRaises(docmost.DocmostError):
            self.log_in("wrong")


if __name__ == "__main__":
    unittest.main()
