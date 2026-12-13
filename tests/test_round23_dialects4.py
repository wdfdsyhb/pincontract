"""round23：第四组真实固件写法——PIC 的位寻址 SFR。

前三组（round20/21/22）补了 AVR 寄存器名、两行式配对、C 常量、8051 sbit、
nRF 映射函数、LL 前缀、Mbed、瑞萨 FSP、TI 两半式、EFM32 逗号式。
再换一批工程，还漏一类：

- Microchip PIC 的 XC8 写 `#define LED LATBbits.LATB3`（外层是寄存器，内层才是脚）；
- 同一家的 XC16/XC32 省掉 bits，写 `PORTA.RA2`；
- 有人干脆直接写脚名 `#define LED RB3`（与符号脚名同形）。

这类最容易犯的错不是「认不出」，是「认成别家的脚」：PIC 的 RA2 与 STM32 的 PA2
长得像但不是一个体系，折成一个会让图板对账串台。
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

from build_fixtures import CASE10  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.fix import apply as fix_apply, plan as fix_plan  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import (  # noqa: E402
    check,
    normalize_pin_value,
    scan_firmware,
)
from pincontract.roles import is_mcu  # noqa: E402

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")
FW = ROOT / "fixtures" / "firmware"


def contract_of(case):
    return build_contract(parse_snapshot(json.loads(json.dumps(case))), RULES)


def scan_text(text: str, suffix: str = ".h"):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("app_pins" + suffix)
        p.write_text(text, encoding="utf-8")
        return scan_firmware([p])


class PicSfrTest(unittest.TestCase):
    """XC8 的 LATBbits.LATB3 与 XC16/XC32 的 PORTA.RA2。"""

    def test_normalize_three_forms(self):
        # 三种写法指向同一只脚，必须归一成同一个值
        self.assertEqual(normalize_pin_value("LATBbits.LATB3"), ("RB3", "pic_sfr"))
        self.assertEqual(normalize_pin_value("PORTAbits.RA2"), ("RA2", "pic_sfr"))
        self.assertEqual(normalize_pin_value("PORTA.RA2"), ("RA2", "pic_sfr"))

    def test_output_input_direction_same_pin(self):
        # LAT 是输出锁存、PORT 是输入、TRIS 是方向，三者是同一只脚的不同寄存器
        self.assertEqual(normalize_pin_value("LATBbits.LATB3")[0],
                         normalize_pin_value("TRISBbits.TRISB3")[0])
        self.assertEqual(normalize_pin_value("LATBbits.LATB3")[0],
                         normalize_pin_value("PORTBbits.RB3")[0])

    def test_not_folded_into_stm32(self):
        # PIC 的 RA2 不是 STM32 的 PA2：折成一个会让图板对账串台
        self.assertNotEqual(normalize_pin_value("PORTA.RA2")[0],
                            normalize_pin_value("PA2")[0])

    def test_mismatched_port_not_guessed(self):
        # PORTA 的 SFR 里没有 RB3，写错了不猜
        self.assertIsNone(normalize_pin_value("PORTAbits.RB3"))
        self.assertIsNone(normalize_pin_value("PORTA.RB3"))

    def test_bare_name(self):
        self.assertEqual(normalize_pin_value("RB3"), ("RB3", "pic_bare"))
        self.assertEqual(normalize_pin_value("rb3"), ("RB3", "pic_bare"))

    def test_fixture_clean(self):
        c = contract_of(CASE10)
        scan = scan_firmware([FW / "pic-xc8"])
        self.assertEqual([x for x in check(c, scan.pins) if x.severity == "error"], [])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got["BOARD_U1_LED_CTRL"], "RB3")
        self.assertEqual(got["BOARD_U1_BUTTON"], "RA2")

    def test_fixture_no_unparsed(self):
        scan = scan_firmware([FW / "pic-xc8"])
        self.assertEqual([u[2] for u in scan.unparsed], [])

    def test_pic_is_mcu(self):
        snap = parse_snapshot(json.loads(json.dumps(CASE10)))
        ctl = [c for c in snap.components if c.designator == "U1"][0]
        self.assertTrue(is_mcu(ctl))

    def test_rules_table_has_pic_family(self):
        # 没有家族规则时 firmwarePin 是空的，check 会拿物理脚号去比（假红）
        c = contract_of(CASE10)
        ctl = c.controllers[0]
        pins = {p.name: p.firmware_pin for p in ctl.pins}
        self.assertEqual(pins["RB3"], "RB3")
        self.assertEqual(pins["RC3"], "RC3")


class PicFixTest(unittest.TestCase):
    """改号不能毁形态：SFR 换端口时外层也得跟着换。"""

    def test_keep_sfr_shape(self):
        text = "#define LED  LATBbits.LATB5\n"
        scan = scan_text(text)
        self.assertEqual(scan.pins[0].pin, "RB5")

    def test_drift_all_fixed(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "app_pins.h").write_text(
                (FW / "pic-xc8-drift" / "app_pins.h").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            c = contract_of(CASE10)
            scan = scan_firmware([d])
            conflicts = check(c, scan.pins)
            patches = fix_plan(conflicts)
            self.assertEqual(len(patches), 2)
            result = fix_apply(patches)
            self.assertEqual(result.applied, 2)
            body = (d / "app_pins.h").read_text(encoding="utf-8")
            self.assertIn("LATBbits.LATB3", body)
            self.assertIn("PORTAbits.RA2", body)
            # 不许出现字符串字面量，也不许丢掉 bits
            self.assertNotIn('"RB3"', body)
            self.assertNotIn("LATB.RB3", body)
            again = check(c, scan_firmware([d]).pins)
            self.assertEqual([x for x in again if x.severity == "error"], [])

    def test_style_value_cross_port(self):
        from pincontract.fix import _style_value

        # 换到另一个端口时，外层 SFR 也得跟着换：LATB 的寄存器里没有 RC1
        self.assertEqual(_style_value("LATBbits.LATB5", "RC1"), "LATCbits.LATC1")
        self.assertEqual(_style_value("PORTA.RA2", "RA3"), "PORTA.RA3")
        # 裸脚名直接换，不加引号
        self.assertEqual(_style_value("RC3", "RB5"), "RB5")


if __name__ == "__main__":
    unittest.main()
