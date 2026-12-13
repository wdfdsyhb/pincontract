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

    def _pin_index(self) -> tuple[dict[str, Pin], dict[str, Pin]]:
        """按 (脚号, 大写脚名) 建一次索引，pins 变了自动重建。

        10k 脚规模的板子上，build_contract 会对同一颗器件反复取脚；
        线性扫在 256 脚的 MCU 上是 256 次比较乘上几十次调用，索引后是 O(1)。
        失效判据只认 pins 长度——真要在原位换掉一只脚（长度不变），
        调 invalidate_pin_index() 显式作废，比每次全量重建便宜。
        """
        cached = self.__dict__.get("_pin_idx")
        if cached is None or cached[0] != len(self.pins):
            by_number = {p.number: p for p in self.pins}
            by_name: dict[str, Pin] = {}
            for p in self.pins:
                by_name.setdefault(p.name.strip().upper(), p)
            cached = (len(self.pins), by_number, by_name)
            self.__dict__["_pin_idx"] = cached
        return cached[1], cached[2]

    def invalidate_pin_index(self) -> None:
        self.__dict__.pop("_pin_idx", None)

    def pin(self, number: str) -> Pin | None:
        return self._pin_index()[0].get(number)

    def pin_by_name(self, name: str) -> Pin | None:
        return self._pin_index()[1].get(name.strip().upper())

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

    def _index(self) -> tuple[dict[str, Component], dict[str, Net]]:
        """位号 / 网络名索引，按 (器件数, 网络数) 判失效。

        原来 component() 与 net() 是线性扫，build_contract 里按脚逐个查网络
        （contract.py 的 net_meta / meta 两处），10k 脚 × 10k 网络是平方级。
        索引只在列表长度变化时重建：append 会失效，原地替换不会——
        那种情况调 invalidate_index()。
        """
        cached = self.__dict__.get("_idx")
        key = (len(self.components), len(self.nets))
        if cached is None or cached[0] != key:
            by_desig: dict[str, Component] = {}
            for c in self.components:
                by_desig.setdefault(c.designator, c)
            by_net: dict[str, Net] = {}
            for n in self.nets:
                by_net.setdefault(n.net, n)
            cached = (key, by_desig, by_net)
            self.__dict__["_idx"] = cached
        return cached[1], cached[2]

    def invalidate_index(self) -> None:
        self.__dict__.pop("_idx", None)

    def component(self, designator: str) -> Component | None:
        return self._index()[0].get(designator)

    def net(self, name: str) -> Net | None:
        return self._index()[1].get(name)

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