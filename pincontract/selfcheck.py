"""selfcheck —— 把 README 的目标验收表变成一条可执行命令。

设计约束（和 demo.py 同一套）：
  1. 每条断言都真跑子进程，不读预设结果、不调内存函数假装跑过。
  2. 只用标准库；不联网、不需要 EDA 窗口。
  3. 报告记录真实命令、真实退出码、真实输出摘要——评委与 CI 看同一份。
  4. 退出码：0 全过 / 1 环境或输入错 / 2 有断言失败（有价值的失败）。

用法：
    python -m pincontract selfcheck -o out/selfcheck.md
    python -m pincontract selfcheck --with-tests      # 额外把单元测试套件算一项
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "fixtures"
PY = sys.executable


def _short(path: str | Path) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except (ValueError, OSError):
        return Path(path).name


@dataclass
class Result:
    rc: int
    out: str = ""
    artifacts: dict[str, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    goal: str
    argv: tuple[str, ...]
    rc: int | tuple[int, ...] = 0
    contains: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    artifacts: tuple[tuple[str, str], ...] = ()
    kind: str = "cmd"


# 验收表 34 条与「谁证明了它」的对照。
#
# 为什么必须有这张表：selfcheck 只跑 13 条命令，README 的验收表有 34 行。
# 以前报告写"13/13 通过"，读者会以为 34 条都验过了——这是口径失真。
# 现在每条目标都写明归属：要么被某条 V 覆盖，要么指向单元测试/CI/文档
# 里的具体证据，要么如实标"人工验收"。不带归属的目标不许留空。
GOAL_TEXT: dict[int, str] = {
    1: "从真实 EDA 工程生成固件引脚头文件",
    2: "生成物带完整溯源（哪张图、哪份规则、哪次快照）",
    3: "每只脚都能追到网表，不是猜",
    4: "推导不出编号时不猜、留空",
    5: "抓出「改版后固件没跟上「",
    6: "同一份固件对旧图不误报",
    7: "抓出多主控抢线",
    8: "能就地修复且不改风格",
    9: "网表静音时拒绝出结论",
    10: "至少 3 个可运行测试案例",
    11: "自动化测试",
    12: "零依赖、评委机器直接跑",
    13: "能进 CI",
    14: "老工程能渐进接入，不被历史问题一夜卡死",
    15: "改版时能说清「要改哪几行」",
    16: "结果能直接给人看，不依赖网络",
    17: "改固件时能边改边看，不必反复敲命令",
    18: "不敢让工具直接改文件时也有办法",
    19: "规则表本身能被检查，缺口能补",
    20: "同一份契约能导到别的生态",
    21: "别的仓库能把「引脚对不上」接进 CI",
    22: "结果页要能看、能搜、能打印",
    23: "action 壳有自动化测试，不是只在 README 里好看",
    24: "一张验收表能一键跑完、逐条断言、出报告，评委和 CI 用同一份",
    25: "每次采集自动留痕，能看快照演进历史",
    26: "报告里能一眼看到引脚预算 KPI",
    27: "每个错误码有可查的百科页",
    28: "交互式引导演示，不用记命令",
    29: "大网表性能可复测",
    30: "编辑器里直接 pinpoint 问题行",
    31: "报名立项目标逐条可核验，不是自说自话",
    32: "在线演示页的数据不手写，永远与真产物一致",
    33: "Zephyr 工程引脚写在设备树里也能校验",
    34: "真机现场从零画一块板，整条链路能跑通",
}

GOALS: dict[int, tuple[str, str, str]] = {
    1: ("V01", "gen 从快照出 board_pins.h", "V01"),
    2: ("V01", "头文件头部写 source/rules_sha/snapshot_sha", "V01"),
    3: ("V01", "contract.json 每脚带 net/role/firmwarePin", "V01"),
    4: ("V01/V12", "unresolved 字段 + test_unknown_pin_has_no_guess", "V01+V12"),
    5: ("V03", "PIN_NUMBER_MISMATCH + 应写 7 + 退出码 2", "V03"),
    6: ("V02,V04", "干净固件 rc=0、旧图配新固件 rc=0", "V02,V04"),
    7: ("V05,V06", "NET_SHARED_BY_CONTROLLERS / CONTRACT_MULTI_CONTROLLER_PIN_ON_NET", "V05,V06"),
    8: ("V09", "fix_roundtrip：改完复验回到干净", "V09"),
    9: ("V07", "NETLIST_MUTED 退出码 1", "V07"),
    10: ("fixtures", "case1/case2/case3 三份快照 + fixtures/firmware 两套固件", "fixtures/"),
    11: ("T01", "单元测试套件（--with-tests 时计数）", "T01"),
    12: ("pyproject", "dependencies = [] 且只用标准库", "pyproject.toml"),
    13: (".github/workflows", "lint/test/e2e 三 job + 编译门禁", "CI"),
    14: ("V14", "基线签收与过期：压掉的条数照打、到期复活", "V14"),
    15: ("V15", "impact 列出新增冲突与老账", "V15"),
    16: ("V11", "board.html 单文件、无 http 外链", "V11"),
    17: ("单测", "watch 只重跑变化的文件（不等待，靠 ProcessPool 假时钟）", "tests/test_watch.py"),
    18: ("V16", "fix --patch 出 unified diff 且不改文件", "V16"),
    19: ("V10", "rules 查正则/重复 id/覆盖率", "V10"),
    20: ("V13", "pio/zephyr/arduino 三样产物同时产出", "V13"),
    21: ("tests/test_action_hook.py", "composite action 结构与 install-ref 白名单", "单测"),
    22: ("V11", "看板深色跟随、print 样式、页内筛选", "V11"),
    23: ("tests/test_action_hook.py", "action 壳的静态结构断言", "单测"),
    24: ("selfcheck", "本报告本身", "selfcheck"),
    25: ("V17", "capture --out 后 history 能读到这条记录", "V17"),
    26: ("V11", "看板 KPI 统计卡", "V11"),
    27: ("V18", "errors 列出全部诊断码，逐个可查", "V18"),
    28: ("V19", "--interactive 的非交互路径能跑通三案例", "V19"),
    29: ("tools/benchmark.py", "真跑 gen/check 取中位数（耗时数分钟，不进 selfcheck）", "人工"),
    30: (".vscode/tasks.json", "两个 Task + problemMatcher", "仓库文件"),
    31: ("docs/AI-EVIDENCE.md", "evidence 命令逐条引用 goal-v2.txt", "文档"),
    32: ("tools/render_site.py --check", "页面数据与真产物一致", "CI"),
    33: ("V20", "Zephyr overlay/dts 里的引脚能被 check 读到", "V20"),
    34: ("人工", "真机从零画板跑通整链（EDA 窗口 + 人工操作）", "人工验收"),
}

CASES: tuple[Case, ...] = (
    Case(
        "V01", "从快照生成固件头文件", "验收表 #1/#2/#3",
        ("gen", "{C1}", "-o", "{TMP}/board_pins.h", "--json", "{TMP}/contract.json"),
        contains=(),
        artifacts=(("{TMP}/board_pins.h", "header_evidence"),
                   ("{TMP}/contract.json", "json_signals")),
    ),
    Case(
        "V02", "干净固件不误报", "验收表 #6",
        ("check", "{C1}", "--firmware", "{GOOD}"),
        rc=0, contains=("扫了 5 个引脚宏",), absent=("PIN_NUMBER_MISMATCH",),
    ),
    Case(
        "V03", "改版漂移被拦住并给出正确编号", "验收表 #5",
        ("check", "{C2}", "--firmware", "{DRIFT}"),
        rc=2, contains=("PIN_NUMBER_MISMATCH", "U1.7", "应写 7"),
    ),
    Case(
        "V04", "旧图配新固件不误报", "验收表 #6",
        ("check", "{C1}", "--firmware", "{DRIFT}"),
        rc=0, absent=("PIN_NUMBER_MISMATCH",),
    ),
    Case(
        "V05", "抓出多主控抢线", "验收表 #7",
        ("check", "{C3}", "--firmware", "{GOOD}"),
        rc=2, contains=("NET_SHARED_BY_CONTROLLERS",),
    ),
    Case(
        "V06", "契约规则冲突单独报出", "验收表 #7",
        ("check", "{C3}", "--firmware", "{GOOD}"),
        rc=2, contains=("CONTRACT_MULTI_CONTROLLER_PIN_ON_NET",),
    ),
    Case(
        "V07", "网表静音时拒绝出结论", "验收表 #9",
        ("check", "{C3M}", "--firmware", "{GOOD}"),
        rc=1, contains=("NETLIST_MUTED",),
    ),
    Case(
        "V08", "图↔板三层对账", "验收表 #16 / C7",
        ("check", "{C4}", "--firmware", "{GOOD}"),
        rc=2, contains=("PCB_NET_MEMBER_MISMATCH", "PCB_NET_MISSING_IN_BOARD"),
    ),
    Case(
        "V09", "修复后回到干净", "验收表 #8",
        (), rc=0, contains=("已改写", "复验"), kind="fix_roundtrip",
    ),
    Case(
        "V10", "规则表自检", "验收表 #19",
        ("rules", "--snapshot", "{C1}"),
        rc=0, contains=("覆盖率", "100.0%"),
    ),
    Case(
        "V11", "看板自包含可离线打开", "验收表 #16/#22",
        ("gen", "{C2}", "-o", "{TMP}/b.h", "--html", "{TMP}/board.html"),
        artifacts=(("{TMP}/board.html", "no_http"),),
    ),
    Case(
        "V12", "契约 JSON 可解析", "验收表 #3",
        ("gen", "{C1}", "-o", "{TMP}/c.h", "--json", "{TMP}/contract.json"),
        artifacts=(("{TMP}/contract.json", "json_signals"),),
    ),
    Case(
        "V13", "多生态导出产物齐全", "验收表 #20",
        ("gen", "{C1}", "-o", "{TMP}/d.h", "--pio", "{TMP}/p.ini",
         "--zephyr", "{TMP}/z.overlay", "--arduino", "{TMP}/pins.h"),
        artifacts=(("{TMP}/p.ini", "nonempty"), ("{TMP}/z.overlay", "exists"),
                   ("{TMP}/pins.h", "nonempty")),
    ),
    Case(
        "V14", "基线签收后压掉、到期复活", "验收表 #14",
        (), rc=0, kind="baseline",
    ),
    Case(
        "V15", "改版影响只说这次要改哪几行", "验收表 #15",
        ("impact", "{C1}", "{C2}", "--firmware", "{DRIFT}"),
        rc=2, contains=("改版影响报告", "可自动修 1 处", "BOARD_U1_LED_CTRL"),
    ),
    Case(
        "V16", "补丁模式：出 diff 但不碰源码", "验收表 #18",
        ("fix", "{C2}", "--firmware", "{DRIFT}", "--patch", "{TMP}/p.diff"),
        rc=0, contains=("已写出", "git apply"),
        artifacts=(("{TMP}/p.diff", "unified_diff"),),
    ),
    Case(
        "V17", "采集留痕与历史回看", "验收表 #25",
        (), rc=0, kind="history",
    ),
    Case(
        "V18", "错误码百科可查", "验收表 #27",
        ("errors",),
        rc=0, contains=("错误码百科", "PIN_NUMBER_MISMATCH", "怎么处理"),
    ),
    Case(
        "V19", "一键演示跑完全流程", "验收表 #28",
        (), rc=0, kind="demo",
    ),
    Case(
        "V20", "设备树里的引脚也能对账", "验收表 #33",
        ("check", "{C1}", "--firmware", "{ZEP}"),
        rc=0, contains=("DTS_LED_CTRL", "设备树"),
    ),
    Case(
        "V21", "契约兼容性：同一块板改版给出 BREAKING 与换脚明细", "验收表 #24",
        (), rc=0, kind="compat",
    ),
    Case(
        "V22", "引脚规划：从空闲脚按需求挑脚并写清理由", "验收表 #24",
        ("plan", "{C1}", "--need", "LED:2,I2C"),
        rc=0, contains=("引脚规划建议", "BOARD_U1_SPARE_IO6", "排除理由"),
    ),
    Case(
        "V23", "电气规则检查：I2C 缺上拉能报出来", "验收表 #24",
        ("erc", "{C1}"),
        rc=0, contains=("ERC-lite", "ERC_I2C_NO_PULLUP", "I2C_SDA"),
    ),
)

_SUBS = {
    "{C1}": str(FIX / "case1-esp32s3-clean.json"),
    "{C2}": str(FIX / "case2-esp32s3-repin.json"),
    "{C3}": str(FIX / "case3-multi-controller.json"),
    "{C3M}": str(FIX / "case3-netlist-muted.json"),
    "{C4}": str(FIX / "case4-pcb-drift.json"),
    "{GOOD}": str(FIX / "firmware" / "esp32s3-good"),
    "{DRIFT}": str(FIX / "firmware" / "esp32s3-drift"),
    "{ZEP}": str(FIX / "firmware" / "zephyr-overlay"),
}


def _subst(argv: tuple[str, ...], tmp: str) -> tuple[str, ...]:
    mp = dict(_SUBS)
    mp["{TMP}"] = tmp
    # 模板既可能是整段 «{TMP}/x» 也可能是裸占位符，逐段替换
    return tuple(
        a.replace("{TMP}", tmp) if "{TMP}" in a else mp.get(a, a)
        for a in argv
    )


def _run(argv: tuple[str, ...], cwd: str | Path = ROOT) -> Result:
    proc = subprocess.run(
        [PY, "-m", "pincontract", *argv], cwd=cwd,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return Result(proc.returncode, (proc.stdout or "") + (proc.stderr or ""))


def _artifact_ok(path: Path, how: str) -> bool:
    if how == "exists":
        return path.exists()
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    if how == "nonempty":
        return bool(text.strip())
    if how == "no_http":
        return "http://" not in text and "https://" not in text
    if how == "header_evidence":
        return ("#define BOARD_U1_LED_CTRL 4" in text
                and "python -m pincontract capture" in text
                and "pin-rules.json" in text)
    if how == "unified_diff":
        # 能直接 git apply 的形态：至少有一对 ---/+++ 头和一条 @@ 块
        return ("--- " in text) and ("+++ " in text) and ("@@" in text)
    if how == "json_signals":
        try:
            doc = json.loads(text)
        except (ValueError, TypeError):
            return False
        return isinstance(doc.get("signals"), list) and bool(doc["signals"])
    return False


def _fix_roundtrip(tmp: str) -> Result:
    fw = Path(tmp) / "firmware"
    shutil.copytree(FIX / "firmware" / "esp32s3-drift", fw)
    a = _run(("fix", str(FIX / "case2-esp32s3-repin.json"),
              "--firmware", str(fw), "--apply"))
    b = _run(("check", str(FIX / "case2-esp32s3-repin.json"),
              "--firmware", str(fw)))
    return Result(a.rc if a.rc else b.rc, a.out + "\n--- 复验 ---\n" + b.out)


def _baseline_roundtrip(tmp: str) -> Result:
    """签收 -> 复跑被压 -> 改成昨天到期 -> 复活。

    三步都真跑 CLI，只有"把到期时间改成昨天"是手改 JSON——因为
    --baseline-days 只能往未来算，造不出过期。改的是我们刚写出来的那份文件。
    """
    base = Path(tmp) / "base.json"
    snap = str(FIX / "case2-esp32s3-repin.json")
    fw = str(FIX / "firmware" / "esp32s3-drift")
    a = _run(("check", snap, "--firmware", fw, "--write-baseline", str(base),
              "--baseline-reason", "selfcheck 签收", "--baseline-days", "30"))
    b = _run(("check", snap, "--firmware", fw, "--baseline", str(base)))
    doc = json.loads(base.read_text(encoding="utf-8"))
    items = doc.get("entries", [])
    if isinstance(items, dict):
        items = list(items.values())
    for e in items:
        e["expiresAt"] = "2000-01-01T00:00:00+00:00"
    base.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    c = _run(("check", snap, "--firmware", fw, "--baseline", str(base)))
    out = "--- 签收 ---\n" + a.out + "\n--- 按基线复跑 ---\n" + b.out + "\n--- 改过期后 ---\n" + c.out
    rc = 0 if (a.rc == 2 and b.rc == 0 and c.rc == 2) else 1
    return Result(rc, out)


def _history_roundtrip(tmp: str) -> Result:
    """两次采集（第二次内容不同）+ 一次重复 -> history 里应有 2 条。"""
    from . import history
    d = Path(tmp) / "hist"
    one = Path(tmp) / "snap1.json"
    two = Path(tmp) / "snap2.json"
    doc = json.loads((FIX / "case1-esp32s3-clean.json").read_text(encoding="utf-8"))
    one.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    history.archive(one, doc, d)
    doc2 = json.loads((FIX / "case2-esp32s3-repin.json").read_text(encoding="utf-8"))
    two.write_text(json.dumps(doc2, ensure_ascii=False), encoding="utf-8")
    history.archive(two, doc2, d)
    dup = history.archive(two, doc2, d)   # 同一份再采一次：不该新增
    res = _run(("history", "--dir", str(d)))
    lines = (d / "history.jsonl").read_text(encoding="utf-8").strip().splitlines()
    ok = res.rc == 0 and len(lines) == 2 and dup is False and "history" in res.out.lower()
    return Result(0 if ok else 1, res.out + "\n（记录数 {}，重复写入被判重：{}）".format(len(lines), not dup))


def _compat_roundtrip(tmp: str) -> Result:
    """case1 → case2 各生成一份契约，再比兼容性：必须 BREAKING 且退出码 2。"""
    old_c = str(Path(tmp) / "old-contract.json")
    new_c = str(Path(tmp) / "new-contract.json")
    a = _run(("gen", str(FIX / "case1-esp32s3-clean.json"), "--json", old_c))
    b = _run(("gen", str(FIX / "case2-esp32s3-repin.json"), "--json", new_c))
    c = _run(("compat", old_c, new_c, "--fail-on", "breaking", "--current-version", "1.4.2"))
    out = "--- 旧契约 ---\n" + a.out + "\n--- 新契约 ---\n" + b.out + \
        "\n--- 兼容性 ---\n" + c.out
    ok = a.rc == 0 and b.rc == 0 and c.rc == 2 and "BREAKING" in c.out \
        and "MACRO_REBOUND" in c.out and "2.0.0" in c.out
    return Result(0 if ok else 1, out)


def _demo_roundtrip() -> Result:
    proc = subprocess.run([PY, "demo.py"], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    return Result(proc.returncode, (proc.stdout or "") + (proc.stderr or ""))


def run_case(case: Case, tmp: str) -> Result:
    if case.kind == "fix_roundtrip":
        return _fix_roundtrip(tmp)
    if case.kind == "baseline":
        return _baseline_roundtrip(tmp)
    if case.kind == "history":
        return _history_roundtrip(tmp)
    if case.kind == "demo":
        return _demo_roundtrip()
    if case.kind == "compat":
        return _compat_roundtrip(tmp)
    res = _run(_subst(case.argv, tmp))
    arts: dict[str, bool] = {}
    for tmpl, how in case.artifacts:
        real = _subst((tmpl,), tmp)[0]
        arts[real] = _artifact_ok(Path(real), how)
    res.artifacts = arts
    return res


def judge(case: Case, res: Result) -> tuple[bool, str, str]:
    want = str(case.rc) if isinstance(case.rc, int) else "/".join(map(str, case.rc))
    ok = res.rc in case.rc if isinstance(case.rc, tuple) else res.rc == case.rc
    hit = [s for s in case.contains if s in res.out]
    miss = [s for s in case.contains if s not in res.out]
    bad = [s for s in case.absent if s in res.out]
    art_bad = [p for p, good in res.artifacts.items() if not good]
    ok = ok and not miss and not bad and not art_bad
    expect = "rc=" + want
    if case.contains:
        expect += "；含 " + ", ".join(case.contains)
    if case.absent:
        expect += "；不含 " + ", ".join(case.absent)
    if case.artifacts:
        expect += "；产物 " + str(len(case.artifacts)) + " 件合格"
    actual = "rc=" + str(res.rc)
    if case.contains:
        actual += "；命中 " + str(len(hit)) + "/" + str(len(case.contains))
        if miss:
            actual += "；缺 [" + ", ".join(miss) + "]"
    if bad:
        actual += "；意外出现 [" + ", ".join(bad) + "]"
    if art_bad:
        actual += "；产物不合格 " + ", ".join(_short(p) for p in art_bad)
    return ok, expect, actual


def _tick(s: str) -> str:
    return chr(96) + s + chr(96)


def _first_lines(text: str, n: int = 3, width: int = 150) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " | ".join(ln[:width] for ln in lines[:n]) or "（无输出）"


def render_markdown(rows: list[dict], *, version: str, with_tests: bool, elapsed: float,
                    test_row: dict | None) -> str:
    passed = sum(1 for r in rows if r["ok"]) + (1 if test_row and test_row["ok"] else 0)
    failed = sum(1 for r in rows if not r["ok"]) + (1 if test_row and not test_row["ok"] else 0)
    total = len(rows) + (1 if test_row else 0)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    flag = " --with-tests" if with_tests else ""
    out = [
        "# pincontract 验收自检报告",
        "",
        "- 时间：" + now,
        "- 版本：pincontract " + version,
        "- 平台：" + sys.platform + " / Python " + sys.version.split()[0],
        "- 复现命令：`python -m pincontract selfcheck" + flag + " -o out/selfcheck.md`",
        "- 耗时：" + format(elapsed, ".1f") + "s",
        "- 总计 **" + str(total) + "** 项：通过 **" + str(passed) + "** / 失败 **" + str(failed) + "**",
        "",
        "每条都用子进程真跑 `python -m pincontract ...`，命令、退出码与输出摘要照实记录；不读预设结果。",
        "",
        "| # | 验收项 | 对应 | 期望 | 实测 | 结果 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows + ([test_row] if test_row else []):
        out.append("| {} | {} | {} | {} | {} | {} |".format(
            r["id"], r["title"], r["goal"], r["expect"].replace("|", "\\|"),
            r["actual"].replace("|", "\\|"), "✅" if r["ok"] else "❌"))
    # 三档如实分开：selfcheck 自己跑过的、别的证据负责的、纯人工的。
    # 以前这里把所有非人工都打 ✅，等于宣称 34 条全验过——那正是这份工具
    # 最该避免的口径失真。
    ran = {r["id"] for r in rows + ([test_row] if test_row else []) if r["ok"]}
    human = {"人工验收", "人工", "人工/CI 可选"}

    def _tier(kind: str) -> str:
        if kind in human:
            return "human"
        for piece in re.split(r"[^A-Za-z0-9]+", kind):
            if piece in ran:
                return "ran"
        return "evidence"

    out += ["", "## 验收表 34 条的覆盖情况", ""]
    out.append("这一节回答「{} 条命令能不能代表 34 条目标」。三档分开算，".format(len(CASES)) +
               "别把「有别的证据」和「selfcheck 跑过」混成一件事：")
    out += ["",
            "- ✅ **本次跑过**：这条目标由 selfcheck 里某条案例当场验证",
            "- ○ **另有证据**：靠单元测试 / CI / 仓库文件证明，本报告不重复跑",
            "- — **人工验收**：没有自动化证据，如实标出来",
            ""]
    out += ["| # | 目标 | 归属 | 怎么证明 | 档 |", "|---|---|---|---|---|"]
    tally = {"ran": 0, "evidence": 0, "human": 0}
    for n in sorted(GOALS):
        owner, why, kind = GOALS[n]
        tier = _tier(kind)
        tally[tier] += 1
        out.append("| {} | {} | {} | {} | {} |".format(
            n, GOAL_TEXT.get(n, ""), owner, why, {"ran": "✅", "evidence": "○", "human": "—"}[tier]))
    out += ["", "selfcheck 当场验证 **{} / 34** 条；另有 **{}** 条由单元测试、CI 或仓库文件负责；"
            "**{}** 条靠人工验收（真机连板、耗时基准），没有自动化证据。".format(
                tally["ran"], tally["evidence"], tally["human"])]
    out += ["", "## 失败详情", ""]
    bad = [r for r in rows + ([test_row] if test_row else []) if not r["ok"]]
    if not bad:
        out.append("无。")
    else:
        for r in bad:
            out += ["### " + r["id"] + " " + r["title"], "",
                    "命令：`" + r["cmd"] + "`", "",
                    "输出：" + r["evidence"], ""]
    out += ["", "---", "", "话题：#嘉立创EDA AI生态热身赛", ""]
    return "\n".join(out)


def _unit_tests() -> Result:
    import os
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [PY, "-m", "unittest", "discover", "-s", "tests", "-q"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    return Result(proc.returncode, (proc.stdout or "") + (proc.stderr or ""))


def _missing_fixtures(what: str) -> int:
    """仓库外跑 selfcheck / evidence 时的明确提示。

    这两个命令核对的是「README 验收表 / 报名目标」与仓库内 fixtures 的真跑结果，
    装出来的 wheel 里没有 fixtures，也没有 docs——所以在仓库外它们必然失败。
    失败要说清是"位置不对"而不是"工具坏了"，并给出仓库外该用的命令。
    """
    print(
        what + " 依赖仓库内的 fixtures/ 与 docs/，只能在仓库根运行。\n"
        "当前目录（" + str(Path.cwd()) + "）找不到 fixtures/case1-esp32s3-clean.json。\n"
        "仓库外（pip install 之后）用这些命令：gen / check / fix / impact / capture / rules。",
        file=sys.stderr,
    )
    return 1


def run_selfcheck(out: str | None = None, *, with_tests: bool = False,
                  quiet: bool = False) -> int:
    if not (FIX / "case1-esp32s3-clean.json").is_file():
        return _missing_fixtures("selfcheck")

    t0 = time.monotonic()
    rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="pincontract-selfcheck-") as tmp:
        for case in CASES:
            res = run_case(case, tmp)
            ok, expect, actual = judge(case, res)
            argv = _subst(case.argv, tmp)
            cmd = ("python -m pincontract " + " ".join(
                _short(a) if a.startswith(str(ROOT)) else a for a in argv)) \
                if argv else {
                    "fix_roundtrip": "python -m pincontract fix ... --apply && check ...",
                    "compat": "python -m pincontract gen case1/case2 --json && compat ... --fail-on breaking",
                }.get(case.kind, "python -m pincontract " + case.kind)
            if not quiet:
                print("[{}] {} {}  {}".format("✓" if ok else "✗", case.id, case.title, actual))
            rows.append({
                "id": case.id, "title": case.title, "goal": case.goal,
                "expect": expect, "actual": actual, "ok": ok,
                # 失败项保留完整输出：traceback 真凶常在末尾，只取前 3 行会把它丢掉。
                "cmd": cmd, "evidence": res.out.strip() if not ok else _first_lines(res.out),
            })

    test_row = None
    if with_tests:
        res = _unit_tests()
        ok = res.rc == 0
        if not quiet:
            print("[{}] T01 单元测试套件  rc={}".format("✓" if ok else "✗", res.rc))
        test_row = {
            "id": "T01", "title": "单元测试套件", "goal": "验收表 #11",
            "expect": "rc=0", "actual": "rc=" + str(res.rc), "ok": ok,
            "cmd": "python -m unittest discover -s tests -q",
            "evidence": res.out.strip() if not ok else _first_lines(res.out, 4, 220),
        }

    elapsed = time.monotonic() - t0
    from . import __version__
    md = render_markdown(rows, version=__version__, with_tests=with_tests,
                         elapsed=elapsed, test_row=test_row)
    if out:
        p = Path(out)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(md, encoding="utf-8")
        except OSError as exc:
            print("报告写不进 " + str(p) + "：" + str(exc), file=sys.stderr)
            return 1
        print("验收报告：" + str(p))
    else:
        print(md)

    passed = sum(1 for r in rows if r["ok"]) + (1 if test_row and test_row["ok"] else 0)
    total = len(rows) + (1 if test_row else 0)
    print("验收自检：{}/{} 项通过，耗时 {:.1f}s".format(passed, total, elapsed))
    return 0 if passed == total else 2