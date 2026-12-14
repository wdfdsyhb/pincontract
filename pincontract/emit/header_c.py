"""排针侧产物：接线契约头文件 + Markdown 接线表。

和 c_header.py（MCU 侧）的区别：那边每条宏带一个"固件引脚号"，因为主控在板上，
脚号是确定的；这边主控不在板上，脚号由对接方自己定，能确定的只有"这根网络必须
接到某个 GPIO"。所以这里给的是网络名、方向、以及它落在哪个排针脚上——不编一个
不存在的引脚号出来。

宏形态：
- BOARD_<PORT>_PIN<n>   该排针脚上挂的网络名（字符串字面量），空脚为 "NC"
- BOARD_NET_<NAME>      网络名，供对接方做字符串比对
- BOARD_NET_<NAME>_DIR  方向（INPUT / OUTPUT / BIDIR / UNKNOWN）
- BOARD_NET_<NAME>_ON   落点清单 "U1.5,J2.6"（哪几个排针脚上都有它）
字符串而非数字是刻意的：数字会诱导人把它当 MCU 引脚号直接用，而它并不是。
"""

from __future__ import annotations

import hashlib

from ..header import HeaderContract
from ..mdtext import cell
from .c_header import _c_comment, _san

_BANNER = """/*
 * {filename}
 * 由 pincontract 从嘉立创EDA原理图网表生成的【排针侧】接线契约 —— 请勿手改。
 *
 * 工程: {project}    图页: {page}
 * 快照: {snapshot_sha}  生成于: {generated_at}
 *
 * 这块板没有主控（或者是载板/扩展板），对外接口是排针。
 * 本文件说明每根网络落在哪个排针脚上、方向是什么，由外部主控去接 GPIO。
 * 脚号不在这里给 —— 它取决于你用哪块主控、怎么排布，本工具不猜。
 *
 * 重新生成:
 *   python -m pincontract capture --project {project} --out snapshot.json
 *   python -m pincontract header snapshot.json --out board_header.h
 */"""

_DIR_MACRO = {
    "input": "INPUT",
    "output": "OUTPUT",
    "bidir": "BIDIR",
    "unknown": "UNKNOWN",
}


class _NameSpace:
    """一批宏名共用一张占用表，撞名就加序号。

    LED-A 和 LED_A 是两根不同的网络，_san 之后都是 LED_A ——不加序号就会在
    同一个头文件里出现两个同名 #define，后一个覆盖前一个，编译器只给个
    "redefined" 告警，实际生效的是哪根网络全看顺序。跨族也会撞：网络叫
    PIN01、排针位号叫 NET 时，BOARD_NET_PIN01 两边都想要。
    所以网络基名、_DIR、_ON、排针脚位宏全走同一个分配器。
    """

    def __init__(self) -> None:
        self.used: set[str] = set()

    def take(self, candidate: str) -> str:
        if candidate not in self.used:
            self.used.add(candidate)
            return candidate
        i = 2
        while "{}_{}".format(candidate, i) in self.used:
            i += 1
        name = "{}_{}".format(candidate, i)
        self.used.add(name)
        return name


def _port_macro(designator: str) -> str:
    return "BOARD_" + _san(designator)


def _net_base(net: str) -> str:
    return "BOARD_NET_" + _san(net)


def _render_pin_block(port, port_macro: str | None = None) -> list[str]:
    """一个排针的脚位宏。脚号补零到同宽，方便 grep 与目视对齐。"""
    lines: list[str] = []
    width = max(len(p.number) for p in port.pins) if port.pins else 1
    meta = []
    if port.pitch:
        meta.append(port.pitch + "mm")
    if port.rows:
        meta.append(str(port.rows) + "x")
    desc = port.name or port.footprint or ""
    lines.append(
        "/* {} — {}{} */".format(
            port.designator,
            _c_comment(desc),
            ("  " + " ".join(meta)) if meta else "",
        )
    )
    for pin in port.pins:
        num = pin.number.rjust(width, "0")
        value = '"' + _c_comment(pin.net) + '"' if pin.net else '"NC"'
        tail = pin.role if pin.role != "signal" else ""
        comment = ("  /* {} */".format(tail) if tail else "")
        lines.append(
            "#define {}_{}  {}{}".format(
                port_macro or _port_macro(port.designator), "PIN" + num, value, comment
            )
        )
    return lines


def render_header_c(contract: HeaderContract, *, filename: str = "board_header.h") -> str:
    src = contract.source
    body_sha = hashlib.sha256(str(contract.generated_at).encode("utf-8")).hexdigest()[:16]
    out: list[str] = [
        _BANNER.format(
            filename=filename,
            project=src.get("project") or "-",
            page=src.get("page") or "-",
            snapshot_sha=body_sha,
            generated_at=contract.generated_at,
        ),
        "",
        "#ifndef BOARD_HEADER_H",
        "#define BOARD_HEADER_H",
        "",
    ]

    # 先把所有宏名一次性分配完（网络在前、排针脚位在后），
    # 后面渲染只查表。逐条渲染时现分配的话，撞名会按遍历顺序前后不一致。
    ns = _NameSpace()
    base_of: dict[str, str] = {}
    port_of: dict[str, str] = {}
    for net in contract.nets:
        if net.role == "signal":
            base_of[net.net] = ns.take(_net_base(net.net))
    for port in contract.ports:
        port_of[port.designator] = ns.take(_port_macro(port.designator))

    signal_nets = [n for n in contract.nets if n.role == "signal"]
    out.append("/* ---------- 对外网络（外部主控需要驱动/采样的） ---------- */")
    if not signal_nets:
        out.append("/* 排针上没有信号网络 */")
    for net in signal_nets:
        base = base_of[net.net]
        out.append('#define {}  "{}"'.format(base, _c_comment(net.net)))
        out.append("#define {}_DIR  {}".format(base, _DIR_MACRO.get(net.direction, "UNKNOWN")))
        landings = ",".join("{}.{}".format(d, p) for d, p in net.header_pins)
        out.append('#define {}_ON  "{}"'.format(base, _c_comment(landings)))
        loads = ",".join("{}.{}".format(l.designator, l.pin) for l in net.loads)
        out.append(
            "   /* {} / {}{} */".format(
                net.direction,
                _c_comment(net.direction_reason),
                ("  板内: " + loads) if loads else "",
            )
        )
        out.append("")
    out.append("")

    out.append("/* ---------- 排针脚位（脚上挂的是哪根网络） ---------- */")
    for port in contract.ports:
        out.extend(_render_pin_block(port, port_of.get(port.designator)))
        out.append("")

    if contract.internal:
        out.append("/* ---------- 板内自足网络（不引到排针，无需外部驱动） ---------- */")
        for net in contract.internal:
            loads = ",".join("{}.{}".format(l.designator, l.pin) for l in net.loads)
            out.append("/*   {}  <- {} */".format(_c_comment(net.net), _c_comment(loads)))
        out.append("")

    out.append("#endif /* BOARD_HEADER_H */")
    out.append("")
    return "\n".join(out)


def render_header_markdown(contract: HeaderContract) -> str:
    src = contract.source
    s = contract.to_dict()["summary"]
    out: list[str] = []
    out.append("# 排针接线契约")
    out.append("")
    out.append(
        "工程 `{}` / 图页 `{}` / 生成于 {}".format(
            src.get("project") or "-", src.get("page") or "-", contract.generated_at
        )
    )
    out.append("")
    out.append(
        "排针 {} 个、脚位 {} 个、对外信号 {} 根（其中 {} 根能从排针摸到）、板内自足网络 {} 根。".format(
            s["ports"], s["portPins"], s["signalNets"], s["reachableNets"], s["internalNets"]
        )
    )
    out.append("")
    out.append("## 对外网络")
    out.append("")
    out.append("| 网络 | 方向 | 排针落点 | 板内负载 |")
    out.append("| --- | --- | --- | --- |")
    for net in contract.nets:
        if net.role != "signal":
            continue
        land = ", ".join("{}.{}".format(d, p) for d, p in net.header_pins) or "-"
        loads = ", ".join("{}.{}".format(l.designator, l.pin) for l in net.loads) or "-"
        out.append(
            "| {} | {} | {} | {} |".format(cell(net.net), cell(net.direction), cell(land), cell(loads))
        )
    out.append("")

    for port in contract.ports:
        out.append("## {} {}".format(port.designator, port.name or ""))
        out.append("")
        extra = []
        if port.footprint:
            extra.append("`{}`".format(port.footprint))
        if port.pitch:
            extra.append(port.pitch + "mm")
        if port.rows:
            extra.append("{} 排".format(port.rows))
        if extra:
            out.append(" / ".join(extra))
            out.append("")
        out.append("| 脚 | 网络 | 类型 |")
        out.append("| --- | --- | --- |")
        for pin in port.pins:
            out.append("| {} | {} | {} |".format(cell(pin.number), cell(pin.net or "-"), cell(pin.role)))
        out.append("")

    if contract.internal:
        out.append("## 板内自足网络")
        out.append("")
        out.append("这些网络只在板内器件之间走，排针上摸不到，不需要外部主控驱动。")
        out.append("")
        out.append("| 网络 | 板内负载 |")
        out.append("| --- | --- |")
        for net in contract.internal:
            loads = ", ".join("{}.{}".format(l.designator, l.pin) for l in net.loads) or "-"
            out.append("| {} | {} |".format(cell(net.net), cell(loads)))
        out.append("")

    if contract.issues:
        out.append("## 检查结果")
        out.append("")
        for issue in contract.issues:
            out.append(
                "- **{}** [{}] {} — {}".format(issue.code, issue.severity, issue.subject, issue.message)
            )
        out.append("")
    return "\n".join(out)
