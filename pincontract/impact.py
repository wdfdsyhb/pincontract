"""改版影响报告：一次改版之后，固件里哪些宏受影响、每个该怎么改。

现在 diff 回答"图改了什么"、check 回答"固件对不对"，两句话得分别跑、
人自己拼起来。评审关心的其实是第三句：这次改版要我改几行代码。

输入新旧两份快照（外加可选的固件目录），输出一屏：
  - 图侧变更清单（器件增删换、逐脚网络变化）
  - 每条变更影响到的宏：现在写的是什么、应该改成什么
  - 改版带来的新冲突，与原本就有的冲突分开列

为什么要把"新冲突"和"老冲突"分开：改版之后跑 check 会看到一堆红，
但其中大部分是改版前就存在的。混在一起人没法判断这次改版引入了什么。
办法是拿旧快照也跑一遍 check，两边结果做差集。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .contract import RuleSet, build_contract
from .fix import Patch
from .fix import plan as fix_plan
from .lint import Conflict
from .lint import check as lint_check
from .model import Snapshot
from .schdiff import Change, diff_snapshots
from . import baseline as baseline_mod
from .mdtext import cell


@dataclass
class Impact:
    """一条图侧变更 + 它牵连到的固件宏。"""

    change: Change
    conflicts: list[Conflict] = field(default_factory=list)
    patches: list[Patch] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "change": self.change.to_dict(),
            "conflicts": [c.to_dict() for c in self.conflicts],
            "patches": [p.to_dict() for p in self.patches],
            "autoFixable": len(self.patches),
        }


@dataclass
class ImpactReport:
    changes: list[Change] = field(default_factory=list)
    impacts: list[Impact] = field(default_factory=list)
    new_conflicts: list[Conflict] = field(default_factory=list)
    old_conflicts: list[Conflict] = field(default_factory=list)
    unresolved_patches: list[Patch] = field(default_factory=list)
    # 固件到底扫没扫成。None = 没给固件；True = 扫了；False = 给了但一个宏都没读出来。
    # 这个字段存在的唯一理由：没扫固件时不能说"没有新冲突"——那两句话长得一样，
    # 意思差得远，一个是真的没问题，一个是压根没看。
    firmware_scanned: bool | None = None
    firmware_note: str | None = None

    def summary(self) -> dict[str, int]:
        return {
            "changes": len(self.changes),
            "affectedMacros": len({c.macro for i in self.impacts for c in i.conflicts if c.macro}),
            "autoFixable": len({p.key() for i in self.impacts for p in i.patches}),
            "newConflicts": len(self.new_conflicts),
            "preExisting": len(self.old_conflicts),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "changes": [c.to_dict() for c in self.changes],
            "impacts": [i.to_dict() for i in self.impacts],
            "newConflicts": [c.to_dict() for c in self.new_conflicts],
            "preExisting": [c.to_dict() for c in self.old_conflicts],
            "firmwareScanned": self.firmware_scanned,
            "firmwareNote": self.firmware_note,
            "summary": self.summary(),
        }


def _dedupe_patches(patches) -> list[Patch]:
    """同一处改动只留一份；同一行给出不同改法的，判成补丁冲突。

    去重键带上 old_text/new_text：同文件同行同宏但改法不同，说明两条规则都想改
    这一行，随便挑一条应用等于赌——直接报出来让人看。
    """
    seen: dict[tuple[str, int, str, str, str], Patch] = {}
    by_line: dict[tuple[str, int], set[str]] = {}
    for p in patches:
        key = p.key()
        seen.setdefault(key, p)
        by_line.setdefault((p.file, p.line), set()).add(p.new_text)
    clashes = {k for k, v in by_line.items() if len(v) > 1}
    if not clashes:
        return list(seen.values())
    return [p for p in seen.values() if (p.file, p.line) not in clashes]


_PATCH_LINE = re.compile(r"^\s*#\s*define\s+[A-Za-z_]\w*[ \t]+(\S+)")


def _patched_value(p: Patch | None) -> str | None:
    """从补丁的新行里取出"改完之后的值"，给报告的"应改成"列用。"""
    if p is None:
        return None
    m = _PATCH_LINE.match(p.new_text)
    return m.group(1) if m else None


def _key(c: Conflict) -> str:
    """冲突的身份，用来做"改版前也有"的差集。

    这里用 baseline 的指纹而不是行号：改版会挪行，行号做差集会把
    老问题全算成新问题，报告就没法看了。
    """
    return baseline_mod.fingerprint(c)


def analyse(
    old_snap: Snapshot,
    new_snap: Snapshot,
    rules: RuleSet,
    *,
    firmware_pins: list | None = None,
    controller_designators: list[str] | None = None,
    prefix: str = "BOARD_",
    strict: bool = False,
    firmware_scanned: bool | None = None,
    firmware_note: str | None = None,
) -> ImpactReport:
    changes = diff_snapshots(old_snap, new_snap)
    # 空列表不是"扫过且干净"：一个宏都没认出来时，lint 会把每条信号都算成
    # 「改版新引入的缺失」，而事实是一条都没比对过。库调用没有 CLI 那层守卫，
    # 这里必须自己把 firmware_scanned 降成 False，报告写「未核对」而不是"没有新冲突"。
    if firmware_pins is not None and not firmware_pins and firmware_scanned is None:
        firmware_scanned = False
        firmware_note = firmware_note or "固件里认出 0 个引脚宏，固件侧一条都没比对"
    report = ImpactReport(
        changes=changes,
        # firmware_pins 为 None 表示压根没给固件；非 None（空列表也算）表示扫过。
        firmware_scanned=(
            firmware_scanned if firmware_scanned is not None
            else (True if firmware_pins is not None else None)
        ),
        firmware_note=firmware_note,
    )

    old_contract = build_contract(old_snap, rules, controller_designators=controller_designators)
    new_contract = build_contract(new_snap, rules, controller_designators=controller_designators)

    if firmware_pins:
        # 扫到了宏才算"读过固件"。0 个宏时不能走这条路：它会把每条信号都算成
        # 「改版新引入的缺失」，而事实是一个都没比对过。
        before = lint_check(old_contract, firmware_pins, prefix=prefix, strict=strict,
                            firmware_read=True)
        after = lint_check(new_contract, firmware_pins, prefix=prefix, strict=strict,
                           firmware_read=True)
        before_keys = {_key(c) for c in before}
        report.old_conflicts = [c for c in after if _key(c) in before_keys]
        report.new_conflicts = [c for c in after if _key(c) not in before_keys]
        # 只对"改版后新冒出来的"给修法：老问题的修法跟这次改版无关，
        # 混进来会让人以为改版要改那么多行。
        report.unresolved_patches = fix_plan(report.new_conflicts)

    # 变更 → 受影响宏。按"变更涉及的网络"对上冲突的 net 字段；
    # 器件被替换时，它名下所有脚的冲突都算受影响。
    by_net: dict[str, list[Conflict]] = {}
    by_desig: dict[str, list[Conflict]] = {}
    for c in report.new_conflicts + report.old_conflicts:
        if c.net:
            by_net.setdefault(c.net, []).append(c)
        if c.schematic_pin and "." in c.schematic_pin:
            by_desig.setdefault(c.schematic_pin.split(".", 1)[0], []).append(c)

    patches_by_macro: dict[str, list[Patch]] = {}
    for p in report.unresolved_patches:
        patches_by_macro.setdefault(p.macro, []).append(p)

    # 一条冲突只归到一条变更上。LED_CTRL 从 U1.4 挪到 U1.7 会产生两条变更，
    # 但背后只有一只宏受影响 —— 两边都列一遍，报告里同一个宏出现两次，
    # 看起来像要改两处。归给"新接入这个网络"的那条，因为它才是要改的落点。
    claimed: set[str] = set()

    def _take(c: Conflict) -> bool:
        k = _key(c) + (c.macro or "") + str(c.line)
        if k in claimed:
            return False
        claimed.add(k)
        return True

    ordered = sorted(
        changes,
        key=lambda c: (0 if c.code == "PIN_NET_CHANGED" and c.old == "-" else 1, c.designator, c.pin),
    )
    for ch in ordered:
        hit: list[Conflict] = []
        for n in (ch.new, ch.old):
            if n and n != "-":
                hit.extend(by_net.get(n, []))
        # 位号只在器件级变更时兜底：主控位号 U1 出现在几乎每条冲突里，
        # 按位号挂会把无关的老问题全摊到每一条变更上。
        if ch.code in ("COMP_REPLACED", "COMP_ADDED", "COMP_REMOVED") and ch.designator != "-":
            hit.extend(by_desig.get(ch.designator, []))
        uniq = [c for c in hit if _take(c)]
        # 同一个宏可能同时出现在两条冲突里（比如一只脚既被别的宏占着又接错网络），
        # 直接 extend 会把同一份补丁列两遍。报告里"可自动修 1 处"配着两条补丁，
        # AI 客户端照着做就会应用两次。
        patches = _dedupe_patches(
            p for c in uniq for p in patches_by_macro.get(c.macro or "", [])
        )
        report.impacts.append(Impact(change=ch, conflicts=uniq, patches=patches))
    # 变更表按原始顺序展示，别让上面的排序改掉人看到的顺序
    report.impacts.sort(key=lambda i: changes.index(i.change))

    # 没有落到任何一条图变更上的新冲突，也要露出来：可能是 capture 漏页
    # 或规则表没覆盖到的器件，藏起来会让人以为改版很干净。
    attached = {id(c) for i in report.impacts for c in i.conflicts}
    orphans = [c for c in report.new_conflicts if id(c) not in attached]
    if orphans:
        report.impacts.append(Impact(change=Change(
            code="UNATTRIBUTED", designator="-", pin="-", old="-", new="-",
            message="以下新增冲突没能归到任何一条图变更上（可能是采集漏页或规则表没覆盖）",
        ), conflicts=orphans, patches=fix_plan(orphans)))
    return report


def render_markdown(report: ImpactReport, *, old_label: str = "旧快照",
                    new_label: str = "新快照", firmware: str | None = None) -> str:
    s = report.summary()
    out: list[str] = ["# 改版影响报告", ""]
    out.append(f"- 对比：{old_label} → {new_label}")
    if firmware:
        out.append(f"- 固件：{firmware}")
    out.append(
        "- 图侧变更 {changes} 条；受影响宏 {affectedMacros} 个；可自动修 {autoFixable} 处".format(**s)
    )
    if report.firmware_scanned is False:
        # 没扫成的时候不能说"0 条新增冲突"——那和"真没问题"长得一模一样。
        out.append("- **固件没有扫成功，这一份只覆盖图侧变更；固件侧的冲突一条都没核对。**")
        if report.firmware_note:
            out.append(f"- 原因：{report.firmware_note}")
        out.append("")
    elif report.firmware_scanned is None:
        out.append("- 没有给固件目录，只出图侧变更（固件侧未核对）。")
        out.append("")
    if report.firmware_scanned is True:
        out.append(f"- 新增冲突 {s['newConflicts']} 条；改版前就有 {s['preExisting']} 条")
    else:
        # 没扫成的时候这里的 0 是"没查"而不是"没有"。数字一印出来就会被当成结论，
        # 所以整行藏起来，只留"未核对"三个字。
        out.append("- 新增冲突：未核对；改版前就有：未核对")
    out.append("")

    if not report.changes:
        # 图侧没动，但固件侧照样可能挂着老账。提前 return 会把那一段吞掉，
        # 于是"零变更"看着像"全都干净"——两份报告说的是同一份数据，不能两样。
        out.append("图侧没有任何变更（两份快照的器件与网络完全一致）。")
        out.append("")

    if report.changes:
        out.append("## 图侧变更")
        out.append("")
        out.append("| 类型 | 位置 | 原来 | 现在 | 说明 |")
        out.append("|---|---|---|---|---|")
        for c in report.changes:
            spot = c.designator + ("" if c.pin == "-" else "." + c.pin)
            out.append("| " + cell(c.code) + " | " + cell(spot) + " | " + cell(c.old) + " | "
                       + cell(c.new) + " | " + cell(c.message) + " |")
        out.append("")

    if report.impacts:
        out.append("## 受影响宏与改法")
        out.append("")
        patch_of: dict[tuple[str, int], Patch] = {(p.file, p.line): p for p in report.unresolved_patches}
        for imp in report.impacts:
            ch = imp.change
            where = ch.designator + ("" if ch.pin == "-" else "." + ch.pin)
            out.append(f"### {where} — {ch.message}")
            out.append("")
            if not imp.conflicts:
                # "没有宏指向它" 是查过之后的结论；固件没扫成时只能承认不知道。
                if report.firmware_scanned is False:
                    out.append("- 固件侧没核对，这条变更影响哪些宏还不知道。")
                elif report.firmware_scanned is None:
                    out.append("- 没有给固件，这条变更影响哪些宏没有比对。")
                else:
                    out.append("- 固件里没有宏指向这条变更，无需改动。")
                out.append("")
                continue
            out.append("| 宏 | 现在写的 | 应改成 | 代码 | 级别 |")
            out.append("|---|---|---|---|---|")
            for c in imp.conflicts:
                p = patch_of.get((c.file, c.line))
                now = c.firmware_pin or "-"
                want = _patched_value(p) or c.expected or "需人工判断"
                out.append("| " + cell(c.macro or "-") + " | " + cell(now) + " | " + cell(want)
                           + " | " + cell(c.code) + " | " + cell(c.severity) + " |")
            auto = list(imp.patches)
            if auto:
                out.append("")
                out.append(f"可自动修 {len(auto)} 处（pincontract fix --apply）。")
            out.append("")

    if report.old_conflicts:
        out.append("## 改版前就有的冲突（与本次改动无关）")
        out.append("")
        for c in report.old_conflicts:
            out.append(f"- [{c.severity}] {c.code} {c.macro or '-'}：{c.message}")
        out.append("")

    if s["newConflicts"] == 0 and (report.changes or report.old_conflicts):
        # 没扫固件时不能说"没有新冲突"：这句话必须是"查过且干净"，不是"没查"。
        if report.firmware_scanned is False:
            out.append("固件侧没核对，所以不能下「没有新冲突」的结论。")
        elif report.firmware_scanned is None:
            out.append("只做了图侧比对，没有固件可比对。")
        else:
            out.append("改版没有引入新的固件冲突。")
        out.append("")
    return "\n".join(out)