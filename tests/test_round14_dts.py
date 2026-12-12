"""round14：设备树（Zephyr overlay / Linux dts）引脚声明回流。

背景：固件侧越来越多项目把引脚写在 .overlay 里（cs-gpios = <&gpio0 13 ...>），
只扫 C 的 #define 等于把这些工程当"没有固件"——评审实测的漏报。

取舍：
- 只认性质名含 gpio 的赋值，dts 里 <...> 遍地都是（中断/时钟/DMA），
  一律当引脚会把整棵树误读成引脚表。
- 设备树没有"宏名=网络名"约定，所以只做脚位校验（在不在图、角色可不可分配），
  不做宏名↔网络名比对；但它指向的脚所在网络算"已被认领"，
  否则每条 dts 引脚都会掉进 MACRO_MISSING_FOR_NET 一片红。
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

from build_fixtures import CASE2  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import (  # noqa: E402
    DTS_SUFFIXES,
    SCAN_SUFFIXES,
    SOURCE_SUFFIXES,
    check,
    scan_firmware,
)
from pincontract.contract import RuleSet, build_contract  # noqa: E402

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")


def contract_of():
    snap = parse_snapshot(json.loads(json.dumps(CASE2)))
    return build_contract(snap, RULES)


def scan_text(text, suffix=".overlay"):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("board" + suffix)
        p.write_text(text, encoding="utf-8")
        return scan_firmware([str(p)])


class DtsParseTest(unittest.TestCase):
    def test_zephyr_overlay_gpio_prop(self):
        scan = scan_text("""
/ {
    leds {
        compatible = "gpio-leds";
        led0: led_0 {
            gpios = <&gpio0 13 GPIO_ACTIVE_HIGH>;
        };
    };
};
""")
        pins = {p.pin for p in scan.pins}
        self.assertIn("13", pins)
        target = next(p for p in scan.pins if p.pin == "13")
        self.assertEqual(target.style, "dts_gpio")
        self.assertEqual(target.raw_value, "&gpio0 13")

    def test_stm32_style_controller_becomes_port_name(self):
        scan = scan_text("""
&spi1 {
    cs-gpios = <&gpioa 5 GPIO_ACTIVE_LOW>;
};
""")
        self.assertEqual([p.pin for p in scan.pins], ["PA5"])

    def test_multiple_gpio_props_do_not_collide(self):
        """同一节点里 cs-gpios + dc-gpios 不能撞成一个宏名。"""
        scan = scan_text("""
&spi1 {
    cs-gpios = <&gpio0 13 GPIO_ACTIVE_LOW>;
    dc-gpios = <&gpio0 14 GPIO_ACTIVE_HIGH>;
};
""")
        macros = [p.macro for p in scan.pins]
        self.assertEqual(len(macros), len(set(macros)), macros)
        self.assertEqual(sorted(p.pin for p in scan.pins), ["13", "14"])

    def test_macro_name_uses_node_label(self):
        """宏名取节点标签，通用性质名 gpios 不再叠一遍。"""
        scan = scan_text("""
/ {
    leds {
        led_ctrl: led_0 {
            gpios = <&gpio0 7 GPIO_ACTIVE_HIGH>;
        };
    };
};
""")
        self.assertEqual([p.macro for p in scan.pins], ["DTS_LED_CTRL"])

    def test_same_prop_different_nodes_stay_separate(self):
        """两个节点都写 gpios 时不能撞成一个宏，否则会并成一条。"""
        scan = scan_text("""
/ {
    leds {
        led_ctrl: led_0 {
            gpios = <&gpio0 7 GPIO_ACTIVE_HIGH>;
        };
    };
    buttons {
        button: btn {
            gpios = <&gpio0 5 GPIO_ACTIVE_LOW>;
        };
    };
};
""")
        macros = [p.macro for p in scan.pins]
        self.assertEqual(sorted(macros), ["DTS_BUTTON", "DTS_LED_CTRL"])
        self.assertEqual(sorted(p.pin for p in scan.pins), ["5", "7"])

    def test_non_gpio_properties_ignored(self):
        """中断/时钟/DMA 里的 <...> 不是引脚，一律不认。"""
        scan = scan_text("""
&i2c0 {
    interrupts = <13 2>;
    clocks = <&clk 5>;
    dmas = <&dma0 3 1>;
    status = "okay";
};
""")
        self.assertEqual(scan.pins, [])

    def test_unknown_controller_records_note_not_guess(self):
        scan = scan_text("""
&foo {
    gpios = <&pinctrl 7 GPIO_ACTIVE_HIGH>;
};
""")
        self.assertEqual(scan.pins, [])
        self.assertTrue(any("认不出端口形态" in n for n in scan.notes), scan.notes)

    def test_comment_lines_ignored(self):
        scan = scan_text("""
// gpios = <&gpio0 21 GPIO_ACTIVE_HIGH>;
&spi1 {
    /* cs-gpios = <&gpio0 22>; */
    cs-gpios = <&gpio0 13>;
};
""")
        self.assertEqual([p.pin for p in scan.pins], ["13"])

    def test_dts_and_c_mixed_in_one_directory(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "pins.h").write_text("#define BOARD_LED_CTRL 7\n", encoding="utf-8")
            (d / "app.overlay").write_text(
                '&spi1 {\n    cs-gpios = <&gpio0 13>;\n};\n', encoding="utf-8")
            scan = scan_firmware([td])
        pins = {p.pin for p in scan.pins}
        self.assertEqual(pins, {"7", "13"})


class SuffixSetTest(unittest.TestCase):
    def test_scan_covers_both_sets(self):
        self.assertEqual(SCAN_SUFFIXES, SOURCE_SUFFIXES | DTS_SUFFIXES)
        for s in (".dts", ".dtsi", ".overlay"):
            self.assertIn(s, SCAN_SUFFIXES)


class DtsCheckTest(unittest.TestCase):
    def setUp(self):
        self.contract = contract_of()
        # 找一条真实网络挂在主控上的脚，拿它做"对得上"的用例
        self.ctrl = self.contract.to_dict()["controllers"][0]
        pin = next(p for p in self.ctrl["pins"] if p["net"] and p["firmwarePin"])
        self.pin = pin
        self.net = pin["net"]

    def _scan(self, text):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.overlay"
            p.write_text(text, encoding="utf-8")
            return scan_firmware([str(p)])

    def test_known_pin_produces_no_conflict(self):
        scan = self._scan("&spi1 {\n  cs-gpios = <&gpio0 {}>;\n}};\n".replace("{}", self.pin["firmwarePin"]))
        conflicts = check(self.contract, scan.pins, firmware_read=True)
        codes = [c.code for c in conflicts]
        self.assertNotIn("PIN_NOT_IN_SCHEMATIC", codes)
        self.assertNotIn("MACRO_MISSING_FOR_NET", codes)
        # 这条网络被 dts 认领了，不该再报「固件里没有对应宏」
        missing = [c for c in conflicts if c.code == "SIGNAL_MISSING_IN_FIRMWARE"]
        self.assertNotIn(self.net, [c.net for c in missing])

    def test_pin_not_in_schematic_is_warn(self):
        scan = self._scan("&spi1 {\n  cs-gpios = <&gpio0 99>;\n}};\n")
        conflicts = check(self.contract, scan.pins, firmware_read=True)
        target = next(c for c in conflicts if c.code == "PIN_NOT_IN_SCHEMATIC")
        self.assertEqual(target.severity, "warn")
        self.assertIn("设备树", target.message)

    def test_reserved_pin_warns(self):
        # EN/GND/3V3 这些没有固件编号，dts 里写不出来；挑有编号的锁定脚（USB_D±）
        reserved = next(
            (p for p in self.ctrl["pins"]
             if not (p["assignable"] or p["spare"]) and p["firmwarePin"]),
            None)
        if reserved is None:
            self.skipTest("fixture 里没有带固件编号的锁定脚")
        scan = self._scan("&spi1 {\n  cs-gpios = <&gpio0 {}>;\n}};\n".replace("{}", reserved["firmwarePin"]))
        conflicts = check(self.contract, scan.pins, firmware_read=True)
        self.assertIn("FIRMWARE_PIN_ON_RESERVED", [c.code for c in conflicts])


if __name__ == "__main__":
    unittest.main()
