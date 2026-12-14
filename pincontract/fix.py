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

    def key(self) -> tuple[str, int, str, str, str]:
        """同一处改动的身份。去重、计数都用它，别用行号：
        同一行可能先后被两条规则改，行号相同不代表是同一件事。"""
        return (self.file, self.line, self.macro, self.old_text, self.new_text)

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
    """写回结果。files/applied 分开数，是因为一个文件里可能有多处改动。

    mismatched 是写后自检的产物：写完把文件重新读一遍，逐行确认新值真的落盘了。
    写成功不等于改对（磁盘满、杀毒软件回滚、编辑器同时开着把文件盖回去都见过），
    所以这里不靠"write 没抛异常"就当成了。
    """

    files: int = 0
    applied: int = 0
    skipped: list[str] = field(default_factory=list)
    mismatched: list[str] = field(default_factory=list)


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


# 文件级常量声明的行：const uint8_t PIN_LED = 5; / static const int BUZ = 7;
# 分组：1=头（到名字后的空白） 2=名字 3=值 4=尾（分号与注释）
_CONST_LINE = re.compile(
    r"""^(\s*[^;=]*?\b([A-Za-z_]\w*)\s*=\s*)"""
    # 值里不许出现分号：分号是语句终止符，属于尾组。少了这个排除，
    # `const uint8_t PIN_LED = 4;   // 注释` 会把 `4;` 整块当值，
    # 改出来是 `= 7   // 注释`——分号被吃掉，代码直接编不过。
    r'''((?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^/\s;]|/(?![/*]))+)'''
    r"(.*)$"
)


def _style_value(old_value: str, new_pin: str, side: str | None = None) -> str:
    """按原来的写法套新编号，别把人的风格改掉。

    new_pin 不是纯数字（PA5 / P1.02 这种脚名）时，数字类的写法全都套不上：
    GPIO_NUM_PA5 编译不过。这种情况退回字符串字面量 "PA5"，
    与 gen 生成头文件时的写法一致。
    """
    v = old_value.strip()
    # 8051 的位声明只能写 P1^0 这种形态（^ 是位寻址，不是异或）。
    # 按字符串字面量写成 "P1.0" 编译器直接报错，所以这条必须排在通用分支前面。
    m8051 = re.match(r"^P([0-3])\^([0-7])$", v)
    if m8051:
        n = re.fullmatch(r"P([0-3])\.([0-7])", new_pin)
        if n:
            return f"P{n.group(1)}^{n.group(2)}"
    if not re.fullmatch(r"\d+", new_pin):
        # AVR 的寄存器写法要留在同一个寄存器家族里：PORTD2 -> PORTB3 而不是 "PB3"。
        # 换掉前缀会改掉代码语义（PORT 是输出、PIN 是输入、DDR 是方向），
        # 那不是"修编号"，是替人重写逻辑。
        m = re.match(r"^(PORT|PIN|DDR)([A-K])(\d{1,2})$", v)
        if m and re.fullmatch(r"P([A-K])(\d{1,2})", new_pin):
            return m.group(1) + new_pin[1:]
        # HAL / CubeMX 的两半：脚号那一半只换数字（GPIO_PIN_6 → GPIO_PIN_5），
        # 端口那一半只换字母（GPIOB → GPIOA）。整行改成 "PA5" 会让 CubeMX
        # 下次生成时覆盖掉，也丢掉 _Pin（引脚掩码）与 _GPIO_Port（端口基址）
        # 的语义区别——那不是修编号。
        m = re.match(r"^(?:LL_)?GPIO_Pin_(\d{1,3})$", v, re.IGNORECASE)
        if m and re.fullmatch(r"P[A-K](\d{1,3})", new_pin):
            # 只换脚号数字，前缀（GPIO_PIN_ / LL_GPIO_PIN_）原样留着
            return v[: -len(m.group(1))] + new_pin[2:]
        m = re.match(r"^GPIO([A-K])$", v)
        if m and re.fullmatch(r"P([A-K])\d{1,3}", new_pin):
            return "GPIO" + new_pin[1]
        # TI SimpleLink 的端口那一半写 gpioPortA（不是 GPIOA），
        # 换成 "PA5" 字面量会让整行不再是指针常量，编译直接挂。
        m = re.match(r"^gpioPort([A-K])$", v, re.IGNORECASE)
        if m and re.fullmatch(r"P([A-K])\d{1,3}", new_pin):
            return "gpioPort" + new_pin[1]
        # 脚号那一半是裸数字时（TI 的 X_PIN 4），只换数字，别把整行改成脚名：
        # 端口信息在另一行，改成 "PA5" 会让两半都变成脚名，谁也编不过。
        if side == "pin" and re.fullmatch(r"\d{1,3}[uUlL]*", v):
            nm = re.fullmatch(r"P[A-K](\d{1,3})", new_pin)
            if nm:
                suffix = v[len(v.rstrip("uUlL")):]
                return nm.group(1) + suffix
        # Mbed 的 PA_5：下划线是语法的一部分（PA5 在 Mbed 里不是合法宏）。
        m = re.fullmatch(r"P([A-K])_(\d{1,2})", v, re.IGNORECASE)
        nm = re.fullmatch(r"P([A-K])(\d{1,3})", new_pin)
        if m and nm:
            return f"P{nm.group(1)}_{nm.group(2)}"
        # 瑞萨 FSP 的 BSP_IO_PORT_00_PIN_04：端口两位十进制、脚号两位定长，
        # 少一个前导零就是另一个宏（BSP_IO_PORT_0_PIN_4 不存在）。
        # 注意这里的端口是数字（P004 的 0 是端口号），不是 P[A-K] 的字母。
        m = re.fullmatch(r"BSP_IO_PORT_(\d{2})_PIN_(\d{2})", v, re.IGNORECASE)
        rn = re.fullmatch(r"P(\d)(\d{2})", new_pin)
        if m and rn:
            return f"BSP_IO_PORT_{int(rn.group(1)):02d}_PIN_{int(rn.group(2)):02d}"
        # EFM32 的 gpioPortA, 5：端口与脚号在一行里，逗号后面的空格是写法的一部分。
        m = re.fullmatch(r"gpioPort([A-K])\s*,\s*(\d{1,2})", v, re.IGNORECASE)
        if m and nm:
            return f"gpioPort{nm.group(1)}, {nm.group(2)}"
        # XMC 的 XMC_GPIO_PORT0, 4：端口是数字、脚号在逗号后。
        # 原理图脚名是 P0.04，端口取第一位、脚号去前导零——
        # 写成 XMC_GPIO_PORT0, 04 编译能过但没人这么写。
        m = re.fullmatch(r"XMC_GPIO_PORT(\d{1,2})\s*,\s*(\d{1,2})", v, re.IGNORECASE)
        xn = re.fullmatch(r"P(\d{1,2})\.(\d{1,3})", new_pin)
        if m and xn:
            return f"XMC_GPIO_PORT{int(xn.group(1))}, {int(xn.group(2))}"
        # Silabs Gecko 的 SL_GPIO_PORT_A_PIN(5)：整只脚是一个宏调用，
        # 改成 "PA5" 字面量就不再是宏，编不过。
        m = re.fullmatch(r"SL_GPIO_PORT_([A-K])_PIN\(\s*(\d{1,2})\s*\)", v, re.IGNORECASE)
        sn = re.fullmatch(r"P([A-K])(\d{1,3})", new_pin)
        if m and sn:
            return f"SL_GPIO_PORT_{sn.group(1)}_PIN({sn.group(2)})"
        # PIC 的位寻址 SFR：LATBbits.LATB3 -> LATBbits.LATB5。        # PIC 的位寻址 SFR：LATBbits.LATB3 -> LATBbits.LATB5。
        # 外层（PORT 输入 / LAT 输出 / TRIS 方向）与内层前缀都不能动，
        # 换成 "PB5" 编译器直接报「未定义标识符」，而且丢掉输入输出的区别。
        # 换端口时外层也要跟着换：LATB 的 SFR 里没有 RC1，只改内层会拼出
        # LATBbits.LATC1 这种编不过的行。
        m = re.fullmatch(
            r"(PORT|LAT|TRIS)([A-K])((?:bits)?\.(?:R|LAT|PORT|TRIS)?)([A-K])(\d{1,2})",
            v,
            re.IGNORECASE,
        )
        pic_nm = re.fullmatch(r"R([A-K])(\d{1,2})", new_pin)
        if m and pic_nm:
            inner = m.group(3) + pic_nm.group(1) + pic_nm.group(2)
            return m.group(1) + pic_nm.group(1) + inner
        # 裸的 Rxn（#define LED_PIN RB3）：本来就是脚名，直接换名字就行，
        # 加引号会变成字符串字面量，PIC 的寄存器写法里没有这种东西。
        if re.fullmatch(r"R[A-K]\d{1,2}", v, re.IGNORECASE) and pic_nm:
            return new_pin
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


# CubeMX / HAL 把一只脚拆成两行：<BASE>_Pin = GPIO_PIN_5 与
# <BASE>_GPIO_Port = GPIOA。配对后 lint 报的宏名是 <BASE>（拼出来的那只脚），
# 文件里根本没有这个宏——按原名去找一行都改不到。这里按两半后缀各找一次。
_HAL_HALF_SUFFIXES = ("_GPIO_Port", "_Pin", "_PORT", "_Port", "_PIN")


def _hal_halves(macro: str) -> list[tuple[str, str]]:
    """<BASE> → [("<BASE>_Pin", "pin"), ("<BASE>_GPIO_Port", "port"), ...]。"""
    out: list[tuple[str, str]] = []
    for suffix in _HAL_HALF_SUFFIXES:
        side = "port" if "ort" in suffix else "pin"
        out.append((macro + suffix, side))
    return out


# EFM32 把端口与脚号写在一行的逗号式里：gpioPortA, 5。
# 通用 #define 的值分组在逗号处断开，只改前半截会拼出 "PA5" 5 这种废行。
# 分组与 _DEFINE_LINE 对齐（头/名字/值/尾），值里含逗号，靠非捕获组整体咬住。
_EFM_LINE = re.compile(
    r"^(\s*#\s*define\s+([A-Za-z_]\w*)\s+)"
    r"(gpioPort[A-K]\s*,\s*\d{1,2})"
    r"(.*)$",
    re.IGNORECASE,
)


# Infineon XMC 的逗号式：XMC_GPIO_PORT0, 4。端口是数字，与 EFM32 的 gpioPortA 不同一套，
# 通用值分组在逗号处断开，只改前半截会拼出 "P0.04" 4 这种废行。
_XMC_LINE = re.compile(
    r"^(\s*#\s*define\s+([A-Za-z_]\w*)\s+)"
    r"(XMC_GPIO_PORT\d{1,2}\s*,\s*\d{1,2})"
    r"(.*)$",
    re.IGNORECASE,
)

def _decl_match(body: str, macro: str) -> re.Match | None:
    """这行是不是 macro 的定义行？#define 与文件级常量两种写法都认。

    fix 原来只认 #define，所以 Arduino 风格的 const uint8_t PIN_LED = 5; 明明
    被 lint 扫到了、也报了冲突，fix 却一条都改不了——报告说"能自动修"，
    跑完什么都没动，比不报还糟。
    """
    m = _EFM_LINE.match(body)
    if m and m.group(2) == macro:
        return m
    m = _EFM_LINE.match(body)
    if m and m.group(2) == macro:
        return m
    m = _XMC_LINE.match(body)
    if m and m.group(2) == macro:
        return m
    m = _DEFINE_LINE.match(body)
    if m and m.group(2) == macro:
        return m
    m = _CONST_LINE.match(body)
    if m and m.group(2) == macro:
        return m
    return None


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
        m = _decl_match(line_text, c.macro)
        if not m:
            # 配对出来的脚（HAL / CubeMX / SPL 两行式）在文件里没有同名宏，
            # 只有 _Pin 与 _GPIO_Port 两半。按两半各找一次，能改的都改。
            for half, _side in _hal_halves(c.macro):
                for idx, cand in enumerate(lines, start=1):
                    hm = _decl_match(cand, half)
                    if not hm:
                        continue
                    h_head, _h_macro, h_value, h_tail = hm.groups()
                    h_new = _style_value(h_value, new_pin, _side)
                    if h_new == h_value.strip():
                        continue
                    if h_tail and not h_tail[0].isspace() and h_tail[0] not in ";,)]}":
                        h_tail = " " + h_tail
                    patches.append(
                        Patch(
                            file=key,
                            line=idx,
                            macro=half,
                            old_text=cand,
                            new_text=f"{h_head}{h_new}{h_tail}",
                            reason=f"{c.code}：{h_value.strip()} -> {h_new}（原理图 {c.schematic_pin or '-'}）",
                        )
                    )
            continue
        head, _macro, value, tail = m.groups()
        new_value = _style_value(value, new_pin)
        if new_value == value.strip():
            continue
        # tail 是"值后面的一切"（#define 的空白+注释，常量的分号+注释），原样拼回去。
        # 只有紧贴着的注释才补空格；分号、逗号、右括号本来就该紧贴。
        if tail and not tail[0].isspace() and tail[0] not in ";,)]}":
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


def _atomic_write(f: Path, data: bytes) -> None:
    """同目录临时文件写完再 os.replace，避免写一半留个残文件。

    以前直接 write_bytes 截断原文件：磁盘满或进程被杀时，用户的源码就变成
    半截——比改错值更糟，因为改错还能 diff 出来，截断直接丢内容。
    """
    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(prefix="." + f.name + ".", suffix=".pctmp", dir=str(f.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, f)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _writable(f: Path) -> bool:
    """目标文件自己可写吗。

    原子写是「同目录建临时文件再 os.replace」，在 POSIX 上只需要目录可写，
    目标文件是 444 照样能换掉。用户把文件设成只读通常就是在说「别动它」，
    所以这里显式问一次文件自己的权限，别让原子替换绕过只读位。
    Windows 上 os.access 对只读文件同样返回 False。
    """
    import os

    return os.access(f, os.W_OK)


def _backup(f: Path, backup_dir: Path) -> str | None:
    """写之前先把原文件复制一份，返回备份路径；失败返回 None。

    为什么要备份：fix 是唯一会动用户源码的命令。一份原样副本比 git 更可靠，
    因为固件仓库常常不在版本控制里。
    """
    import shutil

    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f.name
        if target.exists():
            stem, suffix = f.stem, f.suffix
            i = 1
            while (backup_dir / f"{stem}.{i}{suffix}").exists():
                i += 1
            target = backup_dir / f"{stem}.{i}{suffix}"
        shutil.copy2(f, target)
        return str(target)
    except OSError:
        return None


def apply(patches: list[Patch], *, backup_dir: str | Path | None = None) -> ApplyResult:
    """按文件分组、按行号倒序改。只替换目标行，其余字节原样保留。"""
    result = ApplyResult()
    bdir = Path(backup_dir) if backup_dir else None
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

        if bdir is not None:
            saved = _backup(f, bdir)
            if saved is None:
                result.skipped.append(f"{path}：备份失败，为安全起见不改这个文件")
                continue
        lines = src.text.splitlines(keepends=True)
        touched: list[Patch] = []
        for p in sorted(items, key=lambda x: x.line, reverse=True):
            if not (1 <= p.line <= len(lines)):
                result.skipped.append(f"{path}:{p.line} 行号超出文件范围")
                continue
            original = lines[p.line - 1]
            body = original.rstrip("\r\n")
            ending = original[len(body):]
            # 行号漂了（前面插删过行）就跳过，不硬改
            if not _decl_match(body, p.macro):
                result.skipped.append(f"{path}:{p.line} 已经不是 {p.macro} 的定义行")
                continue
            # 生成补丁到真正落盘之间，用户可能已经手改过这一行。只比"是不是
            # 还是这个宏的定义行"不够：值被改成 6 了也照样匹配，补丁会把人工
            # 复核结果覆盖成 7。这里要求整行逐字等于补丁记录的 old_text。
            if p.old_text and body != p.old_text:
                result.skipped.append(
                    f"{path}:{p.line} {p.macro} 的行内容在生成补丁后变过，未改动"
                    f"（现在 {body.strip()!r}，补丁基于 {p.old_text.strip()!r}）"
                )
                continue
            lines[p.line - 1] = p.new_text + ending
            touched.append(p)

        if not touched:
            continue
        new_text = "".join(lines)
        if not _writable(f):
            result.skipped.append(f"{path}：文件是只读的，没改（原子替换只需目录可写，会绕过只读位，这里显式拦住）")
            continue
        try:
            _atomic_write(f, src.bom + new_text.encode(src.encoding))
        except (OSError, UnicodeEncodeError) as exc:
            result.skipped.append(f"{path}：写不进去（{exc}）")
            continue
        # 写后自检：重新读一遍，逐行确认新值落盘。不信任 write 没抛异常。
        try:
            check_lines = _read_source(f).text.splitlines()
        except OSError as exc:
            result.skipped.append(f"{path}：写完读不回来（{exc}）")
            continue
        ok = 0
        for p in touched:
            if 1 <= p.line <= len(check_lines) and check_lines[p.line - 1] == p.new_text:
                ok += 1
            else:
                result.mismatched.append(
                    f"{Path(path).name}:{p.line} {p.macro}（写前计划改这一行，落盘后对不上）"
                )
        result.files += 1
        result.applied += ok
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

def render_unified(patches: list[Patch], *, context: int = 3, root: str | Path | None = None) -> str:
    """生成标准 unified diff，能直接 `git apply` / `patch -p1` 打上去。

    为什么不复用 render_diff：那个是给人看的（每处带 reason），贴进 issue 好看，
    但打不了补丁。要交给别人的东西得机器能读。

    做法是「按计划生成新文件文本，再和原文做 unified_diff」，而不是自己拼 hunk 头——
    自己算行号偏移是这类工具最容易出错的地方，difflib 算的不会错。
    """
    import difflib

    if not patches:
        return ""
    by_file: dict[str, list[Patch]] = {}
    for p in patches:
        by_file.setdefault(p.file, []).append(p)

    root_path = Path(root) if root else None
    out: list[str] = []
    for path, items in sorted(by_file.items()):
        f = Path(path)
        try:
            src = _read_source(f)
        except OSError:
            continue
        old_lines = src.text.splitlines(keepends=True)
        new_lines = list(old_lines)
        for p in items:
            idx = p.line - 1
            if not (0 <= idx < len(new_lines)):
                continue
            body = new_lines[idx].rstrip("\r\n")
            ending = new_lines[idx][len(body):]
            new_lines[idx] = p.new_text + ending
        # 只去掉 \n、保留 \r：CRLF 的文件必须产出带 \r 的内容行，
        # 否则 git apply 会认为文件内容不匹配（实测 apply does not apply）。
        def _keep_cr(lines: list[str]) -> list[str]:
            return [ln[:-1] if ln.endswith("\n") else ln for ln in lines]

        a = _keep_cr(old_lines)
        b = _keep_cr(new_lines)
        if a == b:
            continue
        label = str(f.relative_to(root_path)) if root_path and f.is_relative_to(root_path) else str(f)
        label = label.replace("\\", "/")
        diff = difflib.unified_diff(a, b, fromfile=f"a/{label}", tofile=f"b/{label}",
                                    n=context, lineterm="")
        out.extend(diff)
    return "\n".join(out) + ("\n" if out else "")