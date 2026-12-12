"""round15：真机快照回归（fixtures/live-esp32s3-led.json）。

这份快照不是手搓的，是在嘉立创EDA专业版 4.1.123 里用 easyeda CLI 1.25.2
放器件、连线、保存后，由 capture.py 原样抓下来的：
ESP32-S3-WROOM-1(U1) + 10k 限流(R1) + 红色 LED(D1)，LED_CTRL 挂在 IO4。

它钉住三件手写快照覆盖不到的真机事实：
1. sch read 的 components[] 里混着图框(sheet)与电源标记(netflag)，它们天生
   没有位号——以前一次冒出 6 条 COMPONENT_WITHOUT_DESIGNATOR 噪音。
2. footprint 是对象 {"libraryUuid","name","uuid"} 而不是字符串。
3. 41 脚模块的脚名与脚号（IO4=4），EPAD=41 这种脚也存在。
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
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import check, scan_firmware  # noqa: E402

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")
LIVE = ROOT / "fixtures" / "live-esp32s3-led.json"


def live_doc():
    return json.loads(LIVE.read_text(encoding="utf-8"))


def live_snapshot():
    return parse_snapshot(json.loads(json.dumps(live_doc())))


def live_contract():
    return build_contract(live_snapshot(), RULES)


def summary_of(con):
    return con.to_dict()["summary"]


class LiveSnapshotIngestTest(unittest.TestCase):
    def test_three_real_parts_survive(self):
        snap = live_snapshot()
        self.assertEqual([c.designator for c in snap.components], ["D1", "R1", "U1"])

    def test_sheet_and_netflags_are_not_warnings(self):
        """图框与电源标记不该被当成「器件缺位号」告警。"""
        snap = live_snapshot()
        kinds = [r.get("kind") for r in snap.dropped]
        self.assertNotIn("component", kinds, f"真机快照冒出缺位号告警：{snap.dropped}")

    def test_sheet_and_netflag_present_in_raw(self):
        """前提校验：这份快照里确实有 sheet 与 netflag，否则上一条是空转。"""
        types = [c.get("componentType") for c in live_doc()["result"]["components"]]
        self.assertIn("sheet", types)
        self.assertEqual(types.count("netflag"), 5)

    def test_part_without_designator_still_warns(self):
        """只放过非器件类型：真正的 part 缺位号仍要报，别把守卫一起拆了。"""
        doc = live_doc()
        doc["result"]["components"].append(
            {"componentType": "part", "designator": "", "primitiveId": "p-x",
             "name": "ANON", "pins": []}
        )
        snap = parse_snapshot(doc)
        self.assertIn("component", {r.get("kind") for r in snap.dropped})

    def test_footprint_object_becomes_name(self):
        """真机 footprint 是对象，直接 str() 会把 Python repr 塞进头文件注释。"""
        u1 = live_snapshot().component("U1")
        self.assertIsNotNone(u1)
        self.assertNotIn("{", u1.footprint)
        self.assertTrue(u1.footprint)

    def test_net_table_matches_eda(self):
        snap = live_snapshot()
        self.assertEqual(sorted(n.net for n in snap.nets),
                         ["3V3", "EN", "GND", "LED_A", "LED_CTRL"])
        gnd = next(n for n in snap.nets if n.net == "GND")
        self.assertEqual(gnd.degree, 4)
        self.assertIn("U1.1", gnd.pins)


class LiveContractTest(unittest.TestCase):
    def test_contract_is_clean(self):
        """真机板子本身没有设计错误：0 错 0 警，才配当基准样例。"""
        s = summary_of(live_contract())
        self.assertEqual(s["errors"], 0)
        self.assertEqual(s["warnings"], 0)
        self.assertEqual(s["controllers"], 1)
        self.assertEqual(s["signals"], 2)

    def test_led_ctrl_macro_points_to_io4(self):
        con = live_contract()
        sig = next(s for s in con.signals if s.net == "LED_CTRL")
        (designator, pin, firmware_pin) = sig.controllers[0]
        self.assertEqual(designator, "U1")
        self.assertEqual(pin, "4")
        ctrl = con.controllers[0]
        cp = next(p for p in ctrl.pins if p.number == "4")
        self.assertEqual(cp.name, "IO4")
        self.assertEqual(cp.firmware_pin, "4")


class LiveFirmwareCheckTest(unittest.TestCase):
    def _check(self, text):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "app_pins.h"
            p.write_text(text, encoding="utf-8")
            return check(live_contract(), scan_firmware([str(p)]).pins)

    def test_correct_firmware_passes(self):
        rep = self._check("#define BOARD_U1_LED_CTRL 4\n")
        self.assertEqual([c.code for c in rep if c.severity == "error"], [])

    def test_wrong_pin_number_caught(self):
        """真机现场那条：固件写 5，图上挂 IO4。"""
        rep = self._check("#define BOARD_U1_LED_CTRL 5\n")
        self.assertIn("PIN_NUMBER_MISMATCH", [c.code for c in rep])


if __name__ == "__main__":
    unittest.main()
