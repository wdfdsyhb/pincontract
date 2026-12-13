"""round20：三种真实固件方言——AVR 寄存器名、SPL 驼峰配对、Arduino 常量声明。

背景：前三轮评审喂进来的固件都是 #define + Pxn 的"标准形状"，所以扫描器一直
显示很好。拿真实工程试才发现整类工程一个脚都认不出：

- AVR 惯写 PORTD2 / PIND3 / DDRB5（寄存器名），不是 PD2；
- 沁恒 CH32 与 STM32 老 SPL 写 GPIO_Pin_5（驼峰），不是 HAL 的 GPIO_PIN_5；
- Arduino 与大量裸机工程根本不写 #define，用 const uint8_t PIN_LED = 5;

认不出不可怕，可怕的是认不出还报"0 差异"——那是最坏的一种绿。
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

from build_fixtures import CASE1, CASE2, CASE5  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.fix import apply as fix_apply, plan as fix_plan  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import (  # noqa: E402
    check,
    normalize_pin_value,
    scan_firmware,
)

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")
FW = ROOT / "fixtures" / "firmware"


def contract_of(case):
    return build_contract(parse_snapshot(json.loads(json.dumps(case))), RULES)


def scan_text(text: str, suffix: str = ".h"):
    """把一段固件源码写进临时文件再扫，返回扫描结果。"""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("app_pins" + suffix)
        p.write_text(text, encoding="utf-8")
        return scan_firmware([p])


class AvrRegisterTest(unittest.TestCase):
    """AVR 的 PORTxn / PINxn / DDRxn。"""

    def test_three_prefixes_normalize_to_same_pin(self):
        # 三种前缀指向同一只物理脚，只是寄存器语义不同；归一化必须一致，
        # 否则固件写 PORTD2、图上是 PD2，工具会报成漂移。
        for raw in ("PORTD2", "PIND2", "DDRD2", "portd2"):
            self.assertEqual(normalize_pin_value(raw), ("PD2", "avr_reg"), raw)

    def test_port_name_still_wins_for_plain_pxn(self):
        # PB5 是 AVR 的脚名写法，走的还是 port_name 那条路，不能被 avr_reg 抢走
        self.assertEqual(normalize_pin_value("PB5"), ("PB5", "port_name"))

    def test_bare_port_is_not_a_pin(self):
        # PORTB 是整只 8 位端口。当引脚收会凭空多出一只不存在的脚。
        self.assertIsNone(normalize_pin_value("PORTB"))
        self.assertIsNone(normalize_pin_value("PIND"))
        self.assertIsNone(normalize_pin_value("DDRA"))

    def test_bare_port_gets_its_own_reason(self):
        # 跳过可以，但理由要说准：写成"认不出引脚号"会让人以为工具不认 AVR。
        scan = scan_text("#define LED_PORT PORTB\n")
        self.assertEqual(scan.pins, [])
        self.assertEqual(len(scan.notes), 1)
        self.assertIn("整只端口", scan.notes[0])

    def test_fixture_scans_four_pins(self):
        scan = scan_firmware([FW / "avr-attiny"])
        got = {p.macro: (p.pin, p.style) for p in scan.pins}
        self.assertEqual(got["BOARD_U1_LED_CTRL"], ("PA5", "avr_reg"))
        self.assertEqual(got["BOARD_U1_BUTTON"], ("PB0", "avr_reg"))
        self.assertEqual(got["BOARD_U1_I2C_SCL"], ("PB6", "avr_reg"))
        self.assertEqual(got["BOARD_U1_I2C_SDA"], ("PB7", "avr_reg"))

    def test_fixture_checks_clean_against_stm32_board(self):
        scan = scan_firmware([FW / "avr-attiny"])
        conflicts = check(contract_of(CASE5), scan.pins)
        self.assertEqual([c.code for c in conflicts if c.severity == "error"], [])


class SplPairTest(unittest.TestCase):
    """沁恒 / STM32 SPL 的 GPIO_Pin_n 驼峰配对。"""

    def test_camel_case_pin_value_recognized(self):
        # 只认 GPIO_PIN_ 会让整类工程一个脚都配不上；两种大小写都要认
        scan = scan_text("#define LED_PORT GPIOA\n#define LED_PIN GPIO_Pin_5\n")
        self.assertEqual([(p.macro, p.pin, p.style) for p in scan.pins],
                         [("LED", "PA5", "stm32_hal_pair")])

    def test_hal_style_still_works(self):
        scan = scan_text("#define BTN_PORT GPIOB\n#define BTN_PIN GPIO_PIN_0\n")
        self.assertEqual([(p.macro, p.pin) for p in scan.pins], [("BTN", "PB0")])

    def test_single_half_is_not_guessed(self):
        # 只有端口没有脚号：GPIOA 是端口不是脚，猜成 PA0 就是编答案
        scan = scan_text("#define LED_PORT GPIOA\n")
        self.assertEqual(scan.pins, [])
        self.assertEqual(scan.unparsed, [("{}".format(scan.files[0]), 1, "LED_PORT", "GPIOA")])

    def test_pair_note_is_withdrawn(self):
        # 配上对以后，原来那条"LED_PIN 认不出引脚号"的 note 就成了假话：
        # 报告里一边说认不出、一边 pins 里有 LED，读者只会以为工具坏了。
        scan = scan_text("#define LED_PORT GPIOA\n#define LED_PIN GPIO_Pin_5\n")
        self.assertEqual([n for n in scan.notes if "LED_PIN" in n], [])
        self.assertEqual(scan.unparsed, [])

    def test_fixture_checks_clean_against_stm32_board(self):
        scan = scan_firmware([FW / "ch32-spl"])
        self.assertEqual(len(scan.pins), 4)
        conflicts = check(contract_of(CASE5), scan.pins)
        self.assertEqual([c.code for c in conflicts if c.severity == "error"], [])


class ConstDeclTest(unittest.TestCase):
    """const / constexpr / static const 常量声明。"""

    def test_four_spellings(self):
        text = (
            "const uint8_t PIN_LED = 5;\n"
            "constexpr int BTN_PIN = 0;\n"
            "static const int BUZ_PIN = 6;\n"
            "constexpr uint8_t SDA_PIN = 7;\n"
        )
        scan = scan_text(text)
        self.assertEqual([(p.macro, p.pin) for p in scan.pins],
                         [("PIN_LED", "5"), ("BTN_PIN", "0"), ("BUZ_PIN", "6"), ("SDA_PIN", "7")])

    def test_multiple_declarators_on_one_line(self):
        # const int A = 1, B = 2; 是合法 C，切错会把 "1, B" 整个当值
        scan = scan_text("const int PIN_A = 1, PIN_B = 2;\n")
        self.assertEqual([(p.macro, p.pin) for p in scan.pins], [("PIN_A", "1"), ("PIN_B", "2")])

    def test_comma_inside_call_is_not_a_separator(self):
        scan = scan_text("const int LED_PIN = map(1, 2, 3);\n")
        # map() 不是引脚号，认不出要进 unparsed，而不是被切成两只脚
        self.assertEqual(scan.pins, [])
        self.assertEqual(len(scan.unparsed), 1)

    def test_function_local_is_skipped_with_reason(self):
        # 函数体里的 const 是循环计数器/临时量。const int i = 0 收成"引脚 0"
        # 会让每份带 for 循环的固件都多出一条假冲突。
        text = "void blink() {\n    const int delayMs = 500;\n}\n"
        scan = scan_text(text)
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("函数体内" in n for n in scan.notes), scan.notes)

    def test_non_const_unpinlike_is_silent(self):
        # int retry_count = 3; 既没 const 也不像引脚，连 note 都不该占——
        # 不然每份固件都会刷几十条"未当引脚扫描"。
        scan = scan_text("int retry_count = 3;\n")
        self.assertEqual(scan.pins, [])
        self.assertEqual(scan.notes, [])

    def test_const_unpinlike_is_noted(self):
        # 有 const 说明作者当常量写，值得留痕；但不能收成引脚（bufferSize 不是脚）
        scan = scan_text("const int bufferSize = 64;\n")
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("不像引脚" in n for n in scan.notes), scan.notes)

    def test_old_arduino_ledpin_without_const(self):
        # 老 Arduino 写法 int ledPin = 13; 没有 const，但名字明确是引脚
        scan = scan_text("int ledPin = 13;\n")
        self.assertEqual([(p.macro, p.pin) for p in scan.pins], [("ledPin", "13")])

    def test_fixture_checks_clean_against_esp32_board(self):
        scan = scan_firmware([FW / "arduino-const"])
        self.assertEqual(len(scan.pins), 4)
        conflicts = check(contract_of(CASE1), scan.pins)
        self.assertEqual([c.code for c in conflicts if c.severity == "error"], [])


class DialectFixTest(unittest.TestCase):
    """fix 也要认这两种写法，否则报了冲突却一条都改不了。"""

    def _plan_apply(self, source: str, case):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "app_pins.h"
            p.write_text(source, encoding="utf-8")
            conflicts = check(contract_of(case), scan_firmware([p]).pins)
            patches = fix_plan(conflicts)
            result = fix_apply(patches)
            return patches, result, p.read_text(encoding="utf-8")

    def test_const_decl_is_patched_and_semicolon_kept(self):
        # 值分组把分号吃进去的话，改出来是 "= 7   // 注释"，代码直接编不过
        src = "const uint8_t BOARD_U1_LED_CTRL = 4;   // 该改成 7\n"
        patches, _result, text = self._plan_apply(src, CASE2)
        self.assertEqual(len(patches), 1)
        self.assertIn("BOARD_U1_LED_CTRL = 7;", text)
        self.assertIn("// 该改成 7", text)

    def test_avr_prefix_is_preserved(self):
        # 换数字不换寄存器前缀：PORT 是输出、PIN 是输入、DDR 是方向，
        # 把 PORTA4 改成 5 或 PINA5 都改了代码语义，那不是修编号。
        src = "#define BOARD_U1_LED_CTRL PORTA4\n"
        patches, _result, text = self._plan_apply(src, CASE5)
        self.assertEqual(len(patches), 1)
        self.assertIn("PORTA5", text)
        self.assertNotIn("PORTA4", text)

    def test_avr_drift_fixture_all_four_patched(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "app_pins.h"
            p.write_text((FW / "avr-attiny-drift" / "app_pins.h").read_text(encoding="utf-8"),
                         encoding="utf-8")
            conflicts = check(contract_of(CASE5), scan_firmware([p]).pins)
            result = fix_apply(fix_plan(conflicts))
            text = p.read_text(encoding="utf-8")
        self.assertEqual(result.applied, 4, result.skipped)
        for want in ("PORTA5", "PINB0", "DDRB6", "PORTB7"):
            self.assertIn(want, text)
        # 改完再扫应当 0 差异
        self.assertEqual([c for c in check(contract_of(CASE5), scan_firmware([p]).pins)
                          if c.severity == "error"], [])


if __name__ == "__main__":
    unittest.main()
