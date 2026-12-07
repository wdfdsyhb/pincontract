"""反向校验：拿固件里已有的 #define 去对原理图。

这是整套工具真正的价值点——多数团队的实际状态是"固件头文件早就写好了，
原理图后来改过"，方向反过来查才能抓到线上事故。

三类判定的取舍（都来自实际误报/漏报的教训）：
- 同一只脚被多个宏引用不一定是错：(gpio_num_t)5 与 GPIO_NUM_5 是常见别名。
  只有当两个宏各自指向**不同网络**时才算真冲突。
- 宏名对不上网络时不能一律放过：把 EN/chip_pu 当普通 IO 用是最常见的翻车点，
  只要宏指向的那只脚在原理图里是锁定角色，就报出来。
- 固定功能脚（EN/BOOT/USB）本来就不会有固件宏，别报"信号缺失"当噪声。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .contract import Contract

_DEFINE_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s+(.+?)\s*(?:/\*.*)?$")

# 能从中提取"引脚号"的写法，按典型程度排列。
_PIN_VALUE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("gpio_num", re.compile(r"^GPIO_NUM_(\d{1,2})$")),
    ("gpio_num", re.compile(r"^\(?\s*gpio_num_t\s*\)?\s*(\d{1,2})$")),
    ("plain_int", re.compile(r"^(\d{1,2})[uUlL]*$")),
    ("string", re.compile(r'^"([A-Za-z]{1,2}\d{1,2})"$')),
]

# 这些词开头的宏是配置而非引脚，跳过以免噪声
_SKIP_PREFIX = re.compile(
    r"^(?:_|CONFIG_|ESP_|ARDUINO|LOG_|TAG|DEBUG|VERSION|BUILD|HAS_|ENABLE_|USE_"
    r"|SIZE_|LEN_|MAX_|MIN_|TIMEOUT|DELAY|BAUD|FREQ|CLOCK|STACK|PRIORITY|QUEUE|BUF|APP_LOG)",
)

# 别名判定：宏名里带这些后缀说明同一只脚的第二种写法
_ALIAS_SUFFIX = re.compile(r"(_GPIO|_PIN|_NUM|_IO|_ID|_NO)$")

# 网络名声明：`#define BOARD_U1_LED_CTRL_NET "LED_CTRL"`。值是字符串，
# 但它是"这只脚接哪个网络"的说明，不是引脚号。gen 自己就会生成这类宏。
_NET_DECL_SUFFIX = re.compile(r"_NET$")


@dataclass
class FirmwarePin:
    macro: str
    raw_value: str
    pin: str
    line: int
    file: str
    style: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "macro": self.macro,
            "value": self.raw_value,
            "pin": self.pin,
            "line": self.line,
            "file": self.file,
            "style": self.style,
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
        }


def _extract_pin(value: str) -> tuple[str, str] | None:
    v = value.strip().rstrip(",;")
    # 先剥掉 (gpio_num_t) 这类强转
    cast = re.match(r"^\(?\s*gpio_num_t\s*\)?\s*(.+)$", v)
    if cast and cast.group(1) != v:
        v = cast.group(1).strip()
    for style, pat in _PIN_VALUE_PATTERNS:
        m = pat.match(v)
        if m:
            return m.group(1), style
    return None


def parse_firmware(paths: list[str | Path]) -> list[FirmwarePin]:
    out: list[FirmwarePin] = []
    for p in paths:
        fp = Path(p)
        if fp.is_dir():
            files = sorted(
                list(fp.rglob("*.h")) + list(fp.rglob("*.hpp")) + list(fp.rglob("*.c"))
            )
        else:
            files = [fp]
        for f in files:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                m = _DEFINE_RE.match(line)
                if not m:
                    continue
                macro, value = m.group(1), m.group(2)
                if _SKIP_PREFIX.match(macro):
                    continue
                # *_NET 是网络名声明。它的值形如 "IO0"/"PC13"，会被下面的
                # string 模式当成引脚号——于是拿网络名去查引脚表，查不到就报
                # "原理图上没有这个网络"。gen 生成的每个接线宏都带一条 _NET，
                # 一跑 check 就是满屏假 ERROR。
                if _NET_DECL_SUFFIX.search(macro):
                    continue
                got = _extract_pin(value)
                if not got:
                    continue
                pin, style = got
                out.append(
                    FirmwarePin(
                        macro=macro,
                        raw_value=value.strip(),
                        pin=pin,
                        line=lineno,
                        file=str(f),
                        style=style,
                    )
                )
    return out


def _norm(v: str) -> str:
    return v.strip().upper()


def check(contract: Contract, firmware_pins: list[FirmwarePin]) -> list[Conflict]:
    doc = contract.to_dict()
    conflicts: list[Conflict] = []

    # 原理图侧索引
    sch_by_fw: dict[str, list[tuple[str, str, str | None, bool, str]]] = {}
    sch_by_net: dict[str, tuple[str, str, str | None]] = {}
    locked_nets: set[str] = set()
    signal_nets: list[tuple[str, str, list[tuple[str, str]]]] = []
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            rec = (ctrl["designator"], pin["number"], pin["net"], pin["assignable"] or pin["spare"], pin["role"])
            if pin["firmwarePin"]:
                sch_by_fw.setdefault(_norm(pin["firmwarePin"]), []).append(rec)
            if pin["net"]:
                sch_by_net.setdefault(_norm(pin["net"]), (ctrl["designator"], pin["number"], pin["net"]))
    # 每条信号挂了几只主控脚：用于区分"单侧漂移"与"多主控共用"
    ctrl_count_of_net: dict[str, int] = {}
    for sig in doc["signals"]:
        ctrl_count_of_net[_norm(sig["net"])] = len(sig["controllers"])

    pin_lookup: dict[tuple[str, str], dict] = {}
    # 焊盘号 -> (位号, 脚名, 固件编号)：用来识别"把模块焊盘号当 IO 号写进固件"这类错误
    pad_index: dict[str, tuple[str, str, str]] = {}
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            pin_lookup[(ctrl["designator"], pin["number"])] = pin
            if pin["firmwarePin"]:
                pad_index.setdefault(_norm(pin["number"]), (ctrl["designator"], pin["name"], pin["firmwarePin"]))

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

    # ---- 1) 同一只脚被多个宏占用：只有网络意图不同才算错 ----
    by_pin: dict[str, list[FirmwarePin]] = {}
    for fp in firmware_pins:
        by_pin.setdefault(_norm(fp.pin), []).append(fp)

    for pin, users in by_pin.items():
        if len(users) < 2:
            continue
        intents: dict[str, list[FirmwarePin]] = {}
        for u in users:
            net = _macro_to_net(u.macro, doc)
            if net:
                intents.setdefault(_norm(net), []).append(u)
        if len(intents) < 2:
            continue  # 全是对同一网络的别名写法，正常
        pairs = ", ".join(
            "{}(→{})".format(u.macro, _macro_to_net(u.macro, doc) or "?")
            for u in users
            if _macro_to_net(u.macro, doc)
        )
        for u in users:
            conflicts.append(
                Conflict(
                    code="FIRMWARE_PIN_DUPLICATE",
                    severity="error",
                    macro=u.macro,
                    firmware_pin=u.pin,
                    schematic_pin=None,
                    net=_macro_to_net(u.macro, doc),
                    message="固件引脚 {} 被指向不同网络的多个宏占用：{}".format(u.pin, pairs),
                    fix="一只脚只能承载一个网络；删掉多余的宏或改成别的脚",
                    file=u.file,
                    line=u.line,
                )
            )

    # ---- 2) 逐宏核对 ----
    for fp in firmware_pins:
        guess_net = _macro_to_net(fp.macro, doc)
        sch_entries = sch_by_fw.get(_norm(fp.pin), [])
        entry = next((e for e in sch_entries if not _is_alias(fp)), sch_entries[0] if sch_entries else None)

        # gen 生成的 _SPARE_ / _LOCKED_ 宏是"文档性"定义，不是接线声明：
        # _LOCKED_ 一律跳过（它只说明这脚别驱动）；
        # _SPARE_ 反过来查一次——脚要是已经接了信号，说明头文件过期了，这才是要报的。
        gen_kind = _generated_macro_kind(fp.macro, doc)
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
            rec = sch_by_net.get(_norm(guess_net))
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
                    pad_hit = pad is not None and pad[0] == d and _norm(pad[2]) != _norm(fp.pin)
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
                                fix="把 {} 改成 {}".format(fp.macro, num),
                                file=fp.file,
                                line=fp.line,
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
                                    fp.macro, net, d, num, _pin_name(pin_lookup, d, num), num, fp.pin),
                                fix="把 {} 改成原理图上的编号 {}".format(fp.macro, num),
                                file=fp.file,
                                line=fp.line,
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

        # 宏名带着可识别的位号前缀（如 BOARD_U1_XXX），XXX 就应该是网络名；
        # 全图找不到同名网络说明是笔误或图改过了，这比"脚号存在"更值得报。
        stripped = _strip_prefix(fp.macro, doc)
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
    covered = {_norm(_macro_to_net(fp.macro, doc) or "") for fp in firmware_pins}
    for net, _direction, pins in signal_nets:
        key = _norm(net)
        if key in covered or key in locked_nets:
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
    return conflicts


def _pin_name(pin_lookup: dict[tuple[str, str], dict], designator: str, number: str) -> str:
    pin = pin_lookup.get((designator, number))
    return pin["name"] if pin else "?"


def _generated_macro_kind(macro: str, doc: dict[str, Any]) -> str | None:
    """认出 gen 自己生成的"非接线"宏，返回 'spare' / 'locked' / 'meta'。

    gen 会输出三类不是接线声明的宏：
    - SPARE_<脚名>：空闲脚，值恰好是个数字，最容易被误当接线；
    - LOCKED_<脚名>：锁定脚，只是说明"别驱动"；
    - <位号>_PART / <位号>_PIN_COUNT：元信息，值也是数字（如 PIN_COUNT 31u）。
    不识别它们，check 会把自家产物判成"指向不存在的网络"或"占用保留脚"——
    工具自己打自己，用户第一次跑 check 就满屏假 ERROR。
    """
    body = macro[len("BOARD_"):] if macro.startswith("BOARD_") else macro
    desigs = sorted(
        (re.sub(r"[^0-9A-Za-z]+", "_", c["designator"]).strip("_").upper() for c in doc["controllers"]),
        key=len,
        reverse=True,
    )
    for d in desigs:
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


def _strip_prefix(macro: str, doc: dict[str, Any]) -> str | None:
    """剥掉 BOARD_ 与位号前缀，返回剩下的"应该是网络名"的部分。"""
    body = macro[len("BOARD_"):] if macro.startswith("BOARD_") else macro
    desigs = sorted(
        (re.sub(r"[^0-9A-Za-z]+", "_", c["designator"]).strip("_").upper() for c in doc["controllers"]),
        key=len,
        reverse=True,
    )
    for d in desigs:
        head = d + "_"
        if body.startswith(head):
            rest = body[len(head):]
            if rest and not rest.startswith("LOCKED") and not rest.startswith("PART") and rest != "PIN_COUNT":
                return rest
    return None


def _is_alias(fp: FirmwarePin) -> bool:
    return bool(_ALIAS_SUFFIX.search(fp.macro))


def _macro_to_net(macro: str, doc: dict[str, Any]) -> str | None:
    """把宏名反推回网络名：剥掉 BOARD_/位号前缀后与网络名归一化比对。"""
    nets = [s["net"] for s in doc["signals"]]
    prefixes: set[str] = set()
    for ctrl in doc["controllers"]:
        prefixes.add(re.sub(r"[^0-9A-Za-z]+", "_", ctrl["designator"]).strip("_").upper())
    if not nets:
        return None
    bodies = [macro]
    if macro.startswith("BOARD_"):
        bodies.append(macro[len("BOARD_"):])
    for body in bodies:
        for pref in sorted(prefixes, key=len, reverse=True):
            head = pref + "_"
            if body.startswith(head):
                cand = body[len(head):]
                hit = _match_net(cand, nets)
                if hit:
                    return hit
        hit = _match_net(body, nets)
        if hit:
            return hit
    return None


def _match_net(candidate: str, nets: list[str]) -> str | None:
    norm = re.sub(r"[^0-9A-Za-z]+", "_", candidate).strip("_").upper()
    if not norm:
        return None
    for n in nets:
        if re.sub(r"[^0-9A-Za-z]+", "_", n).strip("_").upper() == norm:
            return n
    # 允许去掉通用后缀后仍然匹配（LED_CTRL_GPIO -> LED_CTRL）
    trimmed = _ALIAS_SUFFIX.sub("", norm)
    if trimmed and trimmed != norm:
        for n in nets:
            if re.sub(r"[^0-9A-Za-z]+", "_", n).strip("_").upper() == trimmed:
                return n
    # 允许自定义前缀（MCU_B_LED_CTRL -> LED_CTRL）：按整段后缀匹配，取最长命中
    best = None
    for n in nets:
        nn = re.sub(r"[^0-9A-Za-z]+", "_", n).strip("_").upper()
        if not nn or len(nn) < 3:
            continue
        if norm == nn or norm.endswith("_" + nn):
            if best is None or len(nn) > len(re.sub(r"[^0-9A-Za-z]+", "_", best).strip("_").upper()):
                best = n
    return best
