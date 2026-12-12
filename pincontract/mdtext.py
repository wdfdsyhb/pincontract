"""Markdown 表格单元格转义。

网络名、宏名、修法文案都来自真实工程，里面出现竖线是常事（`A|B` 这种并称、
`x || y` 这种表达式）。直接塞进 `| ... |` 的表格行会把整行撑错列，
渲染出来后面的列全部右移——报告看着像数据错位，其实只是没转义。

统一走这里，别在各处手写 replace。
"""
from __future__ import annotations


def cell(value) -> str:
    """把任意值变成安全的表格单元格文本；None / 空串落成 '-'。"""
    text = str(value if value not in (None, "") else "-")
    return text.replace("|", "\\|").replace("\n", " ").replace("\r", " ")
