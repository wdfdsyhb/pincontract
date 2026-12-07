"""两个原理图快照的变更清单：改版前后到底动了哪根线。

check 回答"固件跟图对不对得上"；diff 回答"这次改版动了什么"。
硬件把 LED 从 IO4 挪到 IO7、或新增一路传感器时，diff 给出逐脚变更，
可以直接贴进评审记录或当作固件改版的输入。

对账键：位号 + 脚号。器件级增删先报，器件内部的脚变更随后逐条报。
悬空在网络口径里显示为 -，不猜"悬空的原因"。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .model import Snapshot


@dataclass
class Change:
    code: str
    designator: str
    pin: str
    old: str
    new: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "designator": self.designator,
            "pin": self.pin,
            "old": self.old,
            "new": self.new,
            "message": self.message,
        }


def _pin_index(snap: Snapshot) -> dict[tuple[str, str], str | None]:
    out: dict[tuple[str, str], str | None] = {}
    for c in snap.components:
        for p in c.pins:
            out[(c.designator, p.number)] = p.net
    return out


def diff_snapshots(old: Snapshot, new: Snapshot) -> list[Change]:
    old_d = {c.designator for c in old.components}
    new_d = {c.designator for c in new.components}
    changes: list[Change] = []

    for d in sorted(new_d - old_d):
        changes.append(Change("COMP_ADDED", d, "-", "-", "-", "新增器件 " + d))
    for d in sorted(old_d - new_d):
        changes.append(Change("COMP_REMOVED", d, "-", "-", "-", "删除器件 " + d))

    a = _pin_index(old)
    b = _pin_index(new)
    common = old_d & new_d
    for key in sorted(a.keys() | b.keys()):
        if key[0] not in common:
            continue  # 器件级增删已经报过，不再逐脚刷屏
        o, n = a.get(key), b.get(key)
        if o == n:
            continue
        d, p = key
        shown_o = o or "-"
        shown_n = n or "-"
        if o is None:
            msg = f"{d}.{p} 新接网络 {n}（原来悬空）"
        elif n is None:
            msg = f"{d}.{p} 原来接 {o}，现在悬空"
        else:
            msg = f"{d}.{p} 从 {o} 改到 {n}"
        changes.append(Change("PIN_NET_CHANGED", d, p, shown_o, shown_n, msg))
    return changes
