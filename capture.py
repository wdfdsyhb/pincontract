"""从嘉立创EDA抓一次原理图快照，直接生成契约。

这是"实质接入 EDA 工程数据"的那一段：调用官方 easyeda CLI 的 sch read，
拿到每只脚都带权威网表的 JSON，再喂给 pincontract。

跑法：
    python capture.py --project 我的工程 --out snapshot.json --header board_pins.h
    python capture.py --health          # 只看链路通没通
    python capture.py --list            # 列出当前打开的工程

链路前提（缺一步都会失败，失败时本脚本会把官方提示原样打出来）：
  1. easyeda daemon 在跑（easyeda health 里 daemon ok）
  2. EDA 里装了连接器扩展并设为 Enabled
  3. 扩展的 Config 页签勾上「允许外部交互 / Allow interactive with external」
  4. EDA 里打开着要抓的工程

不猜、不兜底：拿不到快照就报错退出，绝不生成一份"看起来像契约"的假数据。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def find_cli() -> str:
    """优先用 PATH 里的 easyeda，退到用户目录的标准安装位置。"""
    exe = shutil.which("easyeda")
    if exe:
        return exe
    candidate = Path.home() / ".local" / "bin" / ("easyeda.exe" if sys.platform == "win32" else "easyeda")
    if candidate.exists():
        return str(candidate)
    raise SystemExit("找不到 easyeda CLI。装好后再跑，或用 --cli 指定路径。")


def run_cli(cli: str, *args: str) -> tuple[int, str]:
    proc = subprocess.run([cli, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def gate(cli: str) -> None:
    """抓快照前先过一遍链路检查，把问题定位在"没连上"而不是"解析失败"。"""
    code, out = run_cli(cli, "health")
    if code != 0 or '"windows": []' in out.replace(" ", "") or '"status": "fail"' in out:
        print(out.rstrip())
        raise SystemExit(
            "\n链路没通：上面的 checks 里哪一条是 fail，就按它的 fix 处理。\n"
            "常见原因：扩展没设 Enabled / 没勾「允许外部交互」/ EDA 里没打开工程。"
        )
    print("链路检查通过")


def main() -> int:
    ap = argparse.ArgumentParser(description="从嘉立创EDA抓原理图快照并生成引脚契约")
    ap.add_argument("--cli", help="easyeda 可执行文件路径（默认自动找）")
    ap.add_argument("--project", help="工程名或 uuid；省略则用当前打开的工程")
    ap.add_argument("--page", default="all", help="图页名，默认 all")
    ap.add_argument("--out", default="snapshot.json", help="快照输出路径")
    ap.add_argument("--header", help="顺手生成的 C 头文件路径")
    ap.add_argument("--json", dest="contract_json", help="顺手生成的契约 JSON 路径")
    ap.add_argument("--rules", help="引脚规则表")
    ap.add_argument("--health", action="store_true", help="只检查链路")
    ap.add_argument("--list", action="store_true", help="列出现打开的工程")
    args = ap.parse_args()

    cli = args.cli or find_cli()

    if args.health:
        code, out = run_cli(cli, "health")
        print(out.rstrip())
        return code

    if args.list:
        code, out = run_cli(cli, "project", "list")
        print(out.rstrip())
        return code

    gate(cli)

    cmd = ["sch", "read"]
    if args.project:
        cmd += ["--project", args.project]
    cmd += ["--page", args.page]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        print(out.rstrip())
        raise SystemExit(f"sch read 失败（退出码 {code}）")

    try:
        doc = json.loads(out)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"sch read 的输出不是 JSON（{exc}）；前 300 字符：\n{out[:300]}")

    # 官方返回可能是 {result: ...} 包裹，也可能直接是正文；两种都存原样，交给 ingest 判。
    body = doc.get("result") if isinstance(doc, dict) and "result" in doc else doc
    if isinstance(body, dict) and body.get("netlistAvailable") is False:
        print(
            "警告：这次快照 netlistAvailable=false（网表没生成出来）。\n"
            "      快照已存下来备查，但 pincontract 会拒绝用它生成契约——先修原理图里的未解析符号。",
            file=sys.stderr,
        )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    n_comp = len(body.get("components") or []) if isinstance(body, dict) else 0
    n_net = len(body.get("nets") or []) if isinstance(body, dict) else 0
    print(f"已写出 {out_path}（{n_comp} 个器件，{n_net} 个网络）")

    if args.header or args.contract_json:
        py = sys.executable
        gen = [py, "-m", "pincontract", "gen", str(out_path)]
        if args.project:
            gen += ["--project", args.project]
        if args.rules:
            gen += ["--rules", args.rules]
        if args.header:
            gen += ["-o", args.header]
        if args.contract_json:
            gen += ["--json", args.contract_json]
        proc = subprocess.run(gen, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((proc.stdout or "") + (proc.stderr or ""))
        return proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
