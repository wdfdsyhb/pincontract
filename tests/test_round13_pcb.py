"""round13：机械焊盘降级 + PCB 文档自动发现。

背景：真实板子上安装孔（MH1/MP2/NP3）常被铜皮挂到 GND，原理图不画这些脚，
旧逻辑会报 PCB_NET_MEMBER_MISMATCH error 卡 CI——评审实测这是最常见的假阳性。
取舍：纯机械差异降 info；与真差异混合时 error 只按真实成员报，机械焊盘附注。
"""

from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

from pincontract import capture as cap  # noqa: E402
from build_fixtures import CASE2  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.pcbcheck import _is_mechanical_pad, compare_pcb  # noqa: E402


def snap_with_pcb(pcb_nets, sch_extra=None, sch_component=None):
    doc = json.loads(json.dumps(CASE2))
    if sch_extra:
        for net in doc["result"]["nets"]:
            net["pins"].extend(sch_extra.get(net["net"], []))
    if sch_component:
        desig, net = sch_component
        doc["result"]["components"].append({
            "designator": desig, "primitiveId": "prim-" + desig,
            "componentType": "part", "name": "MountingHole",
            "pins": [{"number": "1", "name": "", "net": net}],
        })
    doc["result"]["pcb"] = {
        "available": True,
        "boardName": "demo",
        "nets": [
            {"net": n, "pins": p, "degree": len(p)} for n, p in pcb_nets
        ],
    }
    return parse_snapshot(doc)


def pcb_mirror(snap):
    return [(n.net, sorted(n.pins)) for n in snap.nets]


class MechanicalPadTest(unittest.TestCase):
    """板上多出的机械焊盘不算连接差异。"""

    def setUp(self):
        self.snap = parse_snapshot(json.loads(json.dumps(CASE2)))
        self.net = self.snap.nets[0].net

    def _with_extra(self, extra_key):
        nets = pcb_mirror(self.snap)
        return [(n, p + [extra_key] if n == self.net else p) for n, p in nets]

    def test_pure_mechanical_difference_is_info(self):
        """只有机械焊盘差异：info，且不再报 member mismatch。"""
        conflicts = compare_pcb(snap_with_pcb(self._with_extra("MH1.1")))
        codes = [c.code for c in conflicts]
        self.assertIn("PCB_EXTRA_MECHANICAL_PAD", codes)
        self.assertNotIn("PCB_NET_MEMBER_MISMATCH", codes)
        target = next(c for c in conflicts if c.code == "PCB_EXTRA_MECHANICAL_PAD")
        self.assertEqual(target.severity, "info")
        self.assertIn("MH1.1", target.message)
        self.assertIn("不算连接差异", target.message)

    def test_mp_and_np_prefixes_also_mechanical(self):
        for key in ("MP2.1", "NP3.4"):
            conflicts = compare_pcb(snap_with_pcb(self._with_extra(key)))
            codes = [c.code for c in conflicts]
            self.assertIn("PCB_EXTRA_MECHANICAL_PAD", codes, key)
            self.assertNotIn("PCB_NET_MEMBER_MISMATCH", codes, key)

    def test_mixed_difference_reports_real_members_only(self):
        """机械焊盘 + 真多脚：error 只按真实成员报，机械焊盘附注。"""
        nets = []
        for n, p in pcb_mirror(self.snap):
            if n == self.net:
                p = p + ["MH1.1", "X9.1"]
            nets.append((n, p))
        conflicts = compare_pcb(snap_with_pcb(nets))
        target = next(c for c in conflicts if c.code == "PCB_NET_MEMBER_MISMATCH")
        self.assertEqual(target.severity, "error")
        self.assertIn("X9.1", target.message)
        self.assertIn("另有机械焊盘 MH1.1", target.message)
        # 机械焊盘不能混进「板上多」那一串里当真实成员
        self.assertNotIn("板上多 MH1.1", target.message)

    def test_schematic_side_mechanical_pad_still_error(self):
        """原理图有、板上没有的机械脚仍是 error：板上孔没连平面是真发现。

        注意原理图侧必须真有 MH1 这个器件：只有网表写 MH1.1 而没有器件的，
        现在会被 ingest 当幽灵成员剔除（NET_MEMBER_GHOST），那属于坏数据，
        不是「图上画了孔、板上没连」。
        """
        nets = pcb_mirror(self.snap)
        snap = snap_with_pcb(nets, sch_extra={self.net: ["MH1.1"]}, sch_component=("MH1", self.net))
        conflicts = compare_pcb(snap)
        target = next(c for c in conflicts if c.code == "PCB_NET_MEMBER_MISMATCH")
        self.assertEqual(target.severity, "error")
        self.assertIn("板上缺 MH1.1", target.message)

    def test_is_mechanical_pad_matcher(self):
        for key in ("MH1.1", "MP2.3", "NP10.A1", "mh7.2"):
            self.assertTrue(_is_mechanical_pad(key), key)
        for key in ("R1.1", "U1.7", "MHX1.1", "MH1", "J2.A1"):
            self.assertFalse(_is_mechanical_pad(key), key)


class ListPcbDocsTest(unittest.TestCase):
    """--with-pcb 不再依赖前景页，从 doc ls 自动发现 PCB 文档。"""

    # doc ls 真实行格式：type name uuid（见 docs/NEXT.md 的 pcb PCB1 / schematic P1 <uuid>）
    DOC_LS = (
        "schematic P1 uuid-sch-1\n"
        "★ schematic P2 uuid-sch-2\n"
        "pcb demo-board uuid-pcb-main\n"
        "schematic P3 uuid-sch-3\n"
    )

    def test_parses_pcb_lines_only(self):
        with mock.patch.object(cap, "run_cli", lambda *a, **k: (0, self.DOC_LS)):
            self.assertEqual(cap.list_pcb_docs("easyeda.exe", None), ["uuid-pcb-main"])

    def test_star_marker_does_not_hide_active_pcb(self):
        text = "★ pcb demo-board uuid-pcb-live\nschematic P1 uuid-sch-1\n"
        with mock.patch.object(cap, "run_cli", lambda *a, **k: (0, text)):
            self.assertEqual(cap.list_pcb_docs("easyeda.exe", None), ["uuid-pcb-live"])

    def test_cli_failure_returns_empty(self):
        with mock.patch.object(cap, "run_cli", lambda *a, **k: (1, "")):
            self.assertEqual(cap.list_pcb_docs("easyeda.exe", None), [])

    def test_project_flag_passed_through(self):
        seen = {}

        def fake(cli, *args):
            seen["args"] = args
            return 0, ""

        with mock.patch.object(cap, "run_cli", fake):
            cap.list_pcb_docs("easyeda.exe", "demo-proj")
        self.assertIn("--project", seen["args"])
        self.assertIn("demo-proj", seen["args"])


class ErrorTableTest(unittest.TestCase):
    """新码要能 errors 查到，码表总数同步。"""

    def test_code_listed_and_counted(self):
        buf = io.StringIO()
        real = sys.stdout
        sys.stdout = buf
        try:
            rc = main(["errors", "--code", "PCB_EXTRA_MECHANICAL_PAD"])
        finally:
            sys.stdout = real
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("PCB_EXTRA_MECHANICAL_PAD", out)
        self.assertIn("图板对账", out)

    def test_table_has_50_codes(self):
        from pincontract.errors import _TABLE
        # 45 → 46（第十八轮 FIRMWARE_CONDITIONAL_DEFINE）
        # 46 → 50（第十九轮：DUPLICATE_DESIGNATOR_NO_ID / NET_MEMBER_GHOST /
        #          PCB_EXTRA_TEST_PAD / COMP_METADATA_CHANGED）
        # 50 → 51（第二十六轮：FIRMWARE_PIN_UNRESOLVED——规则缺口不再猜脚号）
        # 51 → 53（第二十六轮：HEADER_NOT_FOUND / HEADER_NO_SIGNAL——排针侧契约）
        # 53 → 63（第三十一轮：审计 18 条落地。快照摄取 +1 NET_PIN_DESYNC、
        #          契约生成 +1 HEADER_PORT_NOT_RECOGNIZED、固件校验 +1 DUPLICATE_MACRO_ACROSS_FILES、
        #          新阶段「改版对比」+7 COMP_ADDED/COMP_REMOVED/COMP_REPLACED/PIN_ADDED/
        #          PIN_REMOVED/PIN_NET_CHANGED/UNATTRIBUTED）
        # 63 → 64（第三十二轮：复审修复。FAMILY_UNCOVERED——未覆盖家族不再被
        #          别的家族规则误配走，契约里明确报出来）
        # 65 → 69（第三十三轮：新阶段「电气规则」+ ERC_LED_NO_RESISTOR / ERC_I2C_NO_PULLUP /
        #          ERC_KEY_NO_PULL / ERC_RAIL_VOLTAGE_MISMATCH）
        self.assertEqual(len(_TABLE), 69)


if __name__ == "__main__":
    unittest.main()