"""PCB 实测网络对账（三层校验）的测试。

对账原则：原理图网络是契约事实，PCB 是执行结果。
- 图有板无 → error（改图后忘导网表，真事故）
- 成员不一致 → error（导了但没导全/多导）
- 板有图无 → warn（测试点、机械网络常见，不卡 CI）
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

from build_fixtures import CASE2  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.pcbcheck import compare_pcb  # noqa: E402
from pincontract.cli import main  # noqa: E402


def snap_with_pcb(pcb_nets):
    doc = json.loads(json.dumps(CASE2))
    doc["result"]["pcb"] = {
        "available": True,
        "boardName": "demo",
        "nets": [
            {"net": n, "pins": p, "degree": len(p)} for n, p in pcb_nets
        ],
    }
    return parse_snapshot(doc)


def sch_members(snap, name):
    for n in snap.nets:
        if n.net == name:
            return set(n.pins)
    return None


class PcbCompareTest(unittest.TestCase):
    def setUp(self):
        self.snap = parse_snapshot(json.loads(json.dumps(CASE2)))

    def test_identical_sch_pcb_zero_conflicts(self):
        pcb_nets = [(n.net, sorted(n.pins)) for n in self.snap.nets]
        self.assertEqual(compare_pcb(snap_with_pcb(pcb_nets)), [])

    def test_no_pcb_block_means_no_pcb_check(self):
        self.assertEqual(compare_pcb(self.snap), [])

    def test_missing_in_board_is_error(self):
        """图有板无：改图后忘导网表，最典型的三层脱节。"""
        pcb_nets = [(n.net, sorted(n.pins)) for n in self.snap.nets if n.net != "BUTTON"]
        conflicts = compare_pcb(snap_with_pcb(pcb_nets))
        codes = [c.code for c in conflicts]
        self.assertIn("PCB_NET_MISSING_IN_BOARD", codes)
        target = next(c for c in conflicts if c.code == "PCB_NET_MISSING_IN_BOARD")
        self.assertEqual(target.severity, "error")
        self.assertIn("BUTTON", target.message)
        self.assertIn("import-changes", target.fix)

    def test_member_mismatch_lists_both_sides(self):
        """同网络成员不一致：报出图侧多谁、板侧缺谁。"""
        pcb_nets = []
        for n in self.snap.nets:
            pins = sorted(n.pins)
            if n.net == "LED_CTRL":
                pins = [p for p in pins if not p.startswith("R1.")]  # 板上丢 R1.1
            pcb_nets.append((n.net, pins))
        conflicts = compare_pcb(snap_with_pcb(pcb_nets))
        target = next(c for c in conflicts if c.code == "PCB_NET_MEMBER_MISMATCH")
        self.assertEqual(target.severity, "error")
        self.assertEqual(target.net, "LED_CTRL")
        self.assertIn("R1.1", target.message)
        self.assertIn("板上缺", target.message)

    def test_extra_in_pcb_is_warn_not_error(self):
        """板有图无：常见于测试点/机械网络，定 warn 不卡 CI。"""
        pcb_nets = [(n.net, sorted(n.pins)) for n in self.snap.nets]
        pcb_nets.append(("SENSE_PAD", ["TP1.1"]))
        conflicts = compare_pcb(snap_with_pcb(pcb_nets))
        target = next(c for c in conflicts if c.code == "PCB_NET_MISSING_IN_SCHEMATIC")
        self.assertEqual(target.severity, "warn")

    def test_cli_end_to_end_with_fixture(self):
        """端到端：case4 fixture 走 main(['check', ...]) 退出码 2 且报出差异。"""
        fixture = ROOT / "fixtures" / "case4-pcb-drift.json"
        import io
        buf = io.StringIO()
        real_stdout = sys.stdout
        sys.stdout = buf
        try:
            code = main(["check", str(fixture),
                         "--firmware", str(ROOT / "fixtures" / "firmware" / "esp32s3-drift")])
        finally:
            sys.stdout = real_stdout
        self.assertEqual(code, 2)
        self.assertIn("PCB_NET_", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
