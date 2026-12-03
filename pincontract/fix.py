"""把 lint 找到的"引脚号写错"就地改对。

只处理能确定答案的两类：
  PIN_NUMBER_MISMATCH —— 宏名对得上网络，只是编号旧了
  PIN_IS_MODULE_PAD   —— 把模块焊盘号当 IO 号写了

网络名拼错（NET_NOT_IN_SCHEMATIC）不自动改：改哪个名字是人的决定，
工具猜一个反而会把错藏起来。

取舍：默认 dry-run 只打印 diff，要落盘必须显式 --apply；
改写保留原有写法风格（GPIO_NUM_5 / (gpio_num_t)5 / 5 / "PA5"），
不把人的风格统一成工具的风格。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .lint import Conflict

_AUTO_CODES = {"PIN_NUMBER_MISMATCH", "PIN_IS_MODULE_PAD"}

_DEFINE_LINE = re.compile(r"^(\s*#\s*define\s+([A-Za-z_]\w*)\s+)(.+?)(\s*(?:/\*.*)?)$")


@dataclass
class Patch:
    file: str
    line: int
    macro: str
    old_text: str
    new_text: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "line": self.line,
            "macro": self.macro,
            "old": self.old_text,
            "new": self.new_text,
            "reason": self.reason,
        }


def _style_value(old_value: str, new_pin: str) -> str:
    """按原来的写法套新编号，别把人的风格改掉。"""
    v = old_value.strip()
    m = re.match(r"^GPIO_NUM_(\d{1,2})$", v)
    if m:
        return f"GPIO_NUM_{new_pin}"
    m = re.match(r"^\(\s*gpio_num_t\s*\)\s*(\d{1,2})$", v)
    if m:
        return f"(gpio_num_t){new_pin}"
    if re.match(r'^"[^"]*"$', v):
        return f'"{new_pin}"'
    if re.match(r"^\d{1,2}[uUlL]*$", v):
        suffix = v[len(re.match(r"^(\d{1,2})", v).group(1)):]
        return f"{new_pin}{suffix}"
    return new_pin


def plan(conflicts: list[Conflict]) -> list[Patch]:
    """不会读写磁盘，只算出要改哪几行。"""
    patches: list[Patch] = []
    for c in conflicts:
        if c.code not in _AUTO_CODES:
            continue
        if not c.schematic_pin or "." not in c.schematic_pin or not c.macro:
            continue
        new_pin = c.schematic_pin.rsplit(".", 1)[1]
        path = Path(c.file)
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if not (1 <= c.line <= len(lines)):
            continue
        line_text = lines[c.line - 1]
        m = _DEFINE_LINE.match(line_text)
        if not m or m.group(2) != c.macro:
            continue
        head, _macro, value, tail = m.groups()
        new_value = _style_value(value, new_pin)
        if new_value == value.strip():
            continue
        patches.append(
            Patch(
                file=str(path),
                line=c.line,
                macro=c.macro,
                old_text=line_text,
                new_text=f"{head}{new_value}{tail}",
                reason=f"{c.code}：{value.strip()} -> {new_value}（原理图 {c.schematic_pin}）",
            )
        )
    return patches


def apply(patches: list[Patch]) -> int:
    """按文件分组、按行号倒序改，改完的文件数作为返回值。"""
    by_file: dict[str, list[Patch]] = {}
    for p in patches:
        by_file.setdefault(p.file, []).append(p)
    for path, items in by_file.items():
        f = Path(path)
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        for p in sorted(items, key=lambda x: x.line, reverse=True):
            ending = "\n" if lines[p.line - 1].endswith("\n") else ""
            lines[p.line - 1] = p.new_text.rstrip("\r\n") + ending
        f.write_text("".join(lines), encoding="utf-8")
    return len(by_file)


def render_diff(patches: list[Patch]) -> str:
    if not patches:
        return ""
    out: list[str] = []
    for p in patches:
        out.append(f"--- {p.file}:{p.line}")
        out.append(f"- {p.old_text}")
        out.append(f"+ {p.new_text}")
        out.append(f"  ({p.reason})")
    return "\n".join(out)
