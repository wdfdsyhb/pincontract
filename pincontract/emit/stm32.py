"""STM32 HAL 风格生成物：从契约里的脚名推导 PORT / GPIO_PIN 宏。

原理图符号的脚名是 PA5 / PB7 / PC13 这类 ST 官方记法，宏名沿用
c_header 的 prefix+net 规则，固件拿到的是能直接抄进 main.c 的两行。
保留脚（SWD/NRST 等）不生成宏，只留一行注释说明原因。
"""

from __future__ import annotations

import re

from ..contract import Contract
from ..pinnames import variants as pin_variants
from .c_header import _san

_STM32_NAME_RE = re.compile(r"^P([A-K])(\d{1,2})$")
# 从主控型号名推 HAL 头文件：STM32F103C8T6 → stm32f1xx_hal.h。
# 命中不了的型号回退 f1 并留注释，让用户用 --hal-include 显式指。
#
# 系列不只是单字母：U5 / WB / WL / C0 / H5 这些是三字符系列，
# 只认 [FHGLW]+数字 会把 STM32U575RIT6 猜成 f1——生成物直接 include 错头文件，
# 编译期才在用户工程里炸。这里按"两位系列优先、单字母兜底"的顺序匹配。
_SERIES_MAP = {
    "F0": "f0", "F1": "f1", "F2": "f2", "F3": "f3", "F4": "f4", "F7": "f7",
    "G0": "g0", "G4": "g4", "H5": "h5", "H7": "h7", "L0": "l0", "L1": "l1",
    "L4": "l4", "L5": "l5", "U5": "u5", "WB": "wb", "WL": "wl", "C0": "c0",
    "MP": "mp1",
}
_STM32_SERIES_RE = re.compile(
    r"STM32(?P<two>WB|WL|C0|U5|H5|MP|F0|F1|F2|F3|F4|F7|G0|G4|H7|L0|L1|L4|L5)"
    r"|STM32(?P<one>[FHGLW])(?P<num>\d)",
    re.IGNORECASE,
)


def _series_of(part: str) -> str | None:
    """型号名 → HAL 系列串（f1 / u5 / wb …）；认不出返回 None。"""
    m = _STM32_SERIES_RE.search(part or "")
    if not m:
        return None
    if m.group("two"):
        return _SERIES_MAP[m.group("two").upper()]
    key = (m.group("one") + m.group("num")).upper()
    return _SERIES_MAP.get(key) or m.group("one").lower()


def render_stm32_hal(contract: Contract, prefix: str = "BOARD_",
                     hal_include: str | None = None) -> str:
    include = hal_include
    src = "--hal-include"
    if not include:
        for ctrl in contract.controllers:
            series = _series_of(ctrl.name or "")
            if series:
                include = "stm32{}xx_hal.h".format(series)
                src = ctrl.name
                break
    if not include:
        # 认不出就明说没认出来，别猜成 f1——猜错的后果是用户工程编译直接失败，
        # 或者更糟：F1 头文件里恰好有同名宏，编过了但脚号全错。
        include = "stm32xx_hal.h"
        src = "未识别（型号名里没有 STM32 系列特征，请用 --hal-include 指定）"
    lines: list[str] = [
        "/* STM32 HAL 引脚宏 —— 由 pincontract 从原理图快照生成，勿手改。 */",
        "#ifndef PINCONTRACT_STM32_HAL_H",
        "#define PINCONTRACT_STM32_HAL_H",
        "",
        '#include "' + include + '"',
        "/* 头文件来源：{}；不对就用 --hal-include 换成你的系列。 */".format(src),
        "",
    ]
    used: set[str] = set()
    for ctrl in contract.controllers:
        for p in ctrl.pins:
            if p.reserved_reason:
                if p.net:
                    lines.append(f"/* {prefix}{_san(p.net)}: {p.name} 保留 —— {p.reserved_reason} */")
                continue
            if not p.net or not p.assignable:
                continue
            # 符号里的脚名可能带功能后缀（PA5_SPI1_SCK、PB7/I2C1_SDA），
            # 先归一化出主名再匹配，否则带后缀的脚会被整体跳过。
            m = None
            for variant in pin_variants(p.name or ""):
                m = _STM32_NAME_RE.match(variant)
                if m:
                    break
            if not m:
                lines.append(f"/* {prefix}{_san(p.net)}: 脚名 {p.name} 不是 STM32 记法，未生成 */")
                continue
            base = f"{prefix}{_san(p.net)}"
            name, i = base, 2
            while name in used:
                name = f"{base}_{i}"
                i += 1
            used.add(name)
            lines.append(f"#define {name}_PORT GPIO{m.group(1)}")
            lines.append(f"#define {name}_PIN  GPIO_PIN_{int(m.group(2))}")
    lines += ["", "#endif /* PINCONTRACT_STM32_HAL_H */", ""]
    return "\n".join(lines)
