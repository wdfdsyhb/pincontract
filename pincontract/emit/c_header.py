"""固件侧产物：C 头文件 + PlatformIO 片段 + Markdown 引脚表。

设计约束（来自真实痛点）：
- 生成的 .h 要能被直接 include，只用 C89 可用写法，不依赖 <stdint.h> 之外的东西，
  不生成任何函数或静态变量。
- 每个宏都带来源注释（位号.脚号 与 网络名），固件工程师在 IDE 里 hover
  就知道这个引脚是图上哪根线，不用回去翻原理图。
- 编号来源不明的脚不写宏，只写 UNRESOLVED 注释，避免"看起来有值实际是猜的"。
- 宏名撞名时用脚号后缀兜底：USB_D- 与 USB_D+ 归一化后同名，
  否则一个头文件里出现两个同名 #define，编译告警还查不出原因。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from ..contract import Contract

_BANNER = """/*
 * {filename}
 * 由 pincontract 从嘉立创EDA原理图网表生成 —— 请勿手改。
 *
 * 工程: {project}    图页: {page}
 * 快照: {snapshot_sha}  生成于 {generated_at}
 * 规则: {rule_path} ({rule_sha})
 *
 * 重新生成:
 *   python capture.py --project {project} --out snapshot.json --header {filename}
 *   （capture.py 内部即 easyeda sch read + sch list，不要手写 --page）
 */"""


def _san(text: str) -> str:
    out = re.sub(r"[^0-9A-Za-z]+", "_", str(text)).strip("_").upper()
    return out or "X"


def _macro_name(prefix: str, net: str) -> str:
    name = _san(net)
    if name[0].isdigit():
        name = "N" + name
    return prefix + name


def _c_comment(text) -> str:
    return str(text).replace("*/", "* /").replace("\n", " ")


def _esc(text) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def _pin_literal(firmware_pin: str) -> str:
    """纯数字给数字字面量，PA5 这种给字符串。"""
    if re.fullmatch(r"\d+", firmware_pin):
        return firmware_pin
    return '"' + _esc(firmware_pin) + '"'


def _unique_names(pins, base: str, used: set) -> dict:
    """给一组脚分配不重复的宏名：撞名时用脚号后缀区分。"""
    out = {}
    for pin in pins:
        raw = _macro_name(base, pin["net"] or pin["name"])
        if raw in used:
            candidate = raw + "_" + _san(pin["number"])
            n = 2
            while candidate in used:
                candidate = raw + "_" + _san(pin["number"]) + "_" + str(n)
                n += 1
            raw = candidate
        used.add(raw)
        out[pin["number"]] = raw
    return out


def render_header(
    contract: Contract,
    *,
    prefix: str = "BOARD_",
    rules_sha: str = "-",
    filename: str = "board_pins.h",
    rules_path: str = "fixtures/pin-rules.json",
) -> str:
    doc = contract.to_dict()
    src = doc["source"]
    lines = [
        _BANNER.format(
            filename=filename,
            project=src.get("project", "-"),
            page=src.get("page", "-"),
            snapshot_sha=str(src.get("snapshotSha256") or "-")[:16],
            generated_at=doc["generatedAt"],
            rule_sha=rules_sha[:16],
            rule_path=rules_path,
        )
    ]
    guard = re.sub(r"_+", "_", prefix + _san(Path(filename).stem) + "_H_")
    lines += ["", "#ifndef " + guard, "#define " + guard, "", "#include <stdint.h>", ""]

    used = set()

    for ctrl in doc["controllers"]:
        desig = _san(ctrl["designator"])
        lines.append("/* ---- 主控 {}  {}  ---- */".format(ctrl["designator"], _c_comment(ctrl["name"])))
        lines.append('#define {}{}_PART "{}"'.format(prefix, desig, _esc(ctrl["name"])))
        lines.append("#define {}{}_PIN_COUNT {}u".format(prefix, desig, ctrl["pinCount"]))
        lines.append("")

        assignable = [p for p in ctrl["pins"] if p["assignable"] and p["firmwarePin"]]
        names = _unique_names(assignable, prefix + desig + "_", used)
        for pin in assignable:
            macro = names[pin["number"]]
            lines.append(
                "/* {}.{} ({}) -> {}  [规则 {}] */".format(
                    ctrl["designator"], pin["number"], _c_comment(pin["name"]),
                    _c_comment(pin["net"] or ""), pin["firmwareRule"],
                )
            )
            lines.append("#define {} {}".format(macro, _pin_literal(pin["firmwarePin"])))
            lines.append('#define {}_NET "{}"'.format(macro, _esc(pin["net"] or "")))
        if not assignable:
            lines.append("/* 无已接信号的可分配脚 */")
        lines.append("")

        spare = [p for p in ctrl["pins"] if p["spare"] and p["firmwarePin"]]
        if spare:
            lines.append("/* ---- 空脚：可用但本版未接东西（改板时优先派活给这些脚）---- */")
            spare_names = _unique_names(spare, prefix + desig + "_SPARE_", used)
            for pin in spare:
                lines.append("/* {}.{} ({}) 空闲 */".format(ctrl["designator"], pin["number"], _c_comment(pin["name"])))
                lines.append("#define {} {}".format(spare_names[pin["number"]], _pin_literal(pin["firmwarePin"])))
            lines.append("")

    for ctrl in doc["controllers"]:
        locked = [p for p in ctrl["pins"] if not p["assignable"] and not p["spare"]]
        if not locked:
            continue
        lines.append("/* ---- {} 锁定脚：电源/地/固定功能/规则未覆盖，固件不要驱动 ---- */".format(ctrl["designator"]))
        locked_names = _unique_names(locked, prefix + _san(ctrl["designator"]) + "_LOCKED_", used)
        for pin in locked:
            why = pin["reservedReason"] or pin["roleReason"]
            lines.append("/* {}.{} {} [{}]: {} */".format(
                ctrl["designator"], pin["number"], _c_comment(pin["name"]), pin["role"], _c_comment(why)))
            if pin["firmwarePin"]:
                lines.append("#define {} {}".format(locked_names[pin["number"]], _pin_literal(pin["firmwarePin"])))
        lines.append("")

    if doc["unresolved"]:
        lines.append("/* ---- 未解析：规则没给出固件引脚号，必须人工补 ---- */")
        for item in doc["unresolved"]:
            lines.append("/* UNRESOLVED {}.{} {} net={} : {} */".format(
                item["designator"], item["pin"], _c_comment(item["pinName"]),
                _c_comment(item["net"]), _c_comment(item["reason"])))
        lines.append("")

    lines += ["#endif /* " + guard + " */", ""]
    return "\n".join(lines)


def render_platformio(contract: Contract, *, board: str = "BOARD_ID", env: str = "app") -> str:
    doc = contract.to_dict()
    lines = [
        "; 由 pincontract 生成 —— PlatformIO 片段，粘到 platformio.ini 的 env 段",
        "[env:" + env + "]",
        "board = " + board,
        "; 引脚映射（宏名与 board_pins.h 对应）",
    ]
    for ctrl in doc["controllers"]:
        desig = _san(ctrl["designator"])
        for pin in ctrl["pins"]:
            if not (pin["assignable"] or pin["spare"]) or not pin["firmwarePin"]:
                continue
            base = prefix_of(desig, pin["assignable"])
            macro = _macro_name(base, pin["net"] or pin["name"])
            lines.append("build_flags = -D{}={}".format(macro, pin["firmwarePin"]))
    lines.append("")
    return "\n".join(lines)


def prefix_of(desig: str, assignable: bool) -> str:
    return "BOARD_{}_".format(desig) if assignable else "BOARD_{}_SPARE_".format(desig)


def render_markdown(contract: Contract) -> str:
    doc = contract.to_dict()
    out = ["# 引脚契约", ""]
    out.append("- 工程：{}　图页：{}".format(doc["source"].get("project"), doc["source"].get("page")))
    out.append("- 快照 SHA256：{}".format(str(doc["source"].get("snapshotSha256") or "-")[:16]))
    out.append("- 生成时间：{}".format(doc["generatedAt"]))
    s = doc["summary"]
    out.append("- 主控 {} 个｜已接信号脚 {} 个｜空脚 {} 个｜信号 {} 条｜错误 {}｜警告 {}｜未解析 {}".format(
        s["controllers"], s["assignablePins"], s["sparePins"], s["signals"],
        s["errors"], s["warnings"], s["unresolved"]))
    out.append("")
    for ctrl in doc["controllers"]:
        out.append("## {} {}".format(ctrl["designator"], ctrl["name"]))
        out.append("")
        out.append("| 脚号 | 脚名 | 网络 | 角色 | 固件引脚 | 用途 |")
        out.append("|---|---|---|---|---|---|")
        for pin in ctrl["pins"]:
            if pin["assignable"]:
                use = "已接信号"
            elif pin["spare"]:
                use = "空闲可用"
            else:
                use = "锁定"
            out.append("| {} | {} | {} | {} | {} | {} |".format(
                pin["number"], pin["name"], pin["net"] or "", pin["role"],
                pin["firmwarePin"] or "-", use))
        out.append("")
    if doc["issues"]:
        out += ["## 问题", "", "| 级别 | 代码 | 对象 | 说明 | 修法 |", "|---|---|---|---|---|"]
        for i in doc["issues"]:
            out.append("| {} | {} | {} | {} | {} |".format(
                i["severity"], i["code"], i["subject"], i["message"], i["fix"]))
        out.append("")
    if doc["unresolved"]:
        out += ["## 未解析", "", "| 位号 | 脚 | 脚名 | 网络 | 原因 |", "|---|---|---|---|---|"]
        for u in doc["unresolved"]:
            out.append("| {} | {} | {} | {} | {} |".format(
                u["designator"], u["pin"], u["pinName"], u["net"] or "", u["reason"]))
        out.append("")
    return "\n".join(out)


def rule_sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
