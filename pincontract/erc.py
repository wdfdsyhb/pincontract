"""电气规则检查（ERC-lite）：快照层能判死的几类原理图错误。

只查四类可以从网表直接断定的问题，不做全功能 ERC：
  ERC_LED_NO_RESISTOR      LED 两端都直接接到 GPIO 或电源/地，中间没有串联电阻
  ERC_I2C_NO_PULLUP        I2C 的 SDA/SCL 网络上找不到上拉（到正电源轨的电阻）
  ERC_KEY_NO_PULL         按键网络既没有到正电源轨的上拉，也没有到地的下拉
  ERC_RAIL_VOLTAGE_MISMATCH 器件电源脚标称电压与所接电源轨不一致（3V3 脚接 5V 网）
                          名字/封装表明是整块模块或成品板时降为 warn（额定电压只能从名字猜）

每个问题都定位到器件脚（desig.pin），输出 ERC_* 码，进 errors.py 的百科表。
判断依据全部是拓扑与网络名，不依赖规则表的 familyRules——同一份快照换芯片也能查。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .contract import _is_led, _is_series_resistor
from .model import Component, Snapshot
from .roles import is_ground_net, is_rail_net

__all__ = ["ErcIssue", "check_erc", "render_markdown"]


@dataclass
class ErcIssue:
    code: str
    severity: str
    subject: str
    message: str
    fix: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "subject": self.subject,
            "message": self.message,
            "fix": self.fix,
        }


_I2C_RE = re.compile(r"(?:^|_)(?:I2C|IIC|SDA|SCL|TWI)(?:$|_|\d)", re.IGNORECASE)
# SW 单独出现常是开关电源节点；只认带后缀的 SW1 / SW_KEY，再叠加拓扑排除。
_KEY_NAME_RE = re.compile(
    r"(?:^|_)(?:KEY|BUTTON|BTN)(?:$|_|\d)|(?:^|_)SW(?:_|\d)", re.IGNORECASE
)
# 开关节点上常见电感/二极管；带这些成员的 SW* 网络按电源节点跳过。
_SWITCHING_NODE_PREFIXES = frozenset({"L", "FB", "D", "DZ", "TVS"})
_PULL_TO_POSITIVE_LOW = re.compile(r"^GPIO_ACTIVE_LOW$")
_VOLT_RE = re.compile(r"(?<![0-9.])([1-5](?:\.\d)?)V(?![0-9])", re.IGNORECASE)


def _is_power_pin(comp: Component, pin) -> bool:
    name = (pin.name or "").upper()
    return bool(re.match(r"^(?:VDD|VCC|AVDD|DVDD|VBAT|VIN|3V3|5V)", name))


def _pin_voltage(comp: Component, pin) -> float | None:
    """从器件名 + 脚名里找 3.3V / 3V3 / 5V 这类标称电压。"""
    return _net_voltage(f"{comp.name} {pin.name}")


def _net_voltage(net: str) -> float | None:
    """网络名里的电压：+3V3 / 3V3 / 5V / +5V / 3.3V。"""
    n = net or ""
    m = re.search(r"(?<![0-9])(\d(?:\.\d)?|\d)(?:V)(\d)?(?:[^A-Za-z0-9]|$)", n, re.IGNORECASE)
    if m:
        whole = m.group(1)
        dec = m.group(2)
        try:
            base = float(whole)
            if dec and len(whole) == 1:
                # 3V3 → 3.3
                return float(whole + "." + dec)
            return base
        except ValueError:
            return None
    return None


def _members(snapshot: Snapshot, net: str) -> list[tuple[Component, Any]]:
    out = []
    meta = snapshot.net(net)
    if meta is None:
        return out
    for member in meta.pins:
        if "." not in member:
            continue
        desig, num = member.split(".", 1)
        comp = snapshot.component(desig)
        if comp is None:
            continue
        pin = comp.pin(num)
        if pin is not None:
            out.append((comp, pin))
    return out


def _check_led_no_resistor(snapshot: Snapshot) -> list[ErcIssue]:
    out: list[ErcIssue] = []
    for comp in snapshot.components:
        if not _is_led(comp) or len(comp.pins) != 2:
            continue
        nets = [p.net for p in comp.pins if p.net]
        if len(nets) != 2:
            continue
        a_net, b_net = nets
        # LED 任一端的网络成员里得有串联电阻；两端都直接挂 GPIO/电源/地 = 缺限流
        has_res = any(_is_series_resistor(c) for c, _p in _members(snapshot, a_net))
        has_res = has_res or any(_is_series_resistor(c) for c, _p in _members(snapshot, b_net))
        if has_res:
            continue
        out.append(ErcIssue(
            "ERC_LED_NO_RESISTOR", "warn", f"{comp.designator}",
            f"LED {comp.designator} 两端（{a_net} / {b_net}）都没接限流电阻，链路上找不到串联电阻",
            f"在 {comp.designator} 与 {a_net}/{b_net} 之间串一只限流电阻（如 1k），或确认该 LED 自带限流",
        ))
    return out


def _is_ground_or_positive(snapshot: Snapshot, net: str) -> bool:
    meta = snapshot.net(net)
    g = bool(meta and meta.is_global)
    return is_ground_net(net, g) or is_rail_net(net, g)


def _is_positive_net(snapshot: Snapshot, net: str) -> bool:
    if is_ground_net(net, bool((snapshot.net(net) or None) and snapshot.net(net).is_global)):
        return False
    return _is_ground_or_positive(snapshot, net)


def _check_i2c_pullup(snapshot: Snapshot) -> list[ErcIssue]:
    out: list[ErcIssue] = []
    seen: set[str] = set()
    for net in snapshot.nets:
        name = net.net
        if not _I2C_RE.search(name) or _is_ground_or_positive(snapshot, name):
            continue
        if name in seen:
            continue
        seen.add(name)
        if _has_pull_to_rail(snapshot, name, to_ground=False):
            continue
        out.append(ErcIssue(
            "ERC_I2C_NO_PULLUP", "warn", name,
            f"I2C 网络 {name} 上没有找到上拉到正电源轨的电阻；开漏总线会浮空或上升沿过慢",
            f"给 {name} 各加一只 4.7k 上拉电阻接到 3V3（或主控 IO 电平对应的电源轨）",
        ))
    return out


def _has_pull_to_rail(snapshot: Snapshot, net: str, *, to_ground: bool) -> bool:
    for comp, _pin in _members(snapshot, net):
        if not _is_series_resistor(comp):
            continue
        for other in comp.pins:
            if not other.net or other.net == net:
                continue
            if to_ground and _is_ground_or_positive(snapshot, other.net) and is_ground_net(
                    other.net, bool(snapshot.net(other.net) and snapshot.net(other.net).is_global)):
                return True
            if not to_ground and _is_positive_net(snapshot, other.net):
                return True
    return False


def _check_key_pull(snapshot: Snapshot) -> list[ErcIssue]:
    """按键网络既没有上拉也没有下拉（到电源或地），靠浮空读键会抖。"""
    out: list[ErcIssue] = []
    for net in snapshot.nets:
        name = net.net
        if not _KEY_NAME_RE.search(name) or _is_ground_or_positive(snapshot, name):
            continue
        if _is_switching_node(snapshot, name):
            continue
        if _has_pull_to_rail(snapshot, name, to_ground=False) or _has_pull_to_rail(snapshot, name, to_ground=True):
            continue
        out.append(ErcIssue(
            "ERC_KEY_NO_PULL", "warn", name,
            f"按键网络 {name} 上没有上拉/下拉电阻，悬空时电平不确定",
            f"给 {name} 加一只 10k 上拉到 3V3（或启用主控内部上拉并在固件里写明）",
        ))
    return out


def _is_switching_node(snapshot: Snapshot, net: str) -> bool:
    """SW 类网络里带电感/二极管（或名字就是裸 SW）时，是开关电源节点不是按键。"""
    if net.strip().upper() == "SW":
        return True
    return any(comp.ref_prefix in _SWITCHING_NODE_PREFIXES for comp, _pin in _members(snapshot, net))


def _check_rail_voltage(snapshot: Snapshot) -> list[ErcIssue]:
    """器件电源脚额定电压与所接网络电压不符，例如 3.3V 器件接在 5V 轨上。"""
    out: list[ErcIssue] = []
    for comp in snapshot.components:
        if _is_passive_prefix(comp):
            continue
        for pin in comp.pins:
            if not pin.net or not _is_power_pin(comp, pin):
                continue
            rated = _pin_voltage(comp, pin)
            if rated is None:
                continue
            net_v = _net_voltage(pin.net)
            if net_v is None:
                continue
            if abs(rated - net_v) > 0.26:
                if _is_module_like(comp):
                    out.append(ErcIssue(
                        "ERC_RAIL_VOLTAGE_MISMATCH", "warn", f"{comp.designator}.{pin.number}",
                        f"{comp.designator}（{comp.name}）的电源脚 {pin.name} 按名字读出来是 {rated}V，"
                        f"却接在 {pin.net}（约 {net_v}V）上；这是整块模块/成品板，额定电压只能从名字猜，只作提醒",
                        f"核对 {comp.designator} 的规格书与接口电平；模块名字里的电压可能不是电源脚的额定值",
                    ))
                    continue
                out.append(ErcIssue(
                    "ERC_RAIL_VOLTAGE_MISMATCH", "error", f"{comp.designator}.{pin.number}",
                    f"{comp.designator} 的电源脚 {pin.name} 标称 {rated}V，却接在 {pin.net}（约 {net_v}V）上",
                    f"核对 {comp.designator} 的供电范围；3.3V 器件接到 5V 轨需要降压或换 3.3V 轨",
                ))
    return out


_MODULE_NAME_RE = re.compile(
    r"(?:^|[^A-Za-z])(?:module|mod|board|relay|breakout|shield|carrier)(?:[^A-Za-z]|$)"
    r"|模块|继电器|开发板|核心板|底板|扩展板|子板",
    re.IGNORECASE,
)
_MODULE_FOOTPRINT_RE = re.compile(r"module|board|relay|shield|breakout", re.IGNORECASE)


def _is_module_like(comp: Component) -> bool:
    """整块模块/成品板：名字或封装里带 module / board / relay / 模块 / 板 这类词。

    这类器件的额定电压往往只能从名字猜（如 Relay-5V-Module），
    电压不符只提醒人工核对，不按 error 拦。
    """
    if _MODULE_NAME_RE.search(comp.name or ""):
        return True
    return bool(_MODULE_FOOTPRINT_RE.search(comp.footprint or ""))


def _is_passive_prefix(comp: Component) -> bool:
    return comp.ref_prefix in {"R", "C", "L", "FB", "D", "LED", "TVS", "F", "Y", "X", "Q", "DZ"}


def check_erc(snapshot: Snapshot) -> list[ErcIssue]:
    """跑全部 ERC-lite 规则，按 code 稳定排序。"""
    issues: list[ErcIssue] = []
    issues.extend(_check_led_no_resistor(snapshot))
    issues.extend(_check_i2c_pullup(snapshot))
    issues.extend(_check_key_pull(snapshot))
    issues.extend(_check_rail_voltage(snapshot))
    issues.sort(key=lambda i: (i.code, i.subject))
    return issues


def render_markdown(payload: dict[str, Any]) -> str:
    s = payload["summary"]
    lines = [
        "# 电气规则检查（ERC-lite）",
        "",
        f"- 快照：{payload.get('project') or '-'} / {payload.get('page') or '-'}",
        f"- 结果：error {s['errors']} / warn {s['warnings']} / 合计 {s['total']}",
        "",
    ]
    if not payload["issues"]:
        lines.append("没有发现四类规则覆盖的问题（LED 限流 / I2C 上拉 / 按键上下拉 / 电源电压）。")
    else:
        lines += ["| 级别 | 代码 | 位置 | 说明 | 怎么处理 |", "|---|---|---|---|---|"]
        for issue in payload["issues"]:
            lines.append("| {} | {} | {} | {} | {} |".format(
                issue["severity"], issue["code"], issue["subject"],
                issue["message"].replace("|", "\\|"), issue["fix"].replace("|", "\\|")))
    lines.append("")
    return "\n".join(lines)
