# -*- coding: utf-8 -*-
"""审计报告（2026-12-14）十八条问题的回归钉。

这一轮的问题都不崩，都是"工具给了个看着正常的错答案"：
跨文件同名宏互相覆盖导致假绿、过期补丁盖掉人工修改、生成的 HAL 头认错系列、
PlatformIO 的 -D 传下去变成裸标识符、diff 分不清"这只脚没了"和"变悬空了"。
每条前面写清现象，后面钉住修法，改坏了当场红。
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

from pincontract import capture, fix  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.header_c import render_header_c  # noqa: E402
from pincontract.emit.stm32 import _series_of, render_stm32_hal  # noqa: E402
from pincontract.header import build_header_contract  # noqa: E402
from pincontract.ingest import load_snapshot, parse_snapshot  # noqa: E402
from pincontract.model import IngestError  # noqa: E402
from pincontract.schdiff import diff_snapshots  # noqa: E402

FIX = ROOT / "fixtures"
RULES = RuleSet.load(FIX / "pin-rules.json")
SNAP3 = ROOT / "demo" / "snapshot-3page-pcb.json"


def _quiet(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def _doc(pins_by_desig, nets, part="ESP32-S3-WROOM-1"):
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


def _header_doc(pairs, footprint="HDR-TH_4P-P2.54", designator="J1"):
    """一排排针，pairs 是 [(脚号, 网络名)]。"""
    doc = {"result": {
        "netlistAvailable": True,
        "components": [{
            "designator": designator, "primitiveId": "pid-" + designator,
            "componentType": "connector", "name": "HDR-4P", "footprint": footprint,
            "pins": [{"number": n, "name": n, "net": net} for n, net in pairs],
        }],
        "nets": [
            {"net": net, "pins": [designator + "." + n], "degree": 1, "isGlobal": False}
            for n, net in pairs
        ],
        "floatingPins": [],
    }}
    return doc


class CrossFileMacroTest(unittest.TestCase):
    """审计 1：两个头文件各定义一次同名宏，扫描只留最后一个，check 报空冲突。

    复现：a.h 写 BOARD_U1_LED_CTRL 999（错），z.h 写 4（对）。旧实现按宏名全局
    去重，后扫到的 z.h 把 a.h 那条删了，于是"错了也说没错"。谁生效取决于
    include 顺序，工具看不见，只能两条都留着并提示有重定义。
    """

    def test_both_files_keep_their_definition(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "a.h"
            z = Path(td) / "z.h"
            a.write_text("#define BOARD_U1_LED_CTRL 999\n", encoding="utf-8")
            z.write_text("#define BOARD_U1_LED_CTRL 4\n", encoding="utf-8")
            from pincontract.lint import scan_firmware
            scan = scan_firmware([td])
            files = sorted(p.file.replace("\\", "/").split("/")[-1] for p in scan.pins)
            self.assertEqual(["a.h", "z.h"], files, scan.problem_text() if hasattr(scan, "problem_text") else "")

    def test_duplicate_across_files_reported(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "a.h").write_text("#define BOARD_U1_LED_CTRL 999\n", encoding="utf-8")
            (Path(td) / "z.h").write_text("#define BOARD_U1_LED_CTRL 4\n", encoding="utf-8")
            code, out, err = _quiet([
                "check", str(FIX / "case2-esp32s3-repin.json"), "--firmware", td,
            ])
            blob = out + err
            self.assertIn("DUPLICATE_MACRO_ACROSS_FILES", blob)
            self.assertIn("a.h", blob)
            self.assertIn("z.h", blob)


class FixStalePatchTest(unittest.TestCase):
    """审计 2：补丁基于旧行内容，用户在中间改过，旧补丁照样盖上去。

    复现：原行 "… 4 // original" → 出补丁改成 7 → 人改成 "6 // manually reviewed"
    → 旧补丁执行成功，人工判断被覆盖。修法是应用前逐字比对 old_text。
    """

    def test_changed_line_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "pins.h"
            f.write_text("#define BOARD_U1_LED_CTRL 4 // original\n", encoding="utf-8")
            p = fix.Patch(
                file=str(f), line=1, macro="BOARD_U1_LED_CTRL",
                old_text="#define BOARD_U1_LED_CTRL 4 // original",
                new_text="#define BOARD_U1_LED_CTRL 7 // original",
                reason="test",
            )
            f.write_text("#define BOARD_U1_LED_CTRL 6 // manually reviewed\n", encoding="utf-8")
            result = fix.apply([p])
            self.assertEqual(0, result.applied)
            self.assertTrue(any("变过" in s for s in result.skipped), result.skipped)
            self.assertIn("manually reviewed", f.read_text(encoding="utf-8"))

    def test_unchanged_line_is_applied(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "pins.h"
            f.write_text("#define BOARD_U1_LED_CTRL 4 // original\n", encoding="utf-8")
            p = fix.Patch(
                file=str(f), line=1, macro="BOARD_U1_LED_CTRL",
                old_text="#define BOARD_U1_LED_CTRL 4 // original",
                new_text="#define BOARD_U1_LED_CTRL 7 // original",
                reason="test",
            )
            result = fix.apply([p])
            self.assertEqual(1, result.applied)
            self.assertIn("7", f.read_text(encoding="utf-8"))

    def test_atomic_write_matches_payload(self):
        """写完整字节、不残留临时文件。"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "x.h"
            f.write_bytes(b"old\n")
            fix._atomic_write(f, b"new content\n")
            self.assertEqual(b"new content\n", f.read_bytes())
            self.assertEqual(["x.h"], [p.name for p in Path(td).iterdir()])


class Stm32SeriesTest(unittest.TestCase):
    """审计 3：认不出的系列静默回落 F1，生成 #include "stm32f1xx_hal.h"。

    STM32U5/WB/C0/WL 都是三字母系列（字母数字之外还带一位数字），
    旧正则只收一位系列数字，三字母系列全漏。
    """

    def test_known_series(self):
        cases = {
            "STM32F103C8T6": "f1",
            "STM32H743VIT6": "h7",
            "STM32G431CBU6": "g4",
            "STM32L476RGT6": "l4",
            "STM32U575RIT6": "u5",
            "STM32WB55RGV6": "wb",
            "STM32C031C6T6": "c0",
            "STM32WL55JCI6": "wl",
        }
        for part, series in cases.items():
            self.assertEqual(series, _series_of(part), part)

    def test_unknown_part_does_not_guess_f1(self):
        self.assertIsNone(_series_of("GD32F103C8T6"))
        self.assertIsNone(_series_of("ESP32-S3-WROOM-1"))

    def test_u5_header_not_f1(self):
        doc = _doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])], part="STM32U575RIT6")
        out = render_stm32_hal(build_contract(parse_snapshot(doc), RULES))
        self.assertIn("stm32u5xx_hal.h", out)
        self.assertNotIn("stm32f1xx_hal.h", out)

    def test_unrecognized_writes_stub_and_says_why(self):
        doc = _doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])], part="GD32F103C8T6")
        out = render_stm32_hal(build_contract(parse_snapshot(doc), RULES))
        self.assertIn("stm32xx_hal.h", out)
        self.assertNotIn("stm32f1xx_hal.h", out)
        self.assertIn("--hal-include", out)


class PlatformIOEscapeTest(unittest.TestCase):
    """审计 4：-DBOARD_X="PA5" 里那层引号被 ini 解析器吃掉，编译报 'PA5' undeclared。

    实测三种写法（esp32-s3 真编译，platform espressif32 7.1.3）：
        -DX="PA5"     FAILED: 'PA5' undeclared here (not in a function)
        -DX=\"PA5\"   SUCCESS
        -DX='"PA5"'   SUCCESS
    所以生成物必须是转义形态；本条钉住文本形态，真编译见 docs/COMPILE.md。
    """

    def test_string_pin_is_escaped(self):
        """STM32 的 PA5 是字符串脚名，必须写成 \\"PA5\\"。"""
        from pincontract.emit.c_header import render_platformio
        snap = load_snapshot(FIX / "case5-stm32f103.json")
        out = render_platformio(build_contract(snap, RULES))
        self.assertIn('-DBOARD_U1_LED_CTRL=\\"PA5\\"', out)
        self.assertNotIn('-DBOARD_U1_LED_CTRL="PA5"', out)

    def test_numeric_pin_stays_bare(self):
        """ESP32 的 IO4 是脚号，加了引号就变成字符串，编译期当脚号用会炸。"""
        from pincontract.emit.c_header import render_platformio
        snap = load_snapshot(FIX / "case1-esp32s3-clean.json")
        out = render_platformio(build_contract(snap, RULES))
        self.assertRegex(out, r"-DBOARD_\w+=\d+")


class ZephyrOverlayIncludeTest(unittest.TestCase):
    """审计 5：overlay 用了 GPIO_ACTIVE_HIGH 却不 include 定义它的头。

    单独编这份 overlay 时预处理直接失败（未声明标识符），合进别人的 dts
    碰巧有 include 才能过——依赖调用方运气不算能交付。
    """

    def test_overlay_includes_gpio_header(self):
        from pincontract.emit.firmware import render_zephyr_overlay
        doc = _doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])])
        out = render_zephyr_overlay(build_contract(parse_snapshot(doc), RULES))
        self.assertIn("#include <zephyr/dt-bindings/gpio/gpio.h>", out)
        # include 必须在 / { 之前，否则 dts 已经解析到使用处了。
        self.assertLess(
            out.index("#include <zephyr/dt-bindings/gpio/gpio.h>"),
            out.index("\n/ {"),
            "include 要在根节点之前（注释里也出现过 '/ {'，所以按行首找）",
        )


class HeaderPortExplicitTest(unittest.TestCase):
    """审计 6：--port 先被自动识别过滤，自定义封装永远进不来。

    复现：X1 是自定义封装的连接器，用户明确写 --port X1，仍旧 HEADER_NOT_FOUND。
    显式指定就是"我知道这是什么"，不该再替用户判断形态。
    """

    def test_explicit_port_bypasses_detection(self):
        # X1：位号前缀不在排针表里、封装也不带 HDR-/PZ254，自动识别必漏。
        doc = _header_doc([("1", "SIG"), ("2", "GND")], footprint="CUSTOM-CONN-2P",
                          designator="X1")
        snap = parse_snapshot(doc)
        c = build_header_contract(snap, RULES, ports=["X1"])
        self.assertEqual(["X1"], [p.designator for p in c.ports])
        codes = [i.code for i in c.issues]
        self.assertIn("HEADER_PORT_NOT_RECOGNIZED", codes)
        self.assertEqual(0, [i for i in c.issues if i.severity == "error"].__len__())

    def test_missing_designator_still_errors(self):
        doc = _header_doc([("1", "SIG")])  # J1 存在，但问的是 X9
        c = build_header_contract(parse_snapshot(doc), RULES, ports=["X9"])
        self.assertIn("HEADER_NOT_FOUND", [i.code for i in c.issues])


class HeaderMacroCollisionTest(unittest.TestCase):
    """审计 11：LED-A 与 LED_A 是两根网络，_san 之后都变成 LED_A。

    同一份头文件里两个同名 #define，编译器给个 redefined 告警就用后一个，
    接哪根线全看顺序。修法是一个分配器统一发名，撞了加序号。
    """

    def test_dash_and_underscore_get_distinct_macros(self):
        doc = _header_doc([("1", "VCC"), ("2", "GND"), ("3", "LED-A"), ("4", "LED_A")])
        c = build_header_contract(parse_snapshot(doc), RULES)
        h = render_header_c(c)
        names = [ln.split()[1] for ln in h.splitlines() if ln.startswith("#define ")]
        self.assertEqual(len(names), len(set(names)), "宏名有重复：{}".format(names))
        self.assertIn('#define BOARD_NET_LED_A  "LED-A"', h)
        self.assertIn('#define BOARD_NET_LED_A_2  "LED_A"', h)

    def test_real_snapshot_has_no_duplicate_macro(self):
        c = build_header_contract(load_snapshot(SNAP3), RULES)
        h = render_header_c(c)
        names = [ln.split()[1] for ln in h.splitlines() if ln.startswith("#define ")]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreater(len(names), 100)


class DiffPinLifecycleTest(unittest.TestCase):
    """审计 8：diff 用 a.get(key) 判，None 既表示"键不存在"又表示"存在但悬空"。

    结果：删掉一只原本悬空的脚 → 报无变更；删掉一只接了网的脚 → 报"现在悬空"。
    """

    def test_removed_dangling_pin_is_removed(self):
        old = parse_snapshot(_doc({"U1": {"4": "LED", "9": None}}, [("LED", ["U1.4"])]))
        new = parse_snapshot(_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])]))
        codes = [ch.code for ch in diff_snapshots(old, new)]
        self.assertIn("PIN_REMOVED", codes)

    def test_removed_connected_pin_is_removed_not_dangling(self):
        old = parse_snapshot(_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])]))
        new = parse_snapshot(_doc({"U1": {}}, []))
        changes = [ch for ch in diff_snapshots(old, new) if ch.code.startswith("PIN_")]
        self.assertEqual(["PIN_REMOVED"], [c.code for c in changes], changes)

    def test_added_pin_is_added(self):
        old = parse_snapshot(_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])]))
        new = parse_snapshot(_doc({"U1": {"4": "LED", "9": None}}, [("LED", ["U1.4"])]))
        codes = [ch.code for ch in diff_snapshots(old, new)]
        self.assertIn("PIN_ADDED", codes)

    def test_net_change_still_reported_as_net_changed(self):
        old = parse_snapshot(_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])]))
        new = parse_snapshot(_doc({"U1": {"4": "LED2"}}, [("LED2", ["U1.4"])]))
        self.assertIn("PIN_NET_CHANGED", [ch.code for ch in diff_snapshots(old, new)])


class SnapshotConsistencyTest(unittest.TestCase):
    """审计 9：器件脚上写了 U1.4=Led，nets[] 里 LED 的成员却是空的。

    两份数据来自同一份网表，矛盾说明抓取或合并坏了。旧实现只报警告
    DANGLING_SIGNAL ——契约按脚算、PCB 对账按成员表算，两边各说各话。
    """

    def _bad(self, pin_net, members):
        doc = _doc({"U1": {"4": pin_net}}, [])
        doc["result"]["nets"] = (
            [{"net": "LED", "pins": members, "degree": len(members), "isGlobal": False}]
            if members is not None else []
        )
        return doc

    def test_pin_net_missing_from_members_raises(self):
        with self.assertRaises(IngestError) as cm:
            parse_snapshot(self._bad("LED", []))
        self.assertEqual("NET_PIN_DESYNC", cm.exception.code)

    def test_pin_net_under_other_net_raises(self):
        """脚上写 LED，成员表却把这只脚记在 LED2 名下——同一个钉，两种错法。"""
        doc = _doc({"U1": {"4": "LED"}}, [])
        doc["result"]["nets"] = [
            {"net": "LED", "pins": [], "degree": 0, "isGlobal": False},
            {"net": "LED2", "pins": ["U1.4"], "degree": 1, "isGlobal": False},
        ]
        with self.assertRaises(IngestError) as cm:
            parse_snapshot(doc)
        self.assertEqual("NET_PIN_DESYNC", cm.exception.code)

    def test_consistent_snapshot_is_accepted(self):
        doc = _doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])])
        self.assertIsNotNone(parse_snapshot(doc))

    def test_real_snapshots_all_pass(self):
        for name in ("snapshot.json", "snapshot-3page-pcb.json", "snapshot-5page-integrated.json"):
            load_snapshot(ROOT / "demo" / name)


class MultiPcbGuardTest(unittest.TestCase):
    """审计 10：多 PCB 工程静默用第一块，可能拿 A 板 PCB 核对 B 板原理图。"""

    def _pick(self, docs, explicit=None):
        orig = capture.list_pcb_docs
        capture.list_pcb_docs = lambda cli, project: list(docs)
        try:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                return capture.pick_pcb_doc("easyeda", None, explicit), out.getvalue()
        finally:
            capture.list_pcb_docs = orig

    def test_single_pcb_is_auto_picked(self):
        doc, out = self._pick(["uuid-a"])
        self.assertEqual("uuid-a", doc)
        self.assertIn("自动发现", out)

    def test_multiple_pcb_fails_with_candidates(self):
        with self.assertRaises(SystemExit) as cm:
            self._pick(["uuid-a", "uuid-b"])
        msg = str(cm.exception)
        self.assertIn("2 个 PCB", msg)
        self.assertIn("uuid-a", msg)
        self.assertIn("--pcb-doc", msg)

    def test_explicit_wins_over_multiple(self):
        doc, _ = self._pick(["uuid-a", "uuid-b"], explicit="uuid-b")
        self.assertEqual("uuid-b", doc)

    def test_no_pcb_returns_none(self):
        doc, _ = self._pick([])
        self.assertIsNone(doc)


class ImpactPatchDedupTest(unittest.TestCase):
    """审计 7：同一个宏出现在两条 change 里，补丁被 extend 两次。"""

    def test_dedupe_by_patch_key(self):
        p = fix.Patch(
            file="a.h", line=3, macro="BOARD_U1_LED_CTRL",
            old_text="old", new_text="new", reason="r",
        )
        from pincontract.impact import _dedupe_patches
        self.assertEqual(1, len(_dedupe_patches([p, p])))

    def test_conflicting_new_values_drop_the_line(self):
        from pincontract.impact import _dedupe_patches
        a = fix.Patch(file="a.h", line=3, macro="M", old_text="o", new_text="A", reason="r")
        b = fix.Patch(file="a.h", line=3, macro="M", old_text="o", new_text="B", reason="r")
        self.assertEqual([], _dedupe_patches([a, b]))


class McpHeaderModeTest(unittest.TestCase):
    """审计 12：v0.26.0 的排针能力只在 CLI，MCP 入口还是只有 MCU 侧。"""

    def _call(self, args):
        from pincontract import mcp_server as mcp
        try:
            return json.loads(mcp.tool_contract(args)["content"][0]["text"])
        except mcp.ToolError as exc:
            return {"toolError": str(exc)}

    def test_header_mode(self):
        got = self._call({"snapshot": str(SNAP3), "mode": "header"})
        self.assertEqual("header", got["mode"])
        self.assertEqual(10, got["summary"]["ports"])

    def test_port_filter(self):
        got = self._call({"snapshot": str(SNAP3), "mode": "header", "ports": ["J1"]})
        self.assertEqual(["J1"], [p["designator"] for p in got["ports"]])

    def test_auto_falls_back_to_header(self):
        # 三页扩展板没有主控：auto 不该硬回一份 controllers 为空的 MCU 契约。
        got = self._call({"snapshot": str(SNAP3)})
        self.assertEqual("header", got["mode"])
        self.assertIn("载板", got["fallback"])

    def test_mcu_mode_still_works(self):
        got = self._call({"snapshot": str(FIX / "case1-esp32s3-clean.json"), "mode": "mcu"})
        self.assertEqual("mcu", got["mode"])
        self.assertEqual(1, got["summary"]["controllers"])

    def test_auto_prefers_mcu_when_controller_exists(self):
        got = self._call({"snapshot": str(FIX / "case1-esp32s3-clean.json")})
        self.assertEqual("mcu", got["mode"])

    def test_bad_mode_rejected(self):
        got = self._call({"snapshot": str(SNAP3), "mode": "nope"})
        self.assertIn("mode", got["toolError"])

    def test_header_error_is_tool_error(self):
        got = self._call({"snapshot": str(SNAP3), "mode": "header", "ports": ["ZZZ"]})
        self.assertIn("HEADER_NOT_FOUND", got["toolError"])


class BaselineGovernanceTest(unittest.TestCase):
    """基线不能是无限期免死金牌。

    以前一条冲突进了基线就一直压着：谁签的、为什么签、签到什么时候，全不知道。
    现在每条带 reason/createdAt/expiresAt，过期后重新报出来。
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pcbase-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))

    def _conflict(self):
        from pincontract.lint import Conflict

        return Conflict(
            code="PIN_NUMBER_MISMATCH", severity="error", macro="LED_CTRL",
            firmware_pin="4", schematic_pin="7", net="LED_CTRL",
            message="U1.7 应写 7", file="app_pins.h", line=3,
            fix="把 LED_CTRL 改成 7", expected="7",
        )

    def test_entry_carries_governance(self):
        from pincontract import baseline as b

        doc = b.build([self._conflict()], generated_at="2026-12-14T00:00:00Z",
                      reason="二期改版前存量", created_at="2026-12-14T00:00:00Z",
                      expires_at="2027-03-14T00:00:00Z").to_dict()
        entry = doc["entries"][0]
        self.assertEqual("二期改版前存量", entry["reason"])
        self.assertEqual("2026-12-14T00:00:00Z", entry["createdAt"])
        self.assertEqual("2027-03-14T00:00:00Z", entry["expiresAt"])

    def test_expired_entry_stops_suppressing(self):
        from pincontract import baseline as b

        base = b.Baseline.from_dict({
            "schemaVersion": 1,
            "entries": [{
                "fingerprint": b.fingerprint(self._conflict()),
                "code": "PIN_NUMBER_MISMATCH", "severity": "error",
                "reason": "临时放过", "expiresAt": "2026-01-01T00:00:00Z",
            }],
        })
        out = b.filter_conflicts([self._conflict()], base, now="2026-12-14T00:00:00Z")
        self.assertEqual(0, len(out.suppressed))
        self.assertEqual(1, len(out.kept))
        self.assertEqual(1, len(out.expired))

    def test_unexpired_entry_still_suppresses(self):
        from pincontract import baseline as b

        base = b.Baseline.from_dict({
            "schemaVersion": 1,
            "entries": [{
                "fingerprint": b.fingerprint(self._conflict()),
                "code": "PIN_NUMBER_MISMATCH", "severity": "error",
                "expiresAt": "2027-01-01T00:00:00Z",
            }],
        })
        out = b.filter_conflicts([self._conflict()], base, now="2026-12-14T00:00:00Z")
        self.assertEqual(1, len(out.suppressed))
        self.assertEqual(0, len(out.kept))
        self.assertEqual(0, len(out.expired))

    def test_old_baseline_without_expiry_never_expires(self):
        # 存量基线文件没有 expiresAt，不能因为升级就全部复活。
        from pincontract import baseline as b

        base = b.Baseline.from_dict({
            "schemaVersion": 1,
            "entries": [{
                "fingerprint": b.fingerprint(self._conflict()),
                "code": "PIN_NUMBER_MISMATCH", "severity": "error",
            }],
        })
        out = b.filter_conflicts([self._conflict()], base, now="2099-01-01T00:00:00Z")
        self.assertEqual(1, len(out.suppressed))

    def test_cli_writes_reason_and_expiry(self):
        snap = FIX / "case2-esp32s3-repin.json"
        good = FIX / "firmware"
        base = self.tmp / "base.json"
        code, out, err = _quiet([
            "check", str(snap), "--firmware", str(good),
            "--write-baseline", str(base),
            "--baseline-reason", "老工程接入", "--baseline-days", "30",
        ])
        # 写基线不改本次报出的结果：case2 本来就带漂移，退出码仍是 2。
        self.assertEqual(2, code)
        doc = json.loads(base.read_text(encoding="utf-8"))
        self.assertEqual("老工程接入", doc["entries"][0]["reason"])
        self.assertTrue(doc["entries"][0]["expiresAt"])
        self.assertTrue(doc["entries"][0]["createdAt"])

    def test_cli_warns_without_reason(self):
        snap = FIX / "case2-esp32s3-repin.json"
        good = FIX / "firmware"
        base = self.tmp / "base.json"
        code, out, err = _quiet([
            "check", str(snap), "--firmware", str(good), "--write-baseline", str(base),
        ])
        self.assertEqual(2, code)
        self.assertIn("没写 --baseline-reason", err)

    def test_cli_reports_expired_entries(self):
        snap = FIX / "case2-esp32s3-repin.json"
        good = FIX / "firmware"
        base = self.tmp / "base.json"
        _quiet(["check", str(snap), "--firmware", str(good), "--write-baseline", str(base)])
        doc = json.loads(base.read_text(encoding="utf-8"))
        for e in doc["entries"]:
            e["expiresAt"] = "2020-01-01T00:00:00Z"
        base.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        code, out, err = _quiet(["check", str(snap), "--firmware", str(good), "--baseline", str(base)])
        self.assertEqual(2, code)
        self.assertIn("豁免已过期", err)
        self.assertIn("2020-01-01", err)


class RuleCoverageSplitTest(unittest.TestCase):
    """脚覆盖率与脚名覆盖率分母不同，不能合成一个百分比。"""

    def test_two_numbers_reported(self):
        code, out, _ = _quiet(["rules", "--snapshot", str(FIX / "case1-esp32s3-clean.json")])
        self.assertEqual(0, code)
        self.assertIn("脚覆盖率", out)
        self.assertIn("脚名覆盖率", out)

    def test_json_has_both_counts(self):
        tmp = Path(tempfile.mkdtemp(prefix="pcrule-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        dest = tmp / "r.json"
        code, _, _ = _quiet(["rules", "--snapshot", str(FIX / "case1-esp32s3-clean.json"),
                             "--json", str(dest)])
        self.assertEqual(0, code)
        doc = json.loads(dest.read_text(encoding="utf-8"))
        for key in ("uncoveredPins", "neededPins", "coveredNames", "neededNames"):
            self.assertIn(key, doc)


class UncoveredPinCountTest(unittest.TestCase):
    """uncoveredPins 按物理脚累计，同一个脚名出现三次就算三个缺口。"""

    def test_pin_level_counts_each_pin(self):
        from pincontract.rules import check as rules_check

        contract = {
            "controllers": [{
                "designator": "U1",
                "pins": [
                    {"name": "IO1", "assignable": True},
                    {"name": "IO1", "assignable": True},
                    {"name": "IO1", "assignable": True},
                    {"name": "VDD", "net": "3V3"},
                ],
            }],
            "unresolved": [],
        }
        report = rules_check(FIX / "pin-rules.json", contract=contract)
        self.assertEqual(3, report.needed_pins)
        self.assertEqual(3, report.uncovered_pins)
        self.assertEqual(1, report.needed_names)


class PolaritySourceTest(unittest.TestCase):
    """极性不能长得像事实。

    审计 14：Zephyr overlay 的 GPIO_ACTIVE_* 全靠网络名尾部 _N 猜，
    猜错编译照样过、灯常亮。现在规则表 polarityHints 优先，猜出来的
    必须在产物里单独标出来。
    """

    def _contract(self, net, rules=None):
        from pincontract.contract import build_contract as bc

        doc = _doc({"U1": {"4": net}}, [(net, ["U1.4"])])
        return bc(parse_snapshot(doc, project="t"), rules or RULES)

    def test_rule_sets_polarity_and_basis(self):
        con = self._contract("LED_CTRL")
        pin = con.to_dict()["controllers"][0]["pins"][0]
        self.assertEqual("GPIO_ACTIVE_HIGH", pin["polarity"])
        self.assertEqual("rule", pin["polarityBasis"])

    def test_unmatched_net_has_no_polarity(self):
        # 规则表没话说就留空，不在契约里塞猜测值。
        con = self._contract("SPARE_IO")
        pin = con.to_dict()["controllers"][0]["pins"][0]
        self.assertIsNone(pin["polarity"])
        self.assertEqual("", pin["polarityBasis"])

    def test_overlay_marks_guessed_pins(self):
        from pincontract.emit.firmware import render_zephyr_overlay

        out = render_zephyr_overlay(self._contract("SPARE_IO"))
        self.assertIn("GPIO_ACTIVE_HIGH", out)
        self.assertIn("按网络名猜的", out)

    def test_overlay_does_not_flag_rule_backed_pins(self):
        from pincontract.emit.firmware import render_zephyr_overlay

        out = render_zephyr_overlay(self._contract("LED_CTRL"))
        self.assertIn("GPIO_ACTIVE_HIGH", out)
        self.assertNotIn("按网络名猜的", out)

    def test_reset_net_is_low_from_rules(self):
        from pincontract.emit.firmware import render_zephyr_overlay

        out = render_zephyr_overlay(self._contract("RESET"))
        self.assertIn("GPIO_ACTIVE_LOW", out)
        self.assertNotIn("按网络名猜的", out)

    def test_rules_report_counts_polarity_hints(self):
        code, out, _ = _quiet(["rules", "--snapshot", str(FIX / "case1-esp32s3-clean.json")])
        self.assertEqual(0, code)
        self.assertIn("极性线索", out)


if __name__ == "__main__":
    unittest.main()
