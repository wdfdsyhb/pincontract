# -*- coding: utf-8 -*-
"""round26：第二十六轮评审（m31363）的六类问题回归。

这一轮的问题都属"工具说了算但算错了"，比崩溃难发现：
- 规则缺口时拿物理脚号兜底，fix 会把正确代码改坏（最危险）
- #undef 在 #if 0 里照样生效、未知分支的 #define 污染 known、空值 #define 丢失
- 瑞萨 RA 端口 10–15 整段漏判（规则只收两位）
- 泛名宏 LED 靠前缀简写映射，fix 自动改写语义不同的配置宏
- 配置后缀宏（LED_ON / LED_MASK / BUTTON_DEBOUNCE）被当引脚
- MCP 工具层"看着成功"：gen 无主控仍 isError:false、prefix 不校验、溯源缺失、
  contract 丢 unresolved、check 丢 notes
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

from pincontract import fix  # noqa: E402
from pincontract import mcp_server as mcp  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot, parse_snapshot  # noqa: E402
from pincontract.lint import check, scan_firmware  # noqa: E402

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")
CASE2 = FIXTURES / "case2-esp32s3-repin.json"
CASE11 = FIXTURES / "case11-renesas-ra6m-port10.json"


def scan_text(text: str):
    """把一段固件写进临时目录再扫，返回 ScanResult。"""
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


class RuleGapTest(unittest.TestCase):
    """规则缺口不许拿物理脚号兜底——这是本轮最危险的一条。"""

    def _snapshot_with_unknown_pin(self):
        raw = json.loads(CASE11.read_text(encoding="utf-8"))
        for pin in raw["result"]["components"][0]["pins"]:
            if pin["number"] == "10":
                pin["name"] = "SIG7"          # 任何 familyRules 都不覆盖的脚名
        return parse_snapshot(raw)

    def test_missing_rule_reports_unresolved_not_number(self):
        contract = build_contract(self._snapshot_with_unknown_pin(), RULES)
        scan = scan_text("#define BOARD_U1_SENSOR_IRQ 7\n")
        found = [c for c in check(contract, scan.pins, firmware_read=True)
                 if c.macro == "BOARD_U1_SENSOR_IRQ"]
        self.assertEqual(len(found), 1)
        conflict = found[0]
        self.assertEqual(conflict.code, "FIRMWARE_PIN_UNRESOLVED")
        self.assertEqual(conflict.severity, "warn")
        # 关键：不许把物理脚号 10 当成"应写"
        self.assertIsNone(conflict.expected)
        self.assertIn("规则表里没有把 U1.10", conflict.message)

    def test_missing_rule_is_not_auto_fixed(self):
        contract = build_contract(self._snapshot_with_unknown_pin(), RULES)
        scan = scan_text("#define BOARD_U1_SENSOR_IRQ 7\n")
        conflicts = [c for c in check(contract, scan.pins, firmware_read=True) if c.macro]
        self.assertEqual(fix.plan(conflicts), [])

    def test_renesas_port_10_and_15_resolve(self):
        """BSP_IO_PORT_10_PIN_04 → P1004；端口 10/15 以前整段漏判。"""
        contract = build_contract(load_snapshot(str(CASE11)), RULES)
        doc = contract.to_dict()
        got = {}
        for signal in doc["signals"]:
            for controller in signal["controllers"]:
                got[signal["net"]] = controller.get("firmwarePin")
        self.assertEqual(got["SENSOR_IRQ"], "P1004")
        self.assertEqual(got["FAN_TACH"], "P1515")
        self.assertEqual(doc["unresolved"], [])

    def test_renesas_port_10_written_correctly_has_no_conflict(self):
        """写对了就必须零差异，否则规则缺口会被误报成漂移。"""
        scan, conflicts = conflicts_for(
            CASE11,
            "#define BOARD_U1_SENSOR_IRQ BSP_IO_PORT_10_PIN_04\n"
            "#define BOARD_U1_FAN_TACH BSP_IO_PORT_15_PIN_15\n",
        )
        touched = [c for c in conflicts if c.macro]
        self.assertEqual(touched, [], [c.message for c in touched])

    def test_unresolved_code_is_registered(self):
        from pincontract import errors
        self.assertIn("FIRMWARE_PIN_UNRESOLVED", {c["code"] for c in errors.all_codes()})


class PreprocessorTest(unittest.TestCase):
    """条件编译求值：off / maybe / 空值三态都不能污染结论。"""

    def test_undef_in_dead_branch_keeps_define(self):
        scan = scan_text(
            "#define BOARD_U1_LED_CTRL 7\n"
            "#if 0\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n"
            "#define BOARD_U1_BUTTON 5\n"
        )
        macros = {p.macro: p for p in scan.pins}
        self.assertIn("BOARD_U1_LED_CTRL", macros)   # 以前被无声删掉
        self.assertEqual(macros["BOARD_U1_LED_CTRL"].pin, "7")
        self.assertIn("BOARD_U1_BUTTON", macros)

    def test_undef_in_unknown_branch_marks_conditional(self):
        scan = scan_text(
            "#define BOARD_U1_LED_CTRL 7\n"
            "#if UNKNOWN_FEATURE\n"
            "#undef BOARD_U1_LED_CTRL\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 1)
        self.assertTrue(pins[0].conditional)          # 不确定是否撤下，不能当确定

    def test_define_in_unknown_branch_does_not_leak_into_known(self):
        """未知分支里的 #define FEATURE 不能让 #ifdef FEATURE 变成"确定成立"。"""
        scan = scan_text(
            "#if UNKNOWN_FEATURE\n"
            "#define FEATURE 1\n"
            "#endif\n"
            "#ifdef FEATURE\n"
            "#define BOARD_U1_LED_CTRL 4\n"
            "#else\n"
            "#define BOARD_U1_LED_CTRL 7\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 2)                 # 两支都留着
        self.assertTrue(all(p.conditional for p in pins))

    def test_unknown_branch_define_does_not_produce_error(self):
        """上面那种写法不能报 error——两支都可能是现状。"""
        scan, conflicts = conflicts_for(
            CASE2,
            "#if UNKNOWN_FEATURE\n"
            "#define FEATURE 1\n"
            "#endif\n"
            "#ifdef FEATURE\n"
            "#define BOARD_U1_LED_CTRL 4\n"
            "#else\n"
            "#define BOARD_U1_LED_CTRL 7\n"
            "#endif\n",
        )
        errors = [c for c in conflicts if c.severity == "error"]
        self.assertEqual(errors, [], [c.message for c in errors])

    def test_valueless_define_enables_ifdef(self):
        """#define FEATURE（空值）是特性开关的常见写法，不能整段丢掉。"""
        scan = scan_text(
            "#define FEATURE\n"
            "#ifdef FEATURE\n"
            "#define BOARD_U1_LED 4\n"
            "#endif\n"
        )
        macros = {p.macro for p in scan.pins}
        self.assertIn("BOARD_U1_LED", macros)
        self.assertNotIn("FEATURE", macros)            # 空值不是引脚

    def test_unknown_macro_is_not_treated_as_defined_zero(self):
        """BOARD_REV 由构建系统 -D 传入，源码里看不见，不能判成确定假。"""
        scan = scan_text(
            "#if BOARD_REV == 1\n"
            "#define BOARD_U1_LED_CTRL 7\n"
            "#else\n"
            "#define BOARD_U1_LED_CTRL 4\n"
            "#endif\n"
        )
        pins = [p for p in scan.pins if p.macro == "BOARD_U1_LED_CTRL"]
        self.assertEqual(len(pins), 2)
        self.assertTrue(all(p.conditional for p in pins))


class ShorthandTest(unittest.TestCase):
    """前缀简写只能报告，不能自动改——LED 在简单固件里常是开关状态。"""

    def test_bare_macro_reports_but_gets_no_expected(self):
        scan, conflicts = conflicts_for(CASE2, "#define LED 1\n")
        found = [c for c in conflicts if c.macro == "LED"]
        self.assertEqual(len(found), 1)
        self.assertIsNone(found[0].expected)
        self.assertIn("推测映射", found[0].message)

    def test_bare_macro_is_not_auto_fixed(self):
        scan, conflicts = conflicts_for(CASE2, "#define LED 1\n")
        self.assertEqual(fix.plan([c for c in conflicts if c.macro]), [])

    def test_exact_macro_still_gets_fix(self):
        """收窄只针对简写，精确命中的漂移必须照旧给 patch。"""
        scan, conflicts = conflicts_for(CASE2, "#define BOARD_U1_LED_CTRL 4\n")
        patches = fix.plan([c for c in conflicts if c.macro])
        self.assertEqual(len(patches), 1)
        self.assertEqual(patches[0].new_text, "#define BOARD_U1_LED_CTRL 7")


class ConfigMacroTest(unittest.TestCase):
    """配置后缀宏不该当引脚，但必须留痕——静默吞掉同样是假绿。"""

    def test_config_suffix_macros_are_skipped_with_note(self):
        scan = scan_text(
            "#define LED_ON 1\n"
            "#define LED_MASK 0x01\n"
            "#define LED_ACTIVE_LOW 1\n"
            "#define BUTTON_DEBOUNCE 20\n"
            "#define BOARD_U1_LED_CTRL 7\n"
        )
        macros = {p.macro for p in scan.pins}
        self.assertEqual(macros, {"BOARD_U1_LED_CTRL"})
        for name in ("LED_ON", "LED_MASK", "LED_ACTIVE_LOW", "BUTTON_DEBOUNCE"):
            self.assertTrue(any(name in n for n in scan.notes), name)

    def test_config_macros_do_not_turn_strict_red(self):
        td = Path(tempfile.mkdtemp())
        (td / "pins.h").write_text(
            "#define LED_ON 1\n"
            "#define BUTTON_DEBOUNCE 20\n"
            "#define BOARD_U1_LED_CTRL 7\n",
            encoding="utf-8",
        )
        code, out, _ = run_cli([
            "check", str(CASE2), "--firmware", str(td), "--strict",
        ])
        # case2 本身有一条 CONTRACT_RESERVED_PIN_USED（strap 脚），所以不钉退出码；
        # 要钉的是配置宏没变成引脚：没有 PIN_NOT_IN_SCHEMATIC、没有被当成保留脚占用。
        self.assertNotIn("PIN_NOT_IN_SCHEMATIC", out)
        self.assertNotIn("FIRMWARE_PIN_ON_RESERVED", out)
        self.assertIn("扫了 1 个引脚宏", out)


class McpToolLayerTest(unittest.TestCase):
    """MCP 的"看着成功"：isError:false 会让 Agent 说"没问题"。"""

    @staticmethod
    def _call(name, **arguments):
        return mcp.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                           "params": {"name": name, "arguments": arguments}})

    def _payload(self, response):
        return json.loads(response["result"]["content"][0]["text"])

    def test_gen_without_controller_is_error(self):
        raw = json.loads((FIXTURES / "case1-esp32s3-clean.json").read_text(encoding="utf-8"))
        raw["result"]["components"] = [
            c for c in raw["result"]["components"] if c["designator"] != "U1"
        ]
        raw["result"]["nets"] = []
        raw["result"]["netCount"] = 0
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "nomain.json"
            target.write_text(json.dumps(raw), encoding="utf-8")
            out = self._call("pincontract_gen", snapshot=str(target), format="c")
        self.assertTrue(out["result"]["isError"])
        self.assertIn("NO_CONTROLLER", out["result"]["content"][0]["text"])

    def test_gen_rejects_bad_prefix(self):
        out = self._call("pincontract_gen",
                         snapshot=str(FIXTURES / "case1-esp32s3-clean.json"),
                         format="c", prefix="my-")
        self.assertTrue(out["result"]["isError"])
        self.assertIn("不合法", out["result"]["content"][0]["text"])

    def test_gen_banner_carries_rules_provenance(self):
        out = self._call("pincontract_gen",
                         snapshot=str(FIXTURES / "case1-esp32s3-clean.json"), format="c")
        text = out["result"]["content"][0]["text"]
        self.assertIn("pin-rules.json", text)
        self.assertNotIn("(-)", text)      # 以前写 fixtures/pin-rules.json (-)

    def test_contract_returns_unresolved(self):
        out = self._call("pincontract_contract", snapshot=str(CASE11))
        data = self._payload(out)
        self.assertIn("unresolved", data)
        self.assertIsInstance(data["unresolved"], list)

    def test_check_returns_notes_and_skip_counts(self):
        out = self._call("pincontract_check",
                         snapshot=str(FIXTURES / "case1-esp32s3-clean.json"),
                         firmware=str(FIXTURES / "firmware" / "esp32s3-good"))
        data = self._payload(out)
        for key in ("notes", "skippedDefines", "conditionalMacros"):
            self.assertIn(key, data)


if __name__ == "__main__":
    unittest.main()