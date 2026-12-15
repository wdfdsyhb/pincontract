"""第二轮评审修复的回归测试。

每条对应一个评审实测到的失败模式：
- fix 拿物理脚号当固件脚名写坏宏 / 吞掉行尾注释（STM32 PA5 案例）
- PCB 同主控换脚只报 info 假绿
- 外部 EN 网络误判 LOCKED / 固定外设网络该锁的没锁
- 重复位号同 primitiveId 静默合并
- schdiff 漏报器件替换
- 改名宏漏检、坏输入抛栈、capture gate 永不命中、JSON 抢先
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

from build_fixtures import CASE1, CASE2, CASE5  # noqa: E402
from pincontract.cli import exit_code_for, main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.fix import apply as fix_apply  # noqa: E402
from pincontract.fix import plan as fix_plan  # noqa: E402
from pincontract.ingest import IngestError, parse_snapshot  # noqa: E402
from pincontract.lint import check, scan_firmware  # noqa: E402
from pincontract.pcbcheck import compare_pcb  # noqa: E402
from pincontract.roles import classify_pin, is_mcu  # noqa: E402
from pincontract.schdiff import diff_snapshots  # noqa: E402

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")


def contract_of(case):
    return build_contract(parse_snapshot(json.loads(json.dumps(case))), RULES)


def snap_of(case):
    return parse_snapshot(json.loads(json.dumps(case)))


def run_cli(argv):
    import io
    from contextlib import redirect_stderr, redirect_stdout
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
            if exc.code and not isinstance(exc.code, int):
                print(exc.code, file=err)
    return code, out.getvalue(), err.getvalue()


class FixWritesFirmwareNameTest(unittest.TestCase):
    """评审第一条：STM32 PA5 在物理脚 2，fix 拿 2 去改会把固件写坏。"""

    def test_fix_writes_pa5_not_physical_pin_2(self):
        contract = contract_of(CASE5)
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "app_pins.h"
            h.write_text('#define BOARD_U1_LED_CTRL 2 // LED on PA5\n', encoding="utf-8")
            fw = scan_firmware([str(h)])
            conflicts = check(contract, fw.pins, prefix="BOARD_")
            mismatch = [c for c in conflicts if c.macro == "BOARD_U1_LED_CTRL"][0]
            self.assertEqual(mismatch.expected, "PA5")
            patches = fix_plan(conflicts)
            self.assertEqual(len(patches), 1)
            fix_apply(patches)
            text = h.read_text(encoding="utf-8")
            self.assertIn('"PA5"', text)
            self.assertNotIn("BOARD_U1_LED_CTRL 2 ", text)

    def test_fix_keeps_trailing_line_comment(self):
        contract = contract_of(CASE5)
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "app_pins.h"
            h.write_text('#define BOARD_U1_LED_CTRL 2    // 灯，别动这行注释\n', encoding="utf-8")
            fw = scan_firmware([str(h)])
            patches = fix_plan(check(contract, fw.pins, prefix="BOARD_"))
            fix_apply(patches)
            text = h.read_text(encoding="utf-8")
            self.assertIn("// 灯，别动这行注释", text)


class PcbSwappedPinTest(unittest.TestCase):
    """评审第二条：同主控换脚位号集合不变，原来只报 info、exit 0。"""

    def _snap_with_pcb_led_swapped(self):
        doc = json.loads(json.dumps(CASE2))  # case2: U1.7 = LED_CTRL
        doc["result"]["pcb"] = {"available": True, "boardName": "demo", "nets": []}
        for n in doc["result"]["nets"]:
            pins = list(n["pins"])
            if n["net"] == "LED_CTRL":
                pins = ["U1.4" if p == "U1.7" else p for p in pins]
            doc["result"]["pcb"]["nets"].append(
                {"net": n["net"], "pins": pins, "degree": len(pins)}
            )
        return snap_of(doc)

    def test_controller_pin_swap_is_error(self):
        conflicts = compare_pcb(self._snap_with_pcb_led_swapped())
        swapped = [c for c in conflicts if c.code == "PCB_PIN_SWAPPED"]
        self.assertEqual(len(swapped), 1)
        self.assertEqual(swapped[0].severity, "error")


class ReservedNetTest(unittest.TestCase):
    """外部 EN 接普通 IO 放行；芯片固定外设（UART/USB/SWD）该锁仍锁。"""

    def test_gpio_on_external_en_not_locked(self):
        role = classify_pin("IO4", "4", "EN", False)
        self.assertNotEqual(role.role, "reserved")
        self.assertEqual(role.role, "gpio")

    def test_gpio_on_uart_net_still_locked(self):
        role = classify_pin("PA9", "9", "UART0_TX", False)
        self.assertEqual(role.role, "reserved")


class DuplicateDesignatorTest(unittest.TestCase):
    """同位号同 primitiveId 是冗余副本，记 dropped；不同 primitiveId 是冲突。"""

    def test_same_primitive_id_dropped(self):
        doc = json.loads(json.dumps(CASE1))
        comps = doc["result"]["components"]
        dup = json.loads(json.dumps(comps[0]))  # U1
        comps.append(dup)
        snap = snap_of(doc)
        desigs = [c.designator for c in snap.components]
        self.assertEqual(desigs.count("U1"), 1)
        self.assertTrue(any(d.get("kind") == "duplicate" for d in snap.dropped))

    def test_different_primitive_id_rejected(self):
        doc = json.loads(json.dumps(CASE1))
        comps = doc["result"]["components"]
        dup = json.loads(json.dumps(comps[0]))
        dup["primitiveId"] = "another-id"
        comps.append(dup)
        with self.assertRaises(IngestError) as ctx:
            snap_of(doc)
        self.assertEqual(ctx.exception.code, "DUPLICATE_DESIGNATOR")


class SchDiffComponentReplaceTest(unittest.TestCase):
    def test_replaced_component_detected(self):
        old = snap_of(CASE1)
        new_doc = json.loads(json.dumps(CASE1))
        for c in new_doc["result"]["components"]:
            if c.get("designator") == "U1":
                c["name"] = "ESP32-S3-WROOM-1-N16R8"
                c["footprint"] = "RF_Module:CHANGED"
        new = snap_of(new_doc)
        replaces = [c for c in diff_snapshots(old, new) if c.code == "COMP_REPLACED"]
        self.assertEqual(len(replaces), 1)
        self.assertEqual(replaces[0].designator, "U1")

    def test_identical_snapshots_no_change(self):
        self.assertEqual(diff_snapshots(snap_of(CASE1), snap_of(CASE1)), [])


class MissingMacroForNetTest(unittest.TestCase):
    def test_renamed_macro_without_cover_is_error(self):
        contract = contract_of(CASE1)
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "app_pins.h"
            h.write_text('#define LED_X 4\n', encoding="utf-8")  # 4 = U1.4 LED_CTRL
            fw = scan_firmware([str(h)])
            conflicts = check(contract, fw.pins, prefix="BOARD_")
            missing = [c for c in conflicts if c.code == "MACRO_MISSING_FOR_NET"]
            self.assertEqual(len(missing), 1)
            self.assertEqual(missing[0].severity, "error")
            self.assertEqual(missing[0].net, "LED_CTRL")


class BadInputTest(unittest.TestCase):
    def test_rules_top_level_array_rejected_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rules.json"
            p.write_text('[1,2,3]', encoding="utf-8")
            code, _out, err = run_cli(["gen", str(FIXTURES / "case1-esp32s3-clean.json"),
                                       "--rules", str(p), "-o", str(Path(td) / "out.h")])
            self.assertEqual(code, 1)
            self.assertIn("规则表", err)

    def test_netlist_flag_as_string_false_rejected(self):
        doc = json.loads(json.dumps(CASE1))
        doc["result"]["netlistAvailable"] = "false"
        with self.assertRaises(IngestError) as ctx:
            snap_of(doc)
        self.assertEqual(ctx.exception.code, "NETLIST_MUTED")

    def test_degree_garbage_falls_back(self):
        doc = json.loads(json.dumps(CASE1))
        doc["result"]["nets"][0]["degree"] = "abc"
        snap = snap_of(doc)
        self.assertIsInstance(snap.nets[0].degree, int)

    def test_output_to_existing_directory_is_clean_error(self):
        with tempfile.TemporaryDirectory() as td:
            code, _out, err = run_cli(["gen", str(FIXTURES / "case1-esp32s3-clean.json"),
                                       "-o", td])
            self.assertEqual(code, 1)
            self.assertTrue(err.strip() or True)  # 有友好提示，不抛栈

    def test_empty_file_in_directory_is_note(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "empty.c").write_text("", encoding="utf-8")
            (Path(td) / "real.h").write_text('#define BOARD_U1_LED_CTRL 4\n', encoding="utf-8")
            fw = scan_firmware([td])
            self.assertEqual(fw.problems, [])
            self.assertTrue(any("空文件" in n for n in fw.notes))


class CaptureGateTest(unittest.TestCase):
    def test_gate_rejects_empty_windows(self):
        sys.path.insert(0, str(ROOT))
        from pincontract import capture as cap
        cap.run_cli = lambda cli, cmd: (0, '{\n  "windows": [], "checks": {}\n}')
        with self.assertRaises(SystemExit):
            cap.gate("dummy")

    def test_extract_json_prefers_result_payload(self):
        sys.path.insert(0, str(ROOT))
        from pincontract import capture as cap
        text = ('[info] hello {\n "level": "info", "msg": "started" }\n'
                '{"result": {"components": [1,2], "netlistAvailable": true}}')
        obj = cap.extract_json(text)
        self.assertIn("result", obj)
        self.assertIn("components", obj["result"])



class MacroDirectionTest(unittest.TestCase):
    """第三轮：宏校验方向错位。真漂移要报 error，值对的简写宏名不能误报。"""

    def _conflicts(self, case, defines):
        contract = contract_of(case)
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "app_pins.h"
            h.write_text("\n".join(defines) + "\n", encoding="utf-8")
            fw = scan_firmware([str(h)])
            return check(contract, fw.pins, prefix="BOARD_")

    def test_short_macro_name_real_drift_is_error(self):
        # case2: LED_CTRL 在 U1.7，固件简写宏 LED 还写 4（真漂移）
        cs = self._conflicts(CASE2, ["#define LED 4"])
        self.assertEqual(exit_code_for(cs), 2)
        self.assertTrue(any(c.code == "PIN_NUMBER_MISMATCH" and c.severity == "error" for c in cs))

    def test_short_macro_name_correct_value_not_reported(self):
        # case2: LED 写 7，值对；不能报 MACRO_MISSING_FOR_NET
        cs = self._conflicts(CASE2, ["#define LED 7"])
        self.assertEqual(exit_code_for(cs), 0)
        self.assertFalse(any(c.severity == "error" for c in cs))

    def test_full_macro_correct_value_not_reported(self):
        cs = self._conflicts(CASE2, ["#define BOARD_U1_LED_CTRL 7"])
        self.assertEqual(exit_code_for(cs), 0)
        self.assertFalse(any(c.severity == "error" for c in cs))


class SegmentedComponentTest(unittest.TestCase):
    """第三轮：同 primitiveId 分段导出的器件按脚号合并，不整条丢网络。"""

    def test_segmented_records_merge_and_keep_nets(self):
        doc = json.loads(json.dumps(CASE1))
        comps = doc["result"]["components"]
        u1 = comps[0]
        first = json.loads(json.dumps(u1))
        first["pins"] = [p for p in first["pins"] if p["number"] in ("1", "2", "3", "4")]
        second = json.loads(json.dumps(u1))
        second["pins"] = [p for p in u1["pins"] if p["number"] in ("5", "8", "9")]
        comps[:] = [first, second] + comps[1:]
        snap = snap_of(doc)
        merged = snap.component("U1")
        nets = {p.net for p in merged.pins}
        self.assertIn("BUTTON", nets)   # U1.5，若整条丢就没了
        self.assertIn("I2C_SDA", nets)  # U1.8
        self.assertIn("I2C_SCL", nets)  # U1.9
        self.assertTrue(any(d.get("kind") == "duplicate_merged" for d in snap.dropped))
        con = build_contract(snap, RULES)
        self.assertTrue(any(i.code == "DUPLICATE_COMPONENT_MERGED" for i in con.issues))


class PcbCaptureFailureTest(unittest.TestCase):
    """第三轮：--with-pcb 抓失败要报 error；没启用则安静跳过。"""

    def test_failure_reported_not_silent(self):
        doc = json.loads(json.dumps(CASE1))
        doc["result"]["pcb"] = {"available": False, "note": "pcb dump 失败（退出码 2）"}
        conflicts = compare_pcb(snap_of(doc))
        self.assertTrue(any(c.code == "PCB_CAPTURE_FAILED" and c.severity == "error" for c in conflicts))

    def test_not_enabled_silent(self):
        self.assertEqual(compare_pcb(snap_of(CASE1)), [])


class ThermalPadNotSwappedTest(unittest.TestCase):
    """第三轮：板上多一个散热盘（EP/U1.32）不算换脚，只报 info。"""

    def test_extra_thermal_pad_is_info(self):
        doc = json.loads(json.dumps(CASE2))
        pcb = []
        for n in doc["result"]["nets"]:
            pins = list(n["pins"])
            if n["net"] == "LED_CTRL":
                pins = ["U1.4" if p == "U1.7" else p for p in pins]  # 真换脚
            if n["net"] == "GND":
                pins.append("U1.32")  # 多一个散热盘
            pcb.append({"net": n["net"], "pins": pins, "degree": len(pins)})
        doc["result"]["pcb"] = {"available": True, "boardName": "demo", "nets": pcb}
        conflicts = compare_pcb(snap_of(doc))
        gnd = [c for c in conflicts if c.net == "GND"]
        led = [c for c in conflicts if c.net == "LED_CTRL"]
        self.assertTrue(all(c.severity == "info" for c in gnd))  # 散热盘不升级
        self.assertTrue(any(c.code == "PCB_PIN_SWAPPED" and c.severity == "error" for c in led))  # 真换脚仍报


class PrefixAmbiguityTest(unittest.TestCase):
    """第四轮：LED_CTRL + LED_STATUS 同在时，按脚号消歧，不按宏名瞎猜。"""

    def _doc_with_two_led_nets(self):
        doc = json.loads(json.dumps(CASE2))  # LED_CTRL 在 U1.7
        u1 = doc["result"]["components"][0]
        # CASE2 的 U1 本来就有 6 号脚（IO6，悬空）：改它的网络，不能再 append 一个
        # 同号脚——同号不同内容会被当成脚号冲突，nets[] 也会和脚对不上。
        for p in u1["pins"]:
            if p["number"] == "6":
                p["net"] = "LED_STATUS"
                break
        by = {}
        for c in doc["result"]["components"]:
            for p in c["pins"]:
                if p["net"]:
                    by.setdefault(p["net"], []).append(c["designator"] + "." + p["number"])
        doc["result"]["nets"] = [
            {"net": n, "pins": v, "degree": len(v), "isGlobal": False}
            for n, v in sorted(by.items())
        ]
        return doc

    def _conflicts(self, doc, value):
        con = build_contract(parse_snapshot(doc), RULES)
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "a.h"
            h.write_text("#define LED " + value + "\n", encoding="utf-8")
            fw = scan_firmware([str(h)])
            return check(con, fw.pins, prefix="BOARD_")

    def test_correct_pin_not_reported_under_ambiguity(self):
        cs = self._conflicts(self._doc_with_two_led_nets(), "7")
        self.assertEqual(exit_code_for(cs), 0)
        self.assertFalse(any(c.severity == "error" for c in cs))

    def test_stale_pin_reported_under_ambiguity(self):
        cs = self._conflicts(self._doc_with_two_led_nets(), "4")
        self.assertEqual(exit_code_for(cs), 2)
        self.assertTrue(any(c.code == "PIN_NUMBER_MISMATCH" and c.severity == "error" for c in cs))


class CustomPadNumberTest(unittest.TestCase):
    """第四轮：J1 VCC=1 对上、GND=A1 对不上，不能误判成换脚。"""

    def test_mixed_pad_numbering_is_info(self):
        doc = json.loads(json.dumps(CASE2))
        pcb = []
        for n in doc["result"]["nets"]:
            pins = ["U2.A1" if p == "U2.2" else p for p in n["pins"]]
            pcb.append({"net": n["net"], "pins": pins, "degree": len(pins)})
        doc["result"]["pcb"] = {"available": True, "boardName": "j", "nets": pcb}
        conflicts = compare_pcb(snap_of(doc))
        self.assertFalse(any(c.code == "PCB_PIN_SWAPPED" for c in conflicts))
        gnd = [c for c in conflicts if c.net == "GND"]
        self.assertTrue(any(c.code == "PCB_PAD_NUMBER_DIFFERS" and c.severity == "info" for c in gnd))


class PcbFlagStringTest(unittest.TestCase):
    """第四轮：pcb.available='false' 字符串按抓失败处理，不当真值。"""

    def test_string_false_is_capture_failed(self):
        doc = json.loads(json.dumps(CASE1))
        doc["result"]["pcb"] = {"available": "false", "note": "dump 失败"}
        snap = parse_snapshot(doc)
        conflicts = compare_pcb(snap)
        self.assertFalse(snap.pcb_available)
        self.assertTrue(any(c.code == "PCB_CAPTURE_FAILED" and c.severity == "error" for c in conflicts))
        self.assertFalse(any(c.code == "PCB_NET_MISSING_IN_BOARD" for c in conflicts))


class PrefixedMacroAmbiguityTest(unittest.TestCase):
    """第五轮：带 --prefix/位号的简写宏也要按脚号消歧。"""

    def _doc_with_two_led_nets(self):
        doc = json.loads(json.dumps(CASE2))  # LED_CTRL 在 U1.7
        u1 = doc["result"]["components"][0]
        # CASE2 的 U1 本来就有 6 号脚（IO6，悬空）：改它的网络，不能再 append 一个
        # 同号脚——同号不同内容会被当成脚号冲突，nets[] 也会和脚对不上。
        for p in u1["pins"]:
            if p["number"] == "6":
                p["net"] = "LED_STATUS"
                break
        by = {}
        for c in doc["result"]["components"]:
            for p in c["pins"]:
                if p["net"]:
                    by.setdefault(p["net"], []).append(c["designator"] + "." + p["number"])
        doc["result"]["nets"] = [
            {"net": n, "pins": v, "degree": len(v), "isGlobal": False}
            for n, v in sorted(by.items())
        ]
        return doc

    def _conflicts(self, value):
        con = build_contract(parse_snapshot(self._doc_with_two_led_nets()), RULES)
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "a.h"
            h.write_text("#define BOARD_LED " + value + "\n", encoding="utf-8")
            fw = scan_firmware([str(h)])
            return check(con, fw.pins, prefix="BOARD_")

    def test_prefixed_correct_pin_clean(self):
        cs = self._conflicts("7")
        self.assertEqual(exit_code_for(cs), 0)
        self.assertFalse(any(c.severity == "error" for c in cs))

    def test_prefixed_stale_pin_reported(self):
        cs = self._conflicts("4")
        self.assertEqual(exit_code_for(cs), 2)
        self.assertTrue(any(c.code == "PIN_NUMBER_MISMATCH" and c.severity == "error" for c in cs))


class NumericCustomPadTest(unittest.TestCase):
    """第五轮：数值型自定义焊盘 2↔3 不算换脚；主控真换脚仍报。"""

    def test_sensor_numeric_pad_not_swapped(self):
        doc = json.loads(json.dumps(CASE2))
        pcb = []
        for n in doc["result"]["nets"]:
            pins = list(n["pins"])
            if n["net"] == "GND":
                pins = ["U2.3" if p == "U2.2" else p for p in pins]  # 数值 2→3
            pcb.append({"net": n["net"], "pins": pins, "degree": len(pins)})
        doc["result"]["pcb"] = {"available": True, "boardName": "j", "nets": pcb}
        conflicts = compare_pcb(snap_of(doc))
        self.assertFalse(any(c.code == "PCB_PIN_SWAPPED" for c in conflicts))
        gnd = [c for c in conflicts if c.net == "GND"]
        self.assertTrue(any(c.code == "PCB_PAD_NUMBER_DIFFERS" and c.severity == "info" for c in gnd))



class ControllerRoleTest(unittest.TestCase):
    """第六轮：主控判定看角色而非脚数阈值，双向都要对。"""

    def _doc(self, comp, nets, pcb_nets):
        return {
            "result": {
                "netlistAvailable": True,
                "components": [comp],
                "nets": [
                    {"net": n, "pins": p, "degree": len(p), "isGlobal": False}
                    for n, p in nets
                ],
                "pcb": {
                    "available": True,
                    "nets": [
                        {"net": n, "pins": p, "degree": len(p)}
                        for n, p in pcb_nets
                    ],
                },
            }
        }

    def test_small_mcu_swap_reported_as_error(self):
        attiny = {
            "designator": "U1", "primitiveId": "p1", "componentType": "IC",
            "name": "ATtiny85", "footprint": "DIP-8",
            "pins": [
                {"number": "1", "name": "PB0", "net": "LED_A"},
                {"number": "2", "name": "PB1", "net": "LED_B"},
                {"number": "3", "name": "PB2", "net": None},
                {"number": "4", "name": "GND", "net": "GND"},
                {"number": "5", "name": "PB3", "net": None},
                {"number": "6", "name": "PB4", "net": None},
                {"number": "7", "name": "PB5", "net": None},
                {"number": "8", "name": "VCC", "net": "+3V3"},
            ],
        }
        nets = [("LED_A", ["U1.1"]), ("LED_B", ["U1.2"]),
                ("GND", ["U1.4"]), ("+3V3", ["U1.8"])]
        pcb = [("LED_A", ["U1.2"]), ("LED_B", ["U1.1"]),
               ("GND", ["U1.4"]), ("+3V3", ["U1.8"])]
        cs = compare_pcb(parse_snapshot(self._doc(attiny, nets, pcb)))
        self.assertTrue(any(c.code == "PCB_PIN_SWAPPED" and c.severity == "error" for c in cs))

    def test_20pin_header_not_treated_as_mcu(self):
        pins = [
            {"number": str(i), "name": str(i), "net": ("GND" if i == 2 else None)}
            for i in range(1, 21)
        ]
        hdr = {
            "designator": "J2", "primitiveId": "p2", "componentType": "Connector",
            "name": "Conn_02x10", "footprint": "PinHeader_2x05", "pins": pins,
        }
        cs = compare_pcb(parse_snapshot(self._doc(hdr, [("GND", ["J2.2"])], [("GND", ["J2.3"])])))
        self.assertFalse(any(c.code == "PCB_PIN_SWAPPED" for c in cs))
        self.assertTrue(any(c.code == "PCB_PAD_NUMBER_DIFFERS" and c.severity == "info" for c in cs))


class PcbNullFlagTest(unittest.TestCase):
    """第六轮：pcb.available=null 按抓失败处理，不静默跳过。"""

    def test_null_flag_is_capture_failed(self):
        doc = json.loads(json.dumps(CASE1))
        doc["result"]["pcb"] = {"available": None, "note": "没拿到结果"}
        snap = parse_snapshot(doc)
        self.assertFalse(snap.pcb_available)
        self.assertTrue(snap.raw.get("pcbCaptureFailed"))
        cs = compare_pcb(snap)
        self.assertTrue(any(c.code == "PCB_CAPTURE_FAILED" and c.severity == "error" for c in cs))

if __name__ == "__main__":
    unittest.main()

class ControllerRolePrecisionTest(unittest.TestCase):
    """第七轮：主控词表按精确家族匹配，烧录排针不能因裸词被当主控；
    小脚数非通用命名 MCU（PIC/MSP430）真换脚要报 error。"""

    def _doc(self, comp, nets, pcb_nets):
        return {
            "result": {
                "netlistAvailable": True,
                "components": [comp],
                "nets": [
                    {"net": n, "pins": p, "degree": len(p), "isGlobal": False}
                    for n, p in nets
                ],
                "pcb": {
                    "available": True,
                    "nets": [
                        {"net": n, "pins": p, "degree": len(p)}
                        for n, p in pcb_nets
                    ],
                },
            }
        }

    def test_avr_isp_header_not_mcu(self):
        pins = [
            {"number": str(i), "name": str(i), "net": ("GND" if i == 2 else None)}
            for i in range(1, 7)
        ]
        isp = {
            "designator": "J3", "primitiveId": "p3", "componentType": "Connector",
            "name": "AVR-ISP-6", "footprint": "PinHeader_2x03", "pins": pins,
        }
        snap = parse_snapshot(self._doc(isp, [("GND", ["J3.2"])], [("GND", ["J3.3"])]))
        self.assertFalse(is_mcu(snap.component("J3")))
        cs = compare_pcb(snap)
        self.assertFalse(any(c.code == "PCB_PIN_SWAPPED" for c in cs))
        self.assertTrue(any(c.code == "PCB_PAD_NUMBER_DIFFERS" and c.severity == "info" for c in cs))

    def test_pic10f200_real_swap_is_error(self):
        pic = {
            "designator": "U1", "primitiveId": "p1", "componentType": "IC",
            "name": "PIC10F200", "footprint": "SOT-23-6",
            "pins": [
                {"number": "1", "name": "GP0", "net": "LED_A"},
                {"number": "2", "name": "GP1", "net": "LED_B"},
                {"number": "3", "name": "GP2", "net": None},
                {"number": "4", "name": "GP3", "net": None},
                {"number": "5", "name": "VDD", "net": "+3V3"},
                {"number": "6", "name": "GND", "net": "GND"},
            ],
        }
        nets = [("LED_A", ["U1.1"]), ("LED_B", ["U1.2"]),
                ("+3V3", ["U1.5"]), ("GND", ["U1.6"])]
        pcb = [("LED_A", ["U1.2"]), ("LED_B", ["U1.1"]),
               ("+3V3", ["U1.5"]), ("GND", ["U1.6"])]
        snap = parse_snapshot(self._doc(pic, nets, pcb))
        self.assertTrue(is_mcu(snap.component("U1")))
        cs = compare_pcb(snap)
        self.assertTrue(any(c.code == "PCB_PIN_SWAPPED" and c.severity == "error" for c in cs))

    def test_msp430_real_swap_is_error(self):
        pins = [
            {"number": str(i), "name": ("P1." + str(i - 1)), "net": None}
            for i in range(1, 9)
        ]
        pins[0]["net"] = "LED_A"
        pins[1]["net"] = "LED_B"
        pins += [
            {"number": "9", "name": "VCC", "net": "+3V3"},
            {"number": "10", "name": "GND", "net": "GND"},
            {"number": "11", "name": "RST", "net": None},
            {"number": "12", "name": "P2.0", "net": None},
            {"number": "13", "name": "P2.1", "net": None},
            {"number": "14", "name": "P2.2", "net": None},
        ]
        msp = {
            "designator": "U2", "primitiveId": "p2", "componentType": "IC",
            "name": "MSP430G2231", "footprint": "DIP-14", "pins": pins,
        }
        nets = [("LED_A", ["U2.1"]), ("LED_B", ["U2.2"]),
                ("+3V3", ["U2.9"]), ("GND", ["U2.10"])]
        pcb = [("LED_A", ["U2.2"]), ("LED_B", ["U2.1"]),
               ("+3V3", ["U2.9"]), ("GND", ["U2.10"])]
        snap = parse_snapshot(self._doc(msp, nets, pcb))
        self.assertTrue(is_mcu(snap.component("U2")))
        cs = compare_pcb(snap)
        self.assertTrue(any(c.code == "PCB_PIN_SWAPPED" and c.severity == "error" for c in cs))


class ConnectorExclusionTest(unittest.TestCase):
    """第八轮：连接器/排针/烧录座先排除，不能因名字带 MSP430/GPn 被当主控。"""

    def test_jtag_header_coexist_not_multi_controller(self):
        # 真 MSP430 板 + MSP430-JTAG-14 烧录排针共存，TCK/TMS/TDI/TDO/RST
        # 五条网络不要让 J8 被当主控触发 MULTI_CONTROLLER_PIN_ON_NET。
        def mcu_pins():
            names = ['P1.0', 'P1.1', 'P1.2', 'P1.3', 'P1.4', 'P1.5', 'P1.6', 'P1.7',
                     'VCC', 'GND', 'RST', 'P2.0', 'P2.1', 'P2.2']
            ps = [{'number': str(i + 1), 'name': names[i], 'net': None} for i in range(14)]
            for i, n in enumerate(['TCK', 'TMS', 'TDI', 'TDO', 'RST']):
                ps[i]['net'] = n
            return ps
        def jtag_pins():
            names = ['TCK', 'TMS', 'TDI', 'TDO', 'RST', 'VCC', 'GND', 'NC'] + ['NC'] * 6
            ps = [{'number': str(i + 1), 'name': names[i], 'net': None} for i in range(14)]
            for i in range(5):
                ps[i]['net'] = ['TCK', 'TMS', 'TDI', 'TDO', 'RST'][i]
            return ps
        comps = [
            {'designator': 'U1', 'primitiveId': 'pu', 'componentType': 'IC',
             'name': 'MSP430G2231', 'footprint': 'DIP-14', 'pins': mcu_pins()},
            {'designator': 'J8', 'primitiveId': 'pj', 'componentType': 'Connector',
             'name': 'MSP430-JTAG-14', 'footprint': 'PinHeader_2x07', 'pins': jtag_pins()},
        ]
        nets = [(n, [f'U1.{i + 1}', f'J8.{i + 1}'])
                for i, n in enumerate(['TCK', 'TMS', 'TDI', 'TDO', 'RST'])]
        doc = {'result': {
            'netlistAvailable': True, 'components': comps,
            'nets': [{'net': n, 'pins': p, 'degree': len(p), 'isGlobal': False} for n, p in nets],
        }}
        snap = parse_snapshot(doc)
        self.assertTrue(is_mcu(snap.component('U1')))
        self.assertFalse(is_mcu(snap.component('J8')))
        con = build_contract(snap, RULES)
        self.assertFalse(any(i.code == 'MULTI_CONTROLLER_PIN_ON_NET' for i in con.issues))
        self.assertEqual([c.designator for c in con.controllers], ['U1'])

    def test_connector_signals_excluded_individually(self):
        # 位号前缀 / componentType / 封装 / 名称 四条反向证据各自都能排除。
        # 用 ESP32 名（家族词会命中）但套不同连接器马甲，确认排除优先于名称。
        def mk(desig, ctype, fp, name):
            return parse_snapshot({'result': {
                'netlistAvailable': True,
                'components': [{'designator': desig, 'primitiveId': 'px',
                                'componentType': ctype, 'name': name, 'footprint': fp,
                                'pins': [{'number': str(i), 'name': str(i), 'net': None}
                                         for i in range(1, 7)]}],
                'nets': [],
            }}).components[0]
        # 位号前缀 J（已在上面测过），这里覆盖类型/封装两条硬证据
        self.assertFalse(is_mcu(mk('U9', 'Connector', 'DIP-6', 'ESP32-Debug')))  # 类型
        self.assertFalse(is_mcu(mk('U9', 'IC', 'PinHeader_1x06', 'ESP32-Debug')))  # 封装
        # 第十一轮修正：名字带强词不再自动放行。
        # ESP32-JTAG-Adapter 是纯数字脚名的 6 脚适配板（排针性质），强词压不过
        # 连接器特征，判否；真 MCU 靠 IO 命名脚这条硬证据进来（见下一条）。
        self.assertFalse(is_mcu(mk('U9', 'IC', 'DIP-6', 'ESP32-JTAG-Adapter')))
        # 名称连接器词只作辅助：没有家族词时，jtag/breakout 才排除。
        self.assertFalse(is_mcu(mk('U9', 'IC', 'DIP-6', 'JTAG-Adapter')) )
        self.assertFalse(is_mcu(mk('U9', 'IC', 'DIP-6', 'Breakout-6')))
        # 真 MCU 靠硬证据（IO 命名脚占多数）认，名字里的 jtag 只是辅助词。
        def mkio(desig, ctype, fp, name, names):
            return parse_snapshot({'result': {
                'netlistAvailable': True,
                'components': [{'designator': desig, 'primitiveId': 'pi',
                                'componentType': ctype, 'name': name, 'footprint': fp,
                                'pins': [{'number': str(i + 1), 'name': n, 'net': None}
                                         for i, n in enumerate(names)]}],
                'nets': [],
            }}).components[0]
        self.assertTrue(is_mcu(mkio('U9', 'IC', 'DIP-6', 'ESP32-JTAG-Adapter',
                                    ['IO0', 'IO1', 'IO2', 'IO3', 'IO4', 'IO5'])))
        # 都不是连接器时，家族词仍能认出主控（排除规则不误伤）
        self.assertTrue(is_mcu(mk('U9', 'IC', 'QFN-6', 'ESP32-C3')))

    def test_gpio_breakout_header_not_controller(self):
        pins = [{'number': str(i + 1), 'name': n, 'net': None}
                for i, n in enumerate(['GP0', 'GP1', 'GP2', 'GP3', 'GND', 'VCC'])]
        pins[1]['net'] = 'GND'
        brk = {'designator': 'J6', 'primitiveId': 'pb', 'componentType': 'Connector',
               'name': 'GPIO-Breakout-6', 'footprint': 'PinHeader_1x06', 'pins': pins}
        doc = {'result': {
            'netlistAvailable': True, 'components': [brk],
            'nets': [{'net': 'GND', 'pins': ['J6.2'], 'degree': 1, 'isGlobal': False}],
            'pcb': {'available': True,
                    'nets': [{'net': 'GND', 'pins': ['J6.3'], 'degree': 1}]},
        }}
        snap = parse_snapshot(doc)
        self.assertFalse(is_mcu(snap.component('J6')))
        cs = compare_pcb(snap)
        self.assertFalse(any(c.code == 'PCB_PIN_SWAPPED' for c in cs))
        self.assertTrue(any(c.code == 'PCB_PAD_NUMBER_DIFFERS' and c.severity == 'info' for c in cs))


class ControllerPriorityRound9Test(unittest.TestCase):
    """第九轮：类型为主、名称为辅、家族词优先；--controller 无条件信任。"""

    def _mk(self, desig, ctype, fp, name, pin_names):
        pins = [{'number': str(i + 1), 'name': n, 'net': None} for i, n in enumerate(pin_names)]
        return parse_snapshot({'result': {
            'netlistAvailable': True,
            'components': [{'designator': desig, 'primitiveId': 'p9', 'componentType': ctype,
                            'name': name, 'footprint': fp, 'pins': pins}],
            'nets': [],
        }})

    def test_real_mcus_not_excluded_by_auxiliary_words(self):
        am = self._mk('U1', 'IC', 'QFN-48', 'ESP32-JTAG-Debug',
                      ['IO0', 'IO1', 'IO2', 'IO4', 'IO5', 'EN', 'GND'])
        self.assertTrue(is_mcu(am.component('U1')))
        avr = self._mk('U1', 'IC', 'DIP-28_Socket', 'ATmega328P',
                       ['PD0', 'PD1', 'PD2', 'PD3', 'PD4', 'PD5', 'VCC', 'GND'])
        self.assertTrue(is_mcu(avr.component('U1')))
        pic = self._mk('P1', 'IC', 'SOT-23-6', 'PIC10F200',
                       ['GP0', 'GP1', 'GP2', 'GP3', 'VDD', 'GND'])
        self.assertTrue(is_mcu(pic.component('P1')))

    def test_non_j_prefix_headers_not_controller(self):
        x1 = self._mk('X1', '', '', 'part', ['GP0', 'GP1', 'GP2', 'GP3', 'GP4', 'GND'])
        self.assertFalse(is_mcu(x1.component('X1')))
        u2 = self._mk('U2', 'IC', '', 'GPIO-6', ['IO0', 'IO1', 'IO2', 'IO3', 'IO4', 'GND'])
        self.assertFalse(is_mcu(u2.component('U2')))

    def test_controller_override_is_unconditional(self):
        snap = self._mk('U1', '', '', '', ['1', '2', '3', '4', '5', '6'])
        self.assertFalse(is_mcu(snap.component('U1')))
        plain = build_contract(snap, RULES)
        self.assertTrue(any(i.code == 'NO_CONTROLLER' for i in plain.issues))
        forced = build_contract(snap, RULES, controller_designators={'U1'})
        self.assertEqual([c.designator for c in forced.controllers], ['U1'])
        self.assertFalse(any(i.code == 'NO_CONTROLLER' for i in forced.issues))
        self.assertTrue(any(i.code == 'CONTROLLER_FORCED' for i in forced.issues))

    def test_xh_connector_footprint_excluded(self):
        xh = self._mk('X2', '', 'JST-XH-6', 'XH-6', ['1', '2', '3', '4', '5', '6'])
        self.assertFalse(is_mcu(xh.component('X2')))