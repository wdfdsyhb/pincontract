"""数据模型：原理图快照 → 引脚契约。

字段严格对齐 easyeda CLI 1.25.2 的 `sch read` 输出（已核对连接器 dist/index.js
的 schematicRead 实现）：components[].{designator,primitiveId,componentType,name,
uniqueId,footprint,supplierId,x,y,pins[]}、pins[].{number,name,net}、
nets[].{net,pins[],degree,isGlobal}、floatingPins[]、netlistAvailable。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Pin:
    number: str
    name: str
    net: str | None

    @property
    def connected(self) -> bool:
        return bool(self.net)


@dataclass
class Component:
    designator: str
    primitive_id: str
    component_type: str
    name: str
    unique_id: str
    footprint: str
    supplier_id: str
    x: float | None
    y: float | None
    pins: list[Pin] = field(default_factory=list)

    def pin(self, number: str) -> Pin | None:
        for p in self.pins:
            if p.number == number:
                return p
        return None

    def pin_by_name(self, name: str) -> Pin | None:
        target = name.strip().upper()
        for p in self.pins:
            if p.name.strip().upper() == target:
                return p
        return None

    @property
    def ref_prefix(self) -> str:
        out = ""
        for ch in self.designator:
            if ch.isalpha():
                out += ch.upper()
            else:
                break
        return out


@dataclass(frozen=True)
class Net:
    net: str
    pins: tuple[str, ...]
    degree: int
    is_global: bool

    def members_of(self, designator: str) -> tuple[str, ...]:
        prefix = designator + "."
        return tuple(k[len(prefix):] for k in self.pins if k.startswith(prefix))


@dataclass
class Snapshot:
    """一次原理图读取的不可变证据。原始 dict 保留，便于审计与回放。"""

    project: str
    page: str
    captured_at: str
    netlist_available: bool
    components: list[Component]
    nets: list[Net]
    floating_pins: list[str]
    pcb_available: bool = False
    pcb_nets: list[Net] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    # 采集时被丢掉的条目。不能静默丢：位号缺失/脚号缺失意味着这块数据没法进契约，
    # 必须让上层能报出来，否则用户以为「全都对过了」。
    dropped: list[dict[str, Any]] = field(default_factory=list)

    def component(self, designator: str) -> Component | None:
        for c in self.components:
            if c.designator == designator:
                return c
        return None

    def net(self, name: str) -> Net | None:
        for n in self.nets:
            if n.net == name:
                return n
        return None

    def net_of(self, designator: str, pin_number: str) -> str | None:
        c = self.component(designator)
        if c is None:
            return None
        p = c.pin(pin_number)
        return p.net if p else None

    def pin_owner(self, key: str) -> str:
        return key.split(".", 1)[0]


class IngestError(Exception):
    """快照不可用（网表静音、字段缺失、版本不符）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
