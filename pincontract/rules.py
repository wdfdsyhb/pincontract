"""规则表自检（rules check）与草案生成（rules init）。

为什么需要它：pin-rules.json 是这套工具唯一的"知识"，写错一条正则不会立刻炸，
要等到真跑到那只脚才炸；漏一条规则则表现为契约里一堆 unresolved，人以为工具不会用。
所以规则表要能自证：正则编得过、id 不重、每条规则都真的能命中点什么。

rules init 只做一件事——把 unresolved 里的脚名按前缀聚类，生成能用的规则草案。
它不猜"这只脚该不该接什么"，只补"这个脚名该怎么换算成固件编号"这一层。
草案写进新文件，不覆盖原表：自动生成的规则必须人看一眼才进主干。
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contract import RuleSet, _compile_or_raise
from .pinnames import variants as pin_variants

# 脚名里"字母前缀 + 数字"的形状。分组的目的是按前缀归类，不是为了解析协议。
# 只认「字母前缀 + 纯数字」这一种形状（PA5 / IO12 / GPIO7）。
# 带点号的 nRF 形态（P1.02）和带功能后缀的（PA5_SPI1_SCK 归一后是 PA5）走变体那条路：
# 后缀能还原就还原，还原不了就交给人——不做模糊匹配，宁可漏也不猜。
_SHAPE = re.compile(r"^([A-Za-z]{1,4})(\d{1,2})$")


@dataclass
class RuleIssue:
    level: str  # error / warn
    where: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"level": self.level, "where": self.where, "message": self.message}


@dataclass
class RuleReport:
    path: str
    families: int = 0
    reserved: int = 0
    directions: int = 0
    issues: list[RuleIssue] = field(default_factory=list)
    uncovered: list[str] = field(default_factory=list)
    covered_pins: int = 0
    total_pins: int = 0
    polarities: int = 0
    # 缺口按物理脚数记，uncovered 那个列表按唯一脚名记——两者分母不同，
    # 混在一起算百分比会把"同名脚出现多次"的缺口放大或缩小。
    uncovered_pins: int = 0
    needed_pins: int = 0
    covered_names: int = 0
    needed_names: int = 0

    @property
    def errors(self) -> list[RuleIssue]:
        return [i for i in self.issues if i.level == "error"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "families": self.families,
            "reserved": self.reserved,
            "directions": self.directions,
            "issues": [i.to_dict() for i in self.issues],
            "uncovered": self.uncovered,
            "coveredPins": self.covered_pins,
            "totalPins": self.total_pins,
            "polarities": self.polarities,
            "uncoveredPins": self.uncovered_pins,
            "neededPins": self.needed_pins,
            "coveredNames": self.covered_names,
            "neededNames": self.needed_names,
        }


def check(path: str | Path, *, contract: dict[str, Any] | None = None) -> RuleReport:
    """校验规则表本身；给了契约就额外交付"覆盖率"这一层。

    覆盖率用的口径是契约里的 controllers[].pins[].firmwarePin：
    有值的说明规则命中过，空的说明这个脚名规则表不认识。
    """
    p = Path(path)
    report = RuleReport(path=str(p))
    # 目录要单独判：Windows 上 read_text 一个目录抛的是 PermissionError，
    # 报出来变成"读不到：[Errno 13] Permission denied"，用户会去查权限而不是查路径。
    if p.is_dir():
        report.issues.append(RuleIssue("error", str(p), "这是目录不是文件，--rules 要指到 JSON 规则表"))
        return report
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        report.issues.append(RuleIssue("error", str(p), f"读不到：{exc}"))
        return report
    except json.JSONDecodeError as exc:
        report.issues.append(RuleIssue("error", str(p), f"JSON 解析失败：{exc}"))
        return report

    if not isinstance(doc, dict):
        report.issues.append(
            RuleIssue("error", str(p), f"顶层必须是对象，拿到的是 {type(doc).__name__}")
        )
        return report

    families = list(doc.get("familyRules") or [])
    reserved = list(doc.get("reservedPins") or [])
    directions = list(doc.get("directionHints") or [])
    polarities = list(doc.get("polarityHints") or [])
    report.families = len(families)
    report.reserved = len(reserved)
    report.directions = len(directions)
    report.polarities = len(polarities)

    # 1) 多条规则用同一个 id，报错时人就不知道是哪条炸的
    seen_ids: Counter[str] = Counter()
    for group, label in (
        (families, "familyRules"),
        (reserved, "reservedPins"),
        (directions, "directionHints"),
        (polarities, "polarityHints"),
    ):
        for idx, rule in enumerate(group):
            if not isinstance(rule, dict):
                report.issues.append(RuleIssue("error", f"{label}[{idx}]", f"不是对象：{rule!r}"))
                continue
            rid = str(rule.get("id") or f"{label}[{idx}]")
            seen_ids[rid] += 1
            # familyRules 的 pattern 藏在 match.pinName 里，其余两种在顶层。
            # 早先只查顶层，规则表里写坏的正则一条都报不出来——测试逼出来的。
            probes = [("pinName", rule.get("pinName"))]
            match = rule.get("match")
            if isinstance(match, dict):
                probes.append(("match.pinName", match.get("pinName")))
            for key in ("netName", "netPattern", "pattern"):
                probes.append((key, rule.get(key)))
            for key, val in probes:
                if val is None:
                    continue
                try:
                    _compile_or_raise(str(val), f"{rid}.{key}")
                except ValueError as exc:
                    report.issues.append(RuleIssue("error", f"{rid}.{key}", str(exc)))
    for rid, n in seen_ids.items():
        if n > 1:
            report.issues.append(RuleIssue("warn", rid, f"这个 id 出现 {n} 次，报错时定位不到具体哪条"))

    # 2) familyRules 必须带 gpio 模板，否则命中了也推不出编号
    for idx, rule in enumerate(families):
        if not isinstance(rule, dict):
            continue
        rid = str(rule.get("id") or f"familyRules[{idx}]")
        if not (rule.get("match") or {}).get("pinName"):
            report.issues.append(RuleIssue("error", rid, "缺少 match.pinName，这条规则永远不会命中"))
        if not rule.get("gpio"):
            report.issues.append(RuleIssue("warn", rid, "缺少 gpio 模板，命中后推不出编号"))

    # 2b) 每条规则要能说清自己的出处与适用范围（第四阶段：规则可信度）
    # 缺 source / version / appliesTo 只 warn：老规则表还能跑，只是没资格自称
    # 「有出处」；exceptions 不是字符串数组则 error——它会影响例外判定。
    for group, label in (
        (families, "familyRules"),
        (reserved, "reservedPins"),
        (directions, "directionHints"),
        (polarities, "polarityHints"),
    ):
        for idx, rule in enumerate(group):
            if not isinstance(rule, dict):
                continue
            rid = str(rule.get("id") or f"{label}[{idx}]")
            for key, why in (
                ("source", "来源"),
                ("version", "版本"),
                ("appliesTo", "适用型号"),
            ):
                if not str(rule.get(key) or "").strip():
                    report.issues.append(
                        RuleIssue("warn", rid, f"缺少 {key}（{why}）：规则要能说清自己从哪来、管哪些型号")
                    )
            exc = rule.get("exceptions")
            if exc is not None and not (
                isinstance(exc, list) and all(isinstance(x, str) and x.strip() for x in exc)
            ):
                report.issues.append(
                    RuleIssue("error", rid, "exceptions 必须是字符串数组（列例外型号/脚名）")
                )

    # 3) 整表能不能被 RuleSet 加载（形状/正则一起再验一遍）
    try:
        RuleSet.load(p)
    except (ValueError, KeyError, TypeError) as exc:
        report.issues.append(RuleIssue("error", str(p), f"RuleSet.load 失败：{exc}"))

    if contract is not None:
        _coverage(report, contract)
    return report


def _needs_number(contract: dict[str, Any]) -> list[str]:
    """列出「该有固件编号却推不出来」的脚名。

    三个来源合起来才是全集，单看哪一个都会漏：
    - unresolved：契约自己承认找不到规则的（接了网络、推不出编号的脚）
    - assignable 且 firmwarePin 为空：被当信号脚，但编号没着落
    - spare 且 firmwarePin 为空：空闲但名字像 IO，改板时会用到

    电源、地、保留脚不算缺口——它们本来就没有固件编号。
    """
    out: list[str] = []
    for item in contract.get("unresolved") or []:
        name = str(item.get("pinName") or "")
        if name:
            out.append(name)
    for ctrl in contract.get("controllers") or []:
        for p in ctrl.get("pins") or []:
            if p.get("firmwarePin"):
                continue
            if not (p.get("assignable") or p.get("spare")):
                continue
            name = str(p.get("name") or "")
            if name:
                out.append(name)
    return out


def _coverage(report: RuleReport, contract: dict[str, Any]) -> None:
    """算两层覆盖率：物理脚（这个板子还剩几只脚没编号）与脚名（规则表还缺哪些写法）。

    以前只有一个百分比，分子按脚累计、分母按唯一脚名累计：一个 IO12 在三个
    主控脚上都没规则时，缺口算 1、覆盖算 3，百分比虚高。两种口径分开给，
    看的人才知道该补规则（脚名层）还是该改板（脚层）。
    """
    pins: list[dict[str, Any]] = []
    for ctrl in contract.get("controllers") or []:
        pins.extend(ctrl.get("pins") or [])
    report.total_pins = len(pins)
    report.covered_pins = sum(1 for p in pins if p.get("firmwarePin"))
    # 需要编号的脚：有编号的 + 被当信号脚却没编号的（assignable/spare）。
    # 电源、地、保留脚不在内——它们本来就不该有编号。
    needed = [
        p for p in pins
        if p.get("firmwarePin") or p.get("assignable") or p.get("spare")
    ]
    report.needed_pins = len(needed)
    report.uncovered_pins = sum(1 for p in needed if not p.get("firmwarePin"))
    names_needed = {str(p.get("name") or "") for p in needed if p.get("name")}
    names_covered = {
        str(p.get("name") or "") for p in needed if p.get("name") and p.get("firmwarePin")
    }
    report.needed_names = len(names_needed)
    report.covered_names = len(names_covered)
    # 缺口口径见 _needs_number：接在信号网络上、正因为没规则才推不出编号的脚，
    # assignable 恰好是 False，只按那个筛会把最该补的脚全漏掉
    # （实测踩过：PA5 接 LED_CTRL 却不在缺口里）。
    report.uncovered = sorted(set(_needs_number(contract)))
    if report.uncovered:
        report.issues.append(
            RuleIssue(
                "warn",
                "coverage",
                f"{len(report.uncovered)} 个可分配脚名没有规则覆盖（同一脚名按一次算）："
                + "、".join(report.uncovered[:8])
                + ("…" if len(report.uncovered) > 8 else ""),
            )
        )


def render_report(report: RuleReport) -> str:
    lines = [f"规则表：{report.path}"]
    lines.append(
        f"  家族规则 {report.families} 条｜保留脚 {report.reserved} 条｜方向线索 {report.directions} 条｜"
        f"极性线索 {report.polarities} 条"
    )
    if report.needed_pins:
        pct = 100.0 * (report.needed_pins - report.uncovered_pins) / report.needed_pins
        lines.append(
            f"  脚覆盖率：{report.needed_pins - report.uncovered_pins}/{report.needed_pins} "
            f"个需要编号的物理脚有规则（{pct:.1f}%）；全表 {report.total_pins} 脚"
        )
    if report.needed_names:
        pct_n = 100.0 * report.covered_names / report.needed_names
        lines.append(
            f"  脚名覆盖率：{report.covered_names}/{report.needed_names} 个脚名写法有规则（{pct_n:.1f}%）"
        )
    if not report.issues:
        lines.append("  没有发现问题。")
        return "\n".join(lines)
    lines.append("")
    for issue in report.issues:
        lines.append(f"  [{issue.level.upper():5}] {issue.where}：{issue.message}")
    return "\n".join(lines)


def draft_family_rules(contract: dict[str, Any], *, existing: RuleSet | None = None) -> list[dict[str, Any]]:
    """从契约里"规则没覆盖到的脚"生成 familyRules 草案。

    聚类按脚名的字母前缀（PA / PB / IO / GPIO…），不是按芯片——同一块板上
    "认不出 PA5 是哪个脚"这件事跟前缀有关，跟芯片名无关。
    带点号的脚名（nRF 的 P1.02）形态特殊，单列成 needs_manual，不硬编一个正则。
    """
    prefixes: dict[str, list[str]] = defaultdict(list)
    manual: list[str] = []
    for name in _needs_number(contract):
            hit = None
            for variant in pin_variants(name):
                hit = _SHAPE.match(variant)
                if hit:
                    break
            if not hit:
                if name not in manual:
                    manual.append(name)
                continue
            prefixes[hit.group(1).upper()].append(name)

    out: list[dict[str, Any]] = []
    for pfx, names in sorted(prefixes.items()):
        # 前缀是小写混写的（Io4）也要归一成大写规则，否则同一个家族要写好几条
        rule = {
            "id": f"auto-{pfx.lower()}",
            "note": f"由 pincontract rules init 生成的草案：{pfx} 系列（样本：{names[0]}）",
            "match": {"pinName": f"^{pfx}(\\d{{1,2}})$"},
            "gpio": f"{pfx}$1",
        }
        if existing is not None:
            # 已经有同类规则就别再生成一遍
            dup = False
            for fam in existing.families:
                pat = str((fam.get("match") or {}).get("pinName") or "")
                if not pat:
                    continue
                try:
                    if re.match(pat, names[0], re.IGNORECASE):
                        dup = True
                        break
                except re.error:
                    continue
            if dup:
                continue
        out.append(rule)
    if manual:
        out.append(
            {
                "id": "needs-manual",
                "note": "这些脚名形状特殊（带点号/多段），自动生成不了规则，需要手写：" + "、".join(manual[:10]),
                "match": {"pinName": "^(?!)"},  # 永不命中：占位，提醒人补
                "gpio": "",
            }
        )
    return out


def merge_draft(path: str | Path, drafts: list[dict[str, Any]]) -> dict[str, Any]:
    """把草案并进原表（内存里），返回新表。原文件不动。"""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("规则表顶层必须是对象")
    families = list(doc.get("familyRules") or [])
    have = {str(f.get("id") or "") for f in families if isinstance(f, dict)}
    added = 0
    for rule in drafts:
        if rule["id"] in have:
            continue
        families.append(rule)
        added += 1
    out = dict(doc)
    out["familyRules"] = families
    out["_draft"] = f"pincontract rules init 追加 {added} 条，人工核对后再替换原表"
    return out