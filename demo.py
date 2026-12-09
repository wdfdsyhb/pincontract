"""一键演示：从原理图快照生成引脚契约，再抓出固件漂移并修好。

跑法（项目根下）：
    python demo.py

不依赖网络、不依赖 EDA 窗口——用 fixtures/ 里两份快照模拟"打样前的原理图"
和"改版后的原理图"。要在真实工程上跑，把快照换成：
    python capture.py --project 你的工程 --out snapshot.json

演示六幕（每幕都打印实际命令与实际输出，不预置结果）：
  1. 正向：从 case1 快照生成 board_pins.h
  2. 校验：拿手写固件去对 case1 —— 干净
  3. 漂移：硬件把 LED 从 IO4 挪到 IO7（case2），固件没改 —— 报错
  4. 修复：pincontract fix --apply 改对，再校验 —— 干净
  5. 改版影响：新旧快照一起看，只报这次改版引入的那条
  6. 看板：把契约与冲突渲染成一页自包含 HTML
"""

from __future__ import annotations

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


def run(*args: str) -> tuple[int, str]:
    """真跑子进程，返回 (退出码, 合并输出)。"""
    cmd = [PY, "-m", "pincontract", *args]
    print(f"\n$ {' '.join(Path(a).name if a.startswith(str(ROOT)) else a for a in cmd[1:])}")
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    if out.strip():
        print(out.rstrip())
    return proc.returncode, out


def act(n: int, title: str, why: str) -> None:
    print("\n" + "=" * 74)
    print(f"第 {n} 幕  {title}")
    print(f"        {why}")
    print("=" * 74)


def main() -> int:
    print("pincontract demo —— 固件-硬件引脚契约生成器")
    print(f"工作目录: {WORK}")

    act(1, "从原理图生成固件头文件", "手抄引脚表是接错线的头号原因，直接生成就没有抄错的机会")
    code, _ = run(
        "gen", str(FIXTURES / "case1-esp32s3-clean.json"),
        "-o", str(WORK / "board_pins.h"),
        "--json", str(WORK / "contract.json"),
        "--markdown", str(WORK / "pins.md"),
    )
    header = (WORK / "board_pins.h").read_text(encoding="utf-8")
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
    before = (fw / "app_pins.h").read_text(encoding="utf-8").splitlines()[6]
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
    after = (fw / "app_pins.h").read_text(encoding="utf-8").splitlines()[6]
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
    impacted = "改版影响" in out and "新增冲突 1 条" in out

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


if __name__ == "__main__":
    raise SystemExit(main())