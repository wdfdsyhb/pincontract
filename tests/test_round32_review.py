# -*- coding: utf-8 -*-
"""round32：外部复审 2026-12-15 六条问题的回归钉。

1. Zephyr 节点命名碰撞丢网络（LED-A 与 LED_A 都规范化成 led_a）；
2. MCP fix apply=true 写回失败（只读文件等）仍返回 isError=false；
3. 反向网表不一致（脚上没网，nets[] 却列了它）被静默吞；
4. verify_compile --pio 的 ESP-IDF 入口与日志截断；
5. MCP 排针只有查询、没有生成与检查；
6. 文档计数与能力口径漂移（由 tools/check_docs.py 单独守）。
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import mcp_server as mcp  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.firmware import render_zephyr_overlay  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.model import IngestError  # noqa: E402

FIX = ROOT / "fixtures"
RULES = RuleSet.load(FIX / "pin-rules.json")
CASE1 = FIX / "case1-esp32s3-clean.json"
CASE2 = FIX / "case2-esp32s3-repin.json"
SNAP3 = ROOT / "demo" / "snapshot-3page-pcb.json"


def _doc(pins, part="ESP32-S3-WROOM-1", footprint="RF_Module:ESP32-S3-WROOM-1"):
    return {"result": {
        "netlistAvailable": True,
        "components": [{
            "designator": "U1", "primitiveId": "p1", "componentType": "IC",
            "name": part, "footprint": footprint,
            "pins": [{"number": n, "name": name, "net": net} for n, (name, net) in pins.items()],
        }],
        "nets": [{"net": net, "pins": ["U1." + n], "degree": 1, "isGlobal": False}
                 for n, (_name, net) in pins.items() if net],
        "floatingPins": [],
    }}


def call_tool(name, **args):
    resp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": args}})
    return resp["result"]


class ZephyrNodeCollisionTest(unittest.TestCase):
    """LED-A 与 LED_A 是两根网络，都要出现在 overlay 里；同一个名字才是同网多脚。"""

    def _overlay(self):
        pins = {"4": ("IO4", "LED-A"), "5": ("IO5", "LED_A"), "6": ("IO6", "SAME"), "7": ("IO7", "SAME")}
        con = build_contract(parse_snapshot(_doc(pins), project="t"), RULES)
        return render_zephyr_overlay(con)

    def test_colliding_names_both_emitted(self):
        out = self._overlay()
        self.assertIn("gpios = <&gpio0 4 GPIO_ACTIVE_HIGH>;", out)
        self.assertIn("gpios = <&gpio0 5 GPIO_ACTIVE_HIGH>;", out)
        self.assertIn("led_a: led_a {", out)
        self.assertIn("led_a_2: led_a_2 {", out)

    def test_only_same_original_net_is_skipped(self):
        out = self._overlay()
        self.assertIn("网络 SAME 出现在多个脚上（6 与 7）", out)
        self.assertNotIn("网络 LED_A 出现在多个脚上", out)


class ReverseNetlistDesyncTest(unittest.TestCase):
    """脚上没有网络、nets[] 却把它列在某个网络名下：和正向不一致一样拒绝。"""

    def test_unbacked_member_raises_desync(self):
        doc = _doc({"4": ("IO4", "LED_CTRL"), "5": ("IO5", None)})
        doc["result"]["nets"].append({"net": "GHOST", "pins": ["U1.5"], "degree": 1, "isGlobal": False})
        with self.assertRaises(IngestError) as cm:
            parse_snapshot(doc, project="t")
        self.assertEqual("NET_PIN_DESYNC", cm.exception.code)
        self.assertIn("U1.5", str(cm.exception))


class McpFixErrorSemanticsTest(unittest.TestCase):
    """只读文件写不进去时，MCP 必须 isError=true，applied 必须是 false。"""

    def _ro_drift_dir(self):
        src = FIX / "firmware" / "esp32s3-drift"
        td = Path(tempfile.mkdtemp())
        target = td / "app_pins.h"
        target.write_bytes((src / "app_pins.h").read_bytes())
        os.chmod(target, stat.S_IREAD)
        self.addCleanup(lambda: os.chmod(target, stat.S_IWRITE))
        return td

    def test_readonly_file_is_error_not_success(self):
        td = self._ro_drift_dir()
        res = call_tool("pincontract_fix", snapshot=str(CASE2), firmware=str(td), apply=True)
        self.assertTrue(res["isError"], "写回 0 处不能返回成功")
        sc = res["structuredContent"]
        self.assertFalse(sc["applied"])
        self.assertEqual(0, sc["result"]["applied"])
        self.assertTrue(sc["result"]["skipped"])
        self.assertTrue(sc["applyErrors"])


class McpHeaderGenerateCheckTest(unittest.TestCase):
    """排针侧也要能生成与检查，不能只有 contract 查询。"""

    def test_gen_header_c(self):
        res = call_tool("pincontract_gen", snapshot=str(SNAP3), mode="header", format="c")
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertEqual("header", sc["mode"])
        self.assertIn("#ifndef BOARD_HEADER_H", sc["content"])
        self.assertEqual(10, sc["summary"]["ports"])

    def test_gen_header_markdown(self):
        res = call_tool("pincontract_gen", snapshot=str(SNAP3), mode="header", format="md")
        self.assertFalse(res["isError"])
        self.assertIn("排针接线契约", res["structuredContent"]["content"])

    def test_gen_header_rejects_zephyr_format(self):
        res = call_tool("pincontract_gen", snapshot=str(SNAP3), mode="header", format="zephyr")
        self.assertTrue(res["isError"])
        self.assertIn("mode=header", res["content"][0]["text"])

    def test_gen_auto_falls_back_to_header(self):
        res = call_tool("pincontract_gen", snapshot=str(SNAP3), format="c")
        self.assertFalse(res["isError"])
        self.assertEqual("header", res["structuredContent"]["mode"])

    def test_check_header_without_firmware(self):
        res = call_tool("pincontract_check", snapshot=str(SNAP3), mode="header")
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        self.assertEqual("header", sc["mode"])
        self.assertEqual(10, sc["summary"]["ports"])
        self.assertEqual(0, sc["summary"]["errors"])

    def test_check_header_bad_port_reports_conflict(self):
        # check 的产物就是冲突清单：参数指名了不存在的排针，报告里要有 HEADER_NOT_FOUND。
        res = call_tool("pincontract_check", snapshot=str(SNAP3), mode="header", ports="ZZ9")
        self.assertFalse(res["isError"])
        sc = res["structuredContent"]
        codes = [c["code"] for c in sc["conflicts"]]
        self.assertIn("HEADER_NOT_FOUND", codes)
        self.assertEqual(1, sc["summary"]["errors"])


class PolarityFactTest(unittest.TestCase):
    """LED 拓扑能推出来的极性是 fact，规则表命中的是 rule，都没有才是猜。"""

    def test_led_with_series_resistor_is_fact(self):
        con = build_contract(parse_snapshot(
            {"result": json.loads(CASE1.read_text(encoding="utf-8"))["result"]}, project="t"), RULES)
        pin = next(p for p in con.to_dict()["controllers"][0]["pins"] if p.get("net") == "LED_CTRL")
        self.assertEqual("GPIO_ACTIVE_HIGH", pin["polarity"])
        self.assertEqual("fact", pin["polarityBasis"])

    def test_rule_only_is_still_rule(self):
        pins = {"4": ("IO4", "RESET"), "5": ("IO5", "LED_STATUS")}
        con = build_contract(parse_snapshot(_doc(pins), project="t"), RULES)
        by_net = {p["net"]: p for p in con.to_dict()["controllers"][0]["pins"]}
        self.assertEqual("rule", by_net["RESET"]["polarityBasis"])
        self.assertEqual("GPIO_ACTIVE_LOW", by_net["RESET"]["polarity"])
        self.assertEqual("rule", by_net["LED_STATUS"]["polarityBasis"])

    def _conflict_doc(self):
        """同一网络上挂两只接法相反的 LED：D1 高有效、D2 低有效，拓扑自相矛盾。"""
        doc = _doc({"4": ("IO4", "LED_BOTH")})
        doc["result"]["components"].extend([
            {"designator": "D1", "primitiveId": "pd1", "componentType": "part",
             "name": "LED_Red", "footprint": "LED_SMD:LED_0603",
             "pins": [{"number": "1", "name": "A", "net": "LED_BOTH"},
                      {"number": "2", "name": "K", "net": "GND"}]},
            {"designator": "D2", "primitiveId": "pd2", "componentType": "part",
             "name": "LED_Green", "footprint": "LED_SMD:LED_0603",
             "pins": [{"number": "1", "name": "A", "net": "3V3"},
                      {"number": "2", "name": "K", "net": "LED_BOTH"}]},
        ])
        doc["result"]["nets"] = [
            {"net": "LED_BOTH", "pins": ["U1.4", "D1.1", "D2.2"], "degree": 3, "isGlobal": False},
            {"net": "GND", "pins": ["D1.2"], "degree": 1, "isGlobal": True},
            {"net": "3V3", "pins": ["D2.1"], "degree": 1, "isGlobal": True},
        ]
        return doc

    def test_opposite_leds_on_same_net_is_not_fact(self):
        """同网双 LED 反向接法：高、低都推得出来，不能拿先遇到的那只当事实。"""
        con = build_contract(parse_snapshot(self._conflict_doc(), project="t"), RULES)
        d = con.to_dict()
        pin = next(p for p in d["controllers"][0]["pins"] if p.get("net") == "LED_BOTH")
        self.assertIsNone(pin["polarity"], "拓扑矛盾时极性留空")
        self.assertEqual("", pin["polarityBasis"])
        self.assertNotIn("fact", [i["code"] for i in d["issues"]])

    def test_opposite_leds_warn_polarity_conflict(self):
        con = build_contract(parse_snapshot(self._conflict_doc(), project="t"), RULES)
        issues = [i for i in con.to_dict()["issues"] if i["code"] == "POLARITY_CONFLICT"]
        self.assertEqual(1, len(issues))
        self.assertEqual("warn", issues[0]["severity"])
        self.assertEqual("LED_BOTH", issues[0]["subject"])
        self.assertIn("需人工确认", issues[0]["message"])
        self.assertIn("拓扑极性冲突", issues[0]["message"])

    def test_opposite_leds_overlay_marks_assumption(self):
        """冲突脚的 overlay 不能冒充事实，也不能冒充规则，只能标成猜的。"""
        over = render_zephyr_overlay(build_contract(
            parse_snapshot(self._conflict_doc(), project="t"), RULES))
        self.assertIn("按网络名猜的", over)
        self.assertIn("led_both", over)

    def test_same_direction_two_leds_still_fact(self):
        """同向的并联 LED（都阳极接脚、都阴极接地）不冲突，仍是 fact。"""
        doc = _doc({"4": ("IO4", "LED_BOTH")})
        for desig in ("D1", "D2"):
            doc["result"]["components"].append({
                "designator": desig, "primitiveId": "p" + desig, "componentType": "part",
                "name": "LED_Red", "footprint": "LED_SMD:LED_0603",
                "pins": [{"number": "1", "name": "A", "net": "LED_BOTH"},
                         {"number": "2", "name": "K", "net": "GND"}]})
        doc["result"]["nets"] = [
            {"net": "LED_BOTH", "pins": ["U1.4", "D1.1", "D2.1"], "degree": 3, "isGlobal": False},
            {"net": "GND", "pins": ["D1.2", "D2.2"], "degree": 2, "isGlobal": True},
        ]
        con = build_contract(parse_snapshot(doc, project="t"), RULES)
        d = con.to_dict()
        pin = next(p for p in d["controllers"][0]["pins"] if p.get("net") == "LED_BOTH")
        self.assertEqual("GPIO_ACTIVE_HIGH", pin["polarity"])
        self.assertEqual("fact", pin["polarityBasis"])
        self.assertNotIn("POLARITY_CONFLICT", [i["code"] for i in d["issues"]])

    def test_led_without_known_other_side_is_not_fact(self):
        doc = _doc({"4": ("IO4", "LED_CTRL")})
        doc["result"]["components"].append({
            "designator": "D1", "primitiveId": "pd1", "componentType": "part",
            "name": "LED_Red", "footprint": "LED_SMD:LED_0603",
            "pins": [{"number": "1", "name": "A", "net": "LED_CTRL"},
                     {"number": "2", "name": "K", "net": "UNKNOWN_NET"}],
        })
        doc["result"]["nets"].append({"net": "UNKNOWN_NET", "pins": ["D1.2"], "degree": 1, "isGlobal": False})
        doc["result"]["nets"][0]["pins"].append("D1.1")
        con = build_contract(parse_snapshot(doc, project="t"), RULES)
        pin = next(p for p in con.to_dict()["controllers"][0]["pins"] if p.get("net") == "LED_CTRL")
        self.assertEqual("rule", pin["polarityBasis"], "阴极去向不知道，不能算事实")


class FamilyCoverageTest(unittest.TestCase):
    """没覆盖的型号要显式降级，不能拿别的家族规则硬套。"""

    def test_stc89_uses_8051_rule_not_msp430(self):
        pins = {"4": ("P1.0", "LED_A"), "5": ("P1.1", "KEY1")}
        doc = _doc(pins, part="STC89C52RC", footprint="DIP-40_STC")
        con = build_contract(parse_snapshot(doc, project="t"), RULES)
        pin = next(p for p in con.to_dict()["controllers"][0]["pins"] if p["name"] == "P1.0")
        self.assertEqual("P1.0", pin["firmwarePin"])
        self.assertEqual("8051-p", pin["firmwareRule"])

    def test_uncovered_mcu_warns_instead_of_guessing(self):
        pins = {"4": ("PD0", "LED_A"), "5": ("PD1", "KEY1"), "6": ("PD2", "KEY2"), "7": ("PD3", "KEY3")}
        doc = _doc(pins, part="GD32F103C8T6", footprint="LQFP-48")
        con = build_contract(parse_snapshot(doc, project="t"), RULES)
        d = con.to_dict()
        codes = [i["code"] for i in d["issues"]]
        self.assertIn("FAMILY_UNCOVERED", codes)
        pin = next(p for p in d["controllers"][0]["pins"] if p["name"] == "PD0")
        self.assertIsNone(pin["firmwarePin"], "不覆盖就留空，不拿别的家族规则套")


class RuleMetadataAndDocsTest(unittest.TestCase):
    """规则表要能说清自己从哪来；文档口径由 check_docs 守。"""

    def test_builtin_rules_have_metadata(self):
        data = json.loads((FIX / "pin-rules.json").read_text(encoding="utf-8"))
        for group in ("familyRules", "reservedPins", "directionHints", "polarityHints"):
            for rule in data[group]:
                for key in ("source", "version", "appliesTo"):
                    self.assertIn(key, rule, "{} 的 {} 缺少 {}".format(rule.get("id"), group, key))

    def test_rules_check_reports_missing_source_as_warning(self):
        from pincontract.rules import check as rules_check

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rules.json"
            p.write_text(json.dumps({"familyRules": [{
                "id": "custom-x", "match": {"pinName": "^IO(\\d+)$"}, "gpio": "$1",
            }]}), encoding="utf-8")
            report = rules_check(p)
            self.assertEqual([], report.errors)
            msgs = [i.message for i in report.issues if i.level == "warn"]
            self.assertTrue(any("source" in m for m in msgs))
            self.assertTrue(any("appliesTo" in m for m in msgs))


class VerifyCompileHelpersTest(unittest.TestCase):
    """工具自身的修复：ESP-IDF 入口、日志头尾、跨盘路径。"""

    def test_pio_main_uses_app_main(self):
        from tools.verify_compile import _pio_main_c

        text = _pio_main_c(['-DBOARD_U1_PIN04=\"LIGHT_AO\"', "-DBOARD_U1_PIN05=5"])
        self.assertIn("void app_main(void)", text)
        self.assertNotIn("int main(void)", text)
        self.assertIn("const char BOARD_U1_PIN04_s[]", text)
        self.assertIn("int BOARD_U1_PIN05_n", text)

    def test_clip_log_keeps_head_and_tail(self):
        from tools.verify_compile import _clip_log

        log = "HEAD-ROOT-CAUSE\n" + ("x" * 20000) + "\nTAIL-END"
        clipped = _clip_log(log)
        self.assertIn("HEAD-ROOT-CAUSE", clipped)
        self.assertIn("TAIL-END", clipped)
        self.assertIn("省略", clipped)

    def test_drive_of(self):
        from tools.verify_compile import _drive_of

        if os.name == "nt":
            self.assertEqual("c:", _drive_of(Path("C:/Windows")))
        else:
            self.assertEqual("", _drive_of(Path("/tmp")))


if __name__ == "__main__":
    unittest.main()
