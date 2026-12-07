#!/usr/bin/env python3
"""兼容性实测的自动判定：核对每家模型输出是否复述了报告里的权威值。

用法（项目根下）：
    python docs/compat/verify_compat.py demo/compat/report.json demo/compat/deepseek.md demo/compat/qwen.md ...

判定标准（与 docs/COMPAT.md 一致）：
  1. 输出提到冲突宏名（BOARD_U1_LED_CTRL）
  2. 输出包含原理图期望编号（report.schematicPin 里的纯编号，如 7）
  3. 输出包含网络名（net）
  4. 输出给出修复方向（含"改宏"/"改原理图"/"修改"任一）

三条全过记 PASS，允许两家模型措辞不同——只看事实是否复述正确。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Windows 控制台默认 GBK，中文判定输出统一转 UTF-8
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def expected_strings(report: dict) -> list[str]:
    """从报告提炼每条冲突的必含值：宏名、期望编号、网络名。"""
    want: list[str] = []
    for c in report.get("conflicts", []):
        want.append(c["macro"])
        pin = (c.get("schematicPin") or "")
        # schematicPin 形如 U1.7，取点后的编号部分
        if "." in pin:
            want.append(pin.split(".", 1)[1])
        else:
            want.append(pin)
        if c.get("net"):
            want.append(c["net"])
    return want


def verify_one(md_path: Path, want: list[str]) -> tuple[bool, list[str]]:
    """词边界判定：LED_CTRL 是 BOARD_U1_LED_CTRL 的子串，裸 in 会误判通过。"""
    text = md_path.read_text(encoding="utf-8")
    missing = [w for w in want if not re.search(rf"(?<![\w]){re.escape(w)}(?!\w)", text)]
    has_fix = any(k in text for k in ("改宏", "改原理图", "修改", "改成", "更新为"))
    if not has_fix:
        missing.append("<修复建议>")
    return (not missing), missing


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 1
    report = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    want = expected_strings(report)
    if not want:
        print("报告里没有冲突，无需实测")
        return 1
    print(f"判定基准值：{want}")
    ok = True
    for md in argv[1:]:
        passed, missing = verify_one(Path(md), want)
        name = Path(md).name
        if passed:
            print(f"  PASS  {name}")
        else:
            ok = False
            print(f"  FAIL  {name}  缺失：{missing}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
