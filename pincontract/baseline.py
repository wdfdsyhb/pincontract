"""基线：把已经接受的历史冲突记下来，之后只报新增的。

老工程第一次接进 CI，几百条历史漂移会一起变红。没人会去修那几百条，
于是第一件事是把 CI 关掉 —— 这套工具就白写了。基线解决的是这件事：
先记下"现在这批"，之后只报超出这批的，让老工程能渐进落地。

基线的设计取舍（都是故意的）：

- 指纹不含行号与文件路径。宏从 app_pins.h 挪到 board_pins.h、前面插了几行，
  同一条问题还是同一条问题，不该因为搬家重新变红。
- 指纹含 firmwarePin。同一个宏从写错 3 改成写错 4，是新的错，不能沿用旧豁免。
- 基线会腐烂：修掉的条目留在文件里，下次接入照样豁免。所以 load 之后要把
  "基线里有、这次没出现"的条目报出来（stale），提示人删掉。
- 被压掉的条目仍然计数并打印，不静默消失。锁在柜子里的欠条也是欠条。
- 每条豁免要写清"为什么签收、谁签的、到什么时候"。没有理由的豁免等于关掉检查，
  而永久豁免等于永久关掉：entry 带 reason/created_at/expires_at，过期后自动
  重新报出来，逼人复核而不是无限期压着。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .lint import Conflict

SCHEMA_VERSION = 1


def fingerprint(conflict: Conflict) -> str:
    """一条冲突的稳定身份。

    只取"这件事是什么"，不取"它在第几行"：code 说明错法，macro 说明哪只宏，
    net 说明该接什么，firmwarePin 说明现在写的是什么。四处都相同即同一条。
    """
    raw = "\x1f".join(
        (
            conflict.code,
            conflict.macro or "",
            conflict.net or "",
            conflict.firmware_pin or "",
            conflict.schematic_pin or "",
        )
    )
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


@dataclass
class Entry:
    fingerprint: str
    code: str
    severity: str
    macro: str = ""
    net: str | None = None
    firmware_pin: str | None = None
    schematic_pin: str | None = None
    message: str = ""
    count: int = 1
    # 治理字段：这条为什么被签收、什么时候签的、到什么时候失效。
    # 空 expires_at 表示不过期（老基线的兼容形态，读的时候当"永久"处理，
    # 但打印时会单独提醒一句）。
    reason: str = ""
    created_at: str = ""
    expires_at: str = ""

    def expired_at(self, now: str) -> bool:
        """这条豁免在 now（ISO 时间串）这一刻是否已经失效。

        expires_at 为空的按不过期算：老基线文件里没有这个字段，
        强行判过期会让所有存量基线一次性全部复活。
        """
        if not self.expires_at:
            return False
        return self.expires_at.strip() <= now.strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "code": self.code,
            "severity": self.severity,
            "macro": self.macro,
            "net": self.net,
            "firmwarePin": self.firmware_pin,
            "schematicPin": self.schematic_pin,
            "message": self.message,
            "count": self.count,
            "reason": self.reason,
            "createdAt": self.created_at,
            "expiresAt": self.expires_at,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Entry":
        return cls(
            fingerprint=str(d.get("fingerprint") or ""),
            code=str(d.get("code") or ""),
            severity=str(d.get("severity") or "info"),
            macro=str(d.get("macro") or ""),
            net=d.get("net"),
            firmware_pin=d.get("firmwarePin"),
            schematic_pin=d.get("schematicPin"),
            message=str(d.get("message") or ""),
            count=int(d.get("count") or 1),
            reason=str(d.get("reason") or ""),
            created_at=str(d.get("createdAt") or ""),
            expires_at=str(d.get("expiresAt") or ""),
        )


@dataclass
class Baseline:
    schema_version: int = SCHEMA_VERSION
    generated_at: str = "-"
    source: dict[str, Any] = field(default_factory=dict)
    entries: dict[str, Entry] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.entries)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": self.schema_version,
            "generatedAt": self.generated_at,
            "note": "已接受的历史冲突。check --baseline 会压掉这些，只报新增。修掉之后请用 --write-baseline 重写。",
            "source": self.source,
            "entries": [e.to_dict() for e in sorted(self.entries.values(), key=lambda x: x.fingerprint)],
        }

    @classmethod
    def from_dict(cls, d: Any) -> "Baseline":
        if not isinstance(d, dict):
            raise ValueError("基线文件顶层必须是对象，拿到的是 {}".format(type(d).__name__))
        entries: dict[str, Entry] = {}
        for item in d.get("entries") or []:
            if not isinstance(item, dict):
                continue
            e = Entry.from_dict(item)
            if e.fingerprint:
                entries[e.fingerprint] = e
        return cls(
            schema_version=int(d.get("schemaVersion") or SCHEMA_VERSION),
            generated_at=str(d.get("generatedAt") or "-"),
            source=dict(d.get("source") or {}),
            entries=entries,
        )


def load(path: str | Path) -> Baseline:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    return Baseline.from_dict(json.loads(text))


def build(conflicts: Iterable[Conflict], *, source: dict[str, Any] | None = None,
          generated_at: str = "-", reason: str = "",
          created_at: str = "", expires_at: str = "") -> Baseline:
    """把当前这批冲突收成基线。同一条指纹出现多次只记一次、累加 count。

    reason / expires_at 是治理信息：谁为了什么把这条账签收了、到哪天为止。
    空着也能写（老用法照旧），但 CLI 会给一句提醒——没有期限的豁免会一直压着。
    """
    entries: dict[str, Entry] = {}
    for c in conflicts:
        fp = fingerprint(c)
        if fp in entries:
            entries[fp].count += 1
            continue
        entries[fp] = Entry(
            fingerprint=fp,
            code=c.code,
            severity=c.severity,
            macro=c.macro or "",
            net=c.net,
            firmware_pin=c.firmware_pin,
            schematic_pin=c.schematic_pin,
            message=c.message,
            count=1,
            reason=reason,
            created_at=created_at or generated_at,
            expires_at=expires_at,
        )
    return Baseline(generated_at=generated_at, source=dict(source or {}), entries=entries)


@dataclass
class Filtered:
    """过滤结果。三个都留着：压掉的要报数，烂掉的要催人删。"""

    kept: list[Conflict] = field(default_factory=list)
    suppressed: list[Conflict] = field(default_factory=list)
    stale: list[Entry] = field(default_factory=list)
    expired: list[Entry] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        def by_sev(items: Iterable[Conflict], sev: str) -> int:
            return sum(1 for c in items if c.severity == sev)

        return {
            "kept": len(self.kept),
            "suppressed": len(self.suppressed),
            "suppressedErrors": by_sev(self.suppressed, "error"),
            "suppressedWarnings": by_sev(self.suppressed, "warn"),
            "stale": len(self.stale),
            "expired": len(self.expired),
        }


def filter_conflicts(conflicts: list[Conflict], baseline: Baseline | None, *,
                     now: str = "") -> Filtered:
    """按基线压掉历史冲突。过期的条目不再压，且单独列出来催人复核。

    now 传空就不判过期（测试和老调用方不必关心时钟）；CLI 每次都会传。
    """
    if baseline is None:
        return Filtered(kept=list(conflicts))
    current = now.strip() or "9999-12-31T23:59:59+00:00"
    seen: set[str] = set()
    out = Filtered()
    for c in conflicts:
        fp = fingerprint(c)
        seen.add(fp)
        entry = baseline.entries.get(fp)
        if entry is None:
            out.kept.append(c)
        elif entry.expired_at(current):
            # 过期就不算数：这条重新报出来。条目同时记进 expired，
            # 让人看见"是你自己签的期限到了"，而不是以为是新冒出来的问题。
            out.kept.append(c)
            if entry not in out.expired:
                out.expired.append(entry)
        else:
            out.suppressed.append(c)
    out.stale = [
        e for fp, e in baseline.entries.items()
        if fp not in seen and not e.expired_at(current)
    ]
    out.stale.sort(key=lambda e: (e.code, e.macro))
    out.expired.sort(key=lambda e: (e.expires_at, e.code, e.macro))
    return out
