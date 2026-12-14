"""两个原理图快照的变更清单：改版前后到底动了哪根线。

check 回答"固件跟图对不对得上"；diff 回答"这次改版动了什么"。
硬件把 LED 从 IO4 挪到 IO7、或新增一路传感器时，diff 给出逐脚变更，
可以直接贴进评审记录或当作固件改版的输入。

对账键：位号 + 脚号。器件级增删先报，器件内部的脚变更随后逐条报。
悬空在网络口径里显示为 -，不猜"悬空的原因"。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .model import Snapshot


# 库器件常把显示名写成 ={Manufacturer Part} 这种模板；capture 会把真型号回填进去。
# 这类变化是"补齐元数据"，不是换料。
_PLACEHOLDER = re.compile(r"^=\{.*\}$")


def _is_meta_name(name: str) -> bool:
    """空名或模板占位符：说明这个名字还没被回填过，不算器件身份。"""
    n = (name or "").strip()
    return not n or bool(_PLACEHOLDER.match(n))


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


def _attr_index(snap: Snapshot) -> dict[str, dict[str, str]]:
    """位号 → 器件身份属性。位号没变但器件换了，靠它抓。"""
    out: dict[str, dict[str, str]] = {}
    for c in snap.components:
        out[c.designator] = {
            "name": c.name or "",
            "footprint": c.footprint or "",
            "supplierId": c.supplier_id or "",
            "componentType": c.component_type or "",
        }
    return out


def _split_attr_diff(o: dict, n: dict) -> tuple[list[str], list[str]]:
    """把属性差异拆成（身份变更, 元数据变更）。

    身份 = 封装 / 器件类型 / 真名换真名。这三样变了，固件按旧器件写的
    驱动参数才真的作废，值得报 COMP_REPLACED。
    元数据 = supplierId 从空变成 C123、名字从 ={Manufacturer Part} 变成
    "ESP32-S3-WROOM-1-N8R8"。这些是 capture.enrich_names 的回填结果，
    跟换料无关。以前把它们算进 COMP_REPLACED，一次"没回填 vs 回填"的
    对照就能把所有器件报成替换（评审实测）。
    """
    identity: list[str] = []
    meta: list[str] = []
    if o.get("footprint") != n.get("footprint"):
        identity.append("footprint")
    if o.get("componentType") != n.get("componentType"):
        identity.append("componentType")
    on, nn = o.get("name", ""), n.get("name", "")
    if on != nn:
        if _is_meta_name(on) or _is_meta_name(nn):
            meta.append("name")
        else:
            identity.append("name")
    if o.get("supplierId") != n.get("supplierId"):
        meta.append("supplierId")
    return identity, meta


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

    # 位号没变、器件换了：只比引脚网络会得出"完全一致"，
    # 而实际上一颗 2N7002 被换成了 AO3400、或 LQFP-48 换成 LQFP-64，
    # 固件按旧器件写的驱动参数全作废。评审实测到这条漏报。
    oa, na = _attr_index(old), _attr_index(new)
    replaced: set[str] = set()
    for d in sorted(old_d & new_d):
        o, n = oa.get(d, {}), na.get(d, {})
        identity, meta = _split_attr_diff(o, n)
        if identity:
            detail = "；".join("{} {} -> {}".format(k, o.get(k) or "-", n.get(k) or "-") for k in identity)
            changes.append(Change("COMP_REPLACED", d, "-", o.get("name", "-"), n.get("name", "-"),
                                  "器件 {} 被替换（{}）".format(d, detail)))
            replaced.add(d)
        if meta:
            detail = "；".join("{} {} -> {}".format(k, o.get(k) or "-", n.get(k) or "-") for k in meta)
            changes.append(Change("COMP_METADATA_CHANGED", d, "-", o.get("name", "-"),
                                  n.get("name", "-"),
                                  "器件 {} 的元数据补齐或变更（{}），不算换料".format(d, detail)))

    a = _pin_index(old)
    b = _pin_index(new)
    common = old_d & new_d
    for key in sorted(a.keys() | b.keys()):
        if key[0] not in common:
            continue  # 器件级增删已经报过，不再逐脚刷屏
        # a.get() 返回 None 有两种含义：这脚原来不存在，或者存在但悬空。
        # 混在一起会漏事：删掉一只悬空脚时 o == n == None 直接 continue，
        # 报告"无变更"；删掉一只有网的脚则被报成"现在悬空"——两句话都不对。
        has_o, has_n = key in a, key in b
        o, n = a.get(key), b.get(key)
        if has_o and has_n and o == n:
            continue
        d, p = key
        shown_o = "-" if (not has_o or o is None) else o
        shown_n = "-" if (not has_n or n is None) else n
        if not has_o:
            changes.append(Change("PIN_ADDED", d, p, "-", shown_n,
                                  f"{d}.{p} 是新增的脚（接 {n}）" if n else f"{d}.{p} 是新增的脚（悬空）"))
            continue
        if not has_n:
            changes.append(Change("PIN_REMOVED", d, p, shown_o, "-",
                                  f"{d}.{p} 这只脚没了（原来接 {o}）" if o else f"{d}.{p} 这只脚没了（原来悬空）"))
            continue
        if o is None:
            msg = f"{d}.{p} 新接网络 {n}（原来悬空）"
        elif n is None:
            msg = f"{d}.{p} 原来接 {o}，现在悬空"
        else:
            msg = f"{d}.{p} 从 {o} 改到 {n}"
        changes.append(Change("PIN_NET_CHANGED", d, p, shown_o, shown_n, msg))
    return changes
