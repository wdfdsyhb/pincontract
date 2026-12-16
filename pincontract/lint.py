"""反向校验：拿固件里已有的 #define 去对原理图。

这是整套工具真正的价值点——多数团队的实际状态是"固件头文件早就写好了，
原理图后来改过"，方向反过来查才能抓到线上事故。

三类判定的取舍（都来自实际误报/漏报的教训）：
- 同一只脚被多个宏引用不一定是错：(gpio_num_t)5 与 GPIO_NUM_5 是常见别名。
  只有当两个宏各自指向**不同网络**时才算真冲突。
- 宏名对不上网络时不能一律放过：把 EN/chip_pu 当普通 IO 用是最常见的翻车点，
  只要宏指向的那只脚在原理图里是锁定角色，就报出来。
- 固定功能脚（EN/BOOT/USB）本来就不会有固件宏，别报"信号缺失"当噪声。

解析层要能吃下真实工程里的写法（评审实测漏报过这些）：
- 行注释 // 与块注释 /* */（跨行）
- GPIO4、GPIO_NUM_4、(gpio_num_t)4、4u
- nRF 的 P1.02、STM32 的 PA5、三位数脚号（BGA 封装焊盘号能到三位）
- 值写成字符串 "PA5" / "IO4"
解析不出来的行不猜，只记一条 note，让用户知道"这行没算进去"。
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .contract import Contract

DEFAULT_PREFIX = "BOARD_"

_DEFINE_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s+(.+?)\s*$")
# 空值 #define（#define FEATURE / 头文件卫哨 #define APP_PINS_H）：有名字没值。
# 它不是引脚，但"这个名字存在"这件事必须记进已知宏表，否则后面的 #ifdef
# 会把整段分支判成不编译，分支里的引脚定义无声消失（第二十六轮评审实测）。
_DEFINE_EMPTY_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s*$")

# 名字像"配置项"的宏不是引脚，跳过以免噪声。
# 第十八轮收窄：原来 TAG / DEBUG / VERSION / BUILD 是前缀匹配，DEBUG_LED 5、
# TAG_PIN 6 这种真引脚宏被静默吞掉——固件里明明有引脚定义，报告却全绿，
# 这是最危险的假绿（评审实测）。现在改成"配置词只能出现在词尾"：
# DEBUG_LEVEL 跳过，DEBUG_LED 照常扫。
_SKIP_NAME_RE = re.compile(
    r"^(?:_|CONFIG_|ESP_|ARDUINO|LOG_|APP_LOG|HAS_|ENABLE_|USE_|SIZE_|LEN_|MAX_|MIN_)"
    r"|(?:_|^)(?:LEVEL|BAUD|RATE|FREQ|CLOCK|TIMEOUT|DELAY|PERIOD|INTERVAL|COUNT"
    r"|SIZE|LEN|MAX|MIN|STACK|PRIORITY|QUEUE|BUF|MS|HZ|KHZ|MHZ|VERSION|REV|BUILD|PART)$"
    # 配置词的第二种形态：语义后缀（LED_ON / LED_ACTIVE_LOW / BUTTON_DEBOUNCE）。
    # 这些值的含义是"灯的开关状态/去抖毫秒数"，不是脚号；不收进来它们会被
    # 当成引脚报 PIN_NOT_IN_SCHEMATIC，把 --strict 卡红（第二十六轮评审实测）。
    # 仍然只认词尾，LED_PIN / BUTTON_PIN 这类真引脚宏不受影响。
    r"|(?:_|^)(?:ON|OFF|LOW|HIGH|MASK|BIT|SHIFT|POS|STATE|MODE|POLARITY|ACTIVE"
    r"|DEBOUNCE|TIME|COLOR|COLOUR|BRIGHTNESS|DUTY)$",
)

# 别名判定：宏名里带这些后缀说明同一只脚的第二种写法
_ALIAS_SUFFIX = re.compile(r"(_GPIO|_PIN|_NUM|_IO|_ID|_NO)$")

# 网络名声明：宏值是字符串，但它是"这只脚接哪个网络"的说明，不是引脚号。
# 只对字符串值成立——MOTOR_NET 5 是引脚 5，不是网络名（第十八轮）。
_NET_DECL_SUFFIX = re.compile(r"_NET$")

# 预处理器分支：#if / #ifdef / #ifndef / #elif / #else / #endif / #undef
_COND_RE = re.compile(r"^\s*#\s*(ifdef|ifndef|if|elif|else|endif|undef)(?!\w)(.*)$")
_DEFINED_CALL = re.compile(r"defined\s*\(\s*([A-Za-z_]\w*)\s*\)|defined\s+([A-Za-z_]\w*)")
_IDENT_RE = re.compile(r"[A-Za-z_]\w*")
_EXPR_OK = re.compile(r"^[\s0-9A-Za-z_()!<>=&|+\-*/%]+$")
# 求值表达式长度上限：正常 #if 条件几十字符就写完，过长不猜。
_MAX_EXPR_LEN = 1024
# 移位位数上限：防止 1<<100000000 这类表达式吃光内存。
_MAX_SHIFT = 64

# #if 里的整数常量：0x0200 这种十六进制会被 _IDENT_RE 当成标识符 x0200，
# 1U / 1UL 这种后缀会让 eval 直接抛。两者都归成十进制再去替换标识符。
_INT_LITERAL = re.compile(r"(?<![\w.])(0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9]\d*)(?:[uUlL]{0,3})(?![\w.])")

# C 里 08 / 09 不是合法八进制常量，编译器会直接报错；按引脚号收下等于替它猜。
_BAD_OCTAL = re.compile(r"^0\d*[89]")

# ---- C/C++ 常量声明：Arduino 与大量裸机工程根本不写 #define ----
# 只认带整型类型的声明行（const uint8_t PIN_LED = 5; / static const int BUZ = 7;）。
# 限定词那一组必须至少出现一个（const / constexpr / static），否则 int i = 0 这种
# 文件级计数器会被当成引脚 0——见 _C_CONST_QUAL。
_C_CONST_QUAL = re.compile(r"\b(?:const|constexpr|static)\b")
_C_CONST_DECL = re.compile(
    r"^\s*(?:(?:static|const|constexpr|inline|volatile|extern|unsigned|signed|short|long|register)\s+)*"
    r"(?:uint8_t|uint16_t|uint32_t|uint64_t|int8_t|int16_t|int32_t|int64_t|u?int|char|bool|byte|word"
    r"|size_t|gpio_num_t|pin_size_t|PinName|auto|double|float)"
    r"\s+(.+?);\s*$"
)
# 单个声明子：NAME = VALUE。带 [] 的数组、指针、引用都匹配不上，直接不收。
_CONST_PAIR = re.compile(r"^([A-Za-z_]\w*)\s*=\s*(.+)$")
# 名字得像引脚才收：PIN_LED / LED_CTRL / BTN_A 这类带段边界的，
# 以及 Arduino 惯用的 ledPin / btnPin 这种 camelCase 结尾。
# 这条规则挡的是 const int bufferSize = 64; —— 收了它就会报"引脚 64"，
# 一条明显错的结论比漏收更伤：用户看到就再也不信这个工具了。
_PINISH_NAME = re.compile(
    r"(?i)(?:^|_)(?:PIN|GPIO|IO|LED|BTN|BUTTON|BUZ|BUZZER|RELAY|SSR|REED"
    r"|SDA|SCL|MOSI|MISO|SCK|CS|TX|RX|TXD|RXD|SWDIO|SWCLK|SWO|RESET|NRST)(?:$|_|\d)"
    r"|[a-z](?:Pin|Led|Btn|Gpio|Buzzer)$"
)

# 按规则跳过的宏逐条记 note 的上限（与认不出的宏分开计数）
_MAX_SKIP_NOTES = 20

# 目录扫描认的源码后缀。watch.py 复用这一份，别再各写各的：
# lint 少扫一个 .ino，watch 就少盯一个文件，两边必须同源。
SOURCE_SUFFIXES = {".h", ".hh", ".hpp", ".c", ".cc", ".cpp", ".inc", ".ino", ".cxx", ".hxx"}

# 设备树源（Zephyr overlay / Linux dts）。单独一份：C 解析器看不懂它们，
# 走 _scan_dts_text；但目录扫描要一起收，否则 src/ 里放 overlay 就等于没扫。
DTS_SUFFIXES = {".dts", ".dtsi", ".overlay"}

# DTS 里带引脚号的性质名（gpios / led-gpios / cs-gpios ...）。判据是名字里含 gpio，
# 因为自定义性质（motor-gpios）也常见；不含 gpio 的性质一律不当引脚声明。
_DTS_PROP = re.compile(r"^\s*(?:([A-Za-z_][\w-]*)\s*:\s*)?([A-Za-z_][\w-]*)\s*=\s*(.*);\s*$")
_DTS_NODE_OPEN = re.compile(r"^\s*(?:([A-Za-z_][\w-]*)\s*:\s*)?([A-Za-z_][\w@.,-]*)\s*\{\s*$")
_DTS_REF_OPEN = re.compile(r"^\s*&\s*([A-Za-z_][\w]*)\s*\{\s*$")
# <&gpio0 13 GPIO_ACTIVE_HIGH> / <&gpioa 5 0>：phandle + 引脚号 + 可选标志
_DTS_PHANDLE = re.compile(r"<\s*&\s*([A-Za-z_][\w]*)\s+(\d+)\b")
_DTS_GPIO_PORT = re.compile(r"^gpio([a-k])$", re.IGNORECASE)
_DTS_GPIO_NUM = re.compile(r"^gpio(\d{1,2})$", re.IGNORECASE)

# 目录扫描认的全部后缀：C 源码 + 设备树。watch 与 lint 共用这一份。
SCAN_SUFFIXES = SOURCE_SUFFIXES | DTS_SUFFIXES

# 目录扫描默认剪掉的目录。第三方库与构建产物里的 #define 是误报大户：
# .pio/libdeps 里一份 Arduino 库、build/ 里一份生成头，都能把"这个宏指向
# 网络 X"整成假红，而用户其实一行都没写。剪在进入之前，不是事后过滤。
# 注意只按目录名匹配，不按路径——用户的 src/build/ 也会被剪，这是刻意的：
# 那是构建产物，不是手写源码。
DEFAULT_EXCLUDE_DIRS = (
    ".git",
    ".hg",
    ".svn",
    ".pio",
    ".venv",
    "venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "managed_components",
    "out",
    "third_party",
    "thirdparty",
)

# 认不出的宏逐条记 note 的上限。巨型第三方日志库一拖几百个 #define，
# 全列会把 notes 刷成几百行，评委看不到重点；超出只计数，明细在 unparsed 字段。
_MAX_UNPARSED_NOTES = 40

# ---- 引脚值归一化：顺序即优先级 ----
_GPIO_CAST = re.compile(r"^\(+\s*(?:gpio_num_t|uint(?:8|16|32)_t|int)\s*\)+\s*(.+)$")
_GPIO_NUM_MACRO = re.compile(r"^GPIO_NUM_(\d{1,3})$")
_GPIO_SHORT = re.compile(r"^GPIO(\d{1,3})$")
_PORT_NAME = re.compile(r"^P([A-K])(\d{1,2})$")
# 瑞萨 RA 的引脚名：P004 / P100 / P1004 / P1515。端口 1-2 位、脚号定长两位，
# 是 FSP 手册与符号库里的写法（BSP_IO_PORT_10_PIN_04 归一成 P1004）。
# 与 _PORT_NAME 的字母口是两套编号体系：这里 P 后面全是数字，不能混成一条正则。
_RA_NAME = re.compile(r"^P(\d{1,2})(\d{2})$")
_NRF_NAME = re.compile(r"^P(\d)\.(\d{1,2})$")
# Zephyr 的 nRF 写法：NRF_GPIO_PIN_MAP(0, 4) / NRF_PIN(0, 5)。端口与脚号写在参数里，
# 归一成与 _NRF_NAME 同一种 P0.04 形态（脚号补两位），否则同一只脚两种写法对不上。
# 8051（STC / AT89 / 沁恒 8051 系列）的位寻址写法：P1^0 是 P1 口第 0 位。
# 国内高校单片机课几乎全是这套，固件里满屏 sbit LED = P1^0; 和 #define BUZ P2^3。
_SBIT_8051 = re.compile(r"^P([0-3])\^([0-7])$", re.IGNORECASE)
_SBIT_DECL = re.compile(r"^\s*sbit\s+([A-Za-z_]\w*)\s*=\s*(.+?)\s*;\s*(?://.*|/\*.*\*/\s*)?$")
_NRF_MAP = re.compile(r"^NRF_(?:GPIO_)?PIN_MAP\(\s*(\d)\s*,\s*(\d{1,2})\s*\)$", re.IGNORECASE)
_NRF_PIN_FN = re.compile(r"^NRF_PIN\(\s*(\d)\s*,\s*(\d{1,2})\s*\)$", re.IGNORECASE)
_MSP_P = re.compile(r"^P(\d)_(\d{1,2})$")
_GP_NAME = re.compile(r"^GP(\d{1,2})$")
_IO_NAME = re.compile(r"^IO(\d{1,3})$")
# AVR 惯写寄存器名而不是脚名：PORTD2 / PIND2 / DDRB5 都是"B 口 2 号脚"。
# 只认带数字的写法；裸的 PORTD / PIND / DDRB 是整个端口，不是某只脚。
# 大小写都要认：AVR 头文件里是 PORTD2，但库里/macro 拼出来的可能是 portd2。
_AVR_REG = re.compile(r"^(?:PORT|PIN|DDR)([A-K])(\d{1,2})$", re.IGNORECASE)
# 裸寄存器名 PORTB / PIND / DDRA 指整个端口（8 只脚），不是某一只脚。
_AVR_PORT_ONLY = re.compile(r"^(?:PORT|PIN|DDR)[A-K]$")
# ARM Mbed OS 的脚名：PA_5 / PB_0 / PC_13。下划线分隔端口字母与脚号，
# 这是 Mbed 官方 pinmap 的固定形态，与 STM32 的 PA5 是同一只脚。
_MBED_PIN = re.compile(r"^P([A-K])_(\d{1,2})$", re.IGNORECASE)
# 瑞萨 FSP / RA：BSP_IO_PORT_00_PIN_04。端口与脚号都是两位十进制，
# 拼出来的 P004 就是 RA 手册与 FSP 里的引脚名（P + 三位）。
_RENESAS_PIN = re.compile(r"^BSP_IO_PORT_(\d{2})_PIN_(\d{2})$", re.IGNORECASE)
# Silicon Labs EFM32/EFR32 的逗号式：一只脚写成一个宏的两个参数，
# 端口与脚号都在值里，形如 gpioPortA, 4。
_EFM32_PAIR = re.compile(r"^gpioPort([A-K])\s*,\s*(\d{1,2})$", re.IGNORECASE)

# Infineon XMC：端口与脚号也写成逗号式，但端口是数字（0-15），
# 形如 XMC_GPIO_PORT0, 5。与 EFM32 的 gpioPortA 是两套，正则不能混。
_XMC_PAIR = re.compile(r"^XMC_GPIO_PORT(\d{1,2})\s*,\s*(\d{1,2})$", re.IGNORECASE)
# Silicon Labs Gecko SDK（含 EFM32/EFR32 的 SL_ 别名层）：
# 一只脚写成一个宏调用 SL_GPIO_PORT_A_PIN(5)，端口字母与脚号都在括号里。
_SILABS_PIN = re.compile(r"^SL_GPIO_PORT_([A-K])_PIN\(\s*(\d{1,2})\s*\)$", re.IGNORECASE)

# PIC 的位寻址 SFR：XC8 写 PORTAbits.RA2 / LATBbits.LATB3，XC16/XC32 省掉 bits 写 PORTA.RA2。
# 外层（PORT 输入 / LAT 输出 / TRIS 方向）与内层（R / LAT / TRIS 前缀）指向同一只脚，
# 所以归一成 RA2 这种端口名形态——与 #define LED RA2 完全等价。
# 内外层端口字母必须一致：PORTA 的 SFR 里不会有 RB3，写错了不猜。
_PIC_SFR = re.compile(
    r"^(PORT|LAT|TRIS)([A-K])(?:bits)?\.(?:R|LAT|PORT|TRIS)?([A-K])(\d{1,2})$",
    re.IGNORECASE,
)

# 裸的 Rxn：有人直接 #define LED_PIN RB3（不经 SFR），与 PIC 符号脚名同形。
# 只认 R 前缀而不是 P：Pxn 已经是 STM32 的写法，混进来会让两家串台。
_PIC_BARE = re.compile(r"^R([A-K])(\d{1,2})$", re.IGNORECASE)
_STRING_LIT = re.compile(r'^"([^"]*)"$')
_PLAIN_INT = re.compile(r"^(\d{1,3})(?:[uUlL]{0,3})$")
_HEX_INT = re.compile(r"^0[xX]([0-9a-fA-F]{1,4})(?:[uUlL]{0,3})$")


@dataclass
class FirmwarePin:
    macro: str
    raw_value: str
    pin: str
    line: int
    file: str
    style: str
    # 这条定义落在"条件分支求不出来"的区域里（#if 表达式认不出，或同名宏被
    # 重复定义）。核对时按 warn 报，不按 error——工具不知道该取哪个分支，
    # 就不能把另一个分支的值说成错的。
    conditional: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "macro": self.macro,
            "value": self.raw_value,
            "pin": self.pin,
            "line": self.line,
            "file": self.file,
            "style": self.style,
            "conditional": self.conditional,
        }


@dataclass
class ScanProblem:
    """扫固件时遇到的问题：路径不存在、空文件、二进制、编码可疑。

    这些必须能被 CLI 看到并让退出码非 0——CI 里写错路径却报绿，
    是这套工具最危险的失败方式（看着跑过了，其实什么都没校验）。
    """

    path: str
    code: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "code": self.code, "reason": self.reason}


@dataclass
class FirmwareScan:
    pins: list[FirmwarePin] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    problems: list[ScanProblem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # 认不出引脚号的 #define 总数与已记成 note 的条数（超过上限只计数）
    skipped_defines: int = 0
    unparsed_noted: int = 0
    # 按规则跳过（配置项名字 / 网络名声明）的宏：已记 note 的条数
    skipped_noted: int = 0
    # 原始暂存区：(文件, 行号, 宏名, 值)。STM32 HAL 的 <BASE>_PORT GPIOB +
    # <BASE>_PIN GPIO_PIN_5 两半在这里配对，配上的升级成真引脚。
    unparsed: list[tuple[str, int, str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems and bool(self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "problems": [p.to_dict() for p in self.problems],
            "notes": self.notes,
            "macros": len(self.pins),
            "conditionalMacros": sum(1 for p in self.pins if p.conditional),
        }


@dataclass
class Conflict:
    code: str
    severity: str
    macro: str
    firmware_pin: str | None
    schematic_pin: str | None
    net: str | None
    message: str
    fix: str
    file: str
    line: int
    # 应写进固件的那个值（脚名 PA5 / 编号 7）。None 表示"没有确定的正确值"，
    # 自动修复只认这个字段——拿原理图物理脚号去改会把 STM32 的 PA5 写成 2。
    expected: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "macro": self.macro,
            "firmwarePin": self.firmware_pin,
            "schematicPin": self.schematic_pin,
            "net": self.net,
            "message": self.message,
            "fix": self.fix,
            "file": self.file,
            "line": self.line,
            "expected": self.expected,
        }


# ---------------------------------------------------------------- 解析


def strip_comments(line: str, in_block: bool) -> tuple[str, bool]:
    """剥掉 C 注释，保留字符串里的 // 与 /*（"http://x" 不能被截断）。

    返回 (净文本, 行末是否仍在块注释里)。块注释跨行，所以状态要带出去。
    """
    out: list[str] = []
    i = 0
    n = len(line)
    quote = ""
    while i < n:
        ch = line[i]
        if in_block:
            if ch == "*" and i + 1 < n and line[i + 1] == "/":
                in_block = False
                i += 2
                continue
            i += 1
            continue
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(line[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = line[i + 1]
            if nxt == "/":
                break
            if nxt == "*":
                in_block = True
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out), in_block


def _balanced(text: str) -> bool:
    """括号是否首尾配对（用于安全地剥一层外层括号）。"""
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i != len(text) - 1:
                return False
    return depth == 0


def normalize_pin_value(value: str) -> tuple[str, str] | None:
    """把固件里的引脚写法归一成引脚号，返回 (引脚号, 写法名)。

    认不出来就返回 None——不猜。三位数脚号与 nRF 的 P1.02 都要能过。
    """
    v = value.strip().rstrip(",;").strip()
    if not v:
        return None

    # 值本身可能是字符串字面量，剥掉引号再当一次表达式看
    lit = _STRING_LIT.match(v)
    if lit:
        inner = lit.group(1).strip()
        got = normalize_pin_value(inner) if inner else None
        return (got[0], "string") if got else None

    # 反复剥强转与外层括号：((gpio_num_t)4)、((4)) 都要能过
    for _ in range(6):
        if v.startswith("(") and v.endswith(")") and _balanced(v):
            v = v[1:-1].strip()
            continue
        m = _GPIO_CAST.match(v)
        if not m:
            break
        v = m.group(1).strip()

    m = _GPIO_NUM_MACRO.match(v)
    if m:
        return m.group(1), "gpio_num"
    m = _GPIO_SHORT.match(v)
    if m:
        return m.group(1), "gpio_short"
    m = _PLAIN_INT.match(v)
    if m:
        digits = m.group(1)
        if len(digits) > 1 and digits.startswith("0"):
            # C 里 010 是八进制 8，不是十进制的 10。按编译器看到的值归一，
            # 否则工具会替固件"猜"一个编译器不认的脚号。
            if _BAD_OCTAL.match(v):
                return None  # 08 / 09 连合法常量都不是，交给调用方记 note
            return str(int(digits, 8)), "octal_int"
        return digits, "plain_int"
    m = _HEX_INT.match(v)
    if m:
        return str(int(m.group(1), 16)), "hex_int"
    m = _PORT_NAME.match(v)
    if m:
        return v.upper(), "port_name"
    m = _RA_NAME.match(v)
    if m:
        # 瑞萨 RA 的 P1004（端口 10、脚号 04）。原样大写返回，比较层逐字比：
        # 这是 FSP 手册与符号库的写法，不补零也不去零。
        return v.upper(), "ra_name"
    m = _AVR_REG.match(v)
    if m:
        # AVR 惯写寄存器名：PORTD2 / PIND2 / DDRB5 都是"D/B 口 2/5 号脚"。
        # 三种写法指向同一只脚，归一成原理图符号的 Pxn。
        return ("P" + m.group(1) + m.group(2)).upper(), "avr_reg"
    m = _NRF_NAME.match(v)
    if m:
        # 原样保留作者写的那一位/两位：8051 写 P1.0、nRF 写 P0.04，
        # 报告里照抄才不会让人以为工具改了他的脚名。比较时由 _norm 统一补位。
        return v.upper(), "nrf_port"
    m = _NRF_MAP.match(v) or _NRF_PIN_FN.match(v)
    if m:
        # 参数里的 0 与 4 直接拼成 P0.4，不做补位（理由同上，比较交给 _norm）
        return f"P{m.group(1)}.{int(m.group(2))}", "nrf_map"
    m = _SBIT_8051.match(v)
    if m:
        # 8051 的 P1^0 就是 P1 口第 0 位，与原理图符号的 P1.0 同一只脚
        return f"P{m.group(1)}.{m.group(2)}", "sbit_8051"

    m = _MBED_PIN.match(v)
    if m:
        # Mbed 的 PA_5 与 STM32 的 PA5 是同一只脚，只多一个下划线
        return ("P" + m.group(1) + m.group(2)).upper(), "mbed_pin"
    m = _RENESAS_PIN.match(v)
    if m:
        # BSP_IO_PORT_00_PIN_04 -> P004，就是 RA 手册里的引脚名
        # BSP 端口写两位（00-15），RA 手册与符号库写 P004 / P1004：
        # 端口去掉前导零、脚号保留两位，才和原理图上的引脚名逐字对得上。
        return f"P{int(m.group(1))}{m.group(2)}", "renesas_bsp"
    m = _EFM32_PAIR.match(v)
    if m:
        # EFM32 把一只脚写成「端口, 脚号」两个参数
        return ("P" + m.group(1) + m.group(2)).upper(), "efm32_pair"
    m = _XMC_PAIR.match(v)
    if m:
        # XMC 的端口是数字（0-15），脚号也是数字，手册与符号写 P0.5 这种形态。
        # 不补前导零：P0.5 是 XMC 手册的写法，补成 P0.05 反而对不上。
        return f"P{int(m.group(1))}.{int(m.group(2))}", "xmc_pair"
    m = _SILABS_PIN.match(v)
    if m:
        # SL_GPIO_PORT_A_PIN(5) 与 STM32 的 PA5 是同一只脚（Gecko 的 port A 就是 GPIOA）
        return ("P" + m.group(1) + m.group(2)).upper(), "silabs_sl"
    m = _PIC_SFR.match(v)
    if m and m.group(2).upper() == m.group(3).upper():
        # PIC 的位寻址 SFR：外层 PORT/LAT/TRIS 是寄存器，内层 RA2 才是脚。
        # 内外层端口字母不一致时说明写错了（PORTA 的 SFR 里没有 RB3），不猜。
        # 归一成 RA2 而不是 PA2：PIC 符号脚名就是 RA2，而 PA2 是 STM32 的脚，
        # 两者是不同家族的编号体系，混成一个会让图板对账串台。
        return ("R" + m.group(3) + m.group(4)).upper(), "pic_sfr"
    m = _PIC_BARE.match(v)
    if m:
        return v.upper(), "pic_bare"
    m = _MSP_P.match(v)
    if m:
        # MSP430 固件惯写 P1_0；原理图符号是 P1.0，归一成同一种
        return "P" + m.group(1) + "." + m.group(2), "msp430_p"
    m = _GP_NAME.match(v)
    if m:
        # PIC 固件惯写 GP5（microchip XC8），值就是端口 G 的脚 5
        return v.upper(), "pic_gp"
    m = _IO_NAME.match(v)
    if m:
        return m.group(1), "io_name"
    return None


def _decode(data: bytes) -> tuple[str | None, str]:
    """按 BOM / UTF-8 / GBK 顺序解码；都失败返回 (None, 原因)。"""
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8", "gb18030"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return None, "无法按 utf-8 / gb18030 解码"


def _iter_files(paths: Iterable[str | Path], scan: FirmwareScan,
                dir_members: set[str] | None = None,
                exclude: set[str] | None = None) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        fp = Path(p)
        if not fp.exists():
            scan.problems.append(ScanProblem(str(fp), "FIRMWARE_PATH_MISSING", "固件路径不存在"))
            continue
        if fp.is_dir():
            # 单次遍历按后缀过滤。原来对每个后缀各跑一遍 rglob（9 个后缀
            # 就 9 次全树走查），在临时目录这种大树上能卡到超时；一次走完
            # 再按后缀挑，代价是原来的九分之一。
            # 用 os.walk 而不是 rglob，是为了能在**进入之前**剪掉排除目录：
            # .pio/build 里动辄几千个生成文件，走完再过滤等于白走。
            found: list[Path] = []
            for root, dirnames, filenames in os.walk(fp):
                dirnames[:] = sorted(d for d in dirnames if d not in (exclude or ()))
                for name in sorted(filenames):
                    p2 = Path(root) / name
                    if p2.suffix.lower() in SCAN_SUFFIXES:
                        found.append(p2)
            found.sort()
            if not found:
                scan.problems.append(
                    ScanProblem(
                        str(fp), "FIRMWARE_NO_SOURCE",
                        "目录里没有 " + "/".join(sorted(SCAN_SUFFIXES)) + " 文件",
                    )
                )
            if dir_members is not None:
                dir_members.update(str(p) for p in found)
            out.extend(found)
        else:
            out.append(fp)
    return out


def scan_firmware(paths: Iterable[str | Path], *, from_directory: set[str] | None = None,
                  defines: dict[str, str] | None = None,
                  exclude: Iterable[str] | None = None) -> FirmwareScan:
    """扫固件源码，返回引脚宏与全部诊断信息。

    from_directory：由 _iter_files 填的每个文件是否来自目录扫描。
    目录里有一个空 .c 很常见（未完成的草稿），不能让整目录校验失败；
    显式指定的单文件是空的才是真错（用户就是在指它）。
    defines：--define KEY=VAL 给的已知宏，供 #if 求值。求不出来的分支不算错，
    只把里面的宏标成 conditional，check 时按 warn 报。
    exclude：扫描时要剪掉的目录名（默认见 DEFAULT_EXCLUDE_DIRS）。第三方库和
    构建产物里的 #define 是误报大户，事后过滤不如压根不走进去。
    """
    scan = FirmwareScan()
    from_dir = from_directory if from_directory is not None else set()
    skip = set(DEFAULT_EXCLUDE_DIRS) | {str(e) for e in (exclude or ()) if str(e).strip()}
    for f in _iter_files(paths, scan, dir_members=from_dir, exclude=skip):
        try:
            data = f.read_bytes()
        except OSError as exc:
            scan.problems.append(ScanProblem(str(f), "FIRMWARE_UNREADABLE", f"读不到：{exc}"))
            continue
        if not data.strip():
            if str(f) in from_dir:
                scan.notes.append(f"{f}：空文件，目录扫描时跳过（不影响其它文件）")
            else:
                scan.problems.append(ScanProblem(str(f), "FIRMWARE_EMPTY", "文件是空的"))
            continue
        if b"\x00" in data:
            scan.problems.append(
                ScanProblem(str(f), "FIRMWARE_BINARY", "看起来是二进制文件（含 NUL 字节）")
            )
            continue
        text, enc = _decode(data)
        if text is None:
            scan.problems.append(ScanProblem(str(f), "FIRMWARE_ENCODING", enc))
            continue
        scan.files.append(str(f))
        if f.suffix.lower() in DTS_SUFFIXES:
            _scan_dts_text(text, str(f), scan)
        else:
            _scan_text(text, str(f), scan, defines)
    _skip_unresolved_port_pairs(scan)
    _pair_stm32_hal(scan)
    if scan.skipped_defines > scan.unparsed_noted:
        scan.notes.append(
            f"另有 {scan.skipped_defines - scan.unparsed_noted} 条认不出的宏未逐条列出"
            f"（note 上限 {_MAX_UNPARSED_NOTES} 条），明细在 JSON 报告的 unparsed 字段"
        )
    return scan


# 端口写法不止 STM32 的 GPIOA：TI SimpleLink / MSP432 / CC13xx 写 gpioPortA，
# 只认 GPIO[A-K] 会让这类工程的两半永远配不上（_PIN 那半能认，端口那半落空）。
_HAL_PORT_VALUE = re.compile(r"^(?:GPIO|gpioPort)([A-K])$", re.IGNORECASE)
# NXP i.MX RT / LPC 的端口是数字实例（GPIO1 / GPIO2），不是字母口。
# 这类工程的两半与字母端口的原理图脚名对不上，配不了，但也不能把 GPIO1 当引脚 1 收下——
# 那会报一条"引脚 1 被两个网络占用"的假冲突，比漏收更伤人。
_HAL_PORT_INSTANCE = re.compile(r"^GPIO(\d{1,2})$", re.IGNORECASE)
# 端口那一半是个别名（CYBSP_LED_PORT / BSP_LED_PORT / BOARD_LED_PORT）：定义在别的文件里，
# 本工具不做跨文件宏展开，推不出它是哪个口。同 BASE 的脚号半边跟着撤，
# 否则那个裸数字会被当独立引脚，报"应写 PA5、固件写的是 5"——照着改反而编不过。
_PORT_ALIAS = re.compile(r"^[A-Za-z_]\w*$")


# 下划线式 GPIO_PIN_5 与驼峰式 GPIO_Pin_5 都要认：STM32 老 SPL 与沁恒
# CH32 的官方例程都写 GPIO_Pin_5，只认下划线会让整类工程一个脚都配不上。
# 三种前缀都要认：HAL 的 GPIO_PIN_5、SPL/沁恒的 GPIO_Pin_5、LL 库的 LL_GPIO_PIN_5。
# 最后一种是 STM32 LL 库的写法，低功耗项目常用，只认前两种会让这类工程全落空。
_HAL_PIN_VALUE = re.compile(r"^(?:LL_)?GPIO_Pin_(\d{1,3})$", re.IGNORECASE)


# 宏名后缀 → 这一半是端口还是脚号。两套写法都得认：
#   HAL 手写版      LED_PORT GPIOA      + LED_PIN GPIO_PIN_5
#   CubeMX 生成版   LED_GPIO_Port GPIOA + LED_Pin GPIO_PIN_5
# CubeMX 的 main.h 是工具生成的，改不了，只认下划线全大写会让整类工程一个脚都配不上。
# 顺序有讲究：长的先试，否则 _GPIO_Port 会被 _Port 抢先切成 base="LED_GPIO"。
_HAL_HALF_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("_GPIO_Port", "port"),
    ("_GPIO", "port"),   # NXP MCUXpresso：BOARD_X_GPIO GPIO1 + BOARD_X_PIN 4U
    ("_PORT", "port"),
    ("_Port", "port"),
    ("_PIN", "pin"),
    ("_Pin", "pin"),
)


def _hal_half(macro: str) -> tuple[str, str] | None:
    """宏名以哪一半后缀结尾，返回 (后缀, "port"|"pin")；都不是返回 None。"""
    for suffix, side in _HAL_HALF_SUFFIXES:
        if macro.endswith(suffix):
            return suffix, side
    return None


def _port_half_unresolved(raw: str) -> bool:
    """端口那一半是不是"本工具推不出端口名"。

    两类：数字实例（GPIO1，NXP i.MX RT / LPC）与别名（CYBSP_LED_PORT，
    ModusToolbox 与各家 BSP 的板级宏）。

    三条排除，都是"看着像别名、其实另有归宿"：
    - 字母口 `GPIOA` / `gpioPortA`：正常配对，不是别名。
    - AVR 裸端口 `PORTB` / `PIND`：整只 8 位口，有自己那句说明，别抢。
    - 能当归一的值（`GPIO_NUM_3`）：那是脚号 3，不是端口——
      名字碰巧以 `_GPIO` 结尾（`APP_EN_AS_GPIO`）不能当端口半边看。
    """
    if _HAL_PORT_INSTANCE.match(raw):
        return True
    if _HAL_PORT_VALUE.match(raw) or _AVR_PORT_ONLY.match(raw):
        return False
    if not _PORT_ALIAS.match(raw):
        return False
    return normalize_pin_value(raw) is None


def _port_half_reason(raw: str) -> str:
    """给整对撤下写一句人话，说清是哪一类认不出。"""
    if _HAL_PORT_INSTANCE.match(raw):
        return (f"端口是数字实例（{raw}），本工具没有该家族的脚名规则，未当引脚扫描")
    return (f"端口是别名（{raw}），定义不在本文件里，"
            "本工具不做跨文件宏展开，未当引脚扫描")


def _skip_unresolved_port_pairs(scan: FirmwareScan) -> None:
    """端口那一半认不出时，同 BASE 的脚号半边也一起撤下。

    两种现场，毛病同源——**半边能认、半边认不出，认出的那半单独去比原理图必假红**：

    1. 端口是数字实例（NXP i.MX RT / LPC）：`BOARD_X_GPIO GPIO1` + `BOARD_X_PIN 4U`。
       原理图脚名是 `GPIO_AD_B0_04` / `PIO1_4`，规则表里没有这个家族。
       `GPIO1` 还会被 `_GPIO_SHORT` 收成引脚 1，`check` 报「引脚 1 被两个网络占用」。
    2. 端口是别名（ModusToolbox / 各家 BSP）：`BOARD_X_PORT CYBSP_LED_PORT` + `BOARD_X_PIN 5`。
       `CYBSP_LED_PORT` 的定义在别的文件里，本工具不做跨文件宏展开，认不出它是 GPIOA。
       于是 `5` 被当独立引脚，`check` 报「应写 PA5，固件写的是 5」——照着改反而编不过。

    两种都整对撤下，每个 BASE 留一条说明写清是哪种。撤整对而不是撤半边：
    留下 `5` 照样是「引脚 5」，假冲突只是换个编号。
    """
    # (文件, base) → (端口原值, 位置, 索引)
    ports: dict[tuple[str, str], tuple[str, str, int]] = {}
    for idx, pin in enumerate(scan.pins):
        half = _hal_half(pin.macro)
        if half is None or half[1] != "port":
            continue
        base = pin.macro[: -len(half[0])]
        raw = pin.raw_value.strip().rstrip(",;")
        if base and _port_half_unresolved(raw):
            ports[(pin.file, base)] = (raw, "pins", idx)
    for idx, (filename, _lineno, macro, value) in enumerate(scan.unparsed):
        half = _hal_half(macro)
        if half is None or half[1] != "port":
            continue
        base = macro[: -len(half[0])]
        raw = value.strip().rstrip(",;")
        if base and _port_half_unresolved(raw):
            ports.setdefault((filename, base), (raw, "unparsed", idx))
    if not ports:
        return

    drop_unparsed: set[int] = set()
    drop_pins: set[int] = set()
    notes: list[str] = []
    for (filename, base), (raw, src, pidx) in ports.items():
        (drop_pins if src == "pins" else drop_unparsed).add(pidx)
        line_no = scan.pins[pidx].line if src == "pins" else scan.unparsed[pidx][1]
        for idx, pin in enumerate(scan.pins):
            half = _hal_half(pin.macro)
            if half is None or half[1] != "pin" or pin.file != filename:
                continue
            if pin.macro[: -len(half[0])] != base:
                continue
            drop_pins.add(idx)
            line_no = min(line_no, pin.line)
        for idx, (ufile, uline, umacro, _v) in enumerate(scan.unparsed):
            half = _hal_half(umacro)
            if half is None or half[1] != "pin" or ufile != filename:
                continue
            if umacro[: -len(half[0])] != base:
                continue
            drop_unparsed.add(idx)
            line_no = min(line_no, uline)
        notes.append(f"{filename}:{line_no} {base} {_port_half_reason(raw)}")

    if drop_pins:
        scan.pins = [p for i, p in enumerate(scan.pins) if i not in drop_pins]
    if drop_unparsed:
        stale = {
            f"{scan.unparsed[i][0]}:{scan.unparsed[i][1]} {scan.unparsed[i][2]} "
            for i in drop_unparsed
        }
        scan.notes = [n for n in scan.notes if not any(n.startswith(s) for s in stale)]
        scan.unparsed = [e for i, e in enumerate(scan.unparsed) if i not in drop_unparsed]
    for note in notes:
        scan.skipped_noted += 1
        if scan.skipped_noted <= _MAX_SKIP_NOTES:
            scan.notes.append(note)


def _pair_stm32_hal(scan: FirmwareScan) -> None:
    """两半式配对：<BASE>_PORT GPIOB + <BASE>_PIN GPIO_PIN_5 → PB5。

    覆盖 STM32 HAL / CubeMX / LL，以及 TI SimpleLink 的
    X_PORT gpioPortA + X_PIN 4（脚号那一半是裸数字）。

    两半单独都推不出完整脚号（GPIOA 只是端口，GPIO_PIN_5 不知道是哪个端口），
    只有同一文件里同一 BASE 的两半都齐且形状对才配；配上的从 unparsed 撤下、
    升级成真引脚。不硬配单边：宁可不认，也不把端口猜成脚号。
    """
    # 脚号那一半有两种去处：GPIO_PIN_5 这种认不出整体的落在 unparsed，
    # 裸数字 4 那种被 normalize 当成独立引脚进了 pins。配对要把两边都收进来，
    # 否则 TI 的 X_PIN 4 会同时出现"配不上"和"引脚 4"两条自相矛盾的说法。
    halves: dict[tuple[str, str], dict[str, tuple[str, int, str, str]]] = {}
    for idx, (filename, lineno, macro, value) in enumerate(scan.unparsed):
        half = _hal_half(macro)
        if half is None:
            continue
        suffix, side = half
        base = macro[: -len(suffix)]
        if not base:
            continue
        if side == "port":
            m = _HAL_PORT_VALUE.match(value)
            if m:
                halves.setdefault((filename, base), {})["port"] = (
                    m.group(1), idx, suffix, "unparsed")
        else:
            # GPIO_PIN_5 / GPIO_Pin_5 / LL_GPIO_PIN_5 单独认不出是哪个端口，
            # 全部落在 unparsed 里等这一轮配对
            m = _HAL_PIN_VALUE.match(value)
            if m:
                halves.setdefault((filename, base), {})["pin"] = (
                    m.group(1), idx, suffix, "unparsed")
    for idx, pin in enumerate(scan.pins):
        half = _hal_half(pin.macro)
        if half is None:
            continue
        suffix, side = half
        filename = pin.file
        base = pin.macro[: -len(suffix)]
        if not base or side != "pin":
            continue
        raw = pin.raw_value.strip().rstrip(",;")
        m = _HAL_PIN_VALUE.match(raw)
        num = ""
        if m:
            num = m.group(1)
        else:
            # TI SimpleLink / MSP432 / CC13xx 的脚号那一半是裸数字：
            # X_PORT gpioPortA + X_PIN 4。只认 GPIO_PIN_n 会让这类工程
            # 端口认得出、脚号认不出，两半永远配不上。
            m = _PLAIN_INT.match(raw)
            if not m:
                continue
            num = m.group(1)
            # 与 normalize 同一套八进制口径，别在配对路径上另立一套：
            # X_PIN 010 是 8 号脚，X_PIN 08 连合法常量都不是。
            if len(num) > 1 and num.startswith("0"):
                if _BAD_OCTAL.match(raw):
                    continue
                num = str(int(num, 8))
        slot = halves.setdefault((filename, base), {})
        # 端口那一半没落在 unparsed 里（理论上不会）时，别用 pins 里的覆盖它
        slot.setdefault("pin", (num, idx, suffix, "pins"))

    drop_unparsed: set[int] = set()
    drop_pins: set[int] = set()
    for (filename, base), side in halves.items():
        if "port" not in side or "pin" not in side:
            continue
        port, pidx, _ps, psrc = side["port"]
        num, nidx, _ns, nsrc = side["pin"]
        if psrc == "unparsed":
            drop_unparsed.add(pidx)
        else:
            drop_pins.add(pidx)
        if nsrc == "unparsed":
            drop_unparsed.add(nidx)
        else:
            drop_pins.add(nidx)
        # raw_value 直接抄固件里那两行的原值：CubeMX 写 GPIO_PIN_5、SPL 写
        # GPIO_Pin_5、LL 写 LL_GPIO_PIN_5、TI 写 gpioPortA + 4，
        # 报告里统一成一种会让人认不出自己的代码。
        if psrc == "unparsed":
            port_raw = scan.unparsed[pidx][3]
            line_no = scan.unparsed[pidx][1]
        else:
            port_raw = scan.pins[pidx].raw_value
            line_no = scan.pins[pidx].line
        if nsrc == "unparsed":
            pin_raw = scan.unparsed[nidx][3]
            line_no = min(line_no, scan.unparsed[nidx][1])
        else:
            pin_raw = scan.pins[nidx].raw_value
            line_no = min(line_no, scan.pins[nidx].line)
        scan.pins.append(
            FirmwarePin(
                macro=base,
                raw_value=f"{port_raw} + {pin_raw}",
                pin=("P" + port + num).upper(),
                line=line_no,
                file=filename,
                style="stm32_hal_pair",
            )
        )
    if drop_pins:
        scan.pins = [p for i, p in enumerate(scan.pins) if i not in drop_pins]
    if drop_unparsed:
        # 配上对的宏已经从"认不出"里撤下来了，那条 note 也就成了假话：
        # 用户读报告会看到「LED_PIN 认不出引脚号」而 pins 里明明有 LED。
        # 按 (文件, 行号, 宏名) 前缀把对应 note 摘掉。
        stale = {
            f"{scan.unparsed[i][0]}:{scan.unparsed[i][1]} {scan.unparsed[i][2]} "
            for i in drop_unparsed
        }
        scan.notes = [n for n in scan.notes if not any(n.startswith(s) for s in stale)]
        scan.unparsed = [e for i, e in enumerate(scan.unparsed) if i not in drop_unparsed]


def _eval_cond(kind: str, expr: str, defines: dict[str, str]) -> bool | None:
    """求 #if / #elif 的表达式：True / False / None（认不出）。

    只有两种结果能给：字面量（#if 0 / #if 1）和 --define 给得出值的标识符。
    认不出就返回 None，让调用方把这段代码标成"条件定义、无法判定活动分支"——
    猜一个分支当现状，正是评审实测到的假红（rev1 的定义被当成 rev2 的）。
    """
    text = expr.strip()
    if not text:
        return None
    if kind in ("ifdef", "ifndef"):
        # #ifdef/#ifndef 只看名字在不在，不参与表达式求值。
        # 头文件卫哨 #ifndef APP_PINS_H 是这类最常见的用法：按 #if 求值会
        # 因为 APP_PINS_H 没有值而整份文件落进"求不出"，全表变条件定义。
        name = _IDENT_RE.match(text)
        if not name:
            return None
        # 三态：名字不在表里 = 确定没定义；值是 None = 可能定义（来自求不出的
        # 分支），不能替用户选一边——选错了整段引脚定义就按错的分支算。
        key = name.group(0)
        if key not in defines:
            return kind == "ifndef"
        if defines[key] is None:
            return None
        return kind == "ifdef"

    unknown = False

    def _defined(m: re.Match) -> str:
        nonlocal unknown
        key = m.group(1) or m.group(2)
        if key not in defines:
            return "0"
        if defines[key] is None:
            unknown = True
            return "0"
        return "1"

    text = _DEFINED_CALL.sub(_defined, text)

    def _literal(m: re.Match) -> str:
        body = m.group(1)
        try:
            if body[:2].lower() == "0x":
                return str(int(body, 16))
            if body[:2].lower() == "0b":
                return str(int(body, 2))
            if len(body) > 1 and body[0] == "0":
                return str(int(body, 8))
            return str(int(body, 10))
        except ValueError:
            return body

    text = _INT_LITERAL.sub(_literal, text)
    unknown = False

    def _ident(m: re.Match) -> str:
        nonlocal unknown
        key = m.group(0)
        if key not in defines:
            # 源码里没定义 ≠ 编译时没有：BOARD_REV / FEATURE 这类开关通常由
            # 构建系统 -D 传入，源码里看不见。按 C 语义当 0 判"确定假"，会把
            # rev1 的引脚定义当成不存在（第二十六轮评审实测到的假红）。
            # 所以当"求不出"，交给 --define 显式指定。
            unknown = True
            return "0"
        val = defines[key]
        if val is None:
            unknown = True
            return "0"
        return val

    text = _IDENT_RE.sub(_ident, text)
    if unknown:
        return None
    if len(text) > _MAX_EXPR_LEN or not _EXPR_OK.match(text):
        return None
    # C 的 && || ! 换成 Python 的写法；单个 & | 两边都是整数，语义一致。
    # 不直接把表达式交给 eval：** 与 << 在字符集内，9**9**9 能把进程算死。
    # 改走 AST 白名单：只认整数、比较、逻辑、位运算与四则；除法按 C 向零截断。
    py = text.replace("&&", " and ").replace("||", " or ")
    py = re.sub(r"!(?!=)", " not ", py)
    try:
        return bool(_eval_ast(ast.parse(py.strip(), mode="eval").body))
    except (SyntaxError, ValueError, TypeError, RecursionError):
        return None


def _c_div(a: int, b: int) -> int:
    """C 整数除法：向零截断（Python 的 // 向下取整，-3/2 会得 -2）。"""
    if b == 0:
        raise ValueError("division by zero")
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def _eval_ast(node: ast.AST) -> int:
    """白名单求值 #if 表达式；认不出的节点直接拒绝（抛 ValueError）。"""
    if isinstance(node, ast.Constant):
        if type(node.value) is int:
            return node.value
        raise ValueError("not an integer constant")
    if isinstance(node, ast.UnaryOp):
        value = _eval_ast(node.operand)
        if isinstance(node.op, ast.USub):
            return -value
        if isinstance(node.op, ast.UAdd):
            return +value
        if isinstance(node.op, ast.Invert):
            return ~value
        if isinstance(node.op, ast.Not):
            return int(not value)
        raise ValueError("unsupported unary operator")
    if isinstance(node, ast.BinOp):
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return _c_div(left, right)
        if isinstance(node.op, ast.Mod):
            return left - _c_div(left, right) * right
        if isinstance(node.op, ast.BitAnd):
            return left & right
        if isinstance(node.op, ast.BitOr):
            return left | right
        if isinstance(node.op, ast.BitXor):
            return left ^ right
        if isinstance(node.op, ast.LShift):
            if right < 0 or right > _MAX_SHIFT:
                raise ValueError("shift out of range")
            return left << right
        if isinstance(node.op, ast.RShift):
            if right < 0 or right > _MAX_SHIFT:
                raise ValueError("shift out of range")
            return left >> right
        # 含 **（幂）在内：C 预处理表达式里没有，拒绝，避免大数幂卡死。
        raise ValueError("unsupported operator")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for value in node.values:
                if not _eval_ast(value):
                    return 0
            return 1
        if isinstance(node.op, ast.Or):
            for value in node.values:
                if _eval_ast(value):
                    return 1
            return 0
        raise ValueError("unsupported boolean operator")
    if isinstance(node, ast.Compare):
        left = _eval_ast(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            if not isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                raise ValueError("unsupported comparison")
            right = _eval_ast(comparator)
            if isinstance(op, ast.Eq):
                ok = left == right
            elif isinstance(op, ast.NotEq):
                ok = left != right
            elif isinstance(op, ast.Lt):
                ok = left < right
            elif isinstance(op, ast.LtE):
                ok = left <= right
            elif isinstance(op, ast.Gt):
                ok = left > right
            else:
                ok = left >= right
            if not ok:
                return 0
            left = right
        return 1
    raise ValueError("unsupported expression node")


def _push_cond(stack: list[dict], kind: str, expr: str, defines: dict[str, str]) -> None:
    """按 #if/#ifdef/#ifndef/#elif/#else 改条件栈。

    每层 state 三值：on（确定编译）/ off（确定不编译）/ maybe（求不出来）。
    maybe 会一路往下传：外层求不出，内层再确定也还是"可能"。
    """
    if kind in ("elif", "else"):
        # #elif / #else 改的是当前这一层，不是压新帧——压新帧会让
        # "外层已判定 off" 的判断把整个 else 分支也关掉（第十八轮实测：
        # --define BOARD_REV=2 时 #else 里的定义一条都收不到）。
        if not stack:
            return
        frame = stack[-1]
        if frame["state"] == "on":
            frame["state"] = "off"
            frame["taken"] = True
        elif frame["taken"]:
            # 这一层已经有一支命中过：C 里后面的 #elif/#else 一律不编。
            # 少了这条，#if/#elif/#elif/#else 链会把 #else 也当生效，
            # 同一宏被两条分支各定义一次，报出来的是"这块板接错线"（实测）。
            frame["state"] = "off"
        elif frame["state"] == "maybe" or frame["prev_maybe"]:
            frame["state"] = "maybe"
            frame["prev_maybe"] = True
        else:
            cond = True if kind == "else" else _eval_cond(kind, expr, defines)
            if cond is True:
                frame["state"] = "on"
                frame["taken"] = True
            elif cond is False:
                frame["state"] = "off"
            else:
                frame["state"] = "maybe"
                frame["prev_maybe"] = True
        return
    if not all(f["state"] != "off" for f in stack):
        # 外层已经确定不编译：里面再写 #if 也只是整块跳过
        stack.append({"state": "off", "prev_maybe": False, "taken": False})
        return
    cond = _eval_cond(kind, expr, defines)
    state = "on" if cond is True else "off" if cond is False else "maybe"
    stack.append({"state": state, "prev_maybe": state == "maybe", "taken": state == "on"})


def _split_declarators(text: str) -> list[str]:
    """按顶层逗号切声明子：const int A = 1, B = 2; 切成两段。

    括号/花括号/尖括号里与字符串里的逗号不切——(1,2)、{1,2}、"a,b" 都不是分隔符。
    """
    parts: list[str] = []
    depth = 0
    quote = ""
    cur: list[str] = []
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == "\\":
                continue
            if ch == quote:
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            cur.append(ch)
            continue
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur))
    return [p for p in parts if p.strip()]


def _note_skip(scan: FirmwareScan, filename: str, lineno: int, macro: str, reason: str) -> None:
    """记一条"看到了但没收"的痕。超上限只计数——第三方库里这类行能上千条。"""
    if scan.skipped_noted >= _MAX_SKIP_NOTES:
        scan.skipped_noted += 1
        return
    scan.skipped_noted += 1
    scan.notes.append(f"{filename}:{lineno} {macro} {reason}")


def _scan_text(text: str, filename: str, scan: FirmwareScan,
               defines: dict[str, str] | None = None) -> None:
    known = dict(defines or {})
    in_block = False
    stack: list[dict] = []

    def _active() -> bool:
        return all(f["state"] == "on" for f in stack)

    def _maybe() -> bool:
        return all(f["state"] != "off" for f in stack)

    def _accept(macro: str, value: str, lineno: int, conditional: bool) -> None:
        """一条候选定义（#define 或文件级常量）：过规则、归一、入库。

        #define 与 C 常量走同一条路，是为了让跳过规则、别名去重、条件标记
        只有一份实现——两份实现迟早会分叉成"宏认得出、常量认不出"。
        """
        if _SKIP_NAME_RE.search(macro):
            # 跳过的定义必须留痕：评审实测 DEBUG_LED / TAG_PIN 这类真引脚宏
            # 被前缀规则静默吞掉，报告全绿却什么都没校验。
            _note_skip(scan, filename, lineno, macro, "名字像配置项，未当引脚扫描")
            return
        # *_NET 只在值是字符串字面量时才是"网络名声明"。
        # MOTOR_NET 5 是引脚 5，跳过它同样是假绿。
        if _NET_DECL_SUFFIX.search(macro) and _STRING_LIT.match(value):
            _note_skip(scan, filename, lineno, macro, f"= {value} 是网络名声明，未当引脚扫描")
            return
        got = normalize_pin_value(value)
        if not got:
            # 全部记档：原来只挑引号/数字/P/GPIO/IO 开头的记 note，
            # (1<<3)、D4、BOARD_X 这类静默消失，用户不知道宏被丢了。
            # 超上限只计数不记文本，防止第三方日志库把 notes 刷成几百行。
            scan.skipped_defines += 1
            scan.unparsed.append((filename, lineno, macro, value))
            if scan.unparsed_noted < _MAX_UNPARSED_NOTES:
                scan.unparsed_noted += 1
                v = value.strip()
                if _BAD_OCTAL.match(v):
                    reason = "是非法八进制常量（C 编译器会直接报错）"
                elif _AVR_PORT_ONLY.match(v):
                    reason = "是整只端口（8 只脚）不是单只脚，未当引脚扫描"
                else:
                    reason = "认不出引脚号"
                scan.notes.append(f"{filename}:{lineno} {macro} = {value} {reason}，已跳过")
            return
        pin, style = got
        if not conditional:
            # 确定生效的重定义：C 里后一条覆盖前一条，旧值不是现状。
            # 但**只在同一文件内**覆盖——跨文件的同名宏谁生效取决于 include
            # 顺序，工具看不见。以前按宏名全局去重，z.h 的 4 会把 a.h 的 999
            # 删掉，check 只报一份、结论还是对的，等于假绿。
            scan.pins = [
                p for p in scan.pins if not (p.macro == macro and p.file == filename)
            ]
        else:
            # 同一宏在别的分支也定义过 → 两条都标条件定义，check 按 warn 报
            for p in scan.pins:
                if p.macro == macro and p.file == filename:
                    p.conditional = True
        scan.pins.append(
            FirmwarePin(
                macro=macro,
                raw_value=value,
                pin=pin,
                line=lineno,
                file=filename,
                style=style,
                conditional=conditional,
            )
        )

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line, in_block = strip_comments(raw_line, in_block)
        if not line.strip():
            continue

        # ---- 预处理器：条件分支与 #undef ----
        cond = _COND_RE.match(line)
        if cond:
            kind, expr = cond.group(1), cond.group(2).strip()
            if kind == "endif":
                if stack:
                    stack.pop()
            elif kind == "undef":
                name = expr.split()[0] if expr.split() else ""
                if _active():
                    known.pop(name, None)
                    # #undef 之后的旧定义不再代表现状，别留在宏表里当"现在写着"。
                    # 同样只撤本文件的：别的文件里的定义不受这条 #undef 影响。
                    scan.pins = [
                        p for p in scan.pins if not (p.macro == name and p.file == filename)
                    ]
                elif name and _maybe():
                    # 求不出的分支里的 #undef 不能真删：那条分支可能根本没编进去，
                    # 删了就变成"固件里没有这个宏"的假绿（评审实测 #if 0 里的
                    # #undef 把 LED_CTRL 整条吞掉，报告只剩一条 info、退出码 0）。
                    # 标成"可能已撤下"，引用它的条件按三态处理，引脚留 conditional。
                    #
                    # 但"求不出"与"确定不编译"是两件事：#if 0、#if 1 的 #else、
                    # 外层已 off 的嵌套块里的 #undef 一定没生效，是 no-op。
                    # 这类分支若也标 conditional，真 error 会被降成 warn、
                    # 默认 CI 直接放行（评审实测 #if 0 里的 #undef 把
                    # PIN_NUMBER_MISMATCH error 降成 FIRMWARE_CONDITIONAL_DEFINE warn，rc 0）。
                    known[name] = None
                    for p in scan.pins:
                        if p.macro == name:
                            p.conditional = True
            else:
                _push_cond(stack, kind, expr, known)
            continue

        m = _DEFINE_RE.match(line)
        if m:
            if not _maybe():
                continue  # 确定不编译的分支：#if 0 里的旧定义、#else 的另一半
            macro, value = m.group(1), m.group(2).strip()
            # 记进已知宏表：后面的 #if 才求得出值。值不是数字也照记（#ifdef 只问在不在）
            if not _active():
                # 求不出的分支里的定义不能当"确定已知"：把它写进 known 会让
                # 下游 #ifdef 判成确定生效，另一分支的值被当成错的（评审实测
                # #if UNKNOWN 里的 FEATURE 1 让 #else 的 7 报成 PIN_NUMBER_MISMATCH）。
                if macro not in known:
                    known[macro] = None
            elif value and re.fullmatch(r"\d+[uUlL]{0,3}", value):
                known[macro] = value.rstrip("uUlL")
            else:
                known[macro] = value
            _accept(macro, value, lineno, not _active())
            continue

        empty = _DEFINE_EMPTY_RE.match(line)
        if empty:
            # 空值定义（特性开关 / 头文件卫哨）：不是引脚，但"这个名字存在"
            # 必须记档，否则 #ifdef FEATURE 会把整段分支判成不编译。
            if not _maybe():
                continue
            name = empty.group(1)
            if _active():
                known[name] = ""
            else:
                known.setdefault(name, None)
            continue

        # 8051 的位声明：sbit LED = P1^0;  是 Keil C51 的关键字扩展，
        # 既不是 #define 也没有类型关键字（_C_CONST_DECL 匹配不到），
        # 单独一条路收。国内高校单片机课与 STC/AT89 工程几乎都这么写。
        sbit = _SBIT_DECL.match(line)
        if sbit:
            if _maybe() and not line[:1].isspace():
                _accept(sbit.group(1), sbit.group(2), lineno, not _active())
            continue

        decl = _C_CONST_DECL.match(line)
        if decl:
            if not _maybe():
                continue
            qualified = bool(_C_CONST_QUAL.search(line[: decl.start(1)]))
            nested = bool(line[:1].isspace())
            for part in _split_declarators(decl.group(1)):
                pm = _CONST_PAIR.match(part.strip())
                if not pm:
                    continue  # 只声明不赋初值（extern / 后赋值）：不是静态事实
                name, value = pm.group(1), pm.group(2).strip()
                # 三条收窄，每条都对应一种实测误报：
                # 1) 函数体内的局部常量是循环计数器/临时量，不是板级事实；
                # 2) 名字得像引脚（PIN_LED / ledPin），否则 const int bufferSize = 64
                #    会被报成"引脚 64"——假红比漏收更伤信任；
                # 3) 没有 const/constexpr/static 的普通变量随时会变，不能当契约。
                if nested:
                    if normalize_pin_value(value):
                        _note_skip(scan, filename, lineno, name,
                                   "在函数体内声明，未当引脚扫描（只收文件级常量）")
                    continue
                if not _PINISH_NAME.search(name):
                    # 有 const 说明作者是当常量写的，值得留痕；没有 const 的
                    # 普通变量连提都不提，否则 int i = 0 会刷满 notes。
                    if qualified and normalize_pin_value(value):
                        _note_skip(scan, filename, lineno, name, "常量名不像引脚，未当引脚扫描")
                    continue
                _accept(name, value, lineno, not _active())
            continue


def _scan_dts_text(text: str, filename: str, scan: FirmwareScan) -> None:
    """扫设备树（Zephyr overlay / Linux dts）里的引脚声明。

    形态是 `cs-gpios = <&gpio0 13 GPIO_ACTIVE_HIGH>;`——phandle 指控制器，
    后面第一个数字是引脚号。C 的 #define 解析器完全看不懂，硬塞进去只会
    把它当认不出的宏刷 note。

    只认"性质名里含 gpio"的赋值：dts 里 <...> 遍地都是（中断、时钟、DMA），
    一律当引脚会把整棵树误读成引脚表。

    引脚号归一按控制器名字猜：gpio0/gpio1 → 裸编号 13；gpioa/gpiob → PA5。
    猜不出控制器形态就记 note 不猜——宁可少认，不把时钟号当引脚。
    """
    # 逐行处理，但要能跟上节点块：节点标签用来给宏名补上下文（led_ctrl: led_0）。
    node_stack: list[tuple[str, str]] = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.split("//", 1)[0]
        if not line.strip() or line.lstrip().startswith(("/*", "*", "*/")):
            continue
        open_m = _DTS_NODE_OPEN.match(line)
        if open_m:
            label, name = open_m.group(1), open_m.group(2)
            node_stack.append((label or "", name))
            continue
        ref_m = _DTS_REF_OPEN.match(line)
        if ref_m:
            # &spi1 { ... }：引用既有节点，没有标签，用节点名当上下文
            node_stack.append(("", ref_m.group(1)))
            continue
        if line.strip().startswith("}"):
            if node_stack:
                node_stack.pop()
            continue
        m = _DTS_PROP.match(line)
        if not m:
            continue
        label, prop, value = m.group(1), m.group(2), m.group(3)
        if "gpio" not in prop.lower():
            continue
        for ctrl, num in _DTS_PHANDLE.findall(value):
            pin = _dts_pin_of(ctrl, num)
            if pin is None:
                scan.skipped_defines += 1
                if scan.unparsed_noted < _MAX_UNPARSED_NOTES:
                    scan.unparsed_noted += 1
                    scan.notes.append(
                        f"{filename}:{lineno} {prop} 的控制器 &{ctrl} 认不出端口形态，"
                        f"引脚 {num} 已跳过"
                    )
                continue
            # 宏名取节点标签（没有标签用节点名）；性质标签只有在自己写了 label
            # 时才顶用。通用性质名 gpios 不再叠一遍，避免 DTS_LED_GPIOS_GPIOS。
            node_label = node_stack[-1][0] if node_stack else ""
            node_name = node_stack[-1][1] if node_stack else ""
            base = label or node_label or node_name or prop
            macro = "DTS_" + _dts_ident(base)
            if prop.lower() not in ("gpios", "gpio") or not (node_label or node_name):
                # 同一节点里多个 gpio 性质（cs-gpios + dc-gpios）不能撞名：
                # 撞了后面 _macro_target 会把它当别名，两次声明变一条。
                macro += "_" + _dts_ident(prop)
            seen = {p.macro for p in scan.pins}
            if macro in seen:
                # 两个节点同名性质都叫 gpios：加行号区分，不让它们并成一条。
                macro += f"_L{lineno}"
            scan.pins.append(
                FirmwarePin(
                    macro=macro,
                    raw_value="&{} {}".format(ctrl, num),
                    pin=pin,
                    line=lineno,
                    file=filename,
                    style="dts_gpio",
                )
            )


def _dts_ident(raw: str) -> str:
    """dts 名字 → 宏名片段（大写，非字母数字压成下划线）。"""
    return re.sub(r"[^0-9A-Za-z]+", "_", raw).strip("_").upper()


def _dts_pin_of(ctrl: str, num: str) -> str | None:
    """控制器名 + 引脚号 → 固件写法；认不出控制器形态返回 None。"""
    port = _DTS_GPIO_PORT.match(ctrl)
    if port:
        # gpioa/gpiob：STM32 风格，固件写 PA5
        return ("P" + port.group(1) + num).upper()
    if _DTS_GPIO_NUM.match(ctrl):
        # gpio0/gpio1：Zephyr/ESP32 风格，固件写裸编号
        return num
    return None


def parse_firmware(paths: Iterable[str | Path]) -> list[FirmwarePin]:
    """兼容旧签名：只要引脚宏，诊断信息丢弃。需要诊断请用 scan_firmware。"""
    return scan_firmware(paths).pins


# ---------------------------------------------------------------- 校验


# nRF 脚名的补位形态。原理图符号常写 P0.4，固件常写 P0.04 或
# NRF_GPIO_PIN_MAP(0, 4)，比较前统一补齐，否则同一只脚被判成漂移。
_NRF_SHAPE = re.compile(r"^P(\d)\.(\d{1,3})$")


def _norm(v: str) -> str:
    s = v.strip().upper()
    m = _NRF_SHAPE.match(s)
    if m:
        return f"P{m.group(1)}.{int(m.group(2)):02d}"
    return s


def _desig_of(macro: str, desigs: list[str], prefix: str) -> str | None:
    """宏名里显式带了位号（BOARD_U1_xxx）就返回它，用于多主控时定位归属。"""
    body = macro[len(prefix):] if prefix and macro.startswith(prefix) else macro
    for d in sorted(desigs, key=len, reverse=True):
        if body.startswith(d + "_"):
            return d
    return None


def conflict_source(code: str) -> str:
    """按冲突码归类来源：pcb / contract / firmware。

    「固件侧没核对」的呈现（终端 / markdown / HTML）要把剩下的冲突说明白是
    哪一类：图板对账（PCB_ 前缀，靠 PCB 快照算，与固件无关）、契约规则
    （CONTRACT_ 前缀，契约生成阶段判出来的）；其余码都得有固件宏参与才会
    产生，空宏场景里不会出现。
    """
    if code.startswith("PCB_"):
        return "pcb"
    if code.startswith("CONTRACT_"):
        return "contract"
    return "firmware"

def contract_issue_conflicts(contract: Contract, *, include_warnings: bool = False) -> list[Conflict]:
    """把契约生成阶段的 error 搬进 check 结果。

    gen 报 NO_CONTROLLER 时 check 依然全绿，是评审实测到的最严重失真：
    工具自己都说"没有主控"，check 却说"没问题"。

    默认只搬 error。契约里的 warn（如 DANGLING_SIGNAL：网络只接了主控脚）
    是原理图本身的隐患，不是"固件与原理图对不上"，默认搬进来会让一个
    正常工程因为一根没接外设的线永远报黄。要全量看用 --strict。
    """
    out: list[Conflict] = []
    wanted = ("error", "warn") if include_warnings else ("error",)
    for issue in contract.issues:
        if issue.severity not in wanted:
            continue
        out.append(
            Conflict(
                code="CONTRACT_" + issue.code,
                severity=issue.severity,
                macro="",
                firmware_pin=None,
                schematic_pin=issue.subject if issue.subject != "-" else None,
                net=None,
                message=issue.message,
                fix=issue.fix,
                file="",
                line=0,
            )
        )
    return out


def check(
    contract: Contract,
    firmware_pins: list[FirmwarePin],
    *,
    prefix: str = DEFAULT_PREFIX,
    include_contract_issues: bool = True,
    strict: bool = False,
    firmware_read: bool = True,
) -> list[Conflict]:
    doc = contract.to_dict()
    # 宏解析要建索引、还要按宏名缓存；一次 check 只建一个，传给所有调用点
    resolver = _MacroResolver(doc, prefix)
    conflicts: list[Conflict] = []
    if include_contract_issues:
        conflicts.extend(contract_issue_conflicts(contract, include_warnings=strict))

    # 原理图侧索引
    sch_by_fw: dict[str, list[tuple[str, str, str | None, bool, str]]] = {}
    sch_by_net: dict[str, list[tuple[str, str, str | None]]] = {}
    locked_nets: set[str] = set()
    signal_nets: list[tuple[str, str, list[tuple[str, str]]]] = []
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            rec = (ctrl["designator"], pin["number"], pin["net"], pin["assignable"] or pin["spare"], pin["role"])
            if pin["firmwarePin"]:
                sch_by_fw.setdefault(_norm(pin["firmwarePin"]), []).append(rec)
            if pin["net"]:
                sch_by_net.setdefault(_norm(pin["net"]), []).append(
                    (ctrl["designator"], pin["number"], pin["net"])
                )
    # 每条信号挂了几只**不同**主控：区分"单主控回环"与"多主控抢线"。
    # 以前数的是主控脚数：U1 的 IO4/IO5 短接在 LOOP 上会被数成 2，
    # check 对指向 LOOP 的宏误报 NET_SHARED_BY_CONTROLLERS（error），
    # 和契约侧 SAME_CONTROLLER_LOOPBACK（warn）自相矛盾，还把 CI 卡红。
    ctrl_count_of_net: dict[str, int] = {}
    for sig in doc["signals"]:
        ctrl_count_of_net[_norm(sig["net"])] = len({c["designator"] for c in sig["controllers"]})

    pin_lookup: dict[tuple[str, str], dict] = {}
    # 焊盘号 -> (位号, 脚名, 固件编号)：识别"把模块焊盘号当 IO 号写进固件"
    # 焊盘号 -> (位号, 脚名, 固件编号, 网络)：第 4 位用于确认"这只焊盘确实属于
    # 宏名指向的那条网络"，避免把别的脚的焊盘号误当成本网络的脚名提示。
    pad_index: dict[str, tuple[str, str, str, str | None]] = {}
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            pin_lookup[(ctrl["designator"], pin["number"])] = pin
            if pin["firmwarePin"]:
                pad_index.setdefault(
                    _norm(pin["number"]),
                    (ctrl["designator"], pin["name"], pin["firmwarePin"], pin["net"]),
                )

    for sig in doc["signals"]:
        if not sig["controllers"]:
            continue
        all_locked = True
        for c in sig["controllers"]:
            pin = pin_lookup.get((c["designator"], c["pin"]))
            if pin is None or pin["assignable"] or pin["spare"]:
                all_locked = False
                break
        if all_locked:
            locked_nets.add(_norm(sig["net"]))
        signal_nets.append(
            (sig["net"], sig["direction"], [(c["designator"], c["pin"]) for c in sig["controllers"]])
        )

    # ---- 0) 同名宏散在多个文件里：告诉用户到底有几份定义 ----
    # 每一份都会照常逐宏核对（不再按宏名全局去重），但"同一个名字在五个文件里
    # 各写一个值"这件事本身要露出来：include 顺序决定谁生效，工具看不见顺序，
    # 用户得自己确认。这里只提示，不拦——多板/多配置工程里同名宏是常见写法。
    _by_macro_files: dict[str, list[FirmwarePin]] = {}
    for fp in firmware_pins:
        _by_macro_files.setdefault(fp.macro, []).append(fp)
    for macro, defs in sorted(_by_macro_files.items()):
        files = sorted({d.file for d in defs})
        if len(files) < 2:
            continue
        detail = "；".join(
            "{}:{}={}".format(d.file, d.line, d.pin) for d in sorted(defs, key=lambda x: (x.file, x.line))
        )
        conflicts.append(
            Conflict(
                code="DUPLICATE_MACRO_ACROSS_FILES",
                severity="warn",
                macro=macro,
                firmware_pin=defs[0].pin,
                schematic_pin=None,
                net=None,
                message="宏 {} 在 {} 个文件里各定义了一次（{}）；哪个生效取决于 include 顺序".format(
                    macro, len(files), detail),
                fix="确认只有一个真值：把其余的删掉或改名；多板工程请把各自的引脚宏放到不同前缀下",
                file=defs[0].file,
                line=defs[0].line,
            )
        )

    # ---- 1) 同一只脚被多个宏占用：只有网络意图不同才算错 ----
    by_pin: dict[str, list[FirmwarePin]] = {}
    for fp in firmware_pins:
        by_pin.setdefault(_norm(fp.pin), []).append(fp)

    for pin, users in by_pin.items():
        if len(users) < 2:
            continue
        intents: dict[str, list[FirmwarePin]] = {}
        for u in users:
            net, _d = _macro_target(u.macro, doc, prefix, resolver=resolver)
            if net:
                intents.setdefault(_norm(net), []).append(u)
        if len(intents) < 2:
            continue  # 全是对同一网络的别名写法，正常
        pairs = ", ".join(
            "{}(→{})".format(u.macro, (_macro_target(u.macro, doc, prefix, resolver=resolver)[0]) or "?")
            for u in users
            if _macro_target(u.macro, doc, prefix, resolver=resolver)[0]
        )
        for u in users:
            conflicts.append(
                Conflict(
                    code="FIRMWARE_PIN_DUPLICATE",
                    severity="error",
                    macro=u.macro,
                    firmware_pin=u.pin,
                    schematic_pin=None,
                    net=_macro_target(u.macro, doc, prefix, resolver=resolver)[0],
                    message="固件引脚 {} 被指向不同网络的多个宏占用：{}".format(u.pin, pairs),
                    fix="一只脚只能承载一个网络；删掉多余的宏或改成别的脚",
                    file=u.file,
                    line=u.line,
                )
            )

    # 被某个宏"认领"的网络集合。宏名对不上网络时的降级判定要用它：
    # 固件这只脚明明挂在某个网络上，却没有任何宏指向那个网络，就是漏了。
    covered_nets: set[str] = set()
    for fp in firmware_pins:
        if fp.style == "dts_gpio":
            # 设备树没有"宏名=网络名"的约定，宏名是节点标签。它指向的脚挂在
            # 哪条网络，就算那条网络被认领了——否则每条 dts 引脚都会掉进
            # MACRO_MISSING_FOR_NET 的 error 里，一片红。
            recs = sch_by_fw.get(_norm(fp.pin), [])
            if recs and recs[0][2]:
                covered_nets.add(_norm(recs[0][2]))
            continue
        _net, _d = _macro_target(fp.macro, doc, prefix, resolver=resolver)
        if _net:
            covered_nets.add(_norm(_net))

    # ---- 2) 逐宏核对 ----
    for fp in firmware_pins:
        guess_net, hint_desig, guessed = _macro_target_ex(fp.macro, doc, prefix, resolver=resolver)
        # 宏名前缀歧义：宏名没认领到网络，但前缀命中一组网络（LED 同时命中
        # LED_CTRL + LED_STATUS）。此时用固件脚号在原理图里实际挂的网络消歧；
        # 脚号不在这组里就取第一条继续核对，让逐宏比较按真实脚号报
        # PIN_NUMBER_MISMATCH。宏名完全对不上网络（LED_X）hits 为空，保持
        # None 走降级判定，不当成漂移误报。
        if not guess_net:
            bare = _bare_macro_name(fp.macro, doc, prefix)
            hits = resolver.prefix_hits(bare)
            if hits:
                guess_net = next(
                    (n for n in hits
                     if any(_norm(rec[1]) == _norm(fp.pin)
                            for rec in sch_by_net.get(_norm(n), []))),
                    hits[0],
                )
                guessed = True
        sch_entries = sch_by_fw.get(_norm(fp.pin), [])
        entry = next((e for e in sch_entries if not _is_alias(fp)), sch_entries[0] if sch_entries else None)

        if fp.style == "dts_gpio":
            # 设备树只声明"哪个控制器第几脚"，没有网络名可比。硬套宏名匹配
            # 会把每条声明都报成"宏名指向的网络不存在"。所以只做脚位校验：
            # 脚在不在原理图、角色是不是可分配。
            if entry is None:
                conflicts.append(Conflict(
                    code="PIN_NOT_IN_SCHEMATIC", severity="warn", macro=fp.macro,
                    firmware_pin=fp.pin, schematic_pin=None, net=None,
                    message="{}={}（设备树），原理图里没有这个固件引脚号".format(fp.macro, fp.pin),
                    fix="核对控制器与引脚号；若属于未识别主控，检查 pin-rules 规则表",
                    file=fp.file, line=fp.line,
                ))
            elif entry[4] == "spare":
                conflicts.append(Conflict(
                    code="FIRMWARE_PIN_ON_SPARE", severity="warn", macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin="{}.{}".format(entry[0], entry[1]), net=entry[2],
                    message="{}={}（设备树）指向空闲脚 {}.{}".format(
                        fp.macro, fp.pin, entry[0], entry[1]),
                    fix="确认是有意借用空闲脚就保留；否则改到原理图上接了这根线的脚",
                    file=fp.file, line=fp.line,
                ))
            elif not entry[3]:
                conflicts.append(Conflict(
                    code="FIRMWARE_PIN_ON_RESERVED", severity="warn", macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin="{}.{}".format(entry[0], entry[1]), net=entry[2],
                    message="{0}={1}（设备树）指向原理图的 {2}.{3}（{4}），该脚角色是 {5}".format(
                        fp.macro, fp.pin, entry[0], entry[1], entry[2] or "未接网络", entry[4]),
                    fix="若这是想复用固定功能脚，明写注释说明；否则换到可分配脚",
                    file=fp.file, line=fp.line,
                ))
            continue

        # gen 生成的 _SPARE_ / _LOCKED_ 宏是"文档性"定义，不是接线声明
        gen_kind = _generated_macro_kind(fp.macro, doc, prefix)
        if gen_kind in ("locked", "meta"):
            continue
        if gen_kind == "spare":
            if entry is None:
                conflicts.append(Conflict(
                    code="PIN_NOT_IN_SCHEMATIC", severity="warn", macro=fp.macro,
                    firmware_pin=fp.pin, schematic_pin=None, net=None,
                    message="{}={}，原理图里没有这个固件引脚号".format(fp.macro, fp.pin),
                    fix="确认这不是遗留定义；若属于未识别主控，检查 pin-rules 规则表",
                    file=fp.file, line=fp.line,
                ))
            elif entry[4] != "spare":
                conflicts.append(Conflict(
                    code="PIN_SPARE_STALE", severity="warn", macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin="{}.{}".format(entry[0], entry[1]), net=entry[2],
                    message="{0}={1} 被当成空闲脚，但原理图上 {2}.{3} 现在接的是网络 {4}（角色 {5}）——头文件是旧的".format(
                        fp.macro, fp.pin, entry[0], entry[1], entry[2] or "未接", entry[4]),
                    fix="重新跑 pincontract gen 生成头文件；改板后手改头文件会漏掉新接的线",
                    file=fp.file, line=fp.line,
                ))
            continue

        if guess_net:
            recs = sch_by_net.get(_norm(guess_net), [])
            # 宏名带位号时优先用该位号的那只脚；多主控共用同名网络时不能串控
            rec = None
            if hint_desig:
                rec = next((r for r in recs if r[0] == hint_desig), None)
            if rec is None:
                rec = recs[0] if recs else None
            if rec:
                d, num, net = rec
                if ctrl_count_of_net.get(_norm(guess_net), 0) > 1:
                    owners = [
                        "{}.{}".format(c["designator"], c["pin"])
                        for s in doc["signals"] if _norm(s["net"]) == _norm(guess_net)
                        for c in s["controllers"]
                    ]
                    conflicts.append(
                        Conflict(
                            code="NET_SHARED_BY_CONTROLLERS",
                            severity="error",
                            macro=fp.macro,
                            firmware_pin=fp.pin,
                            schematic_pin=", ".join(owners),
                            net=guess_net,
                            message="网络 {} 同时挂了 {} 个主控脚（{}），固件不能各自当输出驱动".format(
                                guess_net, len(owners), ", ".join(owners)),
                            fix="先改原理图把这条线拆开，再定固件引脚；两侧都写同一个网络是板上短接",
                            file=fp.file,
                            line=fp.line,
                        )
                    )
                    continue
                target = next((e for e in sch_by_fw.get(_norm(fp.pin), []) if e[0] == d and e[1] == num), None)
                if target and not target[3]:
                    conflicts.append(
                        Conflict(
                            code="FIRMWARE_PIN_ON_RESERVED",
                            severity="error",
                            macro=fp.macro,
                            firmware_pin=fp.pin,
                            schematic_pin="{}.{}".format(d, num),
                            net=net,
                            message="{0}={1}，但原理图上 {2}.{3}（{4}）角色是 {5}，不是可分配脚".format(
                                fp.macro, fp.pin, d, num, net, target[4]),
                            fix="改到可分配脚；若确属有意复用（如把 EN 当普通 IO 拉），在规则表里显式放行",
                            file=fp.file,
                            line=fp.line,
                        )
                    )
                elif target is None:
                    pad = pad_index.get(_norm(fp.pin))
                    # 焊盘号提示只对"确实属于这条网络的脚"成立。反例：case2 里
                    # U1.4 已悬空（net=None），LED 从它挪到 U1.7 后固件还写 4；
                    # 若不看网络就提示"4 是焊盘号应写 IO4"，等于把真漂移指成对的。
                    pad_hit = (
                        pad is not None
                        and pad[0] == d
                        and _norm(pad[2]) != _norm(fp.pin)
                        and bool(pad[3]) and _norm(pad[3]) == _norm(net)
                    )
                    if pad_hit:
                        conflicts.append(
                            Conflict(
                                code="PIN_IS_MODULE_PAD",
                                severity="error",
                                macro=fp.macro,
                                firmware_pin=fp.pin,
                                schematic_pin="{}.{}".format(d, num),
                                net=net,
                                message=(
                                    "{0}={1}，而 {1} 是模块焊盘号不是 IO 号："
                                    "焊盘 {1} 的脚名是 {2}，固件里该写 {3}"
                                ).format(fp.macro, fp.pin, pad[1], pad[2]),
                                fix="把 {} 改成 {}".format(fp.macro, pad[2]),
                                file=fp.file,
                                line=fp.line,
                                expected=pad[2],
                            )
                        )
                    else:
                        expected = _expected_value(pin_lookup, d, num)
                        if guessed and expected is not None:
                            # 宏名只是网络名的前缀（LED -> LED_CTRL），这条映射是
                            # 猜的：同一份固件里 "#define LED 1" 完全可能表示
                            # "LED 开关状态"。仍然报 error（真漂移不能变绿），
                            # 但 expected 留空——fix 只认明确给出的应写值，
                            # 猜出来的值绝不进自动修复。
                            conflicts.append(
                                Conflict(
                                    code="PIN_NUMBER_MISMATCH",
                                    severity="error",
                                    macro=fp.macro,
                                    firmware_pin=fp.pin,
                                    schematic_pin="{}.{}".format(d, num),
                                    net=net,
                                    message="{0} 只有网络名 {1} 的前缀对得上（推测映射），原理图上该网络在 {2}.{3}，若 {0} 确实指这只脚应写 {4}；宏名若另有含义（如开关状态）请改名".format(
                                        fp.macro, net, d, num, expected),
                                    fix="确认 {0} 是引脚宏后改成与网络名完全一致的写法（如 BOARD_{1}_{2}）；推测映射不做自动修复".format(
                                        fp.macro, d, net),
                                    file=fp.file,
                                    line=fp.line,
                                    expected=None,
                                )
                            )
                        elif expected is None:
                            # 规则缺口：知道"这只脚该由固件认领"，但不知道
                            # 该写成什么。宁可报"待补规则"也不猜一个值——
                            # 猜出来的值会进 fix，把对的代码改错。
                            conflicts.append(
                                Conflict(
                                    code="FIRMWARE_PIN_UNRESOLVED",
                                    severity="warn",
                                    macro=fp.macro,
                                    firmware_pin=fp.pin,
                                    schematic_pin="{}.{}".format(d, num),
                                    net=net,
                                    message="{0}={1} 指向网络 {2}，但规则表里没有把 {3}.{4}（脚名 {5}）换算成固件引脚号的规则，无法判断 {1} 对不对".format(
                                        fp.macro, fp.pin, net, d, num,
                                        _pin_name(pin_lookup, d, num)),
                                    fix="在 pin-rules.json 的 familyRules 里补一条覆盖该脚名的 match.pinName 规则；补上之前本条不做自动修复",
                                    file=fp.file,
                                    line=fp.line,
                                    expected=None,
                                )
                            )
                        else:
                            conflicts.append(
                                Conflict(
                                    code="PIN_NUMBER_MISMATCH",
                                    severity="error",
                                    macro=fp.macro,
                                    firmware_pin=fp.pin,
                                    schematic_pin="{}.{}".format(d, num),
                                    net=net,
                                    message="{0} 指向网络 {1}，原理图上该网络挂在 {2}.{3}（脚名 {4}，应写 {5}），固件写的是 {6}".format(
                                        fp.macro, net, d, num, _pin_name(pin_lookup, d, num),
                                        expected, fp.pin),
                                    fix="把 {} 改成 {}".format(fp.macro, expected),
                                    file=fp.file,
                                    line=fp.line,
                                    expected=expected,
                                )
                            )
                continue

            conflicts.append(
                Conflict(
                    code="NET_NOT_IN_SCHEMATIC",
                    severity="error",
                    macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin=None,
                    net=guess_net,
                    message="{} 看起来对应网络 {}，但原理图上没有这个网络".format(fp.macro, guess_net),
                    fix="核对网络名拼写；或在原理图上补这根线",
                    file=fp.file,
                    line=fp.line,
                )
            )
            continue

        # 宏名带着可识别的位号前缀（如 BOARD_U1_XXX），XXX 就应该是网络名
        stripped = _strip_prefix(fp.macro, doc, prefix)
        if stripped is not None:
            conflicts.append(
                Conflict(
                    code="NET_NOT_IN_SCHEMATIC",
                    severity="error",
                    macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin=None,
                    net=stripped,
                    message="{} 的宏名指向网络 {}，原理图里没有这个网络".format(fp.macro, stripped),
                    fix="核对网络名拼写；或在原理图上补这根线",
                    file=fp.file,
                    line=fp.line,
                )
            )
            continue

        # 宏名对不上网络：先看这只脚挂的网络有没有别的宏认领。
        # 一个宏都没有 = 固件漏了这条信号，而它又确实接在主控上，
        # 这是真错，不能像下面那样降成 warn 混过去（评审实测漏报过）。
        if entry and entry[3] and entry[2] and _norm(entry[2]) not in covered_nets:
            d, num, net = entry[0], entry[1], entry[2]
            conflicts.append(
                Conflict(
                    code="MACRO_MISSING_FOR_NET",
                    severity="error",
                    macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin="{}.{}".format(d, num),
                    net=net,
                    message="{0}={1} 指向原理图的 {2}.{3}，该脚接的是网络 {4}，但固件里没有任何宏指向这个网络".format(
                        fp.macro, fp.pin, d, num, net),
                    fix="把宏名改成对应网络的写法（如 {}），或用 pincontract gen 重新生成".format(
                        "BOARD_{}_{}".format(d, net)),
                    file=fp.file,
                    line=fp.line,
                )
            )
            continue

        # 宏对不上任何网络、脚又是空闲的：老版本完全静默（不进 reserved 分支，
        # 也不进网络分支）。给 warn 让"借用空闲脚"变成显式决定而不是看不见的巧合。
        if entry and entry[3] and entry[4] == "spare":
            d, num, net, _ok, role = entry
            conflicts.append(
                Conflict(
                    code="FIRMWARE_PIN_ON_SPARE",
                    severity="warn",
                    macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin="{}.{}".format(d, num),
                    net=net,
                    message="{0}={1} 指向空闲脚 {2}.{3}，宏名与任何网络都对不上".format(
                        fp.macro, fp.pin, d, num),
                    fix="确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名",
                    file=fp.file,
                    line=fp.line,
                )
            )
            continue

        # 宏名对不上网络：看它指向的脚在原理图里是什么角色
        if entry and not entry[3]:
            d, num, net, _ok, role = entry
            conflicts.append(
                Conflict(
                    code="FIRMWARE_PIN_ON_RESERVED",
                    severity="warn",
                    macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin="{}.{}".format(d, num),
                    net=net,
                    message="{0}={1} 指向原理图的 {2}.{3}（{4}），该脚角色是 {5}".format(
                        fp.macro, fp.pin, d, num, net or "未接网络", role),
                    fix="若这是想复用固定功能脚，明写注释说明；否则换到可分配脚",
                    file=fp.file,
                    line=fp.line,
                )
            )
        elif not entry:
            conflicts.append(
                Conflict(
                    code="PIN_NOT_IN_SCHEMATIC",
                    severity="warn",
                    macro=fp.macro,
                    firmware_pin=fp.pin,
                    schematic_pin=None,
                    net=None,
                    message="{}={}，原理图里没有这个固件引脚号".format(fp.macro, fp.pin),
                    fix="确认这不是遗留定义；若属于未识别主控，检查 pin-rules 规则表",
                    file=fp.file,
                    line=fp.line,
                )
            )

    # ---- 3) 原理图有信号但固件没接 ----
    # 这一段的前提是"固件读到了"。一个宏都没扫到时，每一条信号都会命中这里，
    # 于是报告上冒出 4 条「固件里没有对应宏」——可这时候根本没人看过固件。
    # 那是"没查"被写成了结论，比不报更误导，所以整段跳过。
    # 跳过之后终端 / JSON / markdown / HTML 四种呈现自然是同一个 0 条，
    # 不需要每个渲染器各自决定要不要藏（评审就是这么抓到各说各话的）。
    for net, _direction, pins in (signal_nets if firmware_read else []):
        key = _norm(net)
        if key in covered_nets or key in locked_nets:
            continue
        conflicts.append(
            Conflict(
                code="SIGNAL_MISSING_IN_FIRMWARE",
                severity="info",
                macro="",
                firmware_pin=None,
                schematic_pin=", ".join("{}.{}".format(d, p) for d, p in pins),
                net=net,
                message="原理图信号 {} 已接主控，固件里没有对应宏".format(net),
                fix="用 pincontract gen 生成该宏，或在固件里补上",
                file="",
                line=0,
            )
        )
    # 条件编译分支里的宏：工具不知道哪条生效，就不能把另一条的值说成错的。
    # error 降成 warn，码换成"条件定义、无法判定"，fix 也不给（别自动改）。
    cond_macros = {fp.macro for fp in firmware_pins if fp.conditional}
    if cond_macros:
        for c in conflicts:
            if c.severity == "error" and c.macro in cond_macros:
                c.code = "FIRMWARE_CONDITIONAL_DEFINE"
                c.severity = "warn"
                c.message = "宏在条件编译分支里定义，无法判定活动分支：" + c.message \
                    + "（用 --define KEY=VAL 指定活动分支后再判）"
                c.fix = "用 --define 指定板卡版本等条件，或把分支里的定义拆到独立头文件"
                c.expected = None
    return conflicts


def _pin_name(pin_lookup: dict[tuple[str, str], dict], designator: str, number: str) -> str:
    pin = pin_lookup.get((designator, number))
    return pin["name"] if pin else "?"


def _expected_value(
    pin_lookup: dict[tuple[str, str], dict], designator: str, number: str
) -> str | None:
    """固件里"应该写成什么"：只认规则给出的固件引脚名。

    ESP32 上物理脚号与固件编号恰好都是 4，所以早期拿脚号兜底没暴露问题；
    STM32 的 PA5 在物理脚号 2 上，拿 2 去改固件就把人代码改坏了。

    规则缺口（firmwarePin 为空）时返回 None，**绝不退回物理脚号**：
    瑞萨 RA 的 BSP_IO_PORT_10_PIN_04 归一成 P1004，规则只覆盖两位端口时
    firmwarePin 为空，退回脚号 1 会把正确代码改成 BOARD_U1_LED 1 并复验
    仍报错——用户代码被改坏，还看不出是谁干的（第二十六轮评审实测）。
    """
    pin = pin_lookup.get((designator, number))
    if pin and pin.get("firmwarePin"):
        return str(pin["firmwarePin"])
    return None


def _desig_tokens(doc: dict[str, Any]) -> list[str]:
    return sorted(
        (re.sub(r"[^0-9A-Za-z]+", "_", c["designator"]).strip("_").upper() for c in doc["controllers"]),
        key=len,
        reverse=True,
    )


def _generated_macro_kind(macro: str, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX) -> str | None:
    """认出 gen 自己生成的"非接线"宏，返回 'spare' / 'locked' / 'meta'。

    gen 会输出三类不是接线声明的宏：
    - SPARE_<脚名>：空闲脚，值恰好是个数字，最容易被误当接线；
    - LOCKED_<脚名>：锁定脚，只是说明"别驱动"；
    - <位号>_PART / <位号>_PIN_COUNT：元信息，值也是数字（如 PIN_COUNT 31u）。
    """
    body = macro[len(prefix):] if prefix and macro.startswith(prefix) else macro
    for d in _desig_tokens(doc):
        head = d + "_"
        if not body.startswith(head):
            continue
        rest = body[len(head):]
        if rest.startswith("SPARE_"):
            return "spare"
        if rest.startswith("LOCKED_"):
            return "locked"
        if rest in ("PART", "PIN_COUNT"):
            return "meta"
    return None


def _strip_prefix(macro: str, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX) -> str | None:
    """剥掉前缀与位号，返回剩下的"应该是网络名"的部分。"""
    body = macro[len(prefix):] if prefix and macro.startswith(prefix) else macro
    for d in _desig_tokens(doc):
        head = d + "_"
        if body.startswith(head):
            rest = body[len(head):]
            if rest and not rest.startswith("LOCKED") and not rest.startswith("PART") and rest != "PIN_COUNT":
                return rest
    return None


def _is_alias(fp: FirmwarePin) -> bool:
    return bool(_ALIAS_SUFFIX.search(fp.macro))


class _MacroResolver:
    """一次建好索引，反复把宏名反推回网络名。

    check 里同一个宏会被解析四五次（重复检测、covered_nets、逐宏核对、
    前缀消歧），而 _macro_target_ex 每次调用都要重建整张网络列表、给每个
    位号重做一遍 re.sub。几千条网络配几百个宏，就是几十万次重复计算。

    这里把"不随宏变的东西"一次性建好（网络索引、位号前缀表），再按宏名
    缓存结果。缓存只在单次 check 内有效——doc 变了就该换一个 resolver。
    """

    __slots__ = ("prefix", "_nets", "_index", "_desigs", "_heads", "_cache")

    def __init__(self, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX) -> None:
        self.prefix = prefix
        self._nets = [s["net"] for s in doc["signals"]]
        self._index = _NetIndex(self._nets)
        self._desigs = [c["designator"] for c in doc["controllers"]]
        self._heads = [
            (d, re.sub(r"[^0-9A-Za-z]+", "_", d).strip("_").upper() + "_")
            for d in sorted(self._desigs, key=len, reverse=True)
        ]
        self._cache: dict[str, tuple[str | None, str | None, bool]] = {}

    def ex(self, macro: str) -> tuple[str | None, str | None, bool]:
        cached = self._cache.get(macro)
        if cached is None:
            cached = self._resolve(macro)
            self._cache[macro] = cached
        return cached

    def _resolve(self, macro: str) -> tuple[str | None, str | None, bool]:
        if not self._nets:
            return None, None, False
        bodies = [macro]
        if self.prefix and macro.startswith(self.prefix):
            bodies.append(macro[len(self.prefix):])
        hint = _desig_of(macro, self._desigs, self.prefix)
        for body in bodies:
            for d, head in self._heads:
                if body.startswith(head):
                    hit = self._index.match(body[len(head):], shorthand=False)
                    if hit:
                        return hit, d, False
            hit = self._index.match(body, shorthand=False)
            if hit:
                return hit, hint, False
        # 整段匹配都不中，再允许一次前缀简写（只此一次，且标记为猜的）
        for body in bodies:
            for d, head in self._heads:
                if body.startswith(head):
                    hit = self._index.match(body[len(head):], shorthand=True)
                    if hit:
                        return hit, d, True
            hit = self._index.match(body, shorthand=True)
            if hit:
                return hit, hint, True
        return None, hint, False

    def target(self, macro: str) -> tuple[str | None, str | None]:
        net, desig, _guessed = self.ex(macro)
        return net, desig

    def prefix_hits(self, candidate: str) -> list[str]:
        return self._index.prefix_hits(candidate)


def _macro_target_ex(
    macro: str, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX, *,
    resolver: "_MacroResolver | None" = None,
) -> tuple[str | None, str | None, bool]:
    """把宏名反推回 (网络名, 位号, 是否靠前缀简写猜的)。

    位号只在宏名显式带了它时返回。多主控共用同名网络时，BOARD_U1_LED_CTRL
    必须落在 U1 上，不能因为遍历顺序落到 U3 去——那叫串控。

    第三个返回值是"这条映射有多硬"：False = 宏名整段（或剥掉位号后）就是
    网络名；True = 只靠"网络名以宏名为前缀"猜出来的（LED -> LED_CTRL）。
    猜出来的映射可以报告，但不能进自动修复——见 fix 的白名单。

    批量解析同一个 doc 时传 resolver，索引和结果都复用；不传就现建一个。
    """
    if resolver is None:
        resolver = _MacroResolver(doc, prefix)
    return resolver.ex(macro)


def _macro_target(
    macro: str, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX, *,
    resolver: "_MacroResolver | None" = None,
) -> tuple[str | None, str | None]:
    net, desig, _guessed = _macro_target_ex(macro, doc, prefix, resolver=resolver)
    return net, desig


def _macro_to_net(macro: str, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX, *,
                  resolver: "_MacroResolver | None" = None) -> str | None:
    return _macro_target(macro, doc, prefix, resolver=resolver)[0]


def _bare_macro_name(macro: str, doc: dict[str, Any], prefix: str = DEFAULT_PREFIX) -> str:
    """剥掉 --prefix 与可选的位号前缀，返回宏名里"网络名"那一段。

    第五轮评审：BOARD_LED / BOARD_U1_LED 这种带前缀的简写宏，前缀消歧时
    必须先把 BOARD_ 和 U1_ 剥掉再拿去匹配 LED_CTRL / LED_STATUS。
    原来直接把完整宏名传给 _prefix_hits，BOARD_LED 一个都命中不了。
    """
    body = macro[len(prefix):] if prefix and macro.startswith(prefix) else macro
    for d in sorted(_desig_tokens(doc), key=len, reverse=True):
        head = re.sub(r"[^0-9A-Za-z]+", "_", d).strip("_").upper() + "_"
        if body.upper().startswith(head):
            return body[len(head):]
    return body


def _prefix_hits(candidate: str, nets: list[str]) -> list[str]:
    """宏名作为网络名前缀时的全部命中（LED -> LED_CTRL + LED_STATUS）。

    和 _match_net 末尾的前缀简写判定同一口径，但返回全部而不是只在唯一时返回，
    供 check 在多命中时按脚号消歧；脚号也对不上时用第一个继续逐宏核对。
    """
    norm = re.sub(r"[^0-9A-Za-z]+", "_", candidate).strip("_").upper()
    cparts = [p for p in norm.split("_") if p]
    if not cparts or len(cparts[0]) < 3:
        return []
    hits: list[str] = []
    for n in nets:
        nn = re.sub(r"[^0-9A-Za-z]+", "_", n).strip("_").upper()
        nparts = [p for p in nn.split("_") if p]
        if len(nparts) > len(cparts) and nparts[:len(cparts)] == cparts:
            hits.append(n)
    return hits


def _net_parts(text: str) -> list[str]:
    return [p for p in re.sub(r"[^0-9A-Za-z]+", "_", text).strip("_").upper().split("_") if p]


class _NetIndex:
    """网络名索引：一次建好，反复查。

    _match_net 原来每调一次就把整张网络表 re.sub 一遍，而 check 里一个宏
    要解析四五次（重复检测、covered_nets、逐宏核对、前缀消歧）。几千条
    网络乘以几百个宏，就是几十万次正则替换——纯浪费。

    索引把归一化摊到建表时做一次；查询按"段"切分，不再遍历全部网络：
    全等查字典，自定义前缀从最长后缀逐段缩短（第一个命中就是原来那个
    "最长命中"），前缀简写只扫首段相同的桶。
    """

    __slots__ = ("_exact", "_by_first")

    def __init__(self, nets: list[str]) -> None:
        exact: dict[str, str] = {}
        by_first: dict[str, list[tuple[list[str], str]]] = {}
        for n in nets:
            nn = re.sub(r"[^0-9A-Za-z]+", "_", n).strip("_").upper()
            if not nn:
                continue
            # 归一化后重名时保留第一个，和原来"遍历返回第一个相等项"一致
            exact.setdefault(nn, n)
            parts = [p for p in nn.split("_") if p]
            by_first.setdefault(parts[0], []).append((parts, n))
        self._exact = exact
        self._by_first = by_first

    def match(self, candidate: str, *, shorthand: bool = True) -> str | None:
        norm = re.sub(r"[^0-9A-Za-z]+", "_", candidate).strip("_").upper()
        if not norm:
            return None
        hit = self._exact.get(norm)
        if hit is not None:
            return hit
        # 允许去掉通用后缀后仍然匹配（LED_CTRL_GPIO -> LED_CTRL）
        trimmed = _ALIAS_SUFFIX.sub("", norm)
        if trimmed and trimmed != norm:
            hit = self._exact.get(trimmed)
            if hit is not None:
                return hit
        # 允许自定义前缀（MCU_B_LED_CTRL -> LED_CTRL）：从最长后缀逐段缩短，
        # 第一个命中的就是原来"取最长"那一条。长度门槛与旧实现一致（<3 跳过）。
        parts = [p for p in norm.split("_") if p]
        for start in range(1, len(parts)):
            key = "_".join(parts[start:])
            if len(key) < 3:
                continue
            hit = self._exact.get(key)
            if hit is not None:
                return hit
        # 前缀简写：宏名是网络名的前几段（LED -> LED_CTRL、BUTTON -> BUTTON_IN）。
        # 只在唯一命中时采用；LED 同时对应 LED_CTRL 和 LED_A 时不猜，交给降级判定
        # 按脚号处理。第一段至少 3 字符，免得 IO 这种短前缀把 IO4/IO5 全吞进来。
        if not shorthand:
            return None
        hits = self.prefix_hits(norm)
        return hits[0] if len(hits) == 1 else None

    def prefix_hits(self, candidate: str) -> list[str]:
        """宏名作为网络名前缀时的全部命中（LED -> LED_CTRL + LED_STATUS）。"""
        cparts = _net_parts(candidate)
        if not cparts or len(cparts[0]) < 3:
            return []
        return [
            n for nparts, n in self._by_first.get(cparts[0], ())
            if len(nparts) > len(cparts) and nparts[:len(cparts)] == cparts
        ]


def _match_net(candidate: str, nets: list[str], *, shorthand: bool = True) -> str | None:
    """宏名 -> 网络名。shorthand=False 时不做"前缀简写"猜测。

    前缀简写（LED -> LED_CTRL）能救回手写简写的工程，但它是猜：工程里只有
    一条 LED_CTRL 时，配置宏 LED 也会被认成那只脚，fix 就会把
    "#define LED 1" 改成 7——语义完全变了。所以简写命中只报告不自动改。

    单次调用走临时索引；同一个宏要反复解析时用 _MacroResolver，索引只建一次。
    """
    return _NetIndex(nets).match(candidate, shorthand=shorthand)
