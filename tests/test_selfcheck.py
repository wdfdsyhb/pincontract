"""selfcheck 验收自检的单元测试。

重点锁住两个曾经出错的地方：
  1. {TMP}/x 这类「占位符带后缀」必须被替换（早期只认裸占位符，写出了名字叫 {TMP} 的目录）
  2. gen 的内容在产物里、不在 stdout——V01 必须查产物，不能查 stdout（早期查 stdout 永远 FAIL）
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from pincontract import selfcheck as sc

ROOT = Path(__file__).resolve().parent.parent


class TestSubst(unittest.TestCase):
    def test_bare_placeholder(self):
        out = sc._subst(("{C1}",), "/tmp/x")
        self.assertEqual(out[0], str(sc.FIX / "case1-esp32s3-clean.json"))

    def test_placeholder_with_suffix(self):
        out = sc._subst(("{TMP}/board.h",), "/tmp/x")
        self.assertEqual(out[0], "/tmp/x/board.h")

    def test_plain_arg_unchanged(self):
        self.assertEqual(sc._subst(("--html", "literal"), "/tmp/x"),
                         ("--html", "literal"))


class TestJudge(unittest.TestCase):
    def test_rc_exact(self):
        case = sc.Case("X", "t", "g", (), rc=0)
        ok, exp, act = sc.judge(case, sc.Result(0))
        self.assertTrue(ok)
        self.assertIn("rc=0", exp)

    def test_rc_multi_allowed(self):
        case = sc.Case("X", "t", "g", (), rc=(0, 2))
        self.assertTrue(sc.judge(case, sc.Result(2))[0])
        self.assertFalse(sc.judge(case, sc.Result(1))[0])

    def test_contains_miss_fails(self):
        case = sc.Case("X", "t", "g", (), contains=("NEEDLE",))
        ok, _, act = sc.judge(case, sc.Result(0, " nothing here "))
        self.assertFalse(ok)
        self.assertIn("NEEDLE", act)

    def test_absent_hit_fails(self):
        case = sc.Case("X", "t", "g", (), absent=("BAD",))
        ok, _, act = sc.judge(case, sc.Result(0, "has BAD inside"))
        self.assertFalse(ok)
        self.assertIn("BAD", act)

    def test_artifact_false_fails(self):
        case = sc.Case("X", "t", "g", (), artifacts=(("/tmp/a", "nonempty"),))
        ok, _, act = sc.judge(case, sc.Result(0, artifacts={"/tmp/a": False}))
        self.assertFalse(ok)
        self.assertIn("产物不合格", act)
        self.assertIn("a", act)  # _short 把 /tmp/a 显示成 a

    def test_pipe_escaped_in_render(self):
        # | 的转义在 render_markdown 里做（Markdown 表格要求），不在 judge。
        rows = [{"id": "V1", "title": "t", "goal": "g",
                 "expect": "含 a|b", "actual": "rc=0", "ok": True,
                 "cmd": "x", "evidence": "y"}]
        md = sc.render_markdown(rows, version="1", with_tests=False,
                                elapsed=1.0, test_row=None)
        self.assertIn("a\\|b", md)


class TestArtifact(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_exists(self):
        f = self.tmp / "a.txt"
        self.assertFalse(sc._artifact_ok(f, "exists"))
        f.write_text("x", encoding="utf-8")
        self.assertTrue(sc._artifact_ok(f, "exists"))

    def test_nonempty(self):
        f = self.tmp / "a.txt"
        f.write_text("   \n", encoding="utf-8")
        self.assertFalse(sc._artifact_ok(f, "nonempty"))
        f.write_text("hello", encoding="utf-8")
        self.assertTrue(sc._artifact_ok(f, "nonempty"))

    def test_no_http(self):
        f = self.tmp / "a.html"
        f.write_text("<p>offline</p>", encoding="utf-8")
        self.assertTrue(sc._artifact_ok(f, "no_http"))
        f.write_text('<img src="https://x/y">', encoding="utf-8")
        self.assertFalse(sc._artifact_ok(f, "no_http"))

    def test_json_signals(self):
        f = self.tmp / "c.json"
        f.write_text("{bad", encoding="utf-8")
        self.assertFalse(sc._artifact_ok(f, "json_signals"))
        f.write_text(json.dumps({"signals": [{"name": "LED"}]}), encoding="utf-8")
        self.assertTrue(sc._artifact_ok(f, "json_signals"))
        f.write_text(json.dumps({"signals": []}), encoding="utf-8")
        self.assertFalse(sc._artifact_ok(f, "json_signals"))

    def test_header_evidence(self):
        f = self.tmp / "b.h"
        f.write_text("/* nothing */", encoding="utf-8")
        self.assertFalse(sc._artifact_ok(f, "header_evidence"))
        f.write_text("#define BOARD_U1_LED_CTRL 4\npython -m pincontract capture\npin-rules.json",
                     encoding="utf-8")
        self.assertTrue(sc._artifact_ok(f, "header_evidence"))

    def test_unknown(self):
        f = self.tmp / "a"
        f.write_text("x", encoding="utf-8")
        self.assertFalse(sc._artifact_ok(f, "???"))


class TestRunCase(unittest.TestCase):
    def test_cmd_case_really_runs_subprocess(self):
        case = next(c for c in sc.CASES if c.id == "V07")
        with tempfile.TemporaryDirectory() as tmp:
            res = sc.run_case(case, tmp)
        self.assertEqual(res.rc, 1)
        self.assertIn("NETLIST_MUTED", res.out)

    def test_cases_cover_key_goals(self):
        ids = {c.id for c in sc.CASES}
        self.assertTrue({"V01", "V03", "V07", "V08", "V09"}.issubset(ids))
        self.assertGreaterEqual(len(sc.CASES), 10)


class TestRender(unittest.TestCase):
    def test_report_has_topic_and_counts(self):
        rows = [{"id": "V1", "title": "ok", "goal": "g", "expect": "rc=0",
                 "actual": "rc=0", "ok": True, "cmd": "x", "evidence": "y"}]
        md = sc.render_markdown(rows, version="9.9.9", with_tests=False,
                                elapsed=1.0, test_row=None)
        self.assertIn("#嘉立创EDA AI生态热身赛", md)
        self.assertIn("9.9.9", md)
        self.assertIn("通过 **1**", md)
        self.assertIn("## 失败详情", md)
        self.assertIn("无。", md)

    def test_failure_detail_rendered(self):
        rows = [{"id": "V1", "title": "bad", "goal": "g", "expect": "rc=0",
                 "actual": "rc=2", "ok": False, "cmd": "python -m pincontract x",
                 "evidence": "err"}]
        md = sc.render_markdown(rows, version="1", with_tests=True,
                                elapsed=1.0, test_row={
                                    "id": "T01", "title": "unit", "goal": "g",
                                    "expect": "rc=0", "actual": "rc=0", "ok": True,
                                    "cmd": "unittest", "evidence": "ok"})
        self.assertIn("### V1 bad", md)
        self.assertIn("失败 **1**", md)
        self.assertIn("通过 **1**", md)
        self.assertIn("--with-tests", md)

    def test_first_lines_empty(self):
        self.assertEqual(sc._first_lines(""), "（无输出）")


class TestCLIIntegration(unittest.TestCase):
    def test_help_lists_selfcheck(self):
        p = subprocess.run([sys.executable, "-m", "pincontract", "selfcheck", "--help"],
                           cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(p.returncode, 0)
        self.assertIn("--with-tests", p.stdout)

    def test_full_run_all_pass(self):
        p = subprocess.run([sys.executable, "-m", "pincontract", "selfcheck"],
                           cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        # 案例条数会随覆盖一起长，断言写死数字每次都改；只钉「全过」这个事实。
        self.assertRegex(p.stdout, r"验收自检：(\d+)/\1 项通过")
        self.assertIn("# pincontract 验收自检报告", p.stdout)

    def test_out_to_directory_rejected(self):
        from pincontract.cli import cmd_selfcheck
        with tempfile.TemporaryDirectory() as td:
            rc = cmd_selfcheck(Namespace(out=td, with_tests=False))
        self.assertEqual(rc, 1)

    def test_unit_tests_helper(self):
        # 不真跑：_unit_tests 内部 discover 会重新扫到本测试，造成无限递归。
        # 只验证它构造了正确的子进程命令，并把返回码如实映射。
        class _P:
            returncode = 0
            stdout = "Ran 5 tests\nOK"
            stderr = ""
        with mock.patch.object(sc.subprocess, "run", return_value=_P()) as m:
            res = sc._unit_tests()
        self.assertEqual(res.rc, 0)
        self.assertIn("OK", res.out)
        args = m.call_args[0][0]
        self.assertIn("unittest", args)
        self.assertIn("discover", args)


if __name__ == "__main__":
    unittest.main()