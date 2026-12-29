"""Setup check, and what differs between computers: installed programs, encoding, line endings, shell commands."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paged import fake_computer  # noqa: E402
from test_docs_tool import documented_repo  # noqa: E402
from test_pipeline import service_repo  # noqa: E402
import docs_tool  # noqa: E402
import host  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]


@unittest.skipIf(host.WINDOWS, "installs fake programs as shell scripts")
class Computer(unittest.TestCase):
    """A home folder with archify, and a PATH that holds only git, the shell and node."""

    def setUp(self):
        self.env = fake_computer()
        self.home = Path(self.env["HOME"])
        for name in ("git", "sh", "cat", "cp", "grep"):
            (self.home / "bin" / name).symlink_to(shutil.which(name))
        self.env["PATH"] = str(self.home / "bin")
        self.repo = service_repo()

    def tearDown(self):
        self.repo.cleanup()

    def script(self, name, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, encoding="utf-8", env=self.env, cwd=str(self.repo.path))

    def start(self, *args):
        return json.loads(self.script("pipeline.py", "start", "--root", str(self.repo.path), *args).stdout)

    def test_a_complete_computer_starts(self):
        self.assertEqual(self.start()["action"], "classify")

    def test_without_archify_nothing_starts_also_when_nobody_is_there(self):
        shutil.rmtree(self.home / ".app-docs")
        for more in ((), ("--unattended",)):
            action = self.start(*more)
            self.assertEqual(action["action"], "stop", action)
            self.assertRegex(action["say"], r"archify: archify [\d.]+ not installed\. Fix: .*install")

    def test_an_old_or_broken_node_is_named(self):
        node = self.home / "bin/node"
        node.write_text(node.read_text(encoding="utf-8").replace("v20", "v16"), encoding="utf-8")
        self.assertIn("Node.js: this is v16.0.0", self.start()["say"])
        node.write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo v20.0.0 && exit\necho 'no memory' >&2\nexit 1\n", encoding="utf-8")
        self.assertIn("it can't write a page: no memory", self.start()["say"])

    def test_no_git(self):
        (self.home / "bin/git").unlink()
        action = self.start()
        self.assertEqual(action["action"], "stop")
        self.assertIn("git: not found", action["say"])

    def test_the_check_by_hand(self):
        self.assertEqual(self.script("setup_check.py").returncode, 0)
        shutil.rmtree(self.home / ".app-docs")
        out = self.script("setup_check.py")
        self.assertEqual(out.returncode, 1)
        self.assertRegex(out.stdout, r"git +ok")
        self.assertRegex(out.stdout, r"archify +PROBLEM")


class Windows(unittest.TestCase):
    def test_commands_for_both_shells(self):
        with mock.patch.object(host, "WINDOWS", True), mock.patch.object(sys, "executable", "C:/Program Files/Python313/python.exe"):
            self.assertEqual(host.bash_command("C:/x/pipeline.py", "answer"), "'C:/Program Files/Python313/python.exe' C:/x/pipeline.py answer")
            with mock.patch.object(shutil, "which", return_value="py.exe"):
                self.assertEqual(host.terminal_command("C:\\My Files\\sync.py", "login", "http://h/s/x"),
                                 'py -3 "C:\\My Files\\sync.py" login http://h/s/x')

    def test_a_diagram_checked_out_with_crlf_is_the_same_diagram(self):
        repo, _ = documented_repo()
        try:
            svg = repo.path / "docs/pay/diagrams/a.drawio.svg"
            svg.parent.mkdir()
            guide = repo.path / "docs/pay/operator-guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n![a](diagrams/a.drawio.svg)\n", encoding="utf-8")
            hashes = []
            for ending in (b"\n", b"\r\n"):
                svg.write_bytes(b"<svg>" + ending + b"</svg>")
                hashes.append(docs_tool.SyncSource(repo.path).pages()[0]["content_hash"])
            self.assertEqual(hashes[0], hashes[1])
        finally:
            repo.cleanup()


if __name__ == "__main__":
    unittest.main()
