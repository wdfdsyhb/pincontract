"""公开开源工程语料的两份真实快照测试（demo/corpus/）。

来源（2026-12-15 用 easyeda 1.25.2 + 嘉立创EDA 4.1.123 的 capture --all-pages --with-pcb 抓取）：
- snapshot-robot-esp32s3.json：UnCrash-ORG/esp32_s3_central_control（2 页，80 器件 63 网络）
- snapshot-cybertrack-a1.json：miclle/cybertrack（CyberTrack-A1，6 页，119 器件 79 网络，Apache-2.0）

两份都是别人画好的真实工程，不是构造 fixture：引脚命名、跨页网络、已布线 PCB 都在。
这组用例锁住：多页合并的页数、主控识别、PCB 对账、生成的头文件能回读、规则解析出的脚数。

另有 gps_tracker 那份（nrf52840 gps tracker，Apache-2.0）在抓取时因跨页重复位号 C2 被工具
明确拒绝（同一设计ator 两个 primitiveId），记录在 docs/CASES.md 的边界一栏。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.c_header import render_header  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.pcbcheck import compare_pcb  # noqa: E402

CORPUS = ROOT / "demo" / "corpus"
RULES_PATH = ROOT / "fixtures" / "pin-rules.json"


class _CorpusCase:
    """共用断言，不继承 TestCase（避免基类被 discover 当用例跑）。"""

    FILE = ""
    PAGES = 0
    COMPONENTS = 0
    NETS = 0
    CONTROLLER = ""
    MCU_NAME = ""

    @classmethod
    def setUpClass(cls):
        path = CORPUS / cls.FILE
        if not path.exists():
            raise unittest.SkipTest("demo/corpus/" + cls.FILE + " 不存在")
        cls.raw = json.loads(path.read_text(encoding="utf-8"))
        cls.snap = parse_snapshot(cls.raw)
        cls.rules = RuleSet.load(RULES_PATH)
        cls.contract = build_contract(cls.snap, cls.rules)
        cls.doc = cls.contract.to_dict()

    def test_merged_pages_and_counts(self):
        body = self.raw["result"]
        self.assertEqual(body["mergedPages"], self.PAGES)
        self.assertEqual(body["componentCount"], self.COMPONENTS)
        self.assertEqual(body["netCount"], self.NETS)
        self.assertEqual(len(self.raw["result"]["pages"]), self.PAGES)

    def test_controller_recognised(self):
        ctrls = self.doc["controllers"]
        self.assertEqual(len(ctrls), 1)
        self.assertEqual(ctrls[0]["designator"], self.CONTROLLER)
        self.assertIn(self.MCU_NAME, ctrls[0]["name"])

    def test_pcb_netlist_present(self):
        pcb = self.raw["result"].get("pcb") or {}
        self.assertTrue(pcb.get("available"))
        self.assertEqual(pcb.get("netCount"), self.NETS) if "netCount" in pcb else None
        self.assertGreater(len(pcb.get("nets") or {}), 0)

    def test_header_generates_and_is_reproducible(self):
        text = render_header(self.contract)
        self.assertIn("BOARD_" + self.CONTROLLER + "_", text)
        self.assertEqual(text, render_header(self.contract))
        self.assertGreater(len(text.splitlines()), 50)

    def test_no_error_issues(self):
        issues = self.doc["issues"]
        errors = [i for i in issues if i.get("severity") == "error"]
        self.assertEqual(errors, [])
        self.assertEqual(self.doc["summary"]["errors"], 0)

    # 每份语料自己报 PCB 对账的期望（默认全过）
    PCB_ERRORS = 0
    PCB_WARNS = 0

    def test_pcb_reconciliation_counts(self):
        """PCB 对账冲突数如实断言：Robot 的板子比原理图旧，CyberTrack 完全一致。

        不把「有冲突」藏起来：这两份是别人画的真工程，Robot 仓库的 PCB 明显落后于
        原理图（10 条网络板上缺、5 条成员不一致），工具如实报出就是正确行为。
        """
        conflicts = compare_pcb(self.snap)
        errors = [c for c in conflicts if getattr(c, "severity", "") == "error"]
        warns = [c for c in conflicts if getattr(c, "severity", "") == "warn"]
        self.assertEqual(len(errors), self.PCB_ERRORS)
        self.assertEqual(len(warns), self.PCB_WARNS)


class RobotCorpusTest(_CorpusCase, unittest.TestCase):
    FILE = "snapshot-robot-esp32s3.json"
    PAGES = 2
    COMPONENTS = 80
    NETS = 63
    CONTROLLER = "U2"
    MCU_NAME = "ESP32-S3-WROOM-1U-N4"
    # 2026-12-15 实测：原理图比 PCB 新 —— 15 条 error + 10 条 warn，工具如实报出
    PCB_ERRORS = 15
    PCB_WARNS = 10


class CyberTrackCorpusTest(_CorpusCase, unittest.TestCase):
    FILE = "snapshot-cybertrack-a1.json"
    PAGES = 6
    COMPONENTS = 119
    NETS = 79
    CONTROLLER = "U1"
    MCU_NAME = "ESP32-S3-WROOM-1-N16R8"


class MazeCarCorpusTest(unittest.TestCase):
    """NewbieXvwu/maze-car（MIT，2026-12-15 抓）：1 页 12 器件 27 网络，U1 EA_AGENT__ESP32_S3_MOD。

    这块板由仓库里 layout.py 生成 EDA 工程，PCB 未导入网表（pcb.available=False），
    工具如实记录 note，不假装有 PCB 对账。
    """

    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((CORPUS / "snapshot-maze-car.json").read_text(encoding="utf-8"))
        cls.snap = parse_snapshot(cls.raw)
        cls.rules = RuleSet.load(RULES_PATH)
        cls.contract = build_contract(cls.snap, cls.rules)
        cls.doc = cls.contract.to_dict()

    def test_counts(self):
        body = self.raw["result"]
        self.assertEqual(body["mergedPages"], 1)
        self.assertEqual(body["componentCount"], 12)
        self.assertEqual(body["netCount"], 27)

    def test_controller_and_assignable(self):
        ctrls = self.doc["controllers"]
        self.assertEqual(len(ctrls), 1)
        self.assertEqual(ctrls[0]["designator"], "U1")
        self.assertIn("ESP32_S3_MOD", ctrls[0]["name"])
        assignable = [p for p in ctrls[0]["pins"] if p.get("assignable")]
        self.assertEqual(len(assignable), 19)

    def test_pcb_unavailable_recorded(self):
        pcb = self.raw["result"].get("pcb") or {}
        self.assertFalse(pcb.get("available"))
        self.assertIn("未导入网表", pcb.get("note", ""))

    def test_header_reproducible_and_clean(self):
        text = render_header(self.contract)
        self.assertEqual(text, render_header(self.contract))
        self.assertIn("BOARD_U1_", text)
        self.assertEqual(self.doc["summary"]["errors"], 0)


if __name__ == "__main__":
    unittest.main()
