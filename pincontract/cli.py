"""pincontract 命令行。

三道工序对应参赛作品要证明的三件事：
  gen     —— 从真实工程快照生成固件可直接用的头文件（正向，解决"手抄引脚表"）
  check   —— 拿固件已有宏反查原理图，抓出漂移（反向，解决"改了图没改代码"）
  render  —— 把契约转成人可读的表（评审与交接用）

退出码约定（便于 CI 与演示脚本判断）：
  0  成功且无 error 级问题
  1  输入/环境错误（快照读不了、网表静音、参数非法）
  2  分析完成但存在 error 级问题（这是有价值的失败，不是崩溃）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .contract import RuleSet, build_contract
from .emit import render_header, render_markdown, render_platformio, rule_sha256
from .emit.stm32 import render_stm32_hal
from .ingest import load_snapshot
from .explain import VENDORS, run_explain, run_offline
from .fix import apply as fix_apply
from .fix import plan as fix_plan
from .fix import render_diff as fix_render_diff
from .lint import check as lint_check
from .pcbcheck import compare_pcb
from .lint import parse_firmware
from .schdiff import diff_snapshots
from .model import IngestError

DEFAULT_RULES = Path("fixtures/pin-rules.json")


def _display_path(p: Path) -> str:
    """把头文件 banner 里的路径显示成仓库相对形式，避免绝对路径泄漏到产物与视频里。"""
    try:
        return p.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (ValueError, OSError):
        return p.name


def _load_rules(path: str | None) -> RuleSet:
    p = Path(path) if path else DEFAULT_RULES
    if not p.exists():
        raise SystemExit(f"规则表不存在：{p}（用 --rules 指定，或从仓库根目录运行）")
    return RuleSet.load(p)


def _rules_sha(path: str | None) -> str:
    p = Path(path) if path else DEFAULT_RULES
    return rule_sha256(str(p)) if p.exists() else "-"


def _default_project(path: str) -> str:
    """没显式给工程名时，用快照文件名当溯源标签，比 'unnamed' 有用。"""
    return Path(path).stem


def _dump_json(obj, out: str | None) -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")
        print(f"已写出 {out}")
    else:
        print(text)


def _print_controllers(snap) -> int:
    """列出快照里所有候选主控，供 --controller 挑位号。

    存在的理由：CONTROLLER_NOT_FOUND 的提示里就叫人「先看有哪些候选」，
    但原来没有这个开关，用户照着提示敲会拿到 unrecognized arguments。
    只读快照，不跑任何规则与模型。
    """
    from .roles import is_mcu

    rows = [c for c in snap.components if is_mcu(c)]
    if not rows:
        print("快照里没有识别到主控（MCU）。用 --controller 指定位号，或在规则表里补该器件家族的特征词。",
              file=sys.stderr)
        loose = [c for c in snap.components if len(c.pins) >= 20]
        if loose:
            print("脚数 ≥20 的器件（可能是封装怪或非标准符号，可试 --controller）：", file=sys.stderr)
            for c in loose:
                print(f"  {c.designator:6} {len(c.pins):3} 脚  {c.name}", file=sys.stderr)
        return 3
    print(f"识别到 {len(rows)} 个候选主控：")
    for c in rows:
        # sch read 的 name 常是 ={Manufacturer Part} 占位符（真名在 sch list 里，
        # capture.py 会回填）。裸看快照时退回封装名，别让用户对着占位符发愣。
        label = c.name
        if not label or label.startswith("={"):
            label = c.footprint or "（名称未回填，跑 capture.py 可取真名）"
        print(f"  {c.designator:6} {len(c.pins):3} 脚  {label}")
    return 0


def cmd_gen(args: argparse.Namespace) -> int:
    if getattr(args, "list_controllers", False):
        try:
            snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                                 page=args.page)
        except IngestError as exc:
            print(f"[{exc.code}] {exc}", file=sys.stderr)
            return 1
        return _print_controllers(snap)
    rules_path = args.rules
    rules = _load_rules(rules_path)
    try:
        snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot), page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1

    controllers = [d.strip() for d in (args.controller or "").split(",") if d.strip()] or None
    contract = build_contract(snap, rules, controller_designators=controllers)
    doc = contract.to_dict()

    header = render_header(
        contract,
        prefix=args.prefix,
        rules_sha=_rules_sha(rules_path),
        filename=Path(args.out).name if args.out else "board_pins.h",
        rules_path=_display_path(Path(rules_path) if rules_path else DEFAULT_RULES),
    )
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(header, encoding="utf-8")
        print(f"已写出 {args.out}（{len(header.splitlines())} 行）")
    else:
        sys.stdout.write(header)

    if args.json:
        _dump_json(doc, args.json)
    if args.markdown:
        Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        Path(args.markdown).write_text(render_markdown(contract), encoding="utf-8")
        print(f"已写出 {args.markdown}")
    if args.pio:
        Path(args.pio).parent.mkdir(parents=True, exist_ok=True)
        Path(args.pio).write_text(
            render_platformio(contract, board=args.pio_board, env=args.pio_env), encoding="utf-8"
        )
        print(f"已写出 {args.pio}")

    if args.family == "stm32" and args.hal:
        Path(args.hal).parent.mkdir(parents=True, exist_ok=True)
        hal = render_stm32_hal(contract, prefix=args.prefix)
        Path(args.hal).write_text(hal, encoding="utf-8")
        print(f"已写出 STM32 HAL 片段 {args.hal}（{len(hal.splitlines())} 行）")

    s = doc["summary"]
    print(
        f"主控 {s['controllers']}｜可分配脚 {s['assignablePins']}｜信号 {s['signals']}"
        f"｜错误 {s['errors']}｜警告 {s['warnings']}｜未解析 {s['unresolved']}",
        file=sys.stderr,
    )
    for issue in doc["issues"]:
        if issue["severity"] == "error":
            print(f"  ERROR {issue['code']} {issue['subject']}: {issue['message']}", file=sys.stderr)
    return 2 if s["errors"] else 0


def exit_code_for(conflicts) -> int:
    """0 = 无 error，2 = 有 error。warn/info 不影响退出码，避免把 CI 卡在提示上。"""
    return 2 if any(c.severity == "error" for c in conflicts) else 0


def cmd_check(args: argparse.Namespace) -> int:
    if getattr(args, "list_controllers", False):
        try:
            snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                                 page=args.page)
        except IngestError as exc:
            print(f"[{exc.code}] {exc}", file=sys.stderr)
            return 1
        return _print_controllers(snap)
    rules = _load_rules(args.rules)
    try:
        snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot), page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1

    controllers = [d.strip() for d in (args.controller or "").split(",") if d.strip()] or None
    contract = build_contract(snap, rules, controller_designators=controllers)
    firmware = parse_firmware([args.firmware])
    conflicts = lint_check(contract, firmware)
    # 第三层：快照带 PCB 实测网络（capture --with-pcb 生成）时，加一跳图↔板对账。
    conflicts = conflicts + compare_pcb(snap)

    payload = {
        "schemaVersion": 1,
        "firmwareFiles": args.firmware,
        "macrosScanned": len(firmware),
        "pcbChecked": snap.pcb_available,
        "conflicts": [c.to_dict() for c in conflicts],
        "summary": {
            "macros": len(firmware),
            "errors": sum(1 for c in conflicts if c.severity == "error"),
            "warnings": sum(1 for c in conflicts if c.severity == "warn"),
            "info": sum(1 for c in conflicts if c.severity == "info"),
        },
    }

    if args.json:
        _dump_json(payload, args.json)
    else:
        print(f"扫了 {len(firmware)} 个引脚宏，发现 {len(conflicts)} 条差异")
        for c in conflicts:
            loc = f"{Path(c.file).name}:{c.line}" if c.file else "-"
            print(f"  [{c.severity.upper():5}] {c.code:26} {loc:24} {c.message}")
            if c.fix:
                print(f"          -> {c.fix}")
    if args.markdown:
        _write_conflict_markdown(payload, args.markdown)
        print(f"已写出 {args.markdown}")

    return exit_code_for(conflicts)


def cmd_fix(args: argparse.Namespace) -> int:
    if getattr(args, "list_controllers", False):
        try:
            snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                                 page=args.page)
        except IngestError as exc:
            print(f"[{exc.code}] {exc}", file=sys.stderr)
            return 1
        return _print_controllers(snap)
    rules = _load_rules(args.rules)
    try:
        snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot), page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1

    controllers = [d.strip() for d in (args.controller or "").split(",") if d.strip()] or None
    contract = build_contract(snap, rules, controller_designators=controllers)
    firmware = parse_firmware([args.firmware])
    conflicts = lint_check(contract, firmware)
    patches = fix_plan(conflicts)

    if not patches:
        print("没有可自动修的引脚号；剩下的差异需要人判断（网络名/角色问题）")
        return 0

    print(fix_render_diff(patches))
    if not args.apply:
        print(f"\n共 {len(patches)} 处待改。加 --apply 才会写回文件。")
        return 0

    n = fix_apply(patches)
    print(f"\n已改写 {n} 个文件（{len(patches)} 处）")
    return 0


def _write_conflict_markdown(payload: dict, path: str) -> None:
    lines = ["# 固件-原理图 差异报告", ""]
    s = payload["summary"]
    lines.append(f"- 扫描宏 {s['macros']} 个；错误 {s['errors']}，警告 {s['warnings']}，提示 {s['info']}")
    lines.append("")
    if not payload["conflicts"]:
        lines.append("没有发现差异。")
    else:
        lines.append("| 级别 | 代码 | 位置 | 宏 | 说明 | 修法 |")
        lines.append("|---|---|---|---|---|---|")
        for c in payload["conflicts"]:
            loc = f"{Path(c['file']).name}:{c['line']}" if c["file"] else "-"
            lines.append(
                f"| {c['severity']} | {c['code']} | {loc} | {c['macro'] or '-'} | {c['message']} | {c['fix']} |"
            )
    lines.append("")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def cmd_render(args: argparse.Namespace) -> int:
    doc = json.loads(Path(args.contract).read_text(encoding="utf-8"))
    from .contract import (
        Contract,
        Controller,
        ControllerPin,
        Issue,
        Signal,
        SignalEndpoint,
    )

    contract = Contract(
        schema_version=doc.get("schemaVersion", 1),
        generated_at=doc.get("generatedAt", "-"),
        source=doc.get("source", {}),
        controllers=[
            Controller(
                designator=c["designator"],
                name=c.get("name", ""),
                footprint=c.get("footprint", ""),
                supplier_id=c.get("supplierId", ""),
                pins=[
                    ControllerPin(
                        number=p["number"],
                        name=p.get("name", ""),
                        net=p.get("net"),
                        role=p.get("role", "unknown"),
                        role_reason=p.get("roleReason", ""),
                        firmware_pin=p.get("firmwarePin"),
                        firmware_rule=p.get("firmwareRule", ""),
                        reserved_reason=p.get("reservedReason"),
                        assignable=bool(p.get("assignable")),
                    )
                    for p in c.get("pins", [])
                ],
            )
            for c in doc.get("controllers", [])
        ],
        signals=[
            Signal(
                net=s["net"],
                endpoints=[SignalEndpoint(**e) for e in s.get("endpoints", [])],
                controllers=[(c["designator"], c["pin"], c.get("firmwarePin")) for c in s.get("controllers", [])],
                direction=s.get("direction", "unknown"),
                direction_confidence=s.get("directionConfidence", "none"),
                direction_reason=s.get("directionReason", ""),
            )
            for s in doc.get("signals", [])
        ],
        issues=[Issue(**i) for i in doc.get("issues", [])],
        unresolved=list(doc.get("unresolved", [])),
    )

    if args.format == "md":
        text = render_markdown(contract)
    elif args.format == "c":
        text = render_header(contract, prefix=args.prefix, rules_sha="-", filename="board_pins.h")
    else:
        text = render_platformio(contract, board=args.pio_board, env=args.pio_env)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"已写出 {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    """两个快照的变更清单：回答"这次改版动了什么"。0 无变更，2 有变更。"""
    try:
        old = load_snapshot(args.snapshot_old, project=args.project or _default_project(args.snapshot_old))
        new = load_snapshot(args.snapshot_new, project=args.project or _default_project(args.snapshot_new))
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1

    changes = diff_snapshots(old, new)
    payload = {
        "schemaVersion": 1,
        "old": {"source": old.raw.get("source"), "capturedAt": old.captured_at},
        "new": {"source": new.raw.get("source"), "capturedAt": new.captured_at},
        "changes": [c.to_dict() for c in changes],
        "summary": {
            "total": len(changes),
            "pinNetChanged": sum(1 for c in changes if c.code == "PIN_NET_CHANGED"),
            "compAdded": sum(1 for c in changes if c.code == "COMP_ADDED"),
            "compRemoved": sum(1 for c in changes if c.code == "COMP_REMOVED"),
        },
    }

    if args.json:
        _dump_json(payload, args.json)
    if not changes:
        print("两个快照完全一致，没有变更。")
        return 0
    print(f"共 {len(changes)} 处变更：")
    for c in changes:
        print(f"  {c.code:16} {c.message}")
    if args.markdown:
        lines = ["# 原理图改版变更清单", "", "| 变更 | 说明 |", "|---|---|"]
        for c in changes:
            lines.append(f"| {c.code} | {c.message} |")
        Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"已写出 {args.markdown}")
    return 2


def cmd_explain(args: argparse.Namespace) -> int:
    """把 check 报告交给指定厂商的模型逐条解释，输出存档供兼容性实测核对。"""
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    if getattr(args, "offline", False):
        record = run_offline(report)  # 不联网、不需要 key 的兜底通道
    else:
        try:
            record = run_explain(
                report, args.llm,
                base_url=args.base_url, model=args.model, api_key_env=args.api_key_env,
            )
        except (ValueError, RuntimeError) as exc:
            print(f"[explain] {exc}", file=sys.stderr)
            return 1

    record["report"] = args.report
    record["generatedAt"] = __import__("datetime").datetime.now().isoformat(timespec="seconds")
    body = (
        f"# LLM 冲突解释 —— {record['vendor']} / {record['model']}\n\n"
        f"- 输入报告：{args.report}\n"
        f"- 冲突条数：{record['conflicts']}\n"
        f"- API 返回模型版本：{record.get('responseModel', '-')}\n"
        f"- 时间：{record['generatedAt']}\n\n"
        f"## 模型输出\n\n{record['answer']}\n"
    )
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8")
        print(f"已写出 {out}")
    else:
        sys.stdout.write(body)
    print(f"{record['vendor']}/{record['model']} 解释了 {record['conflicts']} 条冲突")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pincontract",
        description="固件-硬件引脚契约生成器：从嘉立创EDA原理图网表生成固件头文件，并反查漂移。",
    )
    p.add_argument("--version", action="version", version=f"pincontract {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("snapshot", help="easyeda sch read 输出的 JSON 文件")
        sp.add_argument("--rules", help="引脚规则表（默认 fixtures/pin-rules.json）")
        sp.add_argument("--controller", help="只处理这些位号，逗号分隔，如 U1,U2")
        sp.add_argument("--project", help="覆盖快照里的工程名（用于头部溯源信息）")
        sp.add_argument("--page", help="覆盖快照里的图页名")
        sp.add_argument("--list-controllers", dest="list_controllers", action="store_true",
                        help="只列出快照里识别到的候选主控，供 --controller 选位号")

    g = sub.add_parser("gen", help="生成 C 头文件 / 契约 JSON / 说明文档")
    common(g)
    g.add_argument("-o", "--out", help="C 头文件输出路径；省略则打到 stdout")
    g.add_argument("--json", help="契约 JSON 输出路径")
    g.add_argument("--markdown", help="Markdown 引脚表输出路径")
    g.add_argument("--pio", help="PlatformIO 片段输出路径")
    g.add_argument("--pio-board", default="BOARD_ID", help="PlatformIO board 值")
    g.add_argument("--pio-env", default="app", help="PlatformIO env 名")
    g.add_argument("--prefix", default="BOARD_", help="宏前缀，默认 BOARD_")
    g.add_argument("--family", choices=["esp32", "stm32"], default="esp32", help="芯片家族；stm32 时配合 --hal 输出 HAL 宏")
    g.add_argument("--hal", help="STM32 HAL 片段输出路径（需 --family stm32）")
    g.set_defaults(func=cmd_gen)

    c = sub.add_parser("check", help="用固件里的宏反查原理图，报漂移")
    common(c)
    c.add_argument("--firmware", required=True, help="固件源码目录或单个 .h/.c 文件")
    c.add_argument("--json", help="差异报告 JSON 输出路径")
    c.add_argument("--markdown", help="差异报告 Markdown 输出路径")
    c.set_defaults(func=cmd_check)

    x = sub.add_parser("fix", help="把引脚号写错的宏就地改对（默认只打印 diff）")
    common(x)
    x.add_argument("--firmware", required=True, help="固件源码目录或单个 .h/.c 文件")
    x.add_argument("--apply", action="store_true", help="真的写回文件；不加只打印 diff")
    x.set_defaults(func=cmd_fix)

    r = sub.add_parser("render", help="把已有契约 JSON 渲染成文档")
    r.add_argument("contract", help="契约 JSON 文件")
    r.add_argument("--format", choices=["md", "c", "pio"], default="md")
    r.add_argument("-o", "--out", help="输出路径；省略则打到 stdout")
    r.add_argument("--prefix", default="BOARD_")
    r.add_argument("--pio-board", default="BOARD_ID")
    r.add_argument("--pio-env", default="app")
    r.set_defaults(func=cmd_render)

    e = sub.add_parser("explain", help="让指定厂商的大模型解释 check 报告（兼容性实测用）")
    e.add_argument("report", help="check --json 产出的差异报告")
    e.add_argument("--llm", default="deepseek",
                   help=f"厂商预设：{', '.join(VENDORS)} 或 custom（默认 deepseek）")
    e.add_argument("-o", "--out", help="解释结果 Markdown 输出路径")
    e.add_argument("--base-url", help="custom：OpenAI 兼容接口地址")
    e.add_argument("--model", help="覆盖预设里的模型名")
    e.add_argument("--api-key-env", help="覆盖预设里的 key 环境变量名")
    e.add_argument("--offline", action="store_true",
                   help="不联网：模板逐条拼接解释，无需 API key（评委裸跑用）")
    d2 = sub.add_parser("diff", help="对比两个快照，列出改版变更清单")
    d2.add_argument("snapshot_old", help="改版前的快照 JSON")
    d2.add_argument("snapshot_new", help="改版后的快照 JSON")
    d2.add_argument("--project", help="覆盖两个快照里的工程名")
    d2.add_argument("--json", help="变更清单 JSON 输出路径")
    d2.add_argument("--markdown", help="变更清单 Markdown 输出路径")
    d2.set_defaults(func=cmd_diff)

    e.set_defaults(func=cmd_explain)
    return p


def _force_utf8() -> None:
    """Windows 控制台默认 GBK，中文提示会变乱码；统一改成 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8()
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())