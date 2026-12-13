"""round30：capture 的主流程与失败路径（把「采集」这一层也测到底）。

capture 原来只有 enrich_names 与 merge_pages 有覆盖，main() 里的链路闸、
多页缺页、网表静音、PCB 抓取失败、写文件与顺手生成产物全是空跑。
这些恰恰是「看着成功」最容易发生的地方：少一页也照样写出 22 器件 8 网络。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import capture  # noqa: E402

HEALTH_OK = json.dumps({
    "result": {"checks": [{"name": "daemon", "status": "ok"}],
               "windows": [{"project": "demo"}]}
})


def _body(components=None, nets=None, **extra):
    out = {
        "components": components if components is not None else [
            {"designator": "U1", "name": "ESP32-S3", "pins": [
                {"number": "1", "name": "IO4", "net": "LED_CTRL"}]},
        ],
        "nets": nets if nets is not None else [
            {"net": "LED_CTRL", "pins": ["U1.1"], "degree": 1},
        ],
        "netlistAvailable": True,
    }
    out.update(extra)
    return out


class FakeCli:
    """按命令前两段路由的假 CLI；记录调用序列，便于断言带没带 --doc。"""

    def __init__(self, routes, default=(0, "{}")):
        self.routes = routes
        self.default = default
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, cli, *cmd, **kwargs):
        self.calls.append(tuple(str(c) for c in cmd))
        for key, val in self.routes.items():
            if tuple(cmd[:len(key)]) == key:
                return val(cmd) if callable(val) else val
        return self.default

    def saw(self, *prefix) -> bool:
        return any(c[:len(prefix)] == prefix for c in self.calls)


class ExtractJsonTest(unittest.TestCase):
    def test_prefers_object_with_components(self):
        text = 'log {"level":"info"} then {"result":{"components":[],"nets":[]}} tail'
        got = capture.extract_json(text)
        self.assertIn("result", got)

    def test_falls_back_to_first_when_no_signature(self):
        self.assertEqual(capture.extract_json('{"a":1}{"b":2}'), {"a": 1})

    def test_none_when_no_json(self):
        self.assertIsNone(capture.extract_json("no json here"))

    def test_braces_inside_strings_do_not_break_balance(self):
        # 合法 JSON 里字符串带花括号与转义引号，配平扫描不能被它们带偏
        payload = json.dumps({"note": '}{"x"', "components": []})
        got = capture.extract_json("log line\n" + payload)
        self.assertEqual(got, {"note": '}{"x"', "components": []})


class GateTest(unittest.TestCase):
    def _gate(self, out, code=0):
        with mock.patch.object(capture, "run_cli", return_value=(code, out)):
            return capture.gate("easyeda")

    def test_ok_passes(self):
        self._gate(HEALTH_OK)  # 不抛就是过

    def test_empty_windows_rejected(self):
        with self.assertRaises(SystemExit) as cm:
            self._gate(json.dumps({"result": {"checks": [{"status": "ok"}], "windows": []}}))
        self.assertIn("链路没通", str(cm.exception))

    def test_fail_status_rejected(self):
        with self.assertRaises(SystemExit):
            self._gate('{"result":{"checks":[{"status":"fail"}],"windows":[{"a":1}]}}')

    def test_missing_checks_rejected(self):
        with self.assertRaises(SystemExit):
            self._gate('{"result":{"windows":[{"a":1}]}}')

    def test_nonzero_exit_rejected(self):
        with self.assertRaises(SystemExit):
            self._gate(HEALTH_OK, code=3)


class ListDocsTest(unittest.TestCase):
    LS = "schematic P1 aa947935-1\nschematic P2 bb123456-2\npcb PCB1 df51864c-3\n"

    def test_schematic_pages_skip_pcb(self):
        fake = FakeCli({("doc", "ls"): (0, self.LS)})
        with mock.patch.object(capture, "run_cli", fake):
            self.assertEqual(capture.list_schematic_pages("e", None), ["aa947935-1", "bb123456-2"])

    def test_pcb_docs_takes_last_field(self):
        fake = FakeCli({("doc", "ls"): (0, self.LS)})
        with mock.patch.object(capture, "run_cli", fake):
            self.assertEqual(capture.list_pcb_docs("e", None), ["df51864c-3"])

    def test_star_marker_does_not_hide_a_page(self):
        """★ 标在行首时，原来这行会被整条跳过，静默少合并一页。"""
        fake = FakeCli({("doc", "ls"): (0, "★ schematic P1 aa1\nschematic P2 bb2\n")})
        with mock.patch.object(capture, "run_cli", fake):
            self.assertEqual(capture.list_schematic_pages("e", None), ["aa1", "bb2"])

    def test_failure_returns_empty(self):
        fake = FakeCli({("doc", "ls"): (5, "")})
        with mock.patch.object(capture, "run_cli", fake):
            self.assertEqual(capture.list_schematic_pages("e", None), [])
            self.assertEqual(capture.list_pcb_docs("e", None), [])


class FetchPcbTest(unittest.TestCase):
    def _fetch(self, out, code=0):
        fake = FakeCli({("pcb", "dump"): (code, out)})
        with mock.patch.object(capture, "run_cli", fake):
            return capture.fetch_pcb_nets("e", None)

    def test_builds_nets_from_pads(self):
        out = json.dumps({"components": [
            {"designator": "U1", "pads": [
                {"padNumber": "1", "net": "VCC"}, {"padNumber": "2", "net": ""}]},
            {"designator": "R1", "pads": [{"padNumber": "1", "net": "VCC"}]},
        ]})
        block = self._fetch(out)
        self.assertTrue(block["available"])
        self.assertEqual(block["nets"][0]["net"], "VCC")
        self.assertEqual(block["nets"][0]["pins"], ["R1.1", "U1.1"])
        self.assertEqual(block["padCount"], 2, "无网络的焊盘不进对账")

    def test_unwraps_result(self):
        out = json.dumps({"result": {"components": [
            {"designator": "U1", "pads": [{"padNumber": "1", "net": "A"}]}]}})
        self.assertTrue(self._fetch(out)["available"])

    def test_nonzero_exit_is_not_fatal(self):
        block = self._fetch("boom", code=2)
        self.assertFalse(block["available"])
        self.assertIn("退出码 2", block["note"])

    def test_no_json(self):
        self.assertFalse(self._fetch("no json")["available"])

    def test_empty_board(self):
        self.assertIn("没有 components", self._fetch(json.dumps({"components": []}))["note"])

    def test_no_nets(self):
        out = json.dumps({"components": [
            {"designator": "U1", "pads": [{"padNumber": "1", "net": ""}]}]})
        self.assertIn("没有任何网络", self._fetch(out)["note"])


class ReadPageTest(unittest.TestCase):
    def test_failure_returns_none(self):
        fake = FakeCli({("sch", "read"): (2, "bad")})
        with mock.patch.object(capture, "run_cli", fake):
            self.assertIsNone(capture.read_page("e", None, "P1"))

    def test_no_json_returns_none(self):
        fake = FakeCli({("sch", "read"): (0, "no json")})
        with mock.patch.object(capture, "run_cli", fake):
            self.assertIsNone(capture.read_page("e", None, "P1"))

    def test_keeps_outer_context(self):
        fake = FakeCli({("sch", "read"): (0, json.dumps(
            {"result": _body(), "context": {"documentUuid": "u1"}}))})
        with mock.patch.object(capture, "run_cli", fake):
            got = capture.read_page("e", None, "P1")
        self.assertEqual(got["context"]["documentUuid"], "u1")

    def test_pins_doc_to_page(self):
        fake = FakeCli({("sch", "read"): (0, json.dumps({"result": _body()}))})
        with mock.patch.object(capture, "run_cli", fake):
            capture.read_page("e", None, "P1")
        self.assertIn(("sch", "read", "--page", "P1", "--doc", "P1"), fake.calls)


class CaptureMainTest(unittest.TestCase):
    def _run(self, argv, fake, *, chdir=None):
        with mock.patch.object(capture, "run_cli", fake), \
             mock.patch.object(capture, "find_cli", return_value="easyeda"):
            if chdir:
                import os
                old = os.getcwd()
                os.chdir(chdir)
                try:
                    return capture.main(argv)
                finally:
                    os.chdir(old)
            return capture.main(argv)

    def test_out_pointing_at_dir_is_refused_early(self):
        with tempfile.TemporaryDirectory() as td:
            rc = self._run(["--out", td], FakeCli({}), chdir=td)
        self.assertEqual(rc, 1, "--out 是目录要当场拒绝，不能抓完才发现写不进去")

    def test_health_passthrough(self):
        rc = self._run(["--health"], FakeCli({("health",): (0, "all ok")}))
        self.assertEqual(rc, 0)

    def test_list_passthrough(self):
        rc = self._run(["--list"], FakeCli({("health", "--json"): (0, "{}")}))
        self.assertEqual(rc, 0)

    def test_single_page_writes_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "snap.json"
            fake = FakeCli({
                ("health",): (0, HEALTH_OK),
                ("sch", "read"): (0, json.dumps({"result": _body()})),
                ("sch", "list"): (0, json.dumps({"result": {"components": []}})),
            })
            rc = self._run(["--out", str(out), "--project", "demo"], fake, chdir=td)
            self.assertEqual(rc, 0)
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["result"]["project"], "demo")

    def test_sch_read_failure_is_loud(self):
        with tempfile.TemporaryDirectory() as td:
            fake = FakeCli({
                ("health",): (0, HEALTH_OK),
                ("sch", "read"): (2, "no doc"),
            })
            with self.assertRaises(SystemExit) as cm:
                self._run(["--out", str(Path(td) / "s.json")], fake, chdir=td)
            self.assertIn("sch read 失败", str(cm.exception))

    def test_missing_json_is_loud(self):
        with tempfile.TemporaryDirectory() as td:
            fake = FakeCli({("health",): (0, HEALTH_OK), ("sch", "read"): (0, "no json")})
            with self.assertRaises(SystemExit) as cm:
                self._run(["--out", str(Path(td) / "s.json")], fake, chdir=td)
            self.assertIn("找不到 JSON", str(cm.exception))

    def test_all_pages_without_listing_is_loud(self):
        with tempfile.TemporaryDirectory() as td:
            fake = FakeCli({("health",): (0, HEALTH_OK), ("doc", "ls"): (0, "")})
            with self.assertRaises(SystemExit) as cm:
                self._run(["--out", str(Path(td) / "s.json"), "--all-pages"], fake, chdir=td)
            self.assertIn("拿不到图页列表", str(cm.exception))

    def test_missing_page_refuses_to_write(self):
        """少一页也照样能写出「22 器件 8 网络」，看着像完整数据——必须拒绝。"""
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            def read(cmd):
                return (0, json.dumps({"result": _body()})) if "u1" in cmd else (2, "boom")
            fake = FakeCli({("health",): (0, HEALTH_OK), ("doc", "ls"): (0, "schematic P1 u1\nschematic P2 u2\n"),
                            ("sch", "read"): read})
            with self.assertRaises(SystemExit) as cm:
                self._run(["--out", str(out), "--all-pages"], fake, chdir=td)
            self.assertIn("拒绝写出不完整的快照", str(cm.exception))
            self.assertFalse(out.exists())

    def test_all_pages_merges_and_labels(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            pages = {"u1": _body(components=[{"designator": "U1", "pins": [
                        {"number": "1", "name": "IO4", "net": "LED"}]}],
                        nets=[{"net": "LED", "pins": ["U1.1"]}]),
                     "u2": _body(components=[{"designator": "D1", "pins": [
                        {"number": "4", "name": "DIN", "net": "LED"}]}],
                        nets=[{"net": "LED", "pins": ["D1.4"]}])}
            def read(cmd):
                for pid in ("u1", "u2"):
                    if pid in cmd:
                        return 0, json.dumps({"result": pages[pid], "context": {"projectName": "demo"}})
                return 2, "no"
            fake = FakeCli({("health",): (0, HEALTH_OK),
                            ("doc", "ls"): (0, "schematic P1 u1\nschematic P2 u2\n"),
                            ("sch", "read"): read,
                            ("sch", "list"): (0, json.dumps({"result": {"components": []}}))})
            rc = self._run(["--out", str(out), "--all-pages"], fake, chdir=td)
            self.assertEqual(rc, 0)
            doc = json.loads(out.read_text(encoding="utf-8"))
            body = doc["result"]
            self.assertEqual(body["componentCount"], 2)
            self.assertEqual(body["nets"][0]["degree"], 2, "跨页同名网络按网名求并集")
            self.assertIn("2 页合并", body["page"])
            self.assertEqual(doc["context"]["projectName"], "demo")

    def test_muted_netlist_without_outputs_exits_1(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            body = _body(netlistAvailable=False)
            fake = FakeCli({("health",): (0, HEALTH_OK),
                            ("sch", "read"): (0, json.dumps({"result": body})),
                            ("sch", "list"): (0, json.dumps({"result": {"components": []}}))})
            rc = self._run(["--out", str(out)], fake, chdir=td)
            self.assertEqual(rc, 1, "网表静音又没有产物，按输入有问题退出")
            self.assertTrue(out.exists(), "快照仍要留下来备查")

    def test_with_pcb_auto_discovers_doc(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            dump = json.dumps({"components": [
                {"designator": "U1", "pads": [{"padNumber": "1", "net": "LED"}]}]})
            fake = FakeCli({
                ("health",): (0, HEALTH_OK),
                ("sch", "read"): (0, json.dumps({"result": _body()})),
                ("sch", "list"): (0, json.dumps({"result": {"components": []}})),
                ("doc", "ls"): (0, "schematic P1 a\npcb PCB1 df51\n"),
                ("pcb", "dump"): (0, dump),
            })
            rc = self._run(["--out", str(out), "--with-pcb"], fake, chdir=td)
            self.assertEqual(rc, 0)
            body = json.loads(out.read_text(encoding="utf-8"))["result"]
            self.assertTrue(body["pcb"]["available"])
            self.assertTrue(fake.saw("pcb", "dump", "--doc", "df51"), "自动发现的 PCB 文档要钉到 --doc")

    def test_pcb_failure_does_not_destroy_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            fake = FakeCli({
                ("health",): (0, HEALTH_OK),
                ("sch", "read"): (0, json.dumps({"result": _body()})),
                ("sch", "list"): (0, json.dumps({"result": {"components": []}})),
                ("doc", "ls"): (0, "schematic P1 a\n"),
                ("pcb", "dump"): (3, "no pcb"),
            })
            rc = self._run(["--out", str(out), "--with-pcb"], fake, chdir=td)
            self.assertEqual(rc, 0)
            body = json.loads(out.read_text(encoding="utf-8"))["result"]
            self.assertFalse(body["pcb"]["available"])
            self.assertEqual(len(body["components"]), 1, "PCB 抓失败不能毁原理图部分")

    def test_header_delegates_to_gen(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            fake = FakeCli({
                ("health",): (0, HEALTH_OK),
                ("sch", "read"): (0, json.dumps({"result": _body()})),
                ("sch", "list"): (0, json.dumps({"result": {"components": []}})),
            })
            proc = mock.Mock(returncode=0, stdout="ok", stderr="")
            with mock.patch.object(capture.subprocess, "run", return_value=proc) as run:
                rc = self._run(["--out", str(out), "--header", "b.h", "--rules", "r.json"], fake, chdir=td)
            self.assertEqual(rc, 0)
            argv = run.call_args[0][0]
            self.assertIn("gen", argv)
            self.assertIn("--rules", argv)
            self.assertIn("b.h", argv)

    def test_enrich_failure_keeps_names(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.json"
            body = _body(components=[{"designator": "U1", "name": "={Manufacturer Part}"}])
            fake = FakeCli({("health",): (0, HEALTH_OK),
                            ("sch", "read"): (0, json.dumps({"result": body})),
                            ("sch", "list"): (4, "fail")})
            rc = self._run(["--out", str(out)], fake, chdir=td)
            self.assertEqual(rc, 0)
            got = json.loads(out.read_text(encoding="utf-8"))["result"]
            self.assertEqual(got["components"][0]["name"], "={Manufacturer Part}", "回填不上就保留原样，不猜")


if __name__ == "__main__":
    unittest.main()
