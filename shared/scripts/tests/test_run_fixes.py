"""Regression tests for the v2.10.1 run report (v2.10.2)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from test_docs_tool import HANDLER, STATE, PagedApp, run


class RunFixes(PagedApp):
    def test_dirty_only_when_the_section_files_changed(self):
        sections = self.load(STATE)["sections"]
        self.change(STATE, sections={"dev:index": sections["dev:index"], "dev:app-flow": dict(sections["dev:app-flow"], files=["pay/other.go"], dirty=True)})
        self.repo.write("unrelated.txt", "noise")            # dirty tree, but not these sections' files
        self.repo.write("pay/handler.go", HANDLER + "// wip\n")
        self.tool("stamp", code=0)
        self.assertEqual({key: section["dirty"] for key, section in self.load(STATE)["sections"].items()}, {"dev:index": True, "dev:app-flow": False})

    def test_usage_spend_from_transcripts(self):
        home = Path(tempfile.mkdtemp())
        project = home / "projects" / "-repo"
        (project / "s1" / "subagents").mkdir(parents=True)
        cwd = str(self.repo.path.resolve())

        def msg(mid, ts, out, read, model="claude-sonnet-5-5", side=False):
            return json.dumps({"type": "assistant", "timestamp": ts, "cwd": cwd, "isSidechain": side,
                               "message": {"id": mid, "model": model, "usage": {"input_tokens": 10, "output_tokens": out,
                                                                                  "cache_creation_input_tokens": 5, "cache_read_input_tokens": read}}})
        (project / "s1.jsonl").write_text("\n".join([msg("m0", "2026-11-23T03:00:00Z", 999, 0),       # before the run
                                                     msg("m1", "2026-11-23T05:00:00Z", 100, 1000),
                                                     msg("m1", "2026-11-23T05:00:01Z", 100, 1000)]), encoding="utf-8")  # streamed twice
        (project / "s1" / "subagents" / "agent-a.jsonl").write_text(msg("m2", "2026-11-23T05:10:00Z", 50, 4000, side=True), encoding="utf-8")
        out = run(self.repo.path, "usage-spend", "--repo", str(self.repo.path), "--since", "2026-11-23T04:30:00Z", env=dict(os.environ, CLAUDE_CONFIG_DIR=str(home)))[1]
        self.assertEqual(out["totals"], {"input": 20, "cache_write": 10, "cache_read": 5000})
        self.assertEqual(out["transcripts"], 2)
        self.assertTrue(any(a["subagent"] for a in out["agents"]))


if __name__ == "__main__":
    unittest.main()
