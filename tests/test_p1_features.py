"""P1 四项的文件侧回归：watch / fix 补丁包 / rules 自检与草案 / 固件侧导出。

这些用例的共同目的是拦住「假装成功」：监视器没检测到变化不能当检测到、
补丁写不出可 apply 的 diff 不能当写出、规则表读不了不能当没问题、
导出解析不出脚名不能当导出了。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pincontract import rules as rules_mod  # noqa: E402
from pincontract import watch  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.firmware import (  # noqa: E402
    _parse,
    render_arduino_pins,
    render_zephyr_overlay,
)
from pincontract.fix import Patch, apply, render_unified  # noqa: E402
from pincontract.ingest import load_snapshot  # noqa: E402

FIXTURES = ROOT / "fixtures"
RULES = FIXTURES / "pin-rules.json"


def _snap(name: str = "case1-esp32s3-clean.json"):
    return load_snapshot(FIXTURES / name, project="t", page="p")


def _contract(name: str = "case1-esp32s3-clean.json"):
    return build_contract(_snap(name), RuleSet.load(RULES))


class _FakeContract:
    """只带 to_dict 的假契约：导出函数只吃这个，不必真造一份快照。"""

    def __init__(self, doc):
        self._doc = doc

    def to_dict(self):
        return self._doc


class WatchTest(unittest.TestCase):
    def test_fingerprint_sees_same_second_rewrite(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.h"
            f.write_text("#define A 1\n", encoding="utf-8")
            before = watch.fingerprint([str(f)])
            # 只比 mtime 会漏掉同一秒里的两次保存，所以还要比大小
            f.write_text("#define A 12345\n", encoding="utf-8")
            after = watch.fingerprint([str(f)])
            self.assertNotEqual(before, after)
            self.assertEqual(watch.changed(before, after), [str(f.resolve())])

    def test_relative_and_absolute_paths_are_the_same_file(self):
        """同一只文件换个写法（相对 / 绝对）不能算成两只，否则 --watch 会误报全变。"""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.h"
            f.write_text("#define A 1\n", encoding="utf-8")
            abs_fp = watch.fingerprint([str(f)])
            # 换个写法：/ 与 \ 混用、中间多一个 .\，指的仍是同一只文件
            odd = str(f).replace("\\", "/").replace("/a.h", "/./a.h")
            odd_fp = watch.fingerprint([odd])
            self.assertEqual(watch.changed(abs_fp, odd_fp), [])
    def test_no_change_reports_empty(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.c"
            f.write_text("int x;\n", encoding="utf-8")
            fp = watch.fingerprint([d])
            self.assertEqual(watch.changed(fp, watch.fingerprint([d])), [])

    def test_timeout_returns_empty_not_exception(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.h"
            f.write_text("#define A 1\n", encoding="utf-8")
            fp = watch.fingerprint([d])
            hits, now = watch.wait_for_change([d], fp, interval=0.05, timeout=0.3)
            self.assertEqual(hits, [])
            self.assertEqual(now, fp)

    def test_new_file_counts_as_change(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.h").write_text("x\n", encoding="utf-8")
            fp = watch.fingerprint([d])
            (Path(d) / "b.h").write_text("y\n", encoding="utf-8")
            self.assertTrue(watch.changed(fp, watch.fingerprint([d])))

    def test_only_source_suffixes_watched(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "notes.txt").write_text("x", encoding="utf-8")
            self.assertEqual(watch.fingerprint([d]), {})


class PatchTest(unittest.TestCase):
    def _patch(self, d: Path):
        f = d / "app.h"
        f.write_bytes(b"#define A 1\r\n#define B 2\r\n")
        lines = f.read_text(encoding="utf-8").splitlines()
        p = Patch(file=str(f), line=2, macro="B", old_text=lines[1],
                  new_text="#define B 7", reason="test")
        return f, p

    def test_unified_diff_keeps_crlf(self):
        with tempfile.TemporaryDirectory() as d:
            _f, p = self._patch(Path(d))
            text = render_unified([p], root=Path(d))
            # 行尾 \r 必须留在 diff 里，否则 CRLF 文件 git apply 直接拒绝
            self.assertIn("\r\n", text)
            self.assertIn("-#define B 2", text)
            self.assertIn("+#define B 7", text)

    def test_apply_writes_backup_and_selfchecks(self):
        with tempfile.TemporaryDirectory() as d:
            f, p = self._patch(Path(d))
            result = apply([p], backup_dir=str(Path(d) / "bak"))
            self.assertEqual(result.applied, 1)
            self.assertEqual(result.mismatched, [])
            self.assertIn("#define B 7", f.read_text(encoding="utf-8"))
            backups = list((Path(d) / "bak").glob("app.h*"))
            self.assertTrue(backups, "备份目录里应该有原文件")
            self.assertIn("#define B 2", backups[0].read_text(encoding="utf-8"))

    def test_apply_preserves_crlf(self):
        with tempfile.TemporaryDirectory() as d:
            f, p = self._patch(Path(d))
            apply([p])
            self.assertIn("\r\n", f.read_bytes().decode("utf-8"))

    def test_missing_file_goes_to_skipped(self):
        p = Patch(file=str(Path(tempfile.gettempdir()) / "no_such_file_xyz.h"), line=1,
                  macro="A", old_text="a", new_text="b", reason="t")
        result = apply([p])
        self.assertEqual(result.applied, 0)
        self.assertEqual(len(result.skipped), 1)


class RulesCheckTest(unittest.TestCase):
    def test_builtin_rules_are_clean(self):
        report = rules_mod.check(RULES)
        self.assertEqual([i.message for i in report.errors], [])
        # 0.11 加了 msp430-p / pic-gp 两个家族（MSP430 P1.0 / PIC GP5 写法透传），5→7；
        # 0.19 加了 renesas-ra-p（瑞萨 RA 符号 P004 与 FSP 的 BSP_IO_PORT_00_PIN_04 归一），7→8；
        # 0.20 加了 pic-ra-rb（PIC 符号 RA2 / XC8 的 LATBbits.LATB3 归一），8→9；
        # 0.28 加了 8051-p（STC/AT89 的 P1.0，家族限定），9→10
        self.assertEqual(report.families, 10)

    def test_coverage_counts_against_contract(self):
        contract = _contract().to_dict()
        report = rules_mod.check(RULES, contract=contract)
        self.assertEqual(report.total_pins, len(contract["controllers"][0]["pins"]))
        self.assertGreater(report.covered_pins, 0)

    def test_top_level_array_is_error_not_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            p.write_text("[1,2,3]", encoding="utf-8")
            report = rules_mod.check(p)
            self.assertTrue(report.errors)
            self.assertIn("顶层必须是对象", report.errors[0].message)

    def test_broken_regex_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            p.write_text(json.dumps({"familyRules": [
                {"id": "bad", "match": {"pinName": "^(unclosed"}, "gpio": "$1"}
            ]}), encoding="utf-8")
            report = rules_mod.check(p)
            self.assertTrue(any("bad" in i.where for i in report.errors))

    def test_duplicate_id_warns(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            p.write_text(json.dumps({"familyRules": [
                {"id": "dup", "match": {"pinName": "^IO(\\d+)$"}, "gpio": "IO$1"},
                {"id": "dup", "match": {"pinName": "^GP(\\d+)$"}, "gpio": "GP$1"},
            ]}), encoding="utf-8")
            report = rules_mod.check(p)
            self.assertTrue(any(i.level == "warn" and "2 次" in i.message for i in report.issues))

    def test_missing_pin_name_pattern_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            p.write_text(json.dumps({"familyRules": [{"id": "x", "gpio": "$1"}]}), encoding="utf-8")
            report = rules_mod.check(p)
            self.assertTrue(any("match.pinName" in i.message for i in report.errors))


class RulesDraftTest(unittest.TestCase):
    def test_draft_from_uncovered_names(self):
        contract = {
            "controllers": [{"designator": "U1", "pins": [
                {"number": "1", "name": "PA5", "firmwarePin": None, "assignable": True},
                {"number": "2", "name": "PB7", "firmwarePin": None, "assignable": True},
                {"number": "3", "name": "GND", "firmwarePin": None, "assignable": False},
            ]}],
        }
        drafts = rules_mod.draft_family_rules(contract)
        ids = {d["id"] for d in drafts}
        self.assertIn("auto-pa", ids)
        self.assertIn("auto-pb", ids)
        pa = next(d for d in drafts if d["id"] == "auto-pa")
        self.assertEqual(pa["gpio"], "PA$1")
        self.assertIn("PA5", pa["note"])

    def test_odd_shapes_land_in_needs_manual(self):
        contract = {
            "controllers": [{"designator": "U1", "pins": [
                {"number": "1", "name": "P1.02", "firmwarePin": None, "assignable": True},
            ]}],
        }
        drafts = rules_mod.draft_family_rules(contract)
        self.assertEqual([d["id"] for d in drafts], ["needs-manual"])
        # 占位规则的 pattern 必须永不命中，否则会把怪脚名匹配成错编号
        self.assertEqual(drafts[0]["match"]["pinName"], "^(?!)")

    def test_existing_rules_not_duplicated(self):
        contract = _contract().to_dict()
        drafts = rules_mod.draft_family_rules(contract, existing=RuleSet.load(RULES))
        # 内置规则已经覆盖 IO 前缀，不该再生成 auto-io
        self.assertNotIn("auto-io", {d["id"] for d in drafts})

    def test_merge_keeps_original_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            p.write_text(json.dumps({"familyRules": [
                {"id": "keep", "match": {"pinName": "^A(\\d)$"}, "gpio": "A$1"}
            ]}), encoding="utf-8")
            merged = rules_mod.merge_draft(p, [
                {"id": "new", "match": {"pinName": "^B(\\d)$"}, "gpio": "B$1"}
            ])
            self.assertEqual(len(merged["familyRules"]), 2)
            self.assertIn("_draft", merged)
            # 原文件不动：草案必须人看一眼才进主干
            self.assertEqual(len(json.loads(p.read_text(encoding="utf-8"))["familyRules"]), 1)


class ExportTest(unittest.TestCase):
    def test_parse_covers_four_name_shapes(self):
        self.assertEqual(_parse("IO4"), ("gpio_num", "0", 4))
        self.assertEqual(_parse("GPIO7"), ("gpio_num", "0", 7))
        self.assertEqual(_parse("PA5"), ("stm_port", "a", 5))
        self.assertEqual(_parse("P1.02"), ("nrf_port", "1", 2))
        self.assertEqual(_parse("13"), ("bare", "0", 13))
        self.assertIsNone(_parse("VBAT"))

    def test_suffix_pin_names_still_parse(self):
        # 符号里带功能后缀（PA5_SPI1_SCK）必须还能解出 PA5
        self.assertEqual(_parse("PA5_SPI1_SCK"), ("stm_port", "a", 5))

    def test_zephyr_overlay_esp32(self):
        text = render_zephyr_overlay(_contract())
        self.assertIn("/ {", text)
        self.assertIn("led_ctrl: led_ctrl {", text)
        self.assertIn("gpios = <&gpio0 4 GPIO_ACTIVE_HIGH>;", text)
        self.assertIn("led-ctrl-pin = &led_ctrl;", text)

    def test_zephyr_overlay_stm32_ports(self):
        text = render_zephyr_overlay(_contract("case5-stm32f103.json"))
        self.assertIn("gpios = <&gpioa 5 GPIO_ACTIVE_HIGH>;", text)
        self.assertIn("gpios = <&gpiob 6 GPIO_ACTIVE_HIGH>;", text)

    def test_power_and_ground_stay_out_of_overlay(self):
        text = render_zephyr_overlay(_contract())
        self.assertNotIn("gnd:", text)
        self.assertNotIn("3v3:", text)

    def test_low_active_net_gets_low_flag(self):
        doc = {
            "source": {"project": "t", "page": "p"},
            "generatedAt": "-",
            "controllers": [{"designator": "U1", "pins": [
                {"number": "1", "name": "IO4", "net": "LED_N", "firmwarePin": "IO4",
                 "assignable": True, "spare": False},
            ]}],
        }
        text = render_zephyr_overlay(_FakeContract(doc))
        self.assertIn("GPIO_ACTIVE_LOW", text)

    def test_arduino_pins_are_int_constants(self):
        text = render_arduino_pins(_contract())
        self.assertIn("static const uint8_t PIN_LED_CTRL = 4;", text)
        self.assertIn("#include <stdint.h>", text)
        # 必须留一句「跨 core 要核 variant」的说明，不然拿去编译会炸
        self.assertIn("variant.h", text)

    def test_unparsable_pin_becomes_comment_not_number(self):
        doc = {
            "source": {"project": "t", "page": "p"},
            "generatedAt": "-",
            "controllers": [{"designator": "U1", "pins": [
                {"number": "1", "name": "VBAT", "net": "VBAT_SENSE", "firmwarePin": "VBAT",
                 "assignable": True, "spare": False},
            ]}],
        }
        ard = render_arduino_pins(_FakeContract(doc))
        self.assertNotIn("static const uint8_t PIN_VBAT_SENSE =", ard)
        self.assertIn("解析不了", ard)
        zep = render_zephyr_overlay(_FakeContract(doc))
        self.assertIn("解析不出端口与脚号", zep)


class RenderCliTest(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "pincontract", *args],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        )

    def test_render_formats_include_zephyr_and_arduino(self):
        with tempfile.TemporaryDirectory() as d:
            cj = Path(d) / "contract.json"
            r = self._run("gen", str(FIXTURES / "case1-esp32s3-clean.json"),
                          "-o", str(Path(d) / "x.h"), "--json", str(cj))
            self.assertEqual(r.returncode, 0, r.stderr)
            z = self._run("render", str(cj), "--format", "zephyr")
            self.assertEqual(z.returncode, 0, z.stderr)
            self.assertIn("gpios = <", z.stdout)
            a = self._run("render", str(cj), "--format", "arduino")
            self.assertEqual(a.returncode, 0, a.stderr)
            self.assertIn("static const uint8_t", a.stdout)

    def test_gen_writes_zephyr_and_arduino_files(self):
        with tempfile.TemporaryDirectory() as d:
            ov = Path(d) / "b.overlay"
            ah = Path(d) / "pins_arduino.h"
            r = self._run("gen", str(FIXTURES / "case1-esp32s3-clean.json"),
                          "-o", str(Path(d) / "x.h"), "--zephyr", str(ov), "--arduino", str(ah))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("aliases", ov.read_text(encoding="utf-8"))
            self.assertIn("PIN_LED_CTRL", ah.read_text(encoding="utf-8"))

    def test_rules_cli_clean_exit_zero(self):
        r = self._run("rules", "--snapshot", str(FIXTURES / "case1-esp32s3-clean.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("没有发现问题", r.stdout)

    def test_rules_cli_init_writes_draft(self):
        # 用一张只剩 IO 规则的临时表 + STM32 快照：PA/PB 都没人管，草案必须生成。
        # 拿内置表测不出来——它已经把 case1 的 IO 前缀全覆盖了，会走「没需要补的」分支。
        with tempfile.TemporaryDirectory() as d:
            thin = Path(d) / "thin.json"
            thin.write_text(json.dumps({"familyRules": [
                {"id": "espressif-io", "match": {"pinName": "^IO(\\d{1,2})$"}, "gpio": "$1"}]}),
                encoding="utf-8")
            out = Path(d) / "draft.json"
            r = self._run("rules", "--rules", str(thin),
                          "--snapshot", str(FIXTURES / "case5-stm32f103.json"),
                          "--init", "-o", str(out))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(out.exists())
            doc = json.loads(out.read_text(encoding="utf-8"))
            ids = {f["id"] for f in doc["familyRules"]}
            self.assertIn("auto-pa", ids)

    def test_fix_patch_file_is_applyable_text(self):
        with tempfile.TemporaryDirectory() as d:
            fw = Path(d) / "fw"
            fw.mkdir()
            (fw / "app_pins.h").write_text(
                "#define BOARD_U1_LED_CTRL 4\n#define BOARD_U1_BUTTON 5\n", encoding="utf-8")
            pj = Path(d) / "fix.patch"
            r = self._run("fix", str(FIXTURES / "case2-esp32s3-repin.json"),
                          "--firmware", str(fw), "--patch", str(pj))
            self.assertEqual(r.returncode, 0, r.stderr)
            text = pj.read_text(encoding="utf-8")
            self.assertIn("--- ", text)
            self.assertIn("+++ ", text)
            self.assertIn("-#define BOARD_U1_LED_CTRL 4", text)
            self.assertIn("+#define BOARD_U1_LED_CTRL 7", text)
            # 源码本身不该被改（--patch 不是 --apply）
            self.assertIn("BOARD_U1_LED_CTRL 4", (fw / "app_pins.h").read_text(encoding="utf-8"))


class WatchCliTest(unittest.TestCase):
    """--watch 的失败面：不能因为输入有问题就进死循环空等。

    评审实测过：没给 --firmware 时先报一句错，然后进空指纹永久等待，
    timeout 124 挂住整个 CI。这三种情况都必须在首轮失败后当场退出。
    """

    def _run(self, *args, timeout=60):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "pincontract", *args],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            timeout=timeout,
        )

    def test_watch_without_firmware_exits_one(self):
        r = self._run("check", str(FIXTURES / "case1-esp32s3-clean.json"), "--watch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("--watch 需要 --firmware", r.stderr)

    def test_watch_with_missing_firmware_exits_one(self):
        r = self._run("check", str(FIXTURES / "case1-esp32s3-clean.json"),
                      "--firmware", str(FIXTURES / "no-such-dir"), "--watch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("不进监视循环", r.stderr)

    def test_watch_with_empty_directory_exits_one(self):
        with tempfile.TemporaryDirectory() as d:
            r = self._run("check", str(FIXTURES / "case1-esp32s3-clean.json"),
                          "--firmware", d, "--watch")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("不进监视循环", r.stderr)

if __name__ == "__main__":
    unittest.main()
