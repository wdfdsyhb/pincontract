"""多页工程快照合并的测试。

真机事实（2026-12-07 在 esp32s3-ai-module-board 上实测）：
跨页连接靠**网络名**合并，但 `sch read --page` 只回报本页成员。
P1 的 LED_DIN 只有 U1.11，P3 的 LED_DIN 只有 D1.4，板上却是两者之和。
`--all-pages` 也不做这个合并。所以 capture 必须逐页读再求并集，
否则三层校验必然误报"板上多 X"。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import capture  # noqa: E402


def page(comps, nets, floating=None, netlist=True):
    return {
        "componentCount": len(comps),
        "components": comps,
        "nets": [{"net": n, "pins": p, "degree": len(p)} for n, p in nets],
        "floatingPins": floating or [],
        "netlistAvailable": netlist,
    }


class MergePagesTest(unittest.TestCase):
    def test_cross_page_net_members_union(self):
        """跨页同名网络必须并成一个，成员取并集。"""
        p1 = page([{"designator": "U1", "pins": []}], [("LED_DIN", ["U1.11"])])
        p3 = page([{"designator": "D1", "pins": []}], [("LED_DIN", ["D1.4"])])
        merged = capture.merge_pages([p1, p3])
        led = next(n for n in merged["nets"] if n["net"] == "LED_DIN")
        self.assertEqual(sorted(led["pins"]), ["D1.4", "U1.11"])
        self.assertEqual(led["degree"], 2)

    def test_components_merged_by_designator(self):
        p1 = page([{"designator": "U1", "pins": []}, {"designator": "C1", "pins": []}], [])
        p2 = page([{"designator": "C1", "pins": []}, {"designator": "R1", "pins": []}], [])
        merged = capture.merge_pages([p1, p2])
        self.assertEqual([c["designator"] for c in merged["components"]], ["C1", "R1", "U1"])
        self.assertEqual(merged["componentCount"], 3)

    def test_duplicate_pin_not_double_counted(self):
        """同一页内重复出现的脚不能重复计数。"""
        p1 = page([], [("GND", ["U1.1", "C1.2"]), ("GND", ["C1.2", "R1.2"])])
        merged = capture.merge_pages([p1])
        gnd = next(n for n in merged["nets"] if n["net"] == "GND")
        self.assertEqual(sorted(gnd["pins"]), ["C1.2", "R1.2", "U1.1"])
        self.assertEqual(gnd["degree"], 3)

    def test_pages_provenance_recorded(self):
        """合并结果要自证「数据来自哪几张图」。

        验收目标第 2 条要求生成物带完整溯源（哪张图、哪份规则、哪次快照）。
        合并后没有单一页 uuid，必须显式带页名列表，否则头文件只能写
        「图页: 整张原理图」，评审看不出这是 5 页拼出来的。
        """
        p1 = page([{"designator": "U1", "pins": []}], [("A", ["U1.1"])])
        p2 = page([{"designator": "R1", "pins": []}], [("B", ["R1.1"])])
        merged = capture.merge_pages([p1, p2], ["P1UUID", "P2UUID"])
        self.assertEqual(merged["pages"], ["P1UUID", "P2UUID"])
        self.assertIn("2 页合并", merged["page"])
        self.assertIn("P1UUID", merged["page"])

    def test_pages_provenance_optional(self):
        """老调用方只传 bodies 时行为不变，不能突然多出奇怪的 page 字段。"""
        p1 = page([{"designator": "U1", "pins": []}], [("A", ["U1.1"])])
        merged = capture.merge_pages([p1])
        self.assertNotIn("pages", merged)
        self.assertNotIn("page", merged)

    def test_netlist_muted_propagates(self):
        """任一页网表静音，合并结果就标不可用，不许悄悄放行。"""
        ok = page([{"designator": "U1", "pins": []}], [("A", ["U1.1"])])
        muted = page([{"designator": "U2", "pins": []}], [], netlist=False)
        self.assertFalse(capture.merge_pages([ok, muted])["netlistAvailable"])

    def test_floating_pins_union(self):
        a = page([], [], floating=["U1.3", "U1.4"])
        b = page([], [], floating=["U1.4", "U2.5"])
        merged = capture.merge_pages([a, b])
        self.assertEqual(merged["floatingPins"], ["U1.3", "U1.4", "U2.5"])
        self.assertEqual(merged["floatingPinCount"], 3)

    def test_empty_page_list_returns_empty_snapshot(self):
        merged = capture.merge_pages([])
        self.assertEqual(merged["componentCount"], 0)
        self.assertEqual(merged["netCount"], 0)

    def test_single_page_passthrough(self):
        p1 = page([{"designator": "U1", "pins": []}], [("A", ["U1.1"])])
        merged = capture.merge_pages([p1])
        self.assertEqual(merged["componentCount"], 1)
        self.assertEqual(merged["mergedPages"], 1)


class ListPagesTest(unittest.TestCase):
    def test_parse_doc_ls_output(self):
        """doc ls 的表格里只取 schematic 行，跳过 pcb（含 ★ 标记行）。"""
        output = (
            "    TYPE       NAME                      UUID\n"
            "\u2605   pcb        PCB1                      df51864caabc7fae\n"
            "    schematic  P1                        d9fd695d14e55e82\n"
            "    schematic  P2                        98aa0402a4db6770\n"
        )
        original = capture.run_cli
        capture.run_cli = lambda cli, *a: (0, output)
        try:
            pages = capture.list_schematic_pages("easyeda", "demo")
        finally:
            capture.run_cli = original
        self.assertEqual(pages, ["d9fd695d14e55e82", "98aa0402a4db6770"])

    def test_star_marker_on_any_field(self):
        """★ 标当前激活文档，位置不固定；带 ★ 的行不能被跳过。

        真机踩过：前台正好是 P1 时 ★ 挤在行首，解析漏掉 P1，
        结果只合并 2 页，三层校验多出 12 条假冲突。
        """
        output = (
            "    TYPE       NAME                      UUID\n"
            "\u2605   schematic  P1                        d9fd695d14e55e82\n"
            "    schematic  P2                        98aa0402a4db6770\n"
            "\u2605 schematic P3 3a1098d85b8c5260\n"
        )
        original = capture.run_cli
        capture.run_cli = lambda cli, *a: (0, output)
        try:
            pages = capture.list_schematic_pages("easyeda", "demo")
        finally:
            capture.run_cli = original
        self.assertEqual(pages, ["d9fd695d14e55e82", "98aa0402a4db6770", "3a1098d85b8c5260"])

    def test_doc_ls_failure_returns_empty(self):
        original = capture.run_cli
        capture.run_cli = lambda cli, *a: (1, "boom")
        try:
            pages = capture.list_schematic_pages("easyeda", "demo")
        finally:
            capture.run_cli = original
        self.assertEqual(pages, [])


if __name__ == "__main__":
    unittest.main()