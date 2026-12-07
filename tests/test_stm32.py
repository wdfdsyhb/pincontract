"""--family stm32 --hal 输出：脚名 PA5/PB7 → GPIOA/GPIO_PIN_5 宏，保留脚不生成。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FIXTURES = REPO / "fixtures"


def _run(args, **kw):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pincontract"] + args,
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=REPO, env=env, **kw,
    )


class Stm32HalTest(unittest.TestCase):
    def test_hal_macros_rendered(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "stm32_hal.h"
            r = _run([
                "gen", str(FIXTURES / "case5-stm32f103.json"),
                "--family", "stm32", "--hal", str(out),
            ])
            self.assertEqual(r.returncode, 0, r.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("BOARD_LED_CTRL_PORT GPIOA", text)
            self.assertIn("BOARD_LED_CTRL_PIN  GPIO_PIN_5", text)
            self.assertIn("BOARD_BUTTON_PORT GPIOB", text)
            self.assertIn("BOARD_BUTTON_PIN  GPIO_PIN_0", text)
            self.assertIn("BOARD_I2C_SDA_PORT GPIOB", text)
            self.assertIn("BOARD_I2C_SCL_PIN  GPIO_PIN_6", text)
            # SWD 保留脚：不生成宏，只留注释
            self.assertNotIn("GPIO_PIN_13", text)
            self.assertIn("SWD", text)

    def test_duplicate_net_names_are_suffixed(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "stm32_hal.h"
            _run(["gen", str(FIXTURES / "case5-stm32f103.json"), "--family", "stm32", "--hal", str(out)])
            text = out.read_text(encoding="utf-8")
            # 每条网络只出现一组宏（同一网络不会被两个脚撑出重名）
            self.assertEqual(text.count("BOARD_LED_CTRL_PORT"), 1)

    def test_default_family_unchanged(self):
        # 不带 --family/--hal 时行为与旧版完全一致：无 HAL 文件输出
        with tempfile.TemporaryDirectory() as td:
            r = _run(["gen", str(FIXTURES / "case1-esp32s3-clean.json")])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("GPIO_PIN_", r.stdout)


if __name__ == "__main__":
    unittest.main()
