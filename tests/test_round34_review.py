# -*- coding: utf-8 -*-
"""round34：v0.31.1 复审四项缺陷的回归钉。

1. #if 表达式拒绝 ** 与超范围移位、表达式限长，负除法按 C 向零截断；
2. ERC 按键规则不再把裸 SW / 带电感的开关节点当按键网络；
3. 引脚规划成组需求（I2C/SPI/UART）整组分配，不拆半组；
4. 接口地址只认 http/https（explain 侧兜底）。
"""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import erc as erc_mod  # noqa: E402
from pincontract import plan as plan_mod  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.explain import chat_completions  # noqa: E402
from pincontract.ingest import load_snapshot, parse_snapshot  # noqa: E402
from pincontract.lint import _eval_cond  # noqa: E402

FIX = ROOT / "fixtures"
RULES = RuleSet.load(FIX / "pin-rules.json")
CASE1 = FIX / "case1-esp32s3-clean.json"

ESP32_PINS = [
    ("1", "GND", "GND"), ("2", "3V3", "+3V3"), ("4", "IO4", "SW"),
    ("5", "IO5", "SW1"), ("6", "IO6", "JOY_SW"),
]


def _doc(components):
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


def _contract(path=CASE1):
    return build_contract(load_snapshot(path, project="t", page="p"), RULES)


def _limit_spares(contract, keep):
    """只留前 keep 只 spare 脚，其余标成已占用，用来造「空闲脚不够」。"""
    kept = 0
    for ctrl in contract.controllers:
        for pin in ctrl.pins:
            if not pin.spare:
                continue
            if kept < keep:
                kept += 1
            else:
                pin.spare = False


class CondEvalHardeningTest(unittest.TestCase):
    def test_pow_is_rejected(self):
        self.assertIsNone(_eval_cond("if", "2**3", {}))

    def test_pow_cannot_hang(self):
        t0 = time.monotonic()
        self.assertIsNone(_eval_cond("if", "9**9**9", {}))
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_oversize_expression_is_rejected(self):
        self.assertIsNone(_eval_cond("if", "1+" * 600 + "1", {}))

    def test_shift_range_is_bounded(self):
        self.assertIsNone(_eval_cond("if", "1<<100000000", {}))
        self.assertIsNone(_eval_cond("if", "1<<65", {}))
        self.assertTrue(_eval_cond("if", "(1<<4)==16", {}))

    def test_division_truncates_toward_zero(self):
        self.assertTrue(_eval_cond("if", "-3/2 == -1", {}))
        self.assertTrue(_eval_cond("if", "3/-2 == -1", {}))
        self.assertTrue(_eval_cond("if", "7/2 == 3", {}))
        self.assertIsNone(_eval_cond("if", "1/0", {}))

    def test_modulo_follows_c_sign(self):
        self.assertTrue(_eval_cond("if", "-3%2 == -1", {}))
        self.assertTrue(_eval_cond("if", "3%-2 == 1", {}))

    def test_boolean_short_circuit(self):
        self.assertTrue(_eval_cond("if", "1 || 9**9**9", {}))
        self.assertFalse(_eval_cond("if", "0 && 9**9**9", {}))
        self.assertTrue(_eval_cond("if", "!0", {}))
        self.assertFalse(_eval_cond("if", "!(1)", {}))


class ErcSwitchingNodeTest(unittest.TestCase):
    def _issues(self, extra):
        snap = parse_snapshot(_doc([
            ("U1", "ESP32-S3-WROOM-1", "RF_Module:ESP32-S3-WROOM-1", ESP32_PINS),
            *extra,
        ]), project="t")
        return erc_mod.check_erc(snap)

    def test_bare_sw_with_inductor_is_not_a_key(self):
        issues = self._issues([
            ("L1", "10uH", "IND", [("1", "1", "SW"), ("2", "2", "+3V3")]),
        ])
        self.assertFalse(any(i.code == "ERC_KEY_NO_PULL" and i.subject == "SW" for i in issues))

    def test_bare_sw_without_inductor_is_not_a_key(self):
        """裸 SW 名字本身就不认（只认 SW 后带数字/下划线），与是否有电感无关。"""
        issues = self._issues([
            ("J1", "Conn", "CONN", [("1", "1", "SW"), ("2", "2", "GND")]),
        ])
        self.assertFalse(any(i.code == "ERC_KEY_NO_PULL" and i.subject == "SW" for i in issues))

    def test_sw1_key_network_still_warned(self):
        issues = self._issues([
            ("SW1", "SW_Push", "SW", [("1", "1", "SW1"), ("2", "2", "GND")]),
        ])
        self.assertTrue(any(i.code == "ERC_KEY_NO_PULL" and i.subject == "SW1" for i in issues))

    def test_suffix_sw_name_is_not_matched(self):
        issues = self._issues([
            ("SW2", "SW_Push", "SW", [("1", "1", "JOY_SW"), ("2", "2", "GND")]),
        ])
        self.assertFalse(any(i.code == "ERC_KEY_NO_PULL" and i.subject == "JOY_SW" for i in issues))


class PlanGroupedTest(unittest.TestCase):
    def test_i2c_not_half_assigned_with_one_spare(self):
        c = _contract()
        _limit_spares(c, 1)
        out = plan_mod.plan_pins(c, [{"kind": "I2C", "count": 1}])
        self.assertEqual(out["assignments"], [])
        self.assertEqual(out["summary"]["assigned"], 0)
        self.assertEqual(out["summary"]["shortage"], 2)
        self.assertTrue(any("不拆半" in n for n in out["summary"]["notes"]))

    def test_i2c_full_pair_gets_same_group(self):
        c = _contract()
        _limit_spares(c, 2)
        out = plan_mod.plan_pins(c, [{"kind": "I2C", "count": 1}])
        self.assertEqual(out["summary"]["assigned"], 2)
        self.assertEqual(out["summary"]["shortage"], 0)
        self.assertEqual({a["group"] for a in out["assignments"]}, {"第 1 路"})

    def test_i2c_two_routes_need_four_spares(self):
        c = _contract()
        _limit_spares(c, 3)
        out = plan_mod.plan_pins(c, [{"kind": "I2C", "count": 2}])
        self.assertEqual(out["summary"]["assigned"], 2)
        self.assertEqual(out["summary"]["shortage"], 2)
        self.assertEqual({a["group"] for a in out["assignments"]}, {"第 1 路"})
        self.assertTrue(any("只凑得出 1 路（2 只）" in n for n in out["summary"]["notes"]))

    def test_single_pin_shortage_keeps_old_behaviour(self):
        c = _contract()
        _limit_spares(c, 1)
        out = plan_mod.plan_pins(c, [{"kind": "LED", "count": 3}])
        self.assertEqual(out["summary"]["assigned"], 1)
        self.assertTrue(any("只分到 1 只" in n for n in out["summary"]["notes"]))


class ExplainSchemeTest(unittest.TestCase):
    def test_non_http_scheme_rejected_before_network(self):
        with self.assertRaises(RuntimeError) as ctx:
            chat_completions("file:///tmp", "k", "m", "s", "u")
        self.assertIn("只认 http/https", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
