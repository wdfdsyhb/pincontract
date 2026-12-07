"""真实 3 页 + 已布线 PCB 工程的快照测试（demo/snapshot-3page-pcb.json）。

来源：2026-12-07 用 capture.py --all-pages --with-pcb 从本机嘉立创EDA 抓的
esp32s3-ai-module-board，原样入库，不是构造数据。

这组用例锁住三件真机上验过、但构造 fixtures 造不出来的事：
1. 多页合并后，跨页网络的成员是各页之和（单页读会漏一半，三层校验必然误报）；
2. PCB 焊盘反推的网络成员与原理图侧同构，能直接对账；
3. 板上没有 MCU 时 gen 必须报 NO_CONTROLLER 而不是编一份空契约。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot, parse_snapshot  # noqa: E402
from pincontract.pcbcheck import compare_pcb  # noqa: E402

LIVE = ROOT / "demo" / "snapshot-3page-pcb.json"
RULES = ROOT / "fixtures" / "pin-rules.json"


class ThreePageSnapshotTest(unittest.TestCase):
    def setUp(self):
        if not LIVE.exists():
            self.skipTest("demo/snapshot-3page-pcb.json 不存在")
        self.raw = json.loads(LIVE.read_text(encoding="utf-8"))
        self.body = self.raw.get("result") or self.raw
        self.snap = parse_snapshot(json.loads(json.dumps(self.raw)))

    def test_three_pages_merged(self):
        """3 页合并后 46 器件 32 网络——少一页就对不上 PCB。"""
        self.assertEqual(self.body.get("mergedPages"), 3)
        self.assertEqual(len(self.snap.components), 46)
        self.assertEqual(len(self.snap.nets), 32)

    def test_cross_page_net_has_members_from_both_pages(self):
        """LED_DIN 跨页：P1 出 U1.11，P3 出 D1.4，合并后必须两个都在。

        真机实测单页读时 P1 只有 U1.11、P3 只有 D1.4，
        板上却是两者之和——不合并就是 12 条假冲突的根源。
        """
        led = next(n for n in self.snap.nets if n.net == "LED_DIN")
        self.assertIn("U1.11", led.pins)
        self.assertIn("D1.4", led.pins)

    def test_pcb_block_available_and_member_shaped(self):
        """PCB 块来自焊盘反推，结构与原理图侧同构（designator.pin）。"""
        self.assertTrue(self.snap.pcb_available)
        pcb_net = next(n for n in self.snap.pcb_nets if n.net == "LED_DIN")
        self.assertIn("D1.4", pcb_net.pins)
        self.assertIn("U1.11", pcb_net.pins)

    def test_sch_and_pcb_member_counts_align(self):
        """合并正确时，图侧与板侧的网络成员应完全一致，PCB 冲突 0 条。"""
        conflicts = compare_pcb(self.snap)
        self.assertEqual([c.to_dict() for c in conflicts], [])

    def test_no_controller_reported_not_invented(self):
        """这块板是排针载板、板上无 MCU，必须报 NO_CONTROLLER，不许编空契约。"""
        contract = build_contract(self.snap, RuleSet.load(RULES))
        doc = contract.to_dict()
        codes = {i["code"] for i in doc["issues"]}
        self.assertIn("NO_CONTROLLER", codes)
        self.assertEqual(doc["controllers"], [])


if __name__ == "__main__":
    unittest.main()
