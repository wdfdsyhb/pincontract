"""PCB 实测网络对账：原理图契约（第 1 层）↔ 固件宏（第 2 层）↔ 板上真实连接（第 3 层）。

check 主体在 lint.py（图↔固件）；本模块只做图↔板这一跳，数据来自快照里
capture --with-pcb 写入的可选 pcb 块。没有这块就完全跳过，两层校验不受影响。

判定取舍：
- 图有板无 = error：改图后忘跑 import-changes，板上少一整条网络，真事故。
- 成员不一致 = error：网络导进去了但少了/多了脚，回流焊完才发现那种。
- 板有图无 = warn：测试点、机械孔网络、改板痕迹都合法存在，卡 CI 就是噪声。
- 对账键是网络名 + 成员脚集合（designator.pin），和 sch read 权威网表同一口径。
"""

from __future__ import annotations

from .lint import Conflict
from .model import Snapshot


def compare_pcb(snapshot: Snapshot) -> list[Conflict]:
    if not snapshot.pcb_available:
        return []

    sch: dict[str, set[str]] = {n.net: set(n.pins) for n in snapshot.nets}
    pcb: dict[str, set[str]] = {n.net: set(n.pins) for n in snapshot.pcb_nets}

    conflicts: list[Conflict] = []

    def _owners(keys) -> set[str]:
        return {k.split(".", 1)[0] for k in keys if "." in k}

    for name, members in sch.items():
        board = pcb.get(name)
        if board is None:
            conflicts.append(Conflict(
                code="PCB_NET_MISSING_IN_BOARD",
                severity="error",
                macro=name,
                firmware_pin=None,
                schematic_pin=", ".join(sorted(members)),
                net=name,
                message="原理图网络 {}（{} 脚：{}）在 PCB 上不存在——改图后可能没导网表进板".format(
                    name, len(members), ", ".join(sorted(members))),
                fix="在嘉立创EDA里跑 pcb import-changes（从原理图导入变更）后重抓快照",
                file="",
                line=0,
            ))
            continue
        only_sch = sorted(members - board)
        only_pcb = sorted(board - members)
        if not (only_sch or only_pcb):
            continue

        # 焊盘号不等于原理图脚号是常事：连接器、多焊盘功率器件、自定义封装
        # 都可能用 A1/K2/MP 这类编号。此时按 designator.pin 严格比会报一堆假差异。
        # 先退一步按位号集合比：位号对得上就只提示「编号口径不同」，不算错误。
        if _owners(members) == _owners(board):
            conflicts.append(Conflict(
                code="PCB_PAD_NUMBER_DIFFERS",
                severity="info",
                macro=name,
                firmware_pin=None,
                schematic_pin=", ".join(sorted(members)),
                net=name,
                message="网络 {} 两端位号一致，但焊盘号与原理图脚号不同（图：{}｜板：{}）".format(
                    name, ", ".join(only_sch) or "无", ", ".join(only_pcb) or "无"),
                fix="封装用自定义焊盘编号时属正常；若要逐脚对账，在封装里把焊盘号对齐原理图脚号",
                file="",
                line=0,
            ))
            continue

        parts = []
        if only_sch:
            parts.append("板上缺 {}".format(", ".join(only_sch)))
        if only_pcb:
            parts.append("板上多 {}".format(", ".join(only_pcb)))
        conflicts.append(Conflict(
            code="PCB_NET_MEMBER_MISMATCH",
            severity="error",
            macro=name,
            firmware_pin=None,
            schematic_pin=", ".join(sorted(members)),
            net=name,
            message="网络 {} 的连接图板不一致：{}".format(name, "；".join(parts)),
            fix="先在 EDA 里跑 pcb import-changes 同步网表；若板侧已对，核对这根线的走线/过孔",
            file="",
            line=0,
        ))

    for name, board in pcb.items():
        if name not in sch:
            conflicts.append(Conflict(
                code="PCB_NET_MISSING_IN_SCHEMATIC",
                severity="warn",
                macro=name,
                firmware_pin=None,
                schematic_pin=None,
                net=name,
                message="PCB 上的网络 {}（{} 脚）在原理图里没有——板层孤立线或改板痕迹".format(
                    name, len(board)),
                fix="测试点/机械网络可放行；否则回原理图补线后重新导网表",
                file="",
                line=0,
            ))

    order = {"error": 0, "warn": 1, "info": 2}
    conflicts.sort(key=lambda c: (order[c.severity], c.code, c.net or ""))
    return conflicts
