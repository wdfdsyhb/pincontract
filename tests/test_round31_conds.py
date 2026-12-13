"""round31：条件编译求值器的真实写法（常量、#elif 链、嵌套、撤下重定义）。

这一层出错的方式特别隐蔽：不报错，只是安静地选了错的分支，
然后报出「这块板接错线了」。本轮修的两处都是这样——
#if 0x0200 > 0x0100 求不出（十六进制被当成标识符）、
#if/#elif 链命中第一支后 #else 也生效（同一宏被两条分支各定义一次）。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.lint import _eval_cond, scan_firmware  # noqa: E402

CASE1 = ROOT / "fixtures" / "case1-esp32s3-clean.json"


def _scan(src: str, defines: dict[str, str] | None = None):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "app_pins.h"
        p.write_text(src, encoding="utf-8")
        return scan_firmware([td], defines=defines or {})


class LiteralTest(unittest.TestCase):
    def test_hex_literals(self):
        self.assertTrue(_eval_cond("if", "0x0200 > 0x0100", {}))
        self.assertFalse(_eval_cond("if", "0x0200 > 0x0300", {}))

    def test_hex_against_define(self):
        self.assertTrue(_eval_cond("if", "HAL >= 0x0100", {"HAL": "0x0201"}))

    def test_integer_suffixes(self):
        self.assertTrue(_eval_cond("if", "1U", {}))
        self.assertTrue(_eval_cond("if", "X > 1U", {"X": "2"}))
        self.assertTrue(_eval_cond("if", "VER >= 0x0200UL", {"VER": "0x0201"}))
        self.assertTrue(_eval_cond("if", "1ULL", {}))

    def test_octal_is_base8(self):
        self.assertTrue(_eval_cond("if", "010 == 8", {}))

    def test_c_integer_division(self):
        """C 里 7/2 是 3；按 Python 的 3.5 算会把整支判假。"""
        self.assertTrue(_eval_cond("if", "7/2 == 3", {}))
        self.assertIsNone(_eval_cond("if", "7/2 == 3.5", {}))

    def test_unknown_identifiers_stay_unknown(self):
        self.assertIsNone(_eval_cond("if", "BOARD_REV >= 2", {}))

    def test_empty_define_value_is_unknown(self):
        self.assertIsNone(_eval_cond("if", "BOARD_REV", {"BOARD_REV": ""}))

    def test_defined_guard(self):
        self.assertTrue(_eval_cond("if", "defined(BOARD_REV) && BOARD_REV >= 2", {"BOARD_REV": "2"}))
        self.assertFalse(_eval_cond("if", "defined(BOARD_REV) && BOARD_REV >= 2", {"BOARD_REV": "1"}))
        self.assertIsNone(_eval_cond("if", "defined(BOARD_REV) && BOARD_REV >= 2", {}))

    def test_not_defined(self):
        self.assertTrue(_eval_cond("if", "!defined(X)", {}))
        self.assertFalse(_eval_cond("if", "!defined(X)", {"X": "1"}))


class ElifChainTest(unittest.TestCase):
    """命中第一支之后，后面的 #elif/#else 一律不编。"""

    SRC = """#define HW_REV 3
#if HW_REV >= 3
#define LED 4
#elif HW_REV == 2
#define LED 5
#else
#define LED 9
#endif
"""

    def test_only_first_branch_taken(self):
        got = _scan(self.SRC).pins
        self.assertEqual([p.raw_value for p in got], ["4"], "同一宏只能留下命中的那一支")

    def test_else_not_taken_when_elif_hit(self):
        src = """#define HW_REV 2
#if HW_REV >= 3
#define LED 4
#elif HW_REV == 2
#define LED 5
#else
#define LED 9
#endif
"""
        got = _scan(src).pins
        self.assertEqual([p.raw_value for p in got], ["5"])

    def test_else_taken_when_nothing_hit(self):
        src = """#define HW_REV 1
#if HW_REV >= 3
#define LED 4
#elif HW_REV == 2
#define LED 5
#else
#define LED 9
#endif
"""
        got = _scan(src).pins
        self.assertEqual([p.raw_value for p in got], ["9"])

    def test_unknown_first_branch_marks_conditional(self):
        """第一支求不出：两支都得留，且都标条件定义，不能替用户选一边。"""
        src = """#if HW_REV >= 3
#define LED 4
#else
#define LED 9
#endif
"""
        got = _scan(src).pins
        self.assertEqual(sorted(p.raw_value for p in got), ["4", "9"])
        self.assertTrue(all(p.conditional for p in got))

    def test_nested_inner_off_when_outer_off(self):
        src = """#define FEATURE 0
#if FEATURE
  #if 1
    #define LED 4
  #endif
#endif
"""
        self.assertEqual([p.macro for p in _scan(src).pins if p.macro == "LED"], [])


class NestedAndUndefTest(unittest.TestCase):
    def test_nested_two_levels(self):
        src = """#define HW_REV 3
#define FEATURE_LEVEL 2
#if defined(FEATURE_LEVEL) && FEATURE_LEVEL >= 2
  #if HW_REV >= 3
    #define BTN 5
  #else
    #define BTN 4
  #endif
#else
  #define BTN 5
#endif
"""
        self.assertEqual([p.raw_value for p in _scan(src).pins], ["5"])

    def test_undef_then_redefine_keeps_last(self):
        src = """#define LED 0
#undef LED
#define LED 5
"""
        got = _scan(src).pins
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].raw_value, "5")

    def test_undef_in_dead_branch_is_noop(self):
        """#if 0 里的 #undef 一定没生效，不能把真定义吞掉。"""
        src = """#define LED 4
#if 0
#undef LED
#endif
"""
        got = _scan(src).pins
        self.assertEqual([p.raw_value for p in got], ["4"])


class CondChainFixtureTest(unittest.TestCase):
    """fixtures/firmware/esp32s3-condchain：五种写法混排，对 case1 原理图。"""

    FW = ROOT / "fixtures" / "firmware" / "esp32s3-condchain"

    def _pins(self, defines=None):
        return {p.macro: p.raw_value for p in scan_firmware([str(self.FW)], defines=defines or {}).pins}

    def test_default_values_match_schematic(self):
        pins = self._pins()
        self.assertEqual(pins["BOARD_U1_LED_CTRL"], "4")
        self.assertEqual(pins["BOARD_U1_BUTTON"], "5")
        self.assertEqual(pins["BOARD_U1_I2C_SDA"], "8", "#undef 后重定义要留最后那条")

    def test_define_overrides_ifndef_default(self):
        pins = self._pins({"HW_REV": "1"})
        self.assertEqual(pins["BOARD_U1_LED_CTRL"], "3", "-D 压过源码里的 #ifndef 默认值")
        self.assertEqual(pins["BOARD_U1_BUTTON"], "4")

    def test_feature_switch_does_not_shift_button(self):
        self.assertEqual(self._pins({"FEATURE_LEVEL": "1"})["BOARD_U1_BUTTON"], "5")

    def test_end_to_end_exit_codes(self):
        from pincontract.cli import main

        with tempfile.TemporaryDirectory() as td:
            js = Path(td) / "r.json"
            base = ["check", str(CASE1), "--firmware", str(self.FW), "--json", str(js)]
            self.assertEqual(main(base), 0, "默认值下与原理图一致")
            self.assertEqual(main(base + ["--define", "HW_REV=1"]), 2, "v1 板 LED 在 IO3，原理图是 IO4")
            self.assertEqual(main(base + ["--define", "HW_REV=2"]), 2, "v2 板 LED 在 IO5，原理图是 IO4")


if __name__ == "__main__":
    unittest.main()
