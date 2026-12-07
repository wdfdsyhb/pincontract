"""契约生成：从一次原理图快照推出固件可用引脚表。

产物是一份可机器校验的契约（schemaVersion 1）：
  controllers[]  — 参与契约的 MCU，逐脚给 net / role / 固件引脚号 / 是否可分配
  signals[]      — 按网络聚合的信号，带端点与方向线索
  issues[]       — 生成阶段就违反约束的项（同名多点驱动、网络名与功能不符等）
  unresolved[]   — 规则没覆盖到、必须人工补的脚（不猜）

设计取舍：原理图不含"固件 GPIO 编号"，只有器件符号的脚名。编号一律由
pin-rules.json 的显式规则推导；推不出来就进 unresolved，绝不填默认值。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .model import Component, Snapshot
from .pinnames import variants as pin_variants
from .roles import classify_pin, is_mcu, is_passive, is_rail_net

SCHEMA_VERSION = 1


@dataclass
class RuleSet:
    families: list[dict[str, Any]]
    reserved: list[dict[str, Any]]
    directions: list[dict[str, Any]]
    note: str = ""

    @classmethod
    def load(cls, path: str | Path) -> "RuleSet":
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            families=list(doc.get("familyRules") or []),
            reserved=list(doc.get("reservedPins") or []),
            directions=list(doc.get("directionHints") or []),
            note=str(doc.get("note") or ""),
        )

    def firmware_pin(self, pin_name: str, component: Component) -> tuple[str | None, str]:
        """返回 (固件引脚号, 命中的规则 id)。

        真实器件库的符号脚名带功能后缀（PA5_SPI1_SCK、PA6/ADC12_IN6、IO4/U1TXD），
        规则表写的是裸端口名。这里按 pin_variants() 逐段试：原名先试，再试各段前缀。
        命中后仍用原始脚名做外部呈现——归一化只影响查找，不改证据。
        """
        for name in pin_variants(pin_name):
            for rule in self.families:
                pat = (rule.get("match") or {}).get("pinName")
                if not pat:
                    continue
                m = re.match(pat, name)
                if not m:
                    continue
                template = str(rule.get("gpio") or "")
                out = template
                for idx, group in enumerate(m.groups(), start=1):
                    out = out.replace(f"${idx}", group or "")
                if out and out != template:
                    return out, str(rule.get("id") or "unnamed")
        return None, ""

    def reserved_reason(self, pin_name: str, component: Component) -> str | None:
        """命中芯片固定功能脚（SWD/BOOT/XTAL/strap…）时返回原因。

        与 firmware_pin 同样要过归一化：符号脚名写成 PA13_SWDIO 时，
        只拿整名匹配会让 SWD 脚被当成普通 GPIO，固件就敢往上推挽输出。
        """
        blob = f"{component.name} {component.footprint} {component.component_type}".lower()
        for name in pin_variants(pin_name):
            for rule in self.reserved:
                family = str(rule.get("family") or "").lower()
                if family and family not in blob:
                    continue
                if re.match(str(rule.get("pattern") or ""), name):
                    return str(rule.get("reason") or "保留脚")
        return None

    def direction_hint(self, net: str) -> tuple[str, str, str] | None:
        for rule in self.directions:
            pat = str(rule.get("netPattern") or "")
            if pat and re.search(pat, net):
                return (
                    str(rule.get("direction") or "unknown"),
                    str(rule.get("confidence") or "hint"),
                    str(rule.get("reason") or ""),
                )
        return None


@dataclass
class ControllerPin:
    number: str
    name: str
    net: str | None
    role: str
    role_reason: str
    firmware_pin: str | None
    firmware_rule: str
    reserved_reason: str | None = None
    assignable: bool = False
    spare: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "name": self.name,
            "net": self.net,
            "role": self.role,
            "roleReason": self.role_reason,
            "firmwarePin": self.firmware_pin,
            "firmwareRule": self.firmware_rule,
            "reservedReason": self.reserved_reason,
            "assignable": self.assignable,
            "spare": self.spare,
        }


@dataclass
class Controller:
    designator: str
    name: str
    footprint: str
    supplier_id: str
    pins: list[ControllerPin] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "designator": self.designator,
            "name": self.name,
            "footprint": self.footprint,
            "supplierId": self.supplier_id,
            "pinCount": len(self.pins),
            "assignableCount": sum(1 for p in self.pins if p.assignable),
            "spareCount": sum(1 for p in self.pins if p.spare),
            "pins": [p.to_dict() for p in self.pins],
        }


@dataclass
class SignalEndpoint:
    designator: str
    pin: str
    pin_name: str
    kind: str  # controller | peripheral | passive | other

    def to_dict(self) -> dict[str, Any]:
        return {
            "designator": self.designator,
            "pin": self.pin,
            "pinName": self.pin_name,
            "kind": self.kind,
        }


@dataclass
class Signal:
    net: str
    endpoints: list[SignalEndpoint]
    controllers: list[tuple[str, str, str | None]]  # (designator, pin, firmwarePin)
    direction: str
    direction_confidence: str
    direction_reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "net": self.net,
            "direction": self.direction,
            "directionConfidence": self.direction_confidence,
            "directionReason": self.direction_reason,
            "controllers": [
                {"designator": d, "pin": p, "firmwarePin": f} for d, p, f in self.controllers
            ],
            "endpoints": [e.to_dict() for e in self.endpoints],
        }


@dataclass
class Issue:
    code: str
    severity: str
    subject: str
    message: str
    fix: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "subject": self.subject,
            "message": self.message,
            "fix": self.fix,
        }


@dataclass
class Contract:
    schema_version: int
    generated_at: str
    source: dict[str, Any]
    controllers: list[Controller]
    signals: list[Signal]
    issues: list[Issue]
    unresolved: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": self.schema_version,
            "generatedAt": self.generated_at,
            "source": self.source,
            "controllers": [c.to_dict() for c in self.controllers],
            "signals": [s.to_dict() for s in self.signals],
            "issues": [i.to_dict() for i in self.issues],
            "unresolved": self.unresolved,
            "summary": {
                "controllers": len(self.controllers),
                "assignablePins": sum(
                    1 for c in self.controllers for p in c.pins if p.assignable
                ),
                "sparePins": sum(1 for c in self.controllers for p in c.pins if p.spare),
                "signals": len(self.signals),
                "errors": sum(1 for i in self.issues if i.severity == "error"),
                "warnings": sum(1 for i in self.issues if i.severity == "warn"),
                "unresolved": len(self.unresolved),
            },
        }


def build_contract(
    snapshot: Snapshot,
    rules: RuleSet,
    *,
    controller_designators: list[str] | None = None,
    include_passive_nets: bool = False,
) -> Contract:
    controllers: list[Controller] = []
    controller_by_desig: dict[str, Controller] = {}
    issues: list[Issue] = []
    unresolved: list[dict[str, Any]] = []

    candidates = [c for c in snapshot.components if controller_designators is None or c.designator in controller_designators]
    if controller_designators:
        missing = [d for d in controller_designators if snapshot.component(d) is None]
        for d in missing:
            issues.append(
                Issue(
                    code="CONTROLLER_NOT_FOUND",
                    severity="error",
                    subject=d,
                    message=f"指定的主控 {d} 不在快照里",
                    fix="核对位号，或用 --list-controllers 列出快照里识别到的候选主控",
                )
            )

    for comp in candidates:
        if not is_mcu(comp):
            continue
        ctrl = Controller(
            designator=comp.designator,
            name=comp.name,
            footprint=comp.footprint,
            supplier_id=comp.supplier_id,
        )
        for pin in comp.pins:
            net_meta = snapshot.net(pin.net) if pin.net else None
            role = classify_pin(pin.name, pin.number, pin.net, bool(net_meta and net_meta.is_global))
            fw_pin, fw_rule = rules.firmware_pin(pin.name, comp)
            reserved = rules.reserved_reason(pin.name, comp)

            assignable = role.assignable and fw_pin is not None and reserved is None
            spare = role.spare and reserved is None
            if (role.assignable or role.spare) and fw_pin is None:
                unresolved.append(
                    {
                        "designator": comp.designator,
                        "pin": pin.number,
                        "pinName": pin.name,
                        "net": pin.net,
                        "reason": "找不到该脚名到固件引脚号的规则",
                        "fix": "在 fixtures/pin-rules.json 的 familyRules 里补一条 match.pinName 规则",
                    }
                )
            if role.assignable and reserved is not None:
                issues.append(
                    Issue(
                        code="RESERVED_PIN_USED",
                        severity="warn",
                        subject=f"{comp.designator}.{pin.number}",
                        message=f"{pin.name} 是保留脚却被当普通信号用：{reserved}",
                        fix="确认这是有意为之；固件侧不要把它配成通用推挽输出",
                    )
                )

            ctrl.pins.append(
                ControllerPin(
                    number=pin.number,
                    name=pin.name,
                    net=pin.net,
                    role=role.role,
                    role_reason=role.reason,
                    firmware_pin=fw_pin,
                    firmware_rule=fw_rule,
                    reserved_reason=reserved,
                    assignable=assignable,
                    spare=spare,
                )
            )
        controllers.append(ctrl)
        controller_by_desig[comp.designator] = ctrl

    if not controllers:
        issues.append(
            Issue(
                code="NO_CONTROLLER",
                severity="error",
                subject="-",
                message="快照里没有识别出主控（MCU）。契约的对象是主控的可分配脚，没有主控就无从生成",
                fix="用 --controller 显式指定位号，或在 pin-rules 里补该器件家族的特征词",
            )
        )

    signals = _build_signals(snapshot, rules, controllers, controller_by_desig, include_passive_nets)
    issues.extend(_cross_check_signals(signals, snapshot, controller_by_desig))

    return Contract(
        schema_version=SCHEMA_VERSION,
        generated_at=snapshot.captured_at,
        source={
            "project": snapshot.project,
            "page": snapshot.page,
            "snapshotSha256": snapshot.raw.get("sha256"),
            "snapshotPath": snapshot.raw.get("source"),
            "netlistAvailable": snapshot.netlist_available,
            "tool": "easyeda sch read (CLI 1.24.0)",
        },
        controllers=controllers,
        signals=signals,
        issues=issues,
        unresolved=unresolved,
    )


def _classify_endpoint(component: Component, controller_by_desig: dict[str, Controller]) -> str:
    if component.designator in controller_by_desig:
        return "controller"
    if is_passive(component):
        return "passive"
    return "peripheral"


def _build_signals(
    snapshot: Snapshot,
    rules: RuleSet,
    controllers: list[Controller],
    controller_by_desig: dict[str, Controller],
    include_passive_nets: bool,
) -> list[Signal]:
    by_key: dict[str, list[tuple[Component, Any]]] = {}
    for comp in snapshot.components:
        for pin in comp.pins:
            if not pin.net:
                continue
            by_key.setdefault(pin.net, []).append((comp, pin))

    signals: list[Signal] = []
    for net, members in sorted(by_key.items()):
        meta = snapshot.net(net)
        if is_rail_net(net, bool(meta and meta.is_global)):
            continue

        endpoints: list[SignalEndpoint] = []
        ctrl_hits: list[tuple[str, str, str | None]] = []
        touches_controller = False
        for comp, pin in members:
            kind = _classify_endpoint(comp, controller_by_desig)
            endpoints.append(
                SignalEndpoint(
                    designator=comp.designator,
                    pin=pin.number,
                    pin_name=pin.name,
                    kind=kind,
                )
            )
            if kind == "controller":
                touches_controller = True
                ctrl = controller_by_desig[comp.designator]
                cp = next((p for p in ctrl.pins if p.number == pin.number), None)
                ctrl_hits.append((comp.designator, pin.number, cp.firmware_pin if cp else None))

        non_passive = [e for e in endpoints if e.kind != "passive"]
        if not touches_controller and not include_passive_nets and len(non_passive) < 2:
            continue
        if not touches_controller and not include_passive_nets:
            # 主控没接的信号不进固件契约（固件碰不到），除非显式要求
            continue

        hint = rules.direction_hint(net)
        if hint:
            direction, confidence, reason = hint
        else:
            direction, confidence, reason = "unknown", "none", "规则表没有匹配到方向线索，需人判"

        signals.append(
            Signal(
                net=net,
                endpoints=endpoints,
                controllers=ctrl_hits,
                direction=direction,
                direction_confidence=confidence,
                direction_reason=reason,
            )
        )
    signals.sort(key=lambda s: s.net)
    return signals


def _pin_is_locked(controller_by_desig: dict[str, Controller], designator: str, number: str) -> bool:
    ctrl = controller_by_desig.get(designator)
    if ctrl is None:
        return False
    pin = next((p for p in ctrl.pins if p.number == number), None)
    if pin is None:
        return False
    return not (pin.assignable or pin.spare)


def _cross_check_signals(
    signals: list[Signal],
    snapshot: Snapshot,
    controller_by_desig: dict[str, Controller],
) -> list[Issue]:
    issues: list[Issue] = []
    fw_seen: dict[str, str] = {}

    for sig in signals:
        distinct_ctrl = {d for d, _p, _f in sig.controllers}
        if len(sig.controllers) >= 2:
            issues.append(
                Issue(
                    code="MULTI_CONTROLLER_PIN_ON_NET",
                    severity="error",
                    subject=sig.net,
                    message=(
                        f"网络 {sig.net} 同时挂了 {len(sig.controllers)} 个主控脚 "
                        f"({', '.join(d + '.' + p for d, p, _ in sig.controllers)})；"
                        "固件不能把这些脚同时当输出驱动"
                    ),
                    fix="在原理图上把多余的脚断开，或明确其中一个是输入/高阻（需在契约里标注例外）",
                )
            )
        if len(distinct_ctrl) == 1 and len(sig.controllers) >= 2:
            issues.append(
                Issue(
                    code="SAME_CONTROLLER_LOOPBACK",
                    severity="warn",
                    subject=sig.net,
                    message=f"同一主控的两个脚被短接在同一网络 {sig.net} 上",
                    fix="确认这是回环测试而非误连",
                )
            )
        for d, _p, fw in sig.controllers:
            if not fw:
                continue
            key = f"{d}:{fw}"
            if key in fw_seen:
                issues.append(
                    Issue(
                        code="DUPLICATE_FIRMWARE_PIN",
                        severity="error",
                        subject=key,
                        message=f"固件引脚 {fw} 被两个网络同时占用：{fw_seen[key]} 与 {sig.net}",
                        fix="同一物理脚只能承载一个信号；改原理图或改规则映射",
                    )
                )
            else:
                fw_seen[key] = sig.net

    # 单点网络：一个信号只挂一个器件（不是主控）时它是死网。
    # 但固定功能脚（EN/BOOT/USB）本来就是"只有主控一端"的用法，
    # 对它们报死网只是噪声，跳过。
    for sig in signals:
        non_ctrl = [e for e in sig.endpoints if e.kind != "controller"]
        if not sig.controllers or non_ctrl:
            continue
        fw_locked = all(
            _pin_is_locked(controller_by_desig, d, p) for d, p, _f in sig.controllers
        )
        if fw_locked:
            continue
        if True:
            issues.append(
                Issue(
                    code="DANGLING_SIGNAL",
                    severity="warn",
                    subject=sig.net,
                    message=f"网络 {sig.net} 只接了主控脚，没有接到任何外围器件",
                    fix="补上外设，或在原理图上标 NC 并从契约里移除",
                )
            )
    return issues
