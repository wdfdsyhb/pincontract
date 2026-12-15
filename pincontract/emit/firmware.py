"""固件侧另外两种常见载体的导出：Zephyr devicetree overlay 与 Arduino pins_arduino.h。

为什么不是一个通用「导出模板」：这两家的引脚表达方式差别大到没法共用一套模板。
Zephyr 要 devicetree 片段（端口控制器 + 引脚号 + flags），Arduino 要
"static const uint8_t PIN_X = n;" 这种整数常量。硬套一个模板只能两边都不像。

两条共同的诚实原则：
1) 脚名解析不出来就写注释说清楚，不猜。Zephyr 猜错端口编译能过但点不亮，
   比直接报错难查得多。
2) Arduino 的引脚编号在不同 core / variant 上跟芯片脚号不一定是一回事，
   生成物里必须留一句说明，不能让人以为拿去就能编译。
"""

from __future__ import annotations

import re
from pathlib import Path

from ..contract import Contract
from ..pinnames import variants as pin_variants
from .c_header import _san

# 固件脚名的几种真实形态：ESP32 的 IO4、STM32 的 PA5、nRF 的 P1.02、纯数字 4。
_IO_NUM = re.compile(r"^(?:IO|GPIO|GP)(\d{1,2})$", re.IGNORECASE)
_STM_PORT = re.compile(r"^P([A-K])(\d{1,2})$")
_NRF_PORT = re.compile(r"^P(\d)\.(\d{2})$")
_BARE = re.compile(r"^(\d{1,3})$")


def _parse(pin_name: str):
    """脚名 → (kind, port, number)；解析不了返回 None。

    kind：gpio_num（ESP32 一类「控制器 0 上的 N 号」）/ stm_port（PA5）/
    nrf_port（P1.02）/ bare（纯数字）。
    """
    for v in pin_variants(pin_name or ""):
        m = _IO_NUM.match(v)
        if m:
            return ("gpio_num", "0", int(m.group(1)))
        m = _STM_PORT.match(v)
        if m:
            return ("stm_port", m.group(1).lower(), int(m.group(2)))
        m = _NRF_PORT.match(v)
        if m:
            return ("nrf_port", m.group(1), int(m.group(2)))
        m = _BARE.match(v)
        if m:
            return ("bare", "0", int(m.group(1)))
    return None


def _node_name(net: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", (net or "").strip()).strip("_").lower()
    if not name:
        name = "pin"
    if name[0].isdigit():
        name = "n" + name
    return name


def _active_flag(pin) -> tuple[str, str]:
    """返回 (GPIO flag, 依据)。依据分三档：fact（拓扑推出）/ rule（规则表写的）/ assumption（按网络名猜的）。

    极性是硬件事实，猜错不会编译报错，只会让灯常亮、按键反相——比报错难查得多。
    契约里带了 polarityBasis 的按它照抄，只有契约没给依据（空）的旧数据才落到猜，
    并且把"这是猜的"一路带到产物注释里，不让人误当已验证。
    """
    flag = (pin.get("polarity") or "").strip().upper()
    basis = (pin.get("polarityBasis") or "").strip().lower()
    if flag in ("GPIO_ACTIVE_LOW", "GPIO_ACTIVE_HIGH"):
        return flag, ("rule" if basis not in ("fact", "rule") else basis)
    net = (pin.get("net") or "").upper()
    if net.endswith("_N") or net.startswith("N_") or net in {"NRST", "RESET", "RESET_N"}:
        return "GPIO_ACTIVE_LOW", "assumption"
    return "GPIO_ACTIVE_HIGH", "assumption"


def render_zephyr_overlay(contract: Contract, *, prefix: str = "BOARD_") -> str:
    """生成 Zephyr devicetree overlay 片段。

    只覆盖「可分配脚 / 空闲脚 + 已接网络」这一层——电源、地、保留脚不进 devicetree，
    它们在 Zephyr 里由 SoC 的 pinctrl 与板级 dts 管，写进 overlay 反而冲突。
    """
    doc = contract.to_dict()
    lines = [
        "/*",
        " * 由 pincontract 从原理图契约生成 —— Zephyr devicetree overlay 片段。",
        " * 工程：{}　图页：{}".format(doc["source"].get("project", "-"), doc["source"].get("page", "-")),
        " * 生成时间：{}".format(doc.get("generatedAt", "-")),
        " *",
        " * 用法：把 / { ... }; 这一段并进 boards/<board>.overlay，然后按下面的别名",
        " * 在代码里 gpio_pin_configure_dt()。节点给的是裸 gpios 属性，没有绑 led/keys",
        " * 等具体 binding —— 换 binding 只改 compatible，不用重跑本工具。",
        " *",
        " * 有效电平的来源分三档：fact（拓扑推出，如 LED 阳极接脚、阴极接地）>",
        " * rule（规则表 polarityHints 写了）> assumption（按网络名习惯猜）。",
        " * 猜出来的脚在文件末尾单独列出——编译都能过，猜错只会让逻辑反过来。",
        " */",
        "",
        "/* GPIO_ACTIVE_HIGH / GPIO_ACTIVE_LOW 来自这个头，overlay 自己不引入就不保证可见 */",
        "#include <zephyr/dt-bindings/gpio/gpio.h>",
        "",
        "/ {",
    ]
    aliases: list[tuple[str, str]] = []
    nodes: list[str] = []
    skipped: list[str] = []
    # 节点名必须唯一：LED-A 与 LED_A 规范化后都会变成 led_a，原来是直接跳过第二个，
    # 网络就从 overlay 里消失了。这里用命名空间分配稳定后缀（led_a / led_a_2），
    # 只有网络原名真的一样时才是「同一网络出现在多个脚上」。
    from .header_c import _NameSpace

    ns = _NameSpace()
    seen_net: dict[str, str] = {}
    guessed: list[str] = []
    flagged = [0]
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            if not (pin.get("assignable") or pin.get("spare")):
                continue
            if not pin.get("net"):
                continue
            if pin["net"] in seen_net:
                skipped.append(
                    "        /* 网络 {} 出现在多个脚上（{} 与 {}），这里只写第一次 */".format(
                        pin["net"], seen_net[pin["net"]], pin["number"]
                    )
                )
                continue
            node = ns.take(_node_name(pin["net"]))
            parsed = _parse(pin.get("firmwarePin") or "")
            if parsed is None:
                skipped.append(
                    "        /* 跳过网络 {}：固件脚名 {} 解析不出端口与脚号，需手写 */".format(
                        pin["net"], pin.get("firmwarePin") or "(空)"
                    )
                )
                continue
            seen_net[pin["net"]] = pin["number"]
            kind, port, number = parsed
            flag, basis = _active_flag(pin)
            if basis == "assumption":
                guessed.append("    /* {} 的极性是按网络名猜的（{}），接反了改这一处 */".format(
                    pin["net"], flag))
                flagged[0] += 1
            nodes.append("    {}: {} {{".format(node, node))
            nodes.append(
                "        gpios = <&gpio{} {} {}>;".format(port, number, flag)
            )
            nodes.append("    };")
            aliases.append(("{}_pin".format(node), node))
    if aliases:
        lines.append("    aliases {")
        for alias, target in aliases:
            lines.append("        {} = &{};".format(alias.replace("_", "-"), target))
        lines.append("    };")
    lines.append("")
    lines.extend(nodes)
    lines.extend(skipped)
    if guessed:
        lines.append("")
        lines.append("    /* 下面 {} 个脚的极性既不是拓扑事实也没有规则依据，是按网络名猜的 */".format(flagged[0]))
        lines.extend(guessed)
    lines.append("};")
    lines.append("")
    return "\n".join(lines)


def render_arduino_pins(contract: Contract, *, prefix: str = "BOARD_", filename: str = "pins_arduino.h") -> str:
    """生成 Arduino 核心风格的头文件（pins_arduino.h 的近似体）。

    只导出「网络名 → 整数常量」这一层。Arduino 的引脚编号在不同 core（esp32 /
    stm32duino / adafruit nrf52）上含义不同，所以文件头明确写清：这里给的是芯片
    自己的脚号，跨 core 使用前必须核对 variant 的编号表。
    """
    doc = contract.to_dict()
    guard = re.sub(r"_+", "_", prefix + _san(Path(filename).stem) + "_H_").upper()
    lines = [
        "/*",
        " * 由 pincontract 从原理图契约生成 —— Arduino 引脚常量。",
        " * 工程：{}　图页：{}".format(doc["source"].get("project", "-"), doc["source"].get("page", "-")),
        " * 生成时间：{}".format(doc.get("generatedAt", "-")),
        " *",
        " * 注意：下面的数字是芯片自己的脚号（PA5 → 5，IO4 → 4）。esp32 core 的编号",
        " * 通常一致；stm32duino / nRF52 core 会按 variant 重排，跨 core 使用前先核对",
        " * cores/<core>/variants/<board>/variant.h，别直接拿去编译。",
        " */",
        "",
        "#ifndef " + guard,
        "#define " + guard,
        "",
        "#include <stdint.h>",
        "",
    ]
    rows: list[str] = []
    skipped: list[str] = []
    used: set[str] = set()
    for ctrl in doc["controllers"]:
        for pin in ctrl["pins"]:
            if not (pin.get("assignable") or pin.get("spare")):
                continue
            if not pin.get("net"):
                continue
            parsed = _parse(pin.get("firmwarePin") or "")
            name = _san(pin["net"]).upper()
            if not name:
                continue
            candidate, i = "PIN_" + name, 2
            while candidate in used:
                candidate = "PIN_{}_{}".format(name, i)
                i += 1
            used.add(candidate)
            if parsed is None:
                skipped.append(
                    "/* {} = 固件脚名 {} 解析不了，未生成 */".format(candidate, pin.get("firmwarePin") or "(空)")
                )
                continue
            _kind, _port, number = parsed
            rows.append("static const uint8_t {} = {};".format(candidate, number))
    if rows:
        lines.extend(rows)
    if skipped:
        lines.append("")
        lines.extend(skipped)
    lines += ["", "#endif /* " + guard + " */", ""]
    return "\n".join(lines)