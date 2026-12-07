r"""脚名归一化。

真实器件库（ST / 雅特力 / 沁恒等）的符号脚名几乎都写成「端口名_功能名」：
PA5_SPI1_SCK、PA6/ADC12_IN6、PA13_SWDIO、IO4/U1TXD。规则表里写的是裸端口名
（^P([A-K])(\d{1,2})$），直接拿原始脚名去匹配就会一条都命中不了，
整个工具退化成「全未解析」。

这里只做一件事：把脚名按分隔符逐段切开，返回「原名 + 各段前缀」的候选序列。
匹配方按顺序试，先中先用。**报告与注释永远用原始脚名**，归一化只是查找手段，
不能反过来改写证据。
"""

from __future__ import annotations

import re

# 分隔符：斜杠、下划线、空白、圆括号/方括号。点号不算——NRF 的 P1.02 里那个点
# 是端口号的一部分，切了就把 P1 和 02 拆散了。
_SEP = re.compile(r"[/_\s()\[\]{}（）【】]+")


def variants(pin_name: str) -> list[str]:
    """返回脚名的匹配候选，原名永远排第一。

    >>> variants("PA5_SPI1_SCK")
    ['PA5_SPI1_SCK', 'PA5', 'SPI1', 'SCK']
    >>> variants("IO4")
    ['IO4']
    """
    name = (pin_name or "").strip()
    if not name:
        return []
    out = [name]
    for seg in _SEP.split(name):
        seg = seg.strip()
        if seg and seg not in out:
            out.append(seg)
    return out


def stem(pin_name: str) -> str:
    """取第一段作为裸端口名；切不出东西时原样返回。"""
    parts = variants(pin_name)
    return parts[1] if len(parts) > 1 else (parts[0] if parts else "")
