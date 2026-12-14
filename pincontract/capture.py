"""从嘉立创EDA抓一次原理图快照，直接生成契约。

这是"实质接入 EDA 工程数据"的那一段：调用官方 easyeda CLI 的 sch read，
拿到每只脚都带权威网表的 JSON，再喂给 pincontract。

跑法（装好后从包内跑，不用在仓库根）：
    python -m pincontract capture --project 我的工程 --out snapshot.json --header board_pins.h
    python -m pincontract capture --health          # 只看链路通没通
    python -m pincontract capture --list            # 列出当前打开的工程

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

# 复用 ingest 的归一化：netlistAvailable 在真机与手写快照里可能是字符串 "false"，
# 只判 `is False` 会把静音页当可用页合并出假快照（Bug 审计第 1 条）。
from pincontract.ingest import _FLAG_BAD, _as_flag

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


CLI_TIMEOUT = 120.0


def run_cli(cli: str, *args: str, timeout: float | None = None) -> tuple[int, str]:
    """跑一条 easyeda 命令，返回 (退出码, stdout+stderr)。

    超时必须设：daemon 在但窗口没响应时，subprocess.run 会一直挂着，
    CI 里表现成 job 卡死到超时上限，看不出是 EDA 那边没动。
    """
    limit = CLI_TIMEOUT if timeout is None else timeout
    try:
        proc = subprocess.run(
            [cli, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=limit,
        )
    except subprocess.TimeoutExpired:
        return 124, f"easyeda {args[0] if args else ''} 超过 {limit:.0f}s 没有返回（EDA 可能没响应）"
    except OSError as exc:
        return 127, f"无法执行 {cli}：{exc}"
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def extract_json(text: str):
    """从混着日志行的输出里抠出 JSON 对象。

    easyeda 会把进度/警告打在 stdout，`json.loads(整段)` 必然失败。
    逐字符找配平的花括号，跳过字符串里的括号与转义。

    关键：日志里可能先出现一个别的对象（例如 {"level":"info",...}）。
    「第一个能解析的对象」会抢先返回错的。所以先把所有配平对象收齐，
    再优先挑含 sch read 结果特征的那个（result / components / nets），
    找不到特征才退回第一个——评审实测到的那条。
    """
    candidates: list = []
    start = text.find("{")
    while start >= 0:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        candidates.append(json.loads(text[start:i + 1]))
                    except json.JSONDecodeError:
                        pass
                    break
        start = text.find("{", start + 1)

    for obj in candidates:
        if not isinstance(obj, dict):
            continue
        body = obj.get("result") if isinstance(obj.get("result"), dict) else obj
        if any(k in body for k in ("components", "nets", "netlistAvailable", "pages", "mergedPages")):
            return obj
    return candidates[0] if candidates else None


def gate(cli: str) -> None:
    """抓快照前先过一遍链路检查，把问题定位在"没连上"而不是"解析失败"。"""
    code, out = run_cli(cli, "health")
    # 先把两边的空白都去掉再比对：原来只 replace 掉输出里的空格，
    # needle 自己还留着空格，永不命中——窗口没连上也能过闸（评审实测）。
    compact = re.sub(r"\s+", "", out)
    if (code != 0 or '"windows":[]' in compact
            or '"status":"fail"' in compact
            or '"checks"' not in compact):
        print(out.rstrip())
        raise SystemExit(
            "\n链路没通：上面的 checks 里哪一条是 fail，就按它的 fix 处理。\n"
            "常见原因：扩展没设 Enabled / 没勾「允许外部交互」/ EDA 里没打开工程。"
        )
    print("链路检查通过")


_PLACEHOLDER = re.compile(r"^=\{.*\}$")


def enrich_names(cli: str, project: str | None, body: dict, page: str | None = None) -> int:
    """把 `={Manufacturer Part}` 这种模板名换成库里真实器件名。

    sch read 只回报符号上的显示名，很多库器件把名字写成 `={Manufacturer Part}`
    这种表达式占位符；真正的型号在 sch list 的 component.name / device.name 里。
    这里按位号对齐后回填，填不上的保留原样并在 result 里记一笔，不猜。"""
    if not isinstance(body, dict):
        return 0
    # 真机坑：前面的 pcb dump 会把前台文档切到 PCB，之后 sch list 会报
    # "needs a schematic document, but the foreground document is pcb"。带上 --doc 钉住图页。
    cmd = ["sch", "list"]
    if project:
        cmd += ["--project", project]
    if page:
        cmd += ["--doc", page]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        print("警告：sch list 失败，器件名保持原样", file=sys.stderr)
        return 0
    doc = extract_json(out)
    if doc is None:
        return 0
    listed = (doc.get("result") or {}).get("components") or []
    by_desig = {}
    for item in listed:
        desig = str(item.get("designator") or "").strip()
        if not desig:
            continue
        comp = item.get("component") or {}
        # 真机两种落点都见过：型号在 component.name，也在 device.name（库器件层）。
        # 只读前者时，device.name 里的真实型号永远回填不上，占位符器件继续 NO_CONTROLLER。
        real = str(comp.get("name") or "").strip()
        src = "sch list component.name"
        if not real or _PLACEHOLDER.match(real):
            alt = str((item.get("device") or {}).get("name") or "").strip()
            if alt and not _PLACEHOLDER.match(alt):
                real, src = alt, "sch list device.name"
        if real and not _PLACEHOLDER.match(real):
            by_desig[desig] = (real, str(item.get("supplierId") or ""), src)
    filled = 0
    for item in body.get("components") or []:
        desig = str(item.get("designator") or "").strip()
        name = str(item.get("name") or "").strip()
        hit = by_desig.get(desig)
        if not hit:
            continue
        if not name or _PLACEHOLDER.match(name):
            item["name"] = hit[0]
            item["nameSource"] = hit[2]
            filled += 1
        if not item.get("supplierId") and hit[1]:
            item["supplierId"] = hit[1]
    return filled


def pick_pcb_doc(cli: str, project: str | None, explicit: str | None) -> str | None:
    """决定 --with-pcb 对账哪一块板。

    多板工程里"文档列表第一块"跟用户想核对的那块常常不是同一块：拿 A 板的 PCB
    去核对 B 板的原理图，既可能误报也可能假绿，而两种结果看上去都很正常。
    所以只有唯一一块时才自动选，多块直接要求显式指定。
    """
    if explicit:
        return explicit
    found = list_pcb_docs(cli, project)
    if len(found) > 1:
        raise SystemExit(
            "工程里有 {} 个 PCB 文档，无法确定同步哪一块：\n  {}\n"
            "用 --pcb-doc 指定其中一个（或去掉 --with-pcb 只抓原理图）。".format(
                len(found), "\n  ".join(found))
        )
    if found:
        print("自动发现 PCB 文档 {}".format(found[0]))
        return found[0]
    return None


def fetch_pcb_nets(cli: str, project: str | None, pcb_doc: str | None = None) -> dict:
    """抓 PCB 实测网络，返回可写进快照的 pcb 块。

    真机事实：`pcb nets` 只给网名/长度/颜色，**没有成员引脚**，无法做成员级对账。
    `pcb dump` 每个焊盘带 designator + padNumber + net，才是能反推网络成员的数据源。
    这里用 dump 反推 net → [designator.padNumber]，与原理图侧同构。

    原则：PCB 抓取失败不毁原理图快照——两层校验照常跑，pcb 块记
    available=false 和失败原因，不猜。
    """
    # 两个路由参数要同时给：多个窗口连着时 --doc 单独用会报
    # "2 windows connected — pass --project or --window"，
    # 而 --project 单独用又会落到前景的原理图页上报"needs a pcb document"。
    cmd = ["pcb", "dump"]
    if project:
        cmd += ["--project", project]
    if pcb_doc:
        cmd += ["--doc", pcb_doc]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        tail = out.strip().splitlines()[-1] if out.strip() else "(无输出)"
        return {"available": False, "note": f"pcb dump 失败（退出码 {code}）：{tail[:200]}"}
    doc = extract_json(out)
    if doc is None:
        return {"available": False, "note": "pcb dump 输出里找不到 JSON：" + out[:200]}

    # 官方返回可能是 {result: ...} 包裹（enrich_names 已按这个拆）。
    # 这里原来直接 doc.get("components")，被包裹时永远判"板是空的"。
    if isinstance(doc, dict) and isinstance(doc.get("result"), dict):
        doc = doc["result"]
    comps = doc.get("components")
    if not isinstance(comps, list) or not comps:
        return {"available": False, "note": "pcb dump 里没有 components（板可能是空的或读取失败）"}

    by_net: dict[str, list[str]] = {}
    pads_seen = 0
    for c in comps:
        if not isinstance(c, dict):
            continue
        des = str(c.get("designator") or "").strip()
        pads = c.get("pads")
        if not des or not isinstance(pads, list):
            continue
        for pad in pads:
            if not isinstance(pad, dict):
                continue
            net = str(pad.get("net") or "").strip()
            num = str(pad.get("padNumber") or "").strip()
            if not net or not num:
                continue  # 无网络焊盘（机械/未连接）不进对账
            by_net.setdefault(net, []).append(des + "." + num)
            pads_seen += 1

    if not by_net:
        return {"available": False, "note": "pcb dump 的焊盘上没有任何网络（板未导入网表）"}

    nets = [
        {"net": n, "pins": sorted(keys), "degree": len(keys)}
        for n, keys in sorted(by_net.items())
    ]
    block = {
        "available": True,
        "nets": nets,
        "source": "pcb dump（焊盘 designator+padNumber+net 反推）",
        "padCount": pads_seen,
        "componentCount": len(comps),
    }
    return block


def list_schematic_pages(cli: str, project: str | None) -> list[str]:
    """从 doc ls 取全部 schematic 图页 uuid（跳过 pcb）。"""
    cmd = ["doc", "ls"]
    if project:
        cmd += ["--project", project]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        print("警告：doc ls 失败，拿不到图页列表", file=sys.stderr)
        return []
    pages = []
    for line in out.splitlines():
        # doc ls 用 ★ 标当前激活文档，位置不固定（可能挤在行首字段）。
        # 不去掉它，前台正好是 P1 时这行会被整条跳过，静默少合并一页。
        parts = line.replace("★", " ").split()
        if len(parts) >= 3 and parts[0].lower() == "schematic":
            pages.append(parts[-1])
    return pages


def list_pcb_docs(cli: str, project: str | None) -> list[str]:
    """从 doc ls 取全部 PCB 文档 uuid（--with-pcb 自动发现用）。"""
    cmd = ["doc", "ls"]
    if project:
        cmd += ["--project", project]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        return []
    docs = []
    for line in out.splitlines():
        parts = line.replace("★", " ").split()
        if len(parts) >= 3 and parts[0].lower().startswith("pcb"):
            docs.append(parts[-1])
    return docs


def read_page(cli: str, project: str | None, page: str) -> dict | None:
    """读单个图页，返回整份响应（含外层 context）；失败返回 None 并打原因。

    返回整份而不是只返回 body：外层 context 里带 documentUuid / projectName，
    旧写法只留 body，合并后工程名只能退回快照文件名、图页只能显示 uuid。
    """
    cmd = ["sch", "read"]
    if project:
        cmd += ["--project", project]
    cmd += ["--page", page, "--doc", page]
    code, out = run_cli(cli, *cmd)
    if code != 0:
        tail = out.strip().splitlines()[-1] if out.strip() else "(无输出)"
        print(f"警告：读图页 {page} 失败（退出码 {code}）：{tail[:160]}", file=sys.stderr)
        return None
    doc = extract_json(out)
    if doc is None:
        print(f"警告：图页 {page} 的输出里找不到 JSON", file=sys.stderr)
        return None
    return doc if isinstance(doc, dict) else None


def stamp_provenance(body: dict, project: str | None, page: str | None) -> None:
    """把工程名与图页写进快照正文。

    sch read 的 body 本身没有 page/project 字段，只有外层 context 带 documentUuid。
    不显式补的话，头文件 banner 的"图页"会变成一串 uuid、history 里的工程名退成 "-"。
    ingest 先读 body、读不到才退到 context，所以这里写进去是最靠前的一道。
    """
    if not isinstance(body, dict):
        return
    if project:
        body["project"] = project
    if page:
        body["page"] = page


def merge_pages(bodies: list[dict], page_ids: list[str] | None = None) -> dict:
    """把多页 sch read 结果合并成一张整图快照。

    真机事实：跨页连接靠**网络名**合并，但 `sch read --page` 只回报本页成员——
    P1 的 LED_DIN 只有 U1.11，P3 的 LED_DIN 只有 D1.4，板上却是两者之和。
    `--all-pages` 也不做这个合并（LED_DIN 仍是 degree=1）。
    所以这里按网名求并集、按位号合并器件，否则三层校验必然误报"板上多"。
    器件合并按**脚号并集**（同号不同内容记冲突），不同 primitiveId 的同名器件
    直接拒绝——与 ingest 的守卫同一口径，别在这里把脚悄悄吞掉。
    """
    comps: dict[str, dict] = {}
    nets: dict[str, dict] = {}
    floating: list[str] = []
    netlist_ok = True
    netlist_errors: list[str] = []
    merge_conflicts: list[dict] = []
    for body in bodies:
        # 任一页不是明确的 true 就整份判静音，并把 netlistError 传下去——
        # 合并结果写 netlistAvailable=false，ingest 解析时会抛 NETLIST_MUTED，
        # 下游绝不会把静音数据当完整契约（退出码 0 的假绿）。
        flag = _as_flag(body.get("netlistAvailable"))
        if flag is not True:
            netlist_ok = False
            if flag is _FLAG_BAD:
                netlist_errors.append(
                    f"netlistAvailable={body.get('netlistAvailable')!r} 既不是布尔也不是 true/false 字符串"
                )
            elif flag is False:
                netlist_errors.append(str(body.get("netlistError") or "netlistAvailable=false（网表静音）"))
            else:
                netlist_errors.append("缺 netlistAvailable 字段，无法证明该页网表可信")
        for c in body.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if not des:
                continue
            prev = comps.get(des)
            if prev is None:
                # 浅拷贝避免原地改调用方的 body（下面并脚要往 pins 里 append）
                comps[des] = {**c, "pins": list(c.get("pins") or [])}
                continue
            prev_pid = str(prev.get("primitiveId") or "")
            cur_pid = str(c.get("primitiveId") or "")
            if prev_pid and cur_pid and prev_pid != cur_pid:
                raise SystemExit(
                    f"位号 {des} 在不同图页对应两个 primitiveId（{prev_pid} / {cur_pid}），"
                    "身份不明。同名器件不做静默二选一：先到 EDA 里改掉重复位号再重抓。"
                )
            # 同一器件跨页出现（同 primitiveId，或一方没带 id）：按脚号并集合并，
            # 同号不同内容记进 mergeConflicts——不再用「保留脚更多的那份」把脚吞掉，
            # 否则 nets 里还挂着 U1.4、契约里却没有这只脚，固件写 4 反被冤枉。
            have = {str(p.get("number") or "").strip() for p in prev["pins"]}
            for pin in c.get("pins") or []:
                num = str(pin.get("number") or "").strip()
                if not num:
                    continue
                old = next((p for p in prev["pins"] if str(p.get("number") or "").strip() == num), None)
                if old is None:
                    prev["pins"].append(pin)
                    have.add(num)
                elif (str(old.get("name") or ""), str(old.get("net") or "")) != (
                    str(pin.get("name") or ""), str(pin.get("net") or "")
                ):
                    merge_conflicts.append({
                        "designator": des,
                        "pin": num,
                        "keep": {"name": str(old.get("name") or ""), "net": str(old.get("net") or "")},
                        "conflict": {"name": str(pin.get("name") or ""), "net": str(pin.get("net") or "")},
                    })
        for n in body.get("nets") or []:
            name = str(n.get("net") or "").strip()
            if not name:
                continue
            slot = nets.setdefault(name, {"net": name, "pins": [], "isGlobal": bool(n.get("isGlobal"))})
            for pin in n.get("pins") or []:
                if pin not in slot["pins"]:
                    slot["pins"].append(pin)
            slot["isGlobal"] = slot["isGlobal"] or bool(n.get("isGlobal"))
        for f in body.get("floatingPins") or []:
            if f not in floating:
                floating.append(f)
    net_list = []
    for name in sorted(nets):
        slot = nets[name]
        net_list.append({
            "net": name,
            "pins": slot["pins"],
            "degree": len(slot["pins"]),
            "isGlobal": slot["isGlobal"],
        })
    merged = {
        "componentCount": len(comps),
        "components": [comps[k] for k in sorted(comps)],
        "nets": net_list,
        "netCount": len(net_list),
        "netlistAvailable": netlist_ok,
        "floatingPins": floating,
        "floatingPinCount": len(floating),
        "check": next((b.get("check") for b in bodies if b.get("check")), None),
        "mergedPages": len(bodies),
    }
    if netlist_errors:
        # ingest 的 NETLIST_MUTED 会把这段原因原样带给人，别让它只剩一句布尔。
        merged["netlistError"] = "；".join(netlist_errors)
    if merge_conflicts:
        merged["mergeConflicts"] = merge_conflicts
    # 溯源：合并结果的图页字段不能是「整张原理图」或第一页的名字——
    # 验收目标要求生成物能说清数据来自哪几张图。这里显式带上页名列表，
    # ingest 会把它拼成「5 页合并：P1 + P2 + …」，头文件 banner 才有据可依。
    ids = [str(p).strip() for p in (page_ids or []) if str(p).strip()]
    if ids:
        merged["pages"] = ids
        merged["page"] = f"{len(ids)} 页合并：" + " + ".join(ids)
    return merged


def _ensure_out_is_file(path: Path) -> bool:
    """--out 守卫：指向目录时明确报错，而不是等 write_text 抛 IsADirectoryError。"""
    if path.is_dir():
        print(f"--out 指向的是目录，不是文件：{path}", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    """argv 为 None 时读 sys.argv；`pincontract capture` 子命令把剩余参数原样传进来。"""
    ap = argparse.ArgumentParser(prog="pincontract capture",
                                 description="从嘉立创EDA抓原理图快照并生成引脚契约")
    ap.add_argument("--cli", help="easyeda 可执行文件路径（默认自动找）")
    ap.add_argument("--project", help="工程名或 uuid；省略则用当前打开的工程")
    ap.add_argument("--page", help="图页名或 uuid；省略即整张原理图（--page all 不是合法值）")
    ap.add_argument("--all-pages", action="store_true",
                    help="多页工程：逐页读取并按网名/位号求并集（跨页连接靠网络名合并，单页读会漏成员）")
    ap.add_argument("--pages", help="要合并的图页 uuid，逗号分隔；省略则从 doc ls 自动取全部 schematic")
    ap.add_argument("--out", default="snapshot.json", help="快照输出路径")
    ap.add_argument("--header", help="顺手生成的 C 头文件路径")
    ap.add_argument("--json", dest="contract_json", help="顺手生成的契约 JSON 路径")
    ap.add_argument("--markdown", help="顺手生成的 Markdown 引脚表路径")
    ap.add_argument("--pio", help="顺手生成的 platformio.ini 片段路径")
    ap.add_argument("--rules", help="引脚规则表")
    ap.add_argument("--with-pcb", action="store_true",
                    help="顺带抓 PCB 实测网络写进快照 pcb 块（check 第三层校验用）")
    ap.add_argument("--pcb-doc", help="PCB 文档 uuid；多 PCB 工程用它指定，省略则用当前激活的板")
    ap.add_argument("--health", action="store_true", help="只检查链路")
    ap.add_argument("--list", action="store_true", help="列出现打开的工程")
    args = ap.parse_args(argv)

    # --out 先校验：抓一轮原理图要几十秒，等抓到一半才发现写不进去太亏。
    # --health / --list 不写文件，跳过。
    if not (args.health or args.list) and not _ensure_out_is_file(Path(args.out)):
        return 1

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

    read_ids: list[str] = []
    if args.all_pages or args.pages:
        page_ids = [p.strip() for p in (args.pages or "").split(",") if p.strip()]
        if not page_ids:
            page_ids = list_schematic_pages(cli, args.project)
        if not page_ids:
            raise SystemExit("--all-pages 拿不到图页列表；用 --pages 显式给 uuid（easyeda doc ls 可查）")
        bodies = []
        read_ids = []
        failed = []
        contexts: list[dict] = []
        for pid in page_ids:
            got = read_page(cli, args.project, pid)
            if got:
                inner = got.get("result") if isinstance(got.get("result"), dict) else got
                if not isinstance(inner, dict):
                    failed.append(pid)
                    continue
                bodies.append(inner)
                read_ids.append(pid)
                if isinstance(got.get("context"), dict):
                    contexts.append(got["context"])
            else:
                failed.append(pid)
        if not bodies:
            raise SystemExit("所有图页都读失败，没有可合并的快照")
        # 缺页必须当失败：少一页也照样能写出「22 个器件 8 个网络」的快照，
        # 看着像完整数据，实际少了一整张图的连接，下游全在错的前提上跑。
        if failed:
            raise SystemExit(
                "有 {} 页没读出来（{}），拒绝写出不完整的快照。\n"
                "先修这些页（未解析符号/未激活），或用 --pages 显式只读成功的页。".format(
                    len(failed), ", ".join(failed))
            )
        body = merge_pages(bodies, read_ids)
        doc = {"result": body}
        # 合并时保留外层 context：ingest 用它取 projectName / documentUuid。
        # 旧写法 {"result": body} 把 context 整块丢掉，--all-pages 不带 --project 时
        # history 里的工程名会退成 "-"。
        if contexts:
            merged_ctx: dict = {}
            for ctx in contexts:
                for k, v in ctx.items():
                    merged_ctx.setdefault(k, v)
            doc["context"] = merged_ctx
        # 显式写溯源：sch read 的 body 里没有 page/project 字段，不补的话
        # 头文件 banner 的"图页"只能落到 documentUuid 上。
        stamp_provenance(body, args.project, body.get("page") or args.page or "整张原理图")
        print(f"多页合并：{len(bodies)}/{len(page_ids)} 页成功，{body['componentCount']} 个器件，{body['netCount']} 个网络")
        # 合并后的页名是「N 页合并：…」这种溯源标签，不能当 --doc 用（不是真实页 uuid）。
        # 旧逻辑只拿第一张页去 enrich，其它页的 ={Manufacturer Part} 一个都回填不上。
        # 这里把成功读到的每一页都过一遍：enrich_names 只填占位符名，逐页累加不打架。
        enrich_page = read_ids[0] if read_ids else None
        args.page = args.page or body["page"]
    else:
        cmd = ["sch", "read"]
        if args.project:
            cmd += ["--project", args.project]
        if args.page:
            # 多页工程里 --doc 会先切到目标页并确认 document.current，
            # 避免"没有激活图页 → Failed to read schematic components"。
            cmd += ["--page", args.page, "--doc", args.page]
        code, out = run_cli(cli, *cmd)
        if code != 0:
            print(out.rstrip())
            raise SystemExit(f"sch read 失败（退出码 {code}）")

        doc = extract_json(out)
        if doc is None:
            raise SystemExit(f"sch read 的输出里找不到 JSON；前 300 字符：\n{out[:300]}")

        # 官方返回可能是 {result: ...} 包裹，也可能直接是正文；两种都存原样，交给 ingest 判。
        body = doc.get("result") if isinstance(doc, dict) and "result" in doc else doc
        enrich_page = args.page
        # 单页也要把溯源写进 body：ingest 先读 body，读不到才退到外层 context，
        # 而单页 sch read 的 body 本身没有 page/project。
        stamp_provenance(body, args.project, args.page)
    muted = False
    if isinstance(body, dict) and _as_flag(body.get("netlistAvailable")) is False:
        muted = True
        print(
            "警告：这次快照 netlistAvailable=false（网表没生成出来）。\n"
            "      快照已存下来备查，但 pincontract 会拒绝用它生成契约——先修原理图里的未解析符号。",
            file=sys.stderr,
        )

    filled = 0
    if isinstance(body, dict):
        pages_to_enrich = read_ids if (args.all_pages or args.pages) and read_ids else [enrich_page]
        for pid in pages_to_enrich:
            filled += enrich_names(cli, args.project, body, pid)
    if filled:
        print(f"器件名回填 {filled} 个（来自 sch list 的库型号）")

    if args.with_pcb and isinstance(body, dict):
        pcb_doc = pick_pcb_doc(cli, args.project, args.pcb_doc)
        pcb_block = fetch_pcb_nets(cli, args.project, pcb_doc)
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

    # 写出后自动归档到快照历史（sha256 去重）；归档失败不毁主流程
    try:
        from pincontract import history as _history
        _new = _history.archive(out_path, doc)
        print("历史归档：新增记录" if _new else "历史归档：重复快照，跳过")
    except Exception as _exc:
        print(f"历史归档跳过：{_exc}", file=sys.stderr)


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
    if muted:
        # 网表静音的快照没有下游产物：按"输入有问题"退出 1。原来返回 0，
        # CI 把"没生成契约"当成一切正常——审计实测的假绿路径。
        print("快照网表不可用且未要求任何生成产物，按失败退出（退出码 1）。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())