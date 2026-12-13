"""round22：第三组真实固件写法——Mbed 的 PA_5、瑞萨 FSP 的 BSP_IO_PORT、TI 的 gpioPortA。

前两组（round20/round21）补了 AVR 寄存器名、两行式配对、C 常量、8051 sbit、
nRF 映射函数、LL 前缀。再换一批工程，还漏三类：

- ARM Mbed OS 写 PA_5（端口字母 + 下划线 + 脚号），既不是 Pxn 也不是 GPIO_PIN_n；
- 瑞萨 RA + FSP 写 BSP_IO_PORT_00_PIN_04（两位十进制端口 + 两位十进制脚号）；
- TI SimpleLink / MSP432 / CC13xx 写 gpioPortA + 4（端口不是 GPIOx，脚号是裸数字）；
- Silicon Labs EFM32 写 gpioPortA, 5（同一行逗号式，不拆两半）。

最后两类都在考验同一件事：端口与脚号分开写时，只认半边就等于没认。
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

from build_fixtures import CASE5, CASE9  # noqa: E402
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


def mcu_named(name: str):
    """造一个只含一颗器件的快照，用来单测 is_mcu 的型号识别。"""
    case = {
        "result": {
            "components": [{
                "designator": "U1", "primitiveId": "p", "componentType": "part",
                "name": name, "uniqueId": "u", "footprint": "Package_QFP:LQFP-64",
                "supplierId": "", "x": 0.0, "y": 0.0,
                "pins": [{"number": "1", "name": "P004", "net": "A"}],
            }],
            "nets": [], "netCount": 0, "floatingPins": [], "floatingPinCount": 0,
            "netlistAvailable": True,
            "check": {"errors": 0, "warnings": 0, "items": []},
        }
    }
    return parse_snapshot(case).components[0]


def scan_text(text: str, suffix: str = ".h"):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("app_pins" + suffix)
        p.write_text(text, encoding="utf-8")
        return scan_firmware([p])


class MbedPinTest(unittest.TestCase):
    """ARM Mbed 的 PA_5：端口字母 + 下划线 + 脚号。"""

    def test_normalize(self):
        self.assertEqual(normalize_pin_value("PA_5"), ("PA5", "mbed_pin"))
        self.assertEqual(normalize_pin_value("PB_0"), ("PB0", "mbed_pin"))
        self.assertEqual(normalize_pin_value("pc_13"), ("PC13", "mbed_pin"))

    def test_same_pin_as_plain(self):
        # PA_5 与 PA5 必须是同一只脚，否则同一个工程换个写法就报漂移
        self.assertEqual(normalize_pin_value("PA_5")[0], normalize_pin_value("PA5")[0])

    def test_not_confused_with_gpio_pin(self):
        # GPIO_PIN_5 是脚号半边，不能被 Mbed 正则抢走
        self.assertIsNone(normalize_pin_value("GPIO_PIN_5"))

    def test_fixture_clean(self):
        c = contract_of(CASE5)
        scan = scan_firmware([FW / "mbed-pins"])
        self.assertEqual([x for x in check(c, scan.pins) if x.severity == "error"], [])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got["BOARD_U1_LED_CTRL"], "PA5")
        self.assertEqual(got["BOARD_U1_I2C_SDA"], "PB7")


class RenesasFspTest(unittest.TestCase):
    """瑞萨 RA 的 BSP_IO_PORT_00_PIN_04。"""

    def test_normalize(self):
        self.assertEqual(
            normalize_pin_value("BSP_IO_PORT_00_PIN_04"), ("P004", "renesas_bsp"))
        self.assertEqual(
            normalize_pin_value("BSP_IO_PORT_01_PIN_00"), ("P100", "renesas_bsp"))

    def test_port_leading_zero_dropped_pin_kept(self):
        # 端口是十进制数（去前导零），脚号是两位定长（保留前导零）：
        # P004 是 0 号口的 4 号脚，P100 是 1 号口的 0 号脚，两者不能都去零。
        self.assertEqual(normalize_pin_value("BSP_IO_PORT_00_PIN_00")[0], "P000")
        self.assertEqual(normalize_pin_value("BSP_IO_PORT_02_PIN_15")[0], "P215")

    def test_family_rule_maps_symbol_name(self):
        # 符号库写 P004，规则表要把它推成固件侧的 P004；
        # 没有这条规则时 firmwarePin 为空，check 会拿物理脚号 2 去比，必然报漂移。
        c = contract_of(CASE9)
        pin = [p for p in c.controllers[0].pins if p.name == "P004"][0]
        self.assertEqual(pin.firmware_pin, "P004")

    def test_fixture_clean(self):
        c = contract_of(CASE9)
        scan = scan_firmware([FW / "renesas-fsp"])
        conflicts = check(c, scan.pins)
        self.assertEqual([x for x in conflicts if x.severity == "error"], [])
        self.assertEqual({p.pin for p in scan.pins},
                         {"P004", "P005", "P100", "P101"})

    def test_mcu_recognized(self):
        for name in ("R7FA4M1AB3CFM", "R7FA4M2AD3CFP", "R7FA6M5BH3CFC"):
            self.assertTrue(is_mcu(mcu_named(name)), name)


class TiPortTest(unittest.TestCase):
    """TI SimpleLink 的 gpioPortA + 4：端口不是 GPIOx，脚号是裸数字。"""

    def test_pair_with_bare_number(self):
        scan = scan_text(
            "#define LED_PORT gpioPortA\n"
            "#define LED_PIN  5\n"
        )
        pairs = [p for p in scan.pins if p.macro == "LED"]
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0].pin, "PA5")
        self.assertEqual(pairs[0].style, "stm32_hal_pair")

    def test_raw_value_copied_verbatim(self):
        # 报告要抄固件原样，不能统一改写成 "GPIOA + GPIO_PIN_5"，
        # 否则作者在自己的代码里找不到这一行。
        scan = scan_text(
            "#define LED_PORT gpioPortA\n"
            "#define LED_PIN  5\n"
        )
        pair = [p for p in scan.pins if p.macro == "LED"][0]
        self.assertEqual(pair.raw_value, "gpioPortA + 5")

    def test_octal_pin_number(self):
        # 与 normalize 同一套口径：010 是 8 号脚，08 连合法常量都不是
        scan = scan_text(
            "#define LED_PORT gpioPortB\n"
            "#define LED_PIN  010\n"
        )
        pair = [p for p in scan.pins if p.macro == "LED"][0]
        self.assertEqual(pair.pin, "PB8")

    def test_bad_octal_not_paired(self):
        scan = scan_text(
            "#define LED_PORT gpioPortB\n"
            "#define LED_PIN  08\n"
        )
        self.assertEqual([p for p in scan.pins if p.macro == "LED"], [])

    def test_port_half_alone_not_guessed(self):
        # 只有端口那一半时不许猜成脚号
        scan = scan_text("#define LED_PORT gpioPortA\n")
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("LED_PORT" in u[2] for u in scan.unparsed))

    def test_fixture_clean(self):
        c = contract_of(CASE5)
        scan = scan_firmware([FW / "ti-simplelink"])
        self.assertEqual([x for x in check(c, scan.pins) if x.severity == "error"], [])
        self.assertEqual({p.macro: p.pin for p in scan.pins}["BOARD_U1_LED_CTRL"], "PA5")


class Efm32PairTest(unittest.TestCase):
    """EFM32 的 gpioPortA, 5：端口与脚号在同一行的逗号式。"""

    def test_normalize(self):
        self.assertEqual(normalize_pin_value("gpioPortA, 5"), ("PA5", "efm32_pair"))
        self.assertEqual(normalize_pin_value("gpioPortB,15"), ("PB15", "efm32_pair"))

    def test_not_confused_with_single_port(self):
        self.assertIsNone(normalize_pin_value("gpioPortA"))

    def test_fixture_clean(self):
        c = contract_of(CASE5)
        scan = scan_firmware([FW / "efm32-pair"])
        self.assertEqual([x for x in check(c, scan.pins) if x.severity == "error"], [])
        self.assertEqual({p.macro: p.pin for p in scan.pins}["BOARD_U1_I2C_SCL"], "PB6")

    def test_mcu_recognized(self):
        for name in ("EFM32GG11B820F2048", "EFR32MG21A020F768", "MSP432P401R", "CC1352R1F3"):
            self.assertTrue(is_mcu(mcu_named(name)), name)


class Dialect3FixTest(unittest.TestCase):
    """fix 要跟上：只换编号，不换写法。"""

    def _apply(self, case, fw):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "app_pins.h"
            work.write_bytes((FW / fw / "app_pins.h").read_bytes())
            conflicts = check(contract_of(case), scan_firmware([work]).pins)
            result = fix_apply(fix_plan(conflicts))
            return result, work.read_text(encoding="utf-8")

    def test_mbed_keeps_underscore(self):
        # PA_4 -> PA_5，下划线留着。改成 PA5 在 Mbed 里不是合法宏。
        result, text = self._apply(CASE5, "mbed-pins-drift")
        self.assertEqual(result.applied, 1)
        self.assertIn("#define BOARD_U1_LED_CTRL  PA_5", text)
        self.assertNotIn("#define BOARD_U1_LED_CTRL  PA_4", text)

    def test_renesas_keeps_two_digit_form(self):
        # BSP_IO_PORT_01_PIN_04 -> BSP_IO_PORT_00_PIN_04，两位定长不能丢
        result, text = self._apply(CASE9, "renesas-fsp-drift")
        self.assertEqual(result.applied, 1)
        self.assertIn("#define BOARD_U1_LED_CTRL  BSP_IO_PORT_00_PIN_04", text)
        self.assertNotIn("#define BOARD_U1_LED_CTRL  BSP_IO_PORT_01_PIN_04", text)

    def test_efm32_keeps_comma_form(self):
        # gpioPortB, 5 -> gpioPortA, 5，逗号式整行改写，不能拼出 "PA5" 5
        result, text = self._apply(CASE5, "efm32-pair-drift")
        self.assertEqual(result.applied, 1)
        self.assertIn("gpioPortA, 5", text)
        self.assertNotIn('"PA5"', text)

    def test_ti_changes_both_halves_not_to_literal(self):
        # 两半各改各的：端口 gpioPortB->gpioPortA、脚号 4->5。
        # 任何一半被改成 "PA5" 字面量都算毁代码。
        result, text = self._apply(CASE5, "ti-simplelink-drift")
        self.assertEqual(result.applied, 2)
        self.assertIn("BOARD_U1_LED_CTRL_PORT  gpioPortA", text)
        self.assertIn("BOARD_U1_LED_CTRL_PIN   5", text)
        self.assertNotIn('"PA5"', text)

    def test_ti_drift_reported(self):
        scan = scan_firmware([FW / "ti-simplelink-drift"])
        conflicts = check(contract_of(CASE5), scan.pins)
        errs = [c for c in conflicts if c.severity == "error"]
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0].code, "PIN_NUMBER_MISMATCH")
        self.assertEqual(errs[0].expected, "PA5")


if __name__ == "__main__":
    unittest.main()
