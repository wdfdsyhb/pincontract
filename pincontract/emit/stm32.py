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
_STM32_SERIES_RE = re.compile(r"STM32([FHGLW])(\d)", re.IGNORECASE)


def render_stm32_hal(contract: Contract, prefix: str = "BOARD_",
                     hal_include: str | None = None) -> str:
    include = hal_include
    src = "--hal-include"
    if not include:
        for ctrl in contract.controllers:
            m = _STM32_SERIES_RE.search(ctrl.name or "")
            if m:
                include = "stm32{}{}xx_hal.h".format(m.group(1).lower(), m.group(2))
                src = ctrl.name
                break
    if not include:
        include = "stm32f1xx_hal.h"
        src = "默认值（型号名里没认出系列）"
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
