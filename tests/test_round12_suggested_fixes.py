"""审计回归（建议修 6-13）：每条修法配一个钉死的用例，防止复发。

6. STM32 HAL 双宏配对与 --hal-include；7. --prefix 合法性校验；
8. 主控 0 脚要报错而不是生成空头文件；9. capture --out 目录守卫；
10. 扫描后缀与 lint/watch 共用（.ino/.cxx 等也要扫）；
11. 认不出的宏全记 note（限 40 条）而不是只挑认识的；
12. 固件宏落在空闲脚上要有提示（FIRMWARE_PIN_ON_SPARE）；
13. 小修：fix/impact --strict 真的算 warn、history 字符串 "false"、
    ci_comment 竖线转义、_print_controllers 空表返回 0。
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import capture  # noqa: E402
from pincontract.cli import _print_controllers, main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.stm32 import render_stm32_hal  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.lint import FirmwarePin, check, scan_firmware  # noqa: E402
from pincontract import history  # noqa: E402
from tools import ci_comment  # noqa: E402

FIX = ROOT / "fixtures"
RULES = RuleSet.load(FIX / "pin-rules.json")


def _quiet(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _mk_doc(pins_by_desig, nets, part="ESP32-S3-WROOM-1"):
    comps = []
    for d, m in pins_by_desig.items():
        comps.append({
            "designator": d, "primitiveId": "pid-" + d, "componentType": "IC",
            "name": part, "footprint": "RF_Module:" + part,
            "pins": [{"number": n, "name": "IO" + n, "net": net} for n, net in m.items()],
        })
    return {"result": {
        "netlistAvailable": True,
        "components": comps,
        "nets": [{"net": n, "pins": p, "degree": len(p), "isGlobal": False} for n, p in nets],
        "floatingPins": [],
    }}


def _fw(macro, pin):
    return FirmwarePin(macro=macro, raw_value=pin, pin=pin, line=1, file="fw.h", style="plain")


def _mk_controller_without_pins_doc():
    """脚号全缺失：器件是主控（IO 脚名占多数），但脚全被 PIN_WITHOUT_NUMBER 丢掉。"""
    comps = [{
        "designator": "U1", "primitiveId": "pid-u1", "componentType": "IC",
        "name": "ESP32-S3-WROOM-1", "footprint": "RF_Module:ESP32-S3-WROOM-1",
        "pins": [
            {"number": None, "name": "IO4", "net": "LED"},
            {"number": "", "name": "IO5", "net": "KEY"},
            {"number": None, "name": "IO6", "net": None},
        ],
    }]
    return {"result": {
        "netlistAvailable": True,
        "components": comps,
        "nets": [
            {"net": "LED", "pins": ["U1.4"], "degree": 1, "isGlobal": False},
            {"net": "KEY", "pins": ["U1.5"], "degree": 1, "isGlobal": False},
        ],
        "floatingPins": [],
    }}


class PrefixValidationTest(unittest.TestCase):
    """item 7：--prefix 要在参数入口拦下非法宏前缀（argparse 退出码 2）。"""

    def test_bad_prefix_is_argparse_error(self):
        snap = str(FIX / "case1-esp32s3-clean.json")
        with self.assertRaises(SystemExit) as cm:
            _quiet(["gen", snap, "--prefix", "my-"])
        self.assertEqual(cm.exception.code, 2)

    def test_digit_prefix_rejected(self):
        snap = str(FIX / "case1-esp32s3-clean.json")
        with self.assertRaises(SystemExit) as cm:
            _quiet(["gen", snap, "--prefix", "3X_"])
        self.assertEqual(cm.exception.code, 2)


class ControllerWithoutPinsTest(unittest.TestCase):
    """item 8：主控名下 0 脚要出 error，不能再生成 25 行空头文件还 exit 0。"""

    def test_empty_controller_pins_flagged(self):
        contract = build_contract(parse_snapshot(_mk_controller_without_pins_doc()), RULES)
        self.assertTrue(any(i.code == "CONTROLLER_WITHOUT_PINS" for i in contract.issues),
                        "issues: " + repr([i.code for i in contract.issues]))

    def test_normal_controller_not_flagged(self):
        doc = _mk_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])])
        contract = build_contract(parse_snapshot(doc), RULES)
        self.assertFalse(any(i.code == "CONTROLLER_WITHOUT_PINS" for i in contract.issues))


class InoAndSuffixTest(unittest.TestCase):
    """item 10：.ino/.cxx/.hxx 等后缀也要进扫描，和 watch 共用同一张后缀表。"""

    def test_ino_file_is_scanned(self):
        with tempfile.TemporaryDirectory() as td:
            fw = Path(td) / "fw.ino"
            fw.write_text("#define BOARD_LED 4\n", encoding="utf-8")
            scan = scan_firmware([str(td)])
        self.assertEqual(len(scan.pins), 1, repr(scan.problems))
        self.assertEqual(scan.pins[0].pin, "4")
        self.assertFalse(scan.problems)

    def test_cxx_file_is_scanned(self):
        with tempfile.TemporaryDirectory() as td:
            fw = Path(td) / "pins.cxx"
            fw.write_text("#define BOARD_KEY 5\n", encoding="utf-8")
            scan = scan_firmware([str(td)])
        self.assertEqual(len(scan.pins), 1, repr(scan.problems))


class UnparsedNoteCapTest(unittest.TestCase):
    """item 11：认不出的宏全部记档，note 限 40 条 + 1 条汇总。"""

    def _write_junk(self, td: str, count: int) -> None:
        lines = [f"#define BOARD_JUNK{i:02d} JUNKVAL{i:02d}" for i in range(count)]
        (Path(td) / "fw.h").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_all_counted_notes_capped(self):
        from pincontract.lint import _MAX_UNPARSED_NOTES
        with tempfile.TemporaryDirectory() as td:
            self._write_junk(td, 60)
            scan = scan_firmware([td])
        self.assertEqual(scan.skipped_defines, 60)
        self.assertEqual(len(scan.unparsed), 60)
        self.assertEqual(scan.unparsed_noted, _MAX_UNPARSED_NOTES)
        # 40 条明细 + 1 条汇总（扫描目录没有其它 note 来源）
        self.assertEqual(len(scan.notes), _MAX_UNPARSED_NOTES + 1)

    def test_few_junk_all_noted(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_junk(td, 3)
            scan = scan_firmware([td])
        self.assertEqual(scan.unparsed_noted, 3)
        self.assertEqual(len(scan.notes), 3)


class HalPairTest(unittest.TestCase):
    """item 6：STM32 HAL 双宏配对成真引脚；单边 GPIO_PIN_5 不硬猜。"""

    def test_port_and_pin_pair_to_pb5(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "fw.h").write_text(
                "#define BOARD_MOTOR_PORT GPIOB\n"
                "#define BOARD_MOTOR_PIN GPIO_PIN_5\n", encoding="utf-8")
            scan = scan_firmware([td])
        paired = [p for p in scan.pins if p.style == "stm32_hal_pair"]
        self.assertEqual(len(paired), 1, repr(scan.unparsed))
        self.assertEqual(paired[0].macro, "BOARD_MOTOR")
        self.assertEqual(paired[0].pin, "PB5")

    def test_lone_pin_half_stays_unparsed(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "fw.h").write_text("#define BOARD_LONE_PIN GPIO_PIN_5\n", encoding="utf-8")
            scan = scan_firmware([td])
        self.assertEqual(scan.pins, [])
        self.assertEqual(len(scan.unparsed), 1)


class SpareWarnTest(unittest.TestCase):
    """item 12：宏对不上网络又落在空闲脚上，要给 FIRMWARE_PIN_ON_SPARE 提示。"""

    def test_macro_on_spare_pin_warns(self):
        # 9 号不是 strap（IO3 是 S3 strap 脚，撞 reserved 会先报 error）
        doc = _mk_doc({"U1": {"9": None}}, [])
        contract = build_contract(parse_snapshot(doc), RULES)
        codes = [c.code for c in check(contract, [_fw("BOARD_PROBE", "9")])]
        self.assertIn("FIRMWARE_PIN_ON_SPARE", codes)

    def test_macro_on_real_net_stays_clean(self):
        doc = _mk_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])])
        contract = build_contract(parse_snapshot(doc), RULES)
        codes = [c.code for c in check(contract, [_fw("BOARD_LED", "4")])]
        self.assertNotIn("FIRMWARE_PIN_ON_SPARE", codes)


class Stm32IncludeTest(unittest.TestCase):
    """item 6：HAL 头文件按主控型号推断，可用 --hal-include 覆盖。"""

    def _contract(self, part):
        doc = _mk_doc({"U1": {"4": "LED"}}, [("LED", ["U1.4"])], part=part)
        return build_contract(parse_snapshot(doc), RULES)

    def test_f103_infers_f1_include(self):
        out = render_stm32_hal(self._contract("STM32F103C8T6"))
        self.assertIn("stm32f1xx_hal.h", out)

    def test_h743_infers_h7_include(self):
        out = render_stm32_hal(self._contract("STM32H743VIT6"))
        self.assertIn("stm32h7xx_hal.h", out)

    def test_hal_include_override_wins(self):
        out = render_stm32_hal(self._contract("STM32F103C8T6"), hal_include="stm32g0xx_hal.h")
        self.assertIn("stm32g0xx_hal.h", out)
        self.assertNotIn("stm32f1xx_hal.h", out)


class FixStrictTest(unittest.TestCase):
    """item 13：fix --strict 的 warn 要真的算失败；不带 strict 时是干净的 0。"""

    def test_warn_only_fails_only_with_strict(self):
        doc = _mk_doc({"U1": {"4": "LOOP"}}, [("LOOP", ["U1.4"])])
        with tempfile.TemporaryDirectory() as td:
            snap = Path(td) / "snap.json"
            snap.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            fw = Path(td) / "fw"
            fw.mkdir()
            (fw / "fw.h").write_text("#define BOARD_LOOP 4\n", encoding="utf-8")
            base = ["fix", str(snap), "--firmware", str(fw)]
            rc_plain, _, _ = _quiet(base)
            rc_strict, _, err2 = _quiet(base + ["--strict"])
        self.assertEqual(rc_plain, 0)
        self.assertEqual(rc_strict, 2, err2)


class ImpactStrictTest(unittest.TestCase):
    """item 13：impact --strict 与 check --strict 同口径。

    新增的空闲脚让 BOARD_SPAREPROBE=9 的诊断码从 PIN_NOT_IN_SCHEMATIC 变成
    FIRMWARE_PIN_ON_SPARE（都是 warn）——不算 error，但 --strict 下也算失败。
    """

    def _run(self, strict):
        old = _mk_doc({"U1": {"4": "DATA"}}, [("DATA", ["U1.4"])])
        new = _mk_doc({"U1": {"4": "DATA", "9": None}}, [("DATA", ["U1.4"])])
        with tempfile.TemporaryDirectory() as td:
            p_old = Path(td) / "old.json"
            p_new = Path(td) / "new.json"
            p_old.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
            p_new.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
            fw = Path(td) / "fw"
            fw.mkdir()
            (fw / "fw.h").write_text(
                "#define BOARD_DATA 4\n#define BOARD_SPAREPROBE 9\n", encoding="utf-8")
            argv = ["impact", str(p_old), str(p_new), "--firmware", str(fw)]
            if strict:
                argv.append("--strict")
            rc, _, err = _quiet(argv)
        return rc, err

    def test_new_warn_fails_only_with_strict(self):
        rc_plain, _ = self._run(False)
        rc_strict, err = self._run(True)
        self.assertEqual(rc_plain, 0)
        self.assertEqual(rc_strict, 2, err)


class HistoryNetlistFlagTest(unittest.TestCase):
    """item 13：history 把字符串 \"false\" 显示成 no，不再因 truthy 显示 yes。"""

    def _entry(self, flag):
        return {"ts": "2026-12-12T00:00:00+08:00", "sha256": "a" * 64,
                "snapshot": "snap.json", "project": "p", "page": "1",
                "components": 3, "nets": 4, "netlistAvailable": flag, "pcb": False}

    def test_string_false_shows_no(self):
        md = history.render_markdown([self._entry("false")], ".")
        self.assertIn("| no |", md)
        self.assertNotIn("| yes |", md)

    def test_string_true_shows_yes(self):
        md = history.render_markdown([self._entry("true")], ".")
        self.assertIn("| yes |", md)

    def test_bool_false_shows_no(self):
        md = history.render_markdown([self._entry(False)], ".")
        self.assertIn("| no |", md)


class CiCommentEscapeTest(unittest.TestCase):
    """item 13：ci_comment 表格单元格里的竖线要转义，不能撑错列。"""

    def test_pipe_in_message_escaped(self):
        report = {"summary": {"macros": 1, "errors": 0, "warnings": 1, "info": 0},
                  "pcbChecked": False,
                  "conflicts": [{"severity": "warn", "code": "NET_NOT_IN_SCHEMATIC",
                                 "file": "fw|pipe.h", "line": 3,
                                 "message": "网络 A|B 在原理图里找不到"}]}
        md = ci_comment.render_markdown(report)
        self.assertIn("fw\\|pipe.h:3", md)
        self.assertIn("A\\|B", md)


class PrintControllersEmptyTest(unittest.TestCase):
    """item 13：--list-controllers 空表返回 0，不再和 fix dry-run 的 3 撞码。"""

    def test_no_controller_returns_zero(self):
        doc = _mk_doc({"R1": {"1": None, "2": None}}, [], part="RC0805FR-071KL")
        # 把 IO 前缀的脚名换成普通电阻脚名，避免被误认成主控
        doc["result"]["components"][0]["pins"] = [
            {"number": "1", "name": "1", "net": None},
            {"number": "2", "name": "2", "net": None},
        ]
        snap = parse_snapshot(doc)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = _print_controllers(snap)
        self.assertEqual(rc, 0)
        self.assertIn("没有识别到主控", err.getvalue())


class EnsureOutIsFileTest(unittest.TestCase):
    """item 9：capture --out 指向目录时明确报错退出 1，不等 write_text 炸。"""

    def test_directory_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ok = capture._ensure_out_is_file(Path(td))
            self.assertFalse(ok)
            self.assertIn("目录", err.getvalue())

    def test_file_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "snap.json"
            p.write_text("{}", encoding="utf-8")
            self.assertTrue(capture._ensure_out_is_file(p))


if __name__ == "__main__":
    unittest.main()