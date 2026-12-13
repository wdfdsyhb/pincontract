# -*- coding: utf-8 -*-
"""MCP server 的协议层与工具层。

这层最容易出"看着通了其实没通"的问题：客户端拿到一条合法 JSON 就当成功。
所以断言分两类——
  协议：非法消息必须回 error 而不是静默丢弃；通知必须零响应；未知方法回 -32601。
  工具：扫不动固件时必须 isError，不能回一个空冲突列表（那是"干净"的样子）。
"""
from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import mcp_server as mcp  # noqa: E402

FIX = ROOT / "fixtures"
CASE1 = str(FIX / "case1-esp32s3-clean.json")
CASE2 = str(FIX / "case2-esp32s3-repin.json")
GOOD_FW = str(FIX / "firmware" / "esp32s3-good")
DRIFT_FW = str(FIX / "firmware" / "esp32s3-drift")


def call(name, **arguments):
    return mcp.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                       "params": {"name": name, "arguments": arguments}})


def payload(response):
    return json.loads(response["result"]["content"][0]["text"])


class ProtocolTest(unittest.TestCase):
    def test_initialize_echoes_supported_version(self):
        out = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "t", "version": "0"}}})
        self.assertEqual(out["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(out["result"]["serverInfo"]["name"], "pincontract")
        self.assertIn("tools", out["result"]["capabilities"])

    def test_initialize_falls_back_when_version_unknown(self):
        """客户端报一个我们不认识的版本，要回自己最新的，不能原样答应。"""
        out = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "1999-01-01", "capabilities": {},
                                     "clientInfo": {"name": "t", "version": "0"}}})
        self.assertEqual(out["result"]["protocolVersion"], mcp.LATEST_PROTOCOL)

    def test_notification_gets_no_response(self):
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_unknown_method_is_protocol_error(self):
        out = mcp.handle({"jsonrpc": "2.0", "id": 5, "method": "resources/list"})
        self.assertEqual(out["error"]["code"], -32601)

    def test_bad_jsonrpc_version_rejected(self):
        out = mcp.handle({"jsonrpc": "1.0", "id": 2, "method": "ping"})
        self.assertEqual(out["error"]["code"], -32600)

    def test_non_object_message_rejected(self):
        out = mcp.handle([1, 2, 3])
        self.assertEqual(out["error"]["code"], -32600)

    def test_tools_list_has_all_tools_with_schema(self):
        out = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = out["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(names, set(mcp.TOOLS))
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["description"])

    def test_unknown_tool_is_tool_error_not_protocol_error(self):
        """调不存在的工具是"工具级"失败：result.isError，不是 JSON-RPC error。"""
        out = call("no_such_tool")
        self.assertNotIn("error", out)
        self.assertTrue(out["result"]["isError"])

    def test_non_object_arguments_rejected(self):
        out = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "pincontract_errors", "arguments": ["x"]}})
        self.assertTrue(out["result"]["isError"])

    def test_serve_round_trip_and_skips_blank_lines(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                   "clientInfo": {"name": "t", "version": "0"}}}),
            "",
            "   ",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
        ]
        sink = io.StringIO()
        rc = mcp.serve(io.StringIO("\n".join(lines) + "\n"), sink)
        self.assertEqual(rc, 0)
        out = [json.loads(x) for x in sink.getvalue().strip().splitlines()]
        self.assertEqual([d["id"] for d in out], [1, 2])

    def test_serve_reports_parse_error_with_null_id(self):
        sink = io.StringIO()
        mcp.serve(io.StringIO("{not json}\n"), sink)
        out = json.loads(sink.getvalue().strip())
        self.assertIsNone(out["id"])
        self.assertEqual(out["error"]["code"], -32700)


class ToolTest(unittest.TestCase):
    def test_contract_lists_controller_and_pins(self):
        out = call("pincontract_contract", snapshot=CASE1)
        self.assertFalse(out["result"]["isError"])
        data = payload(out)
        self.assertEqual(data["controllers"][0]["designator"], "U1")
        # 每个脚都要带 net 字段（null 也算），不能整段缺
        for pin in data["controllers"][0]["pins"]:
            self.assertIn("net", pin)

    def test_check_good_firmware_is_clean(self):
        out = call("pincontract_check", snapshot=CASE1, firmware=GOOD_FW)
        self.assertFalse(out["result"]["isError"])
        data = payload(out)
        self.assertEqual(data["summary"]["errors"], 0)
        self.assertGreater(data["macrosScanned"], 0)

    def test_check_drift_firmware_reports_pin_mismatch(self):
        """case2 把 LED_CTRL 从 U1.4 挪到 U1.7，固件还写着 4 —— 这是本工具的主场。

        用 case1 跑 drift 固件抓不到 PIN_NUMBER_MISMATCH：那份固件里 LED_CTRL 写的就是 4，
        与 case1 一致。要复现必须换成"图已经改了"的快照。
        """
        out = call("pincontract_check", snapshot=CASE2, firmware=DRIFT_FW)
        data = payload(out)
        codes = {c["code"] for c in data["conflicts"]}
        self.assertIn("PIN_NUMBER_MISMATCH", codes)
        mismatch = [c for c in data["conflicts"] if c["code"] == "PIN_NUMBER_MISMATCH"][0]
        self.assertEqual(mismatch["expected"], "7")

    def test_check_missing_firmware_is_error_not_empty_conflicts(self):
        """路径写错必须 isError。回空列表会让 Agent 说"固件是对的"。"""
        out = call("pincontract_check", snapshot=CASE1, firmware=str(FIX / "no-such-dir"))
        self.assertTrue(out["result"]["isError"])
        self.assertIn("没扫成功", out["result"]["content"][0]["text"])

    def test_missing_snapshot_is_error(self):
        out = call("pincontract_contract", snapshot=str(FIX / "nope.json"))
        self.assertTrue(out["result"]["isError"])

    def test_gen_c_returns_header_with_guard(self):
        out = call("pincontract_gen", snapshot=CASE1, format="c")
        text = out["result"]["content"][0]["text"]
        self.assertIn("#ifndef", text)
        self.assertIn("#define BOARD_U1_PART", text)

    def test_gen_rejects_unknown_format(self):
        out = call("pincontract_gen", snapshot=CASE1, format="pdf")
        self.assertTrue(out["result"]["isError"])

    def test_gen_writes_file_and_reports_path(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "board_pins.h"
            out = call("pincontract_gen", snapshot=CASE1, format="c", out=str(target))
            self.assertFalse(out["result"]["isError"])
            self.assertTrue(target.is_file())
            self.assertIn("#ifndef", target.read_text(encoding="utf-8"))

    def test_diff_between_clean_and_repin(self):
        out = call("pincontract_diff", old=CASE1, new=CASE2)
        self.assertFalse(out["result"]["isError"])
        data = payload(out)
        self.assertGreater(data["summary"]["total"], 0)

    def test_errors_lookup_unknown_code_is_error(self):
        out = call("pincontract_errors", code="NOT_A_CODE")
        self.assertTrue(out["result"]["isError"])

    def test_errors_lookup_known_code(self):
        out = call("pincontract_errors", code="PIN_NUMBER_MISMATCH")
        self.assertFalse(out["result"]["isError"])
        self.assertEqual(payload(out)["severity"], "error")

    def test_errors_list_all(self):
        out = call("pincontract_errors")
        data = payload(out)
        self.assertGreater(len(data), 40)


if __name__ == "__main__":
    unittest.main()
