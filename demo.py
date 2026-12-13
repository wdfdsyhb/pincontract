"""一键演示：从原理图快照生成引脚契约，再抓出固件漂移并修好。

跑法（项目根下）：
    python demo.py                 # 六幕自动播放
    python demo.py --interactive   # 一步步引导：选案例 -> 看冲突 -> fix -> 复验

不依赖网络、不依赖 EDA 窗口——用 fixtures/ 里两份快照模拟"打样前的原理图"
和"改版后的原理图"。要在真实工程上跑，把快照换成：
    python -m pincontract capture --project 你的工程 --out snapshot.json

自动播放六幕（每幕都打印实际命令与实际输出，不预置结果）：
  1. 正向：从 case1 快照生成 board_pins.h
  2. 校验：拿手写固件去对 case1 —— 干净
  3. 漂移：硬件把 LED 从 IO4 挪到 IO7（case2），固件没改 —— 报错
  4. 修复：pincontract fix --apply 改对，再校验 —— 干净
  5. 改版影响：新旧快照一起看，只报这次改版引入的那条
  6. 看板：把契约与冲突渲染成一页自包含 HTML
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parent
PY = sys.executable
FIXTURES = ROOT / "fixtures"
WORK = Path(tempfile.mkdtemp(prefix="pincontract-demo-"))

# 交互模式可选案例。firmware 路径都指向只读 fixtures；要 fix 时先复制到临时目录。
INTERACTIVE_CASES = {
    "1": {
        "name": "干净基线",
        "snapshot": "case1-esp32s3-clean.json",
        "firmware": "firmware/esp32s3-good",
        "hint": "先证明工具不误报，否则后面报的错没人信",
        "fixable": False,
    },
    "2": {
        "name": "硬件漂移：LED 从 IO4 挪到 IO7",
        "snapshot": "case2-esp32s3-repin.json",
        "firmware": "firmware/esp32s3-drift",
        "hint": "这是真实事故的形态——板子回来灯不亮，代码看着没问题",
        "fixable": True,
    },
    "3": {
        "name": "多主控抢同一网络",
        "snapshot": "case3-multi-controller.json",
        "firmware": "firmware/esp32s3-good",
        "hint": "两个主控挂同一条网络，固件不能各自当输出驱动",
        "fixable": False,
    },
}


def run(*args: str) -> tuple[int, str]:
    """真跑子进程，返回 (退出码, 合并输出)。"""
    cmd = [PY, "-m", "pincontract", *args]
    shown = ["python", "-m", "pincontract", *[Path(a).name if a.startswith(str(ROOT)) else a for a in args]]
    print(f"\n$ {' '.join(shown)}")
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    if out.strip():
        print(out.rstrip())
    return proc.returncode, out


def act(n: int, title: str, why: str) -> None:
    print("\n" + "=" * 74)
    print(f"第 {n} 步  {title}")
    print(f"        {why}")
    print("=" * 74)


def _interactive() -> int:
    """一步步引导：选案例 -> 看冲突 -> 修 -> 复验。每步都走真实 CLI。"""
    work = Path(tempfile.mkdtemp(prefix="pincontract-demo-interactive-"))
    print("pincontract demo —— 交互引导模式")
    print(f"工作目录: {work}")
    try:
        print("\n可选案例：")
        for key, case in INTERACTIVE_CASES.items():
            print(f"  {key}) {case['name']}")
        choice = input("\n选哪个案例（1/2/3）？").strip()
        case = INTERACTIVE_CASES.get(choice)
        if case is None:
            print("没有这个案例，演示结束。")
            return 1

        act(1, f"看冲突：{case['name']}", case["hint"])
        snapshot = FIXTURES / case["snapshot"]
        firmware = FIXTURES / case["firmware"]
        print(f"已选快照: {snapshot.name}")
        print(f"将执行: python -m pincontract check {snapshot.name} --firmware {firmware.name}")
        code, _ = run("check", str(snapshot), "--firmware", str(firmware))
        print(f"   -> 退出码 {code}（0 = 无 error，2 = 有 error）")

        if case["fixable"]:
            answer = input("\n要按原理图把固件改对并复验吗（y/n）？").strip().lower()
            if answer in ("y", "yes", "是"):
                act(2, "修复漂移", "工具只改能确定的编号；网络名要不要改由人定")
                fw = work / "firmware"
                shutil.copytree(firmware, fw)
                print(f"将执行: python -m pincontract fix {snapshot.name} --firmware <临时固件目录> --apply")
                run("fix", str(snapshot), "--firmware", str(fw), "--apply")
                act(3, "复验", "写回成功不等于修好，再查一次才算数")
                print(f"将执行: python -m pincontract check {snapshot.name} --firmware <临时固件目录>")
                recheck, _ = run("check", str(snapshot), "--firmware", str(fw))
                print(f"   -> 退出码 {recheck}（0 = 干净）")
                print("\n修复完成，复验干净" if recheck == 0 else "\n复验还有 error，看上面输出")
                print(f"产物留在: {work}")
                return 0 if recheck == 0 else 1
            print("\n跳过修复，退出。")
        else:
            print("\n这类冲突要改原理图或契约，工具没有自动修复，演示到此。")
        print(f"产物留在: {work}")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\n已中断，演示结束。")
        return 0


def _run_all() -> int:
    """原来的六幕自动播放，行为保持不变。"""
    print("pincontract demo —— 固件-硬件引脚契约生成器")
    print(f"工作目录: {WORK}")

    act(1, "从原理图生成固件头文件", "手抄引脚表是接错线的头号原因，直接生成就没有抄错的机会")
    code, _ = run(
        "gen", str(FIXTURES / "case1-esp32s3-clean.json"),
        "-o", str(WORK / "board_pins.h"),
        "--json", str(WORK / "contract.json"),
        "--markdown", str(WORK / "pins.md"),
    )
    header = (WORK / "board_pins.h").read_text(encoding="utf-8") if (WORK / "board_pins.h").exists() else ""
    print("\n生成的头文件节选：")
    for line in header.splitlines():
        if line.startswith("#define BOARD_U1_") and "_NET" not in line and "SPARE" not in line:
            print("   " + line)

    act(2, "固件守卫：现有固件对得上原理图", "先证明工具不误报，否则后面报的错没人信")
    code, out = run(
        "check", str(FIXTURES / "case1-esp32s3-clean.json"),
        "--firmware", str(FIXTURES / "firmware" / "esp32s3-good"),
    )
    print(f"   -> 退出码 {code}（0 = 无 error）")
    # 原来结论表里这一幕直接写 True，等于"假装成功"：真跑出 error 也会报全绿。
    # 用刚跑出来的退出码与实际冲突码判定，和另外三幕同一口径。
    clean = code == 0 and "PIN_NUMBER_MISMATCH" not in out

    act(3, "硬件改版：LED 从 IO4 挪到 IO7，固件没跟上", "这是真实事故的形态——板子回来灯不亮，代码看着没问题")
    fw = WORK / "firmware"
    shutil.copytree(FIXTURES / "firmware" / "esp32s3-drift", fw)
    before_lines = (fw / "app_pins.h").read_text(encoding="utf-8").splitlines() if (fw / "app_pins.h").exists() else []
    before = before_lines[6] if len(before_lines) > 6 else ""
    print(f"\n固件现状: {before.strip()}")
    code, out = run(
        "check", str(FIXTURES / "case2-esp32s3-repin.json"),
        "--firmware", str(fw),
    )
    print(f"   -> 退出码 {code}（2 = 有 error，CI 会拦住）")
    blocked = code == 2 and "PIN_NUMBER_MISMATCH" in out

    act(4, "按原理图改对固件，再校验一次", "工具只改能确定的编号；网络名要不要改由人定")
    run(
        "fix", str(FIXTURES / "case2-esp32s3-repin.json"),
        "--firmware", str(fw), "--apply",
    )
    after_lines = (fw / "app_pins.h").read_text(encoding="utf-8").splitlines() if (fw / "app_pins.h").exists() else []
    after = after_lines[6] if len(after_lines) > 6 else ""
    print(f"\n改完: {after.strip()}")
    code, out = run(
        "check", str(FIXTURES / "case2-esp32s3-repin.json"),
        "--firmware", str(fw),
    )
    fixed = code == 0

    act(5, "改版影响：这次改版要我改几行代码", "改完之后一堆红，但大部分是改版前就有的，混在一起没法判断")
    code, out = run(
        "impact", str(FIXTURES / "case1-esp32s3-clean.json"), str(FIXTURES / "case2-esp32s3-repin.json"),
        "--firmware", str(FIXTURES / "firmware" / "esp32s3-drift"),
        "--json", str(WORK / "impact.json"),
    )
    print(f"   -> 退出码 {code}（只看这次改版引入的冲突）")
    # 0.11 起 APP_LED_ALT=4 落在改版后的空闲脚上，多一条 FIRMWARE_PIN_ON_SPARE warn，新增冲突 1→2 条
    impacted = "改版影响" in out and "新增冲突 2 条" in out

    act(6, "看板：一页 HTML 说清引脚、冲突与本次变更", "评审和同事先看这个，不用读 JSON")
    code, out = run(
        "gen", str(FIXTURES / "case2-esp32s3-repin.json"),
        "-o", str(WORK / "board_pins_case2.h"),
        "--html", str(WORK / "board.html"),
    )
    page = WORK / "board.html"
    self_contained = page.exists() and "http://" not in page.read_text(encoding="utf-8")
    print(f"\n看板: {page}（{page.stat().st_size if page.exists() else 0} 字节，自包含无外链）")

    print("\n" + "=" * 74)
    print("结论")
    print("=" * 74)
    rows = [
        ("生成头文件", (WORK / "board_pins.h").exists()),
        ("现有固件不误报", clean),
        ("改版后漂移被拦住", blocked),
        ("修复后回到干净", fixed),
        ("改版影响只报新增", impacted),
        ("看板自包含可离线打开", self_contained),
    ]
    for name, ok in rows:
        print(f"  [{'✓' if ok else '✗'}] {name}")
    allok = all(ok for _, ok in rows)
    print("\n全部通过" if allok else "\n有环节没通过，看上面输出")
    print(f"产物留在: {WORK}")
    return 0 if allok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="pincontract demo —— 固件-硬件引脚契约生成器")
    parser.add_argument(
        "--interactive", action="store_true",
        help="一步步引导：选案例 -> 看冲突 -> fix -> 复验",
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if args.interactive:
        return _interactive()
    return _run_all()


if __name__ == "__main__":
    raise SystemExit(main())