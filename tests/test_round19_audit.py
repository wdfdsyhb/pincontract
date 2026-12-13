"""round19：第三轮评审（m28652）的问题回归。

这轮的重点不是单个 bug，而是「517 条测试给了错误信心」——
每条测试都只测了最窄的那一种形态，正好绕开 bug。所以这里的每条用例
都刻意用真实会出现的写法，而不是最省事的写法：

- 证据链：CI 校验的必须是代码真正写出的那一份，不是停在旧版本的文件
- 元数据回填被当成换料：supplierId 从空变 C123、占位符变真名
- 溯源：单页 / 多页都要把 project 与 page 写进快照正文
- 数据完整性：幽灵网络成员、畸形 pcb 块、空 primitiveId 重复位号
- 板侧测试点：GND 上多一个 TP1 不该把整块板判红
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

import capture as cap  # noqa: E402
from build_fixtures import CASE1  # noqa: E402
from pincontract import impact as impact_mod  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import IngestError, parse_snapshot  # noqa: E402
from pincontract.lint import Conflict  # noqa: E402
from pincontract.pcbcheck import compare_pcb  # noqa: E402
from pincontract.schdiff import diff_snapshots  # noqa: E402

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")


def doc_of(case=CASE1):
    return json.loads(json.dumps(case))


def snap_of(doc):
    return parse_snapshot(doc)


def codes_of(changes):
    return [c.code for c in changes]


_MISSING = object()


class MetadataIsNotReplacement(unittest.TestCase):
    """capture.enrich_names 会回填 supplierId 与真名；那不是换料。

    以前 diff 把 supplierId 从空变成 C123 也算 COMP_REPLACED，
    一次「没回填 vs 回填」的对照能把整块板的器件全报成替换。
    """

    def test_supplier_filled_is_metadata_only(self):
        old = snap_of(doc_of())
        new_doc = doc_of()
        for c in new_doc["result"]["components"]:
            c["supplierId"] = "C2913203"
        changes = diff_snapshots(old, snap_of(new_doc))
        self.assertNotIn("COMP_REPLACED", codes_of(changes))
        meta = [c for c in changes if c.code == "COMP_METADATA_CHANGED"]
        self.assertTrue(meta)
        self.assertIn("不算换料", meta[0].message)

    def test_placeholder_name_to_real_name_is_metadata(self):
        new_doc = doc_of()
        target = new_doc["result"]["components"][0]
        old_doc = doc_of()
        old_doc["result"]["components"][0]["name"] = "={Manufacturer Part}"
        target["name"] = "ESP32-S3-WROOM-1-N8R8"
        changes = diff_snapshots(snap_of(old_doc), snap_of(new_doc))
        self.assertNotIn("COMP_REPLACED", codes_of(changes))
        self.assertIn("COMP_METADATA_CHANGED", codes_of(changes))

    def test_real_name_to_other_real_name_is_replacement(self):
        old = snap_of(doc_of())
        new_doc = doc_of()
        for c in new_doc["result"]["components"]:
            if c.get("designator") == "U1":
                c["name"] = "ESP32-S3-WROOM-1-N16R8"
        changes = diff_snapshots(old, snap_of(new_doc))
        replaced = [c for c in changes if c.code == "COMP_REPLACED"]
        self.assertEqual([c.designator for c in replaced], ["U1"])

    def test_footprint_change_alone_is_replacement(self):
        old = snap_of(doc_of())
        new_doc = doc_of()
        for c in new_doc["result"]["components"]:
            if c.get("designator") == "U1":
                c["footprint"] = "RF_Module:OTHER"
        changes = diff_snapshots(old, snap_of(new_doc))
        self.assertIn("COMP_REPLACED", codes_of(changes))


class EmptyFirmwareListIsNotClean(unittest.TestCase):
    """库调用传 firmware_pins=[] 时不能写「没有新冲突」。"""

    def test_empty_list_marks_unscanned(self):
        rep = impact_mod.analyse(snap_of(doc_of()), snap_of(doc_of()), RULES,
                                 firmware_pins=[])
        self.assertFalse(rep.firmware_scanned)
        text = impact_mod.render_markdown(rep, old_label="a", new_label="b", firmware="fw")
        self.assertNotIn("改版没有引入新的固件冲突", text)
        self.assertIn("未核对", text)

    def test_none_means_no_firmware_given(self):
        rep = impact_mod.analyse(snap_of(doc_of()), snap_of(doc_of()), RULES)
        self.assertIsNone(rep.firmware_scanned)


class ProvenanceStamped(unittest.TestCase):
    """快照必须自证来自哪个工程、哪一页。"""

    def test_stamp_writes_both_fields(self):
        body = {"components": []}
        cap.stamp_provenance(body, "demo-proj", "P1")
        self.assertEqual(body["project"], "demo-proj")
        self.assertEqual(body["page"], "P1")

    def test_stamp_does_not_invent_values(self):
        body = {}
        cap.stamp_provenance(body, None, None)
        self.assertNotIn("project", body)
        self.assertNotIn("page", body)

    def test_ingest_reads_stamped_fields(self):
        doc = doc_of()
        doc["result"]["project"] = "demo-proj"
        doc["result"]["page"] = "P2"
        snap = snap_of(doc)
        self.assertEqual(snap.project, "demo-proj")
        self.assertEqual(snap.page, "P2")

    def _run_capture(self, argv):
        """capture.main() 读 sys.argv（它是脚本入口，不是 CLI 子命令）。"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["capture.py"] + argv):
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    code = cap.main()
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_multi_page_keeps_context_and_project(self):
        """--all-pages 不带 --project 时也不能把工程名丢成 "-"。"""
        pages = {
            "uuid-p1": {"result": {"componentCount": 1,
                                   "components": [{"designator": "U1", "primitiveId": "p1",
                                                   "pins": [{"number": "1", "name": "GND",
                                                             "net": "GND"}]}],
                                   "nets": [{"net": "GND", "pins": ["U1.1"], "degree": 1}],
                                   "netlistAvailable": True},
                         "context": {"documentUuid": "uuid-p1", "projectName": "demo-proj"}},
        }

        def fake(cli, *cmd):
            if cmd and cmd[0] == "doc":
                return 0, "schematic P1 uuid-p1\n"
            if cmd and cmd[0] == "sch" and "read" in cmd:
                return 0, json.dumps(pages[cmd[-1]])
            return 0, json.dumps({"result": {"components": []}})

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "snap.json"
            # find_cli 也要挡：CI 机器上没装 easyeda，不挡会在 main() 开头
            # 就 SystemExit("找不到 easyeda CLI")，测试红得莫名其妙。
            with mock.patch.object(cap, "gate", lambda cli: None), \
                    mock.patch.object(cap, "find_cli", lambda: "easyeda"), \
                    mock.patch.object(cap, "run_cli", fake):
                rc, out, err = self._run_capture(
                    ["--all-pages", "--out", str(target)])
            self.assertEqual(rc, 0, out + err)
            written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(written["context"]["projectName"], "demo-proj")
        # merge_pages 给的是「N 页合并：uuid」这种溯源标签；关键是不能是裸 uuid
        self.assertIn("页合并", written["result"]["page"])
        self.assertNotEqual(written["result"]["page"], "uuid-p1")
        snap = snap_of(written)
        self.assertEqual(snap.project, "demo-proj")


class NetlistFlagShapes(unittest.TestCase):
    """netlistAvailable 只测布尔 False 是不够的：真实输出里它还会是
    "false" 字符串、0、甚至整个字段缺失。三种都必须判静音，不能放行。
    """

    def _page(self, flag):
        body = {"componentCount": 1,
                "components": [{"designator": "U1", "pins": []}],
                "nets": [{"net": "A", "pins": ["U1.1"], "degree": 1}]}
        if flag is not _MISSING:
            body["netlistAvailable"] = flag
        return body

    def test_string_false_is_muted(self):
        self.assertFalse(cap.merge_pages([self._page("false")])["netlistAvailable"])

    def test_int_zero_is_muted(self):
        self.assertFalse(cap.merge_pages([self._page(0)])["netlistAvailable"])

    def test_missing_field_is_muted(self):
        self.assertFalse(cap.merge_pages([self._page(_MISSING)])["netlistAvailable"])

    def test_garbage_flag_is_muted(self):
        self.assertFalse(cap.merge_pages([self._page("maybe")])["netlistAvailable"])

    def test_string_true_is_accepted(self):
        self.assertTrue(cap.merge_pages([self._page("true")])["netlistAvailable"])


class GhostNetMember(unittest.TestCase):
    """网表里的成员必须真在该器件的脚上。"""

    def _doc_with_ghost(self):
        doc = doc_of()
        doc["result"]["nets"].append({
            "net": "GHOST_NET", "pins": ["U1.99"], "degree": 1, "isGlobal": False,
        })
        return doc

    def test_ghost_member_dropped_and_reported(self):
        snap = snap_of(self._doc_with_ghost())
        ghosts = [d for d in snap.dropped if d.get("kind") == "net_member"]
        self.assertEqual(len(ghosts), 1)
        self.assertEqual(ghosts[0]["net"], "GHOST_NET")
        self.assertEqual(ghosts[0]["pins"], ["U1.99"])

    def test_ghost_net_does_not_reach_pcb_check(self):
        """剔除后不能拿一份「契约里没有、板上却有」的矛盾成员去对账。"""
        snap = snap_of(self._doc_with_ghost())
        self.assertNotIn("GHOST_NET", {n.net for n in snap.nets})

    def test_contract_surfaces_warning(self):
        con = build_contract(snap_of(self._doc_with_ghost()), RULES)
        warn = [i for i in con.issues if i.code == "NET_MEMBER_GHOST"]
        self.assertTrue(warn)
        self.assertEqual(warn[0].severity, "warn")
        self.assertIn("U1.99", warn[0].message)


class MalformedPcbBlock(unittest.TestCase):
    """"pcb": "oops" 必须当「抓了没抓到」，不能静默当没启用。"""

    def test_string_block_is_capture_failure(self):
        doc = doc_of()
        doc["result"]["pcb"] = "oops"
        snap = snap_of(doc)
        self.assertFalse(snap.pcb_available)
        self.assertTrue(snap.raw.get("pcbCaptureFailed"))
        conflicts = compare_pcb(snap)
        self.assertTrue(any(c.code == "PCB_CAPTURE_FAILED" and c.severity == "error"
                            for c in conflicts))

    def test_list_block_is_capture_failure(self):
        doc = doc_of()
        doc["result"]["pcb"] = []
        snap = snap_of(doc)
        self.assertTrue(snap.raw.get("pcbCaptureFailed"))

    def test_absent_block_is_not_failure(self):
        snap = snap_of(doc_of())
        self.assertFalse(snap.raw.get("pcbCaptureFailed"))
        self.assertEqual(compare_pcb(snap), [])


class DuplicateWithoutIdentity(unittest.TestCase):
    """两边都没有 primitiveId 时，空 == 空 不能当「同一器件」。"""

    def test_both_empty_ids_rejected(self):
        doc = doc_of()
        comps = doc["result"]["components"]
        dup = json.loads(json.dumps(comps[0]))
        dup["primitiveId"] = ""
        comps[0]["primitiveId"] = ""
        comps.append(dup)
        with self.assertRaises(IngestError) as ctx:
            snap_of(doc)
        self.assertEqual(ctx.exception.code, "DUPLICATE_DESIGNATOR_NO_ID")

    def test_same_non_empty_id_still_merges(self):
        doc = doc_of()
        comps = doc["result"]["components"]
        dup = json.loads(json.dumps(comps[0]))
        dup["pins"] = [{"number": "999", "name": "X", "net": None}]
        comps.append(dup)
        snap = snap_of(doc)
        self.assertTrue(any(d.get("kind") == "duplicate_merged" for d in snap.dropped))


class TestPadIsNotMismatch(unittest.TestCase):
    """GND 上多一个测试点是常规做法，不该把整块板判红。"""

    def _snap_with_extra(self, extra):
        doc = doc_of()
        sch_nets = doc["result"]["nets"]
        pcb_nets = [(n["net"], list(n["pins"])) for n in sch_nets]
        target = sch_nets[0]["net"]
        pcb_nets = [(n, p + [extra] if n == target else p) for n, p in pcb_nets]
        doc["result"]["pcb"] = {
            "available": True,
            "nets": [{"net": n, "pins": p, "degree": len(p)} for n, p in pcb_nets],
        }
        return snap_of(doc)

    def test_test_point_is_info(self):
        conflicts = compare_pcb(self._snap_with_extra("TP1.1"))
        codes = [c.code for c in conflicts]
        self.assertIn("PCB_EXTRA_TEST_PAD", codes)
        self.assertNotIn("PCB_NET_MEMBER_MISMATCH", codes)
        target = next(c for c in conflicts if c.code == "PCB_EXTRA_TEST_PAD")
        self.assertEqual(target.severity, "info")

    def test_fiducial_and_ft_also_ignored(self):
        for key in ("FID2.1", "FT3.1"):
            conflicts = compare_pcb(self._snap_with_extra(key))
            self.assertNotIn("PCB_NET_MEMBER_MISMATCH", [c.code for c in conflicts], key)

    def test_real_extra_member_still_error(self):
        """放行测试点不能顺手放过真实多出来的脚。"""
        conflicts = compare_pcb(self._snap_with_extra("X9.1"))
        self.assertIn("PCB_NET_MEMBER_MISMATCH", [c.code for c in conflicts])


class NewCodesAreQueryable(unittest.TestCase):
    def test_new_codes_documented(self):
        from pincontract import errors
        for code in ("COMP_METADATA_CHANGED", "DUPLICATE_DESIGNATOR_NO_ID",
                     "NET_MEMBER_GHOST", "PCB_EXTRA_TEST_PAD"):
            self.assertIsNotNone(errors.find(code), code)

    def test_metadata_change_has_no_phase_claim_issue(self):
        """COMP_METADATA_CHANGED 是 diff 层提示，不该被当成错误卡 CI。"""
        old = snap_of(doc_of())
        new_doc = doc_of()
        for c in new_doc["result"]["components"]:
            c["supplierId"] = "C1"
        changes = [c for c in diff_snapshots(old, snap_of(new_doc))
                   if c.code == "COMP_METADATA_CHANGED"]
        self.assertTrue(changes)


class GlobalGroundIsNotPower(unittest.TestCase):
    """全局网络里的自定义地（MY_GND_PLANE）以前被判成电源轨。

    _GROUND_RE 只收 GND/AGND/PGND/VSS/EARTH 这几种标准写法，
    is_rail_net 的 is_global 兜底又连 gnd 一起收，于是自定义地掉进"电源"：
    接在上面的脚 role=power，固件写宏还会被当电源轨跳过。
    """

    def test_custom_ground_name_is_ground(self):
        from pincontract.roles import is_ground_net, is_power_net, is_rail_net
        for net in ("MY_GND_PLANE", "GND_PLANE_2", "chassis_gnd"):
            self.assertTrue(is_ground_net(net, True), net)
            self.assertFalse(is_power_net(net, True), net)
            self.assertFalse(is_rail_net(net, True), net)

    def test_ground_word_inside_signal_name_is_not_ground(self):
        from pincontract.roles import is_ground_net
        for net in ("GND_SENSE", "GND_MON", "GND_ADC"):
            self.assertFalse(is_ground_net(net, True), net)

    def test_real_rails_still_rails(self):
        from pincontract.roles import is_ground_net, is_power_net
        for net in ("VCC_X", "VBAT_MAIN", "VDD_IO"):
            self.assertTrue(is_power_net(net, True), net)
            self.assertFalse(is_ground_net(net, True), net)


class RulesCheckReportsDirectory(unittest.TestCase):
    """--rules 指到目录时要直说"这是目录"，不能报成权限错误。"""

    def test_directory_gets_clear_message(self):
        from pincontract import rules as rules_mod
        with tempfile.TemporaryDirectory() as d:
            rep = rules_mod.check(d)
        self.assertTrue(rep.errors)
        msg = rep.errors[0].message
        self.assertIn("目录", msg)
        self.assertNotIn("Permission", msg)


if __name__ == "__main__":
    unittest.main()
