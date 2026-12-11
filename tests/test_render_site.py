"""tools/render_site.py 的测试：页面表格必须由真产物生成，不能手写。"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("render_site", ROOT / "tools" / "render_site.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["render_site"] = mod
    spec.loader.exec_module(mod)
    return mod


rs = _load()
TICK = chr(96)
NL = chr(10)


class CellsTest(unittest.TestCase):
    def test_escaped_pipe(self):
        self.assertEqual(rs._cells("| A | B " + chr(92) + "| C | D |"), ["A", "B | C", "D"])

    def test_outer_pipes_stripped(self):
        self.assertEqual(rs._cells("| x | y |"), ["x", "y"])

    def test_no_outer_pipes(self):
        self.assertEqual(rs._cells("x | y"), ["x", "y"])


class RowsTest(unittest.TestCase):
    def test_filter_by_pattern(self):
        md = NL.join(["| E01 | a |", "| V01 | b |", "| 标题 | c |"])
        got = rs._rows(md, r"E[0-9][0-9]")
        self.assertEqual([r[0] for r in got], ["E01"])

    def test_skips_non_table_lines(self):
        md = NL.join(["普通段落", "| V01 | a |", ""])
        self.assertEqual(len(rs._rows(md, r"V[0-9][0-9]")), 1)


class MetaTest(unittest.TestCase):
    def test_parses_key_value(self):
        md = NL.join(["- 版本：pincontract 0.10.0", "- 判定：**14/14** 条兑现"])
        got = rs._meta(md)
        self.assertEqual(got["版本"], "pincontract 0.10.0")
        self.assertIn("14/14", got["判定"])

    def test_ignores_other_lines(self):
        self.assertEqual(rs._meta("随便一行"), {})


class InlineTest(unittest.TestCase):
    def test_ticks_become_code(self):
        out = rs._md_inline("命令 " + TICK + "abc" + TICK + " 与 <b>")
        self.assertIn("<code>abc</code>", out)
        self.assertIn("&lt;b&gt;", out)

    def test_script_escaped_outside_code(self):
        out = rs._md_inline("<script>alert(1)</script>")
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)


class RenderSelfcheckTest(unittest.TestCase):
    def test_counts_pass(self):
        md = NL.join([
            "- 时间：2026-12-11",
            "- 总计：**2 项**，通过 2",
            "| V01 | 标题一 | #1 | rc=0 | rc=0 | ✅ |",
            "| V02 | 标题二 | #2 | rc=0 | rc=0 | ✅ |",
        ])
        badge, body = rs.render_selfcheck(md)
        self.assertEqual(badge, "2 / 2 通过")
        self.assertIn("V01", body)
        self.assertEqual(body.count("✅"), 2)

    def test_counts_failure(self):
        md = NL.join([
            "| V01 | a | #1 | rc=0 | rc=0 | ✅ |",
            "| V02 | b | #2 | rc=0 | rc=1 | ❌ |",
        ])
        badge, _ = rs.render_selfcheck(md)
        self.assertEqual(badge, "1 / 2 通过")


class RenderEvidenceTest(unittest.TestCase):
    def test_keeps_quote_column(self):
        md = NL.join([
            "- 生成时间：2026-12-11T10:37:01Z",
            "- 判定：**1/1** 条兑现",
            "| E01 | 输入与接入 | 原文引用 | 实现 | cmd | 证据 | ✅ |",
        ])
        badge, body = rs.render_evidence(md)
        self.assertEqual(badge, "1 / 1 兑现")
        self.assertIn("原文引用", body)
        self.assertIn(chr(34) + "quote" + chr(34), body)

    def test_script_escaped(self):
        md = "| E01 | s | <script>x</script> | i | c | e | ✅ |"
        _, body = rs.render_evidence(md)
        self.assertNotIn("<script>x</script>", body)
        self.assertIn("&lt;script&gt;", body)


class NormalizeTest(unittest.TestCase):
    def test_masks_timestamps(self):
        a = rs.normalize("跑出时间 2026-12-11T10:37:01Z 判定")
        b = rs.normalize("跑出时间 2026-12-20T01:02:03Z 判定")
        self.assertEqual(a, b)
        self.assertIn("<TIME>", a)

    def test_keeps_other_text(self):
        self.assertEqual(rs.normalize("14 / 14 通过"), "14 / 14 通过")


class IndexHtmlTest(unittest.TestCase):
    def test_has_both_marker_regions(self):
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        for name in ("SELFCHECK", "EVIDENCE"):
            self.assertIn("<!-- " + name + ":START", page)
            self.assertIn("<!-- " + name + ":END", page)

    def test_has_topic_tag(self):
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("#嘉立创EDA AI生态热身赛", page)


class BuildTest(unittest.TestCase):
    def test_requires_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_sc, old_ev = rs.SC_MD, rs.EV_MD
            try:
                rs.SC_MD = Path(tmp) / "nope.md"
                rs.EV_MD = Path(tmp) / "nope2.md"
                with self.assertRaises(SystemExit) as ctx:
                    rs.build()
                self.assertIn("selfcheck", str(ctx.exception))
            finally:
                rs.SC_MD, rs.EV_MD = old_sc, old_ev

    def test_inject_requires_marker(self):
        with self.assertRaises(SystemExit) as ctx:
            rs._inject("<html></html>", "SELFCHECK", "x", "1 / 1", "sc-badge")
        self.assertIn("SELFCHECK", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
