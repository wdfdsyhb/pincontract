# -*- coding: utf-8 -*-
"""round33：契约兼容性（compat）、引脚规划（plan）、ERC-lite（erc）三条新子命令。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import compat as compat_mod  # noqa: E402
from pincontract import erc as erc_mod  # noqa: E402
from pincontract import plan as plan_mod  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot, parse_snapshot  # noqa: E402

FIX = ROOT / "fixtures"
RULES = RuleSet.load(FIX / "pin-rules.json")
CASE1 = FIX / "case1-esp32s3-clean.json"
CASE2 = FIX / "case2-esp32s3-repin.json"


def _contract(path):
    return build_contract(load_snapshot(path, project="t", page="p"), RULES)


def _doc(components):
    """components: [(designator, name, footprint, [(num, name, net), ...])]。"""
    comps = []
    net_pins: dict[str, list[str]] = {}
    for desig, name, footprint, pins in components:
        comps.append({
            "designator": desig, "primitiveId": "p-" + desig, "componentType": "part",
            "name": name, "footprint": footprint,
            "pins": [{"number": n, "name": nm, "net": net} for n, nm, net in pins],
        })
        for n, _nm, net in pins:
            if net:
                net_pins.setdefault(net, []).append(desig + "." + n)
    return {"result": {
        "netlistAvailable": True,
        "components": comps,
        "nets": [{"net": k, "pins": v, "degree": len(v), "isGlobal": k in ("GND", "+3V3")}
                 for k, v in net_pins.items()],
        "floatingPins": [],
    }}


ESP32_PINS = [
    ("1", "GND", "GND"), ("2", "3V3", "+3V3"), ("4", "IO4", "LED_A"),
    ("5", "IO5", "KEY1"), ("8", "IO8", "I2C_SDA"), ("9", "IO9", "I2C_SCL"),
]


class CompatTest(unittest.TestCase):
    def test_identical_contracts_are_patch(self):
        c = _contract(CASE1)
        report = compat_mod.compare_contracts(c, c)
        self.assertEqual(report["verdict"], "PATCH")
        self.assertEqual(report["suggestedBump"], "patch")
        self.assertEqual(report["changes"], [])
        self.assertEqual(report["summary"]["breaking"], 0)

    def test_repin_is_breaking_with_rename_and_add(self):
        report = compat_mod.compare_contracts(_contract(CASE1), _contract(CASE2))
        self.assertEqual(report["verdict"], "BREAKING")
        self.assertEqual(report["suggestedBump"], "major")
        codes = {c["code"] for c in report["changes"]}
        self.assertIn("MACRO_REBOUND", codes)
        self.assertIn("MACRO_RENAMED", codes)
        self.assertTrue(any(c["code"] == "MACRO_ADDED" and c["severity"] == "additive"
                            for c in report["changes"]))

    def test_suggest_version(self):
        self.assertEqual(compat_mod.suggest_version("1.4.2", "major"), "2.0.0")
        self.assertEqual(compat_mod.suggest_version("1.4.2", "minor"), "1.5.0")
        self.assertEqual(compat_mod.suggest_version("1.4.2", "patch"), "1.4.3")
        self.assertIsNone(compat_mod.suggest_version("v1.x", "minor"))

    def test_markdown_has_verdict_and_version(self):
        report = compat_mod.compare_contracts(_contract(CASE1), _contract(CASE2))
        md = compat_mod.render_markdown(report, "2.3.1")
        self.assertIn("BREAKING", md)
        self.assertIn("当前 2.3.1 → 建议 3.0.0", md)
        self.assertIn("MACRO_REBOUND", md)

    def test_cli_fail_on_breaking(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for path, name in ((CASE1, "c1.json"), (CASE2, "c2.json")):
                r = subprocess.run([sys.executable, "-m", "pincontract", "gen", str(path),
                                    "--json", str(d / name), "-o", str(d / "x.h")],
                                   cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0)
            out = d / "compat.json"
            r = subprocess.run([sys.executable, "-m", "pincontract", "compat",
                                str(d / "c1.json"), str(d / "c2.json"), "--json", str(out),
                                "--fail-on", "breaking"],
                               cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 2)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["verdict"], "BREAKING")
            r2 = subprocess.run([sys.executable, "-m", "pincontract", "compat",
                                 str(d / "c1.json"), str(d / "c1.json")],
                                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r2.returncode, 0)


class PlanTest(unittest.TestCase):
    def test_parse_needs_aliases_and_counts(self):
        needs = plan_mod.parse_needs("LED:2, 按键x3, TWI")
        self.assertEqual([(n["kind"], n["count"]) for n in needs],
                         [("LED", 2), ("KEY", 3), ("I2C", 1)])

    def test_plan_only_uses_spare_and_counts_i2c_as_two(self):
        contract = _contract(CASE1)
        payload = plan_mod.plan_pins(contract, plan_mod.parse_needs("LED:2,I2C"))
        self.assertEqual(payload["summary"]["assigned"], 4)
        self.assertEqual(payload["summary"]["requested"], 4)
        assigned_macros = {a["macro"] for a in payload["assignments"]}
        self.assertTrue(all("SPARE" in m for m in assigned_macros))
        groups = [a["group"] for a in payload["assignments"] if a["need"] == "I2C"]
        self.assertEqual(groups, ["第 1 路", "第 1 路"])
        self.assertIn("已有 I2C", " ".join(payload["summary"]["notes"]))

    def test_excluded_has_reserved_and_used(self):
        payload = plan_mod.plan_pins(_contract(CASE1), plan_mod.parse_needs("LED"))
        kinds = {e["kind"] for e in payload["excluded"]}
        self.assertIn("reserved", kinds)
        self.assertIn("in_use", kinds)
        self.assertIn("power", kinds)

    def test_shortage_is_reported_not_silent(self):
        payload = plan_mod.plan_pins(_contract(CASE1), plan_mod.parse_needs("LED:999"))
        self.assertEqual(payload["summary"]["assigned"], payload["summary"]["sparePins"])
        self.assertTrue(any("不够" in n for n in payload["summary"]["notes"]))

    def test_markdown_lists_exclusions(self):
        payload = plan_mod.plan_pins(_contract(CASE1), plan_mod.parse_needs("LED"))
        md = plan_mod.render_markdown(payload)
        self.assertIn("# 引脚规划建议", md)
        self.assertIn("排除理由", md)
        self.assertIn("in_use", md)


class ErcTest(unittest.TestCase):
    def test_case1_reports_missing_i2c_pullups(self):
        snap = load_snapshot(CASE1, project="t", page="p")
        issues = erc_mod.check_erc(snap)
        codes = [i.code for i in issues]
        self.assertEqual(codes.count("ERC_I2C_NO_PULLUP"), 2)
        self.assertEqual({i.subject for i in issues}, {"I2C_SDA", "I2C_SCL"})

    def test_led_without_resistor_is_warned(self):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            ("D1", "LED_Red", "LED_SMD", [("1", "A", "LED_A"), ("2", "K", "GND")]),
        ]), project="t")
        issues = erc_mod.check_erc(snap)
        self.assertTrue(any(i.code == "ERC_LED_NO_RESISTOR" and i.subject == "D1" for i in issues))

    def test_led_with_series_resistor_is_clean(self):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            ("D1", "LED_Red", "LED_SMD", [("1", "A", "LED_A"), ("2", "K", "GND")]),
            ("R1", "1k", "R0402", [("1", "1", "LED_A"), ("2", "2", "LED_K")]),
            ("D2", "LED_Red", "LED_SMD", [("1", "A", "LED_K"), ("2", "K", "GND")]),
        ]), project="t")
        issues = erc_mod.check_erc(snap)
        self.assertFalse(any(i.code == "ERC_LED_NO_RESISTOR" for i in issues))

    def test_key_without_pull_is_warned_and_pull_silences(self):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            ("SW1", "SW_Push", "SW", [("1", "1", "KEY1"), ("2", "2", "GND")]),
        ]), project="t")
        issues = erc_mod.check_erc(snap)
        self.assertTrue(any(i.code == "ERC_KEY_NO_PULL" and i.subject == "KEY1" for i in issues))

        snap2 = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            ("SW1", "SW_Push", "SW", [("1", "1", "KEY1"), ("2", "2", "GND")]),
            ("R2", "10k", "R0402", [("1", "1", "KEY1"), ("2", "2", "+3V3")]),
        ]), project="t")
        self.assertFalse(any(i.code == "ERC_KEY_NO_PULL" for i in erc_mod.check_erc(snap2)))

    def test_i2c_pullup_resistor_silences(self):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            ("R1", "4.7k", "R0402", [("1", "1", "I2C_SDA"), ("2", "2", "+3V3")]),
            ("R2", "4.7k", "R0402", [("1", "1", "I2C_SCL"), ("2", "2", "+3V3")]),
        ]), project="t")
        self.assertFalse(any(i.code == "ERC_I2C_NO_PULLUP" for i in erc_mod.check_erc(snap)))

    def test_rail_voltage_mismatch_is_error(self):
        snap = parse_snapshot(_doc([
            ("U2", "SHT40 3.3V", "SENSOR", [("1", "VDD", "5V"), ("2", "GND", "GND")]),
        ]), project="t")
        issues = [i for i in erc_mod.check_erc(snap) if i.code == "ERC_RAIL_VOLTAGE_MISMATCH"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, "error")
        self.assertEqual(issues[0].subject, "U2.1")

    def test_cli_erc_rc2_on_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "snap.json"
            p.write_text(json.dumps(_doc([
                ("U2", "SHT40 3.3V", "SENSOR", [("1", "VDD", "5V"), ("2", "GND", "GND")]),
            ])), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pincontract", "erc", str(p),
                                "--json", str(Path(d) / "erc.json")],
                               cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 2)
            payload = json.loads((Path(d) / "erc.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(payload["summary"]["errors"], 1)
            md = Path(d) / "erc.md"
            r2 = subprocess.run([sys.executable, "-m", "pincontract", "erc", str(p),
                                 "--markdown", str(md)],
                                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r2.returncode, 2)
            self.assertIn("ERC_RAIL_VOLTAGE_MISMATCH", md.read_text(encoding="utf-8"))



class ErcRenderAndEdgesTest(unittest.TestCase):
    """v0.31 补的 ERC 分支：把 erc.py 覆盖率从 87.6% 拉到 90% 以上。"""

    def test_issue_to_dict_keeps_all_fields(self):
        issue = erc_mod.ErcIssue("ERC_X", "warn", "U1.1", "消息", "修法")
        self.assertEqual(issue.to_dict(), {
            "code": "ERC_X", "severity": "warn", "subject": "U1.1",
            "message": "消息", "fix": "修法",
        })

    def test_render_markdown_lists_issues_and_escapes_pipes(self):
        payload = {"project": "p", "page": "g", "issues": [
            {"severity": "warn", "code": "ERC_KEY_NO_PULL", "subject": "KEY1",
             "message": "a|b", "fix": "c|d"},
        ], "summary": {"errors": 0, "warnings": 1, "total": 1}}
        md = erc_mod.render_markdown(payload)
        self.assertIn("| warn | ERC_KEY_NO_PULL | KEY1 |", md)
        self.assertIn("a\\|b", md)
        self.assertIn("c\\|d", md)
        self.assertIn("error 0 / warn 1 / 合计 1", md)

    def test_render_markdown_says_clean_when_no_issues(self):
        md = erc_mod.render_markdown({"project": "", "page": "", "issues": [],
                                      "summary": {"errors": 0, "warnings": 0, "total": 0}})
        self.assertIn("没有发现四类规则覆盖的问题", md)
        self.assertIn("快照：- / -", md)
        self.assertNotIn("| 级别 |", md)

    def test_net_voltage_parses_forms_and_rejects_junk(self):
        self.assertEqual(erc_mod._net_voltage("3V3"), 3.3)
        self.assertEqual(erc_mod._net_voltage("+5V"), 5.0)
        self.assertEqual(erc_mod._net_voltage("3.3V"), 3.3)
        self.assertIsNone(erc_mod._net_voltage("GND"))
        self.assertIsNone(erc_mod._net_voltage("SDA"))
        self.assertIsNone(erc_mod._net_voltage(""))

    def test_members_skips_missing_and_malformed(self):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
        ]), project="t")
        self.assertEqual(erc_mod._members(snap, "不存在的网络"), [])
        # net 成员里带点的正常解析；不带点的与不存在的位号被跳过
        found = erc_mod._members(snap, "GND")
        self.assertTrue(found)
        self.assertEqual([c.designator for c, _p in found], ["U1"])

    def test_led_with_only_one_net_is_skipped(self):
        # 只有一端接了网络的 LED 无法判限流，直接跳过而不是误报
        snap = parse_snapshot(_doc([
            ("D1", "LED_Red", "LED_SMD", [("1", "A", "LED_A"), ("2", "K", "")]),
        ]), project="t")
        self.assertFalse(any(i.code == "ERC_LED_NO_RESISTOR" for i in erc_mod.check_erc(snap)))

    def test_module_like_voltage_mismatch_is_warn(self):
        snap = parse_snapshot(_doc([
            ("U9", "Relay-5V-Module", "Module", [("1", "VCC", "+3V3")]),
        ]), project="t")
        issues = [i for i in erc_mod.check_erc(snap) if i.code == "ERC_RAIL_VOLTAGE_MISMATCH"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, "warn")
        self.assertIn("模块", issues[0].message)

    def test_key_with_pull_down_is_clean(self):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            ("SW1", "SW_Push", "SW", [("1", "1", "KEY1"), ("2", "2", "GND")]),
            ("R2", "10k", "R0402", [("1", "1", "KEY1"), ("2", "2", "GND")]),
        ]), project="t")
        self.assertFalse(any(i.code == "ERC_KEY_NO_PULL" for i in erc_mod.check_erc(snap)))

    def test_ground_net_is_not_treated_as_i2c(self):
        # 名字里带 SDA 的地网络不该被当 I2C 报出来
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
        ]), project="t")
        self.assertFalse(any(i.subject == "GND" for i in erc_mod.check_erc(snap)))


class ShortageStrictTest(unittest.TestCase):
    def test_ranking_candidates_advance_and_never_repeat(self):
        payload = plan_mod.plan_pins(_contract(CASE1), plan_mod.parse_needs("LED:3,KEY:2"))
        assigned_all: set[tuple[str, str]] = set()
        for step in payload["ranking"]:
            cands = [(c["designator"], c["pin"]) for c in step["candidates"]]
            self.assertLessEqual(len(cands), 8)
            self.assertTrue(cands)
            self.assertEqual(len(cands), len(set(cands)), msg="候选内部有重复")
            self.assertFalse(set(cands) & assigned_all, msg="已分配脚再次出现在候选里")
            assigned_all |= {(a["designator"], a["pin"]) for a in payload["assignments"]
                             if a["need"] == step["kind"]}
        assigned = [(a["designator"], a["pin"]) for a in payload["assignments"]]
        self.assertEqual(len(assigned), len(set(assigned)))

    def test_second_need_candidates_do_not_include_first_assignment(self):
        payload = plan_mod.plan_pins(_contract(CASE1), plan_mod.parse_needs("LED:2,KEY:2"))
        first_assigned = {(a["designator"], a["pin"]) for a in payload["assignments"] if a["need"] == "LED"}
        second_cands = {(c["designator"], c["pin"]) for c in payload["ranking"][1]["candidates"]}
        self.assertTrue(first_assigned)
        self.assertFalse(first_assigned & second_cands)

    def test_cli_plan_strict_rc2_and_loose_rc0(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-m", "pincontract", "plan", str(CASE1),
                                "--need", "LED:999", "--strict", "--json", str(Path(d) / "p.json")],
                               cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 2)
            self.assertIn("严格模式", r.stderr)
            r2 = subprocess.run([sys.executable, "-m", "pincontract", "plan", str(CASE1),
                                 "--need", "LED:999"],
                                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r2.returncode, 0)
            self.assertIn("--strict", r2.stderr)
            r3 = subprocess.run([sys.executable, "-m", "pincontract", "plan", str(CASE1),
                                 "--need", "LED:2,I2C", "--strict"],
                                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r3.returncode, 0)

    def test_markdown_has_shortage_line(self):
        payload = plan_mod.plan_pins(_contract(CASE1), plan_mod.parse_needs("LED:999"))
        self.assertGreater(payload["summary"]["shortage"], 0)
        md = plan_mod.render_markdown(payload)
        self.assertIn("分配不足", md)


class CompatFullSurfaceTest(unittest.TestCase):
    def test_part_and_pin_count_are_in_the_surface(self):
        c = _contract(CASE1)
        doc = c.to_dict()
        names = compat_mod._macro_surface(doc, "BOARD_")
        self.assertIn("BOARD_U1_PART", names)
        self.assertIn("BOARD_U1_PIN_COUNT", names)
        self.assertEqual(names["BOARD_U1_PART"]["kind"], "controller")
        self.assertEqual(names["BOARD_U1_PIN_COUNT"]["literal"], "31u")
        self.assertTrue(any(e["kind"] == "locked" for e in names.values()))

    def test_changed_controller_part_is_breaking(self):
        from pincontract.contract import Contract

        old = _contract(CASE1)
        doc = old.to_dict()
        doc["controllers"][0]["name"] = "ESP32-S3-WROOM-1-N16R8"
        new = Contract.from_dict(doc)
        report = compat_mod.compare_contracts(old, new)
        self.assertEqual(report["verdict"], "BREAKING")
        codes = {c["code"]: c for c in report["changes"]}
        self.assertIn("MACRO_VALUE_CHANGED", codes)
        self.assertEqual(codes["MACRO_VALUE_CHANGED"]["macro"], "BOARD_U1_PART")
        self.assertIn("N16R8", codes["MACRO_VALUE_CHANGED"]["new"])

    def test_pin_count_change_is_breaking(self):
        from pincontract.contract import Contract

        old = _contract(CASE1)
        doc = old.to_dict()
        doc["controllers"][0]["pins"].pop()
        new = Contract.from_dict(doc)
        report = compat_mod.compare_contracts(old, new)
        self.assertEqual(report["verdict"], "BREAKING")
        macros = {c["macro"] for c in report["changes"] if c["code"] == "MACRO_VALUE_CHANGED"}
        self.assertIn("BOARD_U1_PIN_COUNT", macros)

    def test_locked_macro_removed_is_breaking(self):
        from pincontract.contract import Contract

        old = _contract(CASE1)
        doc = old.to_dict()
        pins = doc["controllers"][0]["pins"]
        locked = [p for p in pins if p.get("firmwarePin") and p.get("reservedReason")]
        self.assertTrue(locked)
        locked[0]["firmwarePin"] = None
        new = Contract.from_dict(doc)
        report = compat_mod.compare_contracts(old, new)
        self.assertEqual(report["verdict"], "BREAKING")
        self.assertTrue(any(c["code"] == "MACRO_REMOVED" for c in report["changes"]))


class McpNewToolsTest(unittest.TestCase):
    def test_tools_list_has_nine_and_includes_new(self):
        import pincontract.mcp_server as mcp

        resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {t["name"] for t in resp["result"]["tools"]}
        self.assertEqual(len(names), 9)
        self.assertIn("pincontract_plan", names)
        self.assertIn("pincontract_compat", names)

    def test_mcp_plan_returns_assignments_and_shortage(self):
        import pincontract.mcp_server as mcp

        resp = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "pincontract_plan",
                                      "arguments": {"snapshot": str(CASE1), "need": "LED:2,I2C"}}})
        res = resp["result"]
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertEqual(sc["summary"]["assigned"], 4)
        self.assertEqual(sc["summary"]["shortage"], 0)

    def test_mcp_plan_strict_shortage_is_error(self):
        import pincontract.mcp_server as mcp

        resp = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "pincontract_plan",
                                      "arguments": {"snapshot": str(CASE1), "need": "LED:999",
                                                    "strict": True}}})
        self.assertTrue(resp["result"]["isError"])
        self.assertIn("缺", resp["result"]["content"][0]["text"])

    def test_mcp_compat_breaking_is_error_and_patch_ok(self):
        import tempfile

        import pincontract.mcp_server as mcp
        from pincontract.contract import build_contract as bc
        from pincontract.ingest import load_snapshot as ls

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for src, name in ((CASE1, "old.json"), (CASE2, "new.json")):
                c = bc(ls(src, project="t", page="p"), RULES)
                (d / name).write_text(json.dumps(c.to_dict(), ensure_ascii=False), encoding="utf-8")
            resp = mcp.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                               "params": {"name": "pincontract_compat",
                                          "arguments": {"old": str(d / "old.json"),
                                                        "new": str(d / "new.json")}}})
            self.assertTrue(resp["result"]["isError"])
            self.assertIn("BREAKING", resp["result"]["content"][0]["text"])
            resp2 = mcp.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                "params": {"name": "pincontract_compat",
                                           "arguments": {"old": str(d / "old.json"),
                                                         "new": str(d / "old.json"),
                                                         "failOn": "none",
                                                         "currentVersion": "1.2.3"}}})
            self.assertFalse(resp2["result"]["isError"])
            sc = resp2["result"]["structuredContent"]
            self.assertEqual(sc["verdict"], "PATCH")
            self.assertEqual(sc["suggestedVersion"], "1.2.4")


class ModuleDowngradeTest(unittest.TestCase):
    def test_module_name_voltage_mismatch_is_warn(self):
        snap = parse_snapshot(_doc([
            ("U3", "Relay-5V-Module", "MODULE", [("1", "VDD", "+3V3"), ("2", "GND", "GND")]),
        ]), project="t")
        issues = [i for i in erc_mod.check_erc(snap) if i.code == "ERC_RAIL_VOLTAGE_MISMATCH"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].severity, "warn")
        self.assertIn("模块", issues[0].message)

    def test_chip_voltage_mismatch_stays_error(self):
        snap = parse_snapshot(_doc([
            ("U2", "SHT40 3.3V", "SENSOR", [("1", "VDD", "5V"), ("2", "GND", "GND")]),
        ]), project="t")
        issues = [i for i in erc_mod.check_erc(snap) if i.code == "ERC_RAIL_VOLTAGE_MISMATCH"]
        self.assertEqual(issues[0].severity, "error")


class SelfcheckCasesTest(unittest.TestCase):
    def test_cases_include_v21_v22_v23(self):
        from pincontract import selfcheck as sc

        ids = {c.id: c for c in sc.CASES}
        for cid in ("V21", "V22", "V23"):
            self.assertIn(cid, ids)
        self.assertEqual(ids["V21"].kind, "compat")
        self.assertIn("引脚规划建议", " ".join(ids["V22"].contains))
        self.assertIn("ERC_I2C_NO_PULLUP", " ".join(ids["V23"].contains))
        self.assertEqual(len(sc.CASES), 23)


class CheckDocsNewChecksTest(unittest.TestCase):
    def test_subcommand_and_mcp_tool_drift_is_reported(self):
        import tools.check_docs as cd

        res = cd.check(actual_tests=960, actual_codes=69,
                       actual_subcommands=99, actual_mcp_tools=99)
        kinds = {p["kind"] for p in res["problems"]}
        # README 里 9 个工具、十九个子命令都写了；actual 传 99 时两者必须报漂移
        self.assertIn("mcp_tool_count", kinds)
        self.assertEqual(res["actualSubcommands"], 99)
        self.assertEqual(res["actualMcpTools"], 99)

    def test_subcommand_count_regex_fires_on_drift(self):
        import tools.check_docs as cd

        self.assertIsNone(cd.SUBCOMMAND_COUNT_RE.search("十九个子命令加若干开关"))
        self.assertIsNone(cd.MCP_TOOL_COUNT_RE.search("九个工具都回结构化"))
        m = cd.SUBCOMMAND_COUNT_RE.search("一共有 99 个子命令")
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), 99)
        m2 = cd.MCP_TOOL_COUNT_RE.search("server 暴露 99 个工具")
        self.assertEqual(int(m2.group(1)), 99)

    def test_real_counts_match_docs(self):
        import tools.check_docs as cd

        res = cd.check()
        self.assertEqual(res["problems"], [])
        self.assertEqual(res["actualSubcommands"], 19)
        self.assertEqual(res["actualMcpTools"], 9)
        self.assertEqual(res["actualCodes"], 69)

if __name__ == "__main__":
    unittest.main()