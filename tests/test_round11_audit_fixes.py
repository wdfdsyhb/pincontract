"""审计回归（必修 Bug 1-5）：逐条钉死，防止复发。

1. merge_pages 把字符串 "false"/"0"/缺字段的静音页当可用页合并（假绿）
2. 多页同名器件只保留一份记录丢脚、不同 primitiveId 静默二选一
3. --write-baseline A + --baseline B（B 不存在）把刚写的基线当场吞掉
4. 经典 ESP32 / C3 的 IO19/IO20 被宽家族 espressif 规则误锁成 S3 USB
5. 同一主控的回环被 check 报成多主控抢线 error，和契约侧 warn 自相矛盾
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import capture  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import FirmwarePin, check  # noqa: E402
from pincontract.model import Component, IngestError  # noqa: E402

FIX = ROOT / "fixtures"
RULES = RuleSet.load(FIX / "pin-rules.json")
BUILTIN_RULES = RuleSet.load(ROOT / "pincontract" / "data" / "pin-rules.json")
CASE2 = str(FIX / "case2-esp32s3-repin.json")
DRIFT = str(FIX / "firmware" / "esp32s3-drift")


def _page(comps, nets, floating=None, netlist=True):
    return {
        "componentCount": len(comps),
        "components": comps,
        "nets": [{"net": n, "pins": p, "degree": len(p)} for n, p in nets],
        "floatingPins": floating or [],
        "netlistAvailable": netlist,
    }


def _quiet(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _part(name):
    return Component(
        designator="U1", primitive_id="p", component_type="IC",
        name=name, unique_id="", footprint="", supplier_id="", x=None, y=None, pins=[],
    )


class MergeMutedFlagTest(unittest.TestCase):
    """Bug 1：静音页的 netlistAvailable 可能是字符串或缺失，合并不能放行。"""

    def test_string_false_propagates_and_ingest_rejects(self):
        ok = _page([{"designator": "U1", "primitiveId": "p", "pins": []}], [("A", ["U1.1"])])
        muted = _page([{"designator": "U2", "primitiveId": "q", "pins": []}], [], netlist="false")
        merged = capture.merge_pages([ok, muted])
        self.assertFalse(merged["netlistAvailable"])
        self.assertIn("netlistError", merged)
        with self.assertRaises(IngestError) as ctx:
            parse_snapshot(merged)
        self.assertEqual(ctx.exception.code, "NETLIST_MUTED")

    def test_string_zero_propagates(self):
        merged = capture.merge_pages([_page([], []), _page([], [], netlist="0")])
        self.assertFalse(merged["netlistAvailable"])
        self.assertIn("netlistError", merged)

    def test_missing_flag_propagates(self):
        body = _page([], [])
        body.pop("netlistAvailable")
        merged = capture.merge_pages([_page([], []), body])
        self.assertFalse(merged["netlistAvailable"])
        self.assertIn("缺 netlistAvailable", merged["netlistError"])

    def test_invalid_flag_propagates(self):
        merged = capture.merge_pages([_page([], [], netlist="maybe")])
        self.assertFalse(merged["netlistAvailable"])
        self.assertIn("既不是布尔", merged["netlistError"])

    def test_boolean_false_still_rejected_by_ingest(self):
        merged = capture.merge_pages([_page([], [], netlist=False)])
        self.assertFalse(merged["netlistAvailable"])
        with self.assertRaises(IngestError) as ctx:
            parse_snapshot(merged)
        self.assertEqual(ctx.exception.code, "NETLIST_MUTED")


class MergeComponentUnionTest(unittest.TestCase):
    """Bug 2：同名器件跨页按脚号并集，不同 primitiveId 拒绝。"""

    def test_pin_union_across_pages_same_primitive(self):
        p1 = _page([{"designator": "U1", "primitiveId": "pid-U1", "pins": [
            {"number": "1", "name": "A", "net": "N1"},
            {"number": "2", "name": "B", "net": "N2"},
            {"number": "3", "name": "C", "net": "N3"},
        ]}], [("N1", ["U1.1"])])
        p2 = _page([{"designator": "U1", "primitiveId": "pid-U1", "pins": [
            {"number": "1", "name": "A", "net": "N1"},
            {"number": "2", "name": "B", "net": "N2"},
            {"number": "4", "name": "D", "net": "N4"},
        ]}], [("N4", ["U1.4"])])
        merged = capture.merge_pages([p1, p2])
        u1 = next(c for c in merged["components"] if c["designator"] == "U1")
        self.assertEqual(sorted(p["number"] for p in u1["pins"]), ["1", "2", "3", "4"])

    def test_conflicting_pin_content_recorded(self):
        p1 = _page([{"designator": "U1", "primitiveId": "pid-U1", "pins": [
            {"number": "1", "name": "A", "net": "N1"}]}], [("N1", ["U1.1"])])
        p2 = _page([{"designator": "U1", "primitiveId": "pid-U1", "pins": [
            {"number": "1", "name": "A", "net": "N9"}]}], [("N9", ["U1.1"])])
        merged = capture.merge_pages([p1, p2])
        u1 = next(c for c in merged["components"] if c["designator"] == "U1")
        self.assertEqual(u1["pins"][0]["net"], "N1")  # 先出现的那份为准
        conflicts = merged.get("mergeConflicts") or []
        self.assertTrue(any(c["pin"] == "1" and c["designator"] == "U1" for c in conflicts))

    def test_same_designator_different_primitive_rejected(self):
        p1 = _page([{"designator": "U1", "primitiveId": "pid-A", "pins": []}], [])
        p2 = _page([{"designator": "U1", "primitiveId": "pid-B", "pins": []}], [])
        with self.assertRaises(SystemExit):
            capture.merge_pages([p1, p2])

    def test_merged_pins_do_not_mutate_caller_bodies(self):
        pins = [{"number": "1", "name": "A", "net": "N1"}]
        p1 = _page([{"designator": "U1", "primitiveId": "pid-U1", "pins": pins}], [])
        p2 = _page([{"designator": "U1", "primitiveId": "pid-U1", "pins": [
            {"number": "2", "name": "B", "net": "N2"}]}], [])
        capture.merge_pages([p1, p2])
        self.assertEqual(len(pins), 1)  # 并脚不能原地改调用方的列表


class BaselineMissingReadPathTest(unittest.TestCase):
    """Bug 3：--write-baseline A + --baseline B（B 不存在）必须报错，不许吞冲突。"""

    def test_written_baseline_not_used_as_read_baseline(self):
        tmp = Path(tempfile.mkdtemp(prefix="pc-audit-baseline-"))
        new_base = tmp / "new.json"
        code, _, _ = _quiet(["check", CASE2, "--firmware", DRIFT, "--write-baseline", str(new_base)])
        self.assertEqual(code, 2)
        missing = tmp / "missing.json"
        code, out, err = _quiet([
            "check", CASE2, "--firmware", DRIFT,
            "--write-baseline", str(new_base), "--baseline", str(missing),
        ])
        self.assertNotEqual(code, 0)
        self.assertNotIn("压掉", err)
        self.assertIn("基线文件不存在", err)


class FamilyExclusivityTest(unittest.TestCase):
    """Bug 4：IO19/IO20 的 USB 保留规则只命中 S3/S2，宽家族误伤清零。"""

    def test_classic_esp32_io19_io20_free(self):
        for name in ("ESP32-WROOM-32", "ESP32-WROOM-32D"):
            for pin in ("IO19", "IO20"):
                with self.subTest(part=name, pin=pin):
                    self.assertIsNone(RULES.reserved_reason(pin, _part(name)))

    def test_esp32c3_io20_free(self):
        self.assertIsNone(RULES.reserved_reason("IO20", _part("ESP32-C3-WROOM-02")))

    def test_s3_s2_still_locked(self):
        self.assertIsNotNone(RULES.reserved_reason("IO19", _part("ESP32-S3-WROOM-1")))
        self.assertIsNotNone(RULES.reserved_reason("IO20", _part("ESP32-S2-SOALA-1")))
        reason = RULES.reserved_reason("IO19", _part("ESP32-S3-WROOM-1"))
        self.assertIn("USB", reason)

    def test_strap_rules_still_apply(self):
        self.assertIsNotNone(RULES.reserved_reason("IO12", _part("ESP32-WROOM-32")))
        self.assertIsNone(RULES.reserved_reason("IO12", _part("ESP32-C3-WROOM-02")))
        self.assertIsNotNone(RULES.reserved_reason("IO0", _part("ESP32-S3-WROOM-1")))

    def test_builtin_copy_matches_fixture(self):
        self.assertIsNone(BUILTIN_RULES.reserved_reason("IO19", _part("ESP32-WROOM-32")))
        self.assertIsNotNone(BUILTIN_RULES.reserved_reason("IO19", _part("ESP32-S3-WROOM-1")))


def _mk_doc(pins_by_desig, nets, part="ESP32-S3-WROOM-1"):
    comps = []
    for d, m in pins_by_desig.items():
        comps.append({
            "designator": d, "primitiveId": "pid-" + d, "componentType": "IC",
            "name": part, "footprint": "RF_Module:" + part,
            "pins": [{"number": n, "name": "IO" + n, "net": net} for n, net in m.items()],
        })
    return {"result": {
        "netlistAvailable": True,
        "components": comps,
        "nets": [{"net": n, "pins": p, "degree": len(p), "isGlobal": False} for n, p in nets],
        "floatingPins": [],
    }}


def _fw(macro, pin):
    return FirmwarePin(macro=macro, raw_value=pin, pin=pin, line=1, file="fw.h", style="plain")


class LoopbackNotMultiControllerTest(unittest.TestCase):
    """Bug 5：同一主控回环不算多主控抢线，真正的多主控仍然报 error。"""

    def test_loopback_macro_not_flagged(self):
        doc = _mk_doc({"U1": {"3": None, "4": "LOOP", "5": "LOOP"}}, [("LOOP", ["U1.4", "U1.5"])])
        contract = build_contract(parse_snapshot(doc), RULES)
        codes = [c.code for c in check(contract, [_fw("BOARD_LOOP", "4")])]
        self.assertNotIn("NET_SHARED_BY_CONTROLLERS", codes)
        # 契约侧自己的回环告警还在，别把这个 warn 一起弄丢
        self.assertTrue(any(i.code == "SAME_CONTROLLER_LOOPBACK" for i in contract.issues))

    def test_true_multi_controller_still_error(self):
        doc = _mk_doc(
            {"U1": {"3": None, "4": "BUS"}, "U2": {"3": None, "5": "BUS"}},
            [("BUS", ["U1.4", "U2.5"])],
        )
        contract = build_contract(parse_snapshot(doc), RULES)
        codes = [c.code for c in check(contract, [_fw("BOARD_BUS", "4")])]
        self.assertIn("NET_SHARED_BY_CONTROLLERS", codes)


if __name__ == "__main__":
    unittest.main()