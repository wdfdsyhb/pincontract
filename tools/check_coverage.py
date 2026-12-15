"""新模块覆盖率守卫：compat / plan / erc 各自覆盖率不低于 90%。

为什么单独看这三个：它们是 v0.29.0 新加的工具，全局 85% 会被老代码的
高覆盖率掩盖。复审建议：新模块最容易腐烂，各自设一条硬门禁。

读 pytest-cov 写出的 coverage json（out/cov.json），不重新跑测试。
用法：python tools/check_coverage.py out/cov.json [--min 90]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = ("pincontract/compat.py", "pincontract/plan.py", "pincontract/erc.py")


def _find(files: dict, target: str) -> dict | None:
    """coverage json 里的路径分隔符和前缀随平台变，按后缀找。"""
    for key, value in files.items():
        norm = key.replace("\\", "/")
        if norm == target or norm.endswith("/" + target):
            return value
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="新模块覆盖率各自 ≥ 90%")
    ap.add_argument("cov_json", nargs="?", default=str(ROOT / "out" / "cov.json"))
    ap.add_argument("--min", type=float, default=90.0)
    args = ap.parse_args(argv)

    path = Path(args.cov_json)
    if not path.is_file():
        print("缺覆盖率报告 " + str(path) + "：先跑 pytest --cov=pincontract --cov-report=json:" + str(path),
              file=sys.stderr)
        return 1
    doc = json.loads(path.read_text(encoding="utf-8"))
    files = doc.get("files") or {}

    failed = []
    for target in TARGETS:
        info = _find(files, target)
        if info is None:
            print(f"覆盖率报告里没有 {target}", file=sys.stderr)
            failed.append(target)
            continue
        pct = float(info["summary"]["percent_covered"])
        mark = "OK" if pct >= args.min else "LOW"
        print(f"[{mark}] {target}: {pct:.1f}% (gate {args.min:.0f}%)")
        if pct < args.min:
            failed.append(target)

    if failed:
        print("新模块覆盖率低于门禁：" + "、".join(failed), file=sys.stderr)
        return 1
    print("新模块覆盖率全部达标")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
