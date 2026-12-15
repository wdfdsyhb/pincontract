"""不变量测试：跨夹具、跨命令的硬性质，不是某一个案例的输出。

复审建议的三条（不加依赖，纯循环）：
  1. gen → check 对所有「能生成」的夹具恒为 0 冲突（case7 曾因家族规则被排他
     挡掉而 0 可分配脚、check 报「扫到 0 个引脚宏」——这类退化靠单例测试挡不住）
  2. fix 幂等：连续 --apply 两次，第二次 0 改动
  3. compat(c, c) 恒 PATCH；plan 分配结果两两不重叠

夹具里 case3/case3-netlist-muted/case4 是「故意坏」的：gen 非 0 或 check 判红
是它们的预期，不进第 1 条的 clean 集合。
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import cli  # noqa: E402
from pincontract.compat import compare_contracts  # noqa: E402
from pincontract.contract import Contract  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot  # noqa: E402
from pincontract.plan import parse_needs, plan_pins  # noqa: E402

FIX = ROOT / "fixtures"
FW = FIX / "firmware"
RULES_PATH = FIX / "pin-rules.json"

# 能生成契约且固件自洽（gen → check 应 0 冲突）的夹具
CLEAN = [
    "case1-esp32s3-clean.json",
    "case2-esp32s3-repin.json",
    "case5-stm32f103.json",
    "case6-suffix-pins.json",
    "case7-nrf52840.json",
    "case8-stc89.json",
    "case9-renesas-ra4m1.json",
    "case10-pic18f45k22.json",
    "case11-renesas-ra6m-port10.json",
    "case12-renesas-rule-gap.json",
    "live-esp32s3-led.json",
]


def _quiet(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class GenCheckInvariantTest(unittest.TestCase):
    def test_all_generatable_fixtures_are_clean_after_gen(self):
        for name in CLEAN:
            with self.subTest(fixture=name):
                snap = FIX / name
                with tempfile.TemporaryDirectory() as tmp:
                    header = Path(tmp) / "board_pins.h"
                    gen_code, gen_out, gen_err = _quiet([
                        "gen", str(snap), "-o", str(header),
                    ])
                    self.assertEqual(gen_code, 0, gen_out + gen_err)
                    check_code, out, err = _quiet([
                        "check", str(snap), "--firmware", str(header),
                    ])
                    self.assertEqual(check_code, 0, out + err)
                    self.assertIn("0 条差异", out)
                    self.assertIn("扫了", out)

    def test_gen_assigns_gpio_for_every_covered_fixture(self):
        # 「0 条差异」也可能是扫了 0 个宏（case7 的退化）；这里同时要求
        # 生成的头文件里真的有可分配脚。
        rules = RuleSet.load(RULES_PATH)
        for name in CLEAN:
            with self.subTest(fixture=name):
                snap = load_snapshot(str(FIX / name), project=None, page=None)
                contract = build_contract(snap, rules)
                assignable = sum(1 for c in contract.controllers for p in c.pins if p.assignable)
                self.assertGreater(assignable, 0, "{} 一个可分配脚都没推出来".format(name))


class FixIdempotentTest(unittest.TestCase):
    def test_second_apply_is_noop(self):
        # 漂移固件（case2 对 esp32s3-drift）第一次 --apply 修完，第二次必须 0 改动
        src = FW / "esp32s3-drift"
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp) / "fw"
            shutil.copytree(src, fw)
            argv = ["fix", str(FIX / "case2-esp32s3-repin.json"), "--firmware", str(fw), "--apply"]
            two, out1, err1 = _quiet(argv)
            self.assertEqual(two, 0, out1 + err1)
            again, out2, err2 = _quiet(argv)
            self.assertEqual(again, 0, out2 + err2)
            self.assertIn("没有可自动修的引脚号", out2)
            # 修完再 check：rc 0，error 归零（case2 固件里本来就有两条
            # 点到保留脚/空闲脚的 WARN，那是夹具自带的，不是 fix 该修的）
            three, out3, err3 = _quiet(["check", str(FIX / "case2-esp32s3-repin.json"),
                                        "--firmware", str(fw)])
            self.assertEqual(three, 0, out3 + err3)
            self.assertNotIn("[ERROR]", out3)

    def test_first_apply_reports_no_second_apply_needed(self):
        # dry-run 第一次 rc=3（有得改），apply 后 dry-run rc=0（没得改）
        src = FW / "esp32s3-drift"
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp) / "fw"
            shutil.copytree(src, fw)
            before, _, _ = _quiet(["fix", str(FIX / "case2-esp32s3-repin.json"), "--firmware", str(fw)])
            self.assertEqual(before, 3)
            _quiet(["fix", str(FIX / "case2-esp32s3-repin.json"), "--firmware", str(fw), "--apply"])
            after, out, _ = _quiet(["fix", str(FIX / "case2-esp32s3-repin.json"), "--firmware", str(fw)])
            self.assertEqual(after, 0, out)


class CompatInvariantTest(unittest.TestCase):
    def test_compat_of_contract_with_itself_is_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Path(tmp) / "c.json"
            code, out, err = _quiet(["gen", str(FIX / "case1-esp32s3-clean.json"), "--json", str(j)])
            self.assertEqual(code, 0, out + err)
            doc = Contract.from_dict(json.loads(j.read_text(encoding="utf-8")))
            rep = compare_contracts(doc, doc)
            self.assertEqual(rep["verdict"], "PATCH")
            self.assertEqual(rep["summary"]["breaking"], 0)
            self.assertEqual(rep["summary"]["additive"], 0)
            self.assertEqual(rep["summary"]["total"], 0)

    def test_compat_is_antisymmetric_on_breaking_direction(self):
        # case1 → case2 是重编号：正向 BREAKING，反向也是 BREAKING（改回旧编号同样会断）
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.json"
            b = Path(tmp) / "b.json"
            _quiet(["gen", str(FIX / "case1-esp32s3-clean.json"), "--json", str(a)])
            _quiet(["gen", str(FIX / "case2-esp32s3-repin.json"), "--json", str(b)])
            old = Contract.from_dict(json.loads(a.read_text(encoding="utf-8")))
            new = Contract.from_dict(json.loads(b.read_text(encoding="utf-8")))
            rep = compare_contracts(old, new)
            self.assertEqual(rep["verdict"], "BREAKING")
            back = compare_contracts(new, old)
            self.assertEqual(back["verdict"], "BREAKING")


class PlanInvariantTest(unittest.TestCase):
    def test_assignments_do_not_overlap(self):
        snap = load_snapshot(str(FIX / "case1-esp32s3-clean.json"), project=None, page=None)
        rules = RuleSet.load(RULES_PATH)
        contract = build_contract(snap, rules)
        needs = parse_needs("LED:2,KEY:1,I2C:1")
        payload = plan_pins(contract, needs)
        locs = [(a["designator"], a["pin"]) for a in payload["assignments"]]
        self.assertEqual(len(locs), len(set(locs)), "同一只脚被分了两次")
        self.assertEqual(len(locs), 5)  # LED:2 + KEY:1 + I2C:2

    def test_assignments_are_in_contract_spare_pins(self):
        snap = load_snapshot(str(FIX / "case1-esp32s3-clean.json"), project=None, page=None)
        rules = RuleSet.load(RULES_PATH)
        contract = build_contract(snap, rules)
        spare = set()
        for ctrl in contract.controllers:
            for p in ctrl.pins:
                if p.spare:
                    spare.add((ctrl.designator, p.number))
        payload = plan_pins(contract, parse_needs("LED:2,KEY:1"))
        for a in payload["assignments"]:
            self.assertIn((a["designator"], a["pin"]), spare)

    def test_plan_is_deterministic(self):
        snap = load_snapshot(str(FIX / "case1-esp32s3-clean.json"), project=None, page=None)
        rules = RuleSet.load(RULES_PATH)
        contract = build_contract(snap, rules)
        p1 = plan_pins(contract, parse_needs("LED:2,KEY:1,I2C:1"))
        p2 = plan_pins(contract, parse_needs("LED:2,KEY:1,I2C:1"))
        self.assertEqual(p1["assignments"], p2["assignments"])


if __name__ == "__main__":
    unittest.main()