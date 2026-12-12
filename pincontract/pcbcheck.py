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

import re

from .lint import Conflict
from .model import Snapshot
from .roles import is_mcu


# 机械焊盘位号：安装孔/无网络脚在板上的惯用位号（MH1/MP2/NP3）。
# 这些脚常被铜皮/电源平面挂到 GND 上，原理图通常不画——不算连接差异。
_MECH_DESIG = re.compile(r"^(MH|MP|NP)\d+$", re.IGNORECASE)

# 测试点/基准点/飞针点：板上挂到电源或地上是常规做法（探针、ICT、光学定位），
# 原理图往往不画，不该算成"网络成员不一致"。评审实测：GND 上多一个 TP1
# 就报 error，整块板被卡红。
_TEST_DESIG = re.compile(r"^(TP|FT|FID|TEST)\d+$", re.IGNORECASE)


def _is_mechanical_pad(key: str) -> bool:
    """key 形如 designator.pin；没有点的裸位号不参与对账，直接放过。"""
    if "." not in key:
        return False
    return bool(_MECH_DESIG.match(key.split(".", 1)[0]))


def _is_test_pad(key: str) -> bool:
    if "." not in key:
        return False
    return bool(_TEST_DESIG.match(key.split(".", 1)[0]))


def compare_pcb(snapshot: Snapshot) -> list[Conflict]:
    if not snapshot.pcb_available:
        # 快照带了 pcb 块却抓失败（--with-pcb 但 dump 出错/板空/无网表）：
        # 必须报出来，不能静默 exit 0——否则 CI 把"抓失败"当"没启用"放行。
        # pcb 块整个不存在才是用户主动没启用三层校验，那才安静跳过。
        failed = snapshot.raw.get("pcbCaptureFailed")
        if failed:
            note = snapshot.raw.get("pcbFailureNote") or "原因未知"
            return [Conflict(
                code="PCB_CAPTURE_FAILED",
                severity="error",
                macro="",
                firmware_pin=None,
                schematic_pin=None,
                net=None,
                message="PCB 实测网络抓取失败，图↔板对账没跑：{}".format(note),
                fix="确认 EDA 里 PCB 文档已打开且已导入网表，重跑 capture --with-pcb；"
                    "若确实不需要第三层校验，抓快照时别加 --with-pcb",
                file="",
                line=0,
            )]
        return []

    sch: dict[str, set[str]] = {n.net: set(n.pins) for n in snapshot.nets}
    pcb: dict[str, set[str]] = {n.net: set(n.pins) for n in snapshot.pcb_nets}

    conflicts: list[Conflict] = []

    def _owners(keys) -> set[str]:
        return {k.split(".", 1)[0] for k in keys if "." in k}

    def _pins_of(keys, desig: str) -> set[str]:
        head = desig + "."
        return {k[len(head):] for k in keys if k.startswith(head)}

    # 主控清单和契约、--list-controllers 用同一判据 roles.is_mcu。
    # 不再用本地的「脚数 >= 20」近似：评审实测它会漏掉 8 脚 ATtiny85 的
    # 真换脚，又把 20 脚排针 J2 的 GND 2->3 误判成主控换脚。
    mcu_desigs = {c.designator for c in snapshot.components if is_mcu(c)}

    def _same_pad_scheme(a: set[str], b: set[str]) -> bool:
        """两侧焊盘号是否同一套编号体系。

        换脚（U1.7 ↔ U1.4）两边都是纯数字，算真换脚。
        自定义封装（U1.7 ↔ U1.A1、GND 2 ↔ A1）一边纯数字一边带字母，
        是编号口径不同，不能当换脚误报 error。
        """
        def scheme(x: str) -> str:
            return "numeric" if x.isdigit() else "alnum"
        sa = {scheme(x) for x in a}
        sb = {scheme(x) for x in b}
        return bool(sa & sb) and not (("numeric" in sa and "alnum" in sb) or ("alnum" in sa and "numeric" in sb))

    # 每个位号的「焊盘编号体系是否与原理图脚号一致」。
    # 必须是该位号在两边共有的**所有**网络上都一致才算 aligned；只要有一个
    # 网络对不上，就不能凭另一个网络对上给整颗放行。评审实测：J1 的 VCC
    # 用 1（恰好等于脚号）、GND 用 A1（原理图写 2），旧逻辑只看 VCC 对上
    # 就给 J1 放行，然后 GND 误报 PCB_PIN_SWAPPED。现在这种混合情况
    # aligned=False，差异降到 PCB_PAD_NUMBER_DIFFERS / info。
    desig_aligned: dict[str, bool] = {}
    for name, members in sch.items():
        board = pcb.get(name)
        if board is None:
            continue
        for d in _owners(members) & _owners(board):
            same = _pins_of(members, d) == _pins_of(board, d)
            # 一旦某个网络对不上就永久锁 False；后面的网络对上不能把它翻回
            # True。评审实测：J1 数值焊盘 2↔3 时，若后面还有一条网络恰好
            # 对上，旧写法会把 False 覆盖成 True，误判成换脚。
            if not same:
                desig_aligned[d] = False
            elif d not in desig_aligned:
                desig_aligned[d] = True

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

        # 板上多出来的机械焊盘（安装孔 MH1/MP2/NP3 挂电源平面）单独降级：
        # 纯机械差异给 info 不卡 CI；与真差异（缺脚/多脚）混在一起时，
        # error 只按真实成员报，机械焊盘在消息里附注说明。
        mech_extra = {k for k in only_pcb if _is_mechanical_pad(k)}
        test_extra = {k for k in only_pcb if _is_test_pad(k)} - mech_extra
        ignored = mech_extra | test_extra
        real_only_pcb = [k for k in only_pcb if k not in ignored]
        if ignored and not only_sch and not real_only_pcb:
            code = "PCB_EXTRA_MECHANICAL_PAD" if mech_extra else "PCB_EXTRA_TEST_PAD"
            what = "机械焊盘（安装孔/无网络脚挂到电源平面）" if mech_extra else "测试点/基准点"
            conflicts.append(Conflict(
                code=code,
                severity="info",
                macro=name,
                firmware_pin=None,
                schematic_pin=", ".join(sorted(members)),
                net=name,
                message="网络 {} 在板上多了{}（{}）——原理图通常不画，不算连接差异".format(
                    name, what, ", ".join(sorted(ignored))),
                fix="无需处理；若这个脚其实是真连接，回原理图补画后重导网表",
                file="",
                line=0,
            ))
            continue

        # 焊盘号不等于原理图脚号是常事：连接器、多焊盘功率器件、自定义封装
        # 都可能用 A1/K2/MP 这类编号。此时按 designator.pin 严格比会报一堆假差异。
        # 先退一步按位号集合比：位号对得上就只提示「编号口径不同」，不算错误。
        if _owners(members) == _owners(board):
            # 只有"脚数相同、编号不同"才是换脚（图 U1.7 / 板 U1.4）。
            # 板侧脚数多一个（EP 散热盘 U1.32）或少一个是额外/缺失焊盘，
            # 不是换脚，落到下面的 PCB_PAD_NUMBER_DIFFERS（info）即可，
            # 否则每块带散热片的板都会被误判成改版事故。
            swapped = [
                d for d in sorted(_owners(members))
                if (desig_aligned.get(d) or d in mcu_desigs)
                and len(_pins_of(members, d)) == len(_pins_of(board, d))
                and _pins_of(members, d) != _pins_of(board, d)
                and _same_pad_scheme(_pins_of(members, d), _pins_of(board, d))
            ]
            if swapped:
                detail = "；".join(
                    "{} 图上 {} / 板上 {}".format(
                        d,
                        ", ".join(sorted(_pins_of(members, d))) or "无",
                        ", ".join(sorted(_pins_of(board, d))) or "无",
                    )
                    for d in swapped
                )
                conflicts.append(Conflict(
                    code="PCB_PIN_SWAPPED",
                    severity="error",
                    macro=name,
                    firmware_pin=None,
                    schematic_pin=", ".join(sorted(members)),
                    net=name,
                    message="网络 {} 的脚位图板不一致（{}）——同一位号的焊盘编号体系本来对得上，"
                            "说明是脚换了而板上还是旧网表".format(name, detail),
                    fix="在嘉立创EDA里跑 pcb import-changes 把新网表导进板；若板侧才是对的，回原理图改",
                    file="",
                    line=0,
                ))
                continue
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
        if real_only_pcb:
            parts.append("板上多 {}".format(", ".join(real_only_pcb)))
        labels = []
        if mech_extra:
            labels.append("机械焊盘")
        if test_extra:
            labels.append("测试点")
        mech_note = "（另有{} {}，不算差异）".format(
            "/".join(labels), ", ".join(sorted(ignored))) if ignored else ""
        conflicts.append(Conflict(
            code="PCB_NET_MEMBER_MISMATCH",
            severity="error",
            macro=name,
            firmware_pin=None,
            schematic_pin=", ".join(sorted(members)),
            net=name,
            message="网络 {} 的连接图板不一致：{}{}".format(name, "；".join(parts), mech_note),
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