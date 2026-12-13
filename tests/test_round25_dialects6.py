"""第二十六轮：XMC 逗号式、Silabs 宏调用、端口别名整对撤下。

三条都是"半边认得出、半边认不出"的同源毛病：
- XMC 的 `XMC_GPIO_PORT0, 5`：端口是数字，脚号在同一个值里
- Silabs 的 `SL_GPIO_PORT_A_PIN(5)`：端口字母与脚号都在括号里
- ModusToolbox 的 `X_PIN 5` + `X_PORT CYBSP_LED_PORT`：端口是别名，定义在别的文件
"""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import cli  # noqa: E402
from pincontract.lint import normalize_pin_value, scan_firmware  # noqa: E402

FW = ROOT / "fixtures" / "firmware"


def _quiet(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class XmcPairTest(unittest.TestCase):
    def test_normalizes_to_dot_form(self):
        self.assertEqual(normalize_pin_value("XMC_GPIO_PORT0, 5"), ("P0.5", "xmc_pair"))
        self.assertEqual(normalize_pin_value("XMC_GPIO_PORT1, 0"), ("P1.0", "xmc_pair"))

    def test_tolerates_spaces(self):
        self.assertEqual(normalize_pin_value("XMC_GPIO_PORT15,12"), ("P15.12", "xmc_pair"))

    def test_does_not_pad_pin_number(self):
        # XMC 手册写 P0.5，不写 P0.05；补零会让人对不上自己的代码
        pin, style = normalize_pin_value("XMC_GPIO_PORT0, 5")
        self.assertEqual(pin, "P0.5")
        self.assertEqual(style, "xmc_pair")

    def test_fixture_clean_against_case7(self):
        # XMC 的 P0.4 与 nRF 的 P0.04 归一后同形（都是端口 0 第 4 脚）——
        # 这是编号体系的巧合，不是同一颗芯片；本工具比的是编号，不比型号。
        code, out, _ = _quiet([
            "check", str(ROOT / "fixtures" / "case7-nrf52840.json"),
            "--firmware", str(FW / "xmc-dave"),
            "--rules", str(ROOT / "fixtures" / "pin-rules.json"),
        ])
        self.assertEqual(code, 0, out)
        self.assertIn("扫了 4 个引脚宏", out)


class SilabsSlTest(unittest.TestCase):
    def test_normalizes_to_port_name(self):
        self.assertEqual(normalize_pin_value("SL_GPIO_PORT_A_PIN(5)"), ("PA5", "silabs_sl"))
        self.assertEqual(normalize_pin_value("SL_GPIO_PORT_B_PIN( 0 )"), ("PB0", "silabs_sl"))

    def test_two_digit_pin(self):
        self.assertEqual(normalize_pin_value("SL_GPIO_PORT_C_PIN(13)"), ("PC13", "silabs_sl"))

    def test_fixture_clean_against_case5(self):
        code, out, _ = _quiet([
            "check", str(ROOT / "fixtures" / "case5-stm32f103.json"),
            "--firmware", str(FW / "silabs-sl"),
            "--rules", str(ROOT / "fixtures" / "pin-rules.json"),
        ])
        self.assertEqual(code, 0, out)
        self.assertIn("扫了 4 个引脚宏", out)


class PortAliasTest(unittest.TestCase):
    """端口是别名时，同 BASE 的脚号半边一起撤下，不报"应写 PA5"。"""

    def test_pair_dropped_with_reason(self):
        scan = scan_firmware([FW / "psoc6-alias"])
        self.assertEqual([p.macro for p in scan.pins], [])
        hits = [n for n in scan.notes if "端口是别名" in n]
        self.assertEqual(len(hits), 2, scan.notes)
        self.assertIn("CYBSP_LED_PORT", hits[0])
        self.assertIn("跨文件宏展开", hits[0])

    def test_no_fake_mismatch(self):
        code, out, err = _quiet([
            "check", str(ROOT / "fixtures" / "case5-stm32f103.json"),
            "--firmware", str(FW / "psoc6-alias"),
            "--rules", str(ROOT / "fixtures" / "pin-rules.json"),
        ])
        self.assertEqual(code, 1)
        # 撤干净了：既不许报"应写 PA5"，也不许报"引脚 5 被占用"
        self.assertNotIn("应写 PA5", out + err)
        self.assertNotIn("PIN_NUMBER_MISMATCH", out)
        self.assertIn("没扫到任何引脚宏", err)
        # 0 宏的提示要说是「端口别名」这一类，不能让人去查路径
        self.assertIn("端口别名", err)
        self.assertNotIn("检查路径是否指对了源码目录", err)

    def test_letter_port_not_treated_as_alias(self):
        # GPIOA / gpioPortA 是正常端口，不能当别名撤掉
        scan = scan_firmware([FW / "ti-simplelink"])
        self.assertEqual({p.macro: p.pin for p in scan.pins},
                         {"BOARD_U1_LED_CTRL": "PA5", "BOARD_U1_BUTTON": "PB0",
                          "BOARD_U1_I2C_SCL": "PB6", "BOARD_U1_I2C_SDA": "PB7"})

    def test_avr_bare_port_keeps_its_own_reason(self):
        # PORTB 是整只 8 位口，有专门那句说明；不能被"端口别名"抢走
        scan = scan_firmware([FW / "avr-attiny"])
        reasons = " ".join(scan.notes)
        self.assertIn("整只端口", reasons)
        self.assertNotIn("端口是别名", reasons)

    def test_gpio_num_is_not_alias(self):
        # APP_EN_AS_GPIO GPIO_NUM_3：名字以 _GPIO 结尾，但值是脚号 3，不是端口
        scan = scan_firmware([FW / "esp32s3-drift"])
        self.assertIn("APP_EN_AS_GPIO", {p.macro for p in scan.pins})
        self.assertNotIn("端口是别名", " ".join(scan.notes))


if __name__ == "__main__":
    unittest.main()
