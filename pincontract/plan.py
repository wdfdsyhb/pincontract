"""引脚规划建议：已有契约上空闲脚给新外设挑脚，并写清为什么挑它、为什么排除别的脚。

输入是 build_contract 的产物（spare / reservedReason / role / 已有信号）加一句需求：
    python -m pincontract plan snapshot.json --need "LED,KEY,I2C"
    python -m pincontract plan snapshot.json --need "LED:3"

只从 spare=True 的脚里挑——也就是「角色是 GPIO、规则给了固件脚号、没被保留规则占用、
当前没接信号」的脚。带保留理由的脚（strap / USB / SWD / 电源脚）进排除清单并写原因，
不参与排序。排序只是启发式：先按脚号，再按脚名里是否带 ADC 这类提示，不假装知道
板子的走线；最终由人确认。
"""

from __future__ import annotations

import re
from typing import Any

from .contract import Contract
from .emit.c_header import allocate_macro_names

__all__ = ["parse_needs", "plan_pins", "render_markdown"]


def parse_needs(text: str) -> list[dict[str, Any]]:
    """把 "LED,KEY,I2C:2,LED" 解析成需求列表：[{kind, count}]。"""
    out: list[dict[str, Any]] = []
    for raw in re.split(r"[,，;；]+", text or ""):
        item = raw.strip()
        if not item:
            continue
        count = 1
        m = re.match(r"^(.*?)(?::|x|×|\*)\s*(\d+)$", item, re.IGNORECASE)
        if m and m.group(1).strip():
            item = m.group(1).strip()
            count = max(1, int(m.group(2)))
        kind = _normalise_kind(item)
        out.append({"kind": kind, "count": count, "raw": item})
    return out


_KIND_ALIASES = {
    "LED": "LED", "LEDS": "LED", "指示灯": "LED",
    "KEY": "KEY", "KEYS": "KEY", "BUTTON": "KEY", "BUTTONS": "KEY", "按键": "KEY",
    "I2C": "I2C", "TWI": "I2C",
    "SPI": "SPI", "UART": "UART", "ADC": "ADC", "PWM": "PWM",
}


def _normalise_kind(name: str) -> str:
    key = name.strip().upper()
    return _KIND_ALIASES.get(key, key)


# 各类需求最少要几只脚（I2C 两线，SPI 至少 4 线但先按 1 只脚提醒）
_KIND_PINS = {"I2C": 2, "SPI": 4, "UART": 2, "ADC": 1, "PWM": 1, "LED": 1, "KEY": 1}

# 脚名/网络名里暗示不适合某类需求的词
_TRAITS = (
    ("ADC", re.compile(r"ADC|AIN|SENSE", re.IGNORECASE)),
    ("TOUCH", re.compile(r"TOUCH|T[0-9]+$", re.IGNORECASE)),
)


def _pin_traits(pin) -> list[str]:
    traits = []
    text = f"{pin.name} {pin.net or ''}"
    for trait, pat in _TRAITS:
        if pat.search(text):
            traits.append(trait)
    if pin.polarity:
        traits.append("polarity:" + pin.polarity)
    return traits


def _score_pin(pin, index: int) -> tuple[int, int, int]:
    """排序键：越小越优先。

    第一优先级：脚号可数值化时按数值升序（IO6 排在 IO47 前面）；
    第二优先级：名字里有 ADC/TOUCH 这类复用标签的降一级（通用 GPIO 更稳）。
    """
    try:
        num = int(re.sub(r"\D", "", pin.number) or "9999")
    except ValueError:
        num = 9999
    special = 1 if re.search(r"ADC|AIN|TOUCH|SENSE", pin.name, re.IGNORECASE) else 0
    return (special, num, index)


def plan_pins(contract: Contract, needs: list[dict[str, Any]], *, prefix: str = "BOARD_") -> dict[str, Any]:
    """从契约的空闲脚池里按需求分配脚，返回推荐、分配与排除理由。"""
    doc = contract.to_dict()
    macros = allocate_macro_names(doc, prefix)

    # 全量脚：spare 池与排除清单
    spare: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    seen_locs: set[tuple[str, str]] = set()
    for ctrl in contract.controllers:
        for idx, pin in enumerate(ctrl.pins):
            loc = (ctrl.designator, pin.number)
            if loc in seen_locs:
                continue
            seen_locs.add(loc)
            if pin.spare and pin.firmware_pin:
                spare.append({
                    "designator": ctrl.designator,
                    "pin": pin.number,
                    "pinName": pin.name,
                    "net": pin.net,
                    "firmwarePin": pin.firmware_pin,
                    "macro": macros.get(loc, ""),
                    "traits": _pin_traits(pin),
                    "score": _score_pin(pin, idx),
                })
            elif pin.reserved_reason:
                excluded.append({
                    "designator": ctrl.designator, "pin": pin.number,
                    "pinName": pin.name, "reason": pin.reserved_reason,
                    "kind": "reserved",
                })
            elif pin.assignable or (pin.role == "gpio"):
                excluded.append({
                    "designator": ctrl.designator, "pin": pin.number,
                    "pinName": pin.name,
                    "reason": "已接信号：{}".format(pin.net or pin.role_reason or "已占用"),
                    "kind": "in_use",
                })
            elif pin.role in ("power", "ground"):
                excluded.append({
                    "designator": ctrl.designator, "pin": pin.number,
                    "pinName": pin.name, "reason": pin.role_reason,
                    "kind": pin.role,
                })

    spare.sort(key=lambda c: c["score"])
    pool = list(spare)
    assignments: list[dict[str, Any]] = []
    notes: list[str] = []
    ranked_snapshot: list[dict[str, Any]] = []

    for need in needs:
        kind = need["kind"]
        want = int(need.get("count") or 1)
        per = max(1, int(need.get("pinsPer") or _KIND_PINS.get(kind, 1)))
        # I2C/SPI/UART 这类成组需求：需求个数 * 每路脚数；其余一类一脚
        grouped = kind in ("I2C", "SPI", "UART")
        slots = want * per if grouped else want
        # 记录这一步开始时的剩余候选（前 8），先后顺序随分配推进——
        # 不能用初始 spare 快照，否则已分出去的脚会再次出现在后面的需求里。
        ranked_snapshot.append({
            "kind": kind,
            "count": need.get("count", 1),
            "candidates": [
                {"designator": c["designator"], "pin": c["pin"], "pinName": c["pinName"],
                 "firmwarePin": c["firmwarePin"], "macro": c["macro"]}
                for c in pool[:8]
            ],
        })
        if grouped:
            # 成组需求整组分配，不拆半：I2C 只凑得出 SCL 没有 SDA 等于没分。
            groups = min(want, len(pool) // per)
            take = groups * per
            if groups < want:
                notes.append(
                    f"{kind}：空闲脚不够，需求 {want} 路共 {slots} 只，"
                    f"只剩 {len(pool)} 只，只凑得出 {groups} 路（{take} 只），不拆半"
                )
        else:
            take = min(want, len(pool))
            if take < want:
                notes.append(f"{kind}：空闲脚不够，需求 {want} 只，只分到 {take} 只")
        chosen = [pool.pop(0) for _ in range(take)]

        for i, cand in enumerate(chosen):
            why = [
                "当前空闲（spare），未被保留规则占用",
                "宏名 {}".format(cand["macro"]) if cand["macro"] else "无对应宏名",
            ]
            if cand["traits"]:
                why.append("特征：" + ", ".join(cand["traits"]))
            group = ""
            if kind in ("I2C", "SPI", "UART"):
                group = "第 {} 路".format(i // per + 1)
            assignments.append({
                "need": kind,
                "index": i + 1,
                "group": group,
                "designator": cand["designator"],
                "pin": cand["pin"],
                "pinName": cand["pinName"],
                "firmwarePin": cand["firmwarePin"],
                "macro": cand["macro"],
                "why": "；".join(why),
            })

    for key in ("I2C", "SPI", "UART"):
        existing = [s.net for s in contract.signals if key == "I2C" and re.search(r"I2C|SDA|SCL", s.net, re.I)]
        if key == "I2C" and existing:
            notes.append("当前契约已有 I2C 相关信号：{}；新增一路时确认从机地址不冲突".format("、".join(sorted(set(existing)))))

    requested = sum(
        (max(1, int(n.get("pinsPer") or _KIND_PINS.get(n["kind"], 1))) * int(n.get("count") or 1))
        if n["kind"] in ("I2C", "SPI", "UART") else int(n.get("count") or 1)
        for n in needs
    )
    return {
        "schemaVersion": 1,
        "needs": needs,
        "assignments": assignments,
        "excluded": excluded,
        "ranking": ranked_snapshot,
        "summary": {
            "requested": requested,
            "assigned": len(assignments),
            "shortage": requested - len(assignments),
            "sparePins": len(spare),
            "excluded": len(excluded),
            "notes": notes,
        },
    }


def render_markdown(payload: dict[str, Any]) -> str:
    s = payload["summary"]
    lines = [
        "# 引脚规划建议",
        "",
        "- 需求：{}".format("、".join(
            "{}×{}".format(n.get("raw", n["kind"]), n.get("count", 1)) for n in payload["needs"])),
        "- 结果：分配 {}/{} 只；当前空闲脚 {} 只；排除 {} 只".format(
            s["assigned"], s["requested"], s["sparePins"], s["excluded"]),
        "",
        "## 分配",
        "",
    ]
    if payload["assignments"]:
        lines += ["| 需求 | 序号 | 位号 | 脚号 | 脚名 | 固件引脚 | 宏 | 理由 |",
                  "|---|---|---|---|---|---|---|---|"]
        for a in payload["assignments"]:
            lines.append("| {} | {}{} | {} | {} | {} | {} | `{}` | {} |".format(
                a["need"], a["index"], (" " + a["group"]) if a.get("group") else "",
                a["designator"], a["pin"], a["pinName"], a["firmwarePin"],
                a["macro"], a["why"].replace("|", "\\|")))
    else:
        lines.append("没有可分配的脚。")
    lines += ["", "## 排除理由", ""]
    if payload["excluded"]:
        lines += ["| 位号 | 脚号 | 脚名 | 原因 | 类别 |", "|---|---|---|---|---|"]
        for e in payload["excluded"]:
            lines.append("| {} | {} | {} | {} | {} |".format(
                e["designator"], e["pin"], e["pinName"],
                e["reason"].replace("|", "\\|"), e["kind"]))
    else:
        lines.append("无。")
    if s["notes"]:
        lines += ["", "## 备注", ""]
        lines += ["- " + n for n in s["notes"]]
    if s.get("shortage", 0) > 0:
        lines += ["", "**分配不足：需求 {} 只，实际分到 {} 只，缺 {} 只。**".format(
            s["requested"], s["assigned"], s["shortage"])]
    lines.append("")
    return "\n".join(lines)
