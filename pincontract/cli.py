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
import re
import sys
from pathlib import Path

from . import __version__
from .contract import RuleSet, build_contract
from .header import build_header_contract, is_header_port
from .emit.header_c import render_header_c, render_header_markdown
from .emit import render_header, render_markdown, render_platformio, rule_sha256
from .emit.stm32 import render_stm32_hal
from .ingest import load_snapshot
from .explain import VENDORS, run_explain, run_offline
from .fix import apply as fix_apply
from .fix import render_unified as fix_render_unified
from .fix import plan as fix_plan
from .fix import render_diff as fix_render_diff
from .lint import check as lint_check
from .lint import ScanProblem, scan_firmware
from .lint import conflict_source
from .pcbcheck import compare_pcb
from .schdiff import diff_snapshots
from . import baseline as baseline_mod
from . import impact as impact_mod
from . import selfcheck as selfcheck_mod
from . import report_html as html_mod
from . import history as history_mod
from . import errors as errors_mod
from . import evidence as evidence_mod
from .model import IngestError
from . import mdtext
from . import compat as compat_mod
from . import plan as plan_mod
from . import erc as erc_mod

# 规则表默认位置：优先仓库里的 fixtures（开发时改了立刻生效），
# 找不到就退回包内自带的副本——否则 pip 装完之后在任意目录运行都报"规则表不存在"。
_PKG_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES = _PKG_ROOT / "fixtures" / "pin-rules.json"
_BUILTIN_RULES = Path(__file__).resolve().parent / "data" / "pin-rules.json"


def _resolve_rules(path: str | None) -> Path:
    if path:
        return Path(path)
    if DEFAULT_RULES.exists():
        return DEFAULT_RULES
    return _BUILTIN_RULES


def _display_path(p: Path) -> str:
    """把头文件 banner 里的路径显示成仓库相对形式，避免绝对路径泄漏到产物与视频里。"""
    try:
        return p.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (ValueError, OSError):
        return p.name


def _parse_defines(args: argparse.Namespace) -> dict[str, str]:
    """把 --define KEY=VAL 解析成 dict，供 lint 的 #if 求值。

    写法容错：--define BOARD_REV=2 或 --define BOARD_REV（后者记成 1）。
    格式不对时退出 2 并说清是哪一个，不静默忽略——静默忽略等于分支永远求不出，
    用户以为指定了版本，报告却还是"条件定义"。
    """
    out: dict[str, str] = {}
    for raw in getattr(args, "define", None) or []:
        text = str(raw).strip()
        if not text:
            continue
        if "=" in text:
            key, val = text.split("=", 1)
        else:
            key, val = text, "1"
        key, val = key.strip(), val.strip()
        if not key or not re.fullmatch(r"[A-Za-z_]\w*", key):
            raise SystemExit(f"--define 的宏名不合法：{raw!r}（要写成 KEY=VAL）")
        out[key] = val or "1"
    return out


def _parse_excludes(args: argparse.Namespace) -> list[str]:
    """把 --exclude 解析成目录名列表，交给 lint 的目录剪枝。

    只认目录名（不是路径），因为剪枝发生在 os.walk 进入之前，那时手里只有
    目录名。给绝对路径不会报错，但也不会命中——所以在 help 里写明。
    """
    out: list[str] = []
    for raw in getattr(args, "exclude", None) or []:
        name = str(raw).strip().strip("/\\")
        if not name:
            continue
        if "/" in name or "\\" in name:
            # 用 2 而不是默认的 1：这是用法错误，和「跑完了但有差异」（1/2/3 各有含义）
            # 必须分开，CI 才不会把敲错参数当成"检查发现问题"。
            print(f"--exclude 只收目录名，不收路径：{raw!r}（如 --exclude libdeps）", file=sys.stderr)
            raise SystemExit(2)
        out.append(name)
    return out


def _load_rules(path: str | None) -> RuleSet:
    p = _resolve_rules(path)
    if not p.exists():
        raise SystemExit(f"规则表不存在：{p}（用 --rules 指定一个 JSON 规则表）")
    if p.is_dir():
        raise SystemExit(f"--rules 指的是目录，不是文件：{p}")
    try:
        return RuleSet.load(p)
    except OSError as exc:
        raise SystemExit(f"规则表 {p} 读不了：{exc}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"规则表 {p} 解析失败：{exc}") from exc


def _rules_sha(path: str | None) -> str:
    p = _resolve_rules(path)
    return rule_sha256(str(p)) if p.exists() else "-"


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _plus_days(stamp: str, days: int) -> str:
    """把 ISO 时间串往后推若干天，返回同样格式的串。days<=0 返回空串（不过期）。"""
    if days <= 0:
        return ""
    from datetime import datetime, timedelta, timezone

    try:
        base = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        base = datetime.now(timezone.utc)
    out = (base + timedelta(days=days)).replace(microsecond=0).isoformat()
    return out.replace("+00:00", "Z")


def _default_project(path: str) -> str:
    """没显式给工程名时，用快照文件名当溯源标签，比 'unnamed' 有用。"""
    return Path(path).stem


def _write_text(out: str | Path, text: str) -> bool:
    """写产物统一走这里：路径是目录/没权限/磁盘满都给一句人话，不甩 traceback。

    评审实测过 `pincontract gen case1.json -o <目录>` 直接 PermissionError 抛栈——
    这是 CLI 最不该出现的失败方式。
    """
    p = Path(out)
    try:
        if p.is_dir():
            print(f"输出路径是目录，不是文件：{p}", file=sys.stderr)
            return False
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"写不进 {p}：{exc}", file=sys.stderr)
        return False
    print(f"已写出 {p}")
    return True


def _dump_json(obj, out: str | None) -> bool:
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if out:
        return _write_text(out, text + "\n")
    print(text)
    return True


def _valid_prefix(value: str) -> str:
    """--prefix 校验：必须能拼出合法 C 宏名。

    原来 'my-' 或 '3X_' 这种会一路漏进头文件，产出 #define my-U1_LED_CTRL，
    要等编译器报错才回头查是哪来的。在参数入口就拦下（argparse 退出码 2）。
    """
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise argparse.ArgumentTypeError(
            f"宏前缀 {value!r} 不合法：要字母或下划线开头，只含字母/数字/下划线（如 BOARD_）"
        )
    return value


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
        # 查询类子命令：列出来了就是成功。原来返回 3 与 fix dry-run 的
        # "有待改补丁"撞码，CI 没法把两种含义分开。
        return 0
    print(f"识别到 {len(rows)} 个候选主控：")
    for c in rows:
        # sch read 的 name 常是 ={Manufacturer Part} 占位符（真名在 sch list 里，
        # capture 会回填）。裸看快照时退回封装名，别让用户对着占位符发愣。
        label = c.name
        if not label or label.startswith("={"):
            label = c.footprint or "（名称未回填，跑 pincontract capture 可取真名）"
        print(f"  {c.designator:6} {len(c.pins):3} 脚  {label}")
    return 0


def cmd_gen(args: argparse.Namespace) -> int:
    # --hal 是 STM32 HAL 片段，--family 还是默认的 esp32 时静默忽略过（评审踩过），
    # 用户以为写出了 HAL 文件，其实什么也没有。直接说清楚。
    if args.hal and args.family != "stm32":
        print("--hal 只在 --family stm32 时生效；当前 --family 是 {}".format(args.family),
              file=sys.stderr)
        return 1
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
        rules_path=_display_path(_resolve_rules(rules_path)),
    )
    if args.out:
        if not _write_text(args.out, header):
            return 1
        print(f"  头文件 {len(header.splitlines())} 行")
    else:
        sys.stdout.write(header)

    if args.json and not _dump_json(doc, args.json):
        return 1
    if args.markdown and not _write_text(args.markdown, render_markdown(contract)):
        return 1
    if args.pio and not _write_text(
        args.pio,
        render_platformio(contract, board=args.pio_board, env=args.pio_env, prefix=args.prefix),
    ):
        return 1

    if args.zephyr:
        from .emit.firmware import render_zephyr_overlay
        if not _write_text(args.zephyr, render_zephyr_overlay(contract, prefix=args.prefix)):
            return 1
    if args.arduino:
        from .emit.firmware import render_arduino_pins
        if not _write_text(
            args.arduino,
            render_arduino_pins(contract, prefix=args.prefix, filename=Path(args.arduino).name),
        ):
            return 1

    if args.html:
        page = html_mod.render_html(
            doc,
            title=f"引脚契约 · {doc['source'].get('project') or '-'}",
            rules_sha=_rules_sha(rules_path),
            version=__version__,
        )
        if not _write_text(args.html, page):
            return 1

    if args.family == "stm32" and args.hal:
        hal = render_stm32_hal(contract, prefix=args.prefix, hal_include=getattr(args, "hal_include", None))
        if not _write_text(args.hal, hal):
            return 1
        print(f"  STM32 HAL 片段 {len(hal.splitlines())} 行）")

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


def cmd_header(args: argparse.Namespace) -> int:
    """排针侧契约：载板/扩展板板上没有主控，交付物是接线表而不是引脚宏。

    为什么不并进 gen：gen 的产物是"某个脚 = 某个固件引脚号"，前提是主控在板上。
    载板的排针脚名是纯数字序号，没有 IO 语义，硬套只会产出没人能用的宏，还会把
    "这块板根本没有主控"糊过去。这里给的是"这根网络落在哪个排针脚、方向是什么、
    板内又接了谁"，脚号留给对接方按自己的主控去定。
    """
    rules = _load_rules(args.rules)
    try:
        snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                             page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1

    if getattr(args, "list_ports", False):
        found = [c for c in snap.components if is_header_port(c)]
        if not found:
            print("没有自动识别到排针/连接器。用 --port 显式指定位号。", file=sys.stderr)
            return 0
        print(f"识别到 {len(found)} 个排针/连接器：")
        for c in sorted(found, key=lambda c: c.designator):
            print(f"  {c.designator:<8}{len(c.pins):>3} 脚  {c.footprint or c.name or '-'}")
        return 0

    ports = [d.strip() for d in (args.port or "").split(",") if d.strip()] or None
    contract = build_header_contract(snap, rules, ports=ports)
    doc = contract.to_dict()
    s = doc["summary"]

    # 有 error 就不出文件。--port 打错时以前照样吐一份"排针 0｜对外信号 0"的头文件，
    # 退出码 2 但文件已经落盘，CI 里只看文件的人会以为这块板真的没有对外信号。
    if s["errors"]:
        print(
            f"排针 {s['ports']}｜脚位 {s['portPins']}｜对外信号 {s['signalNets']}"
            f"｜可达 {s['reachableNets']}｜板内自足 {s['internalNets']}"
            f"｜错误 {s['errors']}｜警告 {s['warnings']}",
            file=sys.stderr,
        )
        for issue in doc["issues"]:
            level = "ERROR" if issue["severity"] == "error" else "WARN "
            print(f"  {level} {issue['code']} {issue['subject']}: {issue['message']}", file=sys.stderr)
        print("  有错误，未生成头文件。", file=sys.stderr)
        return 2

    header = render_header_c(contract, filename=Path(args.out).name if args.out else "board_header.h")
    if args.out:
        if not _write_text(args.out, header):
            return 1
        print(f"  头文件 {len(header.splitlines())} 行")
    else:
        sys.stdout.write(header)

    if args.json and not _dump_json(doc, args.json):
        return 1
    if args.markdown and not _write_text(args.markdown, render_header_markdown(contract)):
        return 1

    print(
        f"排针 {s['ports']}｜脚位 {s['portPins']}｜对外信号 {s['signalNets']}"
        f"｜可达 {s['reachableNets']}｜板内自足 {s['internalNets']}"
        f"｜错误 {s['errors']}｜警告 {s['warnings']}",
        file=sys.stderr,
    )
    for issue in doc["issues"]:
        if issue["severity"] == "error":
            print(f"  ERROR {issue['code']} {issue['subject']}: {issue['message']}", file=sys.stderr)
        elif issue["severity"] == "warn":
            print(f"  WARN  {issue['code']} {issue['subject']}: {issue['message']}", file=sys.stderr)
    return 2 if s["errors"] else 0


def exit_code_for(conflicts, *, strict: bool = False) -> int:
    """0 = 无 error，2 = 有 error。

    默认 warn/info 不影响退出码，避免把 CI 卡在提示上；--strict 时 warn 也当失败，
    适合"新板必须零告警"的场合。
    """
    if any(c.severity == "error" for c in conflicts):
        return 2
    if strict and any(c.severity == "warn" for c in conflicts):
        return 2
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    if getattr(args, "watch", False):
        return _check_watch(args)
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

    # 先扫固件。扫不动就当场失败——路径写错、空文件、二进制文件都曾静默 exit 0，
    # CI 里看着全绿其实一个宏都没校验，这是这套工具最危险的失败方式。
    if not args.firmware:
        print("check 需要 --firmware（固件源码目录或文件）", file=sys.stderr)
        return 1
    scan = scan_firmware([args.firmware], defines=_parse_defines(args),
                                exclude=_parse_excludes(args))
    strict = bool(getattr(args, "strict", False))
    if not scan.ok and (scan.problems or strict):
        payload = {
            "schemaVersion": 1,
            "firmwareFiles": args.firmware,
            "macrosScanned": 0,
            "pcbChecked": snap.pcb_available,
            "problems": [p.to_dict() for p in scan.problems],
            "notes": scan.notes,
            "conflicts": [],
            "summary": {"macros": 0, "errors": 0, "warnings": 0, "info": 0},
        }
        if args.json:
            if not _dump_json(payload, args.json):
                return 1
        print(f"固件没扫成功，未做校验（{len(scan.problems)} 个问题）：", file=sys.stderr)
        for p in scan.problems:
            print(f"  [{p.code}] {p.path}：{p.reason}", file=sys.stderr)
        for note in scan.notes:
            print(f"  注意 {note}", file=sys.stderr)
        return 1

    # firmware_read 让 lint 知道"到底有没有读到固件"：0 个宏时它不会把每条
    # 信号都算成「固件里没有对应宏」——那是没查，不是结论。
    conflicts = lint_check(contract, scan.pins, prefix=args.prefix, strict=strict,
                           firmware_read=bool(scan.pins))
    # 第三层：快照带 PCB 实测网络（capture --with-pcb 生成）时，加一跳图↔板对账。
    conflicts = conflicts + compare_pcb(snap)

    # 先落基线（如果要求写），再按基线过滤。写基线记的是"全量"，
    # 不是"上次基线之外的那部分"——否则基线会一层套一层，永远收敛不了。
    conflicts, baseline_info = _apply_baseline(
        conflicts,
        args,
        {"project": snap.project, "page": snap.page, "firmware": str(args.firmware)},
    )
    if conflicts is None:
        return 1

    payload = {
        "schemaVersion": 1,
        "firmwareFiles": args.firmware,
        "macrosScanned": len(scan.pins),
        "pcbChecked": snap.pcb_available,
        "problems": [p.to_dict() for p in scan.problems],
        "notes": scan.notes,
        "conflicts": [c.to_dict() for c in conflicts],
        "summary": {
            "macros": len(scan.pins),
            "errors": sum(1 for c in conflicts if c.severity == "error"),
            "warnings": sum(1 for c in conflicts if c.severity == "warn"),
            "info": sum(1 for c in conflicts if c.severity == "info"),
        },
    }
    if baseline_info:
        payload["baseline"] = baseline_info

    if args.json:
        if not _dump_json(payload, args.json):
            return 1
    else:
        if scan.pins:
            print(f"扫了 {len(scan.pins)} 个引脚宏，发现 {len(conflicts)} 条差异")
        elif conflicts:
            # 0 个宏的时候"发现 N 条差异"有一半是假的：固件一条都没比对。
            # 但剩下的冲突是真的（图板对账 / 契约规则都不经过固件）。只说
            # "图板对账"会把契约错误也盖进去，按来源分流后再说。
            srcs: dict[str, int] = {}
            for c in conflicts:
                src = conflict_source(c.code)
                srcs[src] = srcs.get(src, 0) + 1
            if len(srcs) == 1:
                kind = {"pcb": "图板对账", "contract": "契约规则"}[next(iter(srcs))]
                print(f"扫到 0 个引脚宏（固件侧没有核对）；另有 {len(conflicts)} 条{kind}差异")
            else:
                kind_of = {"pcb": "图板对账", "contract": "契约规则", "firmware": "固件"}
                detail = "、".join("{} {} 条".format(kind_of.get(k, k), n) for k, n in srcs.items())
                print(f"扫到 0 个引脚宏（固件侧没有核对）；另有 {len(conflicts)} 条差异（{detail}）")
        else:
            print("扫到 0 个引脚宏，这次一条差异都没比对")
        for c in conflicts:
            loc = f"{Path(c.file).name}:{c.line}" if c.file else "-"
            print(f"  [{c.severity.upper():5}] {c.code:26} {loc:24} {c.message}")
            if c.fix:
                print(f"          -> {c.fix}")
    for note in scan.notes:
        print(f"  注意 {note}", file=sys.stderr)
    if args.markdown:
        if not _write_text(args.markdown, _conflict_markdown(payload)):
            return 1
    if args.html:
        page = html_mod.render_html(
            {
                "source": {"project": snap.project, "page": snap.page},
                "generatedAt": _now_iso(),
                "controllers": [c.to_dict() for c in contract.controllers],
                "signals": [s.to_dict() for s in contract.signals],
                "issues": [i.to_dict() for i in contract.issues],
                "unresolved": contract.unresolved,
                "summary": {
                    "controllers": len(contract.controllers),
                    "assignablePins": sum(1 for c in contract.controllers for p in c.pins if p.assignable),
                    "signals": len(contract.signals),
                    "sparePins": sum(1 for c in contract.controllers for p in c.pins if p.spare),
                },
            },
            title=f"引脚契约看板 · {snap.project or '-'}",
            rules_sha=_rules_sha(args.rules),
            version=__version__,
            conflicts=payload["conflicts"],
            firmware=str(args.firmware),
            # 空宏判定在下面才 return 1，但页面可能已经写出去了；这里按
            # "到底有没有真读到宏"标状态，别让 0 条冲突冒充"查过且干净"。
            firmware_scanned=True if scan.pins else False,
            firmware_note=None if scan.pins else "扫到 0 个引脚宏，固件侧没有核对",
        )
        if not _write_text(args.html, page):
            return 1

    # 一个宏都没扫到 → 失败。空文件/二进制文件已经在上面的 problems 里挡掉，
    # 这里兜住"路径有效但里面没有 #define"这种半残状态。
    if not scan.pins:
        # 整份工程都是 NXP 数字端口（GPIO1 + 4U）时，一个宏都收不上来是设计如此，
        # 不是路径写错了。别让用户照着"检查路径"去排查一个不存在的问题。
        if any("端口是数字实例" in n for n in scan.notes):
            print(
                "没扫到任何引脚宏：这份固件的引脚写成了「数字端口实例 + 脚号」两半"
                "（如 GPIO1 + 4U），本工具还没有该家族的脚名规则，两半都没有当引脚扫描。"
                "这次校验没有意义。",
                file=sys.stderr,
            )
        elif any("端口是别名" in n for n in scan.notes):
            # ModusToolbox / 各家 BSP：端口是 CYBSP_LED_PORT 这种板级别名，
            # 定义在别的文件里。只认脚号半边会报「应写 PA5，固件写的是 5」——
            # 照着改反而编不过，所以整对撤下，并在这里直说是哪种情况。
            print(
                "没扫到任何引脚宏：这份固件的引脚写成了「端口别名 + 脚号」两半"
                "（如 CYBSP_LED_PORT + 5），别名定义不在被扫描的源码里，"
                "本工具不做跨文件宏展开，两半都没有当引脚扫描。这次校验没有意义。",
                file=sys.stderr,
            )
        else:
            print("没扫到任何引脚宏，这次校验没有意义（检查路径是否指对了源码目录）", file=sys.stderr)
        return 1
    return exit_code_for(conflicts, strict=strict)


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

    if not args.firmware:
        print("fix 需要 --firmware（固件源码目录或文件）", file=sys.stderr)
        return 1
    scan = scan_firmware([args.firmware], defines=_parse_defines(args),
                                exclude=_parse_excludes(args))
    if scan.ok and not scan.pins:
        # 目录指对了但一个宏都没认出来：跟 check / impact 同一个口径。
        # 否则 fix 会照着空宏表算出"没有可修项"，再退 0——等于说"修好了"。
        scan.problems.append(ScanProblem(
            str(args.firmware),
            "FIRMWARE_NO_PINS",
            "扫到 0 个引脚宏（路径指对了但没有认得的 #define，检查宏名与写法）",
        ))
    if scan.problems:
        print(f"固件没扫成功，未做修复（{len(scan.problems)} 个问题）：", file=sys.stderr)
        for p in scan.problems:
            print(f"  [{p.code}] {p.path}：{p.reason}", file=sys.stderr)
        return 1

    conflicts = lint_check(contract, scan.pins, prefix=args.prefix,
                           strict=bool(getattr(args, "strict", False)),
                           firmware_read=bool(scan.pins))
    conflicts, baseline_info = _apply_baseline(
        conflicts,
        args,
        {"project": snap.project, "page": snap.page, "firmware": str(args.firmware)},
    )
    if conflicts is None:
        return 1
    patches = fix_plan(conflicts)

    if not patches:
        # 没有可自动修的行，不等于"没问题"：error 级差异还在那儿，
        # 返回 0 会让 CI 把"没人能修"当成"修好了"（评审实测到的假绿）。
        errors = [c for c in conflicts if c.severity == "error"]
        if errors:
            print(f"没有可自动修的引脚号，但还有 {len(errors)} 条 error 级差异需要人判断：",
                  file=sys.stderr)
            for c in errors:
                print(f"  [{c.code}] {c.message}", file=sys.stderr)
            return 2
        if getattr(args, "strict", False):
            warns = [c for c in conflicts if c.severity == "warn"]
            if warns:
                print(f"--strict：{len(warns)} 条 warn 也按失败算（fix --strict 的承诺）", file=sys.stderr)
                return 2
        print("没有可自动修的引脚号；剩下的差异需要人判断（网络名/角色问题）")
        return 0

    print(fix_render_diff(patches))
    if getattr(args, "patch", None):
        # 输出补丁模式：只产 diff 文件，绝不碰源码。
        # 给"我在 PR 里改，不想让工具直接写我工作区"的人用。
        text = fix_render_unified(patches, root=Path(args.firmware).parent if Path(args.firmware).is_file() else Path(args.firmware))
        # 补丁必须用 \n 落盘：write_text 在 Windows 会把 \n 翻成 \r\n，
        # 于是 diff 里每行都带 \r，git apply 直接判定 patch does not apply（实测）。
        target = Path(args.patch)
        try:
            if target.is_dir():
                print(f"输出路径是目录，不是文件：{target}", file=sys.stderr)
                return 1
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8"))
        except OSError as exc:
            print(f"写不进 {target}：{exc}", file=sys.stderr)
            return 1
        print(f"已写出 {target}")
        print(f"共 {len(patches)} 处改动已写进补丁；用 git apply 或 patch -p1 打上。")
        # 补丁只覆盖可自动修的引脚号。剩下那些（网络名/角色/保留脚）还在，
        # 这里返回 0 就等于让 CI 把"还有 error"当成"修好了"——和 --apply 口径对齐。
        patched = {p.macro for p in patches}
        left = [c for c in conflicts if c.severity == "error" and c.macro not in patched]
        if left:
            print(f"\n补丁之外还有 {len(left)} 条 error 需要人判断：", file=sys.stderr)
            for c in left:
                print(f"  [{c.code}] {c.message}", file=sys.stderr)
            return 2
        return 0
    if not args.apply:
        # dry-run 用 3 而不是 0：CI 里"有东西待改"和"干净"必须能分开，
        # 原来两者都返回 0，等于把待办静默吞掉。
        print(f"\n共 {len(patches)} 处待改。加 --apply 才会写回文件。")
        return 3

    result = fix_apply(patches, backup_dir=getattr(args, "backup_dir", None))
    print(f"\n已改写 {result.files} 个文件（{result.applied} 处）")
    for skipped in result.skipped:
        print(f"  跳过 {skipped}", file=sys.stderr)
    for bad in result.mismatched:
        print(f"  自检不符 {bad}", file=sys.stderr)

    # 改完复验：写回成功不代表差异消失（比如同一只脚还有别的错）。
    rescan = scan_firmware([args.firmware], defines=_parse_defines(args),
                                exclude=_parse_excludes(args))
    after = lint_check(contract, rescan.pins, prefix=args.prefix, firmware_read=bool(rescan.pins),
                       strict=bool(getattr(args, "strict", False)))
    remaining = sum(1 for c in after if c.severity == "error")
    strict_warns = (sum(1 for c in after if c.severity == "warn")
                    if getattr(args, "strict", False) else 0)
    tail = f"，{strict_warns} 条 warn（--strict 也算失败）" if strict_warns else ""
    print(f"复验：剩余 {remaining} 条 error{tail}")
    # 计划了 N 处但一处都没落地（行号漂了/写不进去）不能报成功
    if result.applied == 0:
        print("一处也没写成功，别当已修复", file=sys.stderr)
        return 2
    if result.mismatched:
        print(f"有 {len(result.mismatched)} 处写完自检不符，回去看文件再判断", file=sys.stderr)
        return 2
    return 0 if remaining == 0 and strict_warns == 0 else 2


def _conflict_markdown(payload: dict) -> str:
    lines = ["# 固件-原理图 差异报告", ""]
    s = payload["summary"]
    conflicts = payload["conflicts"]
    if not s["macros"]:
        # 一个宏都没读到时，"错误 0 / 警告 0"跟"查过且干净"长得一样。
        # 但这时还剩下的冲突只有图板对账那一类——它们靠 PCB 快照算，与固件无关，
        # 不能跟着"固件侧没核对"一起藏掉（前端终端与 JSON 都还列着）。
        lines.append("- **扫描宏 0 个：固件侧没有核对，下面不能当成「没有差异」。**")
        lines.append("")
    else:
        lines.append(f"- 扫描宏 {s['macros']} 个；错误 {s['errors']}，警告 {s['warnings']}，提示 {s['info']}")
        lines.append("")
    if not conflicts:
        lines.append("没有可比对的宏。" if not s["macros"] else "没有发现差异。")
        lines.append("")
        return "\n".join(lines)
    else:
        if not s["macros"]:
            srcs: dict[str, int] = {}
            for c in payload["conflicts"]:
                src = conflict_source(c["code"])
                srcs[src] = srcs.get(src, 0) + 1
            if len(srcs) == 1:
                only = next(iter(srcs))
                if only == "pcb":
                    lines.append("下面是图板对账的差异（靠 PCB 快照算出来，与固件无关）：")
                else:
                    lines.append("下面是契约规则的差异（契约生成阶段判出来的，与固件和 PCB 都无关）：")
            else:
                lines.append("下面是与固件无关的差异（图板对账 + 契约规则）：")
            lines.append("")
        lines.append("| 级别 | 代码 | 位置 | 宏 | 说明 | 修法 |")
        lines.append("|---|---|---|---|---|---|")
        for c in payload["conflicts"]:
            loc = f"{Path(c['file']).name}:{c['line']}" if c["file"] else "-"
            lines.append(
                "| " + mdtext.cell(c["severity"]) + " | " + mdtext.cell(c["code"]) + " | "
                + mdtext.cell(loc) + " | " + mdtext.cell(c["macro"] or "-") + " | "
                + mdtext.cell(c["message"]) + " | " + mdtext.cell(c["fix"]) + " |"
            )
    lines.append("")
    return "\n".join(lines)


def cmd_rules(args: argparse.Namespace) -> int:
    """rules check / rules init：规则表自检与草案生成。"""
    from . import rules as rules_mod

    path = args.rules or str(_BUILTIN_RULES)
    contract_doc = None
    if getattr(args, "snapshot", None):
        try:
            snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                                 page=args.page)
        except IngestError as exc:
            print(f"[{exc.code}] {exc}", file=sys.stderr)
            return 1
        rules_obj = _load_rules(path)
        controllers = [d.strip() for d in (args.controller or "").split(",") if d.strip()] or None
        contract_doc = build_contract(snap, rules_obj, controller_designators=controllers).to_dict()

    report = rules_mod.check(path, contract=contract_doc)
    if getattr(args, "json", None):
        if not _dump_json(report.to_dict(), args.json):
            return 1
    print(rules_mod.render_report(report))

    if getattr(args, "init", False):
        if contract_doc is None:
            print("rules init 需要 --snapshot（从契约里找没覆盖的脚）", file=sys.stderr)
            return 1
        try:
            existing = RuleSet.load(path)
        except (ValueError, KeyError, TypeError) as exc:
            print(f"规则表读不了，没法判断草案是否重复：{exc}", file=sys.stderr)
            return 1
        drafts = rules_mod.draft_family_rules(contract_doc, existing=existing)
        if not drafts:
            print("\n没有需要补的规则：契约里的脚都能推到编号了。")
            return 0 if not report.errors else 2
        out = getattr(args, "out", None) or str(Path(path).with_name("pin-rules.draft.json"))
        try:
            merged = rules_mod.merge_draft(path, drafts)
        except (OSError, ValueError) as exc:
            print(f"生成草案失败：{exc}", file=sys.stderr)
            return 1
        if not _dump_json(merged, out):
            return 1
        print(f"\n草案 {len(drafts)} 条已写进 {out}；人工核对后再替换原表。")

    return 0 if not report.errors else 2


def cmd_render(args: argparse.Namespace) -> int:
    from .contract import Contract
    from .emit.stm32 import render_stm32_hal

    try:
        doc = json.loads(Path(args.contract).read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"读不到契约文件 {args.contract}：{exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"契约文件不是合法 JSON（{args.contract}）：{exc}", file=sys.stderr)
        return 1
    try:
        contract = Contract.from_dict(doc)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        print(f"契约文件结构不对（{args.contract}）：缺字段或类型不符 —— {exc}", file=sys.stderr)
        return 1

    if args.format == "md":
        text = render_markdown(contract)
    elif args.format == "c":
        text = render_header(contract, prefix=args.prefix, rules_sha="-", filename="board_pins.h")
    elif args.format == "hal":
        text = render_stm32_hal(contract, prefix=args.prefix, hal_include=getattr(args, "hal_include", None))
    elif args.format == "zephyr":
        from .emit.firmware import render_zephyr_overlay
        text = render_zephyr_overlay(contract, prefix=args.prefix)
    elif args.format == "arduino":
        from .emit.firmware import render_arduino_pins
        text = render_arduino_pins(contract, prefix=args.prefix)
    else:
        text = render_platformio(contract, board=args.pio_board, env=args.pio_env, prefix=args.prefix)
    if args.out:
        if not _write_text(args.out, text):
            return 1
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
        if not _dump_json(payload, args.json):
            return 1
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
        if not _write_text(args.markdown, "\n".join(lines) + "\n"):
            return 1
    return 2


def cmd_compat(args: argparse.Namespace) -> int:
    """契约兼容性：比较两份 contract.json 的公开宏面，给 SemVer 建议。"""
    old = _load_contract_file(args.old_contract)
    if old is None:
        return 1
    new = _load_contract_file(args.new_contract)
    if new is None:
        return 1
    report = compat_mod.compare_contracts(old, new, prefix=args.prefix)
    if args.json and not _dump_json(report, args.json):
        return 1
    if args.markdown and not _write_text(
            args.markdown, compat_mod.render_markdown(report, args.current_version)):
        return 1
    if not args.json:
        print(compat_mod.render_markdown(report, args.current_version))
    fail_on = args.fail_on
    if fail_on == "breaking" and report["verdict"] == "BREAKING":
        return 2
    if fail_on == "additive" and report["verdict"] != "PATCH":
        return 2
    if fail_on == "any" and report["verdict"] != "PATCH":
        return 2
    return 0


def _load_contract_file(path: str):
    from .contract import Contract
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"读不到契约文件 {path}：{exc}", file=sys.stderr)
        return None
    except json.JSONDecodeError as exc:
        print(f"契约文件不是合法 JSON（{path}）：{exc}", file=sys.stderr)
        return None
    try:
        return Contract.from_dict(doc)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        print(f"契约文件结构不对（{path}）：缺字段或类型不符 —— {exc}", file=sys.stderr)
        return None


def cmd_plan(args: argparse.Namespace) -> int:
    """引脚规划：在契约空闲脚里按需求挑脚，并写清挑选与排除理由。"""
    rules = _load_rules(args.rules)
    try:
        snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                             page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1
    controllers = [d.strip() for d in (args.controller or "").split(",") if d.strip()] or None
    contract = build_contract(snap, rules, controller_designators=controllers)
    needs = plan_mod.parse_needs(args.need)
    if not needs:
        print("--need 里没有可解析的需求（例：--need LED:2,I2C）", file=sys.stderr)
        return 1
    payload = plan_mod.plan_pins(contract, needs, prefix=args.prefix)
    if args.json and not _dump_json(payload, args.json):
        return 1
    if args.markdown and not _write_text(args.markdown, plan_mod.render_markdown(payload)):
        return 1
    if not args.json:
        print(plan_mod.render_markdown(payload))
    shortage = payload["summary"].get("shortage", 0)
    if shortage > 0:
        if args.strict:
            print(f"严格模式：需求 {payload['summary']['requested']} 只，只分到 "
                  f"{payload['summary']['assigned']} 只，缺 {shortage} 只", file=sys.stderr)
            return 2
        print(f"提示：需求 {payload['summary']['requested']} 只，只分到 "
              f"{payload['summary']['assigned']} 只，缺 {shortage} 只（加 --strict 让不足返回 2）",
              file=sys.stderr)
    return 0


def cmd_erc(args: argparse.Namespace) -> int:
    """电气规则检查（ERC-lite）：LED 限流 / I2C 上拉 / 按键上下拉 / 电源电压。"""
    try:
        snap = load_snapshot(args.snapshot, project=args.project or _default_project(args.snapshot),
                             page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1
    issues = erc_mod.check_erc(snap)
    payload = {
        "schemaVersion": 1,
        "project": snap.project,
        "page": snap.page,
        "issues": [i.to_dict() for i in issues],
        "summary": {
            "errors": sum(1 for i in issues if i.severity == "error"),
            "warnings": sum(1 for i in issues if i.severity == "warn"),
            "total": len(issues),
        },
    }
    if args.json and not _dump_json(payload, args.json):
        return 1
    if args.markdown and not _write_text(args.markdown, erc_mod.render_markdown(payload)):
        return 1
    if not args.json:
        print(erc_mod.render_markdown(payload))
    return 2 if payload["summary"]["errors"] else 0


def cmd_impact(args: argparse.Namespace) -> int:
    rules = _load_rules(args.rules)
    try:
        old_snap = load_snapshot(args.snapshot_old, project=args.project or _default_project(args.snapshot_old),
                                 page=args.page)
        new_snap = load_snapshot(args.snapshot_new, project=args.project or _default_project(args.snapshot_new),
                                 page=args.page)
    except IngestError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 1

    controllers = [d.strip() for d in (args.controller or "").split(",") if d.strip()] or None

    scanned = None
    scan_failed = False
    firmware_note: str | None = None
    if args.firmware:
        scanned = scan_firmware([args.firmware], defines=_parse_defines(args),
                                exclude=_parse_excludes(args))
        # 扫成功但一个宏都没有（目录里有 .h 却全是注释/宏名不是引脚）：check 那边
        # 已经判成失败，这里必须同口径——空列表会让 lint 一条冲突都产不出来，
        # 报告上就变成"改版没有引入新的固件冲突"，比报错更骗人。
        if scanned.ok and not scanned.pins:
            scanned.problems.append(ScanProblem(
                str(args.firmware),
                "FIRMWARE_NO_PINS",
                "扫到 0 个引脚宏（路径指对了但没有认得的 #define，检查宏名与写法）",
            ))
        if not scanned.ok or not scanned.pins:
            # 扫不动就等于没看固件。这时候再说「没有新增冲突」是假的：
            # 一句话是真的干净，一句话是根本没查，长得一样，后果差一版板。
            scan_failed = True
            firmware_note = "；".join(f"[{p.code}] {p.path}：{p.reason}" for p in scanned.problems) or "没读到任何宏"
            print(f"固件没扫成功（{len(scanned.problems)} 个问题），下面的固件侧结论都不可信：", file=sys.stderr)
            for p in scanned.problems:
                print(f"  [{p.code}] {p.path}：{p.reason}", file=sys.stderr)
            for note in scanned.notes:
                print(f"  注意 {note}", file=sys.stderr)

    report = impact_mod.analyse(
        old_snap, new_snap, rules,
        firmware_pins=scanned.pins if scanned else None,
        controller_designators=controllers,
        prefix=args.prefix,
        strict=bool(getattr(args, "strict", False)),
        firmware_scanned=(False if scan_failed else None),
        firmware_note=firmware_note,
    )
    data = report.to_dict()

    if args.json:
        if not _dump_json(data, args.json):
            return 1
    markdown = impact_mod.render_markdown(
        report,
        old_label=Path(args.snapshot_old).name,
        new_label=Path(args.snapshot_new).name,
        firmware=str(args.firmware) if args.firmware else None,
    )
    if args.markdown:
        if not _write_text(args.markdown, markdown):
            return 1
    if args.html:
        new_contract = build_contract(new_snap, rules, controller_designators=controllers)
        doc = new_contract.to_dict()
        page = html_mod.render_html(
            doc,
            title=f"改版影响 · {Path(args.snapshot_old).name} → {Path(args.snapshot_new).name}",
            rules_sha=_rules_sha(args.rules),
            version=__version__,
            conflicts=[c.to_dict() for c in report.new_conflicts],
            # 只给新冲突的话，卡上会是绿色的 0，而下面 markdown 明明列着老账。
            # 老账单独一张卡 + 一节表，别让"这次没新增"看起来像"整块板干净"。
            old_conflicts=[c.to_dict() for c in report.old_conflicts],
            changes=[c.to_dict() for c in report.changes],
            impacts=[i.to_dict() for i in report.impacts],
            # 零变更时 impacts 是空的，光靠它推不出"这是改版页"，卡片标签会
            # 退回"固件冲突"——可这一页明明只算新增。显式认领。
            diff_view=True,
            firmware=str(args.firmware) if args.firmware else None,
            firmware_scanned=report.firmware_scanned,
            firmware_note=report.firmware_note,
        )
        if not _write_text(args.html, page):
            return 1
    if not args.markdown and not args.json:
        print(markdown)
    elif args.json and not args.markdown:
        s = data["summary"]
        line = "改版影响：变更 {} 条｜受影响宏 {} 个｜可自动修 {} 处".format(
            s["changes"], s["affectedMacros"], s["autoFixable"])
        if scan_failed:
            # 摘要行是最容易被复制到 issue 里的一句，这里不许出现"新增冲突 0 条"。
            line += "｜固件侧未核对（没扫成功）"
        elif report.firmware_scanned is None:
            line += "｜未给固件，只有图侧变更"
        else:
            line += "｜新增冲突 {} 条｜改版前已有 {} 条".format(s["newConflicts"], s["preExisting"])
        print(line)

    # 固件没扫成时先交代这一条：退出 1 表示"这份报告不完整"，
    # 跟"扫了且干净"(0)、"扫了有新错"(2) 区分开，CI 才不会把没检查当通过。
    if scan_failed:
        print("这份报告只覆盖图侧变更，固件侧一条都没核对（退出码 1）。", file=sys.stderr)
        return 1

    # 只看"这次改版引入的"：图没动就永远 0，不会因为历史欠债一直红。
    errors = sum(1 for c in report.new_conflicts if c.severity == "error")
    if not errors and getattr(args, "strict", False):
        # 与 check --strict 对齐：改版新引入的 warn 也算失败。
        errors = sum(1 for c in report.new_conflicts if c.severity == "warn")
    return 2 if errors else 0


def _git_commit() -> str:
    """尽量取当前仓库 commit（兼容性实测要记版本对账）；拿不到就给 -。"""
    try:
        import subprocess
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
            cwd=str(Path(__file__).resolve().parent.parent),
        )
        return out.stdout.strip() if out.returncode == 0 else "-"
    except Exception:
        return "-"

def cmd_explain(args: argparse.Namespace) -> int:
    """把 check 报告交给指定厂商的模型逐条解释，输出存档供兼容性实测核对。"""
    try:
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"读不到报告 {args.report}：{exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"报告不是合法 JSON（{args.report}）：{exc}", file=sys.stderr)
        return 1
    if not isinstance(report, dict):
        # 顶层是数组时原来会在取字段处抛 AttributeError: list has no get，
        # 用户看到的是栈而不是"你给的不是 check 报告"。
        print(f"报告顶层不是对象（{args.report}）：拿到的是 {type(report).__name__}，要 pincontract check --json FILE 的产物", file=sys.stderr)
        return 1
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
        f"- 运行版本：pincontract {__version__}（commit {_git_commit()}）\n"
        f"- 时间：{record['generatedAt']}\n\n"
        f"## 模型输出\n\n{record['answer']}\n"
    )
    if args.out:
        if not _write_text(args.out, body):
            return 1
    else:
        sys.stdout.write(body)
    print(f"{record['vendor']}/{record['model']} 解释了 {record['conflicts']} 条冲突")
    return 0


def _baseline_args(sp: argparse.ArgumentParser) -> None:
    """基线相关开关，check 与 fix 共用。

    两个开关的分工要清楚：--baseline 是「读，压掉历史」，
    --write-baseline 是「写，把这批记成历史」。分开是因为写基线是
    一次性的准入动作，之后每次 CI 都只读。
    """
    sp.add_argument("--baseline", help="基线文件（JSON）：其中记录的历史冲突不再报，只报新增")
    sp.add_argument("--write-baseline", dest="write_baseline", metavar="PATH",
                    help="把当前这批冲突写成基线文件（老工程接入时用一次）")
    sp.add_argument("--baseline-reason", dest="baseline_reason", default="",
                    help="写基线时记一句为什么签收（例如「二期改版前存量，已排期」）")
    sp.add_argument("--baseline-days", dest="baseline_days", type=int, default=90,
                    help="写基线时这条豁免的有效天数，默认 90；到点后自动重新报出来。传 0 表示不过期")


def _same_path(a: str, b: str) -> bool:
    """两条路径是不是同一只文件。写基线时用来拦「写这份又读这份」。"""
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return str(a) == str(b)


def _apply_baseline(
    conflicts: list, args: argparse.Namespace, source: dict
) -> tuple[list | None, dict | None]:
    """按 --write-baseline / --baseline 处理冲突，返回（剩下的冲突, payload 里的基线段）。

    第一个返回值为 None 表示"基线这一步就没过"（文件不存在/读不了/写不进），
    调用方直接 return 1。这里不 raise SystemExit：main() 是靠返回码交代结果的，
    库调用方（测试、别的工具）不该被一记异常打断。
    """
    path = getattr(args, "write_baseline", None)
    if path:
        now = _now_iso()
        days = getattr(args, "baseline_days", 90)
        expires = _plus_days(now, days)
        reason = (getattr(args, "baseline_reason", "") or "").strip()
        fresh = baseline_mod.build(
            conflicts, source=source, generated_at=now,
            reason=reason, created_at=now, expires_at=expires,
        )
        if not _dump_json(fresh.to_dict(), path):
            return None, None
        span = f"{expires} 到期" if expires else "不过期"
        print(f"已把当前 {len(fresh)} 条冲突记成基线：{path}（{span}）")
        if not reason:
            print(
                "提示：没写 --baseline-reason。基线是「这些我先认了」，"
                "不写理由，三个月后没人记得为什么放过它。",
                file=sys.stderr,
            )

    # 只写不读：这次照常报全量（人得看见记进去了哪些），不去压它。
    # 两个开关同时给时，读的是磁盘上那份**旧**基线、写的是当前全量——
    # 这样一次命令就能"按老账报、同时把这批签收成新账"，是接入 CI 的常规用法。
    base_path = getattr(args, "baseline", None)
    base = None
    if base_path and path and _same_path(base_path, path):
        # 写进那份又读那份：读到的就是刚记下的账，等于自己把自己压掉，
        # 报 0 条、exit 0，看着比不写基线还干净。这种组合一律只写不读。
        print(
            f"提示：--baseline 与 --write-baseline 指向同一个文件（{base_path}），"
            "这次只写不读（照常报全量）。要按老账报，请换成另一份基线文件。",
            file=sys.stderr,
        )
        base_path = None
    if base_path:
        # 读路径不存在就报错。以前这里有个「刚写过基线就当它存在」的回退：
        # --write-baseline A --baseline B（B 还没生成）会把刚写的 A 当读入基线
        # 压掉当前全部冲突，报 0 条、exit 0——首次接 CI 最常见的假绿。
        try:
            base = baseline_mod.load(base_path)
        except FileNotFoundError:
            print(
                f"基线文件不存在：{base_path}。要用当前结果初始化基线，请只传 --write-baseline，别同时给 --baseline。",
                file=sys.stderr,
            )
            return None, None
        except (OSError, ValueError) as exc:
            print(f"基线文件读不了：{base_path}：{exc}", file=sys.stderr)
            return None, None
    if base is None:
        return list(conflicts), None

    filtered = baseline_mod.filter_conflicts(list(conflicts), base, now=_now_iso())
    info = {
        "file": base_path or path,
        "entries": len(base),
        "suppressed": len(filtered.suppressed),
        "suppressedErrors": sum(1 for c in filtered.suppressed if c.severity == "error"),
        "suppressedWarnings": sum(1 for c in filtered.suppressed if c.severity == "warn"),
        "stale": [e.to_dict() for e in filtered.stale],
        "expired": [e.to_dict() for e in filtered.expired],
    }
    # 压掉不等于没发生：数字照报，人知道柜子里还锁着多少欠条。
    if filtered.suppressed:
        print(
            "基线压掉 {} 条历史冲突（其中 error {} 条）。这些仍然存在，只是这次不拦。".format(
                len(filtered.suppressed), info["suppressedErrors"]
            ),
            file=sys.stderr,
        )
    if filtered.expired:
        # 过期条目重新报出来，得说清楚"这不是新问题，是你自己签的期限到了"。
        print(
            "基线里有 {} 条豁免已过期，这次按未豁免处理（重新计入上面的结果）：".format(
                len(filtered.expired)
            ),
            file=sys.stderr,
        )
        for e in filtered.expired[:10]:
            print(
                f"  {e.code} {e.macro or '-'}：{e.expires_at} 到期"
                + (f"（当初的理由：{e.reason}）" if e.reason else "（当初没写理由）"),
                file=sys.stderr,
            )
        if len(filtered.expired) > 10:
            print(f"  ……还有 {len(filtered.expired) - 10} 条", file=sys.stderr)
        print("  过期是有意的：请复核后要么修掉，要么 --write-baseline 重新签收。", file=sys.stderr)
    if filtered.stale:
        print(f"基线里有 {len(filtered.stale)} 条这次没再出现，可以删掉了：", file=sys.stderr)
        for e in filtered.stale[:10]:
            print(f"  {e.code} {e.macro or '-'}：{e.message[:60]}", file=sys.stderr)
        if len(filtered.stale) > 10:
            print(f"  ……还有 {len(filtered.stale) - 10} 条", file=sys.stderr)
    return filtered.kept, info
def cmd_errors(args: argparse.Namespace) -> int:
    """错误码百科：全部诊断码，或单个码的详解。"""
    if args.code:
        item = errors_mod.find(args.code)
        if item is None:
            print("没有这个错误码：" + args.code, file=sys.stderr)
            return 1
        if args.json:
            return 0 if _dump_json(item, args.json) else 1
        print(errors_mod.render_one(item))
        return 0
    if args.json:
        return 0 if _dump_json(errors_mod.all_codes(), args.json) else 1
    print(errors_mod.render_markdown())
    return 0

def cmd_history(args: argparse.Namespace) -> int:
    """列出 capture 归档过的快照历史（与 diff 互补）。"""
    directory = args.dir or ".pincontract"
    entries = history_mod.load(directory)
    md = history_mod.render_markdown(entries, directory)
    if args.json:
        if not _dump_json({"schemaVersion": 1, "entries": entries}, args.json):
            return 1
    elif args.markdown:
        if not _write_text(args.markdown, md):
            return 1
    else:
        print(md)
    return 0
def cmd_evidence(args: argparse.Namespace) -> int:
    """立项自证：把报名目标逐条对照实现与真跑证据，出 Markdown 报告。"""
    out = args.out
    if out and Path(out).is_dir():
        print("报告路径是目录不是文件：" + str(out), file=sys.stderr)
        return 1
    return evidence_mod.run_evidence(out, quiet=False)
def cmd_mcp(args: argparse.Namespace) -> int:
    """MCP server：stdio 上跑 JSON-RPC，让 Agent 直接调用而不必 shell 出去解析 stdout。

    --selftest 不接客户端跑一遍握手（CI 用），默认进 stdio 主循环。
    """
    from . import mcp_server

    if args.selftest:
        return mcp_server.selftest()
    # stdout 是协议通道，任何 print 都会污染流。_force_utf8 只改编码不改去向，
    # 但工具实现里的 print 必须一个都不能有——这里把 stdout 换成 stderr 兜底。
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        return mcp_server.serve(sys.stdin, real_stdout)
    finally:
        sys.stdout = real_stdout


def cmd_init(args: argparse.Namespace) -> int:
    """在当前目录铺好一套能直接跑的东西：配置 + 规则表副本 + 下一步命令。

    只写不覆盖：已经有 .pincontract.json 时不带 --force 就原样保留并提示，
    免得把用户手调过的配置一次 init 冲掉。
    """
    from . import config as config_mod

    here = Path.cwd()
    cfg_path = here / ".pincontract.json"
    if cfg_path.exists() and not args.force:
        print(f"已存在 {cfg_path.name}，没有覆盖（要重写加 --force）。")
    else:
        data = json.loads(config_mod.render_default())
        data["prefix"] = args.prefix
        if args.firmware:
            data["firmware"] = args.firmware
        # 规则表落到旁边，配置里写相对路径：换机器、换目录都能用。
        src = Path(args.rules) if args.rules else _BUILTIN_RULES
        if not src.is_file():
            print(f"规则表不存在：{src}", file=sys.stderr)
            return 1
        dst = here / "pin-rules.json"
        if dst.exists() and not args.force:
            print(f"已存在 {dst.name}，没有覆盖（要重写加 --force）。")
        else:
            dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        data["rules"] = dst.name
        cfg_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"已写出 {cfg_path.name} 与 {dst.name}")

    print()
    print("下一步：")
    print("  python -m pincontract capture --project <工程名> --out snapshot.json")
    print("  python -m pincontract gen snapshot.json -o board_pins.h")
    fw = args.firmware or "<固件目录>"
    print(f"  python -m pincontract check snapshot.json --firmware {fw}")
    print()
    print("配置里的值会被自动读取，命令行给了就按命令行的来。")
    return 0


def cmd_selfcheck(args: argparse.Namespace) -> int:
    """验收自检：真跑全套案例，逐条断言，出 Markdown 报告。"""
    out = args.out
    if out and Path(out).is_dir():
        print(f"报告路径是目录不是文件：{out}", file=sys.stderr)
        return 1
    rc = selfcheck_mod.run_selfcheck(
        out, with_tests=bool(getattr(args, "with_tests", False))
    )
    if getattr(args, "with_evidence", False):
        # 立项自证默认落到 docs/AI-EVIDENCE.md —— 那是在线页读的同一份文件。
        # 以前写成 out/ai-evidence.md，CI 只校验 docs/ 里那份，于是代码变了、
        # 证据没变，CI 照样绿（评审实测到的假绿）。
        ev_out = getattr(args, "evidence_out", None) or str(
            evidence_mod.ROOT / "docs" / "AI-EVIDENCE.md"
        )
        ev_rc = evidence_mod.run_evidence(ev_out, quiet=False)
        if rc == 0 and ev_rc != 0:
            rc = ev_rc
    return rc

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
    g.add_argument("--html", help="自包含 HTML 看板输出路径（双击就能看，不依赖网络）")
    g.add_argument("--zephyr", help="Zephyr devicetree overlay 片段输出路径")
    g.add_argument("--arduino", help="Arduino pins_arduino.h 风格头文件输出路径")
    g.add_argument("--pio-board", default="BOARD_ID", help="PlatformIO board 值")
    g.add_argument("--pio-env", default="app", help="PlatformIO env 名")
    g.add_argument("--prefix", default="BOARD_", type=_valid_prefix,
                   help="宏前缀，字母或下划线开头（默认 BOARD_）")
    g.add_argument("--family", choices=["esp32", "stm32"], default="esp32", help="芯片家族；stm32 时配合 --hal 输出 HAL 宏")
    g.add_argument("--hal", help="STM32 HAL 片段输出路径（需 --family stm32）")
    g.add_argument("--hal-include", dest="hal_include", default=None,
                   help="HAL 片段 include 的头文件名；默认按主控型号推断，认不出时写 stm32xx_hal.h（不猜系列）")
    g.set_defaults(func=cmd_gen)

    c = sub.add_parser("check", help="用固件里的宏反查原理图，报漂移")
    common(c)
    c.add_argument("--firmware", help="固件源码目录或单个 .h/.c 文件（--list-controllers 时可省）")
    c.add_argument("--prefix", default="BOARD_", type=_valid_prefix,
                   help="宏前缀，字母或下划线开头（默认 BOARD_）")
    c.add_argument("--strict", action="store_true",
                   help="warn 也算失败，且把契约里的 warn（如悬空网络）一并报出")
    c.add_argument("--json", help="差异报告 JSON 输出路径")
    c.add_argument("--markdown", help="差异报告 Markdown 输出路径")
    c.add_argument("--html", help="自包含 HTML 看板输出路径（含差异表）")
    c.add_argument("--define", action="append", metavar="KEY=VAL",
                   help="已知宏，供 #if 求值；可重复。如 --define BOARD_REV=2")
    c.add_argument("--exclude", action="append", metavar="DIR",
                   help="扫描时额外剪掉的目录名（可重复）；.git/.pio/build/node_modules 等默认已剪")
    c.add_argument("--watch", action="store_true",
                   help="监视固件目录，文件一变就重跑（Ctrl+C 退出）")
    c.add_argument("--watch-interval", dest="watch_interval", type=float, default=1.0,
                   help="轮询间隔秒数，默认 1")
    _baseline_args(c)
    c.set_defaults(func=cmd_check)

    h = sub.add_parser("header", help="载板/扩展板：从排针生成对外接线契约（没有主控时的交付物）")
    common(h)
    h.add_argument("--port", help="只处理这些排针位号，逗号分隔，如 U1,U2；默认自动识别。"
                                   "显式指定时不再做排针形态判断（只报 WARN），自定义连接器也能用")
    h.add_argument("--list-ports", dest="list_ports", action="store_true",
                   help="只列出快照里自动识别到的排针位号，供 --port 选")
    h.add_argument("-o", "--out", help="C 头文件输出路径；省略则打到 stdout")
    h.add_argument("--json", help="排针契约 JSON 输出路径")
    h.add_argument("--markdown", help="Markdown 接线表输出路径")
    h.set_defaults(func=cmd_header)

    x = sub.add_parser("fix", help="把引脚号写错的宏就地改对（默认只打印 diff）")
    common(x)
    x.add_argument("--firmware", help="固件源码目录或单个 .h/.c 文件（--list-controllers 时可省）")
    x.add_argument("--prefix", default="BOARD_", type=_valid_prefix,
                   help="宏前缀，字母或下划线开头（默认 BOARD_）")
    x.add_argument("--strict", action="store_true", help="warn 也算失败")
    x.add_argument("--define", action="append", metavar="KEY=VAL",
                   help="已知宏，供 #if 求值；可重复。如 --define BOARD_REV=2")
    x.add_argument("--exclude", action="append", metavar="DIR",
                   help="扫描时额外剪掉的目录名（可重复）；.git/.pio/build/node_modules 等默认已剪")
    x.add_argument("--apply", action="store_true", help="真的写回文件；不加只打印 diff")
    x.add_argument("--patch", help="把改动写成 unified diff 文件（可直接 git apply），不写源码")
    x.add_argument("--backup-dir", dest="backup_dir",
                   help="写回前先把原文件复制到这个目录（不放心时给一个）")
    _baseline_args(x)
    x.set_defaults(func=cmd_fix)

    r = sub.add_parser("render", help="把已有契约 JSON 渲染成文档")
    r.add_argument("contract", help="契约 JSON 文件")
    r.add_argument("--format", choices=["md", "c", "pio", "hal", "zephyr", "arduino"], default="md")
    r.add_argument("-o", "--out", help="输出路径；省略则打到 stdout")
    r.add_argument("--prefix", default="BOARD_", type=_valid_prefix)
    r.add_argument("--hal-include", dest="hal_include", default=None,
                   help="--format hal 时 include 的头文件名；默认按型号推断")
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

    cp = sub.add_parser("compat", help="契约兼容性：比较两份契约的公开宏面并给 SemVer 建议")
    cp.add_argument("old_contract", help="改版前的 contract.json")
    cp.add_argument("new_contract", help="改版后的 contract.json")
    cp.add_argument("--prefix", default="BOARD_", type=_valid_prefix, help="宏前缀，默认 BOARD_")
    cp.add_argument("--current-version", help="当前固件版本号，给出下一版本号建议")
    cp.add_argument("--fail-on", choices=["breaking", "additive", "any"], default="breaking",
                    help="达到该级别时返回 2（默认 breaking）")
    cp.add_argument("--json", help="兼容性报告 JSON 输出路径")
    cp.add_argument("--markdown", help="兼容性报告 Markdown 输出路径")
    cp.set_defaults(func=cmd_compat)

    pl = sub.add_parser("plan", help="引脚规划：在契约的空闲脚里按需求挑脚并给出理由")
    pl.add_argument("snapshot", help="工程快照 JSON")
    pl.add_argument("--need", required=True, help="需求，如 LED:2,I2C 或 KEY*3")
    pl.add_argument("--rules", help="引脚规则表（默认内置那份）")
    pl.add_argument("--controller", help="只处理这些位号，逗号分隔")
    pl.add_argument("--project", help="覆盖快照里的工程名")
    pl.add_argument("--page", help="覆盖快照里的图页名")
    pl.add_argument("--prefix", default="BOARD_", type=_valid_prefix, help="宏前缀，默认 BOARD_")
    pl.add_argument("--json", help="规划结果 JSON 输出路径")
    pl.add_argument("--markdown", help="规划结果 Markdown 输出路径")
    pl.add_argument("--strict", action="store_true", help="分配不足时返回 2（默认只提示）")
    pl.set_defaults(func=cmd_plan)

    ec = sub.add_parser("erc", help="电气规则检查（ERC-lite）：LED 限流 / I2C 上拉 / 按键上下拉 / 电源电压")
    ec.add_argument("snapshot", help="工程快照 JSON")
    ec.add_argument("--project", help="覆盖快照里的工程名")
    ec.add_argument("--page", help="覆盖快照里的图页名")
    ec.add_argument("--json", help="ERC 结果 JSON 输出路径")
    ec.add_argument("--markdown", help="ERC 结果 Markdown 输出路径")
    ec.set_defaults(func=cmd_erc)

    ru = sub.add_parser("rules", help="规则表自检（--init 顺带生成草案）")
    ru.add_argument("--rules", help="要检查的规则表（默认内置那份）")
    ru.add_argument("--snapshot", help="给快照时就一并算覆盖率，并可从它生成草案")
    ru.add_argument("--controller", help="只处理这些位号，逗号分隔")
    ru.add_argument("--project", help="覆盖快照里的工程名")
    ru.add_argument("--page", help="覆盖快照里的图页名")
    ru.add_argument("--init", action="store_true", help="从没被覆盖的脚生成规则草案（需 --snapshot）")
    ru.add_argument("-o", "--out", help="草案输出路径（默认与规则表同目录的 pin-rules.draft.json）")
    ru.add_argument("--json", help="自检结果 JSON 输出路径")
    ru.set_defaults(func=cmd_rules)

    im = sub.add_parser("impact", help="改版影响报告：这次改版要动固件里哪几个宏")
    im.add_argument("snapshot_old", help="改版前的快照 JSON")
    im.add_argument("snapshot_new", help="改版后的快照 JSON")
    im.add_argument("--firmware", help="固件源码目录或单个 .h/.c 文件；给了才能算受影响宏")
    im.add_argument("--rules", help="引脚规则表（默认 fixtures/pin-rules.json）")
    im.add_argument("--controller", help="只处理这些位号，逗号分隔，如 U1,U2")
    im.add_argument("--project", help="覆盖两个快照里的工程名")
    im.add_argument("--page", help="覆盖两个快照里的图页名")
    im.add_argument("--prefix", default="BOARD_", type=_valid_prefix,
                   help="宏前缀，默认 BOARD_")
    im.add_argument("--strict", action="store_true", help="warn 也算失败（与 check --strict 一致）")
    im.add_argument("--define", action="append", metavar="KEY=VAL",
                   help="已知宏，供 #if 求值；可重复。如 --define BOARD_REV=2")
    im.add_argument("--exclude", action="append", metavar="DIR",
                    help="扫描时额外剪掉的目录名（可重复）；.git/.pio/build/node_modules 等默认已剪")
    im.add_argument("--json", help="影响报告 JSON 输出路径")
    im.add_argument("--markdown", help="影响报告 Markdown 输出路径")
    im.add_argument("--html", help="自包含 HTML 影响看板输出路径")
    im.set_defaults(func=cmd_impact)

    hi = sub.add_parser("history", help="查看 capture 归档的快照历史（哈希+摘要，与 diff 互补）")
    hi.add_argument("--dir", help="历史目录（默认 .pincontract）")
    hi.add_argument("--json", help="历史记录 JSON 输出路径")
    hi.add_argument("--markdown", help="历史表格 Markdown 输出路径")
    hi.set_defaults(func=cmd_history)

    er = sub.add_parser("errors", help="错误码百科：列出全部诊断码及含义")
    er.add_argument("--code", help="只看某个错误码的详解（如 PIN_NUMBER_MISMATCH）")
    er.add_argument("--json", metavar="FILE", help="把 JSON 写到这个文件（与 gen/check 的 --json 一致）")
    er.set_defaults(func=cmd_errors)
    sc = sub.add_parser("selfcheck", help="验收自检：真跑所有案例，逐条断言并出 Markdown 报告")
    sc.add_argument("-o", "--out", help="报告输出路径（Markdown）；省略则打到 stdout")
    sc.add_argument("--with-tests", action="store_true",
                   help="把单元测试套件的通过情况也算一项验收")
    sc.add_argument("--with-evidence", action="store_true",
                   help="额外生成立项自证报告（报名目标逐条对照实现与真跑证据）")
    sc.add_argument("--evidence-out", metavar="FILE",
                   help="立项自证报告路径（默认 docs/AI-EVIDENCE.md，与在线页同一份真源）")
    sc.set_defaults(func=cmd_selfcheck)
    ev = sub.add_parser("evidence", help="立项自证：报名目标逐条对照实现与真跑证据")
    ev.add_argument("-o", "--out", help="Markdown 报告输出路径；省略则打到 stdout")
    ev.set_defaults(func=cmd_evidence)
    ini = sub.add_parser("init", help="在当前目录生成 .pincontract.json 与规则表副本，并打印下一步命令")
    ini.add_argument("--prefix", default="BOARD_", type=_valid_prefix,
                     help="写进配置的宏前缀（默认 BOARD_）")
    ini.add_argument("--firmware", help="写进配置的固件目录（相对本目录，省略则不写）")
    ini.add_argument("--rules", help="从这份规则表复制；省略则复制内置那份")
    ini.add_argument("--force", action="store_true", help="已存在时覆盖")
    ini.set_defaults(func=cmd_init)
    cap = sub.add_parser("capture", help="从打开的嘉立创EDA工程抓快照（需要 easyeda CLI 与连接器）")
    # 参数表在 pincontract/capture.py 里，main() 见到 capture 就把剩余参数原样转过去。
    # 这里只登记名字，好让 --help 的子命令列表里能看见它。
    cap.set_defaults(func=lambda _a: 1)
    mc = sub.add_parser("mcp", help="MCP server（stdio）：让 Agent 直接调用 gen/check/contract/diff")
    mc.add_argument("--selftest", action="store_true",
                    help="不接客户端跑一遍握手自检（CI 用），通过返回 0")
    mc.set_defaults(func=cmd_mcp)
    e.set_defaults(func=cmd_explain)
    return p


def _force_utf8() -> None:
    """Windows 控制台默认 GBK，中文提示会变乱码；统一改成 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _check_watch(args: argparse.Namespace) -> int:
    """--watch：文件一变就重跑一轮，Ctrl+C 退出。

    第一轮照常跑（人要先看见当前状态），之后每次重跑前清屏并把上一轮的结论行留下。
    监视范围是 --firmware 加 --rules 给的路径：规则表改了当然也要重算。
    """
    from . import watch as watch_mod

    if not getattr(args, "firmware", None):
        print("--watch 需要 --firmware：没有监视目标就只会空等。", file=sys.stderr)
        return 1
    targets = [str(args.firmware)]
    if getattr(args, "rules", None):
        targets.append(str(args.rules))
    inner = argparse.Namespace(**vars(args))
    inner.watch = False
    interval = float(getattr(args, "watch_interval", 1.0) or 1.0)

    code = cmd_check(inner)
    # 退出码 1 是"输入或扫描没过"（路径写错、空目录、快照读不了），这种错误
    # 不会因为文件改动自己好起来，进循环就是永久空等——实测 timeout 124 挂死。
    # 退出码 2 是"有冲突"，那正是要盯着的东西，继续监视。
    if code == 1:
        print("首轮就失败了（退出码 1），这是输入/扫描问题，不进监视循环。先修好再来。", file=sys.stderr)
        return 1
    before = watch_mod.fingerprint(targets)
    if not before:
        print(
            f"监视目标里一个源码文件都没有（{', '.join(targets)}），没有可等的变化。",
            file=sys.stderr,
        )
        return 1
    round_no = 1
    try:
        while True:
            diff, before = watch_mod.wait_for_change(targets, before, interval=interval)
            if not diff:
                continue
            round_no += 1
            print()
            print("=" * 70)
            print(f"第 {round_no} 轮：{len(diff)} 个文件有变化")
            for name in diff[:5]:
                print(f"  {Path(name).name}")
            if len(diff) > 5:
                print(f"  …另有 {len(diff) - 5} 个")
            print("=" * 70)
            code = cmd_check(inner)
    except KeyboardInterrupt:
        print("\n停止监视。")
        return code


def main(argv: list[str] | None = None) -> int:
    _force_utf8()
    raw = list(sys.argv[1:] if argv is None else argv)
    # capture 的参数表由 pincontract/capture.py 自己持有（它本来就能独立跑），
    # 这里只做转发。两处各写一份 argparse 迟早会漂，--help 也不一致。
    if raw and raw[0] == "capture":
        from .capture import main as capture_main
        return int(capture_main(raw[1:]))
    args = build_parser().parse_args(raw)
    # 配置文件在解析之后合并：命令行给过的参数一律不动（靠扫原始 argv 判断）。
    # init 自己就是在写配置，读进来会自相矛盾，跳过。
    if getattr(args, "cmd", "") != "init":
        from . import config as config_mod
        used = config_mod.merge(args, raw)
        if used is not None:
            setattr(args, "_config_source", str(used))
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())