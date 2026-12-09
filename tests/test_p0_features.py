"""P0 三项（基线 / 改版影响 / HTML 看板）的回归测试。

这三项都是「让人能信」的功能，所以测试也咬可信性本身：
- 基线：压掉的是老账、新增的照报、修好的报 stale、指纹不受行号影响。
- 改版影响：新冲突与改版前就有的分开列，一条冲突只挂一条变更，应改成取的是固件脚名。
- 看板：单文件无外链、角色真的上色、外部字符串被转义。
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

from pincontract import baseline as baseline_mod  # noqa: E402
from pincontract import impact as impact_mod  # noqa: E402
from pincontract import report_html  # noqa: E402
from pincontract.cli import main  # noqa: E402
from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import load_snapshot  # noqa: E402
from pincontract.lint import Conflict  # noqa: E402
from pincontract.schdiff import Change  # noqa: E402

FIX = ROOT / "fixtures"
CASE1 = str(FIX / "case1-esp32s3-clean.json")
CASE2 = str(FIX / "case2-esp32s3-repin.json")
DRIFT = str(FIX / "firmware" / "esp32s3-drift")
RULES = RuleSet.load(FIX / "pin-rules.json")


def _quiet(fn, *a, **kw):
    """跑一次 CLI，收走它的话，只留退出码与 stderr。"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = fn(*a, **kw)
    return code, out.getvalue(), err.getvalue()


def _mk(doc=None):
    return Conflict(
        code=doc.get("code", "PIN_NUMBER_MISMATCH") if doc else "PIN_NUMBER_MISMATCH",
        severity=doc.get("severity", "error") if doc else "error",
        macro=(doc or {}).get("macro", "BOARD_U1_LED_CTRL"),
        firmware_pin=(doc or {}).get("firmwarePin", "4"),
        schematic_pin=(doc or {}).get("schematicPin", "U1.7"),
        net=(doc or {}).get("net", "LED_CTRL"),
        message="m",
        fix="f",
        file="app_pins.h",
        line=(doc or {}).get("line", 13),
    )


class BaselineFingerprintTest(unittest.TestCase):
    def test_same_problem_different_line_same_fingerprint(self):
        """宏搬家、行号变了，还是同一条问题——不然每次格式化都变红。"""
        a = _mk({"line": 13})
        b = _mk({"line": 400})
        self.assertEqual(baseline_mod.fingerprint(a), baseline_mod.fingerprint(b))

    def test_new_wrong_value_is_a_new_problem(self):
        """同一个宏从写错 4 改成写错 5，是新的错，不能沿用旧豁免。"""
        a = _mk({"firmwarePin": "4"})
        b = _mk({"firmwarePin": "5"})
        self.assertNotEqual(baseline_mod.fingerprint(a), baseline_mod.fingerprint(b))

    def test_different_macro_is_new(self):
        a = _mk({"macro": "BOARD_U1_LED_CTRL"})
        b = _mk({"macro": "BOARD_U1_BUTTON"})
        self.assertNotEqual(baseline_mod.fingerprint(a), baseline_mod.fingerprint(b))


class BaselineFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pc-baseline-"))

    def test_roundtrip(self):
        base = baseline_mod.build([_mk(), _mk({"macro": "BOARD_U1_BUTTON", "net": "BUTTON"})])
        path = self.tmp / "b.json"
        path.write_text(json.dumps(base.to_dict(), ensure_ascii=False), encoding="utf-8")
        back = baseline_mod.load(path)
        self.assertEqual(len(back), 2)
        self.assertEqual(set(back.entries), set(base.entries))

    def test_duplicate_fingerprint_counts(self):
        base = baseline_mod.build([_mk(), _mk()])
        self.assertEqual(len(base), 1)
        self.assertEqual(base.entries[baseline_mod.fingerprint(_mk())].count, 2)

    def test_top_level_must_be_object(self):
        path = self.tmp / "b.json"
        path.write_text("[1,2,3]", encoding="utf-8")
        with self.assertRaises(ValueError):
            baseline_mod.load(path)

    def test_filter_suppresses_only_known(self):
        known = _mk()
        fresh = _mk({"firmwarePin": "9", "macro": "BOARD_U1_BUTTON", "net": "BUTTON"})
        base = baseline_mod.build([known])
        res = baseline_mod.filter_conflicts([known, fresh], base)
        self.assertEqual(res.counts()["kept"], 1)
        self.assertEqual(res.counts()["suppressed"], 1)
        self.assertEqual([c.macro for c in res.kept], [fresh.macro])

    def test_stale_reported(self):
        gone = _mk({"macro": "BOARD_U1_OLD", "net": "OLD"})
        base = baseline_mod.build([gone])
        res = baseline_mod.filter_conflicts([], base)
        self.assertEqual(len(res.stale), 1)
        self.assertEqual(res.stale[0].macro, "BOARD_U1_OLD")

    def test_no_baseline_keeps_everything(self):
        res = baseline_mod.filter_conflicts([_mk(), _mk({"firmwarePin": "9"})], None)
        self.assertEqual(res.counts()["suppressed"], 0)
        self.assertEqual(len(res.kept), 2)


class BaselineCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pc-baseline-cli-"))

    def test_write_then_read_suppresses_and_exits_zero(self):
        base = self.tmp / "b.json"
        code, _, _ = _quiet(main, ["check", CASE2, "--firmware", DRIFT, "--write-baseline", str(base)])
        self.assertEqual(code, 2)  # 写的那次照常报全量，让人看见记了什么
        self.assertTrue(base.exists())
        code, out, err = _quiet(main, ["check", CASE2, "--firmware", DRIFT, "--baseline", str(base)])
        self.assertEqual(code, 0)
        self.assertIn("压掉", err)

    def test_write_baseline_does_not_read_itself(self):
        """--write-baseline 那一次必须是全量，否则人不知道自己签收了什么。"""
        base = self.tmp / "b.json"
        code, _, err = _quiet(main, ["check", CASE2, "--firmware", DRIFT, "--write-baseline", str(base)])
        self.assertEqual(code, 2)
        self.assertNotIn("压掉", err)

    def test_stale_hint_printed(self):
        """基线是从 case2 写的（2 条），拿 case1 来查只有 1 条 → 另 1 条该被点名。"""
        base = self.tmp / "b.json"
        _quiet(main, ["check", CASE2, "--firmware", DRIFT, "--write-baseline", str(base)])
        code, _, err = _quiet(main, ["check", CASE1, "--firmware", DRIFT, "--baseline", str(base)])
        self.assertIn("没再出现", err)
        self.assertEqual(code, 0)

    def test_write_and_read_together_filters_by_old(self):
        """写的是当前全量、读的是磁盘上的旧基线：一次命令完成"按老账报 + 签收新账"。"""
        base = self.tmp / "b.json"
        _quiet(main, ["check", CASE2, "--firmware", DRIFT, "--write-baseline", str(base)])
        code, _, err = _quiet(
            main, ["check", CASE2, "--firmware", DRIFT,
                   "--baseline", str(base), "--write-baseline", str(base)]
        )
        self.assertEqual(code, 0)
        self.assertIn("压掉 2 条", err)

    def test_missing_baseline_file_errors(self):
        code, _, err = _quiet(main, ["check", CASE2, "--firmware", DRIFT,
                                     "--baseline", str(self.tmp / "nope.json")])
        self.assertNotEqual(code, 0)


class ImpactTest(unittest.TestCase):
    def _report(self):
        return impact_mod.analyse(load_snapshot(CASE1), load_snapshot(CASE2), RULES,
                                  firmware_pins=_firmware_pins(DRIFT))

    def test_new_and_preexisting_separated(self):
        rep = self._report()
        new_keys = {baseline_mod.fingerprint(c) for c in rep.new_conflicts}
        old_keys = {baseline_mod.fingerprint(c) for c in rep.old_conflicts}
        self.assertTrue(new_keys)
        self.assertFalse(new_keys & old_keys)

    def test_each_conflict_attributed_to_one_change(self):
        rep = self._report()
        seen = []
        for item in rep.impacts:
            seen.extend(id(c) for c in item.conflicts)
        self.assertEqual(len(seen), len(set(seen)))

    def test_expected_value_is_firmware_pin_name(self):
        """改版报告里的「应改成」必须是固件脚名（PA5），不是物理脚号（2）。"""
        rep = self._report()
        staged = [i for i in rep.impacts if i.patches]
        self.assertTrue(staged)
        self.assertEqual(impact_mod._patched_value(staged[0].patches[0]), "7")

    def test_summary_counts_add_up(self):
        rep = self._report()
        s = rep.summary()
        self.assertEqual(s["changes"], len(rep.changes))
        self.assertEqual(s["newConflicts"], len(rep.new_conflicts))
        self.assertEqual(s["preExisting"], len(rep.old_conflicts))

    def test_no_change_no_impact(self):
        rep = impact_mod.analyse(load_snapshot(CASE1), load_snapshot(CASE1), RULES)
        self.assertEqual(rep.changes, [])
        self.assertEqual(rep.new_conflicts, [])

    def test_cli_impact_exit_2_when_new_error(self):
        code, out, _ = _quiet(main, ["impact", CASE1, CASE2, "--firmware", DRIFT])
        self.assertEqual(code, 2)
        self.assertIn("改版影响", out)

    def test_cli_impact_exit_0_when_preexisting_only(self):
        """改版前就有的冲突不该卡住这次改版。"""
        code, _, _ = _quiet(main, ["impact", CASE1, CASE1, "--firmware", DRIFT])
        self.assertEqual(code, 0)


def _firmware_pins(path):
    from pincontract.lint import scan_firmware
    scan = scan_firmware([path])
    assert scan.ok, scan.to_dict()
    return list(scan.pins)


class HtmlTest(unittest.TestCase):
    def _doc(self):
        snap = load_snapshot(CASE1)
        return build_contract(snap, RULES).to_dict()

    def test_self_contained(self):
        page = report_html.render_html(self._doc())
        self.assertIn("<!doctype html>", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("<link", page.lower())

    def test_roles_colored_not_all_default(self):
        page = report_html.render_html(self._doc())
        for role_bg in ("#e7f0f9", "#fdeaea", "#eeeeee", "#fff4dc", "#e9f7ee"):
            self.assertIn(role_bg, page)
        self.assertNotIn("--unknown-bg", page)

    def test_floating_pins_marked(self):
        page = report_html.render_html(self._doc())
        self.assertIn("悬空", page)

    def test_external_strings_escaped(self):
        snap = load_snapshot(CASE1)
        doc = build_contract(snap, RULES).to_dict()
        doc["source"]["project"] = "<img src=x onerror=alert(1)>"
        doc["controllers"][0]["pins"][0]["net"] = "</div><script>alert(2)</script>"
        page = report_html.render_html(doc)
        self.assertNotIn("<img src=x", page)
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;", page)

    def test_conflict_and_change_rows_rendered(self):
        doc = self._doc()
        page = report_html.render_html(
            doc,
            conflicts=[_mk().to_dict()],
            changes=[Change("PIN_NET_CHANGED", "U1", "7", "-", "LED_CTRL", "U1.7 新接网络 LED_CTRL").to_dict()],
        )
        self.assertIn("PIN_NUMBER_MISMATCH", page)
        self.assertIn("PIN_NET_CHANGED", page)

    def test_impact_rows_show_what_to_write(self):
        """改版影响表里「应改成」必须写固件该写的值（7），不能是物理脚号。"""
        snap1 = load_snapshot(CASE1)
        snap2 = load_snapshot(CASE2)
        from pincontract.lint import scan_firmware

        report = impact_mod.analyse(
            snap1, snap2, RULES, firmware_pins=scan_firmware([DRIFT]).pins
        )
        doc = build_contract(snap2, RULES).to_dict()
        page = report_html.render_html(
            doc,
            conflicts=[c.to_dict() for c in report.new_conflicts],
            changes=[c.to_dict() for c in report.changes],
            impacts=[i.to_dict() for i in report.impacts],
        )
        self.assertIn("受影响的宏", page)
        self.assertIn("BOARD_U1_LED_CTRL", page)
        # 补丁新行里写的是 7，页面必须跟着
        self.assertIn(">7<", page)
        # 没宏指向的变更也要照样列出来，不能静默藏掉
        self.assertIn("固件里没有宏指向这条变更", page)

    def test_cli_html_written_for_all_three_commands(self):
        tmp = Path(tempfile.mkdtemp(prefix="pc-html-"))
        for args, name in (
            (["gen", CASE1, "-o", str(tmp / "a.h"), "--html", str(tmp / "a.html")], "a.html"),
            (["check", CASE2, "--firmware", DRIFT, "--html", str(tmp / "b.html")], "b.html"),
            (["impact", CASE1, CASE2, "--firmware", DRIFT, "--html", str(tmp / "c.html")], "c.html"),
        ):
            with self.subTest(name=name):
                _quiet(main, args)
                self.assertTrue((tmp / name).exists(), name)
                self.assertGreater((tmp / name).stat().st_size, 2000)


if __name__ == "__main__":
    unittest.main()