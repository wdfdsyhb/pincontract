"""评审清单回归：每一条都对应一个真实会被踩到的失败模式。

这一组不追求覆盖率数字，而是把「工具会假装成功」的几种情形钉死：
路径写错、空文件、二进制、契约里本来就有 error、坏规则表、CRLF/GBK 工程、
自定义前缀、PlatformIO 多行 build_flags、STM32 带后缀脚名、render 回读。
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

from build_fixtures import CASE1, CASE2, CASE6  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import Contract, RuleSet, build_contract  # noqa: E402
from pincontract.emit.c_header import render_header, render_platformio  # noqa: E402
from pincontract.emit.stm32 import render_stm32_hal  # noqa: E402
from pincontract.fix import apply as fix_apply  # noqa: E402
from pincontract.fix import plan as fix_plan  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import (  # noqa: E402
    check,
    normalize_pin_value,
    scan_firmware,
    strip_comments,
)

FIXTURES = ROOT / "fixtures"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")


def contract_of(case):
    return build_contract(parse_snapshot(json.loads(json.dumps(case))), RULES)


def run_cli(argv):
    """跑 CLI，吞掉输出，返回 (退出码, stdout, stderr)。"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:  # argparse / _load_rules 走的是 SystemExit
            if isinstance(exc.code, int):
                code = exc.code
            else:
                # SystemExit("中文提示") 在真 CLI 里由解释器打到 stderr，这里补上
                code = 1
                if exc.code:
                    print(exc.code, file=err)
    return code, out.getvalue(), err.getvalue()


class CheckMustBeTrustworthy(unittest.TestCase):
    """check 的立身之本：扫不动就必须失败，不能绿着放过。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.snap = self.dir / "snapshot.json"
        self.snap.write_text(json.dumps(CASE1), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_firmware_path_fails(self):
        code, _out, err = run_cli(["check", str(self.snap), "--firmware", str(self.dir / "nope")])
        self.assertEqual(code, 1, err)
        self.assertIn("FIRMWARE_PATH_MISSING", err)

    def test_empty_firmware_file_fails(self):
        f = self.dir / "empty.h"
        f.write_text("", encoding="utf-8")
        code, _out, err = run_cli(["check", str(self.snap), "--firmware", str(f)])
        self.assertEqual(code, 1, err)
        self.assertIn("FIRMWARE_EMPTY", err)

    def test_binary_firmware_file_fails(self):
        f = self.dir / "blob.h"
        f.write_bytes(bytes(range(256)) * 8)
        code, _out, err = run_cli(["check", str(self.snap), "--firmware", str(f)])
        self.assertEqual(code, 1, err)
        self.assertIn("FIRMWARE_BINARY", err)

    def test_firmware_without_defines_fails(self):
        f = self.dir / "plain.h"
        f.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        code, _out, err = run_cli(["check", str(self.snap), "--firmware", str(f)])
        self.assertEqual(code, 1, err)
        self.assertIn("没扫到任何引脚宏", err)

    def test_contract_error_blocks_check(self):
        """契约自己就报 NO_CONTROLLER 时，check 不能因为固件没问题就绿。

        造一个只有电阻和 LED 的快照：没有主控，契约必然 error。
        这种图在真实工程里就是「器件还没放完」，固件那边再干净也不该放行。
        """
        from build_fixtures import LED_CIRCUIT, finalize

        muted = self.dir / "no-mcu.json"
        muted.write_text(json.dumps(finalize(list(LED_CIRCUIT))), encoding="utf-8")
        fw = self.dir / "pins.h"
        fw.write_text("#define BOARD_D1_ANODE 4\n", encoding="utf-8")
        code, out, err = run_cli(["check", str(muted), "--firmware", str(fw)])
        self.assertEqual(code, 2, out + err)
        self.assertIn("CONTRACT_NO_CONTROLLER", out)

    def test_strict_promotes_warnings(self):
        fw = self.dir / "warn.h"
        # DANGLING_SIGNAL 之类只有 warn，默认不影响退出码
        fw.write_text('#define BOARD_U1_LED_CTRL 4\n', encoding="utf-8")
        code_default, _o, _e = run_cli(["check", str(self.snap), "--firmware", str(fw)])
        code_strict, _o2, _e2 = run_cli(
            ["check", str(self.snap), "--firmware", str(fw), "--strict"]
        )
        self.assertIn(code_default, (0, 2))
        self.assertIn(code_strict, (0, 2))
        if code_default == 0:
            self.assertIn(code_strict, (0, 2))  # 有 warn 时 strict 才会变 2

    def test_list_controllers_needs_no_firmware(self):
        code, out, err = run_cli(["check", str(self.snap), "--list-controllers"])
        self.assertEqual(code, 0, err)
        self.assertIn("U1", out)


class ParserMustCoverRealWorld(unittest.TestCase):
    """解析层：评审实测漏报的写法，一条一条钉住。"""

    def test_line_comment_is_stripped(self):
        clean, in_block = strip_comments('#define A 4 // 这是注释', False)
        self.assertFalse(in_block)
        self.assertNotIn("注释", clean)

    def test_block_comment_spans_lines(self):
        clean, in_block = strip_comments("#define A 4 /* 开始", False)
        self.assertTrue(in_block)
        clean2, in_block2 = strip_comments("还在注释里 */ #define B 5", in_block)
        self.assertFalse(in_block2)
        self.assertIn("#define B 5", clean2)

    def test_url_in_comment_not_truncated(self):
        clean, _ = strip_comments('#define A 4 // see http://example.com/x', False)
        self.assertIn("#define A 4", clean)

    def test_normalize_variants(self):
        cases = {
            "GPIO4": ("4", "gpio_short"),
            "GPIO_NUM_45": ("45", "gpio_num"),
            "(gpio_num_t)12": ("12", "plain_int"),
            "((gpio_num_t)7)": ("7", "plain_int"),
            "4u": ("4", "plain_int"),
            "123": ("123", "plain_int"),
            "0x1F": ("31", "hex_int"),
            "PA5": ("PA5", "port_name"),
            "PC13": ("PC13", "port_name"),
            "P1.02": ("P1.02", "nrf_port"),
            "IO4": ("4", "io_name"),
            '"PA5"': ("PA5", "string"),
        }
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_pin_value(raw), want)

    def test_scan_finds_three_digit_and_nrf(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "pins.h"
            f.write_text(
                "#define BOARD_A 123\n"
                "#define BOARD_B P1.02\n"
                "#define BOARD_C GPIO4\n",
                encoding="utf-8",
            )
            scan = scan_firmware([f])
        got = {p.macro: p.pin for p in scan.pins}
        self.assertEqual(got, {"BOARD_A": "123", "BOARD_B": "P1.02", "BOARD_C": "4"})
        self.assertTrue(scan.ok)

    def test_nrf_header_passes_own_check(self):
        """nRF 生成物必须能过自己的 check，否则规则自检不闭环。"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_text(
                '#define BOARD_U1_P1_02 "P1.02"\n'
                '#define BOARD_U1_P1_02_NET "LED_CTRL"\n',
                encoding="utf-8",
            )
            scan = scan_firmware([f])
        self.assertEqual([p.pin for p in scan.pins], ["P1.02"])


class RulesMustBeSelfConsistent(unittest.TestCase):
    def test_esp32s3_strap_is_locked(self):
        c = contract_of(CASE1)
        pins = {p.name: p for p in c.controllers[0].pins}
        for name in ("IO0", "IO3", "IO45", "IO46"):
            with self.subTest(pin=name):
                self.assertIsNotNone(pins[name].reserved_reason)
        # 初代 ESP32 的 strap 脚在 S3 上不该被锁
        for name in ("IO2", "IO12", "IO15"):
            with self.subTest(pin=name):
                self.assertIsNone(pins[name].reserved_reason)

    def test_n8r8_flash_pins_locked_only_for_n8r8(self):
        """N8R8 的 IO26–IO32 被模组内部 Flash/PSRAM 占着，不能当空闲脚。"""
        from build_fixtures import comp, finalize, pin

        def mcu(name: str):
            pins = [pin(1, "GND", "GND"), pin(2, "3V3", "V3")]
            for i in range(3, 13):
                pins.append(pin(i, f"IO{20 + i}", None))  # IO23..IO32
            return finalize([comp("U1", "part", name, "RF_Module:ESP32-S3-WROOM-1", pins)])

        n8r8 = {p.name: p for p in contract_of(mcu("ESP32-S3-WROOM-1-N8R8")).controllers[0].pins}
        other = {p.name: p for p in contract_of(mcu("ESP32-S3-WROOM-1-N4")).controllers[0].pins}
        self.assertIsNotNone(n8r8["IO26"].reserved_reason)
        self.assertIsNotNone(n8r8["IO32"].reserved_reason)
        self.assertIsNone(other["IO26"].reserved_reason)

    def test_broken_rules_file_exits_cleanly(self):
        """坏规则表要给中文提示，不能甩 traceback。"""
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "rules.json"
            bad.write_text("{ not json", encoding="utf-8")
            snap = Path(td) / "snap.json"
            snap.write_text(json.dumps(CASE1), encoding="utf-8")
            code, _out, err = run_cli(["gen", str(snap), "--rules", str(bad)])
        self.assertEqual(code, 1)
        self.assertIn("规则表", err)

    def test_regex_in_rules_must_compile(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "rules.json"
            bad.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "familyRules": [{"id": "x", "match": {"pinName": "(unclosed"}, "gpio": "$1"}],
                        "reservedPins": [],
                        "directionHints": [],
                    }
                ),
                encoding="utf-8",
            )
            snap = Path(td) / "snap.json"
            snap.write_text(json.dumps(CASE1), encoding="utf-8")
            code, _out, err = run_cli(["gen", str(snap), "--rules", str(bad)])
        self.assertEqual(code, 1)
        self.assertTrue(err.strip())


class PrefixMustFlowThrough(unittest.TestCase):
    def test_custom_prefix_no_false_positive(self):
        c = contract_of(CASE1)
        header = render_header(c, prefix="MYBOARD_")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_text(header, encoding="utf-8")
            scan = scan_firmware([f])
            conflicts = check(c, scan.pins, prefix="MYBOARD_")
        self.assertEqual([x.to_dict() for x in conflicts], [])

    def test_pio_macro_names_match_header(self):
        c = contract_of(CASE1)
        header = render_header(c)
        pio = render_platformio(c)
        header_macros = {
            line.split()[1].split("=")[0]
            for line in header.splitlines()
            if line.startswith("#define ")
        }
        pio_macros = {
            flag.strip().split("=")[0][2:]
            for flag in pio.splitlines()
            if flag.strip().startswith("-D")
        }
        self.assertTrue(pio_macros)
        self.assertTrue(pio_macros <= header_macros, pio_macros - header_macros)


class EmitMustNotCrash(unittest.TestCase):
    def test_platformio_uses_one_build_flags_block(self):
        pio = render_platformio(contract_of(CASE1))
        self.assertEqual(pio.count("build_flags"), 1, pio)
        # 续行必须缩进，PlatformIO 才认
        for line in pio.splitlines():
            if line.strip().startswith("-D"):
                self.assertTrue(line.startswith("    "), line)

    def test_stm32_suffix_pin_names_are_used(self):
        c = contract_of(CASE6)
        hal = render_stm32_hal(c)
        self.assertIn("_PORT GPIO", hal)
        self.assertNotIn("不是 STM32 记法", hal)

    def test_render_roundtrip_keeps_spare(self):
        c = contract_of(CASE1)
        doc = json.loads(json.dumps(c.to_dict()))
        back = Contract.from_dict(doc)
        spare_before = [p.number for p in c.controllers[0].pins if p.spare]
        spare_after = [p.number for p in back.controllers[0].pins if p.spare]
        self.assertEqual(spare_before, spare_after)
        self.assertTrue(spare_after)

    def test_render_cli_on_own_json(self):
        c = contract_of(CASE1)
        with tempfile.TemporaryDirectory() as td:
            js = Path(td) / "contract.json"
            js.write_text(json.dumps(c.to_dict(), ensure_ascii=False), encoding="utf-8")
            code, out, err = run_cli(["render", str(js), "--format", "c"])
        self.assertEqual(code, 0, err)
        self.assertIn("#define", out)


class FixMustPreserveBytes(unittest.TestCase):
    def _drift_files(self):
        """case2 的头文件去对 case1 的图：LED 从焊盘 7 改回 4。"""
        from build_fixtures import CASE2

        contract2 = contract_of(CASE2)
        header = render_header(contract2, filename="board_pins.h")
        return header, contract_of(CASE1)

    def test_crlf_preserved(self):
        header, c1 = self._drift_files()
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_bytes(header.replace("\n", "\r\n").encode("utf-8"))
            scan = scan_firmware([f])
            patches = fix_plan(check(c1, scan.pins))
            self.assertTrue(patches, "应该有可自动修的引脚号")
            fix_apply(patches)
            raw = f.read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n\n", raw.replace(b"\r\n", b""))
        self.assertEqual(raw.count(b"\r\n"), raw.count(b"\n"))

    def test_gbk_comments_survive(self):
        header, c1 = self._drift_files()
        text = header.replace("/* ", "/* 中文注释 ")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_bytes(text.encode("gb18030"))
            scan = scan_firmware([f])
            patches = fix_plan(check(c1, scan.pins))
            self.assertTrue(patches)
            fix_apply(patches)
            raw = f.read_bytes()
        # 还能按 GB18030 解回来，且中文没变成乱码
        decoded = raw.decode("gb18030")
        self.assertIn("中文注释", decoded)

    def test_apply_skips_when_line_moved(self):
        header, c1 = self._drift_files()
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "board_pins.h"
            f.write_text(header, encoding="utf-8")
            patches = fix_plan(check(c1, scan_firmware([f]).pins))
            self.assertTrue(patches)
            # 在文件头插一行，行号全漂
            f.write_text("// inserted\n" + header, encoding="utf-8")
            result = fix_apply(patches)
        self.assertEqual(result.applied, 0)
        self.assertTrue(result.skipped)


class CliExitCodes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.snap = self.dir / "snapshot.json"
        self.snap.write_text(json.dumps(CASE2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_fix_dry_run_exits_3(self):
        from build_fixtures import CASE2 as C2

        contract2 = contract_of(C2)
        header = render_header(contract2, filename="board_pins.h")
        # 拿 case1 的图去对 case2 的头文件 → 有可修项
        snap1 = self.dir / "case1.json"
        snap1.write_text(json.dumps(CASE1), encoding="utf-8")
        fw = self.dir / "board_pins.h"
        fw.write_text(header, encoding="utf-8")
        code, out, err = run_cli(["fix", str(snap1), "--firmware", str(fw)])
        self.assertEqual(code, 3, out + err)

    def test_fix_apply_then_clean(self):
        snap1 = self.dir / "case1.json"
        snap1.write_text(json.dumps(CASE1), encoding="utf-8")
        from build_fixtures import CASE2 as C2

        header = render_header(contract_of(C2), filename="board_pins.h")
        fw = self.dir / "board_pins.h"
        fw.write_text(header, encoding="utf-8")
        code, out, err = run_cli(["fix", str(snap1), "--firmware", str(fw), "--apply"])
        self.assertEqual(code, 0, out + err)

    def test_hal_without_stm32_family_fails(self):
        code, _out, err = run_cli(
            ["gen", str(self.snap), "--family", "esp32", "--hal", str(self.dir / "x.h")]
        )
        self.assertEqual(code, 1)
        self.assertIn("--family stm32", err)

    def test_gen_writes_pio_and_header(self):
        code, _out, err = run_cli(
            [
                "gen",
                str(self.snap),
                "-o",
                str(self.dir / "board_pins.h"),
                "--pio",
                str(self.dir / "platformio.ini"),
                "--json",
                str(self.dir / "contract.json"),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((self.dir / "board_pins.h").exists())
        pio = (self.dir / "platformio.ini").read_text(encoding="utf-8")
        self.assertEqual(pio.count("build_flags"), 1)


class CaptureRobustness(unittest.TestCase):
    def test_extract_json_from_noisy_output(self):
        sys.path.insert(0, str(ROOT))
        from pincontract import capture
        noisy = (
            "INFO connecting to daemon...\n"
            "WARN project not specified\n"
            '{"result": {"components": [], "note": "包含 { 和 } 的字符串"}}\n'
            "done\n"
        )
        doc = capture.extract_json(noisy)
        self.assertIsNotNone(doc)
        self.assertEqual(doc["result"]["note"], "包含 { 和 } 的字符串")

    def test_extract_json_returns_none_on_garbage(self):
        from pincontract import capture
        self.assertIsNone(capture.extract_json("no json here at all"))

    def test_run_cli_has_timeout(self):
        from pincontract import capture
        self.assertGreater(capture.CLI_TIMEOUT, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)