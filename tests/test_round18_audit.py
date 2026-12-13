"""round18：第二轮评审（m27613）的问题回归。

每条都对一个真实会踩到的写法：
- 电源/地网络名过宽（VBAT_SENSE 被当供电）与过窄（3.3V / GNDA 不认）
- is_mcu 用原始脚名匹配，PB0_SPI1_SCK 这种带后缀的脚认不出主控
- 板卡版本条件编译（#if BOARD_REV == 1）把没启用的分支当现状
- 跳过规则静默吞掉 DEBUG_LED / MOTOR_NET 这类真引脚宏
- 零填充脚号 IO08 生成出非法八进制
- 常量 gpio 模板永不命中、reservedPins 缺 pattern 锁死全脚
- fix --patch 剩 error 仍 exit 0、--rules 指目录抛栈、explain 读到数组抛栈
- capture 多页只 enrich 第一页、型号落在 device.name 时回填不上
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import capture as capture_mod  # noqa: E402  (capture.py 在仓库根)
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.emit.c_header import render_header  # noqa: E402
from pincontract.lint import (  # noqa: E402
    normalize_pin_value,
    scan_firmware,
)
from pincontract.mdtext import cell  # noqa: E402
from pincontract.model import Component, Pin  # noqa: E402
from pincontract.roles import (  # noqa: E402
    classify_pin,
    is_ground_net,
    is_io_pin_name,
    is_mcu,
    is_power_net,
    is_rail_net,
)

sys.path.insert(0, str(ROOT / "fixtures"))
from build_fixtures import CASE1  # noqa: E402

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
            if exc.code and not isinstance(exc.code, int):
                print(exc.code, file=err)
    return code, out.getvalue(), err.getvalue()


def mcu(designator="U9", name="STM32F103C8T6", pin_names=(), footprint="LQFP-48"):
    return Component(
        designator=designator,
        primitive_id="pid-" + designator,
        component_type="part",
        name=name,
        unique_id="uid-" + designator,
        footprint=footprint,
        supplier_id="",
        x=0.0,
        y=0.0,
        pins=[Pin(number=str(i + 1), name=n, net=None) for i, n in enumerate(pin_names)],
    )


class PowerNetClassification(unittest.TestCase):
    """电源/地识别：过宽会吞掉采样信号，过窄会把电压轨当 GPIO。"""

    def test_sense_and_enable_are_not_rails(self):
        for net in ("VBAT_SENSE", "VCC_SENSE", "VIN_SENSE", "VDD_ADC", "PWR_EN", "VBAT_MON"):
            with self.subTest(net=net):
                self.assertFalse(is_rail_net(net), net + " 是信号，不是供电")
                self.assertFalse(is_power_net(net), net + " 是信号，不是供电")

    def test_sense_net_pin_stays_assignable(self):
        role = classify_pin("IO4", "4", "VBAT_SENSE", False)
        self.assertEqual(role.role, "gpio", "电池采样脚不能因为名字带 VBAT 就锁成 power")

    def test_voltage_rails_are_recognised(self):
        for net in ("3.3V", "+3.3V", "5.0V", "1.8V", "3V3A", "AVCC", "VDD_3V3"):
            with self.subTest(net=net):
                self.assertTrue(is_power_net(net), net + " 应当认成电源轨")

    def test_ground_variants(self):
        for net in ("GND", "GNDA", "AGND", "PGND", "EARTH", "VSS"):
            with self.subTest(net=net):
                self.assertTrue(is_ground_net(net), net + " 应当认成地")
                self.assertFalse(is_power_net(net), net + " 是地不是电源")


class ControllerDetection(unittest.TestCase):
    """is_mcu 的脚名匹配必须过 pin_variants，否则带后缀的 PB/PC/PD 全漏。"""

    def test_suffixed_pin_names_detected(self):
        for name in ("PB0_SPI1_SCK", "PC0_USART1_TX", "PD0_GPIO", "PB1_I2C1_SCL", "PC1_ADC12_IN11"):
            with self.subTest(name=name):
                self.assertTrue(is_io_pin_name(name), name + " 是 IO 脚名")

    def test_placeholder_part_with_suffixed_pins_is_mcu(self):
        pins = ("PB0_SPI1_SCK", "PB1_I2C1_SCL", "PC0_USART1_TX", "PC1_ADC12_IN11",
                "PD0_GPIO", "PD1_CAN_TX") + tuple("X%d" % i for i in range(1, 43))
        part = mcu(name="={Manufacturer Part}", pin_names=pins)
        self.assertTrue(is_mcu(part), "占位符型号 + 带后缀脚名仍应认出主控")

    def test_plain_pa_pins_still_work(self):
        self.assertTrue(is_mcu(mcu(pin_names=("PA5", "PA6", "PA7", "PB0", "PB1"))))


def _scan(text, name="app_pins.h", defines=None):
    tmp = Path(tempfile.mkdtemp())
    f = tmp / name
    f.write_text(text, encoding="utf-8")
    return scan_firmware([str(f)], defines=defines)


class PreprocessorBranches(unittest.TestCase):
    """条件编译：求不出的分支不能当现状，求得出的按 --define 走。"""

    def test_if_zero_is_skipped(self):
        scan = _scan("#if 0\n#define BOARD_U1_LED 4\n#endif\n#define BOARD_U1_BTN 7\n")
        macros = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(macros, {"BOARD_U1_BTN": "7"})

    def test_board_rev_branches_are_conditional(self):
        text = (
            "#if BOARD_REV == 1\n"
            "#define BOARD_U1_LED 4\n"
            "#else\n"
            "#define BOARD_U1_LED 7\n"
            "#endif\n"
        )
        scan = _scan(text)
        self.assertEqual(len(scan.pins), 2, "两个分支都要记下来，标成条件定义")
        self.assertTrue(all(p.conditional for p in scan.pins))

    def test_define_selects_active_branch(self):
        text = (
            "#if BOARD_REV == 1\n"
            "#define BOARD_U1_LED 4\n"
            "#else\n"
            "#define BOARD_U1_LED 7\n"
            "#endif\n"
        )
        scan = _scan(text, defines={"BOARD_REV": "2"})
        self.assertEqual([(p.macro, p.pin, p.conditional) for p in scan.pins],
                         [("BOARD_U1_LED", "7", False)])

    def test_header_guard_is_not_conditional(self):
        text = "#ifndef APP_PINS_H\n#define APP_PINS_H\n#define BOARD_U1_LED 4\n#endif\n"
        scan = _scan(text)
        real = [p for p in scan.pins if p.macro == "BOARD_U1_LED"]
        self.assertEqual(len(real), 1)
        self.assertFalse(real[0].conditional, "头文件卫哨不该让整份文件变条件定义")

    def test_undef_drops_stale_definition(self):
        text = "#define BOARD_U1_LED 4\n#undef BOARD_U1_LED\n#define BOARD_U1_LED 7\n"
        scan = _scan(text)
        self.assertEqual([p.pin for p in scan.pins if p.macro == "BOARD_U1_LED"], ["7"])


class SkipRules(unittest.TestCase):
    """跳过规则必须只跳配置项，而且跳了要留痕。"""

    def test_real_pin_macros_are_scanned(self):
        text = "#define DEBUG_LED 5\n#define TAG_PIN 6\n#define BOARD_LED 7\n"
        scan = _scan(text)
        macros = {p.macro for p in scan.pins}
        self.assertIn("DEBUG_LED", macros)
        self.assertIn("TAG_PIN", macros)

    def test_net_suffix_with_numeric_value_is_a_pin(self):
        scan = _scan("#define MOTOR_NET 5\n")
        self.assertEqual([p.pin for p in scan.pins if p.macro == "MOTOR_NET"], ["5"])

    def test_net_suffix_with_string_value_is_declaration(self):
        scan = _scan('#define MOTOR_NET "MOTOR_CTRL"\n')
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("网络名声明" in n for n in scan.notes))

    def test_config_names_are_skipped_but_noted(self):
        scan = _scan("#define APP_I2C_TIMEOUT_MS 1000\n#define BOARD_U1_LED 4\n")
        self.assertEqual([p.macro for p in scan.pins], ["BOARD_U1_LED"])
        self.assertTrue(any("APP_I2C_TIMEOUT_MS" in n for n in scan.notes), "跳过必须留痕")

    def test_board_rev_is_config_not_pin(self):
        # 板卡版本宏最常见：#define BOARD_REV 1 被当成"引脚 1"扫进来，
        # 在真实板子上就会多报一条 PIN_NOT_IN_SCHEMATIC。
        scan = _scan("#define BOARD_REV 1\n#define BOARD_U1_LED 4\n")
        self.assertEqual([p.macro for p in scan.pins], ["BOARD_U1_LED"])

    def test_skipped_notes_are_capped(self):
        text = "".join(f"#define CONFIG_ITEM_{i} {i}\n" for i in range(40))
        scan = _scan(text)
        self.assertEqual(scan.pins, [])
        self.assertLessEqual(len(scan.notes), 20, "跳过记录要有上限，别把报告刷满")


class OctalHandling(unittest.TestCase):
    """零填充脚号：C 的八进制语义要认，非法八进制要报。"""

    def test_leading_zero_is_octal(self):
        self.assertEqual(normalize_pin_value("010"), ("8", "octal_int"))

    def test_illegal_octal_rejected_with_note(self):
        self.assertIsNone(normalize_pin_value("08"))
        scan = _scan("#define BOARD_U1_LED 08\n")
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("非法八进制" in n for n in scan.notes))

    def test_header_emits_decimal(self):
        """IO08 这种脚名生成到头文件里必须是 8，不能是 08（C 里是非法八进制）。"""
        self.assertEqual(normalize_pin_value("010"), ("8", "octal_int"))
        self.assertIsNone(normalize_pin_value("008"), "008 里 8 不是八进制数字，编译器会报错")
        contract = build_contract(parse_snapshot(CASE1), RULES)
        header = render_header(contract, filename="board_pins.h")
        self.assertNotRegex(header, r"#define \w+ 0\d", "头文件里不能出现前导零的脚号")


class RuleTable(unittest.TestCase):
    """规则表的两种静默失效：常量模板永不命中、缺 pattern 锁全脚。"""

    def _load(self, doc):
        tmp = Path(tempfile.mkdtemp()) / "rules.json"
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        return RuleSet.load(str(tmp))

    def test_constant_gpio_template_matches(self):
        rs = self._load({"familyRules": [
            {"id": "builtin-led", "match": {"pinName": "^LED_BUILTIN$"}, "gpio": "2"}
        ]})
        part = mcu(name="ESP32-S3-WROOM-1", pin_names=("LED_BUILTIN",))
        got, rid = rs.firmware_pin("LED_BUILTIN", part)
        self.assertEqual((got, rid), ("2", "builtin-led"))

    def test_reserved_pin_without_pattern_is_rejected(self):
        with self.assertRaises(ValueError) as cm:
            self._load({"reservedPins": [{"reason": "锁死", "families": ["stm32"]}]})
        self.assertIn("pattern", str(cm.exception))

    def test_reserved_pin_with_pattern_still_works(self):
        rs = self._load({"reservedPins": [
            {"pattern": "^PA13", "reason": "SWDIO", "families": ["stm32"]}
        ]})
        part = mcu(pin_names=("PA13_SWDIO",))
        self.assertEqual(rs.reserved_reason("PA13_SWDIO", part), "SWDIO")


class CliContracts(unittest.TestCase):
    """退出码与崩溃面：CI 只认退出码，抛栈等于不可用。"""

    def test_rules_pointing_at_directory(self):
        code, _, err = run_cli(["gen", str(FIXTURES / "case1-esp32s3-clean.json"),
                                "--rules", str(FIXTURES)])
        self.assertEqual(code, 1)
        self.assertIn("目录", err)
        self.assertNotIn("Traceback", err)

    def test_explain_rejects_json_array(self):
        tmp = Path(tempfile.mkdtemp()) / "report.json"
        tmp.write_text("[1, 2, 3]", encoding="utf-8")
        code, _, err = run_cli(["explain", str(tmp), "--offline"])
        self.assertEqual(code, 1)
        self.assertIn("顶层不是对象", err)
        self.assertNotIn("Traceback", err)

    def test_fix_patch_returns_two_when_errors_remain(self):
        # case2 固件：一条可修的脚号错 + 一条网络名错，补丁只能修前者
        tmp = Path(tempfile.mkdtemp())
        patch = tmp / "fix.patch"
        code, out, err = run_cli([
            "fix", str(FIXTURES / "case2-esp32s3-repin.json"),
            "--firmware", str(FIXTURES / "firmware" / "esp32s3-badnet"),
            "--patch", str(patch),
        ])
        self.assertEqual(code, 2, out + err)
        self.assertTrue(patch.exists())

    def test_bad_define_is_rejected(self):
        code, _, err = run_cli(["check", str(FIXTURES / "case1-esp32s3-clean.json"),
                                "--firmware", str(FIXTURES / "firmware" / "esp32s3-good"),
                                "--define", "9BAD=1"])
        self.assertEqual(code, 1)
        self.assertIn("--define", err)


class MarkdownEscaping(unittest.TestCase):
    def test_pipe_escaped(self):
        self.assertEqual(cell("A|B"), "A\\|B")
        self.assertEqual(cell(None), "-")
        self.assertEqual(cell("多行\n文本"), "多行 文本")


class CaptureEnrich(unittest.TestCase):
    """多页 enrich 与 device.name 回退：占位符器件型号回填不上就会 NO_CONTROLLER。"""

    def setUp(self):
        self.body = {"components": [
            {"designator": "U1", "name": "={Manufacturer Part}"},
            {"designator": "U2", "name": "={Manufacturer Part}"},
        ]}
        self.pages = []

    def _fake_cli(self, pages):
        def run(cli, *cmd):
            doc = pages[cmd[-1]] if cmd[-1] in pages else {"result": {"components": []}}
            return 0, json.dumps(doc)
        return run

    def test_device_name_fallback(self):
        pages = {"P1": {"result": {"components": [
            {"designator": "U1", "component": {"name": "={Manufacturer Part}"},
             "device": {"name": "ESP32-S3-WROOM-1-N8R8"}},
        ]}}}
        orig = capture_mod.run_cli
        capture_mod.run_cli = self._fake_cli(pages)
        try:
            filled = capture_mod.enrich_names("easyeda", None, self.body, "P1")
        finally:
            capture_mod.run_cli = orig
        self.assertEqual(filled, 1)
        self.assertEqual(self.body["components"][0]["name"], "ESP32-S3-WROOM-1-N8R8")
        self.assertEqual(self.body["components"][0]["nameSource"], "sch list device.name")

    def test_each_page_enriched(self):
        pages = {
            "P1": {"result": {"components": [
                {"designator": "U1", "component": {"name": "ESP32-S3"}}]}},
            "P2": {"result": {"components": [
                {"designator": "U2", "component": {"name": "STM32F103"}}]}},
        }
        orig = capture_mod.run_cli
        capture_mod.run_cli = self._fake_cli(pages)
        try:
            total = 0
            for pid in ("P1", "P2"):
                total += capture_mod.enrich_names("easyeda", None, self.body, pid)
        finally:
            capture_mod.run_cli = orig
        self.assertEqual(total, 2, "第二页的器件也必须回填")
        self.assertEqual(self.body["components"][1]["name"], "STM32F103")


if __name__ == "__main__":
    unittest.main()