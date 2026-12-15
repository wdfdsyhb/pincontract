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
from ..mdtext import cell

_BANNER = """/*
 * {filename}
 * 由 pincontract 从嘉立创EDA原理图网表生成 —— 请勿手改。
 *
 * 工程: {project}    图页: {page}
 * 快照: {snapshot_sha}  生成于 {generated_at}
 * 规则: {rule_path} ({rule_sha})
 *
 * 重新生成:
 *   python -m pincontract capture --project {project} --out snapshot.json --header {filename}
 *   （capture 内部即 easyeda sch read + sch list，不要手写 --page）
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


def _pio_value(firmware_pin: str) -> str:
    """platformio.ini 里的 -D 值写法。

    ini 解析器会先吃掉一层引号：写 -DX="PA5"，传到编译器就是裸标识符 PA5，
    报 'PA5' undeclared。实测三种写法（esp32-s3 真编译，platform espressif32 7.1.3）：
        -DX="PA5"      编译失败
        -DX=\"PA5\"    通过
        -DX='"PA5"'     通过
    这里统一用反斜杠转义形态，与 PIO 官方文档一致。
    纯数字不加引号，否则 C 里拿到的是字符串没法当脚号用。
    """
    if re.fullmatch(r"\d+", firmware_pin):
        return str(int(firmware_pin, 10))
    return '\\"' + _esc(firmware_pin) + '\\"'


def _pin_literal(firmware_pin: str) -> str:
    """纯数字给数字字面量（十进制、无前导零），PA5 这种给字符串。

    EDA 里脚名常写成 IO08 / IO010，直接抄进 #define 就是非法八进制：
    08 编译报错，010 被 C 当八进制 8——工具按字符串 "010" 比，两头都不对。
    这里一律落成十进制。
    """
    if re.fullmatch(r"\d+", firmware_pin):
        return str(int(firmware_pin, 10))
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
            # project/page 来自快照（--project 还能自由覆盖），带 */ 会提前
            # 终结 banner 注释；统一过 _c_comment。
            project=_c_comment(src.get("project", "-")),
            page=_c_comment(src.get("page", "-")),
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


def allocate_all_macro_names(doc: dict, prefix: str = "BOARD_") -> dict[tuple[str, str], tuple[str, str]]:
    """(位号, 脚号) → (宏名, 类别)，类别 assignable / spare / locked。

    分配顺序与 render_header 逐字一致：先整张板子的 assignable+spare（共用 used），
    再整张板子的 locked（继续共用 used）。锁定脚即使没有固件脚号也会参与命名、
    占用宏名（头文件里它只写注释不发宏），所以这里同样先命名再过滤。
    兼容性检查要看见头文件里真正生成的每一个宏，包括 LOCKED_*。
    """
    used: set[str] = set()
    out: dict[tuple[str, str], tuple[str, str]] = {}
    for ctrl in doc["controllers"]:
        desig = _san(ctrl["designator"])
        for kind, base in (
            ("assignable", prefix + desig + "_"),
            ("spare", prefix + desig + "_SPARE_"),
        ):
            group = [
                p for p in ctrl["pins"]
                if p[kind] and p["firmwarePin"]
            ]
            if not group:
                continue
            names = _unique_names(group, base, used)
            for pin in group:
                out[(ctrl["designator"], pin["number"])] = (names[pin["number"]], kind)
    for ctrl in doc["controllers"]:
        desig = _san(ctrl["designator"])
        locked = [p for p in ctrl["pins"] if not p["assignable"] and not p["spare"]]
        if not locked:
            continue
        names = _unique_names(locked, prefix + desig + "_LOCKED_", used)
        for pin in locked:
            if pin["firmwarePin"]:
                out[(ctrl["designator"], pin["number"])] = (names[pin["number"]], "locked")
    return out


def allocate_macro_names(doc: dict, prefix: str = "BOARD_") -> dict[tuple[str, str], str]:
    """一次性给所有脚分配宏名，(位号, 脚号) → 宏名。

    头文件和 PlatformIO 片段必须共用这一份分配结果，否则两边宏名对不上——
    固件里 -D 定义的宏和 include 进来的宏不是一个名字，编译期才发现。
    只返回 assignable 与 spare（PlatformIO 的 -D 只列这两类）。
    """
    return {
        loc: macro
        for loc, (macro, kind) in allocate_all_macro_names(doc, prefix).items()
        if kind != "locked"
    }


def render_platformio(
    contract: Contract,
    *,
    board: str = "BOARD_ID",
    env: str = "app",
    prefix: str = "BOARD_",
) -> str:
    """PlatformIO 片段。

    build_flags 在 ini 里是「一行键 + 缩进续行」的列表，不是一行一个 build_flags——
    后者只有最后一个生效，前面全被覆盖（评审实测踩过）。
    宏名与 board_pins.h 共用 allocate_macro_names，两边逐字一致。
    """
    doc = contract.to_dict()
    names = allocate_macro_names(doc, prefix)
    flags: list[str] = []
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            macro = names.get((ctrl["designator"], pin["number"]))
            if not macro:
                continue
            flags.append("-D{}={}".format(macro, _pio_value(pin["firmwarePin"])))
    lines = [
        "; 由 pincontract 生成 —— PlatformIO 片段，粘到 platformio.ini 的 env 段",
        "; 宏名与 board_pins.h 逐字一致，两边可以同时用",
        "[env:" + env + "]",
        "board = " + board,
    ]
    if flags:
        lines.append("build_flags =")
        lines.extend("    " + f for f in flags)
    else:
        lines.append("; 没有可导出的引脚宏")
    lines.append("")
    return "\n".join(lines)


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
            out.append("| " + " | ".join(cell(v) for v in (
                    pin["number"], pin["name"], pin["net"], pin["role"],
                    pin["firmwarePin"], use)) + " |")
        out.append("")
    if doc["issues"]:
        out += ["## 问题", "", "| 级别 | 代码 | 对象 | 说明 | 修法 |", "|---|---|---|---|---|"]
        for i in doc["issues"]:
            out.append("| " + " | ".join(cell(v) for v in (
                    i["severity"], i["code"], i["subject"], i["message"], i["fix"])) + " |")
        out.append("")
    if doc["unresolved"]:
        out += ["## 未解析", "", "| 位号 | 脚 | 脚名 | 网络 | 原因 |", "|---|---|---|---|---|"]
        for u in doc["unresolved"]:
            out.append("| " + " | ".join(cell(v) for v in (
                    u["designator"], u["pin"], u["pinName"], u["net"], u["reason"])) + " |")
        out.append("")
    return "\n".join(out)


def rule_sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()