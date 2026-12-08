"""ingest / fix 的边角：坏快照、缺字段、掉数据、写回风格与失败路径。

这些分支平时不跑，但每一个都对应过真实事故：
读不到快照、快照不是 JSON、网表标记丢了、器件没位号、脚没编号、
设计ator 排序里出现非数字、GBK 文件带 BOM、目标文件读不进去。
不测就等于「等它哪天炸」。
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

from build_fixtures import CASE1  # noqa: E402
from pincontract.fix import Patch, _read_source, _style_value, apply as fix_apply  # noqa: E402
from pincontract.fix import plan as fix_plan, render_diff  # noqa: E402
from pincontract.ingest import _as_float, _as_text, load_snapshot, parse_snapshot  # noqa: E402
from pincontract.lint import Conflict  # noqa: E402
from pincontract.model import IngestError  # noqa: E402


def body(**over):
    """取 CASE1 的 result 块，按需覆盖字段。"""
    doc = json.loads(json.dumps(CASE1))
    doc["result"].update(over)
    return doc


class SnapshotLoading(unittest.TestCase):
    def test_as_float_rejects_strings(self):
        self.assertEqual(_as_float(1), 1.0)
        self.assertEqual(_as_float(1.5), 1.5)
        self.assertIsNone(_as_float("12.5"))
        self.assertIsNone(_as_float(None))

    def test_as_text_handles_dict_and_none(self):
        self.assertEqual(_as_text(None), "")
        self.assertEqual(_as_text({"name": "WIRELM-SMD_X"}), "WIRELM-SMD_X")
        self.assertEqual(_as_text({"title": "T"}), "T")
        self.assertEqual(_as_text({"uuid": "u"}), "")
        self.assertEqual(_as_text("  s  "), "s")

    def test_missing_file_is_ingest_error(self):
        with self.assertRaises(IngestError) as ctx:
            load_snapshot(Path("does") / "not" / "exist.json")
        self.assertEqual(ctx.exception.code, "SNAPSHOT_UNREADABLE")

    def test_bad_json_is_ingest_error(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "snap.json"
            p.write_text("{ broken", encoding="utf-8")
            with self.assertRaises(IngestError) as ctx:
                load_snapshot(p)
        self.assertEqual(ctx.exception.code, "SNAPSHOT_NOT_JSON")

    def test_top_level_must_be_object(self):
        with self.assertRaises(IngestError) as ctx:
            parse_snapshot([1, 2, 3])  # type: ignore[arg-type]
        self.assertEqual(ctx.exception.code, "SNAPSHOT_SHAPE")

    def test_missing_netlist_flag_rejected(self):
        """缺 netlistAvailable 就没法证明网表可信，不能猜成 true。"""
        doc = body()
        doc["result"].pop("netlistAvailable")
        with self.assertRaises(IngestError) as ctx:
            parse_snapshot(doc)
        self.assertEqual(ctx.exception.code, "NETLIST_FLAG_MISSING")

    def test_no_components_rejected(self):
        with self.assertRaises(IngestError) as ctx:
            parse_snapshot(body(components=[], nets=[], floatingPins=[]))
        self.assertEqual(ctx.exception.code, "NO_COMPONENTS")

    def test_duplicate_designator_rejected(self):
        doc = body()
        dup = json.loads(json.dumps(doc["result"]["components"][1]))
        dup["designator"] = doc["result"]["components"][0]["designator"]
        dup["primitiveId"] = "another-prim"
        doc["result"]["components"].append(dup)
        with self.assertRaises(IngestError) as ctx:
            parse_snapshot(doc)
        self.assertEqual(ctx.exception.code, "DUPLICATE_DESIGNATOR")


class DroppedDataIsReported(unittest.TestCase):
    """掉数据可以，但必须记下来——静默丢会让网络成员少一个。"""

    def test_pin_without_number_is_dropped_not_lost(self):
        doc = body()
        victim = doc["result"]["components"][0]
        victim["pins"].append({"number": "", "name": "GHOST", "net": "LED_CTRL"})
        snap = parse_snapshot(doc)
        self.assertTrue(snap.dropped)
        rec = snap.dropped[0]
        self.assertEqual(rec["kind"], "pin")
        self.assertEqual(rec["name"], "GHOST")
        self.assertEqual(rec["net"], "LED_CTRL")

    def test_component_without_designator_is_dropped(self):
        doc = body()
        doc["result"]["components"].append(
            {"designator": "", "primitiveId": "p-x", "name": "ANON", "pins": []}
        )
        snap = parse_snapshot(doc)
        kinds = {r["kind"] for r in snap.dropped}
        self.assertIn("component", kinds)

    def test_non_dict_entries_are_skipped(self):
        """真机输出里混进 null / 字符串时不能崩，直接跳过。"""
        doc = body()
        doc["result"]["components"].append(None)
        doc["result"]["components"].append("garbage")
        doc["result"]["components"][0]["pins"].append(None)
        doc["result"]["nets"].append(None)
        doc["result"]["nets"].append({"net": ""})
        snap = parse_snapshot(doc)
        self.assertTrue(snap.components)
        self.assertTrue(all(n.net for n in snap.nets))


class PcbBlockAndLabels(unittest.TestCase):
    def test_pcb_block_parsed_and_noise_skipped(self):
        doc = body()
        doc["result"]["pcb"] = {
            "available": True,
            "nets": [None, {"net": ""}, {"net": "LED_CTRL", "pins": ["D1.2", "R1.2"], "degree": 2}],
        }
        snap = parse_snapshot(doc)
        self.assertTrue(snap.pcb_available)
        self.assertEqual([n.net for n in snap.pcb_nets], ["LED_CTRL"])

    def test_pcb_block_absent_means_skipped(self):
        snap = parse_snapshot(body())
        self.assertFalse(snap.pcb_available)
        self.assertEqual(snap.pcb_nets, [])

    def test_multi_page_label_lists_pages(self):
        doc = body(pages=["P1", "P2", "P3"])
        snap = parse_snapshot(doc)
        self.assertIn("3 页合并", snap.page)
        self.assertIn("P3", snap.page)

    def test_legacy_merged_pages_int_still_works(self):
        """早先抓的快照只写了 mergedPages，不能让老快照失效。"""
        doc = body(mergedPages=4)
        snap = parse_snapshot(doc)
        self.assertEqual(snap.page, "4 页合并")

    def test_explicit_page_wins(self):
        snap = parse_snapshot(body(pages=["P1", "P2"]), page="P2")
        self.assertEqual(snap.page, "P2")


class DesignatorOrdering(unittest.TestCase):
    def test_sorts_numerically_not_lexically(self):
        from pincontract.ingest import _designator_sort_key

        got = sorted(["R10", "R2", "R1", "U1"], key=_designator_sort_key)
        self.assertEqual(got, ["R1", "R2", "R10", "U1"])

    def test_suffix_kept_in_order_key(self):
        from pincontract.ingest import _designator_sort_key

        # R1A 这种带字母后缀的也要能排，且不崩
        self.assertEqual(_designator_sort_key("R1A")[0], "R")
        self.assertEqual(_designator_sort_key("R1A")[1], 1)

    def test_non_numeric_designator_does_not_crash(self):
        from pincontract.ingest import _designator_sort_key

        self.assertEqual(_designator_sort_key("TP")[1], 0)


class SourceDetection(unittest.TestCase):
    def test_bom_is_remembered(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.h"
            p.write_bytes(b"\xef\xbb\xbf#define A 1\n")
            src = _read_source(p)
        self.assertEqual(src.bom, b"\xef\xbb\xbf")
        self.assertEqual(src.encoding, "utf-8")
        self.assertTrue(src.text.startswith("#define"))

    def test_gbk_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.h"
            p.write_bytes("/* 中文 */\n#define A 1\n".encode("gb18030"))
            src = _read_source(p)
        self.assertEqual(src.encoding, "gb18030")
        self.assertIn("中文", src.text)

    def test_undecodable_falls_back_to_latin1(self):
        """两种都解不开时按 latin-1 往返，至少不破坏原字节。"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.h"
            p.write_bytes(b"#define A 1\n\xff\xfe\n")
            src = _read_source(p)
        self.assertEqual(src.encoding, "latin-1")
        self.assertEqual(src.text.encode("latin-1"), b"#define A 1\n\xff\xfe\n")


class StylePreserved(unittest.TestCase):
    """改写只换数字，不把人的写法统一成工具的写法。"""

    def test_styles(self):
        cases = {
            "GPIO_NUM_5": "GPIO_NUM_7",
            "GPIO5": "GPIO7",
            "(gpio_num_t)5": "(gpio_num_t)7",
            "5": "7",
            "5u": "7u",
            '"5"': '"7"',
            "0x1F": "7",  # 十六进制没风格可保，落成十进制
        }
        for old, want in cases.items():
            with self.subTest(old=old):
                self.assertEqual(_style_value(old, "7"), want)

    def test_patch_to_dict(self):
        p = Patch(file="a.h", line=3, macro="M", old_text="x", new_text="y", reason="r")
        self.assertEqual(p.to_dict()["new"], "y")
        self.assertEqual(p.to_dict()["line"], 3)


class ApplyFailurePaths(unittest.TestCase):
    def _patch(self, path: Path, line: int, macro: str) -> Patch:
        return Patch(file=str(path), line=line, macro=macro, old_text="", new_text="#define X 1", reason="t")

    def test_missing_file_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            r = fix_apply([self._patch(Path(td) / "nope.h", 1, "X")])
        self.assertEqual(r.applied, 0)
        self.assertTrue(r.skipped)
        self.assertIn("读不到", r.skipped[0])

    def test_line_out_of_range_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.h"
            p.write_text("#define X 1\n", encoding="utf-8")
            r = fix_apply([self._patch(p, 99, "X")])
        self.assertEqual(r.applied, 0)
        self.assertIn("超出文件范围", r.skipped[0])

    def test_unwritable_file_is_skipped(self):
        """只读文件：报出来而不是崩，其余文件照常处理。"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.h"
            p.write_text("#define X 1\n", encoding="utf-8")
            p.chmod(0o444)
            try:
                r = fix_apply([self._patch(p, 1, "X")])
            finally:
                p.chmod(0o644)
        self.assertEqual(r.applied, 0)
        self.assertTrue(r.skipped)

    def test_plan_skips_unreadable_and_wrong_line(self):
        c_missing = Conflict(
            code="PIN_NUMBER_MISMATCH",
            severity="error",
            file=str(Path(tempfile.gettempdir()) / "no-such-pins.h"),
            line=1,
            macro="M",
            firmware_pin="4",
            net="LED_CTRL",
            message="",
            fix="",
            schematic_pin="U1.7",
        )
        self.assertEqual(fix_plan([c_missing]), [])

        c_no_pin = Conflict(
            code="PIN_NUMBER_MISMATCH",
            severity="error",
            file="x.h",
            line=1,
            macro="M",
            firmware_pin="4",
            net="LED_CTRL",
            message="",
            fix="",
            schematic_pin="",
        )
        self.assertEqual(fix_plan([c_no_pin]), [])

    def test_render_diff_empty(self):
        self.assertEqual(render_diff([]), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
