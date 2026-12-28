"""Tests for archify_spec.py and archify.py: nothing in a spec gets lost on the way to archify, and a failing or missing
archify gives a message instead of a traceback.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import copy
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import archify  # noqa: E402
import archify_spec  # noqa: E402
import docs_tool  # noqa: E402
import host  # noqa: E402
from diagram_layout import SpecError  # noqa: E402
from test_docs_tool import documented_repo, run  # noqa: E402

EXAMPLES = HERE.parent.parent / "references" / "spec-examples"
# draws a page or exports an SVG, as the two archify programs do, and reports what the test wants
FAKE_NODE = """#!/bin/sh
case "$1" in
--version) echo v20.0.0 ;;
*export-svg.mjs) echo '<svg/>' > "$3" ;;
*) echo '<html>' > "$5"; echo '%s' ;;
esac
"""


def example_specs():
    return {p.name[:-len(".json")]: json.loads(p.read_text(encoding="utf-8")) for p in EXAMPLES.glob("*.json")}


def convert_all(specs):
    pages = {}
    for name in specs:
        pages.update(archify_spec.convert(name, specs))
    return pages


def fake_archify(home, report):
    """Install programs that report this in a home folder. Returns the path of their Node."""
    programs = home / ".app-docs" / ("archify-" + archify.VERSION) / "bin"
    programs.mkdir(parents=True)
    (programs / "archify.mjs").write_text("x", encoding="utf-8")
    node = home / "node"
    node.write_text(FAKE_NODE % json.dumps(report), encoding="utf-8")
    node.chmod(0o755)
    return node


def flow(phases="aabb", edges=(), extra=()):
    """A happy path n0 → n1 → … with one phase letter per step, and what a test adds."""
    nodes = [{"id": "n%d" % i, "spine": True, "label": "Step %d" % i, "phase": p} for i, p in enumerate(phases)]
    happy = [{"from": "n%d" % i, "to": "n%d" % (i + 1), "kind": "success"} for i in range(len(phases) - 1)]
    return {"type": "flowchart", "title": "Pay", "nodes": nodes + list(extra), "edges": happy + list(edges)}


def arrows(page):
    label = {n["id"]: n["label"] for n in page["nodes"]}
    return {(label[e["from"]], label[e["to"]]) for e in page["edges"]}


class Flowcharts(unittest.TestCase):
    def test_a_long_flow_becomes_linked_parts_and_every_step_is_in_one(self):
        pages = convert_all(example_specs())
        parts = [pages["inquiry.flow.%d.html" % i] for i in (1, 2, 3)]
        shown = [n["id"] for page in parts for n in page["nodes"] if not n["id"].startswith("part-")]
        self.assertEqual(sorted(shown), sorted(n["id"] for n in example_specs()["inquiry.flow"]["nodes"] if n["kind"] != "note"))

    def test_every_link_opens_a_file_that_is_drawn(self):
        pages = convert_all(example_specs())
        links = [n["href"] for page in pages.values() for n in page.get("nodes", []) if "href" in n]
        links += [page["meta"]["parentHref"] for page in pages.values() if "parentHref" in page["meta"]]
        self.assertIn("shared.write-row.html", links)
        self.assertLessEqual(set(links), set(pages))

    def test_an_arrow_between_parts_is_shown_in_both(self):
        skip = {"id": "x", "label": "Fallback"}
        pages = convert_all({"pay": flow(edges=[{"from": "n0", "to": "x"}, {"from": "x", "to": "n3", "kind": "rejoin"}], extra=[skip])})
        self.assertIn(("Fallback", "Step 3"), arrows(pages["pay.1.html"]))
        self.assertIn(("a", "Step 3"), arrows(pages["pay.2.html"]))
        self.assertIn(("Step 1", "Next: b"), arrows(pages["pay.1.html"]))

    def test_an_error_end_that_two_parts_reach_is_drawn_in_both(self):
        end = {"id": "e500", "kind": "err", "label": "500"}
        pages = convert_all({"pay": flow(edges=[{"from": "n0", "to": "e500"}, {"from": "n2", "to": "e500"}], extra=[end])})
        self.assertIn(("Step 0", "500"), arrows(pages["pay.1.html"]))
        self.assertIn(("Step 2", "500"), arrows(pages["pay.2.html"]))
        self.assertNotIn("part-1-1", [n["id"] for n in pages["pay.2.html"]["nodes"]])

    def test_a_loop_back_to_an_earlier_part_keeps_its_condition(self):
        pages = convert_all({"pay": flow(edges=[{"from": "n3", "to": "n0", "label": "retry < 3"}])})
        self.assertIn("retry < 3", [e.get("label") for e in pages["pay.2.html"]["edges"]])

    def test_without_phases_it_stays_one_diagram(self):
        spec = flow()
        for n in spec["nodes"]:
            del n["phase"]
        self.assertEqual(list(convert_all({"pay": spec})), ["pay.html"])

    def test_a_long_flow_without_phases_is_split_evenly_and_a_short_one_is_not(self):
        def without_phases(steps):
            spec = flow("a" * steps, extra=[{"id": "e", "kind": "err", "label": "400"}], edges=[{"from": "n%d" % (steps - 1), "to": "e"}])
            for node in spec["nodes"]:
                node.pop("phase", None)
            return convert_all({"f": spec})
        self.assertEqual(list(without_phases(8)), ["f.html"])
        pages = without_phases(13)
        self.assertEqual(list(pages), ["f.1.html", "f.2.html", "f.3.html"])
        steps = [[n["label"] for n in page["nodes"] if n["label"].startswith("Step")] for page in pages.values()]
        self.assertEqual(sum(steps, []), ["Step %d" % i for i in range(13)])
        self.assertLessEqual(max(map(len, steps)), 6)
        self.assertIn("Next: Step 5", [n["label"] for n in pages["f.1.html"]["nodes"]])
        self.assertIn("400", [n["label"] for n in pages["f.3.html"]["nodes"]])

    def test_wrong_phases_name_the_diagram_and_the_step(self):
        incomplete = flow()
        del incomplete["nodes"][2]["phase"]
        with self.assertRaisesRegex(SpecError, "pay: .*n2"):
            convert_all({"pay": incomplete})
        with self.assertRaisesRegex(SpecError, 'pay: .*"a"'):
            convert_all({"pay": flow("aba")})
        with self.assertRaisesRegex(SpecError, "pay: .*nowhere"):
            convert_all({"pay": flow(edges=[{"from": "n0", "to": "nowhere"}])})

    def test_a_note_becomes_the_detail_of_its_step_and_odd_ids_are_replaced(self):
        extra = [{"id": "1.x", "label": "Odd"}, {"id": "k", "kind": "note", "note_for": "1.x", "label": "Why\nso"}]
        nodes = convert_all({"pay": flow("a", [{"from": "n0", "to": "1.x"}], extra)})["pay.html"]["nodes"]
        odd = next(n for n in nodes if n["label"] == "Odd")
        self.assertRegex(odd["id"], archify_spec.VALID_ID)
        self.assertEqual(odd["detail"], "Why so")


    def test_a_broken_spec_of_another_agent_stops_only_its_own_diagram(self):
        broken = flow()
        del broken["nodes"][2]["phase"]
        self.assertEqual(list(archify_spec.convert("ok", {"ok": flow("a"), "broken": broken, "empty": {}})), ["ok.html"])


class Zones(unittest.TestCase):
    def test_a_two_way_exchange_becomes_two_arrows(self):
        page = convert_all({"d": example_specs()["data-flow"]})["d.html"]
        labels = {(e["from"], e["to"]): e.get("label") for e in page["connections"]}
        self.assertEqual((labels["up", "svc"], labels["svc", "up"]), ("InquiryRequest", "reply"))
        self.assertEqual(labels["repo", "saffile"], "append op|json")

    def test_every_node_is_in_its_zone_and_an_empty_zone_is_left_out(self):
        spec = {"type": "structure", "zones": [{"id": "app", "label": "App"}, {"id": "none", "label": "None"}],
                "nodes": [{"id": "a", "zone": "app"}, {"id": "b", "kind": "db"}, {"id": "n", "kind": "note", "note_for": "b", "label": "kept 7 days"}],
                "edges": [{"from": "a", "to": "b", "kind": "error"}]}
        page = convert_all({"s": spec})["s.html"]
        self.assertEqual([(z["label"], z["wraps"]) for z in page["boundaries"]], [("App", ["a"])])
        self.assertEqual(page["components"][1]["detail"], "kept 7 days")
        self.assertEqual(page["connections"], [{"from": "a", "to": "b", "variant": "security"}])


class States(unittest.TestCase):
    def test_the_main_row_ends_at_the_good_end(self):
        page = convert_all({"s": example_specs()["item.state"]})["s.html"]
        self.assertEqual(page["mainPath"], ["s0", "s1", "s2"])
        self.assertEqual({s["id"]: s["type"] for s in page["states"]}, {"s0": "start", "s1": "active", "s2": "success", "s3": "failure"})
        self.assertIn("inferred", next(s for s in page["states"] if s["id"] == "s1")["detail"])

    def test_a_start_dot_that_says_more_stays(self):
        nodes = [{"id": "i", "kind": "initial"}, {"id": "a"}, {"id": "b"}]
        labelled = {"type": "state", "nodes": nodes, "edges": [{"from": "i", "to": "a", "label": "POST /orders"}, {"from": "a", "to": "b"}]}
        two = {"type": "state", "nodes": nodes, "edges": [{"from": "i", "to": "a"}, {"from": "i", "to": "b"}]}
        for spec in (labelled, two):
            page = convert_all({"s": spec})["s.html"]
            self.assertEqual(page["states"][0], {"id": "i", "type": "start", "label": "Start"})
            self.assertEqual(len(page["transitions"]), 2)

    def test_loops_and_states_that_only_a_cron_job_reaches(self):
        nodes = [{"id": "a"}, {"id": "b"}, {"id": "gone", "kind": "err"}]
        edges = [{"from": "a", "to": "b", "kind": "external"}, {"from": "b", "to": "a"}, {"from": "b", "to": "b", "label": "retry"}, {"from": "a", "to": "gone"}]
        self.assertEqual(convert_all({"s": {"type": "state", "nodes": nodes, "edges": edges}})["s.html"]["mainPath"], ["a", "b"])

    def test_no_transition_is_an_error(self):
        for nodes in ([], [{"id": "a"}], [{"id": "i", "kind": "initial"}, {"id": "a"}]):
            edges = [{"from": "i", "to": "a"}] if len(nodes) == 2 else []
            with self.assertRaisesRegex(SpecError, "s: "):
                convert_all({"s": {"type": "state", "nodes": nodes, "edges": edges}})


class Sequences(unittest.TestCase):
    def test_arrow_numbers_count_self_messages_as_the_story_does(self):
        page = convert_all({"s": example_specs()["inquiry.seq"]})["s.html"]
        shown = re.findall(r"(?:^|; )(\d+)\. ", "; ".join(text for m in page["messages"] for text in (m["label"], m.get("note", ""))))
        self.assertEqual(shown, [str(i + 1) for i in range(len(shown))])
        self.assertGreater(len(shown), len(page["messages"]))

    def test_no_text_of_a_sequence_is_lost(self):
        spec = example_specs()["inquiry.seq"]
        page = json.dumps(convert_all({"s": spec})["s.html"], ensure_ascii=False)

        def texts(items):
            for step in items:
                yield step.get("phase") or step.get("note") or step.get("label", "").strip("[]")
                yield from texts(step.get("steps", []))
                yield from texts(step.get("else", []))
        for text in texts(spec["steps"]):
            self.assertIn(json.dumps(" ".join(text.split()), ensure_ascii=False)[1:-1], page)

    def test_what_comes_before_the_first_arrow_goes_with_it(self):
        spec = {"type": "sequence", "participants": [{"id": "a"}, {"id": "b"}],
                "steps": [{"from": "a", "to": "a", "label": "load"}, {"from": "a", "to": "b", "label": "go"}]}
        self.assertEqual(convert_all({"s": spec})["s.html"]["messages"][0]["note"], "1. load")

    def test_a_sequence_without_a_conversation_is_an_error(self):
        spec = {"type": "sequence", "participants": [{"id": "a"}], "steps": [{"from": "a", "to": "a", "label": "x"}]}
        with self.assertRaisesRegex(SpecError, "s: "):
            convert_all({"s": spec})

    def test_the_specs_are_not_changed(self):
        specs = example_specs()
        before = copy.deepcopy(specs)
        convert_all(specs)
        self.assertEqual(specs, before)


class Program(unittest.TestCase):
    """archify.py with a home folder of its own."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="docgen-archify-"))
        patch = mock.patch.object(Path, "home", return_value=self.home)
        patch.start()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.addCleanup(patch.stop)

    def release(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("archify/bin/archify.mjs", "x")
        return data.getvalue()

    def install(self, data, sha256):
        with mock.patch.object(archify.urllib.request, "urlopen", return_value=io.BytesIO(data)), mock.patch.object(archify, "SHA256", sha256):
            archify.install()

    def test_only_the_pinned_release_is_installed(self):
        data = self.release()
        with self.assertRaisesRegex(OSError, "isn't archify"):
            self.install(data, "0" * 64)
        self.assertFalse(archify.folder().exists())
        self.install(data, archify.hashlib.sha256(data).hexdigest())
        self.assertTrue((archify.folder() / "bin/archify.mjs").is_file())

    def test_a_missing_archify_is_named(self):
        with mock.patch.object(archify.shutil, "which", return_value="node"), self.assertRaisesRegex(archify.ArchifyMissing, "not installed"):
            archify.draw([], {}, self.home / "svg", self.home / "html")

    def draw(self, names, specs, report):
        node = self.home / "node" if archify.folder().exists() else fake_archify(self.home, report)
        with mock.patch.object(archify.shutil, "which", return_value=str(node)):
            return archify.draw(names, specs, self.home / "svg", self.home / "html")

    @unittest.skipIf(host.WINDOWS, "uses a shell script as Node")
    def test_a_flagged_diagram_is_kept_and_says_what_to_do(self):
        problem = {"code": archify.TOO_SMALL, "message": "too small at 1440x900"}
        report = {"ok": False, "diagnostics": [problem, dict(problem, message="too small at 1600x1000")]}
        drawn = self.draw(["pay", "bad"], {"pay": flow("a"), "bad": {"type": "flowchart", "nodes": [{}]}}, report)
        self.assertEqual(len(drawn["pay"]["problems"]), 1)
        self.assertIn("`phase`", drawn["pay"]["problems"][0])
        self.assertEqual(drawn["pay"]["images"], [self.home / "svg/pay.archify.svg"])
        self.assertTrue((self.home / "html/pay.html").is_file())
        self.assertIn("§13", drawn["bad"]["problems"][0])

    @unittest.skipIf(host.WINDOWS, "uses a shell script as Node")
    def test_files_of_parts_that_are_gone_are_deleted_and_nothing_else(self):
        specs = {"pay": flow("aabb"), "pay.log": flow("a")}
        drawn = self.draw(["pay", "pay.log"], specs, {"ok": True})
        self.assertEqual([p.name for p in drawn["pay"]["images"]], ["pay.1.archify.svg", "pay.2.archify.svg"])
        (self.home / "svg/pay.drawio.svg").write_text("x", encoding="utf-8")
        self.draw(["pay"], dict(specs, pay=flow("aa")), {"ok": True})
        self.assertEqual(sorted(p.name for p in (self.home / "svg").iterdir()), ["pay.archify.svg", "pay.drawio.svg", "pay.log.archify.svg"])
        self.assertEqual(sorted(p.name for p in (self.home / "html").iterdir()), ["pay.html", "pay.log.html"])


@unittest.skipIf(host.WINDOWS, "uses a shell script as Node")
class Redraw(unittest.TestCase):
    """docs_tool.py redraw, on an app whose guides show draw.io diagrams."""

    def setUp(self):
        self.repo, _ = documented_repo()
        self.addCleanup(self.repo.cleanup)
        self.home = Path(tempfile.mkdtemp(prefix="docgen-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.diagrams = self.repo.path / "docs/pay/diagrams"
        self.guide = self.repo.path / "docs/pay/dev-guide.md"
        self.write_spec("create.flow", flow("aabb"))
        self.write_spec("structure", example_specs()["data-flow"])
        for name in ("create.flow", "structure", "old.flow"):
            self.repo.write("docs/pay/diagrams/%s.drawio.svg" % name, "<svg/>")
        text = self.guide.read_text(encoding="utf-8").replace("## structure\n", "## structure\n![Pay: structure](diagrams/structure.drawio.svg)\n")
        self.repo.write("docs/pay/dev-guide.md", text + "\n![Create: flowchart](diagrams/create.flow.drawio.svg)\n\n![Old](diagrams/old.flow.drawio.svg)\n")
        self.repo.write("pay/README.md", "![Pay structure](../docs/pay/diagrams/structure.drawio.svg)\n")
        state = self.repo.path / "docs/.docgen/apps/pay.json"
        app = json.loads(state.read_text(encoding="utf-8"))
        app["sections"]["dev:structure"]["diagram"] = "drawio"
        self.repo.write("docs/.docgen/apps/pay.json", json.dumps(app))
        self.repo.commit("diagrams")

    def write_spec(self, name, spec):
        self.repo.write("docs/.docgen/specs/pay/%s.json" % name, json.dumps(spec))

    def redraw(self, report, *args):
        node = fake_archify(self.home, report)
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "PATH": str(node.parent) + os.pathsep + os.environ["PATH"]}
        with mock.patch.dict(os.environ, env):
            return run(self.repo.path, "redraw", "--repo", str(self.repo.path), *args)

    def test_guides_and_readme_show_the_new_files_and_nothing_else_changes(self):
        before = self.guide.read_text(encoding="utf-8")
        code, out = self.redraw({"ok": True})
        self.assertEqual((code, out["redrawn"], out["apps"]["pay"]["deleted"]), (0, 2, 2), out)
        self.assertIn("no spec", out["apps"]["pay"]["kept_drawio"]["old.flow"][0])
        parts = ("**Part 1 of 2**\n\n![Create: flowchart, part 1 of 2](diagrams/create.flow.1.archify.svg)\n\n"
                 "**Part 2 of 2**\n\n![Create: flowchart, part 2 of 2](diagrams/create.flow.2.archify.svg)")
        self.assertEqual(self.guide.read_text(encoding="utf-8"), before
                         .replace("structure.drawio", "structure.archify").replace("![Create: flowchart](diagrams/create.flow.drawio.svg)", parts))
        self.assertIn("(../docs/pay/diagrams/structure.archify.svg)", (self.repo.path / "pay/README.md").read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in self.diagrams.iterdir()),
                         ["create.flow.1.archify.svg", "create.flow.2.archify.svg", "old.flow.drawio.svg", "structure.archify.svg"])
        app = json.loads((self.repo.path / "docs/.docgen/apps/pay.json").read_text(encoding="utf-8"))
        self.assertEqual(app["sections"]["dev:structure"]["diagram"], "archify")
        self.assertNotIn("diagram", app["sections"]["dev:setup"])

    def test_a_file_that_git_cannot_bring_back_is_not_deleted(self):
        (self.diagrams / "structure.drawio.svg").write_text("<svg>edited</svg>", encoding="utf-8")
        _, out = self.redraw({"ok": True})
        self.assertEqual(out["apps"]["pay"]["not_deleted"], ["docs/pay/diagrams/structure.drawio.svg"])
        self.assertTrue((self.diagrams / "structure.drawio.svg").is_file())

    def test_a_spec_that_cannot_be_drawn_keeps_its_drawing(self):
        self.write_spec("structure", {"type": "structure", "nodes": [{"id": "a"}], "edges": [{"from": "a", "to": "gone"}]})
        _, out = self.redraw({"ok": True})
        self.assertIn("unknown node", out["apps"]["pay"]["kept_drawio"]["structure"][0])
        self.assertIn("(diagrams/structure.drawio.svg)", self.guide.read_text(encoding="utf-8"))
        self.assertFalse((self.diagrams / "structure.archify.svg").exists())

    def test_nothing_changes_when_archify_is_not_ready_or_the_app_is_unknown(self):
        code, out = self.redraw({"ok": False, "diagnostics": [{"message": "no browser"}]})
        self.assertEqual(code, 2)
        self.assertIn("no browser", out["error"])
        self.assertEqual(run(self.repo.path, "redraw", "--repo", str(self.repo.path), "--app", "x")[1]["error"], "no app x. Documented: pay")
        self.assertEqual(self.repo.git("status", "--porcelain").strip(), "")


@unittest.skipUnless(shutil.which("node") and archify.folder().is_dir() and os.environ.get("APP_DOCS_DRAW"),
                     "draws for real, about 40 s: set APP_DOCS_DRAW=1 with archify installed")
class RealDrawing(unittest.TestCase):
    def test_every_example_passes_archifys_own_checks(self):
        with tempfile.TemporaryDirectory() as out:
            specs = example_specs()
            drawn = archify.draw(list(specs), specs, Path(out) / "svg", Path(out) / "html")
            self.assertEqual({name: d["problems"] for name, d in drawn.items() if d["problems"]}, {})
            self.assertEqual({name: len(d["images"]) for name, d in drawn.items() if len(d["images"]) != 1}, {"inquiry.flow": 3})
            for svg in (Path(out) / "svg").iterdir():
                self.assertEqual(docs_tool.find_pans(docs_tool._searchable_text(svg)), [])


if __name__ == "__main__":
    unittest.main()
