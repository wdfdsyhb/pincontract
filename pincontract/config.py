"""项目级配置：把一整套常用参数写进 `.pincontract.json`，省得每次敲。

为什么是 JSON 不是 TOML：本工具零依赖，TOML 在 Python 3.10 上要装 tomli。
评委 `pip install` 之后不该为了一个配置文件再装东西。JSON 是标准库就有的。
（.pincontract.toml 也认，但只在 3.11+ 的 tomllib 可用时读——3.10 上会明确提示，
不会静默忽略。）

优先级：命令行 > 配置文件 > 内置默认。
判断"命令行给没给"靠扫原始 argv 里的长选项名，不靠 argparse 的默认值——
argparse 分不清 `--prefix BOARD_`（用户明确给了）和"没给所以取默认"。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

CONFIG_NAMES = (".pincontract.json", ".pincontract.toml")

# 配置字段 → 对应的命令行长选项。合并时只要命令行没出现这个选项，就采用配置值。
FIELD_FLAGS: tuple[tuple[str, str], ...] = (
    ("prefix", "--prefix"),
    ("rules", "--rules"),
    ("controller", "--controller"),
    ("firmware", "--firmware"),
    ("baseline", "--baseline"),
)

# 这几个字段是路径。配置里的相对路径按**配置文件所在目录**解析，不是按 cwd——
# 否则在子目录里跑 check 就找不到规则表了。
PATH_FIELDS = ("rules", "firmware", "baseline")

# 这些字段是"可重复"的，命令行给了就整体替换，不做叠加：
# 叠加会让 --exclude build 变成"build + 配置里的三个"，而用户的本意通常是只要 build。
LIST_FIELDS = ("exclude", "define")


def find_config(start: Path | None = None) -> Path | None:
    """从 start 逐级向上找配置文件，找到最近的一个。"""
    here = (start or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        for name in CONFIG_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        import tomllib  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        raise SystemExit(
            f"读到 {path.name}，但当前 Python {'.'.join(map(str, __import__('sys').version_info[:2]))} "
            "没有 tomllib（3.11 起才有）。改用 .pincontract.json，或升到 3.11+。"
        )
    with path.open("rb") as fh:
        return tomllib.load(fh)


def load(path: Path | None = None, *, start: Path | None = None) -> tuple[dict[str, Any], Path | None]:
    """返回（配置字典, 来源路径）。没有配置文件时返回空字典，不报错。"""
    target = path or find_config(start)
    if target is None:
        return {}, None
    if not target.is_file():
        raise SystemExit(f"配置文件不存在：{target}")
    if target.suffix == ".toml":
        data = _read_toml(target)
    else:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SystemExit(f"配置文件不是合法 JSON：{target}（{exc}）")
    if not isinstance(data, dict):
        raise SystemExit(f"配置文件顶层必须是对象：{target}")
    # 允许把参数收在 "pincontract" 键下，与其它工具共存同一个文件时更干净
    inner = data.get("pincontract")
    if isinstance(inner, dict):
        data = inner
    return data, target


def explicit_flags(argv: Iterable[str]) -> set[str]:
    """扫原始 argv，返回出现过的长选项名（`--prefix=BOARD_` 也算给了）。"""
    seen: set[str] = set()
    for raw in argv:
        if not raw.startswith("--"):
            continue
        seen.add(raw.split("=", 1)[0])
    return seen


def merge(args: Any, argv: Iterable[str], *, config_path: Path | None = None) -> Path | None:
    """把配置填进 argparse 的结果里，命令行给过的不动。返回用了哪个配置文件。"""
    data, source = load(config_path)
    if not data:
        return None
    given = explicit_flags(argv)
    base = source.parent if source is not None else Path.cwd()
    for field, flag in FIELD_FLAGS:
        if flag in given:
            continue
        if field in data and hasattr(args, field):
            value = data[field]
            if field in PATH_FIELDS and isinstance(value, str) and value:
                candidate = Path(value)
                if not candidate.is_absolute():
                    value = str((base / candidate).resolve())
            setattr(args, field, value)
    for field in LIST_FIELDS:
        flag = "--" + field
        if flag in given:
            continue
        values = data.get(field)
        if isinstance(values, str):
            values = [values]
        if isinstance(values, list) and hasattr(args, field):
            setattr(args, field, [str(v) for v in values])
    return source


DEFAULT_CONFIG = {
    "prefix": "BOARD_",
    "rules": "pin-rules.json",
    "exclude": ["managed_components", "third_party"],
    "_comment": [
        "pincontract 项目配置。命令行参数优先于这里的值。",
        "prefix: 生成的宏前缀，默认 BOARD_",
        "rules: 引脚规则表路径（相对本文件），init 会把内置那份复制到旁边",
        "exclude: 扫描固件时额外剪掉的目录名（.git/.pio/build/node_modules 等已默认剪）",
        "firmware: 固件目录，给 check/fix/impact 省掉 --firmware",
        "controller: 只处理这些位号，如 [\"U1\"]",
        "define: 条件编译已知宏，如 [\"BOARD_REV=2\"]",
    ],
    "schemaVersion": 1,
}


def render_default() -> str:
    return json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n"