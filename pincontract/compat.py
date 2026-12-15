"""契约兼容性检查：比较两份 contract.json 的公开宏面，给出 SemVer 建议。

固件依赖 board_pins.h 里的宏名和值。改版重生成后：
  - 宏被删、改名、被挪到别的脚（同宏名指向另一只脚）→ 旧固件静默失效或编译失败；
  - 值类型从数字变字符串（4 → "4"）→ 宏还能编译但语义变了；
  - 值或 _NET 字符串变化 → 行为变了；
  - 只有新增宏 → 旧固件不受影响，属于新能力。

所以三档：
  BREAKING  必须升主版本；旧固件需要改
  ADDITIVE  升次版本；旧固件照常工作，可用新宏
  PATCH     升修订号；宏面完全一致

宏名与值一律复用 emit/c_header.py 的 allocate_macro_names 和 _pin_literal，
不另写一套命名规则——否则头和门禁会对不上。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .contract import Contract
from .emit.c_header import _esc, _pin_literal, _san, allocate_all_macro_names

__all__ = [
    "Change",
    "compare_contracts",
    "render_markdown",
    "suggest_version",
]

BUMP_BY_VERDICT = {"BREAKING": "major", "ADDITIVE": "minor", "PATCH": "patch"}


@dataclass
class Change:
    severity: str  # breaking | additive
    code: str
    macro: str
    message: str
    old: str | None = None
    new: str | None = None
    designator: str = ""
    pin: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "macro": self.macro,
            "old": self.old,
            "new": self.new,
            "designator": self.designator,
            "pin": self.pin,
            "message": self.message,
        }


def _macro_surface(doc: dict, prefix: str) -> dict[str, dict[str, Any]]:
    """宏名 → 该宏的身份与取值。键顺序同 emit/c_header.py 的完整分配。

    覆盖头文件里真正生成的每个宏：PART / PIN_COUNT / assignable / spare /
    LOCKED_*。只比 assignable+spare 会漏掉「换主控型号」「锁定脚重排」这类
    静默失败——固件若用 PART 做条件编译，旧固件会被悄悄放过去。
    """
    names = allocate_all_macro_names(doc, prefix)
    out: dict[str, dict[str, Any]] = {}
    for ctrl in doc.get("controllers", []):
        desig = ctrl["designator"]
        part = f"{prefix}{_san(desig)}_PART"
        out[part] = {
            "macro": part, "designator": desig, "pin": "-",
            "pinName": ctrl.get("name") or "", "net": "",
            "firmwarePin": "", "literal": '"' + _esc(ctrl.get("name") or "") + '"',
            "type": "string", "kind": "controller",
        }
        cnt = f"{prefix}{_san(desig)}_PIN_COUNT"
        out[cnt] = {
            "macro": cnt, "designator": desig, "pin": "-",
            "pinName": ctrl.get("name") or "", "net": "",
            "firmwarePin": "", "literal": "{}u".format(len(ctrl.get("pins", []))),
            "type": "number", "kind": "controller",
        }
        for pin in ctrl.get("pins", []):
            key = (desig, pin["number"])
            hit = names.get(key)
            if not hit or not pin.get("firmwarePin"):
                continue
            macro, kind = hit
            fw = str(pin["firmwarePin"])
            is_number = bool(re.fullmatch(r"\d+", fw))
            out[macro] = {
                "macro": macro,
                "designator": desig,
                "pin": pin["number"],
                "pinName": pin.get("name") or "",
                "net": pin.get("net") or "",
                "firmwarePin": fw,
                "literal": _pin_literal(fw),
                "type": "number" if is_number else "string",
                "kind": kind,
            }
    return out


def compare_contracts(
    old: Contract,
    new: Contract,
    *,
    prefix: str = "BOARD_",
) -> dict[str, Any]:
    """对比两份契约，返回带有 verdict 与变更清单的 payload。"""
    old_doc = old.to_dict()
    new_doc = new.to_dict()
    old_map = _macro_surface(old_doc, prefix)
    new_map = _macro_surface(new_doc, prefix)
    new_by_loc = {
        (e["designator"], e["pin"]): macro
        for macro, e in new_map.items() if e["kind"] in ("assignable", "spare", "locked")
    }

    changes: list[Change] = []
    seen_renames: set[str] = set()

    for macro, old_e in old_map.items():
        new_e = new_map.get(macro)
        if new_e is None:
            new_macro = new_by_loc.get((old_e["designator"], old_e["pin"]))
            if new_macro and new_macro != macro:
                seen_renames.add(new_macro)
                changes.append(Change(
                    "breaking", "MACRO_RENAMED", macro,
                    f"宏 {macro} 改名为 {new_macro}（{old_e['designator']}.{old_e['pin']} 身份没变，固件里的旧名字编不过）",
                    old=macro, new=new_macro,
                    designator=old_e["designator"], pin=old_e["pin"],
                ))
            else:
                changes.append(Change(
                    "breaking", "MACRO_REMOVED", macro,
                    f"宏 {macro} 被删除（原来指向 {old_e['designator']}.{old_e['pin']} {old_e['pinName']}，旧固件引用会编不过）",
                    old=old_e["literal"],
                    designator=old_e["designator"], pin=old_e["pin"],
                ))
            continue

        if (new_e["designator"], new_e["pin"]) != (old_e["designator"], old_e["pin"]):
            changes.append(Change(
                "breaking", "MACRO_REBOUND", macro,
                f"宏 {macro} 换了脚：{old_e['designator']}.{old_e['pin']} → {new_e['designator']}.{new_e['pin']}，旧固件仍能编译但控制的是另一只脚",
                old=f"{old_e['designator']}.{old_e['pin']}",
                new=f"{new_e['designator']}.{new_e['pin']}",
                designator=new_e["designator"], pin=new_e["pin"],
            ))
            continue

        if old_e["type"] != new_e["type"]:
            changes.append(Change(
                "breaking", "MACRO_VALUE_TYPE_CHANGED", macro,
                f"宏 {macro} 的值类型从{_type_cn(old_e['type'])}（{old_e['literal']}）变成{_type_cn(new_e['type'])}（{new_e['literal']}）",
                old=old_e["literal"], new=new_e["literal"],
                designator=old_e["designator"], pin=old_e["pin"],
            ))
        elif old_e["literal"] != new_e["literal"]:
            changes.append(Change(
                "breaking", "MACRO_VALUE_CHANGED", macro,
                f"宏 {macro} 的值从 {old_e['literal']} 变成 {new_e['literal']}，旧固件的行为跟着变",
                old=old_e["literal"], new=new_e["literal"],
                designator=old_e["designator"], pin=old_e["pin"],
            ))

        old_net = old_e["net"] if old_e["kind"] == "assignable" else None
        new_net = new_e["net"] if new_e["kind"] == "assignable" else None
        if old_net is not None and new_net is None:
            changes.append(Change(
                "breaking", "MACRO_NET_REMOVED", macro,
                f"宏 {macro}_NET 不再生成：这个脚从已接信号变成空闲脚（{old_e['designator']}.{old_e['pin']}）",
                old=old_net, new=None,
                designator=new_e["designator"], pin=new_e["pin"],
            ))
        elif old_net is not None and new_net is not None and old_net != new_net:
            changes.append(Change(
                "breaking", "MACRO_NET_CHANGED", macro,
                f"宏 {macro}_NET 的值从 \"{old_net}\" 变成 \"{new_net}\"",
                old=old_net, new=new_net,
                designator=new_e["designator"], pin=new_e["pin"],
            ))
        elif old_net is None and new_net is not None:
            changes.append(Change(
                "additive", "MACRO_NET_ADDED", macro,
                f"宏 {macro} 从空闲脚变成已接信号，新增 {macro}_NET 宏（\"{new_net}\"）",
                old=None, new=new_net,
                designator=new_e["designator"], pin=new_e["pin"],
            ))

    for macro, new_e in new_map.items():
        if macro in old_map or macro in seen_renames:
            continue
        changes.append(Change(
            "additive", "MACRO_ADDED", macro,
            f"新增宏 {macro}（{new_e['designator']}.{new_e['pin']} {new_e['pinName']} → {new_e['literal']}），旧固件不受影响",
            new=new_e["literal"],
            designator=new_e["designator"], pin=new_e["pin"],
        ))

    order = {"breaking": 0, "additive": 1, "patch": 2}
    changes.sort(key=lambda c: (order.get(c.severity, 9), c.macro, c.code))
    breaking = sum(1 for c in changes if c.severity == "breaking")
    additive = sum(1 for c in changes if c.severity == "additive")
    if breaking:
        verdict = "BREAKING"
    elif additive:
        verdict = "ADDITIVE"
    else:
        verdict = "PATCH"
    return {
        "schemaVersion": 1,
        "old": {"project": old.source.get("project"), "generatedAt": old.generated_at},
        "new": {"project": new.source.get("project"), "generatedAt": new.generated_at},
        "verdict": verdict,
        "suggestedBump": BUMP_BY_VERDICT[verdict],
        "changes": [c.to_dict() for c in changes],
        "summary": {
            "breaking": breaking,
            "additive": additive,
            "patch": 0,
            "total": len(changes),
            "oldMacros": len(old_map),
            "newMacros": len(new_map),
        },
    }


def _type_cn(kind: str) -> str:
    return "数字" if kind == "number" else "字符串"


_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def suggest_version(current: str, bump: str) -> str | None:
    """按 SemVer 递增当前版本；格式不对返回 None。"""
    m = _SEMVER_RE.match(current.strip())
    if not m:
        return None
    major, minor, patch = (int(x) for x in m.groups())
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    return None


def render_markdown(report: dict[str, Any], current_version: str | None = None) -> str:
    s = report["summary"]
    lines = [
        "# 契约兼容性报告",
        "",
        f"- 旧契约：{report['old'].get('project') or '-'} / {report['old'].get('generatedAt') or '-'}",
        f"- 新契约：{report['new'].get('project') or '-'} / {report['new'].get('generatedAt') or '-'}",
        f"- 结论：**{report['verdict']}**；SemVer 建议递增 **{report['suggestedBump']}**",
        f"- 宏数量：旧 {s['oldMacros']} → 新 {s['newMacros']}；变更共 {s['total']} 处（breaking {s['breaking']} / additive {s['additive']}）",
        "",
        "## 变更清单",
        "",
    ]
    if not report["changes"]:
        lines.append("宏名、值与类型完全一致，没有对外可见的宏面变化。")
    else:
        lines += ["| 级别 | 代码 | 宏 | 变化 |", "|---|---|---|---|"]
        for c in report["changes"]:
            msg = c["message"].replace("|", "\\|")
            lines.append(f"| {c['severity']} | {c['code']} | `{c['macro']}` | {msg} |")
    lines.append("")
    if current_version:
        nxt = suggest_version(current_version, report["suggestedBump"])
        lines.append(
            f"版本号：当前 {current_version} → 建议 {nxt}" if nxt
            else f"版本号：当前 {current_version} 不是 SemVer，无法给下一版本号"
        )
        lines.append("")
    return "\n".join(lines)
