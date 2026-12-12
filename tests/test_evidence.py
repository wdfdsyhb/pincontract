"""立项自证 evidence 的单元测试。

锁住几条关键约束：
  1. 每条 claim 的引用必须逐字出现在 docs/goal-v2.txt（不能自己编立项原文）
  2. claim 结构字段齐全、id 唯一
  3. 渲染的 Markdown 含全部引用与话题标记
  4. 文件/依赖/交付物三类静态核验按真实文件判定
  5. 真跑型核验用 mock 隔离，避免单测递归真跑子进程
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pincontract import evidence as ev  # noqa: E402
from pincontract import selfcheck as sc  # noqa: E402


class EvidenceTests(unittest.TestCase):
    def test_claims_nonempty_unique(self):
        ids = [c.id for c in ev.CLAIMS]
        self.assertGreater(len(ids), 10)
        self.assertEqual(len(ids), len(set(ids)))

    def test_claim_fields_present(self):
        for c in ev.CLAIMS:
            for attr in ("id", "section", "quote", "impl", "command", "check", "note"):
                self.assertTrue(getattr(c, attr) is not None, c.id + "." + attr)
            self.assertTrue(c.quote)
            self.assertTrue(c.command)

    def test_quotes_verbatim_in_goal(self):
        goal = (ROOT / "docs" / "goal-v2.txt").read_text(encoding="utf-8")
        for c in ev.CLAIMS:
            self.assertIn(c.quote, goal, "引用不是立项原文：" + c.id)

    def test_render_contains_all_quotes_and_topic(self):
        rows = [{
            "id": c.id, "section": c.section, "quote": c.quote,
            "impl": c.impl, "command": c.command, "note": c.note,
            "evidence": "证据" + c.id, "ok": True,
        } for c in ev.CLAIMS]
        md = ev.render_markdown(rows, version="0.0.0", elapsed=1.0)
        for c in ev.CLAIMS:
            self.assertIn(c.id, md)
            self.assertIn(c.quote.replace("|", "\\|"), md)
        self.assertIn("#嘉立创EDA AI生态热身赛", md)
        self.assertIn("逐字引用", md)

    def test_render_verdict_marks(self):
        rows = [
            {"id": "X1", "section": "s", "quote": "q", "impl": "i",
             "command": "c", "note": "n", "evidence": "e", "ok": True},
            {"id": "X2", "section": "s", "quote": "q", "impl": "i",
             "command": "c", "note": "n", "evidence": "e", "ok": False},
        ]
        md = ev.render_markdown(rows, version="0", elapsed=0)
        self.assertIn("| ✅ |", md)
        self.assertIn("| ❌ |", md)
        self.assertIn("**1/2** 条兑现", md)

    def test_verify_file(self):
        ok, detail = ev._verify(("file", "pyproject.toml", "dependencies"), "")
        self.assertTrue(ok, detail)

    def test_verify_file_missing(self):
        ok, _ = ev._verify(("file", "NO_SUCH_FILE_xyz.py", "x"), "")
        self.assertFalse(ok)

    def test_verify_deps(self):
        ok, detail = ev._verify(("deps",), "")
        self.assertTrue(ok, detail)

    def test_verify_deliverables(self):
        ok, detail = ev._verify(("deliverables",), "")
        self.assertTrue(ok, detail)

    def test_verify_fixture_net(self):
        ok, detail = ev._verify(("fixture_net",), "")
        self.assertTrue(ok, detail)
        self.assertIn("netlistAvailable=True", detail)

    def test_verify_case_uses_selfcheck_engine(self):
        fake_result = sc.Result(0, "OK")
        with mock.patch.object(ev.sc, "run_case", return_value=fake_result) as rc, \
             mock.patch.object(ev.sc, "judge", return_value=(True, "e", "a")):
            ok, detail = ev._verify(("case", "V01"), "/tmp/x")
        self.assertTrue(ok)
        self.assertEqual(detail, "a")
        rc.assert_called_once()

    def test_docs_ai_evidence_in_sync(self):
        """docs 里那份必须是现在这套 claim 渲染出来的，不是半年前的残本。

        原来只断言「每个 id 出现过」——E06 写死的 gen.py/check.py 这种死路径
        能一直绿。现在逐行比 impl / command 与真值，并卡住 claim 条数。
        """
        doc = ROOT / "docs" / "AI-EVIDENCE.md"
        self.assertTrue(doc.exists(), "先 python -m pincontract evidence -o docs/AI-EVIDENCE.md")
        text = doc.read_text(encoding="utf-8")
        self.assertEqual(text.count("\r\n"), 0, "docs/AI-EVIDENCE.md 必须是 LF")
        rows = [ln for ln in text.splitlines() if ln.startswith("| E")]
        self.assertEqual(len(rows), len(ev.CLAIMS),
                         "表格行数与 CLAIMS 条数不一致：文档停在旧版本")
        for c in ev.CLAIMS:
            # 该 claim 的那一行必须同时带实现位置与复跑命令
            hit = [ln for ln in rows if ln.startswith("| " + c.id + " |")]
            self.assertEqual(len(hit), 1, c.id + " 在表里出现次数不对")
            self.assertIn(c.impl, hit[0], c.id + " 的实现位置与代码不一致")
            self.assertIn(c.command, hit[0], c.id + " 的复跑命令与代码不一致")
            self.assertIn(c.quote.replace("|", "\\|")[:20], hit[0],
                          c.id + " 的立项引用与 goal-v2 不一致")
        # 判定必须是全绿，且条数与 claim 数一致
        self.assertIn("- 判定：**{}/{}** 条兑现".format(len(ev.CLAIMS), len(ev.CLAIMS)), text)

    def test_check_fresh_script_detects_stale(self):
        """tools/check_fresh.py 是 CI 的真假绿闸门，本身也要能判红。"""
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "check_fresh", ROOT / "tools" / "check_fresh.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        a = "- 生成时间：2026-01-01T00:00:00Z\n- 耗时：1.2s\n| E01 | x |"
        b = "- 生成时间：2027-02-02T00:00:00Z\n- 耗时：9.9s\n| E01 | x |"
        self.assertEqual(mod.normalize(a), mod.normalize(b),
                         "随时间变化的两行必须被抹平，否则每次跑都红")
        self.assertNotEqual(mod.normalize(a), mod.normalize(a.replace("| E01 | x |", "| E01 | y |")))


if __name__ == "__main__":
    unittest.main()
