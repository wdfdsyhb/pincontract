"""round24：第五组真实固件写法——NXP 的 X_GPIO 端口半边与数字端口实例。

前四组（round20..round23）补了 AVR 寄存器名、两行式配对、C 常量、8051 sbit、
nRF 映射、CubeMX 两半、LL 前缀、Mbed、瑞萨 FSP、TI 两半、EFM32 逗号式、PIC SFR。

再换一批工程，撞到两种与"两半式"有关的形态：

- `BOARD_X_GPIO GPIOA` + `BOARD_X_PIN 5`：端口半边叫 `_GPIO` 而不是 `_PORT`，
  MCUXpresso 的 LPC / Kinetis BSP 就是这么生成的。这一条是好消息——配上就完事。
- `BOARD_X_GPIO GPIO1` + `BOARD_X_PIN 4U`：端口是**数字实例**（i.MX RT 的 GPIO1）。
  原理图脚名是 `GPIO_AD_B0_04` / `PIO1_4`，本工具没有该家族规则，配不出脚名。
  不配也不能留着：`GPIO1` 会被当成引脚 1、`4U` 当成引脚 4，check 于是报
  「引脚 1 被两个网络占用」——一条凭空捏造的冲突，比漏收更伤人。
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
sys.path.insert(0, str(ROOT / "fixtures"))

from build_fixtures import CASE5  # noqa: E402
from pincontract import cli  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import check, normalize_pin_value, scan_firmware  # noqa: E402

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")
FW = ROOT / "fixtures" / "firmware"


def contract_of(case):
    return build_contract(parse_snapshot(json.loads(json.dumps(case))), RULES)


class GpioHalfSuffixTest(unittest.TestCase):
    """端口半边叫 _GPIO 的两半式（MCUXpresso 的 LPC / Kinetis BSP）。"""

    def test_pairs_like_port(self):
        scan = scan_firmware([FW / "nxp-gpio-suffix"])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got["BOARD_U1_LED_CTRL"], "PA5")
        self.assertEqual(got["BOARD_U1_BUTTON"], "PB0")
        self.assertEqual(got["BOARD_U1_I2C_SCL"], "PB6")
        self.assertEqual(got["BOARD_U1_I2C_SDA"], "PB7")

    def test_fixture_clean(self):
        c = contract_of(CASE5)
        scan = scan_firmware([FW / "nxp-gpio-suffix"])
        self.assertEqual([x for x in check(c, scan.pins) if x.severity == "error"], [])
        self.assertEqual([u[2] for u in scan.unparsed], [])
        self.assertEqual(scan.notes, [])

    def test_long_suffix_wins(self):
        # _GPIO_Port 必须比 _GPIO 先试，否则 base 会被切成 LED_GPIO
        scan = scan_firmware([FW / "cubemx-main"])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got.get("BOARD_U1_LED_CTRL"), "PA5")

    def test_gpio_name_without_pair_still_pin(self):
        # LED_GPIO 2（ESP-IDF 常见）不能被 _GPIO 后缀抢走：值不是端口形态，
        # 它就只是个普通引脚宏
        scan = scan_firmware([FW / "esp-idf-gpio-name"])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got["LED_GPIO"], "2")
        self.assertEqual(got["BTN_GPIO"], "0")


class NumericPortTest(unittest.TestCase):
    """端口是数字实例（GPIO1）的工程：整对撤下，不报假冲突。"""

    def test_no_pins_from_numeric_port(self):
        scan = scan_firmware([FW / "nxp-mcuxpresso"])
        self.assertEqual([(p.macro, p.pin) for p in scan.pins], [])
        self.assertEqual([(u[2], u[3]) for u in scan.unparsed], [])

    def test_note_explains_why(self):
        scan = scan_firmware([FW / "nxp-mcuxpresso"])
        hits = [n for n in scan.notes if "端口是数字实例" in n]
        self.assertEqual(len(hits), 2)
        self.assertTrue(any("GPIO1" in n for n in hits))
        self.assertTrue(all("未当引脚扫描" in n for n in hits))

    def test_no_phantom_duplicate(self):
        # 核心断言：撤下之后不能再冒出「引脚 1 被两个网络占用」
        c = contract_of(CASE5)
        scan = scan_firmware([FW / "nxp-mcuxpresso"])
        codes = [x.code for x in check(c, scan.pins)]
        self.assertNotIn("FIRMWARE_PIN_DUPLICATE", codes)
        self.assertEqual([x for x in check(c, scan.pins) if x.severity == "error"], [])

    def test_cli_explains_zero_pins(self):
        # 0 宏时别让用户去查路径：这类工程一个宏都收不上来是设计如此
        out, err = io.StringIO(), io.StringIO()
        argv = [
            "check",
            str(ROOT / "fixtures" / "case5-stm32f103.json"),
            "--firmware",
            str(FW / "nxp-mcuxpresso"),
            "--rules",
            str(ROOT / "fixtures" / "pin-rules.json"),
        ]
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        self.assertEqual(code, 1)
        self.assertIn("数字端口实例", err.getvalue())
        self.assertNotIn("检查路径是否指对了源码目录", err.getvalue())

    def test_normal_path_keeps_old_message(self):
        # 有源码但里面一个引脚宏都没有时仍走原来的提示，
        # 别把"这份固件根本没写引脚"也说成"数字端口"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "app.c").write_text("/* 没有引脚宏 */\nint main(void) { return 0; }\n",
                                             encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main([
                    "check",
                    str(ROOT / "fixtures" / "case5-stm32f103.json"),
                    "--firmware",
                    tmp,
                    "--rules",
                    str(ROOT / "fixtures" / "pin-rules.json"),
                ])
        self.assertEqual(code, 1)
        self.assertIn("检查路径是否指对了源码目录", err.getvalue())
        self.assertNotIn("数字端口实例", err.getvalue())


class NumericPortNotLeakedTest(unittest.TestCase):
    """数字端口撤下后不能顺手把别的工程也撤掉。"""

    def test_letter_port_untouched(self):
        scan = scan_firmware([FW / "ti-simplelink"])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got["BOARD_U1_LED_CTRL"], "PA5")
        self.assertEqual([n for n in scan.notes if "数字实例" in n], [])

    def test_bare_number_still_pin(self):
        # 单写 #define X 4 没有被撤下的理由：它没有端口半边
        scan = scan_firmware([FW / "arduino-const"])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got["BOARD_U1_LED_CTRL"], "4")

    def test_normalize_unchanged(self):
        # 归一化本身没动：GPIO1 仍是引脚 1（撤下发生在扫描层的配对逻辑）
        self.assertEqual(normalize_pin_value("GPIO1"), ("1", "gpio_short"))
        self.assertEqual(normalize_pin_value("4U"), ("4", "plain_int"))
