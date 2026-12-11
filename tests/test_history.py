"""快照历史测试：归档去重、追加顺序、Markdown 渲染、坏行跳过。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pincontract import history  # noqa: E402


def write_snap(directory: Path, name: str, doc: dict) -> Path:
    p = directory / name
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pincontract-hist-")
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_make_entry_fields(self):
        doc = {"result": {"project": "demo", "page": "Sheet1",
                          "components": [1, 2, 3], "nets": [{"n": 1}],
                          "netlistAvailable": True, "pcb": {"x": 1}}}
        p = write_snap(self.dir, "s.json", doc)
        e = history.make_entry(p, doc)
        self.assertEqual(e["project"], "demo")
        self.assertEqual(e["page"], "Sheet1")
        self.assertEqual(e["components"], 3)
        self.assertEqual(e["nets"], 1)
        self.assertTrue(e["netlistAvailable"])
        self.assertTrue(e["pcb"])
        self.assertEqual(len(e["sha256"]), 64)

    def test_archive_dedup_by_sha(self):
        doc = {"result": {"project": "demo", "components": [], "nets": []}}
        p = write_snap(self.dir, "s.json", doc)
        self.assertTrue(history.archive(p, doc, self.dir))
        self.assertFalse(history.archive(p, doc, self.dir))
        self.assertEqual(len(history.load(self.dir)), 1)

    def test_archive_two_snapshots_keeps_order(self):
        d1 = {"result": {"project": "a", "components": [], "nets": []}}
        d2 = {"result": {"project": "b", "components": [1], "nets": []}}
        p1 = write_snap(self.dir, "a.json", d1)
        p2 = write_snap(self.dir, "b.json", d2)
        history.archive(p1, d1, self.dir)
        history.archive(p2, d2, self.dir)
        items = history.load(self.dir)
        self.assertEqual([x["project"] for x in items], ["a", "b"])

    def test_load_skips_bad_lines(self):
        log = history.log_path(self.dir)
        log.write_text('{"project":"ok"}\nNOT JSON\n\n{"project":"ok2"}\n', encoding="utf-8")
        self.assertEqual(len(history.load(self.dir)), 2)

    def test_render_escapes_pipe_in_project(self):
        d = {"result": {"project": "team|A", "page": "P|X", "components": [1], "nets": []}}
        p = write_snap(self.dir, "s.json", d)
        history.archive(p, d, self.dir)
        md = history.render_markdown(history.load(self.dir), self.dir)
        self.assertIn("team\\|A", md)
        self.assertIn("P\\|X", md)

    def test_render_empty_and_rows(self):
        self.assertIn("No snapshots", history.render_markdown([], self.dir))
        d = {"result": {"project": "demo", "page": "P", "components": [1], "nets": [2],
                        "netlistAvailable": True}}
        p = write_snap(self.dir, "s.json", d)
        history.archive(p, d, self.dir)
        md = history.render_markdown(history.load(self.dir), self.dir)
        self.assertIn("demo", md)
        self.assertIn("sha256(8)", md)


if __name__ == "__main__":
    unittest.main()
