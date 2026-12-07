"""diff 子命令的测试：case1↔case2 是天然的硬件改版对（LED 从 IO4 挪到 IO7）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.ingest import load_snapshot  # noqa: E402
from pincontract.schdiff import diff_snapshots  # noqa: E402
from pincontract.cli import main  # noqa: E402

CASE1 = str(ROOT / "fixtures" / "case1-esp32s3-clean.json")
CASE2 = str(ROOT / "fixtures" / "case2-esp32s3-repin.json")


class SchDiffTest(unittest.TestCase):
    def test_identical_snapshots_no_changes(self):
        a = load_snapshot(CASE1)
        b = load_snapshot(CASE1)
        self.assertEqual(diff_snapshots(a, b), [])

    def test_repin_reports_both_sides_of_move(self):
        """IO4 挪到 IO7：U1.4 悬空、U1.7 接上 LED_CTRL，两条都要报。"""
        changes = diff_snapshots(load_snapshot(CASE1), load_snapshot(CASE2))
        codes = {c.code for c in changes}
        self.assertEqual(codes, {"PIN_NET_CHANGED"})
        by_key = {(c.designator, c.pin): c for c in changes}
        moved_out = by_key[("U1", "4")]
        moved_in = by_key[("U1", "7")]
        self.assertEqual((moved_out.old, moved_out.new), ("LED_CTRL", "-"))
        self.assertEqual((moved_in.old, moved_in.new), ("-", "LED_CTRL"))
        self.assertIn("U1.7 新接网络 LED_CTRL", moved_in.message)

    def test_cli_diff_exit_2_on_change(self):
        code = main(["diff", CASE1, CASE2])
        self.assertEqual(code, 2)

    def test_cli_diff_exit_0_on_same(self):
        code = main(["diff", CASE1, CASE1])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
