"""把 pincontract 包成 MCP server（stdio 传输，零依赖）。

为什么要有这个：这套工具现在的用法是"人敲命令看输出"。但评审和真实用户都在
Agent 里干活——Cursor / Claude Code / Codex / DSH 都是 MCP 客户端。不提供 MCP，
Agent 只能靠 shell 调 CLI 再解析 stdout，一旦输出格式微调就断。

协议实现只做必要的那部分，刻意不引第三方 SDK：这个仓库从第一天起就是零依赖，
装个 mcp 包会让"pip install 完就能跑"这条承诺失效。stdio 传输的规则很短：
一行一条 JSON-RPC 消息，stdout 只许写合法消息，日志一律走 stderr。

覆盖的方法：
  initialize / notifications/initialized / ping / tools/list / tools/call

工具级失败用 isError:true 回（协议这么规定），不抛 JSON-RPC error——
后者是"协议层坏了"，前者是"工具跑了但没成功"，客户端处理方式不同。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .contract import RuleSet, build_contract
from .header import build_header_contract, is_header_port
from .ingest import load_snapshot
from .lint import check as lint_check
from .lint import scan_firmware
from .model import IngestError
from .pcbcheck import compare_pcb
from .schdiff import diff_snapshots

SERVER_NAME = "pincontract"

# 客户端报的版本在表里就照它回，否则回我们自己最新的。协议要求服务端在
# 响应里给出"我要用的版本"，客户端不支持就自己断开——不能装作答应了。
SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
LATEST_PROTOCOL = "2025-06-18"

INSTRUCTIONS = """pincontract 把嘉立创EDA原理图的权威网表变成固件能直接用的引脚契约。

典型顺序：先 pincontract_gen 出 board_pins.h，再把固件里已有的宏用 pincontract_check
回校原理图。check 的冲突带 severity：error 会让 CI 失败（引脚接错），warn 是可疑
（宏指向空闲脚、分支求不出值），info 只是提示。

不要凭记忆回答"这个板子 IO4 接了什么"——用 pincontract_contract 或 pincontract_check
读真实网表，答案里的 schematicPin / net 是原理图上的原值。"""


class ToolError(Exception):
    """工具跑了但没成功。回 isError:true，不是 JSON-RPC error。"""


def _text(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, str):
        payload = json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": payload}], "isError": False}


def _err(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _ok(payload: Any, structured: dict[str, Any] | None = None) -> dict[str, Any]:
    """工具成功的返回：文本给人看，structuredContent 给客户端直接取字段。

    MCP 2025-06-18 起，工具可以声明 outputSchema 并在结果里回
    structuredContent。Agent 拿到结构就不用正则解析那段文本——文本是
    给人读的，字段是给程序读的，两边同一份数据，不各写一遍。
    """
    out = _text(payload)
    if structured is not None:
        out["structuredContent"] = structured
    return out


def _error_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """带结构化内容的 isError 响应：工具没成功，但调用方仍要拿到明细。"""
    out = _text(payload)
    out["isError"] = True
    out["structuredContent"] = payload
    return out


# ---------------------------------------------------------------- 参数解析


def _req_str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError("参数 {} 必须是非空字符串（收到 {!r}）".format(key, value))
    return value.strip()


def _opt_str(args: dict[str, Any], key: str, default: str | None = None) -> str | None:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ToolError("参数 {} 必须是字符串（收到 {!r}）".format(key, value))
    return value.strip() or default


def _opt_bool(args: dict[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ToolError("参数 {} 必须是布尔（收到 {!r}）".format(key, value))
    return value


def _defines(args: dict[str, Any]) -> dict[str, str]:
    """把 defines 参数（对象或 "KEY=VAL" 数组）解析成 dict，供 #if 求值。

    与 CLI 的 --define 同一套容错：只给键时记成 1。格式不对就报 ToolError，
    不静默忽略——静默忽略等于分支永远求不出，Agent 以为指定了板卡版本，
    结果还是"条件定义、无法判定"。
    """
    raw = args.get("defines")
    if raw is None:
        return {}
    if isinstance(raw, dict):
        items = ["{}={}".format(k, v) for k, v in raw.items()]
    elif isinstance(raw, list):
        items = [str(x) for x in raw]
    else:
        raise ToolError("defines 必须是对象 {'KEY': 'VAL'} 或字符串数组（收到 %s）" % type(raw).__name__)
    out: dict[str, str] = {}
    for text in items:
        text = text.strip()
        if not text:
            continue
        key, val = (text.split("=", 1) + [""])[:2] if "=" in text else (text, "1")
        key, val = key.strip(), val.strip()
        if not key or not re.fullmatch(r"[A-Za-z_]\w*", key):
            raise ToolError("defines 的宏名不合法：{!r}（要写成 KEY=VAL）".format(text))
        out[key] = val or "1"
    return out


def _apply_baseline(conflicts: list, path: str | None) -> tuple[list, dict | None]:
    """按 baseline 文件压掉历史冲突。与 CLI 的 --baseline 同一份实现（baseline 模块）。"""
    if not path:
        return conflicts, None
    from . import baseline as baseline_mod

    try:
        base = baseline_mod.load(path)
    except FileNotFoundError as exc:
        raise ToolError("基线文件不存在：{}。要初始化基线，先用 CLI 的 --write-baseline。".format(path)) from exc
    except (OSError, ValueError) as exc:
        raise ToolError("基线文件读不了：{}：{}".format(path, exc)) from exc
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    filtered = baseline_mod.filter_conflicts(list(conflicts), base, now=now)
    info = {
        "file": path,
        "entries": len(base),
        "suppressed": len(filtered.suppressed),
        "suppressedErrors": sum(1 for c in filtered.suppressed if c.severity == "error"),
        "suppressedWarnings": sum(1 for c in filtered.suppressed if c.severity == "warn"),
        "stale": [e.to_dict() for e in filtered.stale],
        "expired": [e.to_dict() for e in filtered.expired],
    }
    return list(filtered.kept), info


def _contract_brief(contract) -> dict[str, Any]:
    """gen 成功时的附注：摘要、未解析脚、契约 issue。

    Agent 只看 written/bytes 不知道"有几只脚没规则、有几条 warn"——
    与 pincontract_contract 返回的字段保持一致，两边不会一个有一个没有。
    """
    doc = contract.to_dict()
    return {
        "summary": doc["summary"],
        "unresolved": doc["unresolved"],
        "issues": doc["issues"],
    }


def _rules(path: str | None) -> RuleSet:
    from .cli import _resolve_rules

    p = _resolve_rules(path)
    if not p.exists():
        raise ToolError("规则表不存在：{}".format(p))
    if p.is_dir():
        raise ToolError("--rules 指的是目录，不是文件：{}".format(p))
    try:
        return RuleSet.load(p)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ToolError("规则表 {} 读不了：{}".format(p, exc)) from exc


def _snapshot(path: str, project: str | None = None):
    try:
        return load_snapshot(path, project=project or Path(path).stem)
    except IngestError as exc:
        raise ToolError("[{}] {}".format(exc.code, exc)) from exc
    except OSError as exc:
        raise ToolError("快照读不了（{}）：{}".format(path, exc)) from exc


# ---------------------------------------------------------------- 工具实现


def _gen_header(snap, rules, ports, args: dict[str, Any], fmt: str) -> dict[str, Any]:
    """排针侧（载板/扩展板）生成 C 契约或 Markdown 接线表。"""
    from .emit.header_c import render_header_c, render_header_markdown

    contract = build_header_contract(snap, rules, ports=ports)
    doc = contract.to_dict()
    if doc["summary"]["errors"]:
        detail = "；".join(
            "{} {}".format(i["code"], i["message"])
            for i in doc["issues"] if i["severity"] == "error"
        )
        raise ToolError("排针契约有 {} 条 error，未生成：{}".format(doc["summary"]["errors"], detail))
    if fmt not in ("c", "md"):
        raise ToolError("mode=header 只支持 format=c / md（收到 {!r}）".format(fmt))
    if fmt == "c":
        filename = Path(_opt_str(args, "filename", "board_header.h") or "board_header.h").name
        text = render_header_c(contract, filename=filename)
    else:
        text = render_header_markdown(contract)
    common = {
        "mode": "header",
        "format": fmt,
        "source": doc["source"],
        "ports": doc["ports"],
        "nets": doc["nets"],
        "internal": doc["internal"],
        "issues": doc["issues"],
        "summary": doc["summary"],
    }
    out = _opt_str(args, "out")
    if out:
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        payload = {"written": str(target), "bytes": len(text.encode("utf-8")), **common}
        return _ok(payload, payload)
    return _ok(text, {"content": text, **common})


def _check_header(snap, rules, ports, *, prefix: str, strict: bool) -> dict[str, Any]:
    """排针侧检查：排针契约自身的问题清单（有没有排针、排针上有没有信号、端口是否认得）。"""
    contract = build_header_contract(snap, rules, ports=ports)
    doc = contract.to_dict()
    conflicts = [
        {
            "code": i.code,
            "severity": i.severity,
            "subject": i.subject,
            "message": i.message,
            "fix": i.fix,
        }
        for i in contract.issues
    ]
    payload = {
        "mode": "header",
        "snapshot": str(Path(snap.raw.get("source") or "")),
        "project": snap.project,
        "page": snap.page,
        "ports": doc["ports"],
        "nets": doc["nets"],
        "internal": doc["internal"],
        "conflicts": conflicts,
        "summary": {
            "ports": doc["summary"]["ports"],
            "signalNets": doc["summary"]["signalNets"],
            "reachableNets": doc["summary"]["reachableNets"],
            "errors": sum(1 for c in conflicts if c["severity"] == "error"),
            "warnings": sum(1 for c in conflicts if c["severity"] == "warn"),
            "info": sum(1 for c in conflicts if c["severity"] == "info"),
        },
    }
    return _ok(payload, payload)


def tool_gen(args: dict[str, Any]) -> dict[str, Any]:
    from .emit import render_header, render_markdown, render_platformio
    from .emit.firmware import render_arduino_pins, render_zephyr_overlay
    from .emit.stm32 import render_stm32_hal

    snap = _snapshot(_req_str(args, "snapshot"), _opt_str(args, "project"))
    rules = _rules(_opt_str(args, "rules"))
    mode = (_opt_str(args, "mode") or "auto").strip().lower()
    if mode not in ("auto", "mcu", "header"):
        raise ToolError("mode 只能是 auto / mcu / header（收到 {!r}）".format(mode))
    ports = _opt_list(args, "ports")
    fmt = _opt_str(args, "format", "c")
    if mode == "header":
        return _gen_header(snap, rules, ports, args, fmt)

    controllers = [d.strip() for d in (_opt_str(args, "controller") or "").split(",") if d.strip()] or None
    contract = build_contract(snap, rules, controller_designators=controllers)
    if mode == "auto" and not contract.controllers and any(is_header_port(c) for c in snap.components):
        return _gen_header(snap, rules, ports, args, fmt)

    # 契约本身有 error 时不能静默生成：CLI 会退 2 并报 NO_CONTROLLER，MCP 若
    # 回一份只有 banner 的空头文件，Agent 会当成"生成成功"往下走。
    errors_ = [i for i in contract.issues if getattr(i, "severity", "") == "error"]
    if errors_:
        detail = "；".join("[{}] {}".format(i.code, i.message) for i in errors_)
        raise ToolError("契约有 {} 条 error，未生成头文件：{}".format(len(errors_), detail))

    prefix = _opt_str(args, "prefix", "BOARD_") or "BOARD_"
    # 复用 CLI 的 --prefix 校验：'my-' 拼出 #define my-U1_LED_CTRL，要等编译器
    # 报错才回头查，所以在入口就拦。
    from .cli import _display_path, _resolve_rules, _rules_sha, _valid_prefix

    try:
        prefix = _valid_prefix(prefix)
    except Exception as exc:  # argparse.ArgumentTypeError
        raise ToolError(str(exc)) from exc
    rules_file = _resolve_rules(_opt_str(args, "rules"))
    rules_sha = _rules_sha(_opt_str(args, "rules"))
    rules_shown = _display_path(rules_file) if rules_file.exists() else "-"
    if fmt == "c":
        text = render_header(
            contract,
            prefix=prefix,
            rules_sha=rules_sha,
            rules_path=rules_shown,
            filename=Path(_opt_str(args, "filename", "board_pins.h") or "board_pins.h").name,
        )
    elif fmt == "md":
        text = render_markdown(contract)
    elif fmt == "pio":
        text = render_platformio(contract, board=_opt_str(args, "board", "BOARD_ID") or "BOARD_ID",
                                 env=_opt_str(args, "env", "app") or "app", prefix=prefix)
    elif fmt == "hal":
        text = render_stm32_hal(contract, prefix=prefix, hal_include=_opt_str(args, "halInclude"))
    elif fmt == "zephyr":
        text = render_zephyr_overlay(contract, prefix=prefix)
    elif fmt == "arduino":
        text = render_arduino_pins(contract, prefix=prefix)
    else:
        raise ToolError("format 只能是 c / md / pio / hal / zephyr / arduino，收到 {!r}".format(fmt))

    out = _opt_str(args, "out")
    if out:
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        payload = {"written": str(target), "mode": "mcu", "format": fmt, "bytes": len(text.encode("utf-8")),
                   "controllers": [c.designator for c in contract.controllers],
                   **_contract_brief(contract)}
        return _ok(payload, payload)
    # 不给 out 时文本就是头文件本身，但摘要仍要能用字段取到：
    # 客户端不该为了知道"有几只脚没规则"去数文本里的注释行。
    brief = _contract_brief(contract)
    return _ok(text, {"content": text, "mode": "mcu", "format": fmt, "prefix": prefix,
                      "controllers": [c.designator for c in contract.controllers], **brief})


def tool_check(args: dict[str, Any]) -> dict[str, Any]:
    snap = _snapshot(_req_str(args, "snapshot"), _opt_str(args, "project"))
    rules = _rules(_opt_str(args, "rules"))
    mode = (_opt_str(args, "mode") or "auto").strip().lower()
    if mode not in ("auto", "mcu", "header"):
        raise ToolError("mode 只能是 auto / mcu / header（收到 {!r}）".format(mode))
    ports = _opt_list(args, "ports")
    prefix = _opt_str(args, "prefix", "BOARD_") or "BOARD_"
    strict = _opt_bool(args, "strict")
    controllers = [d.strip() for d in (_opt_str(args, "controller") or "").split(",") if d.strip()] or None

    if mode == "header":
        return _check_header(snap, rules, ports, prefix=prefix, strict=strict)

    contract = build_contract(snap, rules, controller_designators=controllers)
    if mode == "auto" and not contract.controllers and any(is_header_port(c) for c in snap.components):
        return _check_header(snap, rules, ports, prefix=prefix, strict=strict)

    firmware = _req_str(args, "firmware")
    # defines 让 Agent 能像 CLI 的 --define 一样指定板卡版本，否则版本分支一律
    # "条件定义、无法判定"，MCP 与 CLI 的能力不对等。
    scan = scan_firmware([firmware], defines=_defines(args))

    # 扫不动就是没查。返回空冲突列表会被 Agent 当成"干净"，比报错更坏。
    if not scan.ok:
        detail = "；".join("[{}] {}：{}".format(p.code, p.path, p.reason) for p in scan.problems)
        raise ToolError("固件没扫成功，固件侧一条都没核对：{}".format(detail or firmware))
    if not scan.pins:
        raise ToolError("固件里认出 0 个引脚宏（路径对但没找到可识别的 #define）：{}".format(firmware))

    conflicts = lint_check(contract, scan.pins, prefix=prefix, strict=strict, firmware_read=True)
    conflicts = conflicts + compare_pcb(snap)
    conflicts, baseline_info = _apply_baseline(conflicts, _opt_str(args, "baseline"))
    payload = {
        "mode": "mcu",
        "snapshot": str(Path(snap.raw.get("source") or "")),
        "project": snap.project,
        "page": snap.page,
        "firmware": firmware,
        "macrosScanned": len(scan.pins),
        "pcbChecked": snap.pcb_available,
        "conflicts": [c.to_dict() for c in conflicts],
        # 跳过的宏与条件定义要露出来：CLI 会打印这些 note，MCP 原来只回
        # macrosScanned，Agent 不知道有一行没算进去（评审判定"看着成功"）。
        "notes": scan.notes,
        "skippedDefines": scan.skipped_defines,
        "conditionalMacros": sum(1 for p in scan.pins if p.conditional),
        "summary": {
            "macros": len(scan.pins),
            "skippedDefines": scan.skipped_defines,
            "conditionalMacros": sum(1 for p in scan.pins if p.conditional),
            "errors": sum(1 for c in conflicts if c.severity == "error"),
            "warnings": sum(1 for c in conflicts if c.severity == "warn"),
            "info": sum(1 for c in conflicts if c.severity == "info"),
        },
    }
    if baseline_info:
        payload["baseline"] = baseline_info
    return _ok(payload, payload)


def _header_payload(snap, rules, ports: list[str] | None) -> dict[str, Any]:
    contract = build_header_contract(snap, rules, ports=ports)
    doc = contract.to_dict()
    return {
        "mode": "header",
        "source": doc["source"],
        "ports": doc["ports"],
        "nets": doc["nets"],
        "internal": doc["internal"],
        "issues": doc["issues"],
        "summary": doc["summary"],
    }


def _header_result(payload: dict[str, Any]) -> dict[str, Any]:
    """排针契约有 error 就不当成功回。

    和 pincontract_gen 一个口径：契约有 error 时写出来的头文件是错的，
    让 Agent 拿到一份"看起来正常"的空契约比直接报错更坏。
    """
    errors = payload["summary"]["errors"]
    if errors:
        raise ToolError(
            "排针契约有 {} 条 error，没生成：{}".format(
                errors,
                "；".join(
                    "{} {}".format(i["code"], i["message"])
                    for i in payload["issues"]
                    if i["severity"] == "error"
                ),
            )
        )
    return _ok(payload, payload)


def tool_contract(args: dict[str, Any]) -> dict[str, Any]:
    snap = _snapshot(_req_str(args, "snapshot"), _opt_str(args, "project"))
    rules = _rules(_opt_str(args, "rules"))
    mode = (_opt_str(args, "mode") or "auto").strip().lower()
    if mode not in ("auto", "mcu", "header"):
        raise ToolError("mode 只能是 auto / mcu / header（收到 {!r}）".format(mode))
    ports = _opt_list(args, "ports")
    if mode == "header":
        return _header_result(_header_payload(snap, rules, ports))

    controllers = [d.strip() for d in (_opt_str(args, "controller") or "").split(",") if d.strip()] or None
    contract = build_contract(snap, rules, controller_designators=controllers)
    if mode == "mcu" or contract.controllers:
        doc = contract.to_dict()
        payload = {
            "mode": "mcu",
            "source": doc["source"],
            "controllers": doc["controllers"],
            "signals": doc["signals"],
            # 不猜编号的前提是"哪几只脚没猜出来"要能被看见：summary.unresolved
            # 只有计数，明细原来在 MCP 侧被整个丢掉。
            **_contract_brief(contract),
        }
        return _ok(payload, payload)

    # auto 且一个主控都没找到：这块板可能是载板/扩展板，真实交付物是排针契约。
    # 硬回一份空 controllers 的 MCU 契约等于让 Agent 以为这板没接东西。
    if any(is_header_port(c) for c in snap.components):
        payload = _header_payload(snap, rules, ports)
        payload["fallback"] = (
            "快照里没有识别到主控，按排针契约返回（载板/扩展板）。"
            "要强制走 MCU 侧请显式传 mode=mcu"
        )
        return _header_result(payload)

    doc = contract.to_dict()
    payload = {
        "mode": "mcu",
        "source": doc["source"],
        "controllers": doc["controllers"],
        "signals": doc["signals"],
        **_contract_brief(contract),
    }
    return _ok(payload, payload)


def tool_diff(args: dict[str, Any]) -> dict[str, Any]:
    old = _snapshot(_req_str(args, "old"), _opt_str(args, "project"))
    new = _snapshot(_req_str(args, "new"), _opt_str(args, "project"))
    changes = diff_snapshots(old, new)
    payload = {
        "changes": [c.to_dict() for c in changes],
        "summary": {
            "total": len(changes),
            "pinNetChanged": sum(1 for c in changes if c.code == "PIN_NET_CHANGED"),
            "compAdded": sum(1 for c in changes if c.code == "COMP_ADDED"),
            "compRemoved": sum(1 for c in changes if c.code == "COMP_REMOVED"),
            "metadataOnly": sum(1 for c in changes if c.code == "COMP_METADATA_CHANGED"),
            # 换料（同网络换器件/改型号）与新增/删除分开：Agent 想知道"换了几颗料"
            # 不该自己去数 changes 里的 code。
            "compReplaced": sum(1 for c in changes if c.code == "COMP_REPLACED"),
        },
    }
    return _ok(payload, payload)


def tool_errors(args: dict[str, Any]) -> dict[str, Any]:
    from . import errors as errors_mod

    code = _opt_str(args, "code")
    if code:
        item = errors_mod.find(code)
        if item is None:
            raise ToolError("没有这个诊断码：{}（用不带 code 的调用列出全部）".format(code))
        return _ok(item, item)
    codes = errors_mod.all_codes()
    return _ok(codes, {"codes": codes})


def tool_plan(args: dict[str, Any]) -> dict[str, Any]:
    """引脚规划：在契约的空闲脚里按需求挑脚，写清挑选与排除理由。

    与 CLI 的 plan 同一套实现（plan.plan_pins），差别只在出口。
    strict=true 时需求没分全是工具失败（isError:true），
    否则 payload 里的 summary.shortage 会写明缺几只。
    """
    from . import plan as plan_mod

    snap = _snapshot(_req_str(args, "snapshot"), _opt_str(args, "project"))
    rules = _rules(_opt_str(args, "rules"))
    controllers = _opt_list(args, "controller")
    contract = build_contract(snap, rules, controller_designators=controllers)
    need_text = _req_str(args, "need")
    needs = plan_mod.parse_needs(need_text)
    if not needs:
        raise ToolError("need 里没有可解析的需求（例：LED:2,I2C 或 KEY*3）")
    payload = plan_mod.plan_pins(
        contract, needs, prefix=_opt_str(args, "prefix", "BOARD_") or "BOARD_")
    shortage = payload["summary"].get("shortage", 0)
    if shortage > 0 and _opt_bool(args, "strict"):
        payload["hint"] = "需求 {} 只，只分到 {} 只，缺 {} 只".format(
            payload["summary"]["requested"], payload["summary"]["assigned"], shortage)
        return _error_payload(payload)
    return _ok(payload, payload)


def _contract(path: str):
    from .contract import Contract

    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ToolError("读不到契约文件 {}：{}".format(path, exc)) from exc
    except json.JSONDecodeError as exc:
        raise ToolError("契约文件不是合法 JSON（{}）：{}".format(path, exc)) from exc
    try:
        return Contract.from_dict(doc)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        raise ToolError("契约文件结构不对（{}）：缺字段或类型不符 —— {}".format(path, exc)) from exc


def tool_compat(args: dict[str, Any]) -> dict[str, Any]:
    """契约兼容性：比较两份 contract.json 的公开宏面，给 SemVer 结论。"""
    from . import compat as compat_mod

    old = _contract(_req_str(args, "old"))
    new = _contract(_req_str(args, "new"))
    payload = compat_mod.compare_contracts(
        old, new, prefix=_opt_str(args, "prefix", "BOARD_") or "BOARD_")
    current = _opt_str(args, "currentVersion")
    if current:
        payload["currentVersion"] = current
        payload["suggestedVersion"] = compat_mod.suggest_version(current, payload["suggestedBump"])
    fail_on = (_opt_str(args, "failOn") or "breaking").strip().lower()
    if fail_on not in ("breaking", "additive", "any", "none"):
        raise ToolError("failOn 只能是 breaking / additive / any / none")
    hit = (
        (fail_on == "breaking" and payload["verdict"] == "BREAKING")
        or (fail_on == "additive" and payload["verdict"] != "PATCH")
        or (fail_on == "any" and payload["verdict"] != "PATCH")
    )
    if hit:
        payload["hint"] = "兼容性结论 {} 达到了 failOn={} 的门槛".format(payload["verdict"], fail_on)
        return _error_payload(payload)
    return _ok(payload, payload)


def _opt_list(args: dict[str, Any], key: str) -> list[str] | None:
    """收字符串或字符串数组，返回去掉空白的列表；没给返回 None。"""
    raw = args.get(key)
    if raw is None:
        return None
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = [str(x) for x in raw]
    else:
        raise ToolError("参数 {} 必须是字符串或字符串数组（收到 {}）".format(key, type(raw).__name__))
    out = [x.strip() for x in items if x.strip()]
    return out or None


def tool_impact(args: dict[str, Any]) -> dict[str, Any]:
    """改版影响：两份快照比一遍，说清动了哪些网络、哪些宏要跟着改。

    与 CLI 的 impact 同一套实现（impact.analyse），差别只在出口：
    CLI 出 markdown/html，这里出字段。
    """
    from . import impact as impact_mod

    project = _opt_str(args, "project")
    old = _snapshot(_req_str(args, "old"), project)
    new = _snapshot(_req_str(args, "new"), project)
    rules = _rules(_opt_str(args, "rules"))
    controllers = _opt_list(args, "controller")

    scan = None
    scan_failed = False
    firmware_note: str | None = None
    firmware = _opt_str(args, "firmware")
    if firmware:
        scan = scan_firmware([firmware], defines=_defines(args), exclude=_opt_list(args, "exclude"))
        # 与 CLI 同口径：路径对了但一个宏都没认出来，等于没查固件。
        # 空列表会让 lint 把每条信号都算成"这次改版新引入的缺失"。
        if scan.ok and not scan.pins:
            scan_failed = True
            firmware_note = "固件里认出 0 个引脚宏（路径对但没找到可识别的 #define）"
        elif not scan.ok:
            scan_failed = True
            firmware_note = "；".join(
                "[{}] {}：{}".format(p.code, p.path, p.reason) for p in scan.problems
            ) or "固件没扫成功"

    report = impact_mod.analyse(
        old, new, rules,
        firmware_pins=(scan.pins if scan and not scan_failed else None),
        controller_designators=controllers,
        prefix=_opt_str(args, "prefix", "BOARD_") or "BOARD_",
        strict=_opt_bool(args, "strict"),
        firmware_scanned=(False if scan_failed else None),
        firmware_note=firmware_note,
    )
    payload = report.to_dict()
    if scan is not None:
        payload["notes"] = scan.notes
    return _ok(payload, payload)


def tool_fix(args: dict[str, Any]) -> dict[str, Any]:
    """把"引脚号写错"就地改对：默认只出补丁，apply=true 才写文件。

    为什么默认不写：Agent 拿到一条 PIN_NUMBER_MISMATCH 就直接改用户源码，
    改错了没人复核。默认 dry-run 让 Agent 先把补丁给人看，人点头再 apply。
    """
    from . import fix as fix_mod

    snap = _snapshot(_req_str(args, "snapshot"), _opt_str(args, "project"))
    rules = _rules(_opt_str(args, "rules"))
    firmware = _req_str(args, "firmware")
    controllers = _opt_list(args, "controller")
    prefix = _opt_str(args, "prefix", "BOARD_") or "BOARD_"

    from .cli import _valid_prefix

    try:
        prefix = _valid_prefix(prefix)
    except Exception as exc:  # argparse.ArgumentTypeError
        raise ToolError(str(exc)) from exc

    contract = build_contract(snap, rules, controller_designators=controllers)
    scan = scan_firmware([firmware], defines=_defines(args), exclude=_opt_list(args, "exclude"))
    if not scan.ok:
        detail = "；".join("[{}] {}：{}".format(p.code, p.path, p.reason) for p in scan.problems)
        raise ToolError("固件没扫成功，未做修复：{}".format(detail or firmware))
    if not scan.pins:
        raise ToolError("固件里认出 0 个引脚宏，未做修复：{}".format(firmware))

    conflicts = lint_check(contract, scan.pins, prefix=prefix,
                           strict=_opt_bool(args, "strict"), firmware_read=True)
    conflicts, baseline_info = _apply_baseline(conflicts, _opt_str(args, "baseline"))
    patches = fix_mod.plan(conflicts)

    payload: dict[str, Any] = {
        "firmware": firmware,
        "prefix": prefix,
        "macrosScanned": len(scan.pins),
        "patches": [p.to_dict() for p in patches],
        "diff": fix_mod.render_diff(patches) if patches else "",
        # 自动修不了的那些还要人判断：只回 patches 会让 Agent 以为"修完就干净了"。
        "remaining": [
            c.to_dict() for c in conflicts
            if c.severity == "error" and c.macro not in {p.macro for p in patches}
        ],
        "summary": {
            "patches": len(patches),
            "files": len({p.file for p in patches}),
            "remainingErrors": sum(
                1 for c in conflicts
                if c.severity == "error" and c.macro not in {p.macro for p in patches}
            ),
        },
    }
    if baseline_info:
        payload["baseline"] = baseline_info

    if not _opt_bool(args, "apply"):
        payload["applied"] = False
        payload["hint"] = "这是预演。确认补丁无误后带 apply=true 再调一次才会写回源码。"
        return _ok(payload, payload)

    result = fix_mod.apply(patches, backup_dir=_opt_str(args, "backupDir"))
    # applied 表示"计划里的补丁全都写进去了"，不是"用户传了 apply"。
    # 只读文件、被人改过、写后自检不符，都会落在 skipped / mismatched 里。
    all_applied = (
        result.applied == len(patches)
        and not result.skipped
        and not result.mismatched
    )
    payload["applied"] = all_applied
    payload["result"] = {
        "files": result.files,
        "applied": result.applied,
        "skipped": result.skipped,
        "mismatched": result.mismatched,
    }
    # 写完复验：写回成功不等于差异消失（同一只脚可能还有别的错）。
    rescan = scan_firmware([firmware], defines=_defines(args), exclude=_opt_list(args, "exclude"))
    failures: list[str] = []
    if patches and not all_applied:
        failures.append("补丁没有全部写进去：计划 {} 处，实际 {} 处，跳过 {} 处，写后不符 {} 处".format(
            len(patches), result.applied, len(result.skipped), len(result.mismatched)))
    if rescan.ok and rescan.pins:
        after = lint_check(contract, rescan.pins, prefix=prefix,
                           strict=_opt_bool(args, "strict"), firmware_read=True)
        remaining = sum(1 for c in after if c.severity == "error")
    else:
        remaining = None
        failures.append("写回后复扫失败，无法确认还剩多少差异")
    payload["summary"]["remainingErrorsAfter"] = remaining
    if remaining:
        failures.append("写回后仍有 {} 条 error 级差异".format(remaining))
    if failures:
        payload["applyErrors"] = failures
        payload["hint"] = "写回未完全成功：先看 result.skipped / mismatched 与 applyErrors，再决定重试或人工处理。"
        return _error_payload(payload)
    return _ok(payload, payload)


TOOLS: dict[str, dict[str, Any]] = {
    "pincontract_gen": {
        "fn": tool_gen,
        "description": "从原理图快照生成固件引脚头文件或引脚表（正向）。format=c 出 board_pins.h，"
                       "md 出人读的引脚表，pio 出 platformio.ini 片段，hal/zephyr/arduino 出对应生态的宏。"
                       "给 out 就写文件并回路径，同时带 summary/unresolved/issues 摘要；"
                       "不给 out 就把内容直接返回。契约有 error 时直接 isError，不写半成品。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {"type": "string", "description": "easyeda sch read 的快照 JSON 路径（`pincontract capture` 产出）"},
                "mode": {"type": "string", "enum": ["auto", "mcu", "header"],
                         "description": "auto（默认）有主控走 MCU 契约，没主控有排针则走排针契约；mcu 强制 MCU；header 强制排针（载板/扩展板）"},
                "ports": {"type": ["string", "array"], "items": {"type": "string"},
                          "description": "mode=header 时指定排针位号（逗号分隔或数组）；省略自动识别"},
                "format": {"type": "string", "enum": ["c", "md", "pio", "hal", "zephyr", "arduino"],
                           "description": "输出形态，默认 c；mode=header 只支持 c / md"},
                "prefix": {"type": "string", "description": "宏前缀，默认 BOARD_"},
                "out": {"type": "string", "description": "写到这个路径；省略则直接返回内容"},
                "filename": {"type": "string", "description": "format=c 时写进 banner 的文件名，默认 board_pins.h"},
                "board": {"type": "string", "description": "format=pio 时的 PlatformIO board，默认 BOARD_ID"},
                "env": {"type": "string", "description": "format=pio 时的 env 名，默认 app"},
                "halInclude": {"type": "string", "description": "format=hal 时 include 的 HAL 头，默认按型号推断"},
                "controller": {"type": "string", "description": "指定位号当主控（逗号分隔），省略则自动识别"},
                "rules": {"type": "string", "description": "自定义规则表 JSON 路径"},
                "project": {"type": "string", "description": "覆盖快照里的工程名"},
            },
            "required": ["snapshot"],
            "additionalProperties": False,
        },
    },
    "pincontract_check": {
        "fn": tool_check,
        "description": "拿固件里已有的引脚宏回校原理图（反向），返回逐条冲突。"
                       "error 是接错（会让 CI 失败），warn 是可疑，info 是提示。"
                       "固件扫不动时返回 isError 而不是空冲突列表——没查不等于干净。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {"type": "string", "description": "原理图快照 JSON 路径"},
                "firmware": {"type": "string", "description": "固件源码目录或单个文件；mode=header 时不用给"},
                "mode": {"type": "string", "enum": ["auto", "mcu", "header"],
                         "description": "auto（默认）有主控走 MCU 契约，没主控有排针则走排针检查；mcu 强制 MCU；header 强制排针"},
                "ports": {"type": ["string", "array"], "items": {"type": "string"},
                          "description": "mode=header 时指定排针位号（逗号分隔或数组）；省略自动识别"},
                "prefix": {"type": "string", "description": "宏前缀，默认 BOARD_"},
                "strict": {"type": "boolean", "description": "warn 也算失败（默认 false）"},
                "controller": {"type": "string", "description": "指定位号当主控（逗号分隔）"},
                "rules": {"type": "string", "description": "自定义规则表 JSON 路径"},
                "project": {"type": "string", "description": "覆盖快照里的工程名"},
                "defines": {
                    "type": ["object", "array"],
                    "description": "已知宏，供 #if 求值。写 {\"BOARD_REV\": \"2\"} 或 [\"BOARD_REV=2\"]；"
                                   "只给键记成 1。板卡版本固件不给它，版本分支只能报「条件定义、无法判定」",
                    "additionalProperties": {"type": "string"},
                    "items": {"type": "string"},
                },
                "baseline": {"type": "string", "description": "基线 JSON 路径：其中的历史冲突不再报，只报新增"},
            },
            "required": ["snapshot"],
            "additionalProperties": False,
        },
    },
    "pincontract_contract": {
        "fn": tool_contract,
        "description": "把快照解析成引脚契约。mode=mcu（默认行为）给每个主控脚的角色、接的网络、"
                       "可分配性与信号方向；mode=header 给排针侧契约（对外接口 ↔ 网络 ↔ 板内负载），"
                       "载板/扩展板没有主控时用；mode=auto 先找主控，找不到且有排针就自动回排针契约。"
                       "想知道'IO4 到底接了什么'用它，答案里的 net 来自官方制造网表，不是猜的。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {"type": "string", "description": "原理图快照 JSON 路径"},
                "mode": {"type": "string", "enum": ["auto", "mcu", "header"],
                         "description": "契约方向，默认 auto"},
                "ports": {"type": ["string", "array"], "items": {"type": "string"},
                          "description": "mode=header 时只出这些位号的排针（如 [\"J1\", \"J2\"]）；省略则自动识别"},
                "controller": {"type": "string", "description": "指定位号当主控（逗号分隔）"},
                "rules": {"type": "string", "description": "自定义规则表 JSON 路径"},
                "project": {"type": "string", "description": "覆盖快照里的工程名"},
            },
            "required": ["snapshot"],
            "additionalProperties": False,
        },
    },
    "pincontract_diff": {
        "fn": tool_diff,
        "description": "对比两份快照，列出这次改版动了哪些网络和器件。"
                       "COMP_METADATA_CHANGED 只是库型号/供应商编号被补齐，不算换料。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "old": {"type": "string", "description": "改版前的快照"},
                "new": {"type": "string", "description": "改版后的快照"},
                "project": {"type": "string", "description": "覆盖两个快照里的工程名"},
            },
            "required": ["old", "new"],
            "additionalProperties": False,
        },
    },
    "pincontract_impact": {
        "fn": tool_impact,
        "description": "改版影响分析：给改版前后的两份快照，说清动了哪些网络/器件、哪些固件宏要跟着改、"
                       "哪些能自动修。给了 firmware 才算固件侧；没扫成会明说「未核对」而不是「无新增冲突」。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "old": {"type": "string", "description": "改版前的快照 JSON"},
                "new": {"type": "string", "description": "改版后的快照 JSON"},
                "firmware": {"type": "string", "description": "固件源码目录或单个文件；给了才能算受影响宏"},
                "prefix": {"type": "string", "description": "宏前缀，默认 BOARD_"},
                "strict": {"type": "boolean", "description": "warn 也算失败（默认 false）"},
                "controller": {"type": "string", "description": "指定位号当主控（逗号分隔）"},
                "rules": {"type": "string", "description": "自定义规则表 JSON 路径"},
                "project": {"type": "string", "description": "覆盖两个快照里的工程名"},
                "defines": {
                    "type": ["object", "array"],
                    "description": "已知宏，供 #if 求值，写法同 pincontract_check",
                    "additionalProperties": {"type": "string"},
                    "items": {"type": "string"},
                },
                "exclude": {
                    "type": ["string", "array"],
                    "description": "额外剪掉的目录名（默认已剪 .git/.pio/build/node_modules 等）",
                    "items": {"type": "string"},
                },
            },
            "required": ["old", "new"],
            "additionalProperties": False,
        },
    },
    "pincontract_fix": {
        "fn": tool_fix,
        "description": "把引脚号写错的宏改对（只处理 PIN_NUMBER_MISMATCH / PIN_IS_MODULE_PAD 两类能确定答案的）。"
                       "默认只回补丁与 diff，不碰源码；带 apply=true 才写回，写完自动复验并回剩余 error。"
                       "网络名拼错、保留脚这些不自动改——改哪个名字是人的决定。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {"type": "string", "description": "原理图快照 JSON 路径"},
                "firmware": {"type": "string", "description": "固件源码目录或单个文件"},
                "prefix": {"type": "string", "description": "宏前缀，默认 BOARD_"},
                "apply": {"type": "boolean", "description": "真的写回源码（默认 false，只出补丁）"},
                "backupDir": {"type": "string", "description": "写回前把原文件复制到这个目录"},
                "strict": {"type": "boolean", "description": "warn 也算失败（默认 false）"},
                "controller": {"type": "string", "description": "指定位号当主控（逗号分隔）"},
                "rules": {"type": "string", "description": "自定义规则表 JSON 路径"},
                "project": {"type": "string", "description": "覆盖快照里的工程名"},
                "baseline": {"type": "string", "description": "基线 JSON 路径：其中的历史冲突不再报"},
                "defines": {
                    "type": ["object", "array"],
                    "description": "已知宏，供 #if 求值，写法同 pincontract_check",
                    "additionalProperties": {"type": "string"},
                    "items": {"type": "string"},
                },
                "exclude": {
                    "type": ["string", "array"],
                    "description": "额外剪掉的目录名（默认已剪 .git/.pio/build/node_modules 等）",
                    "items": {"type": "string"},
                },
            },
            "required": ["snapshot", "firmware"],
            "additionalProperties": False,
        },
    },
    "pincontract_errors": {
        "fn": tool_errors,
        "description": "诊断码百科：给 code 查单个码的含义与处理建议，不给就列全部。"
                       "看 check 报告里不认识的码时用它，别猜。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "诊断码，如 PIN_NUMBER_MISMATCH"},
            },
            "additionalProperties": False,
        },
    },
    "pincontract_plan": {
        "fn": tool_plan,
        "description": "引脚规划：在契约的空闲脚里按需求挑脚，给出每个分配的理由与排除清单。"
                       "只从 spare 脚里挑；I2C/SPI/UART 按组算脚。"
                       "strict=true 时需求分不全返回 isError:true。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot": {"type": "string", "description": "工程快照 JSON 路径"},
                "need": {"type": "string", "description": "需求，如 LED:2,I2C 或 KEY*3"},
                "rules": {"type": "string", "description": "规则表路径（默认内置那份）"},
                "controller": {"type": "array", "items": {"type": "string"},
                               "description": "只处理这些位号"},
                "project": {"type": "string", "description": "覆盖快照里的工程名"},
                "prefix": {"type": "string", "description": "宏前缀，默认 BOARD_"},
                "strict": {"type": "boolean", "description": "分配不足时返回 isError:true"},
            },
            "required": ["snapshot", "need"],
            "additionalProperties": False,
        },
    },
    "pincontract_compat": {
        "fn": tool_compat,
        "description": "契约兼容性：比较两份 contract.json 的公开宏面（含 PART/PIN_COUNT 与锁定脚），"
                       "给出 BREAKING/ADDITIVE/PATCH 结论与 SemVer 建议。"
                       "failOn 默认 breaking，达到门槛返回 isError:true。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "old": {"type": "string", "description": "改版前的 contract.json"},
                "new": {"type": "string", "description": "改版后的 contract.json"},
                "prefix": {"type": "string", "description": "宏前缀，默认 BOARD_"},
                "currentVersion": {"type": "string", "description": "当前版本号，给出下一版本建议"},
                "failOn": {"type": "string", "enum": ["breaking", "additive", "any", "none"],
                           "description": "达到该级别时 isError:true（默认 breaking）"},
            },
            "required": ["old", "new"],
            "additionalProperties": False,
        },
    },
}


# ---------------------------------------------------------------- 协议层


def _server_capabilities() -> dict[str, Any]:
    # 只声明 tools。没实现 resources/prompts 就不声明，客户端才不会来问。
    return {"tools": {"listChanged": False}}


def handle(msg: Any) -> dict[str, Any] | None:
    """处理一条消息，返回要写回的那条；通知返回 None。

    不在这里读写流，纯粹是数据进数据出——这样单测不用起子进程。
    """
    if not isinstance(msg, dict):
        return _error(None, -32600, "消息必须是 JSON 对象")
    if msg.get("jsonrpc") != "2.0":
        return _error(msg.get("id"), -32600, 'jsonrpc 必须是 "2.0"')

    method = msg.get("method")
    msg_id = msg.get("id")
    if not isinstance(method, str):
        # 带 id 却没有 method：客户端在发响应，本服务端不发请求，忽略。
        if msg_id is None:
            return None
        return _error(msg_id, -32600, "缺 method")

    if msg_id is None:
        # 通知：按协议不能回任何东西，包括错误。
        return None

    if method == "initialize":
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED_PROTOCOLS else LATEST_PROTOCOL
        return _result(msg_id, {
            "protocolVersion": version,
            "capabilities": _server_capabilities(),
            "serverInfo": {"name": SERVER_NAME, "title": "pincontract 引脚契约", "version": __version__},
            "instructions": INSTRUCTIONS,
        })

    if method == "ping":
        return _result(msg_id, {})

    if method == "tools/list":
        tools_out = []
        for name, spec in TOOLS.items():
            item = {"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]}
            # 声明了 outputSchema，客户端就知道 result 里有 structuredContent 可直取；
            # 不声明它只会去解析文本。九个工具都回结构化，所以统一声明一个宽松的
            # object schema——字段随工具而变，写死每个字段反而会随迭代失真。
            if spec.get("structured", True):
                item["outputSchema"] = {"type": "object"}
            tools_out.append(item)
        return _result(msg_id, {"tools": tools_out})

    if method == "tools/call":
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOLS:
            return _result(msg_id, _err("没有这个工具：{!r}。可用：{}".format(name, ", ".join(TOOLS))))
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _result(msg_id, _err("arguments 必须是对象（收到 {}）".format(type(args).__name__)))
        try:
            return _result(msg_id, TOOLS[name]["fn"](args))
        except ToolError as exc:
            return _result(msg_id, _err(str(exc)))
        except Exception as exc:  # noqa: BLE001 — 工具内部炸了也要回一条，不能让客户端挂着
            return _result(msg_id, _err("工具 {} 执行失败：{}: {}".format(name, type(exc).__name__, exc)))

    return _error(msg_id, -32601, "不支持的方法：{}".format(method))


def _result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def serve(stdin=None, stdout=None) -> int:
    """stdio 主循环：一行一条消息，读到 EOF 就退。"""
    src = stdin or sys.stdin
    dst = stdout or sys.stdout
    for line in src:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            # 解析失败连 id 都拿不到，只能 id=null。
            out = _error(None, -32700, "JSON 解析失败：{}".format(exc))
        else:
            out = handle(msg)
        if out is None:
            continue
        dst.write(json.dumps(out, ensure_ascii=False) + "\n")
        dst.flush()
    return 0


def selftest() -> int:
    """不接客户端跑一遍握手，CI 与本地都能验。

    只证明协议层通，不证明工具跑得对——工具靠各自的单测。
    """
    transcript = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "selftest", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "pincontract_errors", "arguments": {"code": "PIN_NUMBER_MISMATCH"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
    ]
    ok = True
    for msg in transcript:
        out = handle(msg)
        if out is None:
            print("  通知 {} 无响应（正确）".format(msg["method"]))
            continue
        if "error" in out:
            print("  {} -> JSON-RPC error {}".format(msg.get("method"), out["error"]))
            ok = False
            continue
        result = out["result"]
        if msg.get("method") == "tools/list":
            names = [t["name"] for t in result["tools"]]
            print("  tools/list -> {} 个工具：{}".format(len(names), ", ".join(names)))
        elif msg.get("method") == "tools/call":
            print("  tools/call {} -> isError={}".format(msg["params"]["name"], result["isError"]))
        else:
            print("  {} -> protocolVersion {}".format(msg["method"], result.get("protocolVersion")))
    print("协议自检：" + ("通过" if ok else "失败"))
    return 0 if ok else 1
