"""demo.py --interactive 引导模式的测试。

用 unittest.mock.patch(builtins.input) 模拟用户选择，并 patch demo.run
把 CLI 子进程替换成本地固定结果。这样测试只验证 demo 的引导与参数分发；
真实 CLI 输出由另一条"真跑一次"的验收命令覆盖。
"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import demo


def fake_run_factory(record):
    """按 demo 的调用形状返回固定结果，同时模拟 run() 的打印行为。"""
    printed = []
    state = {"case2_fixed": False}

    def emit(text):
        printed.append(text)
        if text.strip():
            print(text.rstrip())

    def materialize(args):
        """让 _run_all 的结论判定有真实产物可读。"""
        for i, arg in enumerate(args):
            if arg in ("-o", "--html", "--json", "--markdown") and i + 1 < len(args):
                path = Path(args[i + 1])
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.suffix == ".html":
                    path.write_text("<html><body>board</body></html>", encoding="utf-8")
                else:
                    path.write_text("#define BOARD_U1_LED_CTRL 4\n", encoding="utf-8")

    def temp_firmware(args):
        for i, arg in enumerate(args):
            if arg == "--firmware" and i + 1 < len(args):
                return "fixtures" not in args[i + 1]
        return False

    def fake_run(*args):
        record.append(args)
        joined = " ".join(args)
        code = 0
        if args[0] == "gen":
            materialize(args)
            out = "已写出头文件"
        elif args[0] == "impact":
            materialize(args)
            out = "改版影响：新增冲突 2 条"  # 0.11 起多一条 FIRMWARE_PIN_ON_SPARE，与 demo.py 断言同口径
        elif args[0] == "check":
            if "case2-esp32s3-repin.json" in joined:
                if temp_firmware(args) and state["case2_fixed"]:
                    out = "扫了 6 个引脚宏，发现 0 条差异"
                else:
                    code = 2
                    out = ("扫了 6 个引脚宏，发现 2 条差异\n"
                           "[ERROR] PIN_NUMBER_MISMATCH app_pins.h:7 BOARD_U1_LED_CTRL 4 -> 7")
            elif "case3-multi-controller.json" in joined:
                code = 2
                out = ("扫了 5 个引脚宏，发现 10 条差异\n"
                       "[ERROR] CONTRACT_MULTI_CONTROLLER_PIN_ON_NET 网络 BUTTON 同时挂了 2 个主控脚")
            else:
                out = "扫了 5 个引脚宏，发现 0 条差异"
        elif args[0] == "fix":
            state["case2_fixed"] = True
            out = "已改写 1 个文件（1 处）\n复验：剩余 0 条 error"
        else:
            out = f"$ {' '.join(args)}"
        emit(out)
        return code, out

    fake_run.printed = printed
    return fake_run


class DemoInteractiveTest(unittest.TestCase):
    def run_demo(self, argv, answers):
        calls = []
        buf = io.StringIO()
        fake_run = fake_run_factory(calls)
        with patch("builtins.input", side_effect=answers) as mock_input, redirect_stdout(buf), \
             patch.object(demo, "run", side_effect=fake_run):
            code = demo.main(argv)
        return code, buf.getvalue(), mock_input, calls

    def test_case1_clean_no_fix_prompt(self):
        code, out, mock_input, calls = self.run_demo(["--interactive"], ["1"])
        self.assertEqual(code, 0)
        self.assertEqual(mock_input.call_count, 1)
        self.assertIn("可选案例", out)
        self.assertIn("干净基线", out)
        self.assertIn("case1-esp32s3-clean.json", out)
        self.assertEqual(calls[0][0], "check")
        self.assertIn("退出码 0", out)
        self.assertNotIn("要按原理图把固件改对并复验吗", out)
        self.assertEqual(len(calls), 1)

    def test_case2_drift_fix_and_recheck(self):
        code, out, mock_input, calls = self.run_demo(["--interactive"], ["2", "y"])
        self.assertEqual(code, 0)
        self.assertEqual(mock_input.call_count, 2)
        self.assertIn("硬件漂移", out)
        self.assertIn("case2-esp32s3-repin.json", out)
        self.assertIn("PIN_NUMBER_MISMATCH", out)
        self.assertIn("退出码 2", out)
        self.assertIn("修复漂移", out)
        self.assertEqual([c[0] for c in calls], ["check", "fix", "check"])
        self.assertIn("--apply", calls[1])
        self.assertIn("复验", out)
        self.assertIn("退出码 0", out)
        self.assertIn("修复完成，复验干净", out)

    def test_case2_skip_fix(self):
        code, out, mock_input, calls = self.run_demo(["--interactive"], ["2", "n"])
        self.assertEqual(code, 0)
        self.assertEqual(mock_input.call_count, 2)
        self.assertIn("PIN_NUMBER_MISMATCH", out)
        self.assertIn("跳过修复", out)
        self.assertEqual([c[0] for c in calls], ["check"])

    def test_case3_multi_controller_no_fix(self):
        code, out, mock_input, calls = self.run_demo(["--interactive"], ["3"])
        self.assertEqual(code, 0)
        self.assertEqual(mock_input.call_count, 1)
        self.assertIn("多主控抢同一网络", out)
        self.assertIn("case3-multi-controller.json", out)
        self.assertIn("CONTRACT_MULTI_CONTROLLER_PIN_ON_NET", out)
        self.assertNotIn("要按原理图把固件改对并复验吗", out)
        self.assertEqual(len(calls), 1)

    def test_invalid_choice_exits_nonzero(self):
        code, out, _, _ = self.run_demo(["--interactive"], ["9"])
        self.assertEqual(code, 1)
        self.assertIn("没有这个案例", out)

    def test_eof_exits_gracefully(self):
        code, out, _, _ = self.run_demo(["--interactive"], [EOFError])
        self.assertEqual(code, 0)
        self.assertIn("已中断，演示结束", out)

    def test_keyboard_interrupt_exits_gracefully(self):
        code, out, _, _ = self.run_demo(["--interactive"], [KeyboardInterrupt])
        self.assertEqual(code, 0)
        self.assertIn("已中断，演示结束", out)

    def test_non_interactive_unchanged(self):
        code, out, mock_input, calls = self.run_demo([], [])
        mock_input.assert_not_called()
        self.assertEqual(code, 0)
        self.assertNotIn("可选案例", out)
        self.assertNotIn("选哪个案例", out)
        self.assertEqual([c[0] for c in calls], ["gen", "check", "check", "fix", "check", "impact", "gen"])
        self.assertIn("固件守卫", out)
        self.assertIn("硬件改版", out)
        self.assertIn("改版影响", out)
        self.assertIn("看板", out)
        self.assertIn("全部通过", out)


if __name__ == "__main__":
    unittest.main()
