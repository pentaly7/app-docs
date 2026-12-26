"""proof.py: two versions side by side, the review of the new docs, and the verdict."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_docs_tool import Repo
from test_pipeline import FakeAgents, drive, pipe
import pipeline
import proof

OLD_USAGE = """Usage by model:
   claude-opus-5-6:  1.2k input, 50.0k output, 940.0k cache read, 150.0k cache write ($2.10)
   claude-sonnet-5-6:  800 input, 100.0k output, 1.5m cache read, 698.0k
     cache write ($3.90)
"""
NEW_USAGE = "claude-sonnet-5-6:  1.0k input, 99.0k output, 1.1m cache read, 300.0k cache write ($1.50)\n"


class Proof(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="docgen-proof-"))
        self.root = proof.ROOT
        self.plugin = Repo()
        shutil.copytree(self.root / proof.CASE, self.plugin.path / proof.CASE)
        for number in ("1.0.0", "2.0.0"):
            self.plugin.write(".claude-plugin/plugin.json", json.dumps({"version": number}))
            self.plugin.commit(number)
        proof.ROOT = self.plugin.path
        self.folder = self.tmp / "proof"
        self.said = self.run_it(proof.prepare, self.folder, "HEAD~1")

    def tearDown(self):
        proof.ROOT = self.root
        self.plugin.cleanup()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def run_it(command, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            command(*args)
        return out.getvalue()

    def finish_runs(self, new_usage=NEW_USAGE):
        for side, usage in (("old", OLD_USAGE), ("new", new_usage)):
            repo = self.folder / side / proof.APP
            action = drive(repo, pipe(repo, "start", "--unattended"), FakeAgents())
            self.assertEqual(action["action"], "done", action)
            (self.folder / side / "usage.txt").write_text(usage, encoding="utf-8")

    def write_review(self, *severities):
        path = self.folder / proof.REVIEW
        path.write_text(json.dumps({"findings": [{"severity": s, "section": "app-flow/create", "problem": "wrong " + s, "evidence": "x.go:1"} for s in severities]}), encoding="utf-8")

    def test_both_versions_get_the_same_app(self):
        self.assertIn("Old version (1.0.0)", self.said)
        self.assertIn("New version (2.0.0)", self.said)
        files = [sorted(p.relative_to(self.folder / side).as_posix() for p in (self.folder / side).rglob("*.go")) for side in proof.SIDES]
        self.assertEqual(files[0], files[1])
        self.assertTrue(files[0])
        with self.assertRaisesRegex(proof.Stop, "isn't empty"):
            proof.prepare(self.folder, "HEAD")

    def test_uncommitted_changes_stop_it(self):
        self.plugin.write(".claude-plugin/plugin.json", "{}")
        with self.assertRaisesRegex(proof.Stop, "Commit them first"):
            proof.prepare(self.tmp / "other", "HEAD")

    def test_nothing_is_compared_before_both_runs_are_complete(self):
        with self.assertRaisesRegex(proof.Stop, "old version hasn't finished"):
            proof.compare(self.folder)
        self.finish_runs(new_usage="")
        with self.assertRaisesRegex(proof.Stop, "No usage found"):
            proof.compare(self.folder)

    def test_from_review_to_verdict(self):
        self.finish_runs()
        self.assertIn("Errors: not known", self.run_it(proof.compare, self.folder))
        said = self.run_it(proof.review, self.folder)
        repo = self.folder / "review" / proof.APP
        task = repo / "docs/.docgen/.work/proof-review.md"
        self.assertIn(task.relative_to(repo).as_posix(), said)
        text = task.read_text(encoding="utf-8")
        self.assertIn("Contradiction for the README", text)
        self.assertNotIn(pipeline.SHARED.as_posix(), text, "the reviewer reads the rules of the version that is measured")
        plan = json.loads((repo / text.split("diagram specs: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))["sections"]
        self.assertTrue({"dev:overview", "op:setup", "dev:app-flow/create", "op:data-guide"} <= {s["section"] for s in plan}, "both guides are read in full")

        self.write_review("low", "medium")
        out = self.run_it(proof.compare, self.folder)
        self.assertRegex(out, r"Tokens +1\.00M +400k +-60%")
        self.assertRegex(out, r"Cost +\$6\.00 +\$1\.50 +-75%")
        self.assertIn("Tokens: goal met. 60% fewer", out)
        self.assertIn("Errors: goal met. 0 serious", out)

        self.write_review("high", "low")
        out = self.run_it(proof.compare, self.folder)
        self.assertIn("Errors: goal NOT met. 1 serious", out)
        self.assertIn("wrong high", out)

    def test_an_error_that_the_run_published_counts_too(self):
        self.finish_runs(new_usage=OLD_USAGE)
        self.run_it(proof.review, self.folder)
        self.write_review()
        path = self.folder / "new" / proof.APP / "docs/.docgen/apps" / (proof.APP + ".json")
        state = json.loads(path.read_text(encoding="utf-8"))
        state["open_errors"] = [{"id": "E1", "section": "app-flow/create", "text": {"en": "Step 1 is wrong", "id": "x"}}]
        path.write_text(json.dumps(state), encoding="utf-8")
        out = self.run_it(proof.compare, self.folder)
        self.assertIn("Tokens: goal NOT met. 0% fewer", out)
        self.assertIn("published with a warning: Step 1 is wrong", out)


if __name__ == "__main__":
    unittest.main()
