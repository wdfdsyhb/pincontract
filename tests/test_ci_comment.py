"""ci_comment.py 的测试：渲染与 PR 号提取，全程不出网。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.ci_comment import pr_number_from_env, render_markdown  # noqa: E402

REPORT = {
    "schemaVersion": 1,
    "macrosScanned": 6,
    "pcbChecked": True,
    "conflicts": [
        {"code": "PIN_NUMBER_MISMATCH", "severity": "error",
         "macro": "BOARD_U1_LED_CTRL", "firmwarePin": "4",
         "schematicPin": "U1.7", "net": "LED_CTRL",
         "message": "宏 BOARD_U1_LED_CTRL 指向网络 LED_CTRL，固件写 4 原理图是 7",
         "fix": "把宏改成 7", "file": "app_pins.h", "line": 7},
    ],
    "summary": {"macros": 6, "errors": 1, "warnings": 0, "info": 0},
}


class CiCommentTest(unittest.TestCase):
    def test_markdown_has_table_and_summary(self):
        md = render_markdown(REPORT)
        self.assertIn("# pincontract 差异报告", md)
        self.assertIn("扫描宏 **6**", md)
        self.assertIn("PIN_NUMBER_MISMATCH", md)
        self.assertIn("app_pins.h:7", md)
        self.assertIn("<!-- pincontract-bot -->", md)

    def test_clean_report_says_ok(self):
        md = render_markdown({"summary": {"macros": 6, "errors": 0, "warnings": 0, "info": 0},
                              "conflicts": [], "pcbChecked": False})
        self.assertIn("✅", md)
        self.assertIn("未做 PCB 对账", md)

    def test_pr_number_from_ref(self):
        self.assertEqual(pr_number_from_env("refs/pull/42/merge"), 42)
        self.assertIsNone(pr_number_from_env("refs/heads/main"))
        self.assertIsNone(pr_number_from_env(None))


if __name__ == "__main__":
    unittest.main()
