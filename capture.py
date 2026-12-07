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
import re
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


_PLACEHOLDER = re.compile(r"^=\{.*\}$")


def enrich_names(cli: str, project: str | None, body: dict) -> int:
    """把 `={Manufacturer Part}` 这种模板名换成库里真实器件名。

    sch read 只回报符号上的显示名，很多库器件把名字写成 `={Manufacturer Part}`
    这种表达式占位符；真正的型号在 sch list 的 component.name / device.name 里。
    这里按位号对齐后回填，填不上的保留原样并在 result 里记一笔，不猜。"""
    if not isinstance(body, dict):
        return 0
    cmd = ["sch", "list"]
    if project:
        cmd += ["--project", project]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        print("警告：sch list 失败，器件名保持原样", file=sys.stderr)
        return 0
    try:
        doc = json.loads(out)
    except json.JSONDecodeError:
        return 0
    listed = (doc.get("result") or {}).get("components") or []
    by_desig = {}
    for item in listed:
        desig = str(item.get("designator") or "").strip()
        if not desig:
            continue
        real = str((item.get("component") or {}).get("name") or "").strip()
        if real and not _PLACEHOLDER.match(real):
            by_desig[desig] = (real, str(item.get("supplierId") or ""))
    filled = 0
    for item in body.get("components") or []:
        desig = str(item.get("designator") or "").strip()
        name = str(item.get("name") or "").strip()
        hit = by_desig.get(desig)
        if not hit:
            continue
        if not name or _PLACEHOLDER.match(name):
            item["name"] = hit[0]
            item["nameSource"] = "sch list component.name"
            filled += 1
        if not item.get("supplierId") and hit[1]:
            item["supplierId"] = hit[1]
    return filled


def fetch_pcb_nets(cli: str, project: str | None) -> dict:
    """抓 PCB 实测网络，返回可写进快照的 pcb 块。

    原则：PCB 抓取失败不毁原理图快照——两层校验照常跑，pcb 块记
    available=false 和失败原因。子命令输出形状以真机为准，这里做两层
    兼容解析（result.nets 或 result 直接是数组），解析不了就记 note 不猜。
    """
    cmd = ["pcb", "nets", "--json"]
    if project:
        cmd += ["--project", project]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        tail = out.strip().splitlines()[-1] if out.strip() else "(无输出)"
        return {"available": False, "note": f"pcb nets 失败（退出码 {code}）：{tail[:200]}"}
    try:
        doc = json.loads(out)
    except json.JSONDecodeError:
        return {"available": False, "note": "pcb nets 输出不是 JSON：" + out[:200]}
    body = doc.get("result") if isinstance(doc.get("result"), (dict, list)) else doc
    raw_nets = body.get("nets") if isinstance(body, dict) else body
    if not isinstance(raw_nets, list):
        return {"available": False, "note": "pcb nets 输出里找不到 nets 数组：" + json.dumps(doc)[:200]}
    nets = []
    for n in raw_nets:
        if not isinstance(n, dict):
            continue
        name = str(n.get("net") or n.get("name") or "").strip()
        if not name:
            continue
        pins = [str(k) for k in (n.get("pins") or [])]
        nets.append({"net": name, "pins": pins, "degree": int(n.get("degree") or len(pins))})
    board = body.get("boardName") or body.get("name") if isinstance(body, dict) else None
    block = {"available": True, "nets": nets}
    if board:
        block["boardName"] = str(board)
    return block


def main() -> int:
    ap = argparse.ArgumentParser(description="从嘉立创EDA抓原理图快照并生成引脚契约")
    ap.add_argument("--cli", help="easyeda 可执行文件路径（默认自动找）")
    ap.add_argument("--project", help="工程名或 uuid；省略则用当前打开的工程")
    ap.add_argument("--page", help="图页名或 uuid；省略即整张原理图（--page all 不是合法值）")
    ap.add_argument("--out", default="snapshot.json", help="快照输出路径")
    ap.add_argument("--header", help="顺手生成的 C 头文件路径")
    ap.add_argument("--json", dest="contract_json", help="顺手生成的契约 JSON 路径")
    ap.add_argument("--markdown", help="顺手生成的 Markdown 引脚表路径")
    ap.add_argument("--pio", help="顺手生成的 platformio.ini 片段路径")
    ap.add_argument("--rules", help="引脚规则表")
    ap.add_argument("--with-pcb", action="store_true",
                    help="顺带抓 PCB 实测网络写进快照 pcb 块（check 第三层校验用）")
    ap.add_argument("--health", action="store_true", help="只检查链路")
    ap.add_argument("--list", action="store_true", help="列出现打开的工程")
    args = ap.parse_args()

    cli = args.cli or find_cli()

    if args.health:
        code, out = run_cli(cli, "health")
        print(out.rstrip())
        return code

    if args.list:
        # 没有 project list 子命令；当前打开的工程和窗口从 health 里读
        code, out = run_cli(cli, "health", "--json")
        print(out.rstrip())
        return code

    gate(cli)

    cmd = ["sch", "read"]
    if args.project:
        cmd += ["--project", args.project]
    if args.page:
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

    filled = enrich_names(cli, args.project, body) if isinstance(body, dict) else 0
    if filled:
        print(f"器件名回填 {filled} 个（来自 sch list 的库型号）")

    if args.with_pcb and isinstance(body, dict):
        pcb_block = fetch_pcb_nets(cli, args.project)
        body["pcb"] = pcb_block
        if pcb_block.get("available"):
            n_pcb = len(pcb_block.get("nets", []))
            print(f"PCB 实测网络已并入快照（{n_pcb} 条）")
        else:
            note = pcb_block.get("note")
            print(f"PCB 网络抓取失败（不毁原理图快照）：{note}", file=sys.stderr)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    n_comp = len(body.get("components") or []) if isinstance(body, dict) else 0
    n_net = len(body.get("nets") or []) if isinstance(body, dict) else 0
    print(f"已写出 {out_path}（{n_comp} 个器件，{n_net} 个网络）")

    if args.header or args.contract_json or args.markdown or args.pio:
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
        if args.markdown:
            gen += ["--markdown", args.markdown]
        if args.pio:
            gen += ["--pio", args.pio]
        proc = subprocess.run(gen, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((proc.stdout or "") + (proc.stderr or ""))
        return proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())