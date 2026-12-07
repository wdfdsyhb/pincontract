"""真实 5 页工程的回归：esp32s3-integrated（36 器件 / 36 网络 / 已布线 PCB）。

与 test_real_3page 的区别：这份快照有真正的 MCU（ESP32-S3-WROOM-1），
所以能覆盖"识别主控 → 生成头文件 → 回头自校验"的完整闭环；
3 页那份是排针载板，只能验到 NO_CONTROLLER 为止。

顺带锁住一个真机 bug：gen 生成的 BOARD_U1_IO0_NET "IO0" 是网络名声明，
但 "IO0" 同时长得像引脚名，曾被当成引脚宏去查表，报"原理图里没有这个网络"。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.c_header import render_header  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import check, parse_firmware  # noqa: E402
from pincontract.pcbcheck import compare_pcb  # noqa: E402

SNAP = ROOT / "demo" / "snapshot-5page-integrated.json"
RULES = ROOT / "fixtures" / "pin-rules.json"


class Real5PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(SNAP.read_text(encoding="utf-8"))
        cls.snap = parse_snapshot(cls.raw)
        cls.contract = build_contract(cls.snap, RuleSet.load(RULES))

    def test_snapshot_is_merged_from_five_pages(self):
        body = self.raw["result"]
        self.assertEqual(body["mergedPages"], 5)
        self.assertEqual(body["componentCount"], 36)
        self.assertEqual(body["netCount"], 36)

    def test_page_label_reports_merge(self):
        """头文件的「图页」字段要能自证这是 5 页拼出来的，不能写「整张原理图」。

        这份快照是 capture --all-pages 抓的，没有单一页 uuid；
        ingest 从 mergedPages 兜出「5 页合并」，验收目标第 2 条的溯源才立得住。
        """
        self.assertEqual(self.snap.page, "5 页合并")

    def test_controller_is_recognised(self):
        """有真 MCU 才谈得上生成契约。"""
        doc = self.contract.to_dict()
        self.assertEqual(len(doc["controllers"]), 1)
        self.assertEqual(doc["controllers"][0]["designator"], "U1")
        self.assertGreater(len(doc["signals"]), 20)

    def test_pcb_matches_schematic(self):
        """图上 36 条网络，板上也是 36 条，不该有对账冲突。"""
        self.assertTrue(self.snap.pcb_available)
        self.assertEqual(compare_pcb(self.snap), [])

    def test_generated_header_passes_own_check(self):
        """gen → 写文件 → parse → check 必须 0 差异。

        这条是 _NET 宏误判的回归：一旦 _NET 被当引脚，这里立刻冒出
        NET_NOT_IN_SCHEMATIC，且正好是网络名与引脚名重名的那几只脚。
        """
        header = render_header(self.contract, filename="board_pins.h")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_text(header, encoding="utf-8")
            pins = parse_firmware([f])
            conflicts = check(self.contract, pins)
        self.assertGreater(len(pins), 20)
        self.assertEqual([c.to_dict() for c in conflicts], [])

    def test_net_decl_never_becomes_pin_macro(self):
        """头文件里的 *_NET 宏不得出现在解析出的引脚列表里。"""
        header = render_header(self.contract, filename="board_pins.h")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_text(header, encoding="utf-8")
            pins = parse_firmware([f])
        bad = [p.macro for p in pins if p.macro.endswith("_NET")]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
