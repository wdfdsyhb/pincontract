# -*- coding: utf-8 -*-
"""round27：第二十八轮评审（m32091）的精度与接口对齐。

这一轮不是"算错"，是"太保守"和"看不见"：
- #undef 在确定不编译的分支里被当成"可能撤下"，把真 error 降成 warn（新假绿）
- MCP 的 check 没有 defines，Agent 指定不了板卡版本；gen 成功响应不暴露
  unresolved / issues，Agent 不知道有几只脚没规则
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

from pincontract import mcp_server as mcp  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot  # noqa: E402
from pincontract.lint import check, scan_firmware  # noqa: E402

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")
CASE2 = FIXTURES / "case2-esp32s3-repin.json"
CASE12 = FIXTURES / "case12-renesas-rule-gap.json"
BOARDREV = FIXTURES / "firmware" / "esp32s3-boardrev"


def scan_text(text: str):
    td = Path(tempfile.mkdtemp())
    (td / "pins.h").write_text(text, encoding="utf-8")
    return scan_firmware([str(td)])


def conflicts_for(snapshot, text: str):
    scan = scan_text(text)
    contract = build_contract(load_snapshot(str(snapshot)), RULES)
    return scan, check(contract, scan.pins, firmware_read=True)


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


class DeadBranchUndefTest(unittest.TestCase):
    """确定不编译的分支里的 #undef 是 no-op，不能把宏标成条件未知。

    标成 conditional 的后果不是"少报一条"，而是 PIN_NUMBER_MISMATCH 从 error
    降成 warn、check 退出码从 2 变 0——默认 CI 直接放行。
    """

    def test_undef_under_if_zero_is_not_conditional(self):
        scan = scan_text(
            "#define BOARD_U1_LED_CTRL 4\n"
            "#if 0\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 1)
        self.assertFalse(pins[0].conditional)

    def test_undef_under_if_one_else_is_not_conditional(self):
        scan = scan_text(
            "#define BOARD_U1_LED_CTRL 4\n"
            "#if 1\n"
            "#define FEATURE 1\n"
            "#else\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 1)
        self.assertFalse(pins[0].conditional)

    def test_undef_under_outer_off_is_not_conditional(self):
        """外层已确定 off 时，内层 UNKNOWN 也求不出来——但它整块都不编译。"""
        scan = scan_text(
            "#define BOARD_U1_LED_CTRL 4\n"
            "#if 0\n"
            "#if UNKNOWN_FEATURE\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 1)
        self.assertFalse(pins[0].conditional)

    def test_dead_branch_undef_keeps_the_error(self):
        """本轮的真正回归：真 error 不能被降成 warn，退出码要还是 2。"""
        scan, conflicts = conflicts_for(
            CASE2,
            "#define BOARD_U1_LED_CTRL 4\n"
            "#if 0\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n",
        )
        hit = [c for c in conflicts if c.macro == "BOARD_U1_LED_CTRL"]
        self.assertTrue(hit, "case2 的 LED_CTRL 写 4 应该报差异")
        self.assertEqual(hit[0].severity, "error")
        self.assertEqual(hit[0].code, "PIN_NUMBER_MISMATCH")
        td = Path(tempfile.mkdtemp())
        (td / "pins.h").write_text(
            "#define BOARD_U1_LED_CTRL 4\n#if 0\n#undef BOARD_U1_LED_CTRL\n#endif\n",
            encoding="utf-8",
        )
        code, _out, _err = run_cli(["check", str(CASE2), "--firmware", str(td)])
        self.assertEqual(code, 2)

    def test_undef_under_unknown_still_conditional(self):
        """另一半不能丢：真求不出的分支仍要标 conditional。"""
        scan = scan_text(
            "#define BOARD_U1_LED_CTRL 4\n"
            "#if UNKNOWN_FEATURE\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 1)
        self.assertTrue(pins[0].conditional)


class McpDefinesTest(unittest.TestCase):
    """MCP 的 check 要能像 CLI 的 --define 一样指定活动分支。"""

    @staticmethod
    def _call(name, **args):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": args}})
        return resp["result"]

    def _summary(self, **extra):
        res = self._call("pincontract_check", snapshot=str(CASE2),
                         firmware=str(BOARDREV), **extra)
        return json.loads(res["content"][0]["text"])["summary"], res

    def test_defines_selects_board_revision(self):
        base, _ = self._summary()
        rev1, _ = self._summary(defines={"BOARD_REV": "1"})
        rev2, _ = self._summary(defines={"BOARD_REV": "2"})
        self.assertGreater(base["conditionalMacros"], 0)   # 不指定时两支都算不确定
        self.assertEqual(rev1["conditionalMacros"], 0)
        self.assertGreater(rev1["errors"], 0)              # v1 固件对 v2 板，必然报差异
        self.assertEqual(rev2["errors"], 0)                # v2 固件对 v2 板，一致
        self.assertEqual(rev2["conditionalMacros"], 0)

    def test_defines_accepts_string_array(self):
        obj, _ = self._summary(defines={"BOARD_REV": "2"})
        arr, _ = self._summary(defines=["BOARD_REV=2"])
        self.assertEqual(obj, arr)

    def test_defines_rejects_bad_key(self):
        res = self._call("pincontract_check", snapshot=str(CASE2),
                         firmware=str(BOARDREV), defines=["1BAD=2"])
        self.assertTrue(res.get("isError"))
        self.assertIn("不合法", res["content"][0]["text"])

    def test_schema_declares_defines(self):
        props = mcp.TOOLS["pincontract_check"]["inputSchema"]["properties"]
        self.assertIn("defines", props)
        self.assertIn("baseline", props)


class McpGenBriefTest(unittest.TestCase):
    """gen 成功时也要能看见 unresolved / issues，否则 Agent 以为全绿。"""

    @staticmethod
    def _call(name, **args):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": args}})
        return resp["result"]

    def test_gen_with_out_reports_unresolved(self):
        td = Path(tempfile.mkdtemp())
        target = td / "app_pins.h"
        res = self._call("pincontract_gen", snapshot=str(CASE12), out=str(target))
        payload = json.loads(res["content"][0]["text"])
        self.assertEqual(payload["written"], str(target))
        self.assertIn("summary", payload)
        self.assertEqual(payload["summary"]["unresolved"], 1)
        self.assertEqual(len(payload["unresolved"]), 1)
        self.assertIn("issues", payload)

    def test_gen_without_out_is_header_text(self):
        res = self._call("pincontract_gen", snapshot=str(CASE12))
        self.assertIn("/*", res["content"][0]["text"])

    def test_gen_with_rule_gap_is_not_an_error(self):
        """规则缺口是 warn 不是 error：gen 照常出文件，但要把缺口列出来。"""
        res = self._call("pincontract_gen", snapshot=str(FIXTURES / "case12-renesas-rule-gap.json"),
                         out=str(Path(tempfile.mkdtemp()) / "x.h"))
        self.assertFalse(res.get("isError"))


class McpDiffSummaryTest(unittest.TestCase):
    def test_diff_summary_has_comp_replaced(self):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "pincontract_diff", "arguments": {
                               "old": str(FIXTURES / "case1-esp32s3-clean.json"),
                               "new": str(CASE2)}}})
        summary = json.loads(resp["result"]["content"][0]["text"])["summary"]
        self.assertIn("compReplaced", summary)
        self.assertEqual(summary["compReplaced"], 0)