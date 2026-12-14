"""排针侧契约：从原理图推出「对外接口 ↔ 网络 ↔ 板内负载」三方对照。

为什么单开一条路，不复用 build_contract：
排针脚名是纯数字序号（1、2、3…），没有 IO 语义。硬塞进 Controller 只会生成
一堆没人能用的固件宏，还会把「这块板根本没有主控」这件事糊过去——载板/扩展板
的真实交付物是接线契约：哪根网络由外部主控驱动、落在哪个排针脚、板内又接了
哪些负载。MCU 侧契约（gen）与排针侧契约（header）是同一份网表的两个方向，
各出各的，不互相冒充。

判定不靠位号前缀猜：真机上 U1/U2 就是两排 2×22 排针，靠 J 前缀判会把它们漏掉；
反过来 J 前缀也可能是继电器（J 是继电器标准位号）。所以先看封装，再看脚名形态。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .contract import Issue, RuleSet
from .model import Component, Snapshot
from .roles import is_ground_net, is_passive, is_power_net

SCHEMA_VERSION = 1
KIND = "header"

# 图框、网络标记、总线、纯图形：sch read 的 components[] 里也有它们，但不是器件。
_NON_PART_TYPES = frozenset({"sheet", "netflag", "netport", "bus", "graphic", "text"})

# 板载卡座（MicroSD / SIM）：也是"对外"，但语义是插卡不是排针引出。
# 混进排针脚位表会让接线表里出现一堆「卡片触点」，读的人当场懵。
_CARD_SOCKET_RE = re.compile(
    r"tf[_-]?smd|micro[_-]?sd|sd[_-]?card|tf[_-]?(?:card|socket)|sim[_-]?card|nano[_-]?sim",
    re.IGNORECASE,
)

# 排针/连接器封装：HDR-TH_22P-P2.54、CONN-TH_3P-P2.00、PZ254V、XH/PH/ZH/GH、JST。
_HEADER_FP_RE = re.compile(
    r"hdr[_-]|pin[_-]?header|\bheader\b|pz254|conn[_-]th|jst|molex|dupont"
    r"|\bxh[_-]?\d|\bph[_-]?\d|\bzh[_-]?\d|\bgh[_-]?\d|\bght[_-]?\d",
    re.IGNORECASE,
)

# 位号前缀能佐证，但不足以单独定案（继电器也用 J，P 是 PIC 常用位号）。
_HEADER_REF_PREFIXES = frozenset({"J", "CN", "CON"})

_PITCH_RE = re.compile(r"[_-]P(\d+\.\d+)", re.IGNORECASE)
_ROWS_RE = re.compile(r"(\d)\s*[*xX]\s*(\d+)\s*P", re.IGNORECASE)


@dataclass(frozen=True)
class HeaderPin:
    number: str
    name: str
    net: str | None
    role: str  # power / ground / signal / nc

    def to_dict(self) -> dict[str, Any]:
        return {"number": self.number, "name": self.name, "net": self.net, "role": self.role}


@dataclass
class HeaderPort:
    designator: str
    name: str
    footprint: str
    pitch: str | None
    rows: int | None
    pins: list[HeaderPin] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "designator": self.designator,
            "name": self.name,
            "footprint": self.footprint,
            "pitch": self.pitch,
            "rows": self.rows,
            "pinCount": len(self.pins),
            "pins": [p.to_dict() for p in self.pins],
        }


@dataclass(frozen=True)
class BoardLoad:
    designator: str
    name: str
    pin: str
    pin_name: str
    footprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "designator": self.designator,
            "name": self.name,
            "pin": self.pin,
            "pinName": self.pin_name,
            "footprint": self.footprint,
        }


@dataclass
class HeaderNet:
    net: str
    role: str  # power / ground / signal
    direction: str
    direction_confidence: str
    direction_reason: str
    header_pins: list[tuple[str, str]] = field(default_factory=list)
    loads: list[BoardLoad] = field(default_factory=list)
    passive_pins: int = 0

    @property
    def reachable(self) -> bool:
        """外部主控能不能在排针上摸到它。够不到的网络只能板内自足。"""
        return bool(self.header_pins)

    def to_dict(self) -> dict[str, Any]:
        return {
            "net": self.net,
            "role": self.role,
            "direction": self.direction,
            "directionConfidence": self.direction_confidence,
            "directionReason": self.direction_reason,
            "reachable": self.reachable,
            "headerPins": [{"designator": d, "pin": p} for d, p in self.header_pins],
            "loads": [l.to_dict() for l in self.loads],
            "passivePins": self.passive_pins,
        }


@dataclass
class HeaderContract:
    schema_version: int
    generated_at: str
    source: dict[str, Any]
    ports: list[HeaderPort]
    nets: list[HeaderNet]
    internal: list[HeaderNet]
    issues: list[Issue]

    def to_dict(self) -> dict[str, Any]:
        signal_nets = [n for n in self.nets if n.role == "signal"]
        return {
            "schemaVersion": self.schema_version,
            "kind": KIND,
            "generatedAt": self.generated_at,
            "source": self.source,
            "ports": [p.to_dict() for p in self.ports],
            "nets": [n.to_dict() for n in self.nets],
            "internal": [n.to_dict() for n in self.internal],
            "issues": [i.to_dict() for i in self.issues],
            "summary": {
                "ports": len(self.ports),
                "portPins": sum(len(p.pins) for p in self.ports),
                "signalNets": len(signal_nets),
                "reachableNets": sum(1 for n in signal_nets if n.reachable),
                "internalNets": len(self.internal),
                "loads": sum(len(n.loads) for n in self.nets),
                "errors": sum(1 for i in self.issues if i.severity == "error"),
                "warnings": sum(1 for i in self.issues if i.severity == "warn"),
            },
        }


def _all_numeric_pins(component: Component) -> bool:
    """脚名全是序号（'1'、'2'…）或干脆没名字——排针的形态。

    真芯片脚名至少有一个带语义（VDD、IO0、PA5、SDA），所以这条能反过来排除
    被误判成排针的小芯片；脚名为空时退回看脚号是否全数字。
    """
    if not component.pins:
        return False
    for pin in component.pins:
        name = (pin.name or "").strip()
        if name and not name.isdigit():
            return False
        if not (pin.number or "").strip().isdigit():
            return False
    return True


def is_header_port(component: Component) -> bool:
    """这颗器件是不是对外排针/连接器。

    顺序有讲究：先排除卡座（封装里带 TF-SMD 这类），再看封装是否明确是排针，
    最后才用位号前缀 + 全数字脚名兜底。真机上 U1/U2 是排针、J 前缀也可能是
    继电器，单看哪一条都会错。
    """
    if (component.component_type or "").strip().lower() in _NON_PART_TYPES:
        return False
    if not component.pins:
        return False
    fp = component.footprint or ""
    if _CARD_SOCKET_RE.search(fp):
        return False
    if _HEADER_FP_RE.search(fp):
        return True
    if component.ref_prefix in _HEADER_REF_PREFIXES and _all_numeric_pins(component):
        return True
    return False


def _pitch_of(component: Component) -> str | None:
    for blob in (component.footprint or "", component.name or ""):
        m = _PITCH_RE.search(blob)
        if m:
            return m.group(1)
    return None


def _rows_of(component: Component) -> int | None:
    for blob in (component.name or "", component.footprint or ""):
        m = _ROWS_RE.search(blob)
        if m:
            try:
                rows = int(m.group(1))
            except ValueError:
                continue
            if rows in (1, 2):
                return rows
    return None


def _pin_role(net: str | None, is_global: bool) -> str:
    if not net:
        return "nc"
    if is_ground_net(net, is_global):
        return "ground"
    if is_power_net(net, is_global):
        return "power"
    return "signal"


def build_header_contract(
    snapshot: Snapshot,
    rules: RuleSet,
    *,
    ports: list[str] | None = None,
) -> HeaderContract:
    wanted = {d.strip() for d in ports if d and d.strip()} if ports else None
    issues: list[Issue] = []

    if wanted is None:
        port_comps = [c for c in snapshot.components if is_header_port(c)]
    else:
        # 显式 --port 就是"我知道这是什么，别替我判断"。先自动筛再按 wanted 过滤，
        # 会让 X1 这种自定义封装、或者封装名不带 HDR-/PZ254 的连接器永远进不来，
        # 用户写了位号却收到 HEADER_NOT_FOUND，还以为是位号打错了。
        # 所以这一步只校验位号存在，形态判断降级成提示。
        by_desig = {c.designator: c for c in snapshot.components}
        port_comps = []
        for d in sorted(wanted):
            comp = by_desig.get(d)
            if comp is None:
                continue
            port_comps.append(comp)
            if not is_header_port(comp):
                issues.append(
                    Issue(
                        code="HEADER_PORT_NOT_RECOGNIZED",
                        severity="warn",
                        subject=d,
                        message=(
                            "{} 的封装/位号不像排针（{}），按你 --port 指定的当排针处理".format(
                                d, comp.footprint or comp.name or "无封装信息"
                            )
                        ),
                        fix="确认这确实是引出的对外接口；如果不是，去掉 --port 让它自动识别",
                    )
                )
        missing = sorted(wanted - {c.designator for c in port_comps})
        for d in missing:
            issues.append(
                Issue(
                    code="HEADER_NOT_FOUND",
                    severity="error",
                    subject=d,
                    message="快照里没有位号 {} 这颗器件，排针契约无从生成".format(d),
                    fix="核对位号；用 pincontract header <快照> --list-ports 看快照里都有哪些器件",
                )
            )
    port_comps.sort(key=lambda c: (c.designator[0], len(c.designator), c.designator))

    if not port_comps and not issues:
        subject = ",".join(sorted(wanted)) if wanted else "-"
        issues.append(
            Issue(
                code="HEADER_NOT_FOUND",
                severity="error",
                subject=subject,
                message=(
                    "快照里没有找到对外排针/连接器（位号 {}），排针契约无从生成".format(subject)
                    if wanted
                    else "快照里没有找到对外排针/连接器，排针契约无从生成"
                ),
                fix="确认快照抓的是载板/扩展板这一页；排针封装名要带 HDR-/CONN-TH/PZ254 这类特征，或用 --port 显式指定位号",
            )
        )

    # 排除板内负载时要用「全板的排针」，不是这次选中的那几排：--port U1 时
    # J2/J3 仍然是排针，把它们算成板内负载会让接线表凭空多出一列。
    # 显式 --port 指定的位号也算：它们本来就不是自动识别出来的，
    # 不并进来会被当成板内负载，接线表里凭空多出一堆"负载"。
    all_port_desigs = {c.designator for c in snapshot.components if is_header_port(c)}
    all_port_desigs |= {c.designator for c in port_comps}

    # 网络 → 排针落点
    landing: dict[str, list[tuple[str, str]]] = {}
    for comp in port_comps:
        for pin in comp.pins:
            if pin.net:
                landing.setdefault(pin.net, []).append((comp.designator, pin.number))

    # 网络 → 板内负载（排针以外的器件）
    loads_by_net: dict[str, list[BoardLoad]] = {}
    passive_by_net: dict[str, int] = {}
    for comp in snapshot.components:
        if comp.designator in all_port_desigs:
            continue
        for pin in comp.pins:
            if not pin.net:
                continue
            if is_passive(comp):
                passive_by_net[pin.net] = passive_by_net.get(pin.net, 0) + 1
            else:
                loads_by_net.setdefault(pin.net, []).append(
                    BoardLoad(
                        designator=comp.designator,
                        name=comp.name or "",
                        pin=pin.number,
                        pin_name=pin.name or "",
                        footprint=comp.footprint or "",
                    )
                )

    def _is_global(net: str) -> bool:
        meta = snapshot.net(net)
        return bool(meta and meta.is_global)

    def _mk_net(net: str) -> HeaderNet:
        role = _pin_role(net, _is_global(net))
        hint = rules.direction_hint(net)
        if hint:
            direction, confidence, reason = hint
        else:
            direction, confidence, reason = "unknown", "none", "规则表没有匹配到方向线索，需人判"
        loads = sorted(loads_by_net.get(net, []), key=lambda l: (l.designator, l.pin))
        return HeaderNet(
            net=net,
            role=role,
            direction=direction,
            direction_confidence=confidence,
            direction_reason=reason,
            header_pins=sorted(landing.get(net, [])),
            loads=loads,
            passive_pins=passive_by_net.get(net, 0),
        )

    nets: list[HeaderNet] = [_mk_net(net) for net in sorted(landing)]

    # 板内自足信号网络：板内负载接着、任何一排排针上都摸不到。
    # 电源/地不列——它们本来就不该引到排针。
    all_landing: dict[str, list[tuple[str, str]]] = {}
    for comp in snapshot.components:
        if comp.designator not in all_port_desigs:
            continue
        for pin in comp.pins:
            if pin.net:
                all_landing.setdefault(pin.net, []).append((comp.designator, pin.number))
    internal: list[HeaderNet] = []
    for net in sorted(loads_by_net):
        if net in all_landing:
            continue
        item = _mk_net(net)
        if item.role == "signal":
            internal.append(item)

    if port_comps and not any(n.role == "signal" for n in nets):
        issues.append(
            Issue(
                code="HEADER_NO_SIGNAL",
                severity="warn",
                subject=",".join(p.designator for p in port_comps[:4]),
                message="排针上只有电源和地，一个信号网络都没有，这大概率是电源排针而不是信号接口",
                fix="确认这份快照是载板/扩展板的信号页；若确实是电源排针，可忽略",
            )
        )

    ports_out: list[HeaderPort] = []
    for comp in port_comps:
        pins_out: list[HeaderPin] = []
        for pin in comp.pins:
            role = _pin_role(pin.net, _is_global(pin.net) if pin.net else False)
            pins_out.append(HeaderPin(number=pin.number, name=pin.name or "", net=pin.net, role=role))
        ports_out.append(
            HeaderPort(
                designator=comp.designator,
                name=comp.name or "",
                footprint=comp.footprint or "",
                pitch=_pitch_of(comp),
                rows=_rows_of(comp),
                pins=pins_out,
            )
        )

    return HeaderContract(
        schema_version=SCHEMA_VERSION,
        generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        source={
            "project": snapshot.project,
            "page": snapshot.page,
            "capturedAt": snapshot.captured_at,
        },
        ports=ports_out,
        nets=nets,
        internal=internal,
        issues=issues,
    )
