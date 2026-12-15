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
from .roles import classify_pin, is_ground_net, is_mcu, is_passive, is_rail_net

SCHEMA_VERSION = 1

# 家族别名的归一化表。规则表里可以只写左边的短名，
# 器件名里出现任意一个右侧片段就算命中。
# 加这张表的理由：真实器件名是 ESP32-S3-WROOM-1-N8R8、STM32F103C8T6、
# nRF52840-QIAA 这类带连字符和封装后缀的串，规则里写 "espressif" 永远匹配不上。
# 注意别把家族名展开得太宽：espressif 一旦展开成 esp32，
# 老 ESP32 的 strap 规则（IO0/2/4/5/12/15）就会误伤 ESP32-S3 板子。
_FAMILY_ALIASES: dict[str, tuple[str, ...]] = {
    "espressif": ("espressif", "esp32", "esp32s3", "esp32s2", "esp32c3", "esp32c6"),
    "esp32": ("esp32",),
    "esp32s3": ("esp32s3",),
    "stm32": ("stm32",),
    "nrf": ("nrf",),
    "rp2040": ("rp2040", "rp2350", "raspberrypi"),
}

# 家族根 → 更具体的型号。规则写宽家族时，器件如果是更具体的型号就不套用。
# 理由：ESP32（老）的 strap 脚是 IO0/2/5/12/15，ESP32-S3 的是 IO0/3/45/46。
# 把老 ESP32 的规则套到 S3 板上，会把能用的 IO4/IO5 锁死——评审实测踩过。
_FAMILY_SPECIFIC: dict[str, tuple[str, ...]] = {
    "esp32": ("esp32s3", "esp32s2", "esp32c3", "esp32c6", "esp32h2", "esp32p4"),
    "nrf": ("nrf52", "nrf53"),
}


def _norm_key(text: str) -> str:
    """小写并去掉一切非字母数字，用于家族名比对。

    ESP32-S3-WROOM-1-N8R8 → esp32s3wroom1n8r8，这样规则里的
    esp32s3 / n8r8 / espressif 都能在里面找到。
    """
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _family_matches(rule: dict[str, Any], blob: str) -> bool:
    """规则里的 family 是否匹配器件。空 family 视为通配（适用于所有芯片）。

    family 可以写成一个字符串，也可以写成数组（任一项命中即算）。

    单个字符串里的连字符/下划线当作「且」：esp32s3-n8r8 要求器件名里
    既有 esp32s3 又有 n8r8。这样带 PSRAM 的 ESP32-S3-WROOM-1-N8R8 会命中，
    同系列的 N4 不会——把 IO26..IO32 全标成保留脚对 N4 是错的。

    每个片段先过别名表展开（espressif → esp32/esp8266/…），
    因为真实器件名里根本不出现 espressif 这个词。
    """
    raw = rule.get("family", rule.get("families", rule.get("appliesTo")))
    if raw is None or raw == "":
        return True
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    for item in items:
        text = str(item).strip()
        if not text or text.lower() == "all" or text == "*":
            return True
        parts = [p for p in re.split(r"[^a-z0-9]+", text.lower()) if p]
        if not parts:
            return True
        if all(_part_in_blob(p, blob) for p in parts):
            return True
    return False


def _part_in_blob(part: str, blob: str) -> bool:
    """一个家族片段是否适用于这个器件（含别名展开与型号排他）。

    宽家族（esp32）遇到更具体的型号（esp32s3）时让位：
    器件是 ESP32-S3-WROOM-1 时，family=esp32 的规则不生效。
    """
    cands = {part, *(_norm_key(a) for a in _FAMILY_ALIASES.get(part, ()))}
    if not any(c and c in blob for c in cands):
        return False
    for specific in _FAMILY_SPECIFIC.get(part, ()):
        if specific in blob:
            return False
    return True


def _component_blob(component: Any) -> str:
    """器件名 + 封装 + 类型归一化后的串，家族匹配都吃这一份。"""
    if isinstance(component, str):
        return _norm_key(component)
    return _norm_key("{} {} {}".format(
        getattr(component, "name", ""),
        getattr(component, "footprint", ""),
        getattr(component, "component_type", ""),
    ))


def _compile_or_raise(pattern: str, where: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"{where} 的正则写坏了：{pattern!r}（{exc}）") from exc


@dataclass
class RuleSet:
    families: list[dict[str, Any]]
    reserved: list[dict[str, Any]]
    directions: list[dict[str, Any]]
    note: str = ""
    # 极性提示：网络名 → 有效电平。空着也能跑，但这时工具只能猜。
    polarities: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        # 规则表在 build_contract 里是热路径：每个主控脚、每个脚名变体都要把
        # 全部家族规则过一遍。原来每条规则每次都要 re.match(字符串)，re 模块
        # 自己那层缓存救不了 rule.get("match") 的字典遍历，也救不了
        # _family_matches 每次重新切 family 字符串。
        # 这里把"不随脚变"的部分一次性建好：编译好的正则、家族字符串的片段表、
        # 以及按器件 blob 缓存"哪些保留脚规则适用"。
        # 私有属性放 __dict__，不进 dataclass 字段，所以 asdict / == / 序列化都不受影响。
        fam: list[tuple[re.Pattern[str], str, str, tuple[str, ...] | None]] = []
        for rule in self.families:
            pat = (rule.get("match") or {}).get("pinName")
            template = str(rule.get("gpio") or "")
            if not pat or not template:
                continue
            rid = str(rule.get("id") or "unnamed")
            raw = rule.get("family", rule.get("families", rule.get("appliesTo")))
            if raw is None or raw == "":
                parts = None
            else:
                items = raw if isinstance(raw, (list, tuple)) else [raw]
                parts = tuple(str(i).strip() for i in items if str(i).strip()) or None
            fam.append((_compile_or_raise(pat, f"familyRules 的 {rid}.match.pinName"),
                        template, rid, parts))
        self.__dict__["_fam"] = fam

        res: list[tuple[re.Pattern[str], tuple[str, ...] | None, str]] = []
        for rule in self.reserved:
            pat = str(rule.get("pattern") or "")
            if not pat.strip():
                continue
            raw = rule.get("family", rule.get("families", rule.get("appliesTo")))
            if raw is None or raw == "":
                parts: tuple[str, ...] | None = None
            else:
                items = raw if isinstance(raw, (list, tuple)) else [raw]
                parts = tuple(str(i).strip() for i in items)
            res.append((_compile_or_raise(pat, f"reservedPins 的 {rule.get('id') or '?'}.pattern"),
                        parts, str(rule.get("reason") or "保留脚")))
        self.__dict__["_res"] = res
        self.__dict__["_res_cache"] = {}

        dirs: list[tuple[re.Pattern[str], str, str, str]] = []
        for rule in self.directions:
            pat = str(rule.get("netPattern") or "")
            if not pat:
                continue
            dirs.append((
                _compile_or_raise(pat, f"directionHints 的 {rule.get('id') or '?'}.netPattern"),
                str(rule.get("direction") or "unknown"),
                str(rule.get("confidence") or "hint"),
                str(rule.get("reason") or ""),
            ))
        self.__dict__["_dir"] = dirs

        pol: list[tuple[re.Pattern[str], str, str]] = []
        for rule in self.polarities:
            pat = str(rule.get("netPattern") or "")
            if not pat:
                continue
            level = str(rule.get("active") or "").strip().lower()
            flag = "GPIO_ACTIVE_LOW" if level in ("low", "active_low", "0") else "GPIO_ACTIVE_HIGH"
            pol.append((_compile_or_raise(pat, "polarityHints 的 netPattern"), flag,
                        str(rule.get("reason") or "规则表指定"))),
        self.__dict__["_pol"] = pol

    def polarity_of(self, net: str) -> tuple[str | None, str]:
        """网络名 → (GPIO flag, 依据)。规则表没写就返回 (None, "")。

        为什么要给规则表留这个口子：引脚有效电平是硬件事实，靠网络名尾部的 _N
        去猜只能猜对一半，猜错的表现是"编译通过、灯常亮"，比报错难查。
        能把极性写进规则表的人（看到 LED 接的是阴极还是阳极、按键是上拉还是下拉），
        就让他写进来，工具照抄；写不了的人才落到猜，并且必须标出来是猜的。
        """
        text = (net or "").strip()
        if not text:
            return None, ""
        for pat, flag, reason in self.__dict__.get("_pol") or []:
            if pat.search(text):
                return flag, reason
        return None, ""

    def _reserved_for(self, blob: str) -> list[tuple[re.Pattern[str], str]]:
        """按器件挑出适用的保留脚规则（同一颗芯片反复问时只算一次）。"""
        cache: dict[str, list[tuple[re.Pattern[str], str]]] = self.__dict__["_res_cache"]
        hit = cache.get(blob)
        if hit is None:
            hit = [
                (pat, reason)
                for pat, family, reason in self.__dict__["_res"]
                if family is None or _family_matches({"family": list(family)}, blob)
            ]
            cache[blob] = hit
        return hit

    @classmethod
    def load(cls, path: str | Path) -> "RuleSet":
        """读规则表，并且当场把每条正则编译一遍。

        不编译的话，一条写坏的 pinName 正则要等到真正跑到那个器件才炸，
        而且是从 re.match 里甩出 re.PatternError——用户看到的是 traceback，
        不是「哪条规则写错了」。这里提前验，错就报规则 id 和字段。
        """
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        # 规则表顶层写成一个数组（[1,2,3]）时 doc.get 会 AttributeError 甩栈。
        # 这里先认形状，给出人能读懂的报错（评审实测到的那条）。
        if not isinstance(doc, dict):
            raise ValueError("规则表顶层必须是对象（含 familyRules / reservedPins / directionHints），"
                             "拿到的是 {}".format(type(doc).__name__))
        families = list(doc.get("familyRules") or [])
        reserved = list(doc.get("reservedPins") or [])
        directions = list(doc.get("directionHints") or [])
        polarities = list(doc.get("polarityHints") or [])
        for group, label in (
            (families, "familyRules"),
            (reserved, "reservedPins"),
            (directions, "directionHints"),
            (polarities, "polarityHints"),
        ):
            for idx, rule in enumerate(group):
                if not isinstance(rule, dict):
                    raise ValueError(f"{label} 第 {idx + 1} 条不是对象：{rule!r}")
                rid = rule.get("id") or f"{label}[{idx}]"
                for key, value in rule.items():
                    if not isinstance(value, str):
                        continue
                    if key == "match":
                        continue
                    if key in ("pinName", "netName") or key.endswith("Pattern"):
                        _compile_or_raise(value, f"{label} 的 {rid}.{key}")
                if label == "reservedPins":
                    # 少写 pattern 会让 re.match("") 命中所有脚，整颗芯片锁死，
                    # 而 rules check 还会说"没发现问题"。这里直接拒收。
                    pat = rule.get("pattern")
                    if not isinstance(pat, str) or not pat.strip():
                        raise ValueError(
                            f"reservedPins 的 {rid} 缺 pattern（或为空）。"
                            "空 pattern 会命中全部引脚，请写明要锁的脚名正则，"
                            "例如 \"^PA13\" 或 \"^(?:IO0|IO3)$\""
                        )
                match = rule.get("match")
                if isinstance(match, dict):
                    for key, value in match.items():
                        if isinstance(value, str):
                            _compile_or_raise(value, f"{label} 的 {rid}.match.{key}")
        return cls(
            families=families,
            reserved=reserved,
            directions=directions,
            note=str(doc.get("note") or ""),
            polarities=polarities,
        )

    def firmware_pin(self, pin_name: str, component: Component | str) -> tuple[str | None, str]:
        """返回 (固件引脚号, 命中的规则 id)。

        真实器件库的符号脚名带功能后缀（PA5_SPI1_SCK、PA6/ADC12_IN6、IO4/U1TXD），
        规则表写的是裸端口名。这里按 pin_variants() 逐段试：原名先试，再试各段前缀。
        命中后仍用原始脚名做外部呈现——归一化只影响查找，不改证据。

        家族过滤（第四阶段）：每条规则带 appliesTo/family 时，只在器件名归一后
        命中该家族时才生效。以前不看家族，STC89 的 P1.0 会被 msp430-p 配走——
        形状相同不代表是同一颗芯片，宁可留 unresolved 也不猜。
        """
        blob = _norm_key(component) if isinstance(component, str) else _component_blob(component)
        for name in pin_variants(pin_name):
            for pat, template, rule_id, parts in self.__dict__["_fam"]:
                if parts is not None and not _family_matches({"family": list(parts)}, blob):
                    continue
                m = pat.match(name)
                if not m:
                    continue
                # 不含 $1 的模板是"固定编号"写法（pinName: ^LED_BUILTIN$ / gpio: "2"）。
                # 旧逻辑用"替换后是否变了"当命中判据，常量模板替换前后一样，永远不命中。
                if "$" not in template:
                    return template, rule_id
                out = template
                for idx, group in enumerate(m.groups(), start=1):
                    out = out.replace("$" + str(idx), group or "")
                if out and out != template:
                    return out, rule_id
        return None, ""

    def family_covered(self, component: Component | str) -> bool:
        """器件家族是否被任何 familyRules 覆盖。没覆盖 = 不猜编号，留 unresolved。"""
        blob = _norm_key(component) if isinstance(component, str) else _component_blob(component)
        for _pat, _template, _rid, parts in self.__dict__["_fam"]:
            if parts is None or _family_matches({"family": list(parts)}, blob):
                return True
        return False

    def reserved_reason(self, pin_name: str, component: Component) -> str | None:
        """命中芯片固定功能脚（SWD/BOOT/XTAL/strap…）时返回原因。

        与 firmware_pin 同样要过归一化：符号脚名写成 PA13_SWDIO 时，
        只拿整名匹配会让 SWD 脚被当成普通 GPIO，固件就敢往上推挽输出。

        家族匹配也必须归一化。真实器件名是 "ESP32-S3-WROOM-1-N8R8"，
        规则里写 "espressif" 或 "esp32s3-n8r8" 都匹配不上——带连字符、带后缀，
        结果整张 reservedPins 表静默失效，IO2/IO12/IO15 全被当成空闲脚。
        这里把两侧的非字母数字都去掉再比，并且允许一条规则挂多个家族别名。
        """
        blob = _component_blob(component)
        applicable = self._reserved_for(blob)
        if not applicable:
            return None
        for name in pin_variants(pin_name):
            for pat, reason in applicable:
                if pat.match(name):
                    return reason
        return None

    def direction_hint(self, net: str) -> tuple[str, str, str] | None:
        for pat, direction, confidence, reason in self.__dict__["_dir"]:
            if pat.search(net):
                return direction, confidence, reason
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
    # 有效电平。polarity_basis 说明这个值是怎么来的：
    # "fact" = 拓扑推出（LED 阳极/阴极接法）；"rule" = 规则表 polarityHints 明确写了；
    # "assumption" = 按网络名尾部 _N 猜的（在 firmware.py 里定）；
    # "" = 还没判（没网络、或导出器不关心）。
    polarity: str | None = None
    polarity_basis: str = ""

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
            "polarity": self.polarity,
            "polarityBasis": self.polarity_basis,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ControllerPin":
        """从契约 JSON 还原。

        必须显式列键，不能 **d 盲传：to_dict 用的驼峰键（roleReason）
        和字段名（role_reason）对不上，**d 会直接 TypeError；
        少写一个 spare 还会让空闲脚在 render 后凭空消失。
        """
        return cls(
            number=str(d["number"]),
            name=d.get("name") or "",
            net=d.get("net"),
            role=d.get("role") or "unknown",
            role_reason=d.get("roleReason") or "",
            firmware_pin=d.get("firmwarePin"),
            firmware_rule=d.get("firmwareRule") or "",
            reserved_reason=d.get("reservedReason"),
            assignable=bool(d.get("assignable")),
            spare=bool(d.get("spare")),
            polarity=d.get("polarity"),
            polarity_basis=str(d.get("polarityBasis") or ""),
        )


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

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Controller":
        return cls(
            designator=d["designator"],
            name=d.get("name") or "",
            footprint=d.get("footprint") or "",
            supplier_id=d.get("supplierId") or "",
            pins=[ControllerPin.from_dict(p) for p in d.get("pins", [])],
        )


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

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SignalEndpoint":
        return cls(
            designator=d["designator"],
            pin=str(d["pin"]),
            pin_name=d.get("pinName") or "",
            kind=d.get("kind") or "other",
        )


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

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Signal":
        return cls(
            net=d["net"],
            endpoints=[SignalEndpoint.from_dict(e) for e in d.get("endpoints", [])],
            controllers=[
                (c["designator"], str(c["pin"]), c.get("firmwarePin"))
                for c in d.get("controllers", [])
            ],
            direction=d.get("direction") or "unknown",
            direction_confidence=d.get("directionConfidence") or "none",
            direction_reason=d.get("directionReason") or "",
        )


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

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Issue":
        return cls(
            code=d["code"],
            severity=d.get("severity") or "info",
            subject=d.get("subject") or "-",
            message=d.get("message") or "",
            fix=d.get("fix") or "",
        )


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

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Contract":
        """把 gen --json 写出的契约读回来。render/diff 都走这里，不各写一份。"""
        return cls(
            schema_version=int(d.get("schemaVersion", 1)),
            generated_at=d.get("generatedAt") or "-",
            source=d.get("source") or {},
            controllers=[Controller.from_dict(c) for c in d.get("controllers", [])],
            signals=[Signal.from_dict(s) for s in d.get("signals", [])],
            issues=[Issue.from_dict(i) for i in d.get("issues", [])],
            unresolved=list(d.get("unresolved", [])),
        )


# ---------------------------------------------------------------- 极性事实推导
#
# 极性有三个来源，强度从高到低：拓扑事实（fact）> 规则表（rule）> 按网络名猜（assumption）。
# 拓扑能定死的只有最常见的一种：一只 LED（或别的单向器件）串在「主控脚—限流电阻—LED」
# 这条路上，另一端接电源或地。这时脚的有效电平由电路结构决定，不需要查表。
# 判断很保守：只认 2 脚 LED 类器件、引脚名能认出阳极/阴极、链路上电阻不改变逻辑。
_LED_NAME_RE = None


def _is_led(component) -> bool:
    import re as _re
    global _LED_NAME_RE
    if _LED_NAME_RE is None:
        _LED_NAME_RE = _re.compile(r"led|发光|light[_ ]?emitting", _re.IGNORECASE)
    blob = "{} {} {}".format(component.name or "", component.footprint or "", component.component_type or "")
    return bool(_LED_NAME_RE.search(blob))


def _is_series_resistor(comp) -> bool:
    return bool(comp.designator[:1].upper() == "R" and len(comp.pins) == 2)


def _terminal_kinds(net_name: str, snapshot: Snapshot, depth: int = 0) -> set:
    """一个网络最终接到哪里：地、正电源，或经一只串联电阻再接到它们。"""
    kinds = set()
    if not net_name:
        return kinds
    if _is_ground(net_name, snapshot):
        kinds.add("ground")
    if _is_positive_rail(net_name, snapshot):
        kinds.add("positive")
    if kinds or depth >= 2:
        return kinds
    net = snapshot.net(net_name)
    if net is None:
        return kinds
    for member in net.pins:
        if "." not in member:
            continue
        desig, _num = member.split(".", 1)
        comp = snapshot.component(desig)
        if comp is None or not _is_series_resistor(comp):
            continue
        for p in comp.pins:
            if p.net and p.net != net_name:
                kinds |= _terminal_kinds(p.net, snapshot, depth + 1)
    return kinds


def _led_polarity_candidates(pin_net: str, snapshot: Snapshot, depth: int = 0) -> set:
    """从主控脚的网络出发，收集拓扑能推出来的全部有效电平（高 / 低）。

    不遇到第一个就下结论：同一条网络上可能挂着两只接法相反的 LED，
    一只阳极接脚、阴极接地（高有效），另一只阴极接脚、阳极接正电源（低有效）。
    这种拓扑本身自相矛盾，推不出唯一极性——调用方看集合大小：1 个才是事实，
    2 个就是冲突，交给人工确认。
    """
    found = set()
    net = snapshot.net(pin_net)
    if net is None:
        return found
    for member in net.pins:
        if "." not in member:
            continue
        desig, _num = member.split(".", 1)
        comp = snapshot.component(desig)
        if comp is None:
            continue
        if _is_led(comp):
            if len(comp.pins) != 2:
                continue
            anode = cathode = None
            for p in comp.pins:
                nm = (p.name or "").strip().upper()
                if nm in ("A", "ANODE", "+"):
                    anode = p
                elif nm in ("K", "C", "CATHODE", "-"):
                    cathode = p
            if anode is None or cathode is None:
                continue
            if anode.net == pin_net and cathode.net:
                if "ground" in _terminal_kinds(cathode.net, snapshot):
                    found.add("GPIO_ACTIVE_HIGH")
            if cathode.net == pin_net and anode.net:
                if "positive" in _terminal_kinds(anode.net, snapshot):
                    found.add("GPIO_ACTIVE_LOW")
            continue
        if _is_series_resistor(comp) and depth < 2:
            for p in comp.pins:
                if p.net and p.net != pin_net:
                    found |= _led_polarity_candidates(p.net, snapshot, depth + 1)
    return found


def _led_polarity(pin_net: str, snapshot: Snapshot, depth: int = 0) -> str | None:
    """从拓扑推出主控脚的有效电平；推不出或有矛盾都返回 None（不猜）。"""
    cands = _led_polarity_candidates(pin_net, snapshot, depth)
    if len(cands) == 1:
        return next(iter(cands))
    return None


def _net_is_ground_or_positive(net_name: str, snapshot: Snapshot) -> bool:
    return _is_ground(net_name, snapshot) or _is_positive_rail(net_name, snapshot)


def _is_ground(net_name: str, snapshot: Snapshot) -> bool:
    meta = snapshot.net(net_name)
    return is_ground_net(net_name, bool(meta and meta.is_global))


def _is_positive_rail(net_name: str, snapshot: Snapshot) -> bool:
    if _is_ground(net_name, snapshot):
        return False
    meta = snapshot.net(net_name)
    if is_rail_net(net_name, bool(meta and meta.is_global)):
        return True
    # 排针/连接器上的正电源（3V3、5V、VCC 等）不是 is_rail_net 全认，靠名字兜底。
    import re as _re
    return bool(_re.search(r"^(?:\+?\d+(?:\.\d+)?V\d*|VCC|VDD|3V3|5V|BAT)\b", net_name or "", _re.IGNORECASE))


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

    # 采集阶段丢掉的条目要浮到契约上，不能只在解析里消失。
    for item in snapshot.dropped:
        if item.get("kind") == "component":
            issues.append(
                Issue(
                    code="COMPONENT_WITHOUT_DESIGNATOR",
                    severity="warn",
                    subject=item.get("name") or item.get("primitiveId") or "-",
                    message="快照里有一个器件没有位号（{}），已从契约中排除".format(
                        item.get("name") or item.get("primitiveId") or "无名字"),
                    fix="回原理图给它编个位号（工具 → 位号管理器），否则它在契约和 PCB 对账里都不存在",
                )
            )
        elif item.get("kind") in ("duplicate", "duplicate_merged"):
            # 分段导出的同一器件记录：已按脚号合并，但要在契约里留痕，
            # 免得用户以为脚是凭空多出来的。冲突脚是同号不同内容，需要人核。
            conflicts = item.get("conflictPins") or []
            issues.append(
                Issue(
                    code="DUPLICATE_COMPONENT_MERGED",
                    severity="warn" if not conflicts else "error",
                    subject=str(item.get("designator") or "-"),
                    message="位号 {} 有同一 primitiveId 的分段记录，已按脚号合并（合并脚 {}；脚号冲突 {}）".format(
                        item.get("designator") or "-",
                        ",".join(item.get("mergedPins") or []) or "无",
                        ",".join(conflicts) or "无"),
                    fix="核对合并后的器件脚是否完整；同号不同内容的脚以原理图为准",
                )
            )
        elif item.get("kind") == "net_dropped":
            issues.append(
                Issue(
                    code="NET_MEMBER_GHOST",
                    severity="warn",
                    subject=str(item.get("net") or "-"),
                    message="网络 {} 的成员全不在任何器件脚上，整条已剔除".format(
                        item.get("net") or "-"),
                    fix="网表可能过期或导出缺页，重新跑 easyeda sch read 取快照",
                )
            )
        elif item.get("kind") == "net_member":
            # 网表里的成员脚不在任何器件上：契约剔除了它，但要留痕——
            # 静默剔除会让"图侧少一只脚"和"板侧多一只脚"各自成谜。
            pins = item.get("pins") or []
            issues.append(
                Issue(
                    code="NET_MEMBER_GHOST",
                    severity="warn",
                    subject=str(item.get("net") or "-"),
                    message="网络 {} 的成员 {} 不在任何器件脚上，已从契约剔除".format(
                        item.get("net") or "-", ",".join(pins) or "无"),
                    fix="网表可能过期或导出缺页，重新跑 easyeda sch read 取快照",
                )
            )
        elif item.get("kind") == "pin":
            issues.append(
                Issue(
                    code="PIN_WITHOUT_NUMBER",
                    severity="warn",
                    subject="{}.?".format(item.get("designator") or "-"),
                    message="器件 {} 的脚 {} 没有编号，已从契约中排除（它挂的网络是 {}）".format(
                        item.get("designator") or "-",
                        item.get("name") or "无名",
                        item.get("net") or "空"),
                    fix="检查符号库这个脚是否漏编号；没有编号的脚在 PCB 上对不上焊盘",
                )
            )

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
        # --controller 显式指定是无条件信任的强制入口：即使自动识别判它不是主控
        # （名字带 jtag、封装怪、位号非标准），也照样纳入契约。否则显式指定就废了。
        forced = bool(controller_designators) and comp.designator in controller_designators
        if not forced and not is_mcu(comp):
            continue
        if forced and not is_mcu(comp):
            issues.append(
                Issue(
                    code="CONTROLLER_FORCED",
                    severity="info",
                    subject=comp.designator,
                    message=f"位号 {comp.designator} 未被自动识别为主控，但 --controller 显式指定，已强制纳入",
                    fix="确认该位号确实是主控；显式指定会跳过自动识别",
                )
            )
        if not rules.family_covered(comp):
            issues.append(
                Issue(
                    code="FAMILY_UNCOVERED",
                    severity="warn",
                    subject=comp.designator,
                    message="主控 {}（{}）不在规则表任何家族里，引脚名 → 固件脚号全部落到未解析，不会猜".format(
                        comp.designator, comp.name or "?"),
                    fix="在 pin-rules.json 的 familyRules 里补该家族的 match.pinName / gpio 规则",
                )
            )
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

            # 极性来源分三级：拓扑事实（fact）> 规则表（rule）> 导出器按网络名猜（assumption）。
            # 先看电路能不能把电平定死（LED 阳极接脚、阴极接地之类），推不出才查规则表；
            # 都没有就留空，由导出器猜并标成 assumption——猜出来的东西不能长着事实的脸。
            polarity: str | None = None
            polarity_basis = ""
            cands = _led_polarity_candidates(pin.net or "", snapshot) if pin.net else set()
            if len(cands) == 1:
                polarity, polarity_basis = next(iter(cands)), "fact"
            elif len(cands) > 1:
                # 拓扑自相矛盾：不拿先遇到的那只 LED 当事实，也不退回规则表硬套，
                # 留空并报一条 warn，让导出器按 assumption 标出来。
                issues.append(
                    Issue(
                        code="POLARITY_CONFLICT",
                        severity="warn",
                        subject=pin.net or f"{comp.designator}.{pin.number}",
                        message="网络 {} 上挂着接法相反的单向器件（既推得出高有效也推得出低有效），{}：拓扑极性冲突，需人工确认".format(
                            pin.net, comp.designator + "." + pin.number),
                        fix="核对同一网络上 LED/二极管的阳极阴极方向与限流电阻；改原理图消除矛盾后重抓快照",
                    )
                )
            else:
                polarity, _why = rules.polarity_of(pin.net or "")
                if polarity:
                    polarity_basis = "rule"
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
                    polarity=polarity,
                    polarity_basis=polarity_basis,
                )
            )
        controllers.append(ctrl)
        controller_by_desig[comp.designator] = ctrl
        # 只判"有没有主控"不判"有没有脚"会漏掉另一种空壳：主控进了契约、
        # 名下脚全被丢弃（PIN_WITHOUT_NUMBER 等 warn 只把脚降级），生成出
        # 几十行空头文件还 exit 0。这里升级成 error 兜底。
        if not ctrl.pins:
            issues.append(
                Issue(
                    code="CONTROLLER_WITHOUT_PINS",
                    severity="error",
                    subject=comp.designator,
                    message="主控 {} 进入了契约，但名下 0 只脚：全部被丢弃或没有可归类的脚，契约是空壳".format(comp.designator),
                    fix="检查快照里该器件的脚（pin.pinNumber 是否为空）；用 --controller 换位号或修规则表",
                )
            )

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
            "tool": "easyeda sch read (CLI 1.25.2)",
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
        # 只有「两个不同的主控」抢同一网络才算冲突。
        # 同一主控的两个脚短接是回环/测试，单独报 SAME_CONTROLLER_LOOPBACK。
        if len(distinct_ctrl) >= 2:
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