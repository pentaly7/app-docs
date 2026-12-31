"""Tests for deployment.py: the developer's words reach both guides unchanged, what is missing is visible, and nothing secret is saved.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import archify  # noqa: E402
import deployment  # noqa: E402
import host  # noqa: E402
import page_facts  # noqa: E402
from test_docs_tool import Repo  # noqa: E402
from test_guide_pages import INSTALLED  # noqa: E402

STEPS = """1. Stop aplikasi
$ systemctl stop billing && echo "$HOME" 'a|b' *.jar
2. Salin file rilis ke <server>
$ scp billing.jar <server>:/app/bin/ \\
    --verbose
$ ls -l /app/bin
Start lagi"""
ALL = {"method": "copy", "release": "Folder `/release/billing`", "backup": "$ cp /app/bin/billing.jar /backup/", "steps": STEPS, "checks": "Log berisi `server started`", "rollback": "$ cp /backup/billing.jar /app/bin/"}


class Answers(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)
        self.repo.write("docs/.docgen/state.json", json.dumps({"apps": {"pay": {"root": "."}}}))
        self.repo.commit("code")

    def save(self, **replies):
        return deployment.save(self.repo.path, "pay", replies)

    def page(self, guide="user"):
        return deployment.Deployment(self.repo.path, "pay", guide)

    def test_commands_reach_both_guides_as_they_were_typed(self):
        self.assertEqual({}, self.save(**ALL))
        for guide in ("user", "dev"):
            text = "\n".join(self.page(guide).page)
            self.assertIn("**1.** Stop aplikasi\n\n```bash\nsystemctl stop billing && echo \"$HOME\" 'a|b' *.jar\n```\n\n**2.** Salin file rilis ke <server>", text)
            self.assertIn("```bash\nscp billing.jar <server>:/app/bin/ \\\n    --verbose\nls -l /app/bin\n```\n\n**3.** Start lagi", text)
            self.assertNotIn("gap-", text)
        self.assertIn("file rilis disalin ke server", "\n".join(self.page().page))

    def test_a_part_without_an_answer_is_a_visible_gap(self):
        self.save(**dict(ALL, rollback="unknown", backup=""))
        self.assertEqual(["backup", "rollback"], deployment.gaps(deployment.load(self.repo.path, "pay")))
        page = self.page()
        self.assertIn('@callout id=gap-rollback level=warning title="Belum diketahui"', page.page)
        self.assertIn("**Belum lengkap:** apa yang disimpan dulu, bagaimana kembali ke versi lama.", page.on_start_page()[0])
        self.assertIn("/app-docs:deployment pay", "\n".join(self.page("dev").page))

    def test_an_app_that_nobody_answered_for_and_one_that_is_not_deployed(self):
        self.assertIsNone(self.page().page)
        self.assertIn("gap-deployment", self.page().on_start_page()[0])
        self.assertEqual(6, len(deployment.gaps(None)))
        self.save(method="none")
        self.assertIsNone(self.page().page)
        self.assertEqual(["Aplikasi ini tidak di-deploy sendiri."], self.page().on_start_page())
        self.assertEqual([], deployment.gaps(deployment.load(self.repo.path, "pay")))

    def test_secrets_and_addresses_are_refused_and_the_rest_is_saved(self):
        for text, why in (("$ ssh app@10.20.30.40", "10.20.30.40"), ("$ sqlplus app/s3cret@PROD", "password in a command"), ("$ mysql -u app -ps3cret", "password in a command"),
                          ("$ deploy --password=s3cret", "password in a command"), ("$ curl -u app:s3cret https://x", "password in a command"), ("Kartu 4111111111111111", "card number")):
            refused = self.save(steps=text, checks="Log")
            self.assertIn(why, refused.get("steps", ""), text)
            self.assertEqual((None, ["Log"]), tuple(deployment.load(self.repo.path, "pay")[part] for part in ("steps", "checks")))
        for text in ("$ curl http://127.0.0.1:8080/health", "$ java -jar app-1.2.3.4.jar", "Versi v1.2.3.4", "$ sqlplus app/<password>@PROD", "$ docker login --password-stdin", "$ deploy --token $TOKEN",
                     "$ mysql -u app -p"):
            self.assertEqual({}, self.save(steps=text), text)

    def test_a_file_that_a_person_edited_is_checked_again(self):
        self.repo.write("docs/.docgen/deployment/pay.json", json.dumps({"method": "helm", "steps": "$ ssh 10.1.2.3\n$ ls"}))
        self.assertEqual(1, len(self.page().problems()))
        self.assertIn("```bash\nssh 10.1.2.3\nls\n```", "\n".join(self.page().page))
        self.assertIn("**helm**", "\n".join(self.page().page))
        self.repo.write("docs/.docgen/deployment/pay.json", "{broken")
        with self.assertRaisesRegex(ValueError, "deployment/pay.json isn't valid JSON"):
            self.page()

    def test_the_page_names_who_changed_the_answers_last(self):
        self.save(**ALL)
        self.assertIn("belum di-commit", self.page().on_start_page()[0])
        self.repo.commit("answers")
        who, date = self.repo.git("log", "-1", "--format=%an|%as").strip().split("|")
        self.assertIn("Langkah ini dijawab oleh %s pada %s." % (who, date), self.page().on_start_page()[0])

    def test_questions_show_the_present_answer_and_what_the_repo_suggests(self):
        self.repo.write(".gitlab-ci.yml", "deploy_prod:\n  script: x\n")
        self.save(**dict(ALL, backup="unknown"))
        asked = {q["part"]: q for q in deployment.questions(self.repo.path, "pay")}
        self.assertEqual("pipeline", asked["method"]["options"][0]["value"])
        self.assertEqual(["keep", "text", "unknown"], [o["value"] for o in asked["steps"]["options"]])
        self.assertEqual(["text", "unknown"], [o["value"] for o in asked["backup"]["options"]])
        self.assertTrue(all(len(q["options"]) <= 4 for q in asked.values()), "AskUserQuestion takes 4 options")
        self.save(method="argocd", steps="keep")
        self.assertEqual(("argocd", STEPS.splitlines()), tuple(deployment.load(self.repo.path, "pay")[part] for part in ("method", "steps")))

    def test_the_command_reads_long_text_from_a_file(self):
        source = Path(tempfile.mkdtemp()) / "steps.txt"
        source.write_text(STEPS, encoding="utf-8")
        program = [sys.executable, str(HERE.parent / "deployment.py")]
        done = host.run(program + ["save", "--repo", str(self.repo.path), "method=copy", "steps=@%s" % source])
        self.assertEqual(["release", "backup", "checks", "rollback"], json.loads(done.stdout)["gaps"])
        self.assertEqual(STEPS.splitlines(), deployment.load(self.repo.path, "pay")["steps"])
        self.assertEqual(1, host.run(program + ["save", "--repo", str(self.repo.path), "steps=$ ssh 10.1.2.3"]).returncode)
        self.assertEqual(["pay"], json.loads(host.run(program + ["ask", "--repo", str(self.repo.path), "--app", "shop"]).stdout)["apps"])

    @unittest.skipUnless(INSTALLED, "needs archify: setup_check.py install archify")
    def test_archify_builds_the_page(self):
        self.save(**dict(ALL, rollback="unknown"))
        for guide in ("user", "dev"):
            facts = page_facts.GuideFacts(self.repo.path, "pay", guide, {"index": "# x"})
            lines, problems = facts.lines("deployment")
            draft = self.repo.path / ("%s.archify.md" % guide)
            draft.write_text("\n".join(line.text for line in lines) + "\n", encoding="utf-8")
            self.assertEqual(([], []), (problems, archify.build_page(draft, self.repo.path / (guide + ".html"), ask_buttons=False)))
            self.assertEqual("", facts.written_from("deployment"))


class UserGuide(unittest.TestCase):
    def test_no_build_from_source(self):
        def problems(text, guide="user"):
            return page_facts.GuideFacts(Path(tempfile.gettempdir()) / "nowhere", "pay", guide, {"index": text}).lines("index")[1]
        for text in ("go build ./...", "Jalankan `mvn package`.", "docker compose up -d --build", "git pull"):
            self.assertIn("doesn't build from source", "".join(problems(text)), text)
            self.assertEqual([], problems(text, "dev"))
        for text in ("systemctl start pay", "docker compose up -d", "Makefile", "<!-- app-docs:keep -->\nmvn package\n<!-- /app-docs:keep -->"):
            self.assertEqual([], problems(text), text)


if __name__ == "__main__":
    unittest.main()
