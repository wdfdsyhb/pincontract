"""explain 子命令的测试。全程 mock 网络，不出网、不需要 key。

跑法（项目根下）：python -m unittest discover -s tests -v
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

from pincontract import explain  # noqa: E402
from pincontract.cli import main  # noqa: E402

FAKE_REPORT = {
    "schemaVersion": 1,
    "firmwareFiles": "fixtures/firmware/esp32s3-drift",
    "macrosScanned": 6,
    "conflicts": [
        {
            "code": "PIN_DRIFT",
            "severity": "error",
            "macro": "BOARD_LED_CTRL",
            "firmwarePin": "IO4",
            "schematicPin": "IO7",
            "net": "LED_GPIO",
            "message": "宏 BOARD_LED_CTRL 引脚号与原理图不一致：固件写 IO4，原理图是 IO7",
            "fix": "把 main.h 第 12 行的 IO4 改成 IO7",
            "file": "main.h",
            "line": 12,
        },
    ],
    "summary": {"macros": 6, "errors": 1, "warnings": 0, "info": 0},
}

FAKE_ANSWER = (
    "1. 冲突类型：引脚号漂移（固件与原理图不一致）。\n"
    "2. 原理图期望值：IO7，网络 LED_GPIO。\n"
    "3. 固件现状：main.h:12 的 BOARD_LED_CTRL 写成 IO4。\n"
    "4. 建议动作：改宏——按 fix 建议把 IO4 改成 IO7。"
)


class ExplainTest(unittest.TestCase):
    def test_vendor_presets_cover_three_factories(self):
        """官方兼容性加分点名 DeepSeek/通义/豆包，预设表必须至少覆盖这三家。"""
        for name in ("deepseek", "qwen", "doubao"):
            self.assertIn(name, explain.VENDORS)
            self.assertTrue(explain.VENDORS[name]["base_url"].startswith("https://"))
            self.assertTrue(explain.VENDORS[name]["api_key_env"])

    def test_build_user_prompt_keeps_authoritative_fields(self):
        prompt = explain.build_user_prompt(FAKE_REPORT)
        self.assertIn("BOARD_LED_CTRL", prompt)
        self.assertIn("IO7", prompt)          # 期望值原样进 prompt
        self.assertIn("LED_GPIO", prompt)
        self.assertNotIn("prim-", prompt)     # 压掉无关字段

    FAKE_API_RESULT = {"content": FAKE_ANSWER, "responseModel": "deepseek-chat"}

    def test_run_explain_calls_openai_compatible_api(self):
        with mock.patch.object(explain, "chat_completions",
                               return_value=self.FAKE_API_RESULT) as m:
            record = explain.run_explain(
                FAKE_REPORT, "deepseek", api_key="sk-test")
        self.assertEqual(record["vendor"], "deepseek")
        self.assertEqual(record["model"], "deepseek-chat")
        self.assertEqual(record["responseModel"], "deepseek-chat")
        self.assertEqual(record["conflicts"], 1)
        self.assertIn("IO7", record["answer"])
        args, kwargs = m.call_args
        self.assertEqual(args[0], "https://api.deepseek.com/v1")
        self.assertEqual(args[2], "deepseek-chat")

    def test_run_explain_requires_key(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ValueError):
                explain.run_explain(FAKE_REPORT, "deepseek")

    def test_empty_report_short_circuits(self):
        empty = {**FAKE_REPORT, "conflicts": []}
        with mock.patch.object(explain, "chat_completions") as m:
            record = explain.run_explain(empty, "qwen", api_key="sk-test")
        self.assertTrue(record["passed"])
        m.assert_not_called()

    def test_unknown_vendor_rejected(self):
        with self.assertRaises(ValueError):
            explain.run_explain(FAKE_REPORT, "moonshot", api_key="sk-test")

    def test_chat_completions_http_error_raises_runtime(self):
        """401/429 这类 HTTP 错要给出带状态码的 RuntimeError，而不是裸 traceback。"""
        import io
        import urllib.error

        def fake_urlopen(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url, 401, "Unauthorized", {},
                io.BytesIO(b'{"error":"bad key"}'))

        with mock.patch.object(explain.urllib.request, "urlopen", fake_urlopen):
            with self.assertRaises(RuntimeError) as ctx:
                explain.chat_completions(
                    "https://api.deepseek.com/v1", "sk-bad", "deepseek-chat",
                    "s", "u")
        self.assertIn("401", str(ctx.exception))

    def test_cli_explain_writes_markdown(self):
        """端到端（mock 网络）：main(['explain', ...]) 要落盘且退出码 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            out_path = Path(tmp) / "deepseek.md"
            report_path.write_text(
                json.dumps(FAKE_REPORT, ensure_ascii=False), encoding="utf-8")
            with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "sk-test"}), \
                    mock.patch.object(explain, "chat_completions",
                                      return_value=self.FAKE_API_RESULT):
                code = main(["explain", str(report_path),
                             "--llm", "deepseek", "-o", str(out_path)])
            self.assertEqual(code, 0)
            text = out_path.read_text(encoding="utf-8")
            self.assertIn("deepseek / deepseek-chat", text)
            self.assertIn("IO7", text)


class OfflineExplainTest(unittest.TestCase):
    """--offline 离线兜底：不联网、不需要 key，评委裸跑也能读懂报告。"""

    def test_offline_answer_quotes_all_fields(self):
        answer = explain.offline_answer(FAKE_REPORT)
        # 四行结构与在线 prompt 一一对应，字段逐字引用
        self.assertIn("PIN_DRIFT", answer)
        self.assertIn("IO7", answer)          # 期望脚号
        self.assertIn("LED_GPIO", answer)     # 网络名
        self.assertIn("BOARD_LED_CTRL", answer)
        self.assertIn("IO4", answer)          # 固件现状
        self.assertIn("改成 IO7", answer)      # 建议动作来自 fix 字段

    def test_offline_answer_empty_report(self):
        self.assertEqual(explain.offline_answer({"conflicts": []}), "没有冲突需要解释。")

    def test_offline_answer_never_guesses(self):
        """字段缺失时显示占位符，绝不编造。"""
        bare = {"conflicts": [{"code": "X", "severity": "error", "message": "m"}]}
        answer = explain.offline_answer(bare)
        self.assertIn("-，网络 -", answer)
        self.assertNotIn("IO", answer)

    def test_cli_explain_offline_needs_no_key(self):
        """main(['explain', ..., '--offline']) 无环境变量也能落盘退出 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            out_path = Path(tmp) / "offline.md"
            report_path.write_text(
                json.dumps(FAKE_REPORT, ensure_ascii=False), encoding="utf-8")
            with mock.patch.dict("os.environ", {}, clear=True):
                code = main(["explain", str(report_path), "--offline", "-o", str(out_path)])
            self.assertEqual(code, 0)
            text = out_path.read_text(encoding="utf-8")
            self.assertIn("offline / 模板拼接（未联网）", text)
            self.assertIn("IO7", text)


if __name__ == "__main__":
    unittest.main()
