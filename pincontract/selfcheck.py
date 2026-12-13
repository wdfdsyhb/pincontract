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
)

_SUBS = {
    "{C1}": str(FIX / "case1-esp32s3-clean.json"),
    "{C2}": str(FIX / "case2-esp32s3-repin.json"),
    "{C3}": str(FIX / "case3-multi-controller.json"),
    "{C3M}": str(FIX / "case3-netlist-muted.json"),
    "{C4}": str(FIX / "case4-pcb-drift.json"),
    "{GOOD}": str(FIX / "firmware" / "esp32s3-good"),
    "{DRIFT}": str(FIX / "firmware" / "esp32s3-drift"),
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


def run_case(case: Case, tmp: str) -> Result:
    if case.kind == "fix_roundtrip":
        return _fix_roundtrip(tmp)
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
                if argv else "python -m pincontract fix ... --apply && check ..."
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