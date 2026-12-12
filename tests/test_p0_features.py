"""P0 三项（基线 / 改版影响 / HTML 看板）的回归测试。

这三项都是「让人能信」的功能，所以测试也咬可信性本身：
- 基线：压掉的是老账、新增的照报、修好的报 stale、指纹不受行号影响。
- 改版影响：新冲突与改版前就有的分开列，一条冲突只挂一条变更，应改成取的是固件脚名。
- 看板：单文件无外链、角色真的上色、外部字符串被转义。
"""

from __future__ import annotations

import io
import json
import os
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
from pincontract.lint import Conflict, check as lint_check, scan_firmware  # noqa: E402
from pincontract.schdiff import Change  # noqa: E402

FIX = ROOT / "fixtures"
CASE1 = str(FIX / "case1-esp32s3-clean.json")
CASE2 = str(FIX / "case2-esp32s3-repin.json")
CASE4_PCB = str(FIX / "case4-pcb-drift.json")
CASE3_MULTI = str(FIX / "case3-multi-controller.json")
DRIFT = str(FIX / "firmware" / "esp32s3-drift")
RULES = RuleSet.load(FIX / "pin-rules.json")


def scan_pins(path):
    """只取宏列表，扫不动就当没扫到（测试里不关心 problems）。"""
    return scan_firmware([path]).pins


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
        """写另一份、读这一份：一次命令完成"按老账报 + 签收新账"。"""
        old_base = self.tmp / "old.json"
        new_base = self.tmp / "new.json"
        _quiet(main, ["check", CASE2, "--firmware", DRIFT, "--write-baseline", str(old_base)])
        code, _, err = _quiet(
            main, ["check", CASE2, "--firmware", DRIFT,
                   "--baseline", str(old_base), "--write-baseline", str(new_base)]
        )
        self.assertEqual(code, 0)
        # 0.11 起多了 FIRMWARE_PIN_ON_SPARE：APP_LED_ALT=4 在改版后落在空闲脚上
        self.assertIn("压掉 3 条", err)
        self.assertTrue(new_base.exists())

    def test_same_path_write_and_read_does_not_swallow_itself(self):
        """同一只文件既写又读会把刚记的账当场压掉：必须只写不读、照常报全量。

        这条是评审实测出来的：写进 b.json 再读 b.json，2 条新账被自己压成 0 条、
        exit 0，比不写基线还干净，人以为已经签收了，其实什么也没拦住。
        """
        base = self.tmp / "b.json"
        code, _, err = _quiet(
            main, ["check", CASE2, "--firmware", DRIFT,
                   "--baseline", str(base), "--write-baseline", str(base)]
        )
        self.assertEqual(code, 2)          # 全量照报，error 还在
        self.assertNotIn("压掉", err)
        self.assertIn("同一个文件", err)

    def test_same_path_detected_through_different_spelling(self):
        """同一只文件换个写法（多一段 ./）也要认出来，不能靠字符串相等。"""
        base = self.tmp / "b.json"
        odd = os.path.join(str(self.tmp), ".", "b.json")
        code, _, err = _quiet(
            main, ["check", CASE2, "--firmware", DRIFT,
                   "--baseline", odd, "--write-baseline", str(base)]
        )
        self.assertEqual(code, 2)
        self.assertIn("同一个文件", err)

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
        # 内联 <script> 是筛选脚本，仍属自包含；外链引用才是断链风险。
        low = page.lower()
        self.assertNotIn("<script src", low)
        self.assertNotIn("<link", low)
        self.assertNotIn("src=\"http", low)

    def test_roles_colored_not_all_default(self):
        page = report_html.render_html(self._doc())
        for role_bg in ("#e7f0f9", "#fdeaea", "#eeeeee", "#fff4dc", "#e9f7ee"):
            self.assertIn(role_bg, page)
        self.assertNotIn("--unknown-bg", page)

    def test_dashboard_v2_dark_print_filter_scroll(self):
        """看板 v2 四件事：深色跟随系统、打印样式、筛选框、窄屏横滚。"""
        page = report_html.render_html(self._doc())
        self.assertIn("prefers-color-scheme:dark", page)
        self.assertIn("@media print", page)
        # 筛选：可搜文本 data-k 与输入框、无命中提示都要在。
        self.assertIn("data-k=", page)
        self.assertIn("pc-filter", page)
        self.assertIn("pc-nohit", page)
        # 窄屏横向滚动容器；桌面 900px 以上恢复 visible 让表头吸顶。
        self.assertIn(".tbl-box", page)
        self.assertIn("overflow-x:auto", page)
        self.assertIn("@media (min-width:900px){.tbl-box{overflow:visible}}", page)
        # 角色类落在卡片与图例上，颜色不再走内联 style。
        self.assertIn("pin-role-gpio", page)
        self.assertIn("pin-role-reserved", page)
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
            firmware_scanned=report.firmware_scanned,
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


    def test_board_shows_alert_when_firmware_not_scanned(self):
        """看板比终端更容易被当成"全绿"：没扫固件必须顶上一条红字。"""
        doc = build_contract(load_snapshot(CASE2), RULES).to_dict()
        page = report_html.render_html(
            doc, version="0.0.0",
            firmware="src", firmware_scanned=False, firmware_note="路径不存在")
        self.assertIn("固件没有扫成功", page)
        self.assertIn("路径不存在", page)

class ImpactScanFailureTest(unittest.TestCase):
    """固件没扫成时不许说"没有新冲突"。

    "0 条新增冲突" 和 "根本没扫" 输出长得一样，后果差一版板：
    前者可以过 CI，后者过 CI 等于没检查。所以扫失败必须退出 1，
    报告里也必须明写覆没覆盖固件侧。
    """

    def test_missing_firmware_exits_one_and_says_so(self):
        code, out, err = _quiet(main, [
            "impact", CASE1, CASE2, "--firmware", str(FIX / "no-such-dir")])
        self.assertEqual(code, 1)
        self.assertIn("固件没有扫成功", out)
        self.assertIn("一条都没核对", out)
        self.assertIn("FIRMWARE_PATH_MISSING", err)

    def test_good_firmware_exits_two_on_new_error(self):
        """对照组：扫成功时看到新错就退 2，别把扫失败的 1 混进来。"""
        code, _, _ = _quiet(main, ["impact", CASE1, CASE2, "--firmware", DRIFT])
        self.assertEqual(code, 2)

    def test_no_firmware_says_not_checked(self):
        code, out, _ = _quiet(main, ["impact", CASE1, CASE2])
        self.assertEqual(code, 0)
        self.assertIn("没有给固件目录", out)

    def test_report_flags_carry_firmware_state(self):
        rep = impact_mod.analyse(load_snapshot(CASE1), load_snapshot(CASE2), RULES,
                                 firmware_scanned=False, firmware_note="扫不动")
        self.assertFalse(rep.firmware_scanned)
        self.assertEqual(rep.firmware_note, "扫不动")
        self.assertFalse(rep.to_dict()["firmwareScanned"])

    def test_summary_line_never_claims_zero_when_unscanned(self):
        """摘要行会被复制进 issue/PR：没扫成功时不许出现"新增冲突 0 条"。"""
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = _quiet(main, [
                "impact", CASE1, CASE2, "--firmware", str(FIX / "no-such-dir"),
                "--json", str(Path(d) / "r.json")])
            self.assertEqual(code, 1)
            self.assertIn("固件侧未核对", out)
            self.assertNotIn("新增冲突 0 条", out)

    def test_empty_firmware_exits_one_like_check_does(self):
        """扫到 0 个宏不算扫成功：impact 必须和 check 一个口径（exit 1）。"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            imp_code, imp_out, imp_err = _quiet(main, [
                "impact", CASE1, CASE2, "--firmware", d])
            chk_code, chk_out, _ = _quiet(main, [
                "check", CASE2, "--firmware", d])
        self.assertEqual(chk_code, 1, chk_out)
        self.assertEqual(imp_code, 1, imp_out)
        self.assertIn("FIRMWARE_NO_PINS", imp_err)
        self.assertIn("不能下", imp_out)
        self.assertNotIn("改版没有引入新的固件冲突", imp_out)

    def test_empty_firmware_markdown_does_not_say_no_change_needed(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            md = Path(d, "r.md")
            code, _, _ = _quiet(main, [
                "impact", CASE1, CASE2, "--firmware", d, "--markdown", str(md)])
            text = md.read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("固件侧没核对", text)
        self.assertNotIn("无需改动", text)

    def test_empty_firmware_board_shows_alert(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            page = Path(d, "b.html")
            code, _, _ = _quiet(main, [
                "impact", CASE1, CASE2, "--firmware", d, "--html", str(page)])
            html = page.read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn('class="alert"', html)
        self.assertIn("固件侧没核对", html)
        self.assertNotIn("无需改动", html)

    def test_markdown_hides_counts_when_unscanned(self):
        """数字最容易被当结论：没扫成时不许印「新增冲突 0 条」。"""
        with tempfile.TemporaryDirectory() as d:
            md = Path(d, "r.md")
            _quiet(main, ["impact", CASE1, CASE2, "--firmware", str(FIX / "no-such-dir"),
                          "--markdown", str(md)])
            text = md.read_text(encoding="utf-8")
        self.assertIn("新增冲突：未核对", text)
        self.assertNotIn("新增冲突 0 条", text)

    def test_markdown_no_firmware_also_says_unchecked(self):
        with tempfile.TemporaryDirectory() as d:
            md = Path(d, "r.md")
            _quiet(main, ["impact", CASE1, CASE2, "--markdown", str(md)])
            text = md.read_text(encoding="utf-8")
        self.assertIn("新增冲突：未核对", text)
        self.assertNotIn("新增冲突 0 条", text)

    def test_markdown_scanned_still_prints_counts(self):
        """对照组：真扫过就得给数字，别把三态压成一律「未核对」。"""
        with tempfile.TemporaryDirectory() as d:
            md = Path(d, "r.md")
            _quiet(main, ["impact", CASE1, CASE2, "--firmware", DRIFT, "--markdown", str(md)])
            text = md.read_text(encoding="utf-8")
        # 0.11 起多了 FIRMWARE_PIN_ON_SPARE（新增空闲脚告警），新增冲突 1→2 条
        self.assertIn("新增冲突 2 条", text)

    def test_board_hides_green_zero_when_unscanned(self):
        """看板上的绿色 0 会被读成「查过、干净」，没核对就得写「未核对」。"""
        with tempfile.TemporaryDirectory() as d:
            page = Path(d, "b.html")
            _quiet(main, ["impact", CASE1, CASE2, "--firmware", str(FIX / "no-such-dir"),
                          "--html", str(page)])
            html = page.read_text(encoding="utf-8")
        self.assertIn("未核对", html)
        self.assertNotIn('<div class="stat ok"><b>0</b><span>固件冲突（error）</span>', html)

    def test_board_without_firmware_says_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            page = Path(d, "b.html")
            _quiet(main, ["impact", CASE1, CASE2, "--html", str(page)])
            html = page.read_text(encoding="utf-8")
        self.assertIn("这一页没有接固件", html)
        self.assertIn("未核对", html)

    def test_board_scanned_keeps_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            page = Path(d, "b.html")
            _quiet(main, ["impact", CASE1, CASE2, "--firmware", DRIFT, "--html", str(page)])
            html = page.read_text(encoding="utf-8")
        # 改版页的卡只算"这次新冒出来的"，所以标签是「新增冲突」而不是「固件冲突」。
        self.assertIn("新增冲突（error）</span>", html)
        self.assertNotIn("未核对", html)

    def test_check_board_marks_unscanned_when_zero_macros(self):
        """check 空宏时页面已经写出去了，那一页也不能显示绿色 0。"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            page = Path(d, "b.html")
            code, out, _ = _quiet(main, ["check", CASE2, "--firmware", d, "--html", str(page)])
            html = page.read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("一条差异都没比对", out)
        self.assertIn("未核对", html)

    def test_check_markdown_when_zero_macros_says_no_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            md = Path(d, "r.md")
            _quiet(main, ["check", CASE2, "--firmware", d, "--markdown", str(md)])
            text = md.read_text(encoding="utf-8")
        self.assertIn("固件侧没有核对", text)
        self.assertNotIn("没有发现差异。", text)

    def test_summary_line_marks_missing_firmware(self):
        code, out, _ = _quiet(main, [
            "impact", CASE1, CASE2, "--json", str(Path(tempfile.mkdtemp()) / "r.json")])
        self.assertEqual(code, 0)
        self.assertIn("未给固件", out)

class UnifiedRenderingTest(unittest.TestCase):
    """同一份结果只许有一种说法。

    判定散在四个渲染器里各写一遍时，最先出问题的不是数字错，而是四处说得不一样：
    终端说"一条都没比对"，JSON 里却躺着 4 条。修法是把判定收到 lint 一处，
    渲染器只负责画。这一组就是钉这个。
    """

    def test_lint_skips_signal_section_when_firmware_not_read(self):
        doc = build_contract(load_snapshot(CASE1), RULES)
        with_read = lint_check(doc, [], prefix="BOARD_", firmware_read=True)
        without_read = lint_check(doc, [], prefix="BOARD_", firmware_read=False)
        codes = {c.code for c in with_read}
        self.assertIn("SIGNAL_MISSING_IN_FIRMWARE", codes)
        self.assertEqual(without_read, [])

    def test_zero_macro_run_says_zero_everywhere(self):
        """终端 / JSON / MD / HTML 四路必须同一个 0，不许只有 MD 藏着。"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            js, md, page = Path(d, "r.json"), Path(d, "r.md"), Path(d, "r.html")
            code, out, _ = _quiet(main, [
                "check", CASE1, "--firmware", d,
                "--json", str(js), "--markdown", str(md), "--html", str(page)])
            data = json.loads(js.read_text(encoding="utf-8"))
            md_text = md.read_text(encoding="utf-8")
            html = page.read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertEqual(data["summary"]["info"], 0, data["summary"])
        self.assertEqual(data["conflicts"], [])
        self.assertNotIn("SIGNAL_MISSING_IN_FIRMWARE", out)
        self.assertNotIn("SIGNAL_MISSING_IN_FIRMWARE", md_text)
        self.assertNotIn("SIGNAL_MISSING_IN_FIRMWARE", html)

    def test_impact_page_shows_preexisting_conflicts(self):
        """只有老账时，页面不许是一张绿色的 0。"""
        rep = impact_mod.analyse(load_snapshot(CASE2), load_snapshot(CASE1), RULES,
                                 firmware_pins=scan_pins(DRIFT))
        self.assertEqual(rep.new_conflicts, [])
        self.assertTrue(rep.old_conflicts)
        html = report_html.render_html(
            build_contract(load_snapshot(CASE1), RULES).to_dict(),
            version="0.0.0",
            conflicts=[c.to_dict() for c in rep.new_conflicts],
            old_conflicts=[c.to_dict() for c in rep.old_conflicts],
            impacts=[i.to_dict() for i in rep.impacts],
            firmware=DRIFT, firmware_scanned=rep.firmware_scanned)
        self.assertIn("改版前已有", html)
        self.assertIn("改版前就有的冲突", html)
        self.assertIn("新增冲突（error）", html)

    def test_zero_macro_with_pcb_keeps_board_conflicts(self):
        """空宏 + PCB 快照：图板对账靠 PCB 算，与固件无关，不能被"没扫到宏"连坐。

        这是组合场景——单看空宏是 0 条，单看 PCB 是 3 条，凑一起时终端先说
        「一条都没比对」再列 3 条，而 MD 因为 macros==0 提前 return 全藏了。
        """
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            js, md, page = Path(d, "r.json"), Path(d, "r.md"), Path(d, "r.html")
            code, _, _ = _quiet(main, [
                "check", CASE4_PCB, "--firmware", d,
                "--json", str(js), "--markdown", str(md), "--html", str(page)])
            data = json.loads(js.read_text(encoding="utf-8"))
            md_text = md.read_text(encoding="utf-8")
            html = page.read_text(encoding="utf-8")
            # 给了 --json/--md/--html 时终端只剩「已写出」几行，终端语句要单独跑一次。
            _, out, _ = _quiet(main, [
                "check", CASE4_PCB, "--firmware", d])
        board = [c for c in data["conflicts"] if c["code"].startswith("PCB_")]
        self.assertEqual(code, 1)
        self.assertGreaterEqual(len(board), 3, data["summary"])
        # 四路都要带着这批图板冲突，不能只有 JSON 有。
        self.assertIn("PCB_NET_MEMBER_MISMATCH", out)
        self.assertIn("PCB_NET_MEMBER_MISMATCH", md_text)
        self.assertIn("PCB_NET_MEMBER_MISMATCH", html)
        # 也不许把它们说成固件冲突。
        self.assertIn("图板", out)
        self.assertIn("图板", md_text)
        self.assertIn("图板冲突", html)
        self.assertNotIn("SIGNAL_MISSING_IN_FIRMWARE", md_text)

    def test_zero_macro_contract_conflicts_not_labeled_pcb(self):
        """空宏 + 契约错误：标签不许按「有冲突就是图板」来猜。

        case3 的 6 条 CONTRACT_MULTI_CONTROLLER_PIN_ON_NET 是契约生成阶段判出来
        的，与 PCB 快照无关；三个渲染层（终端 / MD / 看板）都按 PCB_ 前缀猜来源，
        就把它标成「图板对账/图板冲突」。按 conflict_source 分流后必须说「契约」。
        """
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            js, md, page = Path(d, "r.json"), Path(d, "r.md"), Path(d, "r.html")
            code, _, _ = _quiet(main, [
                "check", CASE3_MULTI, "--firmware", d,
                "--json", str(js), "--markdown", str(md), "--html", str(page)])
            data = json.loads(js.read_text(encoding="utf-8"))
            md_text = md.read_text(encoding="utf-8")
            html = page.read_text(encoding="utf-8")
            # 给了三个输出文件时终端只剩「已写出」几行，终端语句单独跑一次。
            _, out, _ = _quiet(main, [
                "check", CASE3_MULTI, "--firmware", d])
            contract = [c for c in data["conflicts"] if c["code"].startswith("CONTRACT_")]
        self.assertEqual(code, 1)
        self.assertGreaterEqual(len(contract), 6, data["summary"])
        self.assertIn("契约规则差异", out)
        self.assertNotIn("图板对账", out)
        self.assertIn("契约规则的差异", md_text)
        self.assertNotIn("图板对账", md_text)
        self.assertIn("契约冲突（error）", html)
        self.assertNotIn("图板冲突", html)
        self.assertNotIn("固件冲突", html)
    def test_zero_change_impact_still_lists_preexisting(self):
        """零变更 + 仅老账：MD 不许因为"图侧没动"提前 return 把老账吞了。"""
        with tempfile.TemporaryDirectory() as d:
            md, page = Path(d, "r.md"), Path(d, "r.html")
            code, out, _ = _quiet(main, [
                "impact", CASE1, CASE1, "--firmware", DRIFT,
                "--markdown", str(md), "--html", str(page), "--json", str(Path(d, "r.json"))])
            md_text = md.read_text(encoding="utf-8")
            html = page.read_text(encoding="utf-8")
            data = json.loads(Path(d, "r.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(data["summary"]["changes"], 0)
        self.assertGreater(data["summary"]["preExisting"], 0)
        self.assertIn("图侧没有任何变更", md_text)
        self.assertIn("改版前就有的冲突", md_text)
        self.assertIn("改版前就有的冲突", html)
        self.assertIn("改版前已有", html)
        # 零变更时 impacts 为空，光靠它推不出"改版页"，卡片标签会退回"固件冲突"。
        self.assertIn("新增冲突（error）", html)
        self.assertNotIn("固件冲突（error）", html)
    def test_check_board_keeps_plain_labels(self):
        """对照组：非改版页不该出现「新增冲突」。"""
        doc = build_contract(load_snapshot(CASE2), RULES).to_dict()
        page = report_html.render_html(doc, version="0.0.0", conflicts=[],
                                       firmware="src", firmware_scanned=True)
        self.assertIn("固件冲突（error）", page)
        self.assertNotIn("新增冲突（error）", page)

    def test_fix_does_not_invent_missing_macros(self):
        """fix 也走 lint：0 个宏时它不该凭"信号缺失"编出补丁。"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            code, out, _ = _quiet(main, ["fix", CASE1, "--firmware", d])
        self.assertEqual(code, 1)
        self.assertNotIn("SIGNAL_MISSING_IN_FIRMWARE", out)

    def test_fix_flags_zero_macros_like_check(self):
        """0 个宏时 fix 也要像 check 一样退 1 并点出 FIRMWARE_NO_PINS——
        否则它会算出"没有可修项"再退 0，读起来就是"已经修好了"。"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "nopin.h").write_text("/* only a comment */\n", encoding="utf-8")
            fix_code, fix_out, fix_err = _quiet(main, ["fix", CASE1, "--firmware", d])
            chk_code, _, _ = _quiet(main, ["check", CASE1, "--firmware", d])
        self.assertEqual(fix_code, 1)
        self.assertEqual(chk_code, 1)
        self.assertIn("FIRMWARE_NO_PINS", fix_out + fix_err)
        self.assertNotIn("没有可自动修的引脚号", fix_out)

    def test_impact_json_and_board_agree_on_preexisting(self):
        """JSON 的 preExisting 与页面那张「改版前已有」卡必须是同一个数。"""
        with tempfile.TemporaryDirectory() as d:
            data_path, page = Path(d, "r.json"), Path(d, "r.html")
            _quiet(main, ["impact", CASE2, CASE1, "--firmware", DRIFT,
                          "--json", str(data_path), "--html", str(page)])
            data = json.loads(data_path.read_text(encoding="utf-8"))
            html = page.read_text(encoding="utf-8")
        n_old = data["summary"]["preExisting"]
        self.assertGreater(n_old, 0)
        self.assertIn(f"<b>{n_old}</b><span>改版前已有</span>", html)

if __name__ == "__main__":
    unittest.main()