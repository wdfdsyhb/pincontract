"""错误码百科测试：码表完整、find/anchor/render、文档同步。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pincontract import errors  # noqa: E402


class ErrorsTests(unittest.TestCase):
    def test_table_nonempty_and_unique(self):
        codes = [x["code"] for x in errors.all_codes()]
        self.assertGreater(len(codes), 20)
        self.assertEqual(len(codes), len(set(codes)))

    def test_every_code_has_fields(self):
        for x in errors.all_codes():
            for key in ("code", "phase", "severity", "summary", "fix"):
                self.assertIn(key, x)
                self.assertTrue(x[key])

    def test_severity_values(self):
        for x in errors.all_codes():
            self.assertIn(x["severity"], ("error", "warn", "info"))

    def test_find_case_insensitive(self):
        self.assertEqual(errors.find("pin_number_mismatch")["severity"], "error")
        self.assertIsNone(errors.find("NO_SUCH_CODE"))

    def test_anchor(self):
        a = errors.anchor("PIN_NUMBER_MISMATCH")
        self.assertIn("ERRORS.md", a)
        self.assertTrue(a.endswith("#pin_number_mismatch"))

    def test_render_one(self):
        item = errors.find("PIN_NUMBER_MISMATCH")
        text = errors.render_one(item)
        self.assertIn("PIN_NUMBER_MISMATCH", text)
        self.assertIn("怎么处理", text)

    def test_render_markdown_all_codes_present(self):
        md = errors.render_markdown()
        for x in errors.all_codes():
            self.assertIn(x["code"], md)

    def test_docs_errors_md_in_sync(self):
        doc = ROOT / "docs" / "ERRORS.md"
        self.assertTrue(doc.exists())
        self.assertEqual(doc.read_text(encoding="utf-8"), errors.render_markdown())


if __name__ == "__main__":
    unittest.main()
