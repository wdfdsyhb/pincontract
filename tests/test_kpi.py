"""引脚预算 KPI 统计卡测试：数值正确、分母为 0 不崩、HTML 仍自包含。"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pincontract import report_html  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot  # noqa: E402

FIX = ROOT / "fixtures"
CASE1 = FIX / "case1-esp32s3-clean.json"
RULES = RuleSet.load(FIX / "pin-rules.json")


def _doc():
    return build_contract(load_snapshot(CASE1), RULES).to_dict()


def _stat_cards(page: str) -> list[str]:
    """按 .stat 开标签切出每张卡，方便按值定位，不被同名数字干扰。"""
    return re.findall(r'<div class="stat[^"]*"><b>(.*?)</b><span>(.*?)</span></div>', page)


def _value_of(cards: list[str], label: str) -> str:
    hits = [value for value, name in cards if label in name]
    assert len(hits) == 1, (label, hits)
    return hits[0]


class PinBudgetKpiTest(unittest.TestCase):
    def test_kpi_values_follow_summary(self):
        doc = _doc()
        s = doc["summary"]
        page = report_html.render_html(doc)
        cards = _stat_cards(page)
        # case1 样本：assignablePins=4, sparePins=14 —— 总可用 18，分母=4+14。
        self.assertEqual(_value_of(cards, "IO 使用率"), "4/18")
        ratio = f"{s['sparePins'] / (s['assignablePins'] + s['sparePins']):.0%}"
        self.assertEqual(_value_of(cards, "保留脚占比"), ratio)
        self.assertEqual(_value_of(cards, "未解析（unresolved）"), str(s["unresolved"]))

    def test_io_usage_denominator_is_assignable_plus_spare(self):
        doc = _doc()
        doc["summary"]["assignablePins"] = 20
        doc["summary"]["sparePins"] = 6
        doc["summary"]["unresolved"] = 3
        page = report_html.render_html(doc)
        cards = _stat_cards(page)
        # assignable=20 spare=6 -> 总可用 26；使用率 20/26，保留占比 6/26。
        self.assertEqual(_value_of(cards, "IO 使用率"), "20/26")
        self.assertEqual(_value_of(cards, "保留脚占比"), "23%")
        self.assertEqual(_value_of(cards, "未解析（unresolved）"), "3")

    def test_zero_denominator_shows_na_without_crash(self):
        doc = _doc()
        doc["summary"]["assignablePins"] = 0
        doc["summary"]["sparePins"] = 0
        doc["summary"]["unresolved"] = 0
        page = report_html.render_html(doc)
        cards = _stat_cards(page)
        self.assertEqual(_value_of(cards, "IO 使用率"), "0/0")  # 分母=0+0，不崩
        self.assertEqual(_value_of(cards, "保留脚占比"), "n/a")
        self.assertEqual(_value_of(cards, "未解析（unresolved）"), "0")

    def test_kpi_uses_existing_stats_style_and_keeps_original_cards(self):
        page = report_html.render_html(_doc())
        self.assertIn("<h2>引脚预算 KPI</h2>", page)
        self.assertIn('<div class="kpi">', page)
        self.assertIn(".stats{display:grid", page)
        self.assertNotIn(".kpi{", page)  # 不另起样式，沿用现有 .stats/.stat
        cards = _stat_cards(page)
        # 原卡标签是精确文本「未解析」；KPI 卡是「未解析（unresolved）」，不能混。
        original_labels = ("主控", "可分配脚", "已接信号", "空闲脚", "未解析")
        for original in original_labels:
            self.assertTrue(any(name == original for _, name in cards), original)

    def test_page_stays_self_contained(self):
        page = report_html.render_html(_doc())
        self.assertIn("<!doctype html>", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        low = page.lower()
        for external in ("<script src", "<link", "src=\"http"):
            self.assertNotIn(external, low)


if __name__ == "__main__":
    unittest.main()
