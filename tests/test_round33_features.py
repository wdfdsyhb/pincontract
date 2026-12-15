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


if __name__ == "__main__":
    unittest.main()
