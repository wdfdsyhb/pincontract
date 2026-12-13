"""round21：第二组真实固件写法——CubeMX 两半、Zephyr 的 nRF 映射、LL 库、8051 位声明。

第一组（round20）补了 AVR 寄存器名、SPL 驼峰配对、Arduino 常量声明。拿另一批
真实工程再试，又漏了四类：

- CubeMX 生成的 main.h 写 LED_CTRL_Pin + LED_CTRL_GPIO_Port，后缀是 _Pin/_GPIO_Port，
  不是 _PIN/_PORT——旧配对逻辑一个脚都配不上，整类 STM32 工程全落空；
- Zephyr 的 nRF 工程写 NRF_GPIO_PIN_MAP(0, 4)，端口与脚号在参数里；
- STM32 LL 库写 LL_GPIO_PIN_5，多一个 LL_ 前缀；
- 8051（STC/AT89）写 sbit LED = P1^0;，是 Keil C51 的关键字扩展，既不是 #define
  也没有类型关键字。

共同点还是那句：认不出不可怕，认不出还报"0 差异"最坏。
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

from build_fixtures import CASE5, CASE7, CASE8  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.fix import apply as fix_apply, plan as fix_plan  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import (  # noqa: E402
    _norm,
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


def errors_of(conflicts):
    return [c for c in conflicts if c.severity == "error"]


class CubeMxPairTest(unittest.TestCase):
    """CubeMX 的 _Pin / _GPIO_Port 两半。"""

    def test_pair_is_recognized(self):
        scan = scan_text(
            "#define LED_CTRL_Pin       GPIO_PIN_5\n"
            "#define LED_CTRL_GPIO_Port GPIOA\n"
        )
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got.get("LED_CTRL"), "PA5")

    def test_long_suffix_wins_over_short(self):
        # _GPIO_Port 必须先于 _Port 试，否则 base 会被切成 "LED_CTRL_GPIO"，
        # 两半永远配不上。
        scan = scan_text(
            "#define LED_CTRL_Pin       GPIO_PIN_5\n"
            "#define LED_CTRL_GPIO_Port GPIOA\n"
        )
        self.assertEqual([p.macro for p in scan.pins], ["LED_CTRL"])

    def test_raw_value_keeps_original_suffix(self):
        # 报告里要读得到固件里那两行原样，不能统一改写成下划线式
        scan = scan_text(
            "#define LED_CTRL_Pin       GPIO_PIN_5\n"
            "#define LED_CTRL_GPIO_Port GPIOA\n"
        )
        self.assertEqual(scan.pins[0].raw_value, "GPIOA + GPIO_PIN_5")

    def test_single_half_is_not_guessed(self):
        # 只有脚号没有端口：不知道是哪个口，猜一个比不认更糟
        scan = scan_text("#define LED_CTRL_Pin GPIO_PIN_5\n")
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("LED_CTRL_Pin" in n for n in scan.notes))

    def test_fixture_checks_clean(self):
        scan = scan_firmware([FW / "cubemx-main"])
        self.assertEqual(len(scan.pins), 4)
        self.assertEqual(errors_of(check(contract_of(CASE5), scan.pins)), [])


class LlPrefixTest(unittest.TestCase):
    """STM32 LL 库的 LL_GPIO_PIN_n。"""

    def test_ll_prefix_pairs(self):
        scan = scan_text(
            "#define LED_CTRL_Pin       LL_GPIO_PIN_5\n"
            "#define LED_CTRL_GPIO_Port GPIOA\n"
        )
        self.assertEqual([p.pin for p in scan.pins], ["PA5"])

    def test_fixture_checks_clean(self):
        scan = scan_firmware([FW / "ll-pins"])
        self.assertEqual([p.pin for p in scan.pins], ["PA5"])


class NrfMapTest(unittest.TestCase):
    """Zephyr 的 NRF_GPIO_PIN_MAP / NRF_PIN。"""

    def test_map_function_unpacks_port_and_pin(self):
        self.assertEqual(normalize_pin_value("NRF_GPIO_PIN_MAP(0, 4)"), ("P0.4", "nrf_map"))
        self.assertEqual(normalize_pin_value("NRF_PIN(1, 15)"), ("P1.15", "nrf_map"))

    def test_whitespace_tolerated(self):
        self.assertEqual(normalize_pin_value("NRF_GPIO_PIN_MAP( 0 , 4 )"), ("P0.4", "nrf_map"))

    def test_dotted_names_keep_author_written_digits(self):
        # 作者写 P1.2 就回 P1.2，写 P1.02 就回 P1.02：报告要照抄，不能替人补零
        self.assertEqual(normalize_pin_value("P1.2"), ("P1.2", "nrf_port"))
        self.assertEqual(normalize_pin_value("P1.02"), ("P1.02", "nrf_port"))

    def test_compare_layer_normalizes_padding(self):
        # 比较层统一补两位：P0.4 与 P0.04 是同一只脚，不补齐会互相报漂移
        self.assertEqual(_norm("P0.4"), _norm("P0.04"))
        self.assertEqual(_norm("p1.2"), "P1.02")

    def test_fixture_checks_clean_with_mixed_forms(self):
        # fixture 里映射函数与 P0.26 两种写法混着用，都要对上同一张图
        scan = scan_firmware([FW / "nrf-zephyr"])
        self.assertEqual(len(scan.pins), 4)
        self.assertEqual(errors_of(check(contract_of(CASE7), scan.pins)), [])


class Sbit8051Test(unittest.TestCase):
    """8051 的 sbit 位声明。"""

    def test_sbit_value_normalizes(self):
        self.assertEqual(normalize_pin_value("P1^0"), ("P1.0", "sbit_8051"))
        self.assertEqual(normalize_pin_value("P3^7"), ("P3.7", "sbit_8051"))

    def test_sbit_declaration_is_scanned(self):
        scan = scan_text("sbit LED = P1^0;\n")
        self.assertEqual([(p.macro, p.pin, p.style) for p in scan.pins],
                         [("LED", "P1.0", "sbit_8051")])

    def test_trailing_comment_kept_out_of_value(self):
        scan = scan_text("sbit LED = P1^0;   /* 板载灯 */\n")
        self.assertEqual([p.pin for p in scan.pins], ["P1.0"])

    def test_nested_sbit_is_skipped(self):
        # 函数里的 sbit 不是板级事实（Keil 里其实也不允许，但别假设源码合法）
        scan = scan_text("void f(void) {\n    sbit LED = P1^0;\n}\n")
        self.assertEqual(scan.pins, [])

    def test_8051_mcu_is_recognized(self):
        # 认不出主控，整张图就没有 controllers，sbit 一个也对不上
        for name in ("STC89C52RC", "AT89C52", "STC15W408AS", "STC8H1K08"):
            case = {
                "result": {
                    "components": [{
                        "designator": "U1", "primitiveId": "p", "componentType": "part",
                        "name": name, "uniqueId": "u", "footprint": "Package_DIP:DIP-40",
                        "supplierId": "", "x": 0.0, "y": 0.0,
                        "pins": [{"number": "1", "name": "P1.0", "net": "A"}],
                    }],
                    "nets": [], "netCount": 0, "floatingPins": [], "floatingPinCount": 0,
                    "netlistAvailable": True,
                    "check": {"errors": 0, "warnings": 0, "items": []},
                }
            }
            self.assertTrue(is_mcu(parse_snapshot(case).components[0]), name)

    def test_non_mcu_still_rejected(self):
        case = {
            "result": {
                "components": [{
                    "designator": "U9", "primitiveId": "p", "componentType": "part",
                    "name": "W25Q64", "uniqueId": "u", "footprint": "Package_SO:SOIC-8",
                    "supplierId": "", "x": 0.0, "y": 0.0,
                    "pins": [{"number": "1", "name": "CS", "net": "A"}],
                }],
                "nets": [], "netCount": 0, "floatingPins": [], "floatingPinCount": 0,
                "netlistAvailable": True,
                "check": {"errors": 0, "warnings": 0, "items": []},
            }
        }
        self.assertFalse(is_mcu(parse_snapshot(case).components[0]))

    def test_fixture_checks_clean(self):
        scan = scan_firmware([FW / "stc89-sbit"])
        self.assertEqual(len(scan.pins), 4)
        self.assertEqual(errors_of(check(contract_of(CASE8), scan.pins)), [])


class Dialect2FixTest(unittest.TestCase):
    """fix 也得认这几种写法，否则报了冲突一条都改不了。"""

    def _plan_apply(self, source: str, case):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "app_pins.h"
            p.write_text(source, encoding="utf-8")
            conflicts = check(contract_of(case), scan_firmware([p]).pins)
            patches = fix_plan(conflicts)
            result = fix_apply(patches)
            return patches, result, p.read_text(encoding="utf-8")

    def test_sbit_keeps_caret_form(self):
        # 写成 "P1.0" 编译器直接报错：^ 是位寻址，不是可以换掉的装饰
        src = "sbit BOARD_U1_LED_CTRL = P1^1;   /* 该改成 P1^0 */\n"
        patches, _r, text = self._plan_apply(src, CASE8)
        self.assertEqual(len(patches), 1)
        self.assertIn("P1^0", text)
        self.assertIn("/* 该改成 P1^0 */", text)
        self.assertNotIn('"P1.0"', text)

    def test_sbit_drift_fixture_all_four_patched(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "app_pins.h"
            p.write_text((FW / "stc89-sbit-drift" / "app_pins.h").read_text(encoding="utf-8"),
                         encoding="utf-8")
            conflicts = check(contract_of(CASE8), scan_firmware([p]).pins)
            result = fix_apply(fix_plan(conflicts))
            text = p.read_text(encoding="utf-8")
        self.assertEqual(result.applied, 4, result.skipped)
        for want in ("P1^0", "P3^2", "P2^3", "P0^7"):
            self.assertIn(want, text)
        self.assertEqual(errors_of(check(contract_of(CASE8), scan_firmware([p]).pins)), [])

    def test_cubemx_halves_patched_separately(self):
        # 配对后的宏名 <BASE> 在文件里不存在，只有 _Pin 与 _GPIO_Port 两半；
        # 整行改成 "PA5" 会让 CubeMX 下次生成时覆盖，也丢掉两半的语义。
        src = ("#define BOARD_U1_LED_CTRL_Pin       GPIO_PIN_6\n"
               "#define BOARD_U1_LED_CTRL_GPIO_Port GPIOB\n")
        patches, _r, text = self._plan_apply(src, CASE5)
        self.assertEqual(len(patches), 2)
        self.assertIn("GPIO_PIN_5", text)
        self.assertIn("GPIOA", text)
        self.assertNotIn("GPIOB", text)
        self.assertNotIn('"PA5"', text)

    def test_ll_pin_prefix_survives(self):
        from pincontract.fix import _style_value

        self.assertEqual(_style_value("LL_GPIO_PIN_6", "PA5"), "LL_GPIO_PIN_5")
        self.assertEqual(_style_value("GPIOB", "PA5"), "GPIOA")


if __name__ == "__main__":
    unittest.main()
