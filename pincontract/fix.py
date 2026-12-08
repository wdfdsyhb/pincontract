"""把 lint 找到的"引脚号写错"就地改对。

只处理能确定答案的两类：
  PIN_NUMBER_MISMATCH —— 宏名对得上网络，只是编号旧了
  PIN_IS_MODULE_PAD   —— 把模块焊盘号当 IO 号写了

网络名拼错（NET_NOT_IN_SCHEMATIC）不自动改：改哪个名字是人的决定，
工具猜一个反而会把错藏起来。

写回的安全底线（这几条都是踩过的坑）：
- 只按行替换，绝不整文件重写。整文件 write_text 会把 CRLF 变 LF，
  把 GBK 注释变成乱码——工程里几百行注释一起毁掉，人不敢再用。
- 编码与 BOM 从原文件探测，写完原样写回。GBK 工程改完还是 GBK。
- 换行符逐行保留：原来这行是 \r\n 就还是 \r\n。
- 目标行必须还能匹配到同一个宏名，行号漂了就跳过并报出来，
  不硬改——改错行的代价比不改大。

改写保留原有写法风格（GPIO_NUM_5 / (gpio_num_t)5 / 5 / "PA5"），
不把人的风格统一成工具的风格。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .lint import Conflict

_AUTO_CODES = {"PIN_NUMBER_MISMATCH", "PIN_IS_MODULE_PAD"}

# 行尾注释必须原样留住：只认块注释会把 `#define LED 3 // 灯` 的注释吃进
# value，替换时整段丢掉——评审实测到的那条「改完注释没了」。
# 分组：1=头（含 define 与宏名后空白） 2=宏名 3=值 4=尾（空白 + 行注释/块注释）
_DEFINE_LINE = re.compile(
    r"""^(\s*#\s*define\s+([A-Za-z_]\w*)[ \t]+)"""
    r'''((?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^/\s]|/(?![/*]))+)'''
    r"(.*)$"
)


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


@dataclass
class ApplyResult:
    """写回结果。files/applied 分开数，是因为一个文件里可能有多处改动。"""

    files: int = 0
    applied: int = 0
    skipped: list[str] = field(default_factory=list)


@dataclass
class _Source:
    """一个源文件的原始字节形态，写回时要一模一样地还回去。"""

    path: Path
    text: str
    encoding: str
    bom: bytes


def _read_source(path: Path) -> _Source:
    """按 BOM / UTF-8 / GB18030 顺序解码，记住编码与 BOM 以便原样写回。

    顺序不能反：GBK 文件用 utf-8 解会抛错（好），但有些 GBK 字节序列
    恰好也是合法 UTF-8（坏），所以先试 utf-8 再试 gb18030 是正确方向。
    """
    data = path.read_bytes()
    bom = b""
    if data.startswith(b"\xef\xbb\xbf"):
        bom = b"\xef\xbb\xbf"
        data = data[len(bom):]
    for enc in ("utf-8", "gb18030"):
        try:
            return _Source(path=path, text=data.decode(enc), encoding=enc, bom=bom)
        except UnicodeDecodeError:
            continue
    # 两种都解不开：按 latin-1 逐字节往返，至少不会破坏原有字节
    return _Source(path=path, text=data.decode("latin-1"), encoding="latin-1", bom=bom)


def _style_value(old_value: str, new_pin: str) -> str:
    """按原来的写法套新编号，别把人的风格改掉。

    new_pin 不是纯数字（PA5 / P1.02 这种脚名）时，数字类的写法全都套不上：
    GPIO_NUM_PA5 编译不过。这种情况退回字符串字面量 "PA5"，
    与 gen 生成头文件时的写法一致。
    """
    v = old_value.strip()
    if not re.fullmatch(r"\d+", new_pin):
        return '"' + new_pin.replace("\\", "\\\\").replace('"', '\\"') + '"'
    m = re.match(r"^GPIO_NUM_(\d{1,3})$", v)
    if m:
        return f"GPIO_NUM_{new_pin}"
    m = re.match(r"^GPIO(\d{1,3})$", v)
    if m:
        return f"GPIO{new_pin}"
    m = re.match(r"^\(\s*gpio_num_t\s*\)\s*(\d{1,3})$", v)
    if m:
        return f"(gpio_num_t){new_pin}"
    if re.match(r'^"[^"]*"$', v):
        return f'"{new_pin}"'
    m = re.match(r"^(\d{1,3})([uUlL]*)$", v)
    if m:
        return f"{new_pin}{m.group(2)}"
    return new_pin


def plan(conflicts: list[Conflict]) -> list[Patch]:
    """不会写磁盘，只算出要改哪几行。"""
    patches: list[Patch] = []
    cache: dict[str, list[str]] = {}
    for c in conflicts:
        if c.code not in _AUTO_CODES:
            continue
        if not c.macro:
            continue
        # 只认 lint 明确给出的"应写值"。拿 schematic_pin 的脚号兜底会把
        # STM32 的 PA5 改成 2（那是 LQFP-48 的第 2 脚，不是固件里的脚名）。
        new_pin = c.expected
        if not new_pin:
            continue
        path = Path(c.file)
        key = str(path)
        if key not in cache:
            try:
                cache[key] = _read_source(path).text.splitlines()
            except OSError:
                cache[key] = []
        lines = cache[key]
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
        # tail 是"值后面的一切"（空白 + 行注释 + 块注释），原样拼回去
        if tail and not tail[0].isspace():
            tail = " " + tail
        patches.append(
            Patch(
                file=key,
                line=c.line,
                macro=c.macro,
                old_text=line_text,
                new_text=f"{head}{new_value}{tail}",
                reason=f"{c.code}：{value.strip()} -> {new_value}（原理图 {c.schematic_pin or '-'}）",
            )
        )
    return patches


def apply(patches: list[Patch]) -> ApplyResult:
    """按文件分组、按行号倒序改。只替换目标行，其余字节原样保留。"""
    result = ApplyResult()
    by_file: dict[str, list[Patch]] = {}
    for p in patches:
        by_file.setdefault(p.file, []).append(p)

    for path, items in by_file.items():
        f = Path(path)
        try:
            src = _read_source(f)
        except OSError as exc:
            result.skipped.append(f"{path}：读不到（{exc}）")
            continue

        lines = src.text.splitlines(keepends=True)
        touched = 0
        for p in sorted(items, key=lambda x: x.line, reverse=True):
            if not (1 <= p.line <= len(lines)):
                result.skipped.append(f"{path}:{p.line} 行号超出文件范围")
                continue
            original = lines[p.line - 1]
            body = original.rstrip("\r\n")
            ending = original[len(body):]
            # 行号漂了（前面插删过行）就跳过，不硬改
            m = _DEFINE_LINE.match(body)
            if not m or m.group(2) != p.macro:
                result.skipped.append(f"{path}:{p.line} 已经不是 {p.macro} 的定义行")
                continue
            lines[p.line - 1] = p.new_text + ending
            touched += 1

        if not touched:
            continue
        new_text = "".join(lines)
        try:
            f.write_bytes(src.bom + new_text.encode(src.encoding))
        except (OSError, UnicodeEncodeError) as exc:
            result.skipped.append(f"{path}：写不进去（{exc}）")
            continue
        result.files += 1
        result.applied += touched
    return result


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
