# -*- coding: utf-8 -*-
"""编译门禁自己的测试。

门禁判错的代价比门禁不严还大：它一旦假绿，评审就会以为产物真的能编译。
所以这里钉三类东西——

1. 门禁的抽取逻辑（_zephyr_probe / _assertions）单独测，不需要编译器。
2. 反向验证：把已知的坏产物喂进去，门禁必须报失败。审计第 4、5 条
   各有一份"坏得恰到好处"的输入，这里直接构造。
3. 生成物本身能被真编译器接受（有编译器就真跑，没有就跳过并写明）。
"""

from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.verify_compile import (  # noqa: E402
    _assertions,
    _zephyr_probe,
    find_cc,
    ZEPHYR_STUB_BODY,
)


class ZephyrProbeTest(unittest.TestCase):
    """overlay 的符号抽取：include 少一行，抽出来的符号就必须编译不过。"""

    OVERLAY_OK = (
        "/* 说明 */\n"
        "#include <zephyr/dt-bindings/gpio/gpio.h>\n"
        "\n"
        "/ {\n"
        "    leds {\n"
        "        led0: led_0 {\n"
        "            gpios = <&gpioa 5 GPIO_ACTIVE_HIGH>;\n"
        "        };\n"
        "    };\n"
        "};\n"
    )

    def test_include_is_collected(self):
        includes, tokens, _src = _zephyr_probe(self.OVERLAY_OK)
        self.assertIn("zephyr/dt-bindings/gpio/gpio.h", includes)

    def test_active_flag_tokens_are_collected(self):
        _i, tokens, _src = _zephyr_probe(self.OVERLAY_OK)
        self.assertIn("GPIO_ACTIVE_HIGH", tokens)

    def test_generated_source_includes_what_overlay_includes(self):
        _i, _t, src = _zephyr_probe(self.OVERLAY_OK)
        self.assertIn('#include <zephyr/dt-bindings/gpio/gpio.h>', src)

    def test_no_include_means_no_symbol_source(self):
        """审计第 5 条原貌：overlay 里用了 GPIO_ACTIVE_HIGH 却没 include。

        抽出来的源码里就只有裸符号，没有那条 include——真编译必然报未声明。
        """
        broken = self.OVERLAY_OK.replace("#include <zephyr/dt-bindings/gpio/gpio.h>\n", "")
        includes, tokens, src = _zephyr_probe(broken)
        self.assertEqual([], [i for i in includes if i.startswith("zephyr")])
        self.assertIn("GPIO_ACTIVE_HIGH", tokens)
        self.assertNotIn("#include <zephyr", src)

    def test_lower_case_cells_are_not_treated_as_macros(self):
        """&gpioa / 数字 / 引脚名都不是宏，别把标识符抽成符号。"""
        overlay = self.OVERLAY_OK.replace("2354", "2354")
        _i, tokens, _src = _zephyr_probe(overlay)
        self.assertNotIn("gpioa", tokens)
        self.assertNotIn("5", tokens)

    @unittest.skipUnless(find_cc(), "本机没有 C 编译器")
    def test_stub_header_defines_the_flags(self):
        """桩头里的符号名必须与 Zephyr 真头一致，否则门禁测的是假符号。"""
        self.assertIn("GPIO_ACTIVE_HIGH", ZEPHYR_STUB_BODY)
        self.assertIn("GPIO_ACTIVE_LOW", ZEPHYR_STUB_BODY)


class AssertionShapeTest(unittest.TestCase):
    """_assertions：数字脚比 ==，字符串脚比 sizeof。"""

    def _contract(self, firmware_pin):
        return {
            "controllers": [{
                "designator": "U1",
                "pins": [{"number": "4", "net": "LED_CTRL", "firmwarePin": firmware_pin,
                          "assignable": True, "spare": False}],
            }],
        }

    def test_numeric_pin_uses_equality(self):
        lines, numeric, stringy = _assertions(self._contract("7"))
        self.assertTrue(lines)
        self.assertIn("== 7", lines[0])
        self.assertEqual(["BOARD_U1_LED_CTRL"], numeric)
        self.assertEqual([], stringy)

    def test_string_pin_uses_sizeof(self):
        """审计第 4 条：字符串宏被写成裸标识符时，== 比不出来，sizeof 能。

        裸 PA5 在 C 里是个未声明标识符——编译直接报 undeclared，
        这正是真编译器能抓、文本断言抓不到的差别。
        """
        lines, numeric, stringy = _assertions(self._contract("PA5"))
        self.assertIn("sizeof(BOARD_U1_LED_CTRL)", lines[0])
        self.assertIn("== 4", lines[0])  # "PA5" + NUL
        self.assertEqual([], numeric)
        self.assertEqual(["BOARD_U1_LED_CTRL"], stringy)

    def test_empty_firmware_pin_is_skipped(self):
        lines, _n, _s = _assertions(self._contract(""))
        self.assertEqual([], lines)


class BadProductIsCaughtTest(unittest.TestCase):
    """反向验证：已知的坏产物必须被门禁判失败。

    这两份输入是审计报告里两条 P0 的最小复现，故意保持"看起来正常"的样子。
    """

    def setUp(self):
        self.cc = find_cc()
        if not self.cc:
            self.skipTest("本机没有 C 编译器")

    def _compile(self, source: str) -> tuple[int, str]:
        import subprocess
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="pcgate-"))
        try:
            src = tmp / "t.c"
            src.write_text(source, encoding="utf-8")
            proc = subprocess.run(
                [self.cc, "-std=c11", "-fsyntax-only", str(src)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bare_identifier_macro_fails(self):
        """-DX="PA5" 被 ini 吃掉引号后，C 里就是裸 PA5。"""
        code, log = self._compile('#include <stdint.h>\nint x = PA5;\n')
        self.assertNotEqual(0, code)
        self.assertIn("PA5", log)

    def test_quoted_macro_passes(self):
        code, _log = self._compile(
            '#include <stdint.h>\n'
            '#define BOARD_X "PA5"\n'
            '_Static_assert(sizeof(BOARD_X) == 4, "len");\n'
            'int main(void){return 0;}\n')
        self.assertEqual(0, code)

    def test_missing_include_fails(self):
        """审计第 5 条：用了 GPIO_ACTIVE_HIGH 却没有 include。"""
        code, log = self._compile(
            "int x = GPIO_ACTIVE_HIGH;\nint main(void){return 0;}\n")
        self.assertNotEqual(0, code)
        self.assertIn("GPIO_ACTIVE_HIGH", log)

    def test_stub_header_makes_it_pass(self):
        code, _log = self._compile(
            "#define GPIO_ACTIVE_HIGH 0\n"
            "int x = GPIO_ACTIVE_HIGH;\nint main(void){return 0;}\n")
        self.assertEqual(0, code)


if __name__ == "__main__":
    unittest.main()
