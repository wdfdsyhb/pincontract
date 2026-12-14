"""错误码百科测试：码表完整、find/anchor/render、文档同步。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pincontract import errors  # noqa: E402
from pincontract.cli import main  # noqa: E402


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

    def test_cli_json_writes_file(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "codes.json"
            rc = main(["errors", "--json", str(path)])
            self.assertEqual(rc, 0)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(data), len(errors.all_codes()))

    def test_cli_json_with_code_writes_file(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "one.json"
            rc = main(["errors", "--code", "NETLIST_MUTED", "--json", str(path)])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["code"], "NETLIST_MUTED")

    def test_docs_errors_md_in_sync(self):
        doc = ROOT / "docs" / "ERRORS.md"
        self.assertTrue(doc.exists())
        self.assertEqual(doc.read_text(encoding="utf-8"), errors.render_markdown())

    def test_every_anchor_exists(self):
        # 回归：33 个 (#code) 链接曾全部落空（表里没真实锚点）。
        md = errors.render_markdown()
        for x in errors.all_codes():
            self.assertIn('<a id="' + x["code"].lower() + '"></a>', md)

    def test_every_raised_code_is_registered(self):
        # 回归（第三十一轮）：schdiff/impact 的输出码和 ingest 的 NET_PIN_DESYNC
        # 一直在抛，码表里却没有，用户拿报错原文去 errors --code 查不到该码。
        # 这里直接把源码里所有静态写死的码扫出来对表，再加新码忘了登记就会红。
        import re
        raised: dict[str, str] = {}
        # code="XXX" / code='XXX'
        pat_kw = re.compile(r'code\s*=\s*["\']([A-Z][A-Z0-9_]{3,})["\']')
        # Change("XXX", ... / Issue("XXX", ... / Conflict("XXX", ... 等
        pat_pos = re.compile(
            r'(?:Change|Issue|Conflict|IngestError|ToolError)\(\s*["\']([A-Z][A-Z0-9_]{3,})["\']')
        for path in sorted((ROOT / "pincontract").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            for pat in (pat_kw, pat_pos):
                for m in pat.finditer(text):
                    raised.setdefault(m.group(1), path.name)
        # CONTRACT_ 是运行时拼的前缀（见 render_markdown 的「一条特殊规则」），
        # 它本身不是完整码，跳过。
        raised.pop("CONTRACT_", None)
        missing = sorted(k for k in raised if errors.find(k) is None)
        self.assertEqual(missing, [], "这些码在源码里抛出但码表没登记：" + repr(missing))

    def test_diff_codes_registered(self):
        # 改版对比（diff/impact）的输出码，第三十一轮补进码表，单列一条钉住。
        for code in ("COMP_ADDED", "COMP_REMOVED", "COMP_REPLACED",
                     "PIN_ADDED", "PIN_REMOVED", "PIN_NET_CHANGED", "UNATTRIBUTED"):
            item = errors.find(code)
            self.assertIsNotNone(item, code)
            self.assertEqual(item["phase"], "改版对比", code)

    def test_ingest_codes_present(self):
        # 回归：ingest 真会抛的 8 个码漏在码表外，errors --code 查不到。
        for code in ("SNAPSHOT_UNREADABLE", "SNAPSHOT_NOT_JSON", "SNAPSHOT_SHAPE",
                     "NETLIST_FLAG_INVALID", "NETLIST_MUTED", "NETLIST_FLAG_MISSING",
                     "DUPLICATE_DESIGNATOR", "NO_COMPONENTS"):
            self.assertIsNotNone(errors.find(code), code)


if __name__ == "__main__":
    unittest.main()
