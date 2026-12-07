"""gen 产物回头过 check 必须干净（自洽性回归）。

真机踩到的：拿 gen 生成的头文件当固件去 check，工具把自己生成的
SPARE_/LOCKED_ 宏判成「指向不存在的网络」和「占用保留脚」，一次报 5 条假 ERROR。
生成物和校验器必须同一口径，否则用户第一次跑 check 就被吓住。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

from build_fixtures import CASE1, CASE2  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.c_header import render_header  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import check, parse_firmware  # noqa: E402

RULES = ROOT / "fixtures" / "pin-rules.json"


def contract_of(case):
    snap = parse_snapshot(json.loads(json.dumps(case)))
    return build_contract(snap, RuleSet.load(RULES))


class SelfConsistencyTest(unittest.TestCase):
    def _roundtrip(self, case, tmp_name):
        import tempfile

        contract = contract_of(case)
        header = render_header(contract, filename=tmp_name)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / tmp_name
            f.write_text(header, encoding="utf-8")
            pins = parse_firmware([f])
            return check(contract, pins), pins

    def test_generated_header_passes_own_check(self):
        """gen 出来的头文件再喂 check，必须 0 差异。"""
        conflicts, pins = self._roundtrip(CASE1, "board_pins.h")
        self.assertGreater(len(pins), 0)
        self.assertEqual([c.to_dict() for c in conflicts], [])

    def test_spare_macro_not_reported_as_missing_net(self):
        """SPARE_ 宏不能被判成「网络不存在」。"""
        conflicts, _ = self._roundtrip(CASE1, "board_pins.h")
        bad = [c for c in conflicts if c.code == "NET_NOT_IN_SCHEMATIC"]
        self.assertEqual(bad, [])

    def test_locked_macro_not_reported_as_reserved(self):
        """LOCKED_ 宏是说明性定义，不能被判成「占用保留脚」。"""
        conflicts, _ = self._roundtrip(CASE1, "board_pins.h")
        bad = [c for c in conflicts if c.code == "FIRMWARE_PIN_ON_RESERVED"]
        self.assertEqual(bad, [])

    def test_net_decl_macro_not_treated_as_pin(self):
        """_NET 宏的值是网络名（如 "IO0"），不能被当成引脚号。

        真机踩到的：ESP32-S3 工程里 IO0 既是引脚名又是网络名，
        gen 生成的 BOARD_U1_IO0_NET "IO0" 被 string 模式解析成引脚 IO0，
        拿它去查引脚表查不到，就报「原理图里没有这个网络」——
        网络明明就在图里，而且就接在这只脚上。
        """
        from pincontract.lint import parse_firmware as pf

        import tempfile

        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "net_decl.h"
            f.write_text(
                '#define BOARD_U1_IO0 0\n'
                '#define BOARD_U1_IO0_NET "IO0"\n'
                '#define BOARD_U1_LED_CTRL_NET "LED_CTRL"\n',
                encoding="utf-8",
            )
            pins = pf([f])
        macros = {p.macro for p in pins}
        self.assertEqual(macros, {"BOARD_U1_IO0"}, "只有引脚宏该被收进来，实际：" + str(macros))

    def test_stale_spare_after_repin_is_reported(self):
        """改版后旧头文件里的 SPARE 宏要被抓出来——这才是它该报的时候。"""
        # 用 case2（LED 挪到焊盘 7）的头文件，去对 case1（LED 在焊盘 4）的图
        import tempfile

        contract2 = contract_of(CASE2)
        header = render_header(contract2, filename="board_pins.h")
        contract1 = contract_of(CASE1)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_text(header, encoding="utf-8")
            conflicts = check(contract1, parse_firmware([f]))
        codes = {c.code for c in conflicts}
        self.assertTrue(
            codes & {"PIN_SPARE_STALE", "PIN_NUMBER_MISMATCH", "NET_NOT_IN_SCHEMATIC"},
            "旧头文件对新图必须报出差异，实际：" + str(codes),
        )


if __name__ == "__main__":
    unittest.main()
