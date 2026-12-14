"""check --watch 用到的最小文件监视：只看 mtime 与大小，不做 inotify。

为什么不上 watchdog/inotify：这套工具的全部卖点是"零依赖、评委裸跑"
（README 里明写着不许装包）。轮询每秒扫一次几个目录的 mtime，
几千个文件也就几毫秒，够用。真到了需要 inotify 的规模，那是另一个产品。

录指纹时把 (mtime_ns, size) 一起记：只比 mtime 会漏掉"同一秒内两次保存"，
而磁盘上同一纳秒改两次几乎不可能。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from .lint import DEFAULT_EXCLUDE_DIRS, SCAN_SUFFIXES


def _norm(p: Path) -> str:
    """统一成绝对路径当键。

    同一个文件在不同轮里可能写成 `src`、`src/`、`./src`，用原样的字符串当键会
    把同一只文件算成两个，整轮判定成"全变了"。Windows 上 resolve 还会把 8.3
    短名（RUNNER~1）展开成长名，两轮写法一致但底层名不一致时也能对上。
    """
    try:
        return str(p.resolve())
    except OSError:
        return str(p)


def _iter_files(targets: list[str]) -> list[Path]:
    """扫哪些文件。目录剪枝与 lint 用同一份清单。

    以前这里不剪枝：check 跳过 .pio/build，watch 却把它们算进指纹，
    于是每跑一次构建就"检测到变更"→ 重查一轮 → 又扫到构建产物自己。
    真机上表现为 watch 在空闲时也每秒重跑，日志刷屏。
    用户显式指定的单个文件不走剪枝——他要盯的就是这个文件。
    """
    out: list[Path] = []
    for t in targets:
        p = Path(t)
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            for root, dirs, files in os.walk(p):
                dirs[:] = [d for d in dirs if d not in DEFAULT_EXCLUDE_DIRS]
                for name in files:
                    if Path(name).suffix.lower() in SCAN_SUFFIXES:
                        out.append(Path(root) / name)
    return out


def fingerprint(targets: list[str]) -> dict[str, tuple[int, int]]:
    """路径 -> (mtime_ns, size)。读不到的文件直接跳过，不让它挡住整轮。"""
    out: dict[str, tuple[int, int]] = {}
    for f in _iter_files(targets):
        try:
            st = f.stat()
        except OSError:
            continue
        out[_norm(f)] = (st.st_mtime_ns, st.st_size)
    return out


def changed(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> list[str]:
    """前后两次指纹的差异，按路径排序返回，好让人看出这一轮动了哪些文件。"""
    names: set[str] = set()
    for k in set(before) | set(after):
        if before.get(k) != after.get(k):
            names.add(k)
    return sorted(names)


def wait_for_change(
    targets: list[str],
    before: dict[str, tuple[int, int]],
    *,
    interval: float = 1.0,
    timeout: float | None = None,
) -> tuple[list[str], dict[str, tuple[int, int]]]:
    """阻塞到有文件变化，返回 (变化的文件, 新指纹)。

    timeout 给了就在超时后返回空列表——调用方靠这个判断"这一轮没动静"，
    不是异常。interval 会被夹到至少 0.05 秒，免得 --watch-interval 0 打满一个核。
    """
    step = max(0.05, float(interval))
    start = time.monotonic()
    while True:
        now = fingerprint(targets)
        diff = changed(before, now)
        if diff:
            return diff, now
        if timeout is not None and time.monotonic() - start >= timeout:
            return [], now
        time.sleep(step)