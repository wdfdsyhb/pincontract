# -*- coding: utf-8 -*-
"""文档数字与能力口径一致性检查。

复审第 6 条：README/CASES/SUBMIT 里写着 905 个测试，实际是 909；
WORK-SUBMIT 还写着「zephyr overlay 的 DTS 属性写法暂不支持」；DESIGN 还写着
旧的主控判定门槛。数字不跟着代码走，提交材料就会自己打自己的脸。

这里检查三件事：
1. 文档里声称的单元测试数 == 实际收集到的测试数（跑 unittest discover）。
2. 文档里声称的诊断码数 == pincontract.errors.all_codes() 的长度。
3. 不能出现过时口径的字符串（旧门槛、旧边界说法）。

用法：
    python tools/check_docs.py          # 检查，通过返回 0，不通过返回 2
    python tools/check_docs.py --json   # 机器可读结果
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 只查「当前口径」的文档；历史存档（SIGNUP 的立项原文、NEXT 的历史章节）不在此列。
CURRENT_DOCS = [
    ROOT / "README.md",
    ROOT / "docs" / "CASES.md",
    ROOT / "docs" / "SUBMIT.md",
    ROOT / "docs" / "WORK-SUBMIT.md",
    ROOT / "docs" / "DESIGN.md",
    ROOT / "docs" / "CAPABILITY.md",
]

# 过时说法：命中即报错（说明文档还停在旧版本）
STALE_STRINGS = [
    ("脚数 ≥20 且 GPIO 命名脚 ≥6", "主控判定门槛已改为 roles.is_mcu 的 8 步判据"),
    ("脚数 ≥ 20 且 GPIO 命名脚 ≥ 6", "主控判定门槛已改为 roles.is_mcu 的 8 步判据"),
    ("zephyr overlay 的 DTS 属性写法暂不支持", "overlay 已支持 gpios = <&gpioN M GPIO_ACTIVE_*> 这类 DTS 属性写法"),
]

# 形如「905 个单元测试」「905 tests」「905 条」「（905 个测试）」的计数
TEST_COUNT_RE = re.compile(r"(?<!\d)(\d{2,4})\s*(?:个)?\s*(?:单元)?(?:测试|tests?\b|条全绿)")
CODE_COUNT_RE = re.compile(r"(?<!\d)(\d{2,3})\s*(?:个|类)?\s*(?:诊断码|个码)")
SUBCOMMAND_COUNT_RE = re.compile(r"(?<!\d)(\d{1,3})\s*个子命令")
MCP_TOOL_COUNT_RE = re.compile(r"(?<!\d)(\d{1,3})\s*个工具")


def _actual_tests() -> int:
    # tests/ 没有 __init__.py，discover 要求从仓库根、以相对包名启动。
    cwd = os.getcwd()
    os.chdir(str(ROOT))
    try:
        suite = unittest.TestLoader().discover("tests")
        return suite.countTestCases()
    finally:
        os.chdir(cwd)


def _actual_codes() -> int:
    from pincontract import errors

    return len(errors.all_codes())


def _actual_subcommands() -> int:
    import argparse

    from pincontract.cli import build_parser

    parser = build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return len(action.choices)
    return 0


def _actual_mcp_tools() -> int:
    from pincontract import mcp_server

    return len(mcp_server.TOOLS)


def check(*, actual_tests: int | None = None, actual_codes: int | None = None,
          actual_subcommands: int | None = None,
          actual_mcp_tools: int | None = None) -> dict:
    tests = _actual_tests() if actual_tests is None else actual_tests
    codes = _actual_codes() if actual_codes is None else actual_codes
    subcommands = _actual_subcommands() if actual_subcommands is None else actual_subcommands
    mcp_tools = _actual_mcp_tools() if actual_mcp_tools is None else actual_mcp_tools
    problems: list[dict] = []

    for path in CURRENT_DOCS:
        if not path.exists():
            continue
        rel = path.relative_to(ROOT).as_posix()
        lines = path.read_text(encoding="utf-8").splitlines()
        # WORK-SUBMIT 前半是已提交的存档（当时口径，不改字），只查「当前口径」那一段。
        if rel == "docs/WORK-SUBMIT.md":
            cut = next((i for i, ln in enumerate(lines) if ln.startswith("### ") and "更新稿" in ln), 0)
            lines = [""] * cut + lines[cut:]
        for lineno, line in enumerate(lines, 1):
            for m in TEST_COUNT_RE.finditer(line):
                n = int(m.group(1))
                if n != tests:
                    problems.append({
                        "kind": "test_count", "file": rel, "line": lineno,
                        "claimed": n, "actual": tests,
                        "text": line.strip()[:160],
                    })
            for m in CODE_COUNT_RE.finditer(line):
                n = int(m.group(1))
                if n != codes:
                    problems.append({
                        "kind": "code_count", "file": rel, "line": lineno,
                        "claimed": n, "actual": codes,
                        "text": line.strip()[:160],
                    })
            for m in SUBCOMMAND_COUNT_RE.finditer(line):
                n = int(m.group(1))
                if n != subcommands:
                    problems.append({
                        "kind": "subcommand_count", "file": rel, "line": lineno,
                        "claimed": n, "actual": subcommands,
                        "text": line.strip()[:160],
                    })
            for m in MCP_TOOL_COUNT_RE.finditer(line):
                n = int(m.group(1))
                if n != mcp_tools:
                    problems.append({
                        "kind": "mcp_tool_count", "file": rel, "line": lineno,
                        "claimed": n, "actual": mcp_tools,
                        "text": line.strip()[:160],
                    })
            for stale, why in STALE_STRINGS:
                if stale in line:
                    problems.append({
                        "kind": "stale_statement", "file": rel, "line": lineno,
                        "text": stale, "reason": why,
                    })

    return {"actualTests": tests, "actualCodes": codes,
            "actualSubcommands": subcommands, "actualMcpTools": mcp_tools,
            "problems": problems}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="check-docs", description=__doc__)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = check()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("实际收集到的单元测试：{} 条；诊断码：{} 个；子命令：{} 个；MCP 工具：{} 个".format(
            result["actualTests"], result["actualCodes"],
            result["actualSubcommands"], result["actualMcpTools"]))
        if not result["problems"]:
            print("文档计数与能力口径一致。")
        else:
            for p in result["problems"]:
                print("[{}] {}:{} {}".format(
                    p["kind"], p["file"], p["line"], p.get("text", "")))
            print("发现 {} 处不一致。".format(len(result["problems"])))
    return 0 if not result["problems"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
