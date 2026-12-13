# -*- coding: utf-8 -*-
"""round28：第三十轮的性能改造（索引 / 缓存 / 预编译 / 目录剪枝）与 MCP 新工具。

这一轮的改动全是"行为不变、只把重复计算摊平"，所以测试要盯两件事：
1. 改完之后结果与改之前一致（回归口径，不是重新定义对错）；
2. 缓存不能盖住真实变化（列表变了要失效），目录剪枝不能把用户手写的源码剪掉。

另外覆盖 MCP 新增的 impact / fix 两个工具与 structuredContent：
Agent 不该为了拿字段去正则解析给人看的文本。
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
from pincontract import model as model_mod  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot  # noqa: E402
from pincontract.lint import (  # noqa: E402
    DEFAULT_EXCLUDE_DIRS,
    _MacroResolver,
    _NetIndex,
    _match_net,
    scan_firmware,
)

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")
CASE1 = FIXTURES / "case1-esp32s3-clean.json"
CASE2 = FIXTURES / "case2-esp32s3-repin.json"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def call_tool(name, **args):
    resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": args}})
    return resp["result"]


class SnapshotIndexTest(unittest.TestCase):
    def test_component_and_net_lookup_match_linear_scan(self):
        snap = load_snapshot(str(CASE2))
        by_desig = {c.designator: c for c in snap.components}
        for desig, comp in by_desig.items():
            self.assertIs(snap.component(desig), comp)
        by_net = {n.net: n for n in snap.nets}
        for name, net in by_net.items():
            self.assertIs(snap.net(name), net)
        self.assertIsNone(snap.component("U99"))
        self.assertIsNone(snap.net("NO_SUCH_NET"))

    def test_index_rebuilds_when_list_grows(self):
        snap = load_snapshot(str(CASE2))
        self.assertIsNotNone(snap.component(snap.components[0].designator))
        extra = model_mod.Component(
            designator="U99", primitive_id="x", component_type="part", name="extra",
            unique_id="u99", footprint="", supplier_id="", x=None, y=None, pins=[],
        )
        snap.components.append(extra)
        # 长度变了必须重建，否则新器件查不到（缓存盖住真实变化的典型）
        self.assertIs(snap.component("U99"), extra)

    def test_pin_index_by_number_and_name(self):
        snap = load_snapshot(str(CASE2))
        ctrl = snap.components[0]
        for pin in ctrl.pins:
            self.assertIs(ctrl.pin(pin.number), pin)
        first = ctrl.pins[0]
        if first.name:
            self.assertIs(ctrl.pin_by_name(first.name.lower()), first)

    def test_invalidate_forces_rebuild(self):
        snap = load_snapshot(str(CASE2))
        first = snap.components[0]
        snap.invalidate_index()
        self.assertIsNot(snap.component(first.designator), None)
        self.assertIs(snap.component(first.designator), first)


class NetIndexTest(unittest.TestCase):
    NETS = ["LED_CTRL", "LED_STATUS", "U1_TX", "U1_RX", "SENSOR_IRQ"]

    def test_full_name_match(self):
        self.assertEqual(_NetIndex(self.NETS).match("LED_CTRL"), "LED_CTRL")

    def test_shorthand_unique_prefix(self):
        self.assertEqual(_NetIndex(self.NETS).match("SENSOR", shorthand=True), "SENSOR_IRQ")

    def test_shorthand_ambiguous_returns_none(self):
        self.assertIsNone(_NetIndex(self.NETS).match("LED", shorthand=True))

    def test_shorthand_disabled(self):
        self.assertIsNone(_NetIndex(self.NETS).match("SENSOR", shorthand=False))

    def test_matches_legacy_helper(self):
        for cand in ["LED_CTRL", "LED", "U1_TX", "SENSOR", "NOPE", "U1"]:
            for sh in (True, False):
                self.assertEqual(
                    _NetIndex(self.NETS).match(cand, shorthand=sh),
                    _match_net(cand, self.NETS, shorthand=sh),
                    msg="cand=%s shorthand=%s" % (cand, sh),
                )

    def test_prefix_hits_lists_all(self):
        self.assertEqual(sorted(_NetIndex(self.NETS).prefix_hits("LED")), ["LED_CTRL", "LED_STATUS"])

    def test_prefix_hits_needs_three_chars(self):
        self.assertEqual(_NetIndex(self.NETS).prefix_hits("U1"), [])


class MacroResolverTest(unittest.TestCase):
    def setUp(self):
        self.contract = build_contract(load_snapshot(str(CASE2)), RULES)
        self.doc = self.contract.to_dict()

    def test_resolves_and_caches_same_answer(self):
        res = _MacroResolver(self.doc)
        first = res.ex("BOARD_U1_LED_CTRL")
        second = res.ex("BOARD_U1_LED_CTRL")
        self.assertEqual(first, second)
        self.assertIsNotNone(first[0])

    def test_cache_hit_returns_identical_tuple(self):
        res = _MacroResolver(self.doc)
        a = res.ex("BOARD_U1_LED_CTRL")
        b = res.ex("BOARD_U1_LED_CTRL")
        self.assertIs(a, b)  # 同一对象 = 真的走了缓存

    def test_target_matches_ex(self):
        res = _MacroResolver(self.doc)
        self.assertEqual(res.target("BOARD_U1_LED_CTRL"), res.ex("BOARD_U1_LED_CTRL")[:2])

    def test_empty_signals_returns_none(self):
        res = _MacroResolver({"signals": [], "controllers": []})
        self.assertEqual(res.ex("BOARD_ANY"), (None, None, False))


class RuleSetCompiledTest(unittest.TestCase):
    def test_rules_still_work_after_precompile(self):
        snap = load_snapshot(str(CASE1))
        contract = build_contract(snap, RULES)
        doc = contract.to_dict()
        self.assertTrue(doc["controllers"])
        self.assertTrue(any(p["firmwarePin"] for c in doc["controllers"] for p in c["pins"]))

    def test_bad_regex_still_rejected_at_load(self):
        td = Path(tempfile.mkdtemp())
        bad = td / "rules.json"
        bad.write_text(json.dumps({
            "familyRules": [{"id": "broken", "match": {"pinName": "(unclosed"}, "gpio": "P$1"}],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            RuleSet.load(bad)
        self.assertIn("broken", str(ctx.exception))

    def test_reserved_reason_uses_cache_without_changing_answer(self):
        comp = model_mod.Component(
            designator="U1", primitive_id="p", component_type="part", name="ESP32-S3",
            unique_id="u", footprint="", supplier_id="", x=None, y=None,
            pins=[model_mod.Pin(number="1", name="IO0", net=None)],
        )
        first = RULES.reserved_reason("IO0", comp)
        second = RULES.reserved_reason("IO0", comp)
        self.assertEqual(first, second)


class ScanExcludeTest(unittest.TestCase):
    def _tree(self):
        td = Path(tempfile.mkdtemp())
        (td / "src").mkdir()
        (td / "src" / "app.h").write_text('#define BOARD_U1_LED_CTRL 7\n', encoding="utf-8")
        for name in (".pio", "build", "node_modules", "third_party"):
            d = td / name / "lib"
            d.mkdir(parents=True)
            (d / "vendor.h").write_text('#define BOARD_U1_LED_CTRL 4\n', encoding="utf-8")
        return td

    def test_default_excludes_skip_vendor_dirs(self):
        td = self._tree()
        scan = scan_firmware([str(td)])
        self.assertEqual(len(scan.pins), 1, "只该扫到 src/app.h 那一条")
        self.assertEqual(scan.pins[0].pin, "7")

    def test_extra_exclude_is_honoured(self):
        td = self._tree()
        (td / "libs" / "vendor").mkdir(parents=True)
        (td / "libs" / "vendor" / "x.h").write_text('#define BOARD_U1_LED_CTRL 9\n', encoding="utf-8")
        scan = scan_firmware([str(td)], exclude=["libs"])
        self.assertEqual(len(scan.pins), 1)
        self.assertEqual(scan.pins[0].pin, "7")

    def test_single_file_path_is_not_affected(self):
        td = self._tree()
        target = td / "build" / "lib" / "vendor.h"
        scan = scan_firmware([str(target)])
        self.assertEqual(len(scan.pins), 1, "显式给单个文件时不该被目录规则剪掉")

    def test_default_exclude_list_is_stable(self):
        for name in (".git", ".pio", "build", "node_modules", "managed_components"):
            self.assertIn(name, DEFAULT_EXCLUDE_DIRS)

    def test_cli_rejects_path_in_exclude(self):
        td = self._tree()
        code, _out, err = run_cli(["check", str(CASE1), "--firmware", str(td),
                                   "--exclude", "a/b"])
        self.assertEqual(code, 2)
        self.assertIn("只收目录名", err)

    def test_cli_exclude_flag_reaches_scanner(self):
        td = self._tree()
        (td / "libs").mkdir()
        (td / "libs" / "x.h").write_text('#define BOARD_U1_LED_CTRL 4\n', encoding="utf-8")
        code, out, _err = run_cli(["check", str(CASE1), "--firmware", str(td), "--exclude", "libs"])
        self.assertIn(code, (0, 1, 2))
        self.assertNotIn("libs", out)


class McpStructuredTest(unittest.TestCase):
    def test_tools_list_declares_output_schema(self):
        resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools_list = resp["result"]["tools"]
        self.assertEqual(len(tools_list), len(mcp.TOOLS))
        for item in tools_list:
            self.assertIn("outputSchema", item, msg=item["name"])

    def test_contract_returns_structured_content(self):
        res = call_tool("pincontract_contract", snapshot=str(CASE2))
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertIn("controllers", sc)
        self.assertIn("summary", sc)

    def test_check_returns_structured_content(self):
        res = call_tool("pincontract_check", snapshot=str(CASE2),
                        firmware=str(FIXTURES / "firmware" / "esp32s3-drift"))
        self.assertFalse(res["isError"])
        self.assertIn("summary", res["structuredContent"])

    def test_gen_without_out_still_has_summary(self):
        res = call_tool("pincontract_gen", snapshot=str(CASE1))
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertIn("content", sc)
        self.assertIn("summary", sc)
        self.assertIn("#define", sc["content"])


class McpImpactToolTest(unittest.TestCase):
    def test_impact_reports_changes_and_conflicts(self):
        res = call_tool("pincontract_impact", old=str(CASE1), new=str(CASE2),
                        firmware=str(FIXTURES / "firmware" / "esp32s3-drift"))
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertGreater(sc["summary"]["changes"], 0)
        self.assertGreater(sc["summary"]["affectedMacros"], 0)

    def test_impact_without_firmware_says_not_checked(self):
        res = call_tool("pincontract_impact", old=str(CASE1), new=str(CASE2))
        sc = res["structuredContent"]
        self.assertIsNone(sc["firmwareScanned"])
        self.assertEqual(sc["summary"]["affectedMacros"], 0)

    def test_impact_with_zero_macros_is_not_clean(self):
        empty = Path(tempfile.mkdtemp())
        (empty / "x.h").write_text("/* nothing */\n", encoding="utf-8")
        res = call_tool("pincontract_impact", old=str(CASE1), new=str(CASE2), firmware=str(empty))
        sc = res["structuredContent"]
        self.assertFalse(sc["firmwareScanned"], "扫到 0 个宏不能说「扫过且干净」")
        self.assertIn("0 个引脚宏", sc["firmwareNote"])


class McpFixToolTest(unittest.TestCase):
    def _drift_dir(self):
        src = FIXTURES / "firmware" / "esp32s3-drift"
        td = Path(tempfile.mkdtemp())
        for f in src.iterdir():
            (td / f.name).write_bytes(f.read_bytes())
        return td

    def test_fix_dry_run_does_not_touch_files(self):
        td = self._drift_dir()
        before = (td / "app_pins.h").read_bytes()
        res = call_tool("pincontract_fix", snapshot=str(CASE2), firmware=str(td))
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertFalse(sc["applied"])
        self.assertGreaterEqual(sc["summary"]["patches"], 1)
        self.assertIn("预演", sc["hint"])
        self.assertEqual((td / "app_pins.h").read_bytes(), before, "dry-run 不许改文件")

    def test_fix_apply_writes_and_rechecks(self):
        td = self._drift_dir()
        res = call_tool("pincontract_fix", snapshot=str(CASE2), firmware=str(td), apply=True)
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertTrue(sc["applied"])
        self.assertEqual(sc["result"]["applied"], sc["summary"]["patches"])
        self.assertEqual(sc["summary"]["remainingErrorsAfter"], 0)
        text = (td / "app_pins.h").read_text(encoding="utf-8")
        self.assertIn("7", text)

    def test_fix_with_no_macros_is_error_not_empty_success(self):
        empty = Path(tempfile.mkdtemp())
        (empty / "x.h").write_text("/* nothing */\n", encoding="utf-8")
        res = call_tool("pincontract_fix", snapshot=str(CASE2), firmware=str(empty))
        self.assertTrue(res["isError"])
        self.assertIn("0 个引脚宏", res["content"][0]["text"])

    def test_fix_bad_prefix_is_error(self):
        res = call_tool("pincontract_fix", snapshot=str(CASE2),
                        firmware=str(FIXTURES / "firmware" / "esp32s3-drift"), prefix="my-")
        self.assertTrue(res["isError"])