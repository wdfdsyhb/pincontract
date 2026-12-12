#!/usr/bin/env python3
"""pincontract 性能基准：生成大网表快照，真跑 gen/check 子进程计时。

只用标准库。所有耗时来自 subprocess 实测，不写死数字。

用法：
    python tools/benchmark.py --sizes 100,500,2000
    python tools/benchmark.py --sizes 100,500,2000 --repeat 5 --out out/_agent_benchmark/report.md
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def make_snapshot(signal_count: int) -> dict:
    """造一份 EasyEDA sch read 形状的快照：1 个 ESP32 主控 + N 个信号 + N//4 个电阻。

    脚名用 IO0..IO(N-1)，前 100 个能被规则表推出固件编号，更大的落在 unresolved。
    这不妨碍基准：契约构建、信号聚合、lint 比对都按完整规模跑。
    """
    mcu_pins = [
        {"number": "1", "name": "GND", "net": "GND"},
        {"number": "2", "name": "3V3", "net": "+3V3"},
        {"number": "3", "name": "EN", "net": "EN"},
    ]
    nets = [
        {"net": "GND", "pins": ["U1.1"], "degree": 1, "isGlobal": True},
        {"net": "+3V3", "pins": ["U1.2"], "degree": 1, "isGlobal": True},
        {"net": "EN", "pins": ["U1.3"], "degree": 1, "isGlobal": False},
    ]
    pin_no = 4
    for i in range(signal_count):
        net = "SIG_{:04d}".format(i)
        mcu_pins.append({"number": str(pin_no), "name": "IO{}".format(i), "net": net})
        nets.append({"net": net, "pins": ["U1.{}".format(pin_no)], "degree": 1, "isGlobal": False})
        pin_no += 1

    components = [{
        "designator": "U1",
        "primitiveId": "prim-U1",
        "componentType": "IC",
        "name": "ESP32-S3-WROOM-1-N8R8",
        "uniqueId": "uid-U1",
        "footprint": "RF_Module:ESP32-S3-WROOM-1",
        "supplierId": "C2913203",
        "x": 0.0,
        "y": 0.0,
        "pins": mcu_pins,
    }]

    # 补被动器件，让器件数随规模增长，报告里这一列才有意义。
    resistor_count = max(1, signal_count // 4)
    floating = []
    for r in range(resistor_count):
        desig = "R{}".format(r + 1)
        components.append({
            "designator": desig,
            "primitiveId": "prim-" + desig,
            "componentType": "Resistor",
            "name": "R_0402",
            "footprint": "R_0402_1005Metric",
            "x": 0.0,
            "y": 0.0,
            "pins": [
                {"number": "1", "name": "1", "net": None},
                {"number": "2", "name": "2", "net": None},
            ],
        })
        floating.extend([desig + ".1", desig + ".2"])

    return {"result": {
        "components": components,
        "componentCount": len(components),
        "nets": nets,
        "netCount": len(nets),
        "floatingPins": floating,
        "floatingPinCount": len(floating),
        "netlistAvailable": True,
        "check": {"pass": True},
    }}


def run_once(cmd: list[str], allowed_rc: set[int]) -> float:
    """起一个子进程，返回墙钟秒数。退出码不在允许集合里就报错，避免把瞬间失败当成绩。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    start = time.perf_counter()
    proc = subprocess.run(
        cmd, cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    elapsed = time.perf_counter() - start
    if proc.returncode not in allowed_rc:
        raise RuntimeError(
            "子进程退出码 {}（期望 {}）：{}\n{}".format(
                proc.returncode, sorted(allowed_rc), " ".join(cmd), proc.stderr[-2000:]
            )
        )
    return elapsed


def benchmark(size: int, repeat: int, workdir: Path) -> dict:
    snapshot = make_snapshot(size)
    snap_path = workdir / ("net_{}.json".format(size))
    snap_path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    header = workdir / ("board_{}.h".format(size))
    contract = workdir / ("contract_{}.json".format(size))

    gen_cmd = [sys.executable, "-m", "pincontract", "gen", str(snap_path),
               "-o", str(header), "--json", str(contract)]
    check_cmd = [sys.executable, "-m", "pincontract", "check", str(snap_path),
                 "--firmware", str(header)]

    gen_times = [run_once(gen_cmd, {0}) for _ in range(repeat)]
    check_times = [run_once(check_cmd, {0, 2}) for _ in range(repeat)]
    return {
        "signals": size,
        "components": snapshot["result"]["componentCount"],
        "gen": statistics.median(gen_times),
        "check": statistics.median(check_times),
    }


def render_markdown(rows: list[dict]) -> str:
    lines = [
        "| 信号数 | 器件数 | gen 耗时 (s) | check 耗时 (s) |",
        "| ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append("| {} | {} | {:.3f} | {:.3f} |".format(
            row["signals"], row["components"], row["gen"], row["check"]))
    return "\n".join(lines)


def parse_sizes(text: str) -> list[int]:
    try:
        sizes = [int(s.strip()) for s in text.split(",") if s.strip()]
    except ValueError:
        # int("abc") 直接甩 ValueError 会变成 traceback，argparse 该给的是用法错误
        raise argparse.ArgumentTypeError("--sizes 需要逗号分隔的正整数，例如 100,500,2000") from None
    if not sizes or any(n <= 0 for n in sizes):
        raise argparse.ArgumentTypeError("--sizes 需要逗号分隔的正整数，例如 100,500,2000")
    return sizes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="pincontract 性能基准（标准库，零依赖）")
    parser.add_argument("--sizes", type=parse_sizes, default=[100, 500, 2000],
                        help="逗号分隔的信号数，默认 100,500,2000")
    parser.add_argument("--out", help="Markdown 报告输出路径；省略则只打印")
    parser.add_argument("--repeat", type=int, default=3,
                        help="每个规模每道工序重复次数，取中位数，默认 3")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat 至少为 1")

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    rows = []
    with tempfile.TemporaryDirectory(prefix="pincontract-bench-") as tmp:
        workdir = Path(tmp)
        for size in args.sizes:
            rows.append(benchmark(size, args.repeat, workdir))

    report = render_markdown(rows)
    print(report)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report + "\n", encoding="utf-8")
        print("已写出 {}".format(out), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
