"""Setup check, and what differs between computers: installed programs, encoding, line endings, shell commands."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_archify import fake_archify  # noqa: E402
from test_docs_tool import documented_repo  # noqa: E402
from test_pipeline import service_repo  # noqa: E402
import docs_tool  # noqa: E402
import host  # noqa: E402
import setup_check  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]
EXPORTS = "#!/bin/sh\nwhile [ $# -gt 1 ]; do [ \"$1\" = -o ] && out=$2; shift; done\necho svg > \"$out\"\n"
FAILS = "#!/bin/sh\necho 'cannot open display' >&2\nexit 1\n"
DOT = "#!/bin/sh\ncat > /dev/null\necho '{}'\n"


@unittest.skipIf(host.WINDOWS, "installs fake programs as shell scripts")
class Computer(unittest.TestCase):
    """A home folder and a PATH that hold only git and what a test installs."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="docgen-host-"))
        self.bin = self.folder / "bin"
        self.bin.mkdir()
        for name in ("git", "sh", "cat"):
            (self.bin / name).symlink_to(shutil.which(name))
        self.repo = service_repo()

    def tearDown(self):
        self.repo.cleanup()
        shutil.rmtree(self.folder, ignore_errors=True)

    def install(self, name, script):
        (self.bin / name).write_text(script, encoding="utf-8")
        (self.bin / name).chmod(0o755)

    def install_skill(self):
        skill = self.folder / ".claude/skills/drawio-skill"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("x", encoding="utf-8")

    def script(self, name, *args):
        env = dict(os.environ, HOME=str(self.folder), PATH=str(self.bin))
        return subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, encoding="utf-8", env=env, cwd=str(self.repo.path))

    def start(self, *args):
        return json.loads(self.script("pipeline.py", "start", "--root", str(self.repo.path), *args).stdout)

    def test_a_drawio_run_lists_everything_missing_and_starts_nothing(self):
        action = self.start("--drawio")
        self.assertEqual(action["action"], "stop")
        self.assertIn("draw.io skill: not found", action["say"])
        self.assertIn("draw.io: not found", action["say"])
        self.assertIn("winget install JGraph.Draw", action["say"])
        self.assertFalse((self.repo.path / "docs").exists())

    def test_without_drawio_the_same_computer_is_ready(self):
        self.assertEqual(self.start()["action"], "classify")

    def test_an_unattended_run_continues_with_mermaid(self):
        self.assertEqual(self.start("--drawio", "--unattended")["action"], "classify")
        env = json.loads((self.repo.path / "docs/.docgen/.work/run.json").read_text(encoding="utf-8"))["env"]
        self.assertEqual(env["diagram_mode"], "mermaid")
        self.assertIn("draw.io: not found", env["notes"][-1])

    def test_a_program_that_is_installed_but_fails_is_found_before_any_agent(self):
        self.install_skill()
        self.install("dot", DOT)
        self.install("drawio", FAILS)
        say = self.start("--drawio")["say"]
        self.assertIn("can't export a diagram: cannot open display", say)
        self.assertNotIn("Graphviz", say)
        self.install("drawio", EXPORTS)
        self.assertEqual(self.start("--drawio")["action"], "classify")

    def environment(self):
        return json.loads((self.repo.path / "docs/.docgen/.work/run.json").read_text(encoding="utf-8"))["env"]

    def test_an_archify_run_needs_node_archify_and_a_drawing_that_works(self):
        self.assertIn("Node.js: not found", self.start("--archify")["say"])
        node = fake_archify(self.folder, {"ok": False, "diagnostics": [{"message": "no browser"}]})
        node.rename(self.bin / "node")
        say = self.start("--archify")["say"]
        self.assertIn("no browser", say)
        self.assertIn("without `archify`", say)
        self.assertFalse((self.repo.path / "docs").exists())
        self.install("node", (self.bin / "node").read_text(encoding="utf-8").replace('"ok": false', '"ok": true'))
        self.assertEqual(self.start("--archify")["action"], "classify")
        self.assertEqual(self.environment()["diagram_mode"], "archify")

    def test_the_last_choice_of_drawing_program_stays_until_another_is_named(self):
        fake_archify(self.folder, {"ok": True}).rename(self.bin / "node")
        self.install_skill()
        self.install("dot", DOT)
        self.install("drawio", EXPORTS)
        for args, mode in ((["--drawio"], "drawio"), ([], "drawio"), (["--archify"], "archify"), ([], "archify")):
            self.start(*args)
            self.assertEqual(self.environment()["diagram_mode"], mode, args)

    def test_a_run_of_an_older_version_keeps_drawio(self):
        self.install_skill()
        self.install("dot", DOT)
        self.install("drawio", EXPORTS)
        self.start("--drawio")
        path = self.repo.path / "docs/.docgen/.work/run.json"
        run = json.loads(path.read_text(encoding="utf-8"))
        del run["options"]["diagrams"]
        path.write_text(json.dumps(dict(run, options=dict(run["options"], drawio=True))), encoding="utf-8")
        self.start()
        self.assertEqual(self.environment()["diagram_mode"], "drawio")

    def test_no_git(self):
        (self.bin / "git").unlink()
        action = self.start()
        self.assertEqual(action["action"], "stop")
        self.assertIn("git: not found", action["say"])

    def test_the_check_by_hand(self):
        self.assertEqual(self.script("setup_check.py").returncode, 0)
        out = self.script("setup_check.py", "drawio")
        self.assertEqual(out.returncode, 1)
        self.assertRegex(out.stdout, r"git +ok")
        self.assertRegex(out.stdout, r"draw\.io +PROBLEM")


class Windows(unittest.TestCase):
    def test_programs_are_found_where_the_windows_installers_put_them(self):
        folder = Path(tempfile.mkdtemp())
        try:
            for exe in ("Graphviz/bin/dot.exe", "draw.io/draw.io.exe"):
                (folder / exe).parent.mkdir(parents=True)
                (folder / exe).write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {"ProgramFiles": str(folder), "PATH": ""}):
                self.assertEqual(Path(host.find_dot()), folder / "Graphviz/bin/dot.exe")
                self.assertEqual(Path(host.find_drawio()), folder / "draw.io/draw.io.exe")
        finally:
            shutil.rmtree(folder)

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
